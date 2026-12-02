"""数据访问层 · 客户景区表与核对：景区列表 / 详情、保留的携程 POI、核对状态、搜索 / 地址 / AI 缓存。"""
import json
import pymysql
from workbench.core.db import DB, _jsonable, cursor, table_exists
from workbench.repositories.schema import PERMANENT_FAIL, ADDR_TABLE, AI_TABLE, APPROVAL, APPROVED, C, CACHE_TABLE, CANDIDATE_TABLE, CRAWL_TABLE, DEFAULT_CITIES, GRADE_ORDER, IMAGE_TABLE, MASTER_TABLE, POI_INFO, SCENIC_TABLE, STATUS_TABLE


def _parse_info(text):
    if not text:
        return []
    try:
        v = json.loads(text)
        return [x for x in v if isinstance(x, dict) and x.get("poiId") not in (None, "")] if isinstance(v, list) else []
    except Exception:
        return []


def _num(v):
    try:
        f = float(v)
        return round(f, 7) if f == f else None
    except (TypeError, ValueError):
        return None


def _poi_obj(poi_id, name, uri, addr=None, lat=None, lon=None):
    """ctrip_poi_info 里的一项。坐标为携程返回的 GCJ02（与携程主档一致）。"""
    pid = str(poi_id).strip()
    return {"poiId": int(pid) if pid.isdigit() else pid, "poiName": name or "", "poiUri": uri or "",
            "addr": addr or "", "lat": _num(lat), "lon": _num(lon)}


def _fill_missing(objs):
    """addr / lat / lon 缺的，用携程主档、详情页地址缓存补。返回补了几项。"""
    need = [o for o in objs if not o.get("addr") or o.get("lat") is None or o.get("lon") is None]
    if not need:
        return 0
    info = lookup_addresses([o["poiId"] for o in need], [])
    n = 0
    for o in need:
        h = info.get(f"poi:{o['poiId']}") or {}
        changed = False
        if not o.get("addr") and h.get("address"):
            o["addr"] = h["address"]; changed = True
        if o.get("lat") is None and h.get("lat") is not None and o.get("lon") is None and h.get("lng") is not None:
            o["lat"], o["lon"] = _num(h["lat"]), _num(h["lng"]); changed = True
        n += changed
    return n


def _normalize(lst):
    """旧数据统一成 poiId/poiName/poiUri/addr/lat/lon 六个键。"""
    return [_poi_obj(x.get("poiId"), x.get("poiName"), x.get("poiUri"), x.get("addr"), x.get("lat"), x.get("lon")) for x in lst]


def cities():
    """各城市景区数 / 已审核数；设置了 CITIES 时只返回这些城市（按 CITIES 的顺序）。"""
    where, params = "", []
    if DEFAULT_CITIES:
        where = f"WHERE s.{C['city']} IN ({','.join(['%s'] * len(DEFAULT_CITIES))})"
        params = DEFAULT_CITIES
    with cursor() as cur:
        cur.execute(f"""SELECT s.{C['province']} province, s.{C['city']} city, COUNT(*) n,
                        CAST(SUM({APPROVED}) AS SIGNED) reviewed,
                        CAST(SUM(NOT {APPROVED} AND st.status = 'skip') AS SIGNED) skipped
                        FROM {SCENIC_TABLE} s LEFT JOIN {STATUS_TABLE} st ON st.scenic_id = s.{C['id']}
                        {where} GROUP BY 1,2 ORDER BY n DESC""", params)
        rows = list(cur.fetchall())
    if DEFAULT_CITIES:
        order = {c: i for i, c in enumerate(DEFAULT_CITIES)}
        rows.sort(key=lambda r: order.get(r["city"], 99))
    else:  # 全国模式：按省、再按市（和待核对列表的顺序一致）
        rows.sort(key=lambda r: (r["province"] or "", r["city"] or ""))
    return rows


