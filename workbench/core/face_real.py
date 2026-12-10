"""真人判断：人脸检测（YuNet）只认「长得像脸」，佛像、石像、蜡像、雕塑、壁画也会被框出来。
这里用 CLIP（OpenAI ViT-B/32 图像编码器，MIT 许可，本地 onnxruntime 跑，CPU 即可，不调 AI、人脸不出本机）
把每张脸连同周围一圈截出来，和「真人的脸」「佛像」「蜡像」「石像」…这些文字描述比相似度，算出是真人的概率。

- 文字描述的向量预先算好放在仓库里（models/face_real_text.npy，和下面 REAL + FAKE 的顺序一一对应），运行时只要图像编码器。
- 图像编码器 88 MB，不进仓库：第一次用时自动下载到 models/（先 HF 镜像、再 HF 官方，sha256 校验），也可以手动下载放进去
  （python run.py faces --get-model）。下载不了 / 没装 onnxruntime 时不判断，所有检测到的脸照旧都打码（宁可多打）。
- 宁可多打码，不漏真人：真人概率低于 REAL_MIN 才算「不是真人」不打码。实测佛像、石雕、木雕 < 0.1，真人 ≥ 0.3。
"""
import hashlib
import os
import threading
import time
import urllib.request
from pathlib import Path

DIR = Path(__file__).resolve().parents[1] / "models"
MODEL = DIR / "clip_vit_b32_vision_quantized.onnx"
TEXT = DIR / "face_real_text.npy"
REV = "6b7c523703ae26e39be4b03774966f8571c7f523"  # Xenova/clip-vit-base-patch32 的固定版本
SHA256 = "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"
PATH = f"Xenova/clip-vit-base-patch32/resolve/{REV}/onnx/vision_model_quantized.onnx"
MIRRORS = ("https://hf-mirror.com", "https://huggingface.co")  # 环境变量 HF_ENDPOINT 有值时先用它
VERSION = "clip-b32-v2"  # 判断口径改了就加一：之前自动打码过的图会按新口径重新检测一次。v2 加了复检（core/face.py recheck）
REAL_MIN = 0.2

REAL = ["a photo of a real person's face", "a candid photo of a tourist's face", "a close-up photo of a living human face", "a selfie of a person",
        "a photo of a child's face", "a photo of an old man's face"]
FAKE = ["a photo of a buddha statue's face", "a photo of a stone statue's face", "a photo of a bronze statue's face", "a photo of a golden buddha face",
        "a photo of a wax figure in a wax museum", "a photo of a wooden carving of a face", "a photo of a marble sculpture's face", "a photo of a clay figurine",
        "a photo of a stone relief carving", "a photo of a painting of a person", "a photo of a mural", "a photo of a cartoon character",
        "a photo of a mannequin", "a photo of a terracotta warrior", "a photo of a temple deity statue", "a photo of a mask"]
LABELS = ["真人"] * len(REAL) + ["佛像", "石像", "铜像", "佛像", "蜡像", "木雕", "雕塑", "泥塑", "浮雕", "画像", "壁画", "卡通", "假人模特", "兵马俑", "神像", "面具"]

_lock = threading.Lock()
_sess = None
_text = None
_fail = dict(at=0.0, why="")
MEAN = (0.48145466, 0.4578275, 0.40821073)
STD = (0.26862954, 0.26130258, 0.27577711)


