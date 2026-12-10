"""数据访问层 · 点评图片：采集进度、图片入库、交付表（ODS）同步、图片查询与交付导出、打码区。"""
import hashlib
import json
import re
from workbench.core.db import DB, _jsonable, cursor, table_exists
from workbench.repositories.scenic import _filters, _parse_info, _select, confirmed_pois
from workbench.repositories.schema import PERMANENT_FAIL, C, CRAWL_TABLE, DEFAULT_CITIES, DELETED_TABLE, GRADE_ORDER, IMAGE_TABLE, ODS_AUTO_PARTITION, ODS_COORD, ODS_TABLE, POI_INFO, SCENIC_TABLE, STATUS_TABLE


# ---------------------------------------------------------------- 点评图片（景点图像识别）
# 这些原因再采也一样，算「采过了」，不自动重采


def crawled_set():
    """采过的 (景区ID, poiId)：采完的、采到过至少一页的（中途停了也算）、链接不对 / 页面没点评的。
    只有「一页都没采到的临时失败」（网络、异常、启动时中断在第一页之前）才会再采。勾「重采」可强制重采。"""
    with cursor() as cur:
        cur.execute(f"SELECT scenic_id, poi_id, status, pages_done, message FROM {CRAWL_TABLE}")
        rows = cur.fetchall()
    return {(r["scenic_id"], str(r["poi_id"])) for r in rows
            if r["status"] not in ("limited", "interrupted") and (r["status"] in ("done", "empty") or (r["pages_done"] or 0) > 0
                                             or str(r["message"] or "").startswith(PERMANENT_FAIL))}  # 疑似限流的不算采过，会重采


def crawl_today_count():
    """今天已经采过（不论结果）的 POI 数，用于每日上限。"""
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) n FROM {CRAWL_TABLE} WHERE updated_at >= CURDATE() AND status <> 'running'")
        return cur.fetchone()["n"] or 0


def restore_limited():
    """旧版把「页面没返回点评数据 / 点评列表为空 / 接口 items 为空」都记成了「无图」，其实很可能是被限流：
    改回 limited（疑似限流，待重采）。页面明确写着图片总数 0 的不动。"""
    with cursor() as cur:
        if not table_exists(cur, CRAWL_TABLE):
            return 0
        n = cur.execute(f"""UPDATE {CRAWL_TABLE} SET status = 'limited', message = CONCAT('疑似限流（旧记录「', message, '」），待重采')
                            WHERE status = 'empty' AND (message LIKE %s OR message LIKE %s OR message LIKE %s)""",
                        ("%页面没有返回点评数据%", "%页面没有点评%", "%接口返回 items 为空%"))
    return n or 0


def mark_no_image():
    """更早的版本把「没读到第一页点评」记成了失败：这多半是页面没给数据（可能被限流），改成 limited（疑似限流，待重采）。"""
    with cursor() as cur:
        if not table_exists(cur, CRAWL_TABLE):
            return 0
        n = cur.execute(f"""UPDATE {CRAWL_TABLE} SET status = 'limited', message = CONCAT('疑似限流（旧记录「', message, '」），待重采')
                            WHERE status = 'failed' AND pages_done = 0 AND message LIKE %s""", ("没读到第一页点评%",))
    return n or 0


def mark_interrupted():
    """服务 / 程序上次在采集中途被关掉：把还是 running 的记录改成 partial（采到过的页不再重采）。"""
    with cursor() as cur:
        if not table_exists(cur, CRAWL_TABLE):
            return 0
        n = cur.execute(f"""UPDATE {CRAWL_TABLE} SET status = 'partial',
                            message = CONCAT('上次运行中断（已采 ', pages_done, ' 页）') WHERE status = 'running'""")
    return n or 0