def _filters(f):
    where, params = [], []
    cities_ = [c for c in (f.get("city") or "").split(",") if c] or ([] if f.get("scenic_id") else DEFAULT_CITIES)
    if cities_:
        where.append(f"s.{C['city']} IN ({','.join(['%s'] * len(cities_))})"); params += cities_
    if f.get("province"):
        where.append(f"s.{C['province']} = %s"); params.append(f["province"])
    if f.get("grade"):
        g = [x for x in f["grade"].split(",") if x]
        where.append(f"s.{C['grade']} IN ({','.join(['%s'] * len(g))})"); params += g
    st = f.get("status") or "todo"
    if st == "todo":
        where.append(f"NOT {APPROVED} AND (st.status IS NULL OR st.status <> 'skip')")
    elif st == "done":
        where.append(APPROVED)
    elif st == "skip":
        where.append(f"NOT {APPROVED} AND st.status = 'skip'")
    elif st == "auto":  # 自动审核通过的（备注以「自动审核」开头），供抽查
        where.append(f"{APPROVED} AND st.note LIKE %s"); params.append("自动审核%")
    elif st == "ai":  # AI 判断通过的（备注以「AI审核」开头），等人最后复核
        where.append(f"{APPROVED} AND st.note LIKE %s"); params.append("AI审核%")
    if f.get("scenic_id"):
        where.append(f"s.{C['id']} = %s"); params.append(f["scenic_id"])
    if f.get("q"):
        where.append(f"(s.{C['name']} LIKE %s OR s.{C['alias']} LIKE %s OR s.{C['id']} = %s)")
        params += [f"%{f['q']}%", f"%{f['q']}%", f["q"]]
    return ("WHERE " + " AND ".join(where)) if where else "", params


def _select():
    return ", ".join(f"s.{v} AS `{k}`" for k, v in C.items())


def scenic_list(f, offset=0, limit=200, start_todo=False):
    """核对列表。start_todo=True：从当前排序里第一个还没审核（approval<>1）的景区开始返回（offset 改成它的位置），
    「全部」等筛选下也不用从第一条翻起；total 仍是筛选范围内的总数，另给出其中已审核 / 未审核的数量。"""
    where, params = _filters(f)
    base = f"FROM {SCENIC_TABLE} s LEFT JOIN {STATUS_TABLE} st ON st.scenic_id = s.{C['id']} {where}"
    # 城市按 CITIES 的顺序依次排（一个城市跑完再下一个），城市内 5A→4A→…；全国模式按省、再按市依次跑
    city_order, city_params = ((f"FIELD(s.{C['city']}, {','.join(['%s'] * len(DEFAULT_CITIES))}), ", list(DEFAULT_CITIES)) if DEFAULT_CITIES
                               else (f"s.{C['province']}, ", []))
    order = f"ORDER BY {city_order}s.{C['city']}, {GRADE_ORDER}, s.{C['id']}"
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) n, CAST(SUM({APPROVED}) AS SIGNED) ok {base}", params)
        r = cur.fetchone()
        total, approved = r["n"] or 0, r["ok"] or 0
        if start_todo:
            cur.execute(f"SELECT COALESCE(s.{APPROVAL}, 0) a {base} {order}", params + city_params)
            flags = [x["a"] for x in cur.fetchall()]
            offset = next((i for i, a in enumerate(flags) if int(a or 0) != 1), 0)
        cur.execute(f"""SELECT {_select()}, COALESCE(s.{APPROVAL}, 0) approval, st.status, st.note
                        {base} {order} LIMIT %s OFFSET %s""", params + city_params + [int(limit), int(offset)])
        return dict(total=total, approved=approved, unapproved=total - approved, offset=offset, items=list(cur.fetchall()))


def scenic_detail(sid):
    with cursor() as cur:
        cur.execute(f"SELECT {_select()}, s.{POI_INFO} AS poi_info, COALESCE(s.{APPROVAL}, 0) AS approval FROM {SCENIC_TABLE} s WHERE s.{C['id']}=%s", (sid,))
        s = cur.fetchone()
        if not s:
            raise KeyError(f"景区不存在: {sid}")
        kept = _parse_info(s.pop("poi_info"))
        cur.execute(f"SELECT status, note, reviewer, updated_at FROM {STATUS_TABLE} WHERE scenic_id=%s", (sid,))
        st = cur.fetchone()
        cands = []
        if table_exists(cur, CANDIDATE_TABLE):
            cur.execute(f"SELECT * FROM {CANDIDATE_TABLE} WHERE scenic_id=%s ORDER BY FIELD(confidence,'高','中','低'), image_qty DESC", (sid,))
            cands = list(cur.fetchall())
    _jsonable([st] + cands)
    return dict(scenic=s, status=st, candidates=cands, kept=kept)


