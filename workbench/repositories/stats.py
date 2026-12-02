"""数据访问层 · 总览统计（审核 + 采集）。"""
from workbench.core.db import cursor, table_exists
from workbench.repositories.image import crawl_targets, crawled_set
from workbench.repositories.scenic import _filters, cities
from workbench.repositories.schema import C, CRAWL_TABLE, IMAGE_TABLE, ODS_TABLE, SCENIC_TABLE, STATUS_TABLE


def overview():
    """总览页：审核、自动通过、图片采集的汇总和分城市数据。"""
    cs = cities()
    with cursor() as cur:
        where, params = _filters(dict(status="done"))
        cur.execute(f"""SELECT COUNT(*) n, CAST(SUM(st.note LIKE %s) AS SIGNED) auto_n, CAST(SUM(st.note LIKE %s) AS SIGNED) ai_n
                        FROM {SCENIC_TABLE} s LEFT JOIN {STATUS_TABLE} st ON st.scenic_id = s.{C['id']} {where}""",
                    ["自动审核%", "AI审核%"] + params)
        r = cur.fetchone()
        approved, auto_n, ai_n = r["n"] or 0, r["auto_n"] or 0, r["ai_n"] or 0
        cur.execute(f"SELECT status, COUNT(*) n FROM {CRAWL_TABLE} GROUP BY status")
        crawl = {x["status"]: x["n"] for x in cur.fetchall()}
        cur.execute(f"""SELECT city, COUNT(*) images, COUNT(DISTINCT poi_id) pois FROM {IMAGE_TABLE} GROUP BY city""")
        img_city = {x["city"]: x for x in cur.fetchall()}
        cur.execute(f"SELECT COUNT(*) n FROM {IMAGE_TABLE}")
        images = cur.fetchone()["n"]
        ods = None
        if table_exists(cur, ODS_TABLE):
            cur.execute(f"SELECT COUNT(*) n FROM {ODS_TABLE}")
            ods = cur.fetchone()["n"]
    allt = crawl_targets({}, refresh=True)
    crawlable = len(allt)
    got = crawled_set()
    per = {}
    for t in allt:
        k = t["scenic"]["id"]
        a, b = per.get(k, (0, 0))
        per[k] = (a + 1, b + ((k, str(t["poi"]["poiId"])) in got))
    scenics_collected = sum(1 for a, b in per.values() if a == b)
    scenics_partial = sum(1 for a, b in per.values() if 0 < b < a)
    total = sum(int(c["n"] or 0) for c in cs)
    skipped = sum(int(c.get("skipped") or 0) for c in cs)
    return dict(total=total, approved=approved, auto_approved=auto_n, ai_approved=ai_n, manual_approved=approved - auto_n - ai_n, skipped=skipped,
                todo=total - approved - skipped, crawl=crawl, crawlable_pois=crawlable,
                scenics_with_pois=len(per), scenics_collected=scenics_collected, scenics_partial=scenics_partial, images=images, ods_rows=ods,
                ods_table=ODS_TABLE.replace("`", ""), cities=[dict(c, images=int((img_city.get(c["city"]) or {}).get("images") or 0),
                                                                   pois=int((img_city.get(c["city"]) or {}).get("pois") or 0)) for c in cs])