def crawl_targets(f, refresh=False, stats=None):
    """已审核通过（approval=1）的景区里，ctrip_poi_info 保留的每个 POI。默认跳过采过的（见 crawled_set）。
    stats 传一个 dict 进来会填 skipped = 因为采过而跳过的 POI 数。"""
    where, params = _filters(dict(f, status="done"))
    city_order, city_params = ((f"FIELD(s.{C['city']}, {','.join(['%s'] * len(DEFAULT_CITIES))}), ", list(DEFAULT_CITIES)) if DEFAULT_CITIES
                               else (f"s.{C['province']}, ", []))
    with cursor() as cur:
        cur.execute(f"""SELECT {_select()}, s.{POI_INFO} AS poi_info
                        FROM {SCENIC_TABLE} s LEFT JOIN {STATUS_TABLE} st ON st.scenic_id = s.{C['id']} {where}
                        AND s.{POI_INFO} IS NOT NULL AND s.{POI_INFO} <> '[]'
                        ORDER BY {city_order}s.{C['city']}, {GRADE_ORDER}, s.{C['id']}""", params + city_params)
        rows = list(cur.fetchall())
    done = set() if refresh else crawled_set()
    out, skipped = [], 0
    for r in rows:
        for p in _parse_info(r.pop("poi_info")):
            if not str(p.get("poiId", "")).isdigit() or not p.get("poiUri"):
                continue
            if (r["id"], str(p["poiId"])) in done:
                skipped += 1
                continue
            out.append(dict(scenic=r, poi=p))
    if stats is not None:
        stats["skipped"] = skipped
    return out


def crawl_get(sid, poi_id):
    with cursor() as cur:
        cur.execute(f"SELECT * FROM {CRAWL_TABLE} WHERE scenic_id=%s AND poi_id=%s", (sid, int(poi_id)))
        r = cur.fetchone()
    return _jsonable([r])[0] if r else None


def crawl_put(sid, poi_id, **kw):
    cols = ["poi_name", "poi_uri", "status", "pages_done", "total_count", "review_qty", "image_qty", "message"]
    vals = {k: kw[k] for k in cols if k in kw}
    if "message" in vals and vals["message"]:
        vals["message"] = str(vals["message"])[:500]
    names = ["scenic_id", "poi_id"] + list(vals)
    with cursor() as cur:
        cur.execute(f"""INSERT INTO {CRAWL_TABLE} ({','.join(names)}) VALUES ({','.join(['%s'] * len(names))})
                        ON DUPLICATE KEY UPDATE {', '.join(f'{k}=VALUES({k})' for k in vals) or 'scenic_id=scenic_id'}""",
                    [sid, int(poi_id)] + list(vals.values()))


IMAGE_COLS = ["record_id", "ctrip_image_id", "poi_id", "poi_name", "scenic_id", "scenic_name", "image_url", "image_thumb_url", "lon", "lat", "province", "city",
              "district", "total_count", "comment_total", "review_id", "image_id", "width", "height", "review_score",
              "review_publish_time", "review_content", "review_url", "tourist_type", "collect_time", "data_source", "is_modified"]


def image_key(url):
    """图片链接里的文件名（去掉尺寸后缀和扩展名），同一张图不同尺寸 / 不同域名得到同一个 key。
    https://dimg04.c-ctrip.com/images/0100v1200091giq9766D4_W_640_10000.jpg?proc=autoorient → 0100v1200091giq9766D4"""
    path = str(url or "").split("?", 1)[0].split("#", 1)[0].rstrip("/")
    name = path.rsplit("/", 1)[-1]
    key = re.sub(r"(_[A-Za-z]{1,3}_\d+_\d+)?(\.[A-Za-z0-9]{2,5})?$", "", name)
    return key or path


def image_num(url):
    """由图片链接算出的数字 ID（BIGINT 正数，最多 19 位）。
    SQL 里同样可算：CAST(CONV(LEFT(SHA1('<文件名>'), 16), 16, 10) AS UNSIGNED) & 9223372036854775807"""
    return int(hashlib.sha1(image_key(url).encode("utf-8")).hexdigest()[:16], 16) & 0x7FFFFFFFFFFFFFFF


def make_record_id(scenic_id, image_id):
    return f"img_{scenic_id}_{image_id}"