def _poi_from_business(cur, biz):
    """只有景点ID(businessId) 时，从携程主档/候选表补 poiId。"""
    for t, col in ((MASTER_TABLE, "ctrip_poi_id"), (CANDIDATE_TABLE, "ctrip_poi_id")):
        if table_exists(cur, t):
            cur.execute(f"SELECT {col} AS p FROM {t} WHERE ctrip_business_id=%s LIMIT 1", (biz,))
            r = cur.fetchone()
            if r and r["p"]:
                return r["p"]
    return None


def set_poi(d):
    """保留 / 取消保留一个携程 POI：直接改客户景区表的 ctrip_poi_info（JSON 数组），返回最新列表。"""
    sid = d.get("scenic_id")
    if not sid:
        raise ValueError("scenic_id 必填")
    conn = pymysql.connect(**{**DB, "autocommit": False})
    try:
        with conn.cursor() as cur:
            poi = d.get("poiId")
            if not poi and d.get("businessId"):
                poi = _poi_from_business(cur, d["businessId"])
            if not poi:
                raise ValueError("这条结果没有 poiId，无法保存")
            cur.execute(f"SELECT {POI_INFO} AS v FROM {SCENIC_TABLE} WHERE {C['id']}=%s FOR UPDATE", (sid,))
            row = cur.fetchone()
            if row is None:
                raise KeyError(f"景区不存在: {sid}")
            lst = _normalize(_parse_info(row["v"]))
            idx = next((i for i, x in enumerate(lst) if str(x["poiId"]) == str(poi)), None)
            if not d.get("keep"):
                if idx is not None:
                    lst.pop(idx)
            else:
                new = _poi_obj(poi, d.get("poiName"), d.get("poiUri"), d.get("addr"), d.get("lat"), d.get("lon"))
                if idx is None:
                    lst.append(new)
                else:  # 已保留的再保存一次 = 更新（只用新值覆盖非空字段，位置不变）
                    lst[idx].update({k: v for k, v in new.items() if v not in (None, "")})
                _fill_missing(lst)
            cur.execute(f"UPDATE {SCENIC_TABLE} SET {POI_INFO}=%s WHERE {C['id']}=%s", (json.dumps(lst, ensure_ascii=False), sid))
        conn.commit()
        return dict(ok=True, kept=lst, poiId=str(poi))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def set_status(d):
    """done=审核完成（approval=1）；skip=跳过（approval=0，记在进度表）；todo=恢复未审核。备注/核对人记在进度表。"""
    sid = d.get("scenic_id")
    if not sid:
        raise ValueError("scenic_id 必填")
    status = d.get("status") or "todo"
    if status not in ("done", "skip", "todo"):
        raise ValueError("status 只能是 done/skip/todo")
    with cursor() as cur:
        if status == "todo":
            cur.execute(f"DELETE FROM {STATUS_TABLE} WHERE scenic_id=%s", (sid,))
        else:
            cur.execute(f"""INSERT INTO {STATUS_TABLE} (scenic_id, status, note, reviewer) VALUES (%s,%s,%s,%s)
                            ON DUPLICATE KEY UPDATE status=VALUES(status), note=VALUES(note), reviewer=VALUES(reviewer)""",
                        (sid, status, d.get("note"), d.get("reviewer")))
        cur.execute(f"UPDATE {SCENIC_TABLE} SET {APPROVAL}=%s WHERE {C['id']}=%s", (1 if status == "done" else 0, sid))
        if status == "done":  # 审核完但一个都没保留：写 []，和「未核对」(NULL) 区分开
            cur.execute(f"UPDATE {SCENIC_TABLE} SET {POI_INFO}='[]' WHERE {C['id']}=%s AND {POI_INFO} IS NULL", (sid,))
    return dict(ok=True)


def cache_get(keyword):
    with cursor() as cur:
        cur.execute(f"SELECT keyword, item_qty, capture, result_json, searched_at FROM {CACHE_TABLE} WHERE keyword=%s", (keyword,))
        r = cur.fetchone()
    if not r:
        return None
    _jsonable([r])
    r["result"] = json.loads(r.pop("result_json") or "null")
    return r


def cache_put(keyword, result):
    with cursor() as cur:
        cur.execute(f"""INSERT INTO {CACHE_TABLE} (keyword, item_qty, capture, result_json) VALUES (%s,%s,%s,%s)
                        ON DUPLICATE KEY UPDATE item_qty=VALUES(item_qty), capture=VALUES(capture),
                        result_json=VALUES(result_json), searched_at=CURRENT_TIMESTAMP""",
                    (keyword, len(result.get("items") or []), result.get("capture"), json.dumps(result, ensure_ascii=False)))


