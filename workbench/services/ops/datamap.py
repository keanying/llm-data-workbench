"""数据地图：工作台用到的全部 MySQL 表（39 张）按用途分组，看表在不在、行数大小、DDL、字段、索引、阅览数据；
在「设置 → 数据源」维护多个 MySQL 数据源，地图可切换数据源看，也可以选源和目标把表迁过去（建表 + 推数，复用 run.py migrate）。

    表的清单 = config.yaml tables 段的 26 张 + import-ref 建的 12 张参考资料表；地图只展示这些，库里别的表不管。
    阅览只读；设置表（hq_app_settings，存 AI Key 和数据源密码）不给阅览；评论人 ID / 昵称、头像、详情链接打码；
    列名像 password / secret / token / api_key 的一律打码。数据源密码只存不回显。
"""
import json
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pymysql

from workbench.config import settings
from workbench.services.labeling.corpus import SEN_PRIVATE
from workbench.services.labeling.standard import SEN_EXTRA_HIDDEN
from workbench.services.ops import db_migrate as dm

T = settings.tables
GUIDE = "dwd_prd_scenic_guide_{}_di"

# (分组, 说明, [(config 键 或 None, 表名, 说明)])
GROUPS = [
    ("客户的表", "客户给的原始数据，工作台读、个别写回 AI 结果", [
        ("scenic", T.scenic, "客户景区主数据（景区核对的对象）"),
        ("ods_image", T.ods_image, "客户 POI 图片（图片采集的落地表）"),
        ("sen_comment", T.sen_comment, "客户评论（SEN 情感标注写回 AI 结果）"),
        ("scenic_qa", T.scenic_qa, "景区用户问答明细（携程问答：一行一条提问或回答）"),
        ("cs_session", T.cs_session, "客服会话（CS 生成结果写这里，一行一通）"),
        ("cs_turn", T.cs_turn, "客服会话逐轮（一行一句）"),
    ]),
    ("景区核对", "景区 ↔ 携程 POI 核对：状态、搜索 / 地址缓存、候选、AI 判定", [
        ("status", T.status, "核对状态（一景区一行：结论、POI、审核人）"),
        ("search_cache", T.search_cache, "携程搜索结果缓存"),
        ("address_cache", T.address_cache, "携程 POI 地址缓存"),
        ("ctrip_master", T.ctrip_master, "携程景点主数据（离线候选）"),
        ("candidate", T.candidate, "离线候选（景区 → 携程候选 POI）"),
        ("ai_judge_cache", T.ai_judge_cache, "AI 判定缓存"),
        ("review_legacy", T.review_legacy, "老版核对结果（只读兼容）"),
    ]),
    ("景点图片", "携程点评图片采集", [
        ("image", T.image, "采到的点评图片"),
        ("image_crawl", T.image_crawl, "采集进度（一 POI 一行）"),
        ("image_deleted", T.image_deleted, "删掉的图片（不再采）"),
    ]),
    ("训练数据生成", "生成的样本和水印", [
        ("guide_eval", T.guide_eval, "GE 讲解评测样本"),
        ("guide_narr", T.guide_narr, "NAR 讲解生成样本"),
        ("watermark", T.watermark, "生成数据水印"),
        ("ticket_price", T.ticket_price, "景区携程门票价格（客服扩写报价、推荐票型用）"),
    ]),
    ("AI 标注", "标注任务和结果", [
        ("cot_label", T.cot_label, "AI 标注结果（思维链）"),
        ("label_run", T.label_run, "标注任务"),
        ("img_label_task", T.img_label_task, "IMG 图片标注任务"),
        ("img_label_candidate", T.img_label_candidate, "IMG 候选"),
        ("img_label_feature", T.img_label_feature, "IMG 特征"),
        ("img_label_step", T.img_label_step, "IMG 推理步骤"),
    ]),
    ("参考资料", "python run.py import-ref 从 data/ 建表入库：生成和标注参考用", [
        (None, "dim_prd_attraction_df", "客服对话包 · 景区主数据"),
        (None, "dwd_cus_service_dialogue_df", "客服对话包 · 对话（一行一通）"),
        (None, "dwd_cus_service_dialogue_turn_df", "客服对话包 · 逐轮发言和工具调用"),
        (None, GUIDE.format("source"), "景区讲解包 · 来源页面"),
        (None, GUIDE.format("content"), "景区讲解包 · 讲解正文"),
        (None, GUIDE.format("fact"), "景区讲解包 · 讲解事实"),
        (None, GUIDE.format("content_source_rel"), "景区讲解包 · 正文-来源关联"),
        (None, GUIDE.format("fact_source_rel"), "景区讲解包 · 事实-来源关联"),
        (None, GUIDE.format("collect_task"), "景区讲解包 · 采集任务"),
        (None, "dwd_ref_red_attraction_qa_df", "RedAttractionQA 红色景点问答"),
        (None, "dwd_ref_woz_dialogue_df", "WOZ 景点对话（一行一通）"),
        (None, "dwd_ref_woz_dialogue_turn_df", "WOZ 景点对话逐轮"),
    ]),
    ("系统", "工作台自己的设置", [
        ("settings", T.settings, "工作台设置：含 AI Key 和数据源密码，不给阅览；迁移时注意"),
    ]),
]
BLOCKED = {"settings"}  # 不给阅览
SECRET_COL = re.compile(r"pass(word|wd)?|secret|token|api_?key|credential", re.IGNORECASE)
CELL_MAX = 2000  # 阅览时单元格最多给这么多字
DB_NAME = re.compile(r"^[\w$\-]{1,64}$")