def images_insert(rows):
    """写入图片：先进工具自己的 scenic_poi_image（同一景区 + POI + 图片只存一条），新增的再同步写进交付表 ods_prd_poi_image_di。
    image_id / record_id 由图片链接算出，同一景区再次采集同一张图得到同一个 record_id，不会重复。返回新增条数。"""
    if not rows:
        return 0
    for r in rows:
        r["image_id"] = image_num(r["image_url"])
        r["record_id"] = make_record_id(r["scenic_id"], r["image_id"])
    uniq = {}
    for r in rows:
        uniq.setdefault((r["scenic_id"], r["poi_id"], r["image_id"]), r)
    rows = list(uniq.values())
    with cursor() as cur:
        rids = [r["record_id"] for r in rows]
        cur.execute(f"SELECT record_id FROM {IMAGE_TABLE} WHERE record_id IN ({','.join(['%s'] * len(rids))})", rids)
        have = {x["record_id"] for x in cur.fetchall()}
        cur.execute(f"SELECT record_id FROM {DELETED_TABLE} WHERE record_id IN ({','.join(['%s'] * len(rids))})", rids)
        have |= {x["record_id"] for x in cur.fetchall()}  # 人工删过的不再写回
        todo = [r for r in rows if r["record_id"] not in have]
        if not todo:
            return 0
        n = cur.executemany(f"INSERT IGNORE INTO {IMAGE_TABLE} ({','.join(IMAGE_COLS)}) VALUES ({','.join(['%s'] * len(IMAGE_COLS))})",
                            [[r.get(c) for c in IMAGE_COLS] for r in todo]) or 0
        new_rids = [r["record_id"] for r in todo]
        cur.execute(f"SELECT id FROM {IMAGE_TABLE} WHERE record_id IN ({','.join(['%s'] * len(new_rids))})", new_rids)
        new_ids = [x["id"] for x in cur.fetchall()]
    if new_ids:
        ods_sync(new_ids)
    return n


_ods_warned = False


def ods_exists():
    with cursor() as cur:
        return table_exists(cur, ODS_TABLE)


def _ensure_partitions(cur, dates):
    """交付表按 travel_date RANGE 分区；写入日期 >= 现有最大上界时，按你的命名习惯 p<上界> 追加分区。"""
    name = ODS_TABLE.replace("`", "").split(".")
    schema, table = (name[0], name[1]) if len(name) == 2 else (DB["database"], name[0])
    cur.execute("""SELECT partition_name AS n, partition_description AS d FROM information_schema.partitions
                   WHERE table_schema=%s AND table_name=%s AND partition_name IS NOT NULL""", (schema, table))
    parts = list(cur.fetchall())
    if not parts or any(str(p["d"]).upper() == "MAXVALUE" for p in parts):
        return
    top = max(int(p["d"]) for p in parts)
    from datetime import datetime as _dt, timedelta as _td
    for d in sorted(set(dates)):
        if d < top:
            continue
        lt = int((_dt.strptime(str(d), "%Y%m%d") + _td(days=1)).strftime("%Y%m%d"))
        if not ODS_AUTO_PARTITION:
            raise RuntimeError(f"{ODS_TABLE} 没有 travel_date={d} 的分区（现有上界 {top}），请先 ADD PARTITION p{lt} VALUES LESS THAN ({lt})")
        cur.execute(f"ALTER TABLE {ODS_TABLE} ADD PARTITION (PARTITION p{lt} VALUES LESS THAN ({lt}))")
        print(f"已给 {ODS_TABLE} 追加分区 p{lt} VALUES LESS THAN ({lt})", flush=True)
        top = lt


def fix_total_count(poi_id=None):
    """total_count 口径 = 该 POI 图片总量（手册 3.2.1）：页面上的图片总数拿不到或小于已采张数时，取已采张数。poi_id=None 修全部。"""
    where = "WHERE poi_id = %s" if poi_id is not None else ""
    params = [poi_id] if poi_id is not None else []
    n = 0
    with cursor() as cur:
        for t in [IMAGE_TABLE] + ([ODS_TABLE] if ods_exists() else []):
            cur.execute(f"""UPDATE {t} i JOIN (SELECT poi_id, COUNT(DISTINCT image_id) c FROM {IMAGE_TABLE} {where} GROUP BY poi_id) x ON x.poi_id = i.poi_id
                            SET i.total_count = x.c WHERE i.total_count IS NULL OR i.total_count < x.c""", params)
            n += cur.rowcount
    return n


