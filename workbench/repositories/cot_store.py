"""数据访问层 · 生成数据的多模态思维链（ai-label/2.0 标准 JSON）。

一条生成记录（客服会话 / 讲解评价 / 个性化讲解 / 票务推荐）一行：dataset + record_id 为主键，std_json 是完整标准 JSON
（raw + media + perception + reasoning + output + quality + meta）。生成记录本身的表不动：客服会话的 source 每轮都存一份，
把思维链塞进去太占空间，所以单独一张表，导出标准 JSON / 微调样本时按 ID 取。
"""
import json

from workbench.config import settings
from workbench.repositories.table_docs import commented
from workbench.core.db import cursor, ident

TABLE = ident(settings.tables.cot_label)
DDL = commented(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
  dataset VARCHAR(32) NOT NULL COMMENT 'cs_label / ge_label / nar_label / rec_label',
  record_id VARCHAR(96) NOT NULL COMMENT '生成记录的 ID（session_id / eval_task_id / request_id）',
  status VARCHAR(16) NOT NULL COMMENT 'ok 校验通过 / review 需复核',
  needs_review TINYINT NOT NULL DEFAULT 0,
  model VARCHAR(128) NULL, prompt_version VARCHAR(32) NULL, run_id VARCHAR(40) NULL,
  problems TEXT NULL COMMENT '校验问题（JSON 数组）',
  std_json LONGTEXT NOT NULL COMMENT 'ai-label/2.0 标准 JSON（感知 + 五步推理 + 结果）',
  src_snapshot LONGTEXT NULL COMMENT '第一次写回前源表这一行的原值（SEN：AI 结果列 + label_review_flag），清理 / 删除时原样还原；只在第一次写入时存',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (dataset, record_id), KEY idx_status (dataset, status), KEY idx_updated (dataset, updated_at), KEY idx_run (dataset, run_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='生成数据的多模态思维链（ai-label/2.0 标准 JSON）'""")
_READY = set()


def ensure(cur=None):
    if cur is not None:
        cur.execute(DDL)
        return
    with cursor() as c:
        c.execute(DDL)


def ensure_run_index(cur):
    """老库补 idx_run：标注任务按批次数「本任务标了几条」（任务列表每隔两秒刷新一次），没索引要扫全表。"""
    cur.execute(f"SHOW INDEX FROM {TABLE} WHERE Key_name = 'idx_run'")
    if not cur.fetchall():
        cur.execute(f"ALTER TABLE {TABLE} ADD KEY idx_run (dataset, run_id)")


def ensure_snapshot_col(cur):
    """老库补 src_snapshot 列（SEN 写回前源表原值的备份）。"""
    cur.execute(f"SHOW COLUMNS FROM {TABLE} LIKE 'src_snapshot'")
    if not cur.fetchall():
        cur.execute(f"ALTER TABLE {TABLE} ADD COLUMN src_snapshot LONGTEXT NULL COMMENT '第一次写回前源表这一行的原值，清理 / 删除时原样还原' AFTER std_json")


def save(cur, std, status, problems=(), run_id="", snapshot=None):
    """存一条（同一条记录再来一次就覆盖）。cur 用写生成记录的同一个连接。
    snapshot：写回会覆盖源表的列时，第一次写回前这一行的原值（dict）；只在第一次插入时存，重标不覆盖（否则存进去的就是上次 AI 的结果）。"""
    key = id(cur.connection) if hasattr(cur, "connection") else None
    if key not in _READY:
        cur.execute(DDL)
        ensure_snapshot_col(cur)
        _READY.add(key)
    m = std.get("meta") or {}
    snap = None if snapshot is None else json.dumps(snapshot, ensure_ascii=False, default=str)
    cur.execute(f"""INSERT INTO {TABLE} (dataset, record_id, status, needs_review, model, prompt_version, run_id, problems, std_json, src_snapshot)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE status=VALUES(status), needs_review=VALUES(needs_review), model=VALUES(model),
                    prompt_version=VALUES(prompt_version), run_id=VALUES(run_id), problems=VALUES(problems), std_json=VALUES(std_json)""",
                (m.get("dataset"), str(m.get("source_record_id"))[:96], status, int(bool((std.get("quality") or {}).get("needs_review"))),
                 (m.get("model") or None) and str(m["model"])[:128], m.get("prompt_version"), (run_id or None) and str(run_id)[:40],
                 json.dumps(list(problems), ensure_ascii=False), json.dumps(std, ensure_ascii=False), snap))


def load(dataset, ids, cur=None):
    """按 ID 取标准 JSON：{record_id: std}。表还没建（从没生成过思维链）返回 {}。"""
    ids = [str(x) for x in ids if x is not None]
    if not ids:
        return {}

    def run(c):
        out = {}
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            c.execute(f"SELECT record_id, std_json FROM {TABLE} WHERE dataset = %s AND record_id IN ({','.join(['%s'] * len(chunk))})",
                      [dataset, *chunk])
            for r in c.fetchall():
                rid, js = (r["record_id"], r["std_json"]) if isinstance(r, dict) else r
                out[rid] = json.loads(js)
        return out
    try:
        if cur is not None:
            return run(cur)
        with cursor() as c:
            return run(c)
    except Exception as e:  # noqa: BLE001
        if "doesn't exist" in str(e) or "1146" in str(e):
            return {}
        raise


def snapshots(dataset, ids, cur=None):
    """有思维链的记录 → 第一次写回前的源表原值：{record_id: dict 或 None（老数据没存）}。没有思维链的不在结果里。不取 std_json。"""
    ids = [str(x) for x in ids if x is not None]
    if not ids:
        return {}

    def run(c, col):
        out = {}
        for i in range(0, len(ids), 1000):
            chunk = ids[i:i + 1000]
            c.execute(f"SELECT record_id, {col} AS snap FROM {TABLE} WHERE dataset = %s AND record_id IN ({','.join(['%s'] * len(chunk))})",
                      [dataset, *chunk])
            for r in c.fetchall():
                rid, js = (r["record_id"], r["snap"]) if isinstance(r, dict) else r
                out[rid] = json.loads(js) if js else None
        return out

    def go(c):
        try:
            return run(c, "src_snapshot")
        except Exception as e:  # noqa: BLE001
            if "1054" in str(e) or "Unknown column" in str(e):  # 老表还没这一列
                return run(c, "NULL")
            raise
    try:
        if cur is not None:
            return go(cur)
        with cursor() as c:
            return go(c)
    except Exception as e:  # noqa: BLE001
        if "doesn't exist" in str(e) or "1146" in str(e):
            return {}
        raise


def all_ids(dataset, cur=None):
    """这个数据集所有有思维链的记录 ID（表还没建返回 []）。"""
    def go(c):
        c.execute(f"SELECT record_id FROM {TABLE} WHERE dataset = %s", (dataset,))
        return [r["record_id"] if isinstance(r, dict) else r[0] for r in c.fetchall()]
    try:
        if cur is not None:
            return go(cur)
        with cursor() as c:
            return go(c)
    except Exception as e:  # noqa: BLE001
        if "doesn't exist" in str(e) or "1146" in str(e):
            return []
        raise


def ids_in_runs(dataset, ids, run_ids, cur=None):
    """这些 ID 里，思维链是这几个批次（run_id）写的：续跑时跳过本任务已经标过的。run_ids=None：不限批次（历史上任何任务标过的）。
    表还没建返回空集。"""
    ids = [str(x) for x in ids if x]
    runs = None if run_ids is None else [str(x) for x in run_ids if x]
    if not ids or runs == []:
        return set()

    def go(c):
        out = set()
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            c.execute(f"SELECT record_id FROM {TABLE} WHERE dataset = %s AND record_id IN ({','.join(['%s'] * len(chunk))})"
                      + (f" AND run_id IN ({','.join(['%s'] * len(runs))})" if runs else ""), [dataset, *chunk, *(runs or [])])
            out |= {r["record_id"] if isinstance(r, dict) else r[0] for r in c.fetchall()}
        return out
    try:
        if cur is not None:
            return go(cur)
        with cursor() as c:
            return go(c)
    except Exception as e:  # noqa: BLE001
        if "doesn't exist" in str(e) or "1146" in str(e):
            return set()
        raise


def have(dataset, ids):
    """这些 ID 里已经有思维链的（补写时跳过）。"""
    return set(load(dataset, ids))


def delete(dataset, record_ids=None):
    """清理数据时同步删：record_ids 不给 = 这个数据集全部。"""
    with cursor() as c:
        c.execute(DDL)
        if record_ids is None:
            return c.execute(f"DELETE FROM {TABLE} WHERE dataset = %s", (dataset,))
        n = 0
        ids = [str(x) for x in record_ids]
        for i in range(0, len(ids), 1000):
            chunk = ids[i:i + 1000]
            n += c.execute(f"DELETE FROM {TABLE} WHERE dataset = %s AND record_id IN ({','.join(['%s'] * len(chunk))})", [dataset, *chunk])
        return n


def run_ids(dataset, record_ids):
    """这些记录的思维链各是哪次任务写的：{run_id: 条数}。"""
    out = {}
    ids = [str(x) for x in record_ids or [] if x]
    with cursor() as c:
        c.execute(DDL)
        for i in range(0, len(ids), 1000):
            chunk = ids[i:i + 1000]
            c.execute(f"SELECT run_id, COUNT(*) n FROM {TABLE} WHERE dataset = %s AND record_id IN ({','.join(['%s'] * len(chunk))}) GROUP BY run_id",
                      [dataset, *chunk])
            for r in c.fetchall():
                out[r["run_id"] or ""] = out.get(r["run_id"] or "", 0) + int(r["n"])
    return out


def _where(dataset, f):
    """筛选：review=ok / review；run_id；q = 记录 ID 片段。"""
    f = f or {}
    where, args = ["dataset = %s"], [dataset]
    if f.get("review") in ("ok", "review"):
        where.append("needs_review = %s")
        args.append(int(f["review"] == "review"))
    if f.get("run_id"):  # 一次任务可能有好几批（生成分几轮），逗号分隔
        rids = [x.strip() for x in str(f["run_id"]).split(",") if x.strip()]
        where.append(f"run_id IN ({','.join(['%s'] * len(rids))})")
        args += rids
    if f.get("q"):
        where.append("record_id LIKE %s")
        args.append(f"%{f['q']}%")
    if f.get("discard"):  # SEN 评论类别：any = 不是正常标注的（含按旧口径剔除的）；其余是具体类别
        if f["discard"] == "any":
            where.append(f"{DISCARD} NOT IN ('正常标注', 'null')")
        else:
            where.append(f"{DISCARD} = %s")
            args.append(f["discard"])
    return " AND ".join(where), args


DISCARD = "COALESCE(JSON_UNQUOTE(JSON_EXTRACT(std_json, '$.output.discard')), '正常标注')"


def discarded_ids(dataset, old_versions, cur=None):
    """标成剔除类别（不是正常标注）、且是用 old_versions 这几版（口径改之前的）提示词标的记录 ID：要按新口径重标的。表还没建返回 []。"""
    vs = list(old_versions)

    def go(c):
        c.execute(f"SELECT record_id FROM {TABLE} WHERE dataset = %s AND {DISCARD} NOT IN ('正常标注', 'null')"
                  f" AND (prompt_version IS NULL OR prompt_version IN ({','.join(['%s'] * len(vs))}))", (dataset, *vs))
        return [r["record_id"] if isinstance(r, dict) else r[0] for r in c.fetchall()]
    try:
        if cur is not None:
            return go(cur)
        with cursor() as c:
            return go(c)
    except Exception as e:  # noqa: BLE001
        if "doesn't exist" in str(e) or "1146" in str(e):
            return []
        raise


def stats(dataset):
    """这个数据集有多少条思维链、其中需复核多少。"""
    with cursor() as c:
        c.execute(DDL)
        c.execute(f"SELECT COUNT(*) n, COALESCE(SUM(needs_review), 0) r, MAX(updated_at) last FROM {TABLE} WHERE dataset = %s", (dataset,))
        r = c.fetchone()
    last = r["last"]
    return dict(total=int(r["n"] or 0), review=int(r["r"] or 0), ok=int(r["n"] or 0) - int(r["r"] or 0),
                last=last.isoformat(sep=" ") if hasattr(last, "isoformat") else last)


def page(dataset, f=None, offset=0, limit=50):
    """分页列出（新的在前）：不含整段标准 JSON，只给列表要用的字段 + std（调用方取摘要）。"""
    where, args = _where(dataset, f)
    with cursor() as c:
        c.execute(DDL)
        c.execute(f"SELECT COUNT(*) n FROM {TABLE} WHERE {where}", args)
        total = int(c.fetchone()["n"] or 0)
        c.execute(f"SELECT record_id, status, needs_review, model, prompt_version, run_id, problems, std_json, updated_at FROM {TABLE}"
                  f" WHERE {where} ORDER BY updated_at DESC, record_id LIMIT %s OFFSET %s", args + [int(limit), int(offset)])
        rows = c.fetchall()
    out = []
    for r in rows:
        try:
            probs = json.loads(r["problems"] or "[]")
        except ValueError:
            probs = []
        out.append(dict(record_id=r["record_id"], status=r["status"], needs_review=bool(r["needs_review"]), model=r["model"],
                        prompt_version=r["prompt_version"], run_id=r["run_id"], problems=probs, std=json.loads(r["std_json"]),
                        updated_at=r["updated_at"].isoformat(sep=" ") if hasattr(r["updated_at"], "isoformat") else r["updated_at"]))
    return dict(total=total, items=out)


def iter_std(dataset, f=None, batch=500):
    """按筛选条件流式取标准 JSON（导出用）。"""
    where, args = _where(dataset, f)
    last = ""
    with cursor() as c:
        c.execute(DDL)
        while True:
            c.execute(f"SELECT record_id, std_json FROM {TABLE} WHERE {where} AND record_id > %s ORDER BY record_id LIMIT %s", args + [last, batch])
            rows = c.fetchall()
            if not rows:
                return
            for r in rows:
                yield json.loads(r["std_json"])
            last = rows[-1]["record_id"]