def split_name(full):
    """config 里的表名可能带库名（db.table）。"""
    return tuple(full.split(".", 1)) if "." in full else (None, full)


def catalog():
    """[{name, schema, key, group, desc, blocked, private}]：地图只认这些表。"""
    out = []
    for g, _, items in GROUPS:
        for key, full, desc in items:
            schema, name = split_name(str(full))
            out.append({"name": name, "schema": schema, "key": key or name, "group": g, "desc": desc,
                        "blocked": key in BLOCKED, "private": key == "sen_comment"})
    return out


def find(name):
    for t in catalog():
        if t["name"] == name:
            return t
    raise ValueError(f"{name} 不是工作台的表，数据地图不看")


# ---------------------------------------------------------------- 数据源
def builtin():
    p = dm.source_from_settings()
    return {**p, "id": "default", "name": "工作台当前库", "note": "config.yaml 的 mysql 段（只读，改连接请改配置文件）", "builtin": True}


def sources(prefs):
    """全部数据源（含密码，只在服务端用）。第一个是工作台当前库。"""
    out = [builtin()]
    for s in prefs.get("data_sources") or []:
        if isinstance(s, dict) and s.get("id"):
            out.append({**s, "builtin": False})
    return out


def get(prefs, sid):
    for s in sources(prefs):
        if s["id"] == (sid or "default"):
            return s
    raise ValueError("数据源不存在（可能已删除），刷新一下")


def public(s):
    """给浏览器看的：不带密码。"""
    return {k: s.get(k) for k in ("id", "name", "host", "port", "user", "database", "note")} | {"builtin": bool(s.get("builtin")), "has_password": bool(s.get("password"))}