DELIVERY_IMAGE_COLS = ["record_id", "poi_id", "poi_name", "scenic_id", "scenic_name", "image_url", "lon", "lat", "province", "city", "district",
                       "total_count", "review_id", "image_id", "width", "height", "collect_time", "data_source", "is_modified"]  # 手册字段，不含分区字段 travel_date


def images_delivery(f, per_poi_min=1, per_poi_max=0, stats=None):
    """交付用图片（真实采集数据，按校验报告 T1 调整）：手册字段（不带分区字段 travel_date）；只要「景区已审核且这个 POI 仍在它的保留列表里」的图片
    （景区 ↔ POI 强对应，核对后被取消的 POI、未审核景区的图片都不出）；每个 POI 至少 per_poi_min 张，per_poi_max=0 表示不限。
    交付表存在时从交付表读（坐标已按交付口径换算），否则从工具表读。逐 POI 产出一组行；stats 传 dict 时回填统计。"""
    src = ODS_TABLE if ods_exists() else IMAGE_TABLE
    where, params = ["record_id IS NOT NULL"], []
    for k, col in (("city", "city"), ("province", "province")):
        if f.get(k):
            where.append(f"{col} = %s")
            params.append(f[k])
    if f.get("scenic"):
        where.append("(scenic_id = %s OR scenic_name LIKE %s)")
        params += [f["scenic"], f"%{f['scenic']}%"]
    ok = confirmed_pois()
    st = stats if stats is not None else {}
    st.update(images=0, pois=0, scenics=set(), dropped_unconfirmed=0, dropped_small=0)
    import pymysql
    conn = pymysql.connect(**{**DB, "cursorclass": pymysql.cursors.SSDictCursor})
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {', '.join(DELIVERY_IMAGE_COLS)} FROM {src} WHERE {' AND '.join(where)} ORDER BY scenic_id, poi_id, review_id, image_id", params)
            buf, key = [], None

            def flush():
                if not buf:
                    return None
                if len(buf) < per_poi_min:
                    st["dropped_small"] += len(buf)
                    return None
                g = buf[:per_poi_max] if per_poi_max else list(buf)
                st["images"] += len(g)
                st["pois"] += 1
                st["scenics"].add(g[0]["scenic_id"])
                return g
            for r in cur:
                if str(r["poi_id"]) not in ok.get(str(r["scenic_id"]), ()):
                    st["dropped_unconfirmed"] += 1
                    continue
                k = (r["scenic_id"], r["poi_id"])
                if k != key:
                    g = flush()
                    if g:
                        yield g
                        if f.get("max_pois") and st["pois"] >= int(f["max_pois"]):
                            return
                    buf, key = [], k
                buf.append(r)
            g = flush()
            if g:
                yield g
    finally:
        conn.close()
        st["scenics"] = len(st["scenics"]) if isinstance(st["scenics"], set) else st["scenics"]