def _have_ort():
    try:
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def available():
    """(能用, 不能用的原因)。"""
    if not _have_ort():
        return False, "没装 onnxruntime（pip install -r requirements.txt）"
    if not TEXT.exists():
        return False, f"文字向量文件不在：{TEXT}"
    if not MODEL.exists():
        return False, "真人判断模型还没下载" + (f"（上次下载失败：{_fail['why']}）" if _fail["why"] else "（第一次检测时自动下载，约 88 MB）")
    return True, ""


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def download(log=print, force=False):
    """下载图像编码器到 models/（校验 sha256）。成功返回 True；都下载不了返回 False（原因记在 available() 里）。"""
    if MODEL.exists() and not force:
        return True
    bases = [b.rstrip("/") for b in (os.environ.get("HF_ENDPOINT"), *MIRRORS) if b]
    tmp = MODEL.with_suffix(".part")
    with _lock:
        if MODEL.exists() and not force:
            return True
        for base in dict.fromkeys(bases):
            url = f"{base}/{PATH}"
            try:
                log(f"下载真人判断模型（约 88 MB）：{base} …")
                req = urllib.request.Request(url, headers={"User-Agent": "llm-data-workbench"})
                with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                if _sha(tmp) != SHA256:
                    raise ValueError("文件校验不对（sha256 不符）")
                tmp.replace(MODEL)
                _fail.update(at=0.0, why="")
                log(f"真人判断模型已下载：{MODEL.name}")
                return True
            except Exception as e:  # noqa: BLE001  换下一个地址
                _fail.update(at=time.time(), why=f"{type(e).__name__}: {str(e)[:80]}")
                log(f"  {base} 下载失败：{_fail['why']}")
                tmp.unlink(missing_ok=True)
    return False


def ensure(log=print):
    """要用之前调：没下载就下载一次（失败后 1 小时内不重试）。返回能不能用。"""
    if available()[0]:
        return True
    if not _have_ort() or not TEXT.exists() or time.time() - _fail["at"] < 3600:
        return False
    return download(log) and available()[0]


def _load():
    global _sess, _text
    if _sess is None:
        with _lock:
            if _sess is None:
                import numpy as np
                import onnxruntime as ort
                so = ort.SessionOptions()
                so.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
                so.log_severity_level = 3
                _text = np.load(TEXT).astype("float32")
                _sess = ort.InferenceSession(str(MODEL), so, providers=["CPUExecutionProvider"])
    return _sess, _text


def _prep(im):
    import numpy as np
    from PIL import Image
    im = im.convert("RGB")
    w, h = im.size
    s = 224 / min(w, h)
    im = im.resize((max(224, round(w * s)), max(224, round(h * s))), Image.BICUBIC)
    w, h = im.size
    left, top = (w - 224) // 2, (h - 224) // 2
    a = (np.asarray(im.crop((left, top, left + 224, top + 224)), dtype=np.float32) / 255 - np.array(MEAN, dtype=np.float32)) / np.array(STD, dtype=np.float32)
    return a.transpose(2, 0, 1)


def crop(im, bbox):
    """打码区（0~1000）→ 以它为中心、边长 2 倍的方形截图（带上周围：底座、背景、身体，判断更准）。"""
    W, H = im.size
    x1, y1, x2, y2 = (v / 1000 for v in bbox)
    cx, cy, half = (x1 + x2) / 2 * W, (y1 + y2) / 2 * H, max((x2 - x1) * W, (y2 - y1) * H)
    return im.crop((max(0, int(cx - half)), max(0, int(cy - half)), min(W, int(cx + half)), min(H, int(cy + half))))


def judge(im, regions):
    """每个打码区 → (真人概率, 最像的类别)。im 是 PIL.Image（已按 EXIF 摆正）。"""
    import numpy as np
    if not regions:
        return []
    sess, text = _load()
    x = np.stack([_prep(crop(im, r["bbox"])) for r in regions])
    e = sess.run(None, {sess.get_inputs()[0].name: x})[0]
    e = e / np.linalg.norm(e, axis=1, keepdims=True)
    lg = 100 * e @ text.T
    p = np.exp(lg - lg.max(1, keepdims=True))
    p /= p.sum(1, keepdims=True)
    out = []
    for row in p:
        pr = float(row[:len(REAL)].sum())
        k = int(np.argmax(row[len(REAL):])) + len(REAL)
        out.append((round(pr, 3), "真人" if pr >= REAL_MIN else LABELS[k]))
    return out