def export_rows():
    """每个景区一行（只含已写过 ctrip_poi_info 的）：poiId / 名称列表（| 分隔）+ 原始 JSON。"""
    with cursor() as cur:
        cur.execute(f"""SELECT s.{C['id']} scenic_id, s.{C['name']} scenic_name, s.{C['city']} city_name,
                        COALESCE(s.{APPROVAL}, 0) approval, st.note, s.{POI_INFO} info
                        FROM {SCENIC_TABLE} s LEFT JOIN {STATUS_TABLE} st ON st.scenic_id = s.{C['id']}
                        WHERE s.{POI_INFO} IS NOT NULL ORDER BY s.{C['city']}, s.{C['id']}""")
        rows = list(cur.fetchall())
    out = []
    for r in rows:
        lst = _parse_info(r.pop("info"))
        out.append(dict(r, kept_qty=len(lst), ctrip_poi_id_list="|".join(str(x["poiId"]) for x in lst),
                        ctrip_poi_name_list="|".join(x.get("poiName") or "" for x in lst),
                        ctrip_poi_info=json.dumps(lst, ensure_ascii=False)))
    return out


def lookup_addresses(poi_ids, biz_ids):
    """按 poiId / 景点ID 查地址：先查携程主档（交付数据），再查详情页地址缓存。返回 {ctrip_key: {...}}。"""
    poi_ids = sorted({str(x) for x in poi_ids if x})
    biz_ids = sorted({str(x) for x in biz_ids if x})
    out = {}
    if not poi_ids and not biz_ids:
        return out
    with cursor() as cur:
        if table_exists(cur, MASTER_TABLE):
            conds, params = [], []
            if poi_ids:
                conds.append(f"ctrip_poi_id IN ({','.join(['%s'] * len(poi_ids))})"); params += poi_ids
            if biz_ids:
                conds.append(f"ctrip_business_id IN ({','.join(['%s'] * len(biz_ids))})"); params += biz_ids
            cur.execute(f"""SELECT ctrip_poi_id, ctrip_business_id, attraction_name, district_name, attraction_address, attraction_level,
                            gcj02_lat, gcj02_lng FROM {MASTER_TABLE} WHERE {' OR '.join(conds)}""", params)
            for r in cur.fetchall():
                info = dict(address=r["attraction_address"], level=r["attraction_level"], district=r["district_name"],
                            lat=r["gcj02_lat"], lng=r["gcj02_lng"],
                            poiId=r["ctrip_poi_id"], businessId=r["ctrip_business_id"], source="主档")
                out[f"poi:{r['ctrip_poi_id']}"] = info
                if r["ctrip_business_id"]:
                    out.setdefault(f"biz:{r['ctrip_business_id']}", info)
        keys = [f"poi:{x}" for x in poi_ids] + [f"biz:{x}" for x in biz_ids]
        keys = [k for k in keys if k not in out or not out[k].get("address")]
        if keys:
            cur.execute(f"""SELECT ctrip_key, ctrip_poi_id, ctrip_business_id, address, fetched_at FROM {ADDR_TABLE}
                            WHERE ctrip_key IN ({','.join(['%s'] * len(keys))})""", keys)
            for r in cur.fetchall():
                prev = out.get(r["ctrip_key"], {})
                out[r["ctrip_key"]] = dict(prev, address=r["address"], source="详情页",
                                          poiId=prev.get("poiId") or r["ctrip_poi_id"], businessId=prev.get("businessId") or r["ctrip_business_id"])
    return out


def addr_put(poi_id, biz_id, name, address, page_url):
    rows = []
    if poi_id:
        rows.append(f"poi:{poi_id}")
    if biz_id:
        rows.append(f"biz:{biz_id}")
    with cursor() as cur:
        for key in rows:
            cur.execute(f"""INSERT INTO {ADDR_TABLE} (ctrip_key, ctrip_poi_id, ctrip_business_id, ctrip_poi_name, address, page_url)
                            VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE address=VALUES(address), page_url=VALUES(page_url),
                            ctrip_poi_id=COALESCE(VALUES(ctrip_poi_id), ctrip_poi_id), ctrip_business_id=COALESCE(VALUES(ctrip_business_id), ctrip_business_id),
                            ctrip_poi_name=COALESCE(VALUES(ctrip_poi_name), ctrip_poi_name), fetched_at=CURRENT_TIMESTAMP""",
                        (key, poi_id or None, biz_id or None, name or None, address, page_url or None))