def ods_sync(ids=None, batch=2000):
    """把 scenic_poi_image 的记录写进交付表（主键 record_id+travel_date，重复写会被忽略）。ids=None 表示全部（补写）。"""
    global _ods_warned
    from workbench.core import geo
    if not ods_exists():
        if not _ods_warned:
            print(f"提示：交付表 {ODS_TABLE} 不存在，图片只写在 {IMAGE_TABLE}", flush=True)
            _ods_warned = True
        return 0
    cols = ["record_id", "poi_id", "poi_name", "scenic_id", "scenic_name", "image_url", "lon", "lat", "province", "city", "district",
            "total_count", "review_id", "image_id", "width", "height", "collect_time", "data_source", "is_modified", "travel_date"]
    written, offset, last = 0, 0, 0
    while True:
        with cursor() as cur:
            if ids is not None:
                chunk = ids[offset:offset + batch]
                offset += len(chunk)
                if not chunk:
                    break
                cur.execute(f"SELECT * FROM {IMAGE_TABLE} WHERE id IN ({','.join(['%s'] * len(chunk))}) AND record_id IS NOT NULL", chunk)
            else:
                cur.execute(f"SELECT * FROM {IMAGE_TABLE} WHERE id > %s AND record_id IS NOT NULL ORDER BY id LIMIT %s", (last, batch))
            rows = list(cur.fetchall())
            if not rows:
                if ids is None:
                    break
                continue
            last = rows[-1]["id"]
            out = []
            for r in rows:
                lon, lat = r["lon"], r["lat"]
                if ODS_COORD == "wgs84":
                    lon, lat = geo.gcj02_to_wgs84(lon, lat)
                ct = r["collect_time"]
                out.append([r["record_id"], r["poi_id"], r["poi_name"] or "", r["scenic_id"], r["scenic_name"] or "", r["image_url"],
                            None if lon is None else round(lon, 6), None if lat is None else round(lat, 6),
                            r["province"], r["city"], r["district"], r["total_count"], r["review_id"], r["image_id"],
                            r["width"], r["height"], ct, r["data_source"], r["is_modified"], int(ct.strftime("%Y%m%d"))])
            # record_id 由图片链接算出：交付表里已有（任意一天的分区）就不再写，再次采集不会重复
            cur.execute(f"SELECT record_id FROM {ODS_TABLE} WHERE record_id IN ({','.join(['%s'] * len(out))})", [o[0] for o in out])
            have = {x["record_id"] for x in cur.fetchall()}
            out = [o for o in out if o[0] not in have]
            if not out:
                continue
            _ensure_partitions(cur, [o[-1] for o in out])
            written += cur.executemany(f"INSERT IGNORE INTO {ODS_TABLE} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})", out) or 0
    return written


def image_stats(f=None):
    """按城市：可采 POI 数 / 已采完 / 图片数。"""
    with cursor() as cur:
        cur.execute(f"""SELECT s.{C['city']} city, COUNT(DISTINCT i.poi_id) poi_qty, COUNT(*) image_qty
                        FROM {IMAGE_TABLE} i JOIN {SCENIC_TABLE} s ON s.{C['id']} = i.scenic_id GROUP BY 1""")
        imgs = {r["city"]: r for r in cur.fetchall()}
        cur.execute(f"""SELECT status, COUNT(*) n FROM {CRAWL_TABLE} GROUP BY status""")
        crawl = {r["status"]: r["n"] for r in cur.fetchall()}
        cur.execute(f"SELECT COUNT(*) n FROM {IMAGE_TABLE}")
        total = cur.fetchone()["n"]
    return dict(image_total=total, crawl=crawl, by_city=[dict(city=k, poi_qty=v["poi_qty"], image_qty=v["image_qty"]) for k, v in imgs.items()])


IMAGE_SORTS = {"collect": "i.id DESC", "publish": "i.review_publish_time DESC, i.id DESC", "score": "i.review_score DESC, i.id DESC",
               "size": "(i.width * i.height) DESC, i.id DESC"}


MASK_FILTERS = {"face": "i.mask_qty > 0", "none": "i.mask_qty = 0", "todo": "i.mask_qty IS NULL", "bad": "i.mask_qty < 0",
                "manual": "i.mask_source = 'manual'"}  # 图片库「打码」筛选


def _image_where(scenic_id=None, poi_id=None, city=None, q=None, score_min=None, mask=None):
    where, params = [], []
    if mask in MASK_FILTERS:
        where.append(MASK_FILTERS[mask])
    if scenic_id:
        where.append("i.scenic_id=%s"); params.append(scenic_id)
    if poi_id:
        where.append("i.poi_id=%s"); params.append(int(poi_id))
    if city:
        where.append("i.city=%s"); params.append(city)
    if q:
        where.append("(i.scenic_name LIKE %s OR i.poi_name LIKE %s OR i.scenic_id=%s OR i.record_id=%s)"); params += [f"%{q}%", f"%{q}%", q, q]
    if score_min not in (None, ""):
        where.append("i.review_score >= %s"); params.append(float(score_min))
    return ("WHERE " + " AND ".join(where)) if where else "", params


