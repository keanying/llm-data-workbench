"""数据访问层 · 启动自检与一次性升级：建表、补字段、历史数据迁移、MySQL 自检。"""
import json
import time
import pymysql
from workbench.core.db import DB, cursor, table_exists, table_exists_q
from workbench.repositories.image import fix_total_count, image_num, make_record_id, mark_interrupted, mark_no_image, ods_exists, restore_limited
from workbench.repositories.scenic import _fill_missing, _normalize, _parse_info, _poi_obj
from workbench.repositories.schema import ADDR_TABLE, APPROVAL, APPROVAL_NAME, C, CACHE_TABLE, CANDIDATE_TABLE, COLS, CRAWL_TABLE, DDL, DEFAULT_CITIES, IMAGE_TABLE, ODS_TABLE, OLD_RECORD_RE, POI_INFO, POI_INFO_NAME, REVIEW_TABLE, SCENIC_TABLE, STATUS_TABLE, _scenic_schema_table, align_collation, charset_clause
from workbench.repositories.settings import settings_load, settings_save


def _migrate_total_count():
    """一次性：历史数据的 total_count 校正为不小于已采张数（记在 hq_app_settings，只做一次）。"""
    try:
        done = settings_load("migrations").get("total_count_v1")
        if not done:
            n = fix_total_count()
            settings_save("migrations", {"total_count_v1": time.strftime("%Y-%m-%d %H:%M:%S")})
            if n:
                print(f"已校正 {n} 行图片的 total_count（不小于该 POI 已采张数）", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"total_count 校正跳过：{type(e).__name__}: {e}", flush=True)


def init_db():
    with cursor() as cur:
        clause = charset_clause(cur)
        for ddl in DDL:
            cur.execute(ddl.replace("DEFAULT CHARSET=utf8mb4", clause))
        for t, col in ((STATUS_TABLE, "scenic_id"), (CANDIDATE_TABLE, "scenic_id"),
                       (CACHE_TABLE, "keyword"), (ADDR_TABLE, "ctrip_key"), (IMAGE_TABLE, "scenic_id"), (CRAWL_TABLE, "scenic_id")):
            align_collation(cur, t, col)
    ensure_poi_info_column()
    ensure_image_columns()
    ensure_cot_index()
    n = mark_no_image()
    if n:
        print(f"{n} 个 POI 之前记为「失败 · 没读到第一页点评」，已改为「疑似限流」，之后会重采", flush=True)
    n = restore_limited()
    if n:
        print(f"{n} 个 POI 之前记为「无图」，但原因是页面 / 接口没给数据（很可能是被限流），已改回「疑似限流」，之后会重采", flush=True)
    n = mark_interrupted()
    if n:
        print(f"上次有 {n} 个 POI 采集到一半被中断，已记为「部分」，采到的页不会再采", flush=True)
    migrate_image_ids(log=lambda m: print(m, flush=True))
    with cursor() as cur:  # 旧版「已完成」状态同步到 approval
        cur.execute(f"""UPDATE {SCENIC_TABLE} s JOIN {STATUS_TABLE} st ON st.scenic_id = s.{C['id']}
                        SET s.{APPROVAL} = 1 WHERE st.status = 'done' AND COALESCE(s.{APPROVAL}, 0) = 0""")
    n = migrate_review_table()
    if n:
        print(f"已把旧表 {REVIEW_TABLE} 里 {n} 个景区的「保留」结果迁移到 {SCENIC_TABLE}.{POI_INFO}", flush=True)
    n = backfill_poi_info()
    if n:
        print(f"已给 {n} 个景区的 {POI_INFO} 补齐 addr/lat/lon", flush=True)
    _migrate_total_count()


