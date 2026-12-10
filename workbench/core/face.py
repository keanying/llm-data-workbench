"""人脸打码：本地检测人脸（OpenCV YuNet 模型，随仓库提供，CPU 即可，不调 AI、不联网）+ 只留真人的脸（core/face_real.py，
佛像 / 石像 / 蜡像 / 雕塑 / 壁画不打码）+ 马赛克。

打码区（mask region）统一写成 {"bbox": [x1, y1, x2, y2], "type": "人脸", "src": "auto" | "manual", "score": 0.93}：
bbox 按图片宽高归一化到 0~1000、左上角为原点（和 IMG 图特征的 bbox 同一口径），是「要打码的范围」——
自动检测的已在人脸框外扩一圈（头发、耳朵也盖住），人工框的按画的范围。
"""
import io
import threading
from pathlib import Path

MODEL = Path(__file__).resolve().parents[1] / "models" / "face_detection_yunet_2023mar.onnx"
MIN_SCORE = 0.6     # 人脸置信度下限：低于这个不算
PAD = 0.22          # 打码区 = 人脸框各边外扩 22%（上边多扩一点盖住头发）
SCALES = (640, 1600)  # YuNet 适合 10~300 像素的脸：缩到长边 640 找大脸、1600 找小脸，合并去重
TYPES = ("人脸", "人像", "车牌", "其他")  # 人工框可选的类型
RECHECK_MIN = 0.3   # 复检：把框（连周围）放大到 256 像素再找一次脸，最高分低于这个算「不是人脸」（栏杆、花草、发髻这类纹理误检）
RECHECK_SIDE = 256

_local = threading.local()
_err = None


def available():
    """(能用, 不能用的原因)。没装 opencv 或模型文件不在时返回原因，不抛错。"""
    global _err
    try:
        import cv2  # noqa: F401
    except ImportError:
        return False, "没装 opencv-python-headless（pip install -r requirements.txt）"
    if not MODEL.exists():
        return False, f"模型文件不在：{MODEL}"
    if _err:
        return False, _err
    return True, ""


def _detector(w, h, score):
    import cv2
    dets = _local.__dict__.setdefault("dets", {})  # 按置信度下限各留一个（检测和复检用的下限不同）
    d = dets.get(score)
    if d is None:
        try:
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)  # 不刷「Targets are not supported」之类的提示
        except AttributeError:
            pass
        d = dets[score] = cv2.FaceDetectorYN.create(str(MODEL), "", (w, h), score, 0.3, 5000)
    d.setInputSize((w, h))
    return d


def _open(data):
    from PIL import Image, ImageOps
    im = data if hasattr(data, "size") else Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)  # 手机照片按 EXIF 方向摆正，坐标和网页上看到的一致
    return im.convert("RGB")


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0


def detect(data, min_score=MIN_SCORE, real=True, info=None):
    """图片（bytes 或 PIL.Image）→ 打码区列表（按置信度从高到低）。没有人脸返回 []。
    real=True：再判断是不是真人的脸（core/face_real.py），佛像、石像、蜡像、雕塑、壁画这些不打码；判断模型用不了时全部照旧打码。
    info（dict）会填上：real_check（这次判断了没有）、skipped（没打码的非真人脸：bbox、类别、真人概率）。"""
    global _err
    import cv2
    import numpy as np
    im = _open(data)
    W, H = im.size
    arr = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    faces = []
    for s in sorted({min(1.0, side / max(W, H)) for side in SCALES}):  # 小图两个尺度一样，只跑一次
        w, h = max(1, int(W * s)), max(1, int(H * s))
        try:
            _, out = _detector(w, h, float(min_score)).detect(arr if s == 1.0 else cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA))
        except cv2.error as e:
            _err = f"人脸检测模型加载失败：{e}"
            raise
        for r in (out if out is not None else []):
            x, y, bw, bh, sc = float(r[0]) / s, float(r[1]) / s, float(r[2]) / s, float(r[3]) / s, float(r[-1])
            if bw < 6 or bh < 6:
                continue
            faces.append((x, y, x + bw, y + bh, sc))
    keep = []
    for f in sorted(faces, key=lambda f: -f[4]):  # 两个尺度找到同一张脸：留置信度高的
        if all(_iou(f, k) < 0.3 for k in keep):
            keep.append(f)
    regions = []
    for x1, y1, x2, y2, sc in keep:
        px, py = (x2 - x1) * PAD, (y2 - y1) * PAD
        box = [max(0.0, x1 - px), max(0.0, y1 - py * 1.3), min(W, x2 + px), min(H, y2 + py)]
        regions.append(dict(bbox=[int(round(box[0] / W * 1000)), int(round(box[1] / H * 1000)),
                                  int(round(box[2] / W * 1000)), int(round(box[3] / H * 1000))],
                            type="人脸", src="auto", score=round(sc, 3)))
    if info is not None:
        info.update(real_check=False, skipped=[])
    if real and regions:
        regions = _face_only(im, regions, info)
    if real and regions:
        regions = _real_only(im, regions, info)
    return regions