def images_query(scenic_id=None, poi_id=None, limit=50, offset=0, city=None, q=None, score_min=None, sort="collect", mask=None):
    w, params = _image_where(scenic_id, poi_id, city, q, score_min, mask)
    order = IMAGE_SORTS.get(sort or "collect", IMAGE_SORTS["collect"])
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) n FROM {IMAGE_TABLE} i {w}", params)
        total = cur.fetchone()["n"]
        cur.execute(f"""SELECT i.record_id, i.poi_id, i.poi_name, i.scenic_id, i.scenic_name, i.image_url, i.image_thumb_url, i.lon, i.lat,
                        i.province, i.city, i.district, i.total_count, i.comment_total, i.review_id, i.image_id, i.ctrip_image_id,
                        i.width, i.height, i.review_score, i.review_publish_time, i.review_content, i.review_url, i.tourist_type,
                        i.collect_time, i.data_source, i.is_modified, i.mask_qty, i.mask_regions, i.mask_source, i.mask_at, c.poi_uri
                        FROM {IMAGE_TABLE} i LEFT JOIN {CRAWL_TABLE} c ON c.scenic_id = i.scenic_id AND c.poi_id = i.poi_id
                        {w} ORDER BY {order} LIMIT %s OFFSET %s""", params + [int(limit), int(offset)])
        rows = _jsonable(list(cur.fetchall()))
    for r in rows:
        r["mask_regions"] = _regions(r.get("mask_regions"))
        for k in ("image_id", "ctrip_image_id", "review_id"):  # 超过 2^53 的整数：给网页用字符串，不然 JS 会丢精度
            if r.get(k) is not None:
                r[k] = str(r[k])
    return dict(total=total, items=rows)


# ---------------------------------------------------------------- 打码区（人脸等）
def _regions(v):
    if v in (None, ""):
        return None
    try:
        v = json.loads(v) if isinstance(v, (str, bytes)) else v
    except ValueError:
        return None
    return v if isinstance(v, list) else None


def mask_get(image_id):
    """一张图的打码区：dict(mask_qty, mask_regions, mask_source, mask_at)；图不在库里返回 None。"""
    with cursor() as cur:
        cur.execute(f"""SELECT mask_qty, mask_regions, mask_source, mask_at, image_url, width, height FROM {IMAGE_TABLE}
                        WHERE image_id = %s ORDER BY (mask_source = 'manual') DESC, mask_at DESC LIMIT 1""", (int(image_id),))
        r = cur.fetchone()
    if not r:
        return None
    r = _jsonable([r])[0]
    r["mask_regions"] = _regions(r["mask_regions"])
    return r


def mask_many(image_ids):
    """一批图的打码区：{image_id: dict(mask_qty, mask_regions, mask_source, mask_at)}（图片库页面刷新小图用）。"""
    ids = sorted({int(i) for i in image_ids if str(i).isdigit()})[:500]
    if not ids:
        return {}
    with cursor() as cur:
        cur.execute(f"""SELECT image_id, mask_qty, mask_regions, mask_source, mask_at FROM {IMAGE_TABLE}
                        WHERE image_id IN ({",".join(["%s"] * len(ids))}) ORDER BY (mask_source = 'manual'), mask_at""", ids)
        rows = _jsonable(cur.fetchall())
    out = {}
    for r in rows:  # 人工改过的、最新的排在后面，覆盖前面的
        r["mask_regions"] = _regions(r["mask_regions"])
        out[str(r.pop("image_id"))] = r
    return out


def mask_set(image_id, regions, source="auto", qty=None, keep_manual=True):
    """写打码区：同一张图（image_id 相同）在各景区下的行一起改。
    regions=None 且 qty=-1 表示图片打不开；keep_manual=True 时人工改过的不覆盖（自动检测用）。返回改了几行。"""
    qty = len(regions or []) if qty is None else qty
    js = None if regions is None else json.dumps(regions, ensure_ascii=False)
    extra = " AND (mask_source IS NULL OR mask_source <> 'manual')" if keep_manual else ""
    with cursor() as cur:
        return cur.execute(f"""UPDATE {IMAGE_TABLE} SET mask_qty = %s, mask_regions = %s, mask_source = %s, mask_at = NOW()
                               WHERE image_id = %s{extra}""", (qty, js, source, int(image_id))) or 0