def ensure_poi_info_column():
    """客户景区表上没有结果字段就加：ctrip_poi_info（LONGTEXT，JSON 数组）、approval（审核状态 1/0）。"""
    schema, table = _scenic_schema_table()
    specs = [
        (POI_INFO_NAME, f"{POI_INFO} LONGTEXT NULL COMMENT '携程POI列表 JSON：[{{\"poiId\":123,\"poiName\":\"名字\",\"poiUri\":\"链接\",\"addr\":\"地址\",\"lat\":30.86,\"lon\":121.59}}]（GCJ02）；空=未核对，[]=核对过无匹配'"),
        (APPROVAL_NAME, f"{APPROVAL} TINYINT NOT NULL DEFAULT 0 COMMENT '审核状态：1-已审核 0-未审核'"),
    ]
    added = []
    with cursor() as cur:
        for name, col_sql in specs:
            cur.execute("""SELECT 1 FROM information_schema.columns WHERE table_schema=%s AND table_name=%s AND column_name=%s""",
                        (schema, table, name))
            if cur.fetchone():
                continue
            sql = f"ALTER TABLE {SCENIC_TABLE} ADD COLUMN {col_sql}"
            try:
                cur.execute(sql)
            except Exception as e:
                raise RuntimeError(f"给 {SCENIC_TABLE} 加字段 {name} 失败（{e}）。请让 DBA 执行：{sql}") from e
            print(f"已在 {SCENIC_TABLE} 上新增字段 `{name}`", flush=True)
            added.append(name)
    return added


def backfill_poi_info():
    """已有的 ctrip_poi_info 补齐 addr/lat/lon（来自携程主档、详情页地址缓存）。"""
    with cursor() as cur:
        cur.execute(f"SELECT {C['id']} AS sid, {POI_INFO} AS v FROM {SCENIC_TABLE} WHERE {POI_INFO} IS NOT NULL AND {POI_INFO} <> '[]'")
        rows = list(cur.fetchall())
    changed = 0
    for r in rows:
        old = _parse_info(r["v"])
        lst = _normalize(old)
        n = _fill_missing(lst)
        if n or any(set(x) != set(y) for x, y in zip(old, lst)):
            with cursor() as cur:
                cur.execute(f"UPDATE {SCENIC_TABLE} SET {POI_INFO}=%s WHERE {C['id']}=%s", (json.dumps(lst, ensure_ascii=False), r["sid"]))
            changed += 1
    return changed


def migrate_review_table():
    """旧版把结果存在 scenic_ctrip_poi_review；把其中 keep 的搬到 ctrip_poi_info（只搬字段还是空的景区）。"""
    with cursor() as cur:
        if not table_exists(cur, REVIEW_TABLE):
            return 0
        cur.execute(f"""SELECT r.scenic_id, r.ctrip_poi_id, r.ctrip_poi_name, r.ctrip_url FROM {REVIEW_TABLE} r
                        JOIN {SCENIC_TABLE} s ON s.{C['id']} = r.scenic_id
                        WHERE r.decision='keep' AND r.ctrip_poi_id IS NOT NULL AND s.{POI_INFO} IS NULL ORDER BY r.id""")
        by = {}
        for r in cur.fetchall():
            by.setdefault(r["scenic_id"], []).append(_poi_obj(r["ctrip_poi_id"], r["ctrip_poi_name"], r["ctrip_url"]))
        for lst in by.values():
            _fill_missing(lst)
        for sid, lst in by.items():
            cur.execute(f"UPDATE {SCENIC_TABLE} SET {POI_INFO}=%s WHERE {C['id']}=%s AND {POI_INFO} IS NULL",
                        (json.dumps(lst, ensure_ascii=False), sid))
        return len(by)


def preflight():
    """启动前自检：连得上、客户景区表存在、字段都在。返回问题列表（空 = 正常）。"""
    problems = []
    try:
        conn = pymysql.connect(**DB)
    except Exception as e:
        return [f"连不上 MySQL（{DB['user']}@{DB['host']}:{DB['port']}/{DB['database']}）：{e}"]
    try:
        with conn.cursor() as cur:
            schema, table = _scenic_schema_table()
            cur.execute("SELECT column_name AS c FROM information_schema.columns WHERE table_schema=%s AND table_name=%s", (schema, table))
            cols = {r["c"].lower() for r in cur.fetchall()}
            if not cols:
                cur.execute("""SELECT CONCAT(table_schema, '.', table_name) t FROM information_schema.tables
                               WHERE (table_name LIKE %s OR table_name LIKE %s) AND table_name NOT LIKE %s
                               AND table_schema NOT IN ('information_schema','mysql','performance_schema','sys')
                               ORDER BY 1 LIMIT 20""", ("%scenic%", "%dim_prd%", "scenic\\_ctrip\\_%"))
                similar = [r["t"] for r in cur.fetchall()]
                problems.append(f"找不到客户景区表 {schema}.{table}。在 config.yaml 的 tables.scenic 写对表名（可写 库.表），"
                                "新库可以用 python run.py import-scenic 从 data/scenic/ 的 CSV 建表导入"
                                + (f"；库里相近的表：{', '.join(similar)}" if similar else ""))
            else:
                missing = [f"{k}={v}" for k, v in COLS.items() if v.lower() not in cols]
                if missing:
                    problems.append(f"客户景区表 {schema}.{table} 缺少字段：{', '.join(missing)}。"
                                    "字段名不同请在 config.yaml 的 scenic_table.columns 映射，如 {name: 实际字段}")
    finally:
        conn.close()
    return problems


