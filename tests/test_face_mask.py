"""人脸打码：打码区校验、马赛克只改打码区、送模型前打码、批量检测写库（下载和数据库用替身）。"""
import io

import pytest

pytest.importorskip("cv2")
from PIL import Image, ImageDraw  # noqa: E402

from workbench.core import face  # noqa: E402
from workbench.services.labeling import img_label  # noqa: E402
from workbench.services.poi import face_mask  # noqa: E402


def png(w=400, h=300):
    im = Image.new("RGB", (w, h), (90, 140, 200))
    d = ImageDraw.Draw(im)
    for x in range(0, w, 8):  # 条纹：马赛克后会被抹平
        d.line([(x, 0), (x, h)], fill=(250, 250, 250), width=3)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_model_is_bundled():
    ok, why = face.available()
    assert ok, why
    assert face.MODEL.stat().st_size > 100_000


def test_clean_regions():
    got = face.clean([
        {"bbox": [500, 100, 300, 400], "type": "人脸", "src": "auto", "score": 0.91234},  # x 反了：自动排好
        {"bbox": [0, 0, 2, 2]},                          # 太小
        {"bbox": [10, 10, 1200, 90], "type": "随便写"},  # 超界截到 1000，类型不认识 → 人脸
        {"bbox": "x"}, "bad",
    ])
    assert got == [{"bbox": [300, 100, 500, 400], "type": "人脸", "src": "auto", "score": 0.912},
                   {"bbox": [10, 10, 1000, 90], "type": "人脸", "src": "manual"}]


def test_no_face_in_plain_image():
    assert face.detect(png()) == []


def test_mosaic_only_touches_region():
    data = png()
    out = Image.open(io.BytesIO(face.mosaic(data, [{"bbox": [0, 0, 500, 1000]}]))).convert("RGB")
    src = Image.open(io.BytesIO(data)).convert("RGB")
    from PIL import ImageStat
    box = (20, 20, 180, 280)
    assert max(ImageStat.Stat(out.crop(box)).stddev) < max(ImageStat.Stat(src.crop(box)).stddev) / 3  # 左半边条纹被抹平
    right = (220, 20, 380, 280)
    assert max(ImageStat.Stat(out.crop(right)).stddev) > max(ImageStat.Stat(src.crop(right)).stddev) * 0.8  # 右半边条纹还在（只差 JPEG 压缩）


def test_privacy_mask_before_model(monkeypatch):
    data = png()
    monkeypatch.setattr(face, "detect", lambda d: [{"bbox": [100, 100, 400, 600], "type": "人脸", "src": "auto", "score": 0.9}])
    out, regions = img_label.privacy_mask(data, {"ai_model": "m"})
    assert regions and out != data and out[:3] == b"\xff\xd8\xff"  # 打码后是 JPEG
    same, none = img_label.privacy_mask(data, {"face_mask": False})
    assert same == data and none == []


def test_detect_one_writes_regions(monkeypatch):
    saved = []
    monkeypatch.setattr(face_mask, "fetch", lambda url: png())
    monkeypatch.setattr(face, "detect", lambda d, **kw: [{"bbox": [1, 2, 300, 400], "type": "人脸", "src": "auto", "score": 0.8}])
    monkeypatch.setattr(face_mask.image_repo, "mask_set", lambda iid, regions, **kw: saved.append((iid, regions, kw)) or 1)
    res, regions = face_mask.detect_one(42, "http://x/a.jpg")
    assert res == "face" and saved == [(42, regions, {})]

    def dead(url):
        raise img_label.DeadImage("链接失效 HTTP 404")
    monkeypatch.setattr(face_mask, "fetch", dead)
    assert face_mask.detect_one(43, "http://x/b.jpg")[0] == "bad"
    assert saved[-1] == (43, None, {"qty": -1})  # 打不开记 -1，不反复重试

    def flaky(url):
        raise TimeoutError("timed out")
    monkeypatch.setattr(face_mask, "fetch", flaky)
    assert face_mask.detect_one(44, "http://x/c.jpg")[0] == "fail"
    assert saved[-1][0] == 43  # 网络问题不写库，下次再试


# ---------------------------------------------------------------- 只给真人的脸打码
def test_real_only_drops_statues(monkeypatch):
    """真人判断：佛像 / 雕像的脸不打码（记进 skipped），真人的照打并带上真人概率。"""
    from workbench.core import face_real
    monkeypatch.setattr(face_real, "ensure", lambda log=None: True)
    monkeypatch.setattr(face_real, "judge", lambda im, regs: [(0.85, "真人"), (0.01, "佛像")])
    regs = [{"bbox": [10, 10, 200, 300], "type": "人脸", "src": "auto", "score": 0.9}, {"bbox": [500, 100, 700, 400], "type": "人脸", "src": "auto", "score": 0.8}]
    info = {}
    keep = face._real_only(Image.new("RGB", (400, 300)), regs, info)
    assert [r["bbox"] for r in keep] == [[10, 10, 200, 300]] and keep[0]["real"] == 0.85
    assert info["real_check"] and info["skipped"] == [dict(bbox=[500, 100, 700, 400], kind="佛像", real=0.01, score=0.8)]