def mask_pending(f=None, limit=200, redo=False, after=0):
    """要检测的图：每张图（image_id）一行，按 image_id 往后翻。redo=False 只要还没检测的；人工改过的永远不自动重检。"""
    f = f or {}
    w, params = _image_where(f.get("scenic_id") or None, f.get("poi_id") or None, f.get("city") or None, f.get("q") or None, None,
                             (f.get("mask") or None) if redo else "todo")  # 重新检测时可只要某一类（如 face = 有打码区的）
    w += (" AND " if w else "WHERE ") + "(i.mask_source IS NULL OR i.mask_source <> 'manual') AND i.image_id > %s"
    with cursor() as cur:
        cur.execute(f"""SELECT i.image_id, MIN(i.image_url) image_url FROM {IMAGE_TABLE} i {w}
                        GROUP BY i.image_id ORDER BY i.image_id LIMIT %s""", params + [int(after), int(limit)])
        return list(cur.fetchall())


def mask_count(f=None, redo=False):
    f = f or {}
    w, params = _image_where(f.get("scenic_id") or None, f.get("poi_id") or None, f.get("city") or None, f.get("q") or None, None,
                             (f.get("mask") or None) if redo else "todo")  # 重新检测时可只要某一类（如 face = 有打码区的）
    w += (" AND " if w else "WHERE ") + "(i.mask_source IS NULL OR i.mask_source <> 'manual')"
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(DISTINCT i.image_id) n FROM {IMAGE_TABLE} i {w}", params)
        return cur.fetchone()["n"]


def mask_stats():
    """按图片（image_id）统计：还没检测 / 有打码区 / 没有 / 打不开 / 人工改过。"""
    with cursor() as cur:
        cur.execute(f"""SELECT COUNT(*) total, SUM(q IS NULL) todo, SUM(q > 0) face, SUM(q = 0) none, SUM(q < 0) bad, SUM(src = 'manual') manual,
                        SUM(GREATEST(COALESCE(q, 0), 0)) regions
                        FROM (SELECT image_id, MAX(mask_qty) q, MAX(mask_source) src FROM {IMAGE_TABLE} GROUP BY image_id) x""")
        r = cur.fetchone() or {}
    return {k: int(r.get(k) or 0) for k in ("total", "todo", "face", "none", "bad", "manual", "regions")}


def mask_export(f=None):
    """打码区清单（交付附带）：有打码区的图，一行一张（record_id 维度，和交付文件对得上）。"""
    f = f or {}
    w, params = _image_where(f.get("scenic_id") or None, f.get("poi_id") or None, f.get("city") or None, f.get("q") or None, None, "face")
    import pymysql
    conn = pymysql.connect(**{**DB, "cursorclass": pymysql.cursors.SSDictCursor})
    try:
        with conn.cursor() as cur:
            cur.execute(f"""SELECT i.record_id, i.image_id, i.image_url, i.width, i.height, i.mask_regions, i.mask_source, i.mask_at
                            FROM {IMAGE_TABLE} i {w} ORDER BY i.id""", params)
            for r in cur:
                r = _jsonable([r])[0]
                r["mask_regions"] = _regions(r["mask_regions"]) or []
                yield r
    finally:
        conn.close()


