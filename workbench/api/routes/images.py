"""接口层 · 点评图片：图片查询 / 删除、筛选项、采集记录、交付导出、人脸打码。"""
import asyncio
import json
import time
from fastapi import Body, HTTPException
from fastapi.responses import Response, StreamingResponse
from workbench.core import face
from workbench.repositories import image as image_repo
from workbench.services.poi import face_mask



def register(app, svc):
    @app.get("/api/images/delivery")
    def images_delivery(fmt: str = "csv", city: str = "", province: str = "", scenic: str = "", per_poi_min: int = 1, per_poi_max: int = 0, max_pois: int = 0):
        """图片交付文件（手册字段，不含分区字段 travel_date）：只要已审核景区当前保留的 POI 的图片（景区 ↔ POI 强对应）；
        每个 POI 至少 per_poi_min 张，per_poi_max=0 不限（真实数据不截断）。"""
        import csv as _csv
        import io
        f = dict(city=city, province=province, scenic=scenic, max_pois=max_pois)
        lo, hi = max(1, per_poi_min), (max(per_poi_min, per_poi_max) if per_poi_max else 0)

        def gen():
            if fmt == "jsonl":
                for group in image_repo.images_delivery(f, lo, hi):
                    yield "".join(json.dumps({k: (str(v) if hasattr(v, "isoformat") else v) for k, v in r.items()}, ensure_ascii=False, default=str) + "\n"
                                  for r in group)
                return
            buf = io.StringIO()
            w = _csv.writer(buf)
            w.writerow(image_repo.DELIVERY_IMAGE_COLS)
            yield "\ufeff" + buf.getvalue()
            for group in image_repo.images_delivery(f, lo, hi):
                buf = io.StringIO()
                w = _csv.writer(buf)
                for r in group:
                    w.writerow([r[c] for c in image_repo.DELIVERY_IMAGE_COLS])
                yield buf.getvalue()
        ext = "jsonl" if fmt == "jsonl" else "csv"
        return StreamingResponse(gen(), media_type="text/csv; charset=utf-8" if ext == "csv" else "application/json; charset=utf-8",
                                 headers={"Content-Disposition": f"attachment; filename=poi_image_delivery_{time.strftime('%Y%m%d_%H%M%S')}.{ext}"})

    @app.get("/api/images/delivery/stats")
    def images_delivery_stats(city: str = "", province: str = "", scenic: str = "", per_poi_min: int = 1):
        """交付导出前看量级：多少景区、多少 POI、多少张；因 POI 未确认（景区未审核 / POI 已取消）被排除的张数。"""
        st = {}
        for _ in image_repo.images_delivery(dict(city=city, province=province, scenic=scenic), max(1, per_poi_min), 0, stats=st):
            pass
        return st

    @app.get("/api/images")
    def images(scenic_id: str = "", poi_id: str = "", city: str = "", q: str = "", score_min: str = "", sort: str = "collect",
               limit: int = 60, offset: int = 0, mask: str = ""):
        return image_repo.images_query(scenic_id or None, poi_id or None, min(max(limit, 1), 500), max(offset, 0), city or None, q or None,
                               score_min or None, sort, mask or None)

    # ---------------- 人脸打码：检测任务、打码区读写、打码后的图
    svc.faces = face_mask.Runner(svc.prefs)
    svc.faces.ensure_thread()

    def _image_id(payload_or_v):
        v = payload_or_v.get("image_id") if isinstance(payload_or_v, dict) else payload_or_v
        if not str(v or "").isdigit():
            raise HTTPException(400, "缺 image_id")
        return int(v)

    @app.get("/api/faces")
    def faces_state():
        """检测任务状态 + 全库统计（按图片计）。"""
        return dict(svc.faces.public(), stats=image_repo.mask_stats())

    @app.post("/api/faces/start")
    def faces_start(payload: dict = Body(default={})):
        """检测人脸：{city, scenic_id, poi_id, q, redo}。redo=false 只检测还没检测的；人工改过的永远不重检。"""
        f = {k: str(payload.get(k) or "") for k in ("city", "scenic_id", "poi_id", "q")}
        scope = " · ".join(x for x in (f["city"], payload.get("scope_name") or f["scenic_id"], f["poi_id"] and f"POI {f['poi_id']}", f["q"]) if x) or "全部"
        try:
            return svc.faces.start(f, bool(payload.get("redo")), scope)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    @app.post("/api/faces/stop")
    def faces_stop():
        return svc.faces.stop()

    @app.post("/api/images/mask")
    def mask_save(payload: dict = Body(...)):
        """人工保存打码区：{image_id, regions:[{bbox:[x1,y1,x2,y2](0~1000), type}]}。空列表 = 这张图不用打码。"""
        iid = _image_id(payload)
        regions = face.clean(payload.get("regions"))
        n = image_repo.mask_set(iid, regions, source="manual", keep_manual=False)
        if not n:
            raise HTTPException(404, "图片不在库里")
        return image_repo.mask_get(iid)

    @app.post("/api/images/mask/detect")
    async def mask_detect(payload: dict = Body(...)):
        """立即检测这一张（覆盖之前的，包括人工改过的）。"""
        iid = _image_id(payload)
        cur = image_repo.mask_get(iid)
        if not cur:
            raise HTTPException(404, "图片不在库里")
        ok, why = face.available()
        if not ok:
            raise HTTPException(503, why)
        image_repo.mask_set(iid, cur["mask_regions"], source="auto", qty=cur["mask_qty"], keep_manual=False)  # 先去掉 manual 标记
        res, info = await asyncio.to_thread(face_mask.detect_one, iid, cur["image_url"])
        if res == "fail":
            raise HTTPException(502, info)
        return dict(image_repo.mask_get(iid), result=res)

    @app.post("/api/images/masks")
    def masks_of(payload: dict = Body(...)):
        """一批图当前的打码区：{"image_ids": [...]} → {image_id: {mask_qty, mask_regions, mask_source, mask_at}}。
        图片库页面用它把后台刚检测完的小图补上打码，不用整页重载。"""
        return image_repo.mask_many(payload.get("image_ids") or [])

    @app.get("/api/images/masked")
    async def masked_image(image_id: str = ""):
        """打码后的图（JPEG）：按库里的打码区打马赛克；没有打码区的原样转成 JPEG。"""
        iid = _image_id(image_id)
        cur = image_repo.mask_get(iid)
        if not cur:
            raise HTTPException(404, "图片不在库里")
        try:
            data = await asyncio.to_thread(face_mask.fetch, cur["image_url"])
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"原图下载失败：{type(e).__name__}: {e}") from e
        out = await asyncio.to_thread(face.mosaic, data, cur["mask_regions"] or [])
        return Response(out, media_type="image/jpeg", headers={"Content-Disposition": f"inline; filename=masked_{iid}.jpg", "Cache-Control": "no-store"})

    @app.get("/api/images/masks.jsonl")
    def masks_export(city: str = "", scenic_id: str = "", poi_id: str = "", q: str = ""):
        """打码区清单（交付附带）：有打码区的图一行一条，record_id 和交付文件对得上。"""
        f = dict(city=city, scenic_id=scenic_id, poi_id=poi_id, q=q)

        def gen():
            for r in image_repo.mask_export(f):
                yield json.dumps(r, ensure_ascii=False, default=str) + "\n"
        return StreamingResponse(gen(), media_type="application/json; charset=utf-8",
                                 headers={"Content-Disposition": f"attachment; filename=poi_image_masks_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"})

    @app.post("/api/images/delete")
    def images_delete(payload: dict = Body(...)):
        """删除图片：{"record_ids": [...]}。从图片表和交付表删除，并记下来（重采也不会写回）。"""
        ids = payload.get("record_ids") or []
        if not isinstance(ids, list) or len(ids) > 5000:
            raise HTTPException(400, "record_ids 需要是列表，一次最多 5000 条")
        return image_repo.images_delete(ids, by=svc.prefs.get("reviewer") or "web")

    @app.get("/api/image_facets")
    def image_facets(city: str = "", scenic_id: str = "", q: str = ""):
        """图片预览的下拉选项：有图片的城市、景区（带图片数），选了景区再给它的 POI。"""
        return image_repo.image_facets(city or None, scenic_id or None, q or None)

    @app.get("/api/crawl_records")
    def crawl_records(status: str = "", q: str = "", limit: int = 50, offset: int = 0):
        return image_repo.crawl_query(status or None, q or None, max(offset, 0), min(max(limit, 1), 200))
