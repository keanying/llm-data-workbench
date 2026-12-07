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
    monkeypatch.setattr(face, "detect", lambda d: [{"bbox": [1, 2, 300, 400], "type": "人脸", "src": "auto", "score": 0.8}])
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