def recheck(im, bbox):
    """复检一个框：以它为中心截 2.5 倍边长的方块、放大到 256 像素再找脸，返回中心附近那张脸的最高分（没找到 0）。
    真人的脸放大后照样找得到（实测侧脸最低 0.47，其余 ≥ 0.7）；栏杆、花草、玻璃反光、发髻这类远看像脸的纹理，放大后就不像了（≈0）。"""
    import cv2
    import numpy as np
    from PIL import Image
    W, H = im.size
    x1, y1, x2, y2 = (v / 1000 for v in bbox)
    cx, cy, half = (x1 + x2) / 2 * W, (y1 + y2) / 2 * H, max((x2 - x1) * W, (y2 - y1) * H) * 1.25
    n = RECHECK_SIDE
    c = im.crop((int(cx - half), int(cy - half), int(cx + half), int(cy + half))).resize((n, n), Image.BICUBIC)
    _, out = _detector(n, n, RECHECK_MIN).detect(cv2.cvtColor(np.asarray(c), cv2.COLOR_RGB2BGR))
    best = 0.0
    for r in (out if out is not None else []):
        if abs(r[0] + r[2] / 2 - n / 2) < n / 4 and abs(r[1] + r[3] / 2 - n / 2) < n / 4:
            best = max(best, float(r[-1]))
    return best


def _face_only(im, regions, info):
    """去掉复检找不到脸的框（误检）。复检出错时原样返回（宁可多打码）。"""
    keep, skip = [], []
    try:
        for r in regions:
            sc = recheck(im, r["bbox"])
            if sc >= RECHECK_MIN:
                keep.append(r)
            else:
                skip.append(dict(bbox=r["bbox"], kind="不是人脸", real=None, score=r.get("score"), recheck=round(sc, 3)))
    except Exception as e:  # noqa: BLE001
        print(f"人脸复检出错，这张图的框全部照旧打码：{type(e).__name__}: {e}", flush=True)
        return regions
    if info is not None:
        info["skipped"] = info.get("skipped", []) + skip
    return keep


def _real_only(im, regions, info):
    """只留真人的脸；判断不了（没装 / 没下载到模型、推理出错）时原样返回（宁可多打码）。"""
    from workbench.core import face_real
    try:
        if not face_real.ensure():
            return regions
        judged = face_real.judge(im, regions)
    except Exception as e:  # noqa: BLE001
        print(f"真人判断出错，这张图的脸全部照旧打码：{type(e).__name__}: {e}", flush=True)
        return regions
    keep, skip = [], []
    for r, (p, label) in zip(regions, judged):
        if p >= face_real.REAL_MIN:
            keep.append(dict(r, real=p))
        else:
            skip.append(dict(bbox=r["bbox"], kind=label, real=p, score=r.get("score")))
    if info is not None:
        info.update(real_check=True, skipped=info.get("skipped", []) + skip)
    return keep


def clean(regions):
    """页面 / 接口传来的打码区 → 合法列表（bbox 0~1000 整数、x1<x2、y1<y2，太小的丢掉）。不合法的条目跳过。"""
    out = []
    for r in regions or []:
        if not isinstance(r, dict):
            continue
        b = r.get("bbox")
        try:
            x1, y1, x2, y2 = (max(0, min(1000, int(round(float(v))))) for v in b)
        except (TypeError, ValueError):
            continue
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        if x2 - x1 < 5 or y2 - y1 < 5:
            continue
        t = r.get("type") if r.get("type") in TYPES else "人脸"
        item = dict(bbox=[x1, y1, x2, y2], type=t, src="auto" if r.get("src") == "auto" else "manual")
        for k in ("score", "real"):
            if isinstance(r.get(k), (int, float)):
                item[k] = round(float(r[k]), 3)
        out.append(item)
    return out[:50]


def mosaic(data, regions, quality=90):
    """按打码区给图片打马赛克，返回 JPEG bytes。每个区域横向约 10 块，块再小也不小于 6 像素。"""
    from PIL import Image, ImageFilter
    im = _open(data)
    W, H = im.size
    for r in clean(regions):
        x1, y1, x2, y2 = r["bbox"]
        box = (int(x1 * W / 1000), int(y1 * H / 1000), int(round(x2 * W / 1000)), int(round(y2 * H / 1000)))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            continue
        part = im.crop(box)
        k = max(6, (box[2] - box[0]) // 10)
        small = part.resize((max(1, part.width // k), max(1, part.height // k)), Image.BILINEAR)
        im.paste(small.resize(part.size, Image.NEAREST).filter(ImageFilter.GaussianBlur(1)), box[:2])
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()