def save(prefs, payload):
    """新建 / 修改数据源。密码：空或打码原样回传 = 不改，__clear__ = 清空。返回 public。"""
    sid = payload.get("id") or ""
    if sid == "default":
        raise ValueError("工作台当前库来自 config.yaml，不在这里改")
    name = str(payload.get("name") or "").strip()
    host = str(payload.get("host") or "").strip()
    user = str(payload.get("user") or "").strip()
    db = str(payload.get("database") or "").strip()
    try:
        port = int(payload.get("port") or 3306)
    except (TypeError, ValueError):
        port = 0
    if not name or not host or not user:
        raise ValueError("名称、主机、用户必填")
    if not 0 < port < 65536:
        raise ValueError("端口不对")
    if not DB_NAME.match(db):
        raise ValueError("库名必填，只能字母数字下划线")
    lst = [s for s in (prefs.get("data_sources") or []) if isinstance(s, dict)]
    if any(s.get("name") == name and s.get("id") != sid for s in lst) or name == builtin()["name"]:
        raise ValueError(f"已经有叫「{name}」的数据源")
    old = next((s for s in lst if s.get("id") == sid), None)
    if sid and old is None:
        raise ValueError("数据源不存在（可能已删除），刷新一下")
    pw = payload.get("password")
    if pw == "__clear__":
        password = ""
    elif isinstance(pw, str) and pw and "****" not in pw:
        password = pw
    else:
        password = (old or {}).get("password", "")
    item = {"id": sid or "ds_" + uuid.uuid4().hex[:10], "name": name, "host": host, "port": port, "user": user, "password": password,
            "database": db, "note": str(payload.get("note") or "").strip()[:200], "charset": "utf8mb4"}
    lst = [item if s.get("id") == item["id"] else s for s in lst] if old else lst + [item]
    prefs["data_sources"] = lst
    prefs.save()
    return public(item)


def delete(prefs, sid):
    if sid == "default":
        raise ValueError("工作台当前库不能删")
    lst = [s for s in (prefs.get("data_sources") or []) if isinstance(s, dict)]
    if not any(s.get("id") == sid for s in lst):
        raise ValueError("数据源不存在（可能已删除）")
    prefs["data_sources"] = [s for s in lst if s.get("id") != sid]
    prefs.save()


# ---------------------------------------------------------------- 连接 / 查询
def connect(p, database=True):
    kw = {"host": p["host"], "port": int(p["port"]), "user": p["user"], "password": p.get("password") or "", "charset": p.get("charset") or "utf8mb4",
          "autocommit": True, "connect_timeout": 8, "read_timeout": 120, "write_timeout": 60, "cursorclass": pymysql.cursors.DictCursor}
    if database and p.get("database"):
        kw["database"] = p["database"]
    return pymysql.connect(**kw)


def _err(e):
    """pymysql 异常 → 一句话（不带密码，pymysql 本身不回显密码）。"""
    if isinstance(e, pymysql.MySQLError) and e.args:
        code = e.args[0]
        tip = {1045: "用户名或密码不对", 1049: "库不存在", 2003: "连不上（主机、端口、防火墙？）", 1044: "没有这个库的权限", 1142: "没有权限"}.get(code, "")
        return f"{tip + '：' if tip else ''}{e.args[-1]}"
    return f"{type(e).__name__}: {e}"


