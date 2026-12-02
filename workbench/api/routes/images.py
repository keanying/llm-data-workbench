"""接口层 · 点评图片：图片查询 / 删除、筛选项、采集记录、交付导出。"""
import json
import time
from fastapi import Body, HTTPException
from fastapi.responses import StreamingResponse
from workbench.repositories import image as image_repo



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
               limit: int = 60, offset: int = 0):
        return image_repo.images_query(scenic_id or None, poi_id or None, min(max(limit, 1), 500), max(offset, 0), city or None, q or None,
                               score_min or None, sort)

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