def health():
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) n FROM {SCENIC_TABLE}")
        n = cur.fetchone()["n"]
        return dict(ok=True, scenic_rows=n, candidate_table=table_exists(cur, CANDIDATE_TABLE), cities=DEFAULT_CITIES)


def migrate_image_ids(batch=5000, log=print):
    """旧版 record_id = img_<采集日期>_<序号>、image_id = 携程 imageId 的记录，改成由图片链接算出的 ID；
    交付表里对应的行（按旧 record_id 找）一起改。同一景区同一张图只留一条。按批处理，可重复执行（只处理还没改过的）。"""
    if not table_exists_q(IMAGE_TABLE):
        return 0
    with cursor() as cur:
        cur.execute(f"""SELECT COUNT(*) n FROM {IMAGE_TABLE} WHERE old_record_id IS NULL AND (record_id IS NULL OR record_id REGEXP %s)""",
                    (OLD_RECORD_RE,))
        total = cur.fetchone()["n"]
    if not total:
        return 0
    ods = ods_exists()
    coll = "utf8mb4_general_ci"
    if ods:
        with cursor() as cur:
            cur.execute("""SELECT COLLATION_NAME c FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()
                           AND TABLE_NAME = %s AND COLUMN_NAME = 'record_id'""", (ODS_TABLE.strip("`").split(".")[-1].strip("`"),))
            r = cur.fetchone()
            coll = (r or {}).get("c") or coll
    log(f"图片 ID 升级（只做一次）：{total} 条记录改为由图片链接算出" + (f"，交付表 {ODS_TABLE} 一起改" if ods else "") + "…")
    done = dup = 0
    last = 0
    t0 = time.time()
    while True:
        with cursor() as cur:
            cur.execute(f"""SELECT id, record_id, scenic_id, poi_id, image_url FROM {IMAGE_TABLE}
                            WHERE id > %s AND old_record_id IS NULL AND (record_id IS NULL OR record_id REGEXP %s) ORDER BY id LIMIT %s""",
                        (last, OLD_RECORD_RE, batch))
            rows = list(cur.fetchall())
            if not rows:
                break
            last = rows[-1]["id"]
            for r in rows:
                r["nid"] = image_num(r["image_url"])
                r["nrid"] = make_record_id(r["scenic_id"], r["nid"])
            # 已经有新 ID 的同一张图（或本批里重复的）→ 这条是重复，删掉
            nrids = sorted({r["nrid"] for r in rows})
            cur.execute(f"SELECT record_id FROM {IMAGE_TABLE} WHERE record_id IN ({','.join(['%s'] * len(nrids))})", nrids)
            taken = {x["record_id"] for x in cur.fetchall()}
            keep, drop = [], []
            for r in rows:
                if r["nrid"] in taken:
                    drop.append(r)
                else:
                    taken.add(r["nrid"])
                    keep.append(r)
            if drop:
                cur.execute(f"DELETE FROM {IMAGE_TABLE} WHERE id IN ({','.join(['%s'] * len(drop))})", [r["id"] for r in drop])
                olds = [r["record_id"] for r in drop if r["record_id"]]
                if ods and olds:
                    cur.execute(f"DELETE FROM {ODS_TABLE} WHERE record_id IN ({','.join(['%s'] * len(olds))})", olds)
            if keep:
                cur.execute(f"""CREATE TEMPORARY TABLE IF NOT EXISTS _hq_imgid (id BIGINT PRIMARY KEY, nid BIGINT NOT NULL,
                                nrid VARCHAR(64) CHARACTER SET utf8mb4 COLLATE {coll} NOT NULL,
                                old VARCHAR(64) CHARACTER SET utf8mb4 COLLATE {coll} NULL, KEY k_old (old))""")
                cur.execute("DELETE FROM _hq_imgid")
                cur.executemany("INSERT INTO _hq_imgid (id, nid, nrid, old) VALUES (%s, %s, %s, %s)",
                                [(r["id"], r["nid"], r["nrid"], r["record_id"]) for r in keep])
                cur.execute(f"""UPDATE {IMAGE_TABLE} i JOIN _hq_imgid t ON t.id = i.id
                                SET i.ctrip_image_id = COALESCE(i.ctrip_image_id, i.image_id), i.image_id = t.nid, i.record_id = t.nrid,
                                    i.old_record_id = COALESCE(t.old, '-')""")
                if ods:
                    cur.execute(f"""UPDATE IGNORE {ODS_TABLE} o JOIN _hq_imgid t ON o.record_id = t.old
                                    SET o.record_id = t.nrid, o.image_id = t.nid""")
                    cur.execute(f"DELETE o FROM {ODS_TABLE} o JOIN _hq_imgid t ON o.record_id = t.old")  # 新 ID 已存在的旧行 = 重复
                cur.execute("DROP TEMPORARY TABLE IF EXISTS _hq_imgid")
            done += len(keep)
            dup += len(drop)
        log(f"  图片 ID 升级：{done + dup} / {total}（{time.time() - t0:.0f} 秒）")
    log(f"图片 ID 升级完成：更新 {done} 条，去掉重复 {dup} 条")
    return done