def image_facets(city=None, scenic_id=None, q=None, limit=200):
    """图片预览的下拉选项：有图片的景区（按城市 / 关键词），选了景区再给它的 POI。都带图片数。"""
    w, params = _image_where(None, None, city, None, None)
    if q:
        w += (" AND " if w else "WHERE ") + "(i.scenic_name LIKE %s OR i.scenic_id = %s)"
        params += [f"%{q}%", q]
    with cursor() as cur:
        cur.execute(f"""SELECT i.scenic_id id, MAX(i.scenic_name) name, MAX(i.city) city, COUNT(*) n FROM {IMAGE_TABLE} i {w}
                        GROUP BY i.scenic_id ORDER BY n DESC LIMIT %s""", params + [int(limit)])
        scenics = list(cur.fetchall())
        pois = []
        if scenic_id:
            cur.execute(f"""SELECT i.poi_id id, MAX(i.poi_name) name, COUNT(*) n FROM {IMAGE_TABLE} i WHERE i.scenic_id = %s
                            GROUP BY i.poi_id ORDER BY n DESC""", (scenic_id,))
            pois = list(cur.fetchall())
        cur.execute(f"SELECT i.city, COUNT(*) n FROM {IMAGE_TABLE} i GROUP BY i.city ORDER BY n DESC")
        cities = list(cur.fetchall())
    return dict(scenics=_jsonable(scenics), pois=_jsonable(pois), cities=_jsonable(cities))


def crawl_query(status=None, q=None, offset=0, limit=50):
    """图片采集页：每个 POI 的采集记录（状态、页数、图片数、停止原因），最近更新的在前。"""
    where, params = [], []
    if status:
        where.append("c.status=%s"); params.append(status)
    if q:
        where.append("(c.poi_name LIKE %s OR c.scenic_id=%s OR c.poi_id=%s)")
        params += [f"%{q}%", q, int(q) if str(q).isdigit() else -1]
    w = ("WHERE " + " AND ".join(where)) if where else ""
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) n FROM {CRAWL_TABLE} c {w}", params)
        total = cur.fetchone()["n"]
        cur.execute(f"""SELECT c.scenic_id, c.poi_id, c.poi_name, c.poi_uri, c.status, c.pages_done, c.total_count, c.review_qty,
                        c.image_qty, c.message, c.updated_at FROM {CRAWL_TABLE} c {w}
                        ORDER BY c.updated_at DESC, c.scenic_id, c.poi_id LIMIT %s OFFSET %s""", params + [int(limit), int(offset)])
        rows = list(cur.fetchall())
        ids = sorted({r["scenic_id"] for r in rows})
        names = {}
        if ids:
            cur.execute(f"""SELECT s.{C['id']} id, s.{C['name']} name, s.{C['city']} city FROM {SCENIC_TABLE} s
                            WHERE s.{C['id']} IN ({','.join(['%s'] * len(ids))})""", ids)
            names = {x["id"]: x for x in cur.fetchall()}
    for r in rows:
        n = names.get(r["scenic_id"]) or {}
        r["scenic_name"], r["city"] = n.get("name"), n.get("city")
    return dict(total=total, items=_jsonable(rows))


def images_delete(record_ids, by=None):
    """删除图片：从工具的图片表和交付表里删掉，并记进 scenic_poi_image_deleted（之后重采也不会写回）。返回各表删除条数。"""
    ids = sorted({str(x) for x in record_ids or [] if x})
    if not ids:
        return dict(deleted=0, ods_deleted=0)
    ph = ",".join(["%s"] * len(ids))
    with cursor() as cur:
        cur.execute(f"SELECT record_id, scenic_id, poi_id, image_url FROM {IMAGE_TABLE} WHERE record_id IN ({ph})", ids)
        rows = list(cur.fetchall())
        found = {r["record_id"] for r in rows}
        cur.executemany(f"INSERT IGNORE INTO {DELETED_TABLE} (record_id, scenic_id, poi_id, image_url, deleted_by) VALUES (%s, %s, %s, %s, %s)",
                        [(r["record_id"], r["scenic_id"], r["poi_id"], r["image_url"], by) for r in rows]
                        + [(x, None, None, None, by) for x in ids if x not in found])
        n = cur.execute(f"DELETE FROM {IMAGE_TABLE} WHERE record_id IN ({ph})", ids) or 0
        m = 0
        if table_exists(cur, ODS_TABLE):
            m = cur.execute(f"DELETE FROM {ODS_TABLE} WHERE record_id IN ({ph})", ids) or 0
    return dict(deleted=n, ods_deleted=m)