def test_real_only_falls_back_to_mask_all(monkeypatch):
    """判断模型用不了 / 出错：宁可多打码，全部照旧。"""
    from workbench.core import face_real
    regs = [{"bbox": [10, 10, 200, 300], "type": "人脸", "src": "auto", "score": 0.9}]
    monkeypatch.setattr(face_real, "ensure", lambda log=None: False)
    assert face._real_only(Image.new("RGB", (400, 300)), regs, {}) == regs
    monkeypatch.setattr(face_real, "ensure", lambda log=None: True)
    monkeypatch.setattr(face_real, "judge", lambda im, r: 1 / 0)
    assert face._real_only(Image.new("RGB", (400, 300)), regs, {}) == regs


def test_face_only_drops_boxes_recheck_cannot_find(monkeypatch):
    """复检：放大后找不到脸的框（栏杆、花草、发髻这类纹理误检）不打码，记进 skipped；复检出错时宁可全打。"""
    regs = [{"bbox": [10, 10, 200, 300], "type": "人脸", "src": "auto", "score": 0.9}, {"bbox": [500, 100, 700, 400], "type": "人脸", "src": "auto", "score": 0.7}]
    monkeypatch.setattr(face, "recheck", lambda im, b: 0.86 if b[0] == 10 else 0.0)
    info = {"skipped": []}
    keep = face._face_only(Image.new("RGB", (400, 300)), regs, info)
    assert keep == regs[:1]
    assert info["skipped"] == [dict(bbox=[500, 100, 700, 400], kind="不是人脸", real=None, score=0.7, recheck=0.0)]
    monkeypatch.setattr(face, "recheck", lambda im, b: 1 / 0)
    assert face._face_only(Image.new("RGB", (400, 300)), regs, {}) == regs


def test_recheck_finds_nothing_in_texture():
    """复检本身：条纹图放大后没有脸，得 0。"""
    im = Image.open(io.BytesIO(png(400, 300))).convert("RGB")
    assert face.recheck(im, [300, 300, 400, 420]) == 0.0


def test_real_text_vectors_match_prompts():
    import numpy as np
    from workbench.core import face_real
    t = np.load(face_real.TEXT)
    assert t.shape == (len(face_real.REAL) + len(face_real.FAKE), 512) and len(face_real.LABELS) == t.shape[0]


def test_real_judge_on_crops_if_model_present():
    """模型已下载时：纯色图当「脸」不该判成真人以外的高概率真人（只验证能跑、输出格式对）。"""
    from workbench.core import face_real
    if not face_real.available()[0]:
        pytest.skip("真人判断模型没下载")
    out = face_real.judge(Image.new("RGB", (400, 300), (120, 120, 120)), [{"bbox": [100, 100, 300, 400]}])
    assert len(out) == 1 and 0 <= out[0][0] <= 1 and isinstance(out[0][1], str)


def test_mosaic_follows_exif_orientation():
    """手机照片带 EXIF 方向：打码区按摆正后的图（网页上看到的样子）算，马赛克也打在摆正后的同一块上，不偏。"""
    from PIL import ImageStat
    up = Image.open(io.BytesIO(png(400, 300))).convert("RGB")
    ex = Image.Exif()
    ex[0x0112] = 6  # 显示时顺时针转 90°
    buf = io.BytesIO()
    up.transpose(Image.ROTATE_90).save(buf, "JPEG", quality=95, exif=ex)
    out = Image.open(io.BytesIO(face.mosaic(buf.getvalue(), [{"bbox": [0, 0, 500, 1000]}]))).convert("RGB")
    assert out.size == (400, 300)
    left, right = (20, 20, 180, 280), (220, 20, 380, 280)
    assert max(ImageStat.Stat(out.crop(left)).stddev) < max(ImageStat.Stat(up.crop(left)).stddev) / 3
    assert max(ImageStat.Stat(out.crop(right)).stddev) > max(ImageStat.Stat(up.crop(right)).stddev) * 0.7


def test_mask_many_prefers_manual_and_latest(monkeypatch):
    """图片库页面补小图打码用：同一张图在几个景区下各有一行，取人工改过的 / 最新的那行。"""
    from contextlib import contextmanager

    from workbench.repositories import image as image_repo
    seen = {}

    class Cur:
        def execute(self, sql, p):
            seen["sql"], seen["p"] = sql, p

        def fetchall(self):
            return [dict(image_id=7, mask_qty=1, mask_regions='[{"bbox":[1,2,30,40]}]', mask_source="auto", mask_at="2026-12-01"),
                    dict(image_id=7, mask_qty=2, mask_regions='[{"bbox":[1,2,30,40]},{"bbox":[50,50,90,90]}]', mask_source="manual", mask_at="2026-12-02"),
                    dict(image_id=8, mask_qty=0, mask_regions="[]", mask_source="auto", mask_at="2026-12-02")]

    @contextmanager
    def cursor():
        yield Cur()
    monkeypatch.setattr(image_repo, "cursor", cursor)
    got = image_repo.mask_many(["7", 8, "x", 7])
    assert seen["p"] == [7, 8] and "IN (%s,%s)" in seen["sql"]
    assert got["7"]["mask_qty"] == 2 and got["7"]["mask_source"] == "manual" and len(got["7"]["mask_regions"]) == 2
    assert got["8"]["mask_regions"] == []
    assert image_repo.mask_many([]) == {}