def ensure_cot_index():
    from workbench.repositories import cot_store
    with cursor() as cur:
        if table_exists(cur, cot_store.TABLE):
            cot_store.ensure_run_index(cur)
            cot_store.ensure_snapshot_col(cur)


def ensure_image_columns():
    with cursor() as cur:
        if not table_exists(cur, IMAGE_TABLE):
            return
        cur.execute(f"SHOW COLUMNS FROM {IMAGE_TABLE}")
        cols = {c["Field"]: c for c in cur.fetchall()}
        if "varchar(64)" not in str(cols.get("record_id", {}).get("Type", "")).lower():
            print(f"图片表 {IMAGE_TABLE} 加长 record_id 字段（只做一次，表大时要等一会）…", flush=True)
            cur.execute(f"ALTER TABLE {IMAGE_TABLE} MODIFY record_id VARCHAR(64) NULL COMMENT '记录ID：img_<景区ID>_<image_id>'")
        if "ctrip_image_id" not in cols:
            print(f"图片表 {IMAGE_TABLE} 增加 ctrip_image_id / old_record_id 字段（只做一次）…", flush=True)
            cur.execute(f"ALTER TABLE {IMAGE_TABLE} ADD COLUMN ctrip_image_id BIGINT NULL COMMENT '携程接口里的 imageId' AFTER image_id")
        if "review_content" not in cols:
            print(f"图片表 {IMAGE_TABLE} 增加点评内容字段（只做一次）…", flush=True)
            cur.execute(f"""ALTER TABLE {IMAGE_TABLE} ADD COLUMN review_content TEXT NULL COMMENT '点评内容' AFTER review_publish_time,
                            ADD COLUMN review_url VARCHAR(512) NULL COMMENT '点评详情页' AFTER review_content,
                            ADD COLUMN tourist_type VARCHAR(32) NULL COMMENT '出游类型' AFTER review_url""")
        if "old_record_id" not in cols:
            cur.execute(f"ALTER TABLE {IMAGE_TABLE} ADD COLUMN old_record_id VARCHAR(64) NULL COMMENT '旧版 record_id' AFTER ctrip_image_id")
        if "mask_qty" not in cols:
            print(f"图片表 {IMAGE_TABLE} 增加人脸打码字段（只做一次）…", flush=True)
            cur.execute(f"""ALTER TABLE {IMAGE_TABLE} ADD COLUMN mask_qty SMALLINT NULL COMMENT '打码区个数：NULL-还没检测 0-没有 -1-图片打不开',
                            ADD COLUMN mask_regions JSON NULL COMMENT '打码区（人脸等），bbox 按宽高归一化到 0~1000',
                            ADD COLUMN mask_source VARCHAR(16) NULL COMMENT 'auto-自动检测 manual-人工改过',
                            ADD COLUMN mask_at DATETIME NULL COMMENT '打码区更新时间',
                            ADD KEY idx_mask (mask_qty)""")
        cur.execute(f"SHOW INDEX FROM {IMAGE_TABLE} WHERE Key_name = 'idx_image'")
        if not cur.fetchall():
            cur.execute(f"ALTER TABLE {IMAGE_TABLE} ADD KEY idx_image (image_id)")  # 打码区按图片写（同一张图在几个景区下共用）
