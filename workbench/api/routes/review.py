"""接口层 · 景区核对：总览统计、景区表、核对结果导出、景区详情。"""
import time
from fastapi import HTTPException
from fastapi.responses import Response
from workbench.repositories import image as image_repo
from workbench.repositories import scenic as scenic_repo
from workbench.repositories import stats as stats_repo



def register(app, svc):
    @app.get("/api/overview")
    def overview():
        return stats_repo.overview()

    @app.get("/api/stats")
    def stats():
        return dict(cities=scenic_repo.cities(), images=image_repo.image_stats())

    @app.get("/api/scenic_table")
    def scenic_table(city: str = "", grade: str = "", status: str = "all", q: str = "", limit: int = 50, offset: int = 0):
        return scenic_repo.scenic_table(dict(city=city, grade=grade, status=status, q=q), max(offset, 0), min(max(limit, 1), 200))

    @app.get("/api/export.csv")
    def export_csv():
        import csv
        import io
        rows = scenic_repo.export_rows()
        buf = io.StringIO()
        buf.write("\ufeff")
        cols = ["scenic_id", "scenic_name", "city_name", "approval", "kept_qty", "ctrip_poi_id_list", "ctrip_poi_name_list", "ctrip_poi_info", "note"]
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
        return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=scenic_ctrip_poi_mapping_{time.strftime('%Y%m%d')}.csv"})

    @app.get("/api/scenic/{scenic_id}")
    def scenic(scenic_id: str):
        try:
            d = scenic_repo.scenic_detail(scenic_id)
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        return dict(scenic=d["scenic"], status=d["status"], kept=d["kept"])