def test(p):
    """连得上吗、版本、库在不在、工作台的表有几张。"""
    t0 = time.time()
    try:
        c = connect(p, database=False)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _err(e)}
    try:
        with c.cursor() as cur:
            cur.execute("SELECT VERSION() v")
            ver = cur.fetchone()["v"]
            cur.execute("SELECT COUNT(*) n FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = %s", (p["database"],))
            has_db = bool(cur.fetchone()["n"])
            n = len(_existing(cur, p["database"])) if has_db else 0
        return {"ok": True, "version": ver, "db_exists": has_db, "tables": n, "total": len(catalog()), "ms": int((time.time() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _err(e)}
    finally:
        c.close()


def _schema(t, db):
    return t["schema"] or db


def _existing(cur, db):
    """{(schema, 表名): information_schema.TABLES 行}，只查目录里的表。"""
    cat = catalog()
    pairs = {(_schema(t, db), t["name"]) for t in cat}
    schemas = sorted({s for s, _ in pairs})
    cur.execute("SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE, ENGINE, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH, TABLE_COMMENT, CREATE_TIME, UPDATE_TIME, "
                "TABLE_COLLATION FROM information_schema.TABLES WHERE TABLE_SCHEMA IN (" + ",".join(["%s"] * len(schemas)) + ")", schemas)
    return {(r["TABLE_SCHEMA"], r["TABLE_NAME"]): r for r in cur.fetchall() if (r["TABLE_SCHEMA"], r["TABLE_NAME"]) in pairs}


def tables(p):
    """地图：目录里每张表在这个数据源上的情况（估算行数、大小来自 information_schema）。"""
    c = connect(p, database=False)
    try:
        with c.cursor() as cur:
            cur.execute("SELECT VERSION() v")
            ver = cur.fetchone()["v"]
            ex = _existing(cur, p["database"])
    finally:
        c.close()
    items = []
    for t in catalog():
        r = ex.get((_schema(t, p["database"]), t["name"]))
        items.append({**t, "exists": r is not None, "view": bool(r and r["TABLE_TYPE"] == "VIEW"),
                      "rows": int(r["TABLE_ROWS"] or 0) if r else None, "data_bytes": int(r["DATA_LENGTH"] or 0) if r else None,
                      "index_bytes": int(r["INDEX_LENGTH"] or 0) if r else None, "engine": r and r["ENGINE"], "comment": r and r["TABLE_COMMENT"],
                      "collation": r and r["TABLE_COLLATION"], "created": _ts(r and r["CREATE_TIME"]), "updated": _ts(r and r["UPDATE_TIME"])})
    from workbench.services.ops import table_sync
    for i in items:
        if not i["exists"] and not i["schema"]:
            i["fill"] = table_sync.plan(i["name"])  # 缺的表补的时候数据从哪来
    have = [i for i in items if i["exists"]]
    return {"version": ver, "database": p["database"], "items": items,
            "groups": [{"name": g, "desc": d} for g, d, _ in GROUPS],
            "summary": {"total": len(items), "exists": len(have), "missing": len(items) - len(have),
                        "rows": sum(i["rows"] or 0 for i in have), "bytes": sum((i["data_bytes"] or 0) + (i["index_bytes"] or 0) for i in have)}}


def _ts(v):
    return v.timestamp() if isinstance(v, datetime) else None


def detail(p, name):
    """DDL、字段（类型、可空、默认、注释、是否生成列）、索引、精确行数要单独点。"""
    t = find(name)
    db = _schema(t, p["database"])
    c = connect(p, database=False)
    try:
        with c.cursor() as cur:
            try:
                cur.execute(f"SHOW CREATE TABLE {dm.q(db)}.{dm.q(name)}")
            except pymysql.MySQLError as e:
                if e.args and e.args[0] == 1146:
                    return {**t, "exists": False}
                raise
            row = cur.fetchone()
            ddl = row.get("Create Table") or row.get("Create View")
            cur.execute("SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, COLUMN_KEY, COLUMN_COMMENT FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION", (db, name))
            cols = [{"name": r["COLUMN_NAME"], "type": r["COLUMN_TYPE"], "nullable": r["IS_NULLABLE"] == "YES", "default": r["COLUMN_DEFAULT"],
                     "extra": r["EXTRA"] or "", "key": r["COLUMN_KEY"] or "", "comment": r["COLUMN_COMMENT"] or "",
                     "generated": dm.is_generated(r["EXTRA"]), "masked": _masked(t, r["COLUMN_NAME"])} for r in cur.fetchall()]
            cur.execute("SELECT INDEX_NAME, NON_UNIQUE, COLUMN_NAME, SEQ_IN_INDEX, INDEX_TYPE FROM information_schema.STATISTICS "
                        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY INDEX_NAME = 'PRIMARY' DESC, INDEX_NAME, SEQ_IN_INDEX", (db, name))
            idx = {}
            for r in cur.fetchall():
                i = idx.setdefault(r["INDEX_NAME"], {"name": r["INDEX_NAME"], "unique": not int(r["NON_UNIQUE"]), "type": r["INDEX_TYPE"], "columns": []})
                i["columns"].append(r["COLUMN_NAME"])
            cur.execute("SELECT ENGINE, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH, TABLE_COMMENT, TABLE_COLLATION, CREATE_TIME, UPDATE_TIME "
                        "FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s", (db, name))
            r = cur.fetchone() or {}
    finally:
        c.close()
    return {**t, "exists": True, "schema": db, "ddl": ddl, "columns": cols, "indexes": list(idx.values()),
            "pk": next((i["columns"] for i in idx.values() if i["name"] == "PRIMARY"), []),
            "engine": r.get("ENGINE"), "rows": r.get("TABLE_ROWS"), "data_bytes": r.get("DATA_LENGTH"), "index_bytes": r.get("INDEX_LENGTH"),
            "comment": r.get("TABLE_COMMENT"), "collation": r.get("TABLE_COLLATION"), "created": _ts(r.get("CREATE_TIME")), "updated": _ts(r.get("UPDATE_TIME"))}


def count(p, name):
    t = find(name)
    c = connect(p, database=False)
    try:
        with c.cursor() as cur:
            t0 = time.time()
            cur.execute(f"SELECT COUNT(*) n FROM {dm.q(_schema(t, p['database']))}.{dm.q(name)}")
            return {"name": name, "count": int(cur.fetchone()["n"]), "ms": int((time.time() - t0) * 1000)}
    finally:
        c.close()


def _masked(t, col):
    if SECRET_COL.search(col):
        return "密钥类字段"
    if t["private"] and col in SEN_PRIVATE:
        return "评论人隐私"
    return ""


def cell(v):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, (bytes, bytearray)):
        return f"<二进制 {len(v):,} 字节>"
    if isinstance(v, Decimal):
        return float(v) if v == v.to_integral_value() or abs(v) < 1e15 else str(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat(sep=" ") if isinstance(v, datetime) else v.isoformat()
    if isinstance(v, timedelta):
        return str(v)
    s = str(v)
    return s if len(s) <= CELL_MAX else s[:CELL_MAX] + f"…（共 {len(s):,} 字）"


def _clean_extra(v):
    """SEN extra_content：去掉头像、详情链接。"""
    try:
        d = json.loads(v) if isinstance(v, (str, bytes)) else v
    except ValueError:
        return v
    if isinstance(d, dict):
        for k in SEN_EXTRA_HIDDEN:
            d.pop(k, None)
        return json.dumps(d, ensure_ascii=False)
    return v


def preview(p, name, offset=0, limit=50):
    """阅览：按主键倒序（最新的在前）分页。设置表不给看；隐私列、密钥列打码。"""
    t = find(name)
    if t["blocked"]:
        raise PermissionError(f"{name} 存着 AI Key 和数据源密码，不给阅览")
    offset, limit = max(0, int(offset)), min(max(1, int(limit)), 200)
    db = _schema(t, p["database"])
    c = connect(p, database=False)
    try:
        with c.cursor() as cur:
            cur.execute("SELECT COLUMN_NAME, COLUMN_KEY FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION",
                        (db, name))
            meta = cur.fetchall()
            if not meta:
                raise ValueError(f"{name} 在这个数据源上不存在")
            cur.execute("SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
                        "AND CONSTRAINT_NAME = 'PRIMARY' ORDER BY ORDINAL_POSITION", (db, name))
            pk = [r["COLUMN_NAME"] for r in cur.fetchall()]
            cols = [m["COLUMN_NAME"] for m in meta]
            masked = {col: _masked(t, col) for col in cols}
            sel = ", ".join(("NULL AS " if masked[col] else "") + dm.q(col) for col in cols)  # 打码的列不读
            order = " ORDER BY " + ", ".join(f"{dm.q(k)} DESC" for k in pk) if pk else ""
            cur.execute(f"SELECT {sel} FROM {dm.q(db)}.{dm.q(name)}{order} LIMIT %s OFFSET %s", (limit + 1, offset))
            rows = cur.fetchall()
    finally:
        c.close()
    more = len(rows) > limit
    out = []
    for r in rows[:limit]:
        if t["private"] and r.get("extra_content"):
            r["extra_content"] = _clean_extra(r["extra_content"])
        out.append({col: ("****" if masked[col] else cell(r[col])) for col in cols})
    return {"name": name, "columns": [{"name": col, "masked": masked[col], "pk": col in pk} for col in cols], "rows": out,
            "offset": offset, "limit": limit, "more": more, "order": "主键倒序" if pk else "无主键（表里的物理顺序）"}


# ---------------------------------------------------------------- 迁移任务
class Job:
    """后台任务：kind = migrate（迁移：src → dst）或 ensure（补表：在 dst 上建缺的表、空表补数据；src = 复制数据的来源，可空）。"""

    def __init__(self, src, dst, names, opts, kind="migrate"):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.src, self.dst, self.names, self.opts = src, dst, names, opts
        self.status, self.lines, self.results = "running", [], []
        self.started, self.finished, self.stop_flag = time.time(), None, False
        self.thread = None

    def log(self, msg):
        self.lines.append({"t": time.time(), "msg": str(msg)})
        del self.lines[:-3000]

    def view(self, since=0):
        return {"id": self.id, "kind": self.kind, "status": self.status, "from": public(self.src) if self.src else None, "to": public(self.dst),
                "tables": self.names, "opts": vars(self.opts), "started": self.started, "finished": self.finished,
                "stopping": self.stop_flag and self.status == "running", "done": len(self.results), "total": len(self.names), "results": self.results,
                "log": self.lines[since:], "log_total": len(self.lines)}


JOBS = {}
_jobs_lock = threading.Lock()


def options(o):
    """页面传来的迁移选项 → db_migrate 用的参数（和命令行同名同含义）。"""
    if_exists = o.get("if_exists") or "keep"
    mode = o.get("mode") or "ignore"
    if if_exists not in dm.IF_EXISTS:
        raise ValueError(f"目标已有同名表的处理方式不对：{if_exists}")
    if mode not in dm.MODES:
        raise ValueError(f"写入方式不对：{mode}")
    return SimpleNamespace(if_exists=if_exists, mode=mode, schema_only=bool(o.get("schema_only")), resume=bool(o.get("resume")),
                           chunk=5000, batch=1000, limit=max(0, int(o.get("limit") or 0)), workers=max(1, min(int(o.get("workers") or 2), 8)),
                           verify=o.get("verify", True) is not False, comments=o.get("comments", True) is not False)


def start(prefs, payload):
    """开一个迁移任务（后台线程）。drop / truncate 要输入目标库名确认；含设置表要单独确认。"""
    src, dst = get(prefs, payload.get("from")), get(prefs, payload.get("to"))
    if dm.same_place(src, dst):
        raise ValueError("源和目标是同一个实例的同一个库")
    a = options(payload)
    cat = {t["name"]: t for t in catalog()}
    names = list(dict.fromkeys(payload.get("tables") or []))
    if not names:
        raise ValueError("没选表")
    bad = [n for n in names if n not in cat]
    if bad:
        raise ValueError("这些不是工作台的表：" + "、".join(bad))
    other = [n for n in names if cat[n]["schema"]]
    if other:
        raise ValueError("这些表配置在别的库里（库名.表名），这里不迁：" + "、".join(other))
    if a.if_exists in ("drop", "truncate") and payload.get("confirm") != dst["database"]:
        raise ValueError(f"「{'删表重建' if a.if_exists == 'drop' else '清空重推'}」会删掉目标库里同名表的数据：请输入目标库名 {dst['database']} 确认")
    if T.settings in names and not payload.get("confirm_settings"):
        raise ValueError(f"{T.settings} 存着 AI Key 和数据源密码，迁过去目标库的人都能看到：确认要迁请勾选")
    return _launch(Job(src, dst, names, a), _run)


def _launch(job, target):
    """登记任务并在后台线程里跑；同一个目标同时只能有一个任务。"""
    with _jobs_lock:
        busy = [j for j in JOBS.values() if j.status == "running" and dm.same_place(j.dst, job.dst)]
        if busy:
            raise ValueError("已经有任务正在往这个目标写（迁移或补表），等它结束或先停掉")
        JOBS[job.id] = job
        for old in sorted(JOBS.values(), key=lambda j: j.started)[:-30]:  # 只留最近 30 个
            if old.status != "running":
                JOBS.pop(old.id, None)
    job.thread = threading.Thread(target=target, args=(job,), name=f"{job.kind}-{job.id}", daemon=True)
    job.thread.start()
    return job.view()


def _run(job):
    from workbench.services.ops import table_sync
    src, dst, a = dict(job.src), dict(job.dst), job.opts
    stop_ = lambda: job.stop_flag  # noqa: E731
    try:
        sc = dm.connect(src)
        try:
            dm.prep_source(sc)
            have = {n for n, k in dm.list_tables(sc, src["database"]) if k == "BASE TABLE"}
            base = [n for n in job.names if n in have]
            infos = {n: dm.table_info(sc, src["database"], n) for n in base}
        finally:
            sc.close()
        miss = [n for n in job.names if n not in have]
        job.log(f"源 {src['name']}（{src['host']}:{src['port']}/{src['database']}）→ 目标 {dst['name']}（{dst['host']}:{dst['port']}/{dst['database']}）")
        est = sum(int(i["rows_est"] or 0) for i in infos.values())
        job.log(f"要迁 {len(base)} 张表，估算 {est:,} 行；目标已有同名表：{ {'keep': '保留并补数据', 'drop': '删表重建', 'truncate': '清空重推', 'skip': '跳过'}[a.if_exists]}"
                f"；写入：{ {'ignore': '主键冲突跳过', 'replace': '覆盖', 'insert': '冲突报错'}[a.mode]}"
                + ("；只建表" if a.schema_only else "") + ("；断点续推" if a.resume else ""))
        if miss:
            job.log(f"源库没有的 {len(miss)} 张（{'、'.join(miss)}）：在目标库按项目建表语句建表" + ("" if a.schema_only else "，空表从 data/ 补数据"))
        ok = True
        if base:
            r = dm.run(src, dst, a, base, infos, (), job.log, should_stop=stop_, on_result=job.results.append)
            ok = r["ok"]
        if miss and not job.stop_flag:
            job.log(f"—— 补建源库没有的表（{len(miss)} 张）")
            table_sync.ensure_database(dst)
            res = table_sync.ensure(dst, miss, fill=not a.schema_only, log=job.log, should_stop=stop_,
                                    on_result=lambda r: job.results.append(dict(r, action="源库没有 → " + r["action"])))
            ok = ok and not any(r["error"] for r in res)
        if getattr(a, "comments", False) and not job.stop_flag:
            _sync_comments(job, dst, base)
        job.status = "stopped" if job.stop_flag else ("done" if ok else "failed")
    except Exception as e:  # noqa: BLE001
        job.log(f"✗ 出错：{_err(e)}")
        job.status = "stopped" if job.stop_flag else "failed"
    finally:
        job.finished = time.time()


def _sync_comments(job, p, names):
    """迁过去的表按源库的定义建，注释可能是旧的：同步成项目的（只改注释）。"""
    from workbench.services.ops import table_sync
    if not names:
        return
    job.log("—— 目标表的表 / 字段注释同步成项目的")
    try:
        res = table_sync.comment_apply(p, names, job.log)
        job.log(f"注释：{sum(1 for r in res if r['changed'])} 张表有改动，其余已一致" if res else "注释：都已一致")
    except Exception as e:  # noqa: BLE001  注释同步失败不影响迁移结果
        job.log(f"✗ 同步注释出错（数据已迁完）：{_err(e)}")


# ---------------------------------------------------------------- 补表（数据地图「补齐缺的表」）
def plan(p):
    """这个数据源上缺哪些表、每张缺的表的数据从哪来：{missing: [{name, group, desc, how, files}], present: n}。"""
    from workbench.services.ops import table_sync
    have = _have(p)
    out = []
    for t in catalog():
        if t["schema"] or t["name"] in have:
            continue
        out.append({"name": t["name"], "group": t["group"], "desc": t["desc"], **table_sync.plan(t["name"])})
    return {"missing": out, "present": sum(1 for t in catalog() if t["name"] in have)}


def _have(p):
    c = connect(p, database=False)
    try:
        with c.cursor() as cur:
            cur.execute("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s", (p["database"],))
            return {r["TABLE_NAME"] for r in cur.fetchall()}
    finally:
        c.close()


def start_ensure(prefs, payload):
    """开一个补表任务：在数据源 ds 上建缺的表；fill 时空表从 copy_from（另一个数据源）复制，没有就从 data/ 补。"""
    dst = get(prefs, payload.get("ds"))
    src = get(prefs, payload["copy_from"]) if payload.get("copy_from") else None
    if src and dm.same_place(src, dst):
        raise ValueError("复制数据的来源和要补表的是同一个库")
    cat = {t["name"]: t for t in catalog()}
    names = list(dict.fromkeys(payload.get("tables") or []))
    if not names:
        names = [m["name"] for m in plan(dst)["missing"]]
        if not names:
            raise ValueError("这个数据源上工作台的表都在，没有缺的")
    bad = [n for n in names if n not in cat]
    if bad:
        raise ValueError("这些不是工作台的表：" + "、".join(bad))
    other = [n for n in names if cat[n]["schema"]]
    if other:
        raise ValueError("这些表配置在别的库里（库名.表名），这里不补：" + "、".join(other))
    if src and T.settings in names and not payload.get("confirm_settings"):
        raise ValueError(f"{T.settings} 存着 AI Key 和数据源密码，从别的库复制过来目标库的人都能看到：确认要复制请勾选")
    opts = SimpleNamespace(fill=payload.get("fill", True) is not False)
    return _launch(Job(src, dst, names, opts, kind="ensure"), _run_ensure)


def _run_ensure(job):
    from workbench.services.ops import table_sync
    dst, a = dict(job.dst), job.opts
    try:
        job.log(f"在 {dst['name']}（{dst['host']}:{dst['port']}/{dst['database']}）补 {len(job.names)} 张表："
                + ("只建表" if not a.fill else f"缺的建表，空表从 {job.src['name']} 复制数据（它也没有的从 data/ 补）" if job.src else "缺的建表，空表从 data/ 补数据"))
        res = table_sync.ensure(dst, job.names, fill=a.fill, copy_from=dict(job.src) if job.src else None, log=job.log,
                                should_stop=lambda: job.stop_flag, on_result=job.results.append)
        bad = [r for r in res if r["error"]]
        job.log(f"完成：{len(res) - len(bad)} / {len(res)} 张表成功" + (f"；失败：{'、'.join(r['name'] for r in bad)}" if bad else ""))
        job.status = "stopped" if job.stop_flag else ("failed" if bad else "done")
    except Exception as e:  # noqa: BLE001
        job.log(f"✗ 出错：{_err(e)}")
        job.status = "stopped" if job.stop_flag else "failed"
    finally:
        job.finished = time.time()


# ---------------------------------------------------------------- 注释
def comment_diff(p):
    """这个数据源上工作台的表，注释和项目不一致的地方。"""
    from workbench.services.ops import table_sync
    return {"items": table_sync.comment_diff(p, [t["name"] for t in catalog() if not t["schema"]])}


def comment_apply(p, names=None):
    from workbench.services.ops import table_sync
    cat = [t["name"] for t in catalog() if not t["schema"]]
    names = [n for n in (names or cat) if n in cat]
    lines = []
    res = table_sync.comment_apply(p, names, lines.append)
    return {"results": res, "log": lines}


def stop(jid):
    j = JOBS.get(jid)
    if not j:
        raise ValueError("任务不存在（服务重启过？）")
    if j.status == "running":
        j.stop_flag = True
        j.log("收到停止：正在推的表写完当前这段就停，没开始的表不迁")
    return j.view()


def job(jid, since=0):
    j = JOBS.get(jid)
    if not j:
        raise ValueError("任务不存在（服务重启过？）")
    return j.view(since)


def jobs():
    return [{k: v for k, v in j.view().items() if k not in ("log", "results")} for j in sorted(JOBS.values(), key=lambda j: -j.started)]