def confirmed_pois():
    """已审核景区（approval=1）当前保留的 POI：{scenic_id: {poiId}}。交付图片只认这里面的（景区 ↔ POI 强对应）。"""
    out = {}
    with cursor() as cur:
        cur.execute(f"SELECT {C['id']} id, {POI_INFO} info FROM {SCENIC_TABLE} WHERE COALESCE({APPROVAL}, 0) = 1 AND {POI_INFO} IS NOT NULL")
        for r in cur.fetchall():
            ids = {str(p.get("poiId")) for p in _parse_info(r["info"])}
            if ids:
                out[str(r["id"])] = ids
    return out


def scenic_table(f, offset=0, limit=50):
    """数据预览：景区列表（审核状态、保留的 POI、图片数）。"""
    where, params = _filters(f)
    base = f"FROM {SCENIC_TABLE} s LEFT JOIN {STATUS_TABLE} st ON st.scenic_id = s.{C['id']} {where}"
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) n {base}", params)
        total = cur.fetchone()["n"]
        cur.execute(f"""SELECT {_select()}, COALESCE(s.{APPROVAL}, 0) approval, s.{POI_INFO} poi_info, st.status, st.note, st.reviewer,
                        st.updated_at {base} ORDER BY s.{C['city']}, {GRADE_ORDER}, s.{C['id']} LIMIT %s OFFSET %s""",
                    params + [int(limit), int(offset)])
        rows = list(cur.fetchall())
        ids = [r["id"] for r in rows]
        counts = {}
        if ids:
            cur.execute(f"""SELECT scenic_id, poi_id, COUNT(*) n FROM {IMAGE_TABLE}
                            WHERE scenic_id IN ({','.join(['%s'] * len(ids))}) GROUP BY scenic_id, poi_id""", ids)
            for x in cur.fetchall():
                counts.setdefault(x["scenic_id"], {})[str(x["poi_id"])] = x["n"]
            cur.execute(f"""SELECT scenic_id, poi_id, status, pages_done, message, updated_at FROM {CRAWL_TABLE}
                            WHERE scenic_id IN ({','.join(['%s'] * len(ids))})""", ids)
            crawls = {(x["scenic_id"], str(x["poi_id"])): x for x in cur.fetchall()}
        else:
            crawls = {}
    for r in rows:
        r["pois"] = _normalize(_parse_info(r.pop("poi_info")))
        c = counts.get(r["id"], {})
        n_col = 0
        for p in r["pois"]:
            p["images"] = c.get(str(p["poiId"]), 0)
            cr = crawls.get((r["id"], str(p["poiId"])))
            p["crawl"] = cr["status"] if cr else None
            p["crawl_msg"] = cr["message"] if cr else None
            p["collected"] = bool(cr and cr["status"] not in ("limited", "interrupted") and (cr["status"] in ("done", "empty") or (cr["pages_done"] or 0) > 0
                                          or str(cr["message"] or "").startswith(PERMANENT_FAIL)))
            n_col += p["collected"]
        r["images"] = sum(c.values())
        r["collect_n"] = n_col
        r["collect"] = None if not r["pois"] else "done" if n_col == len(r["pois"]) else "partial" if n_col else "none"
    return dict(total=total, items=_jsonable(rows))


def ai_cache_get(scenic_id, sig):
    with cursor() as cur:
        cur.execute(f"SELECT result FROM {AI_TABLE} WHERE scenic_id=%s AND sig=%s", (scenic_id, sig))
        r = cur.fetchone()
    if not r or not r["result"]:
        return None
    return json.loads(r["result"]) if isinstance(r["result"], (str, bytes)) else r["result"]


def ai_cache_put(scenic_id, sig, result):
    with cursor() as cur:
        cur.execute(f"""INSERT INTO {AI_TABLE} (scenic_id, sig, model, result) VALUES (%s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE model=VALUES(model), result=VALUES(result), created_at=CURRENT_TIMESTAMP""",
                    (scenic_id, sig, result.get("model"), json.dumps(result, ensure_ascii=False)))
