"""数据访问层 · 生成水印（断点续跑）。

每个训练数据集按「生成单元」产出样本，一个单元 = 同一份资料的第几版：
    cs_rewrite   原始对话ID|版本                     （客服对话 · 改写）
    cs_expand    景区ID|主题|版本（景点讲解主题是 culture@知识单元ID） （客服对话 · 扩展）
    guide_eval   知识单元ID|版本                     （讲解内容评价）
    guide_narr   知识单元ID|版本                     （个性化讲解）
    img_label    label_task_id（imgl_<景区>_<图片>_v<版本>）（AI 标注 · 景点图像识别）

样本写进 MySQL 后，紧接着在水印表 gen_watermark 记一行「这个单元已完成」，样本的 source 里也带同样的水印
（source.watermark = {dataset, key, run_id}）。再次开始时以水印表为准跳过已完成的单元：
中途停掉、换电脑、换目录、清了 out/ 都不会重复调用模型。样本 ID 由单元算出，同一单元万一重跑也是覆盖，不会多出一条。

status：done = 已生成入库；skipped = 模型判定不该生成（如客服改写时原问题不是在问这个景区），也不再调用。
清理数据时同步删水印，被清掉的单元下次会重新生成。
"""
import json
import secrets
import time

from workbench.config import settings
from workbench.repositories.table_docs import commented
from workbench.core.db import cursor, ident, table_exists

TABLE = ident(settings.tables.watermark)
DATASETS = {
    "cs_rewrite": "客服对话（改写）", "cs_expand": "客服对话（扩展）", "guide_eval": "讲解内容评价", "guide_narr": "个性化讲解",
    "img_label": "AI 标注 · 景点图像识别", "review_fix": "历史需复核 · 思维链自检修复",
}
DDL = commented(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
  dataset VARCHAR(32) NOT NULL COMMENT '数据集：cs_rewrite / cs_expand / guide_eval / guide_narr / img_label / review_fix',
  gen_key VARCHAR(255) NOT NULL COMMENT '生成单元（同一份资料的第几版），见模块说明',
  status VARCHAR(16) NOT NULL DEFAULT 'done' COMMENT 'done 已生成入库 / skipped 模型判定不生成，不再调用',
  record_id VARCHAR(96) NULL COMMENT '产出的样本 ID（session_id / eval_task_id / request_id / label_task_id）',
  run_id VARCHAR(40) NULL COMMENT '哪一次任务产出的（开始时间 + 随机串）；backfill = 从已有数据补的',
  model VARCHAR(128) NULL, needs_review TINYINT NULL COMMENT '产出时是否需复核',
  note VARCHAR(255) NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (dataset, gen_key), KEY idx_record (dataset, record_id), KEY idx_updated (dataset, updated_at), KEY idx_run (run_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='训练数据生成水印：已完成的生成单元（断点续跑，不重复调用模型）'""")


def new_run_id():
    return time.strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3)


def stamp(rec_source, dataset, key, run_id):
    """把水印写进样本的 source（和水印表同一个 key，任何一条样本都能追到是哪个单元、哪次任务产出的）。"""
    rec_source["watermark"] = dict(dataset=dataset, key=key, run_id=run_id)
    return rec_source


def key_from_source(dataset, src):
    """已有样本的 source → 生成单元 key（补水印、清理数据时用）。认不出返回 None。"""
    src = src or {}
    wm = src.get("watermark") or {}
    if wm.get("key"):
        return wm["key"]
    v = src.get("variant")
    if v in (None, ""):
        return None
    if dataset == "cs_rewrite":
        return f"{src['dialogue_id']}|{v}" if src.get("dialogue_id") else None
    if dataset == "cs_expand":
        topic = src.get("topic")
        if topic == "culture" and (src.get("knowledge") or {}).get("unit_id"):
            topic = "culture@" + src["knowledge"]["unit_id"]
        return f"{src['scenic_id']}|{topic}|{v}" if src.get("scenic_id") and topic else None
    if dataset in ("guide_eval", "guide_narr"):
        return f"{src['unit_id']}|{v}" if src.get("unit_id") else None
    return None


def ensure(cur=None):
    if cur is not None:
        cur.execute(DDL)
        return
    with cursor() as c:
        c.execute(DDL)


def done_keys(dataset, statuses=("done", "skipped")):
    """已完成的单元（断点）。"""
    with cursor() as cur:
        cur.execute(DDL)
        cur.execute(f"SELECT gen_key FROM {TABLE} WHERE dataset=%s AND status IN ({','.join(['%s'] * len(statuses))})", (dataset, *statuses))
        return {r["gen_key"] for r in cur.fetchall()}


def mark(cur, dataset, key, record_id=None, run_id=None, status="done", model=None, needs_review=None, note=None):
    """记一个单元已完成（同一单元再来一次就更新，不会多一行）。cur 用写样本的同一个连接，紧跟在写样本之后。"""
    cur.execute(f"""INSERT INTO {TABLE} (dataset, gen_key, status, record_id, run_id, model, needs_review, note) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE status=VALUES(status), record_id=COALESCE(VALUES(record_id), record_id), run_id=VALUES(run_id),
                    model=COALESCE(VALUES(model), model), needs_review=VALUES(needs_review), note=VALUES(note)""",
                (dataset, str(key)[:255], status, record_id, run_id, (model or None) and str(model)[:128],
                 None if needs_review is None else int(bool(needs_review)), (note or None) and str(note)[:255]))


def mark_many(dataset, keys, run_id="backfill", status="done", note=None):
    """批量补水印（已有的不动）。返回新增条数。"""
    keys = [k for k in keys if k]
    if not keys:
        return 0
    n = 0
    with cursor() as cur:
        cur.execute(DDL)
        for i in range(0, len(keys), 2000):
            chunk = keys[i:i + 2000]
            n += cur.executemany(f"INSERT IGNORE INTO {TABLE} (dataset, gen_key, status, run_id, note) VALUES (%s,%s,%s,%s,%s)",
                                 [(dataset, str(k)[:255], status, run_id, note) for k in chunk]) or 0
    return n


def unmark(dataset, keys=None, record_ids=None):
    """去掉水印（清理数据后调用）：keys / record_ids 都不给 = 这个数据集全部。返回删掉的行数。"""
    with cursor() as cur:
        cur.execute(DDL)
        if keys is None and record_ids is None:
            return cur.execute(f"DELETE FROM {TABLE} WHERE dataset=%s", (dataset,)) or 0
        n = 0
        for col, vals in (("gen_key", keys), ("record_id", record_ids)):
            vals = [x for x in (vals or []) if x]
            for i in range(0, len(vals), 2000):
                chunk = vals[i:i + 2000]
                n += cur.execute(f"DELETE FROM {TABLE} WHERE dataset=%s AND {col} IN ({','.join(['%s'] * len(chunk))})", (dataset, *chunk)) or 0
        return n


def run_ids(dataset, keys=None, record_ids=None):
    """这些单元各是哪次任务（run_id）生成的：{run_id: 条数}。删标注结果时用来判断是不是正在跑的任务的、要不要补标。"""
    out = {}
    with cursor() as cur:
        cur.execute(DDL)
        for col, vals in (("gen_key", keys), ("record_id", record_ids)):
            vals = [x for x in (vals or []) if x]
            for i in range(0, len(vals), 2000):
                chunk = vals[i:i + 2000]
                cur.execute(f"SELECT run_id, COUNT(*) n FROM {TABLE} WHERE dataset=%s AND {col} IN ({','.join(['%s'] * len(chunk))}) GROUP BY run_id",
                            (dataset, *chunk))
                for r in cur.fetchall():
                    out[r["run_id"] or ""] = out.get(r["run_id"] or "", 0) + int(r["n"])
    return out


def summary():
    """每个数据集：已完成 / 跳过 / 其中需复核 / 最近一次任务。"""
    out = {k: dict(name=v, done=0, skipped=0, review=0, last_run=None, last_at=None) for k, v in DATASETS.items()}
    with cursor() as cur:
        cur.execute(DDL)
        cur.execute(f"""SELECT dataset, SUM(status='done') done, SUM(status='skipped') skipped, SUM(needs_review=1) review, MAX(updated_at) last_at
                        FROM {TABLE} GROUP BY dataset""")
        for r in cur.fetchall():
            d = out.setdefault(r["dataset"], dict(name=r["dataset"]))
            d.update(done=int(r["done"] or 0), skipped=int(r["skipped"] or 0), review=int(r["review"] or 0), last_at=str(r["last_at"] or "") or None)
        for ds in out:
            cur.execute(f"SELECT run_id FROM {TABLE} WHERE dataset=%s ORDER BY updated_at DESC LIMIT 1", (ds,))
            r = cur.fetchone()
            out[ds]["last_run"] = r["run_id"] if r else None
    return out


# ---------------------------------------------------------------- 从已有数据补水印（第一次用、或换了库 / 目录）
def _cs_sources(method, batch=5000):
    """客服两张表里某种生成方式的样本：(session_id, source)。按 session_id 分页，表大也不占内存。"""
    st, tt = ident(settings.tables.cs_session), ident(settings.tables.cs_turn)
    last = ""
    with cursor() as cur:
        if not table_exists(cur, st):
            return
        while True:
            cur.execute(f"""SELECT s.session_id, t.source FROM {st} s JOIN {tt} t ON t.session_id = s.session_id AND t.travel_date = s.travel_date
                            AND t.turn_no = 1 WHERE t.source LIKE %s AND s.session_id > %s ORDER BY s.session_id LIMIT {batch}""",
                        (f'%"generate_method": "{method}"%', last))
            rows = cur.fetchall()
            if not rows:
                return
            for r in rows:
                yield r["session_id"], r["source"]
            last = rows[-1]["session_id"]


def _record_sources(table_name, id_col, batch=5000):
    t = ident(table_name)
    last = ""
    with cursor() as cur:
        if not table_exists(cur, t):
            return
        while True:
            cur.execute(f"SELECT {id_col} id, record_json FROM {t} WHERE {id_col} > %s ORDER BY {id_col} LIMIT {batch}", (last,))
            rows = cur.fetchall()
            if not rows:
                return
            for r in rows:
                try:
                    yield r["id"], (json.loads(r["record_json"]) or {}).get("source")
                except ValueError:
                    yield r["id"], None
            last = rows[-1]["id"]


def backfill(dataset, file_keys=(), log=print):
    """按已有数据补水印：库里已有的样本（从 source 算出单元 key）+ 本机进度文件里的 key。已有水印的不动。返回新增条数。"""
    rows = []  # (key, record_id)
    if dataset in ("cs_rewrite", "cs_expand"):
        method = "llm_rewrite" if dataset == "cs_rewrite" else "llm_expand"
        for sid, src in _cs_sources(method):
            try:
                rows.append((key_from_source(dataset, json.loads(src or "{}")), sid))
            except ValueError:
                pass
    elif dataset in ("guide_eval", "guide_narr"):
        tname, idc = (settings.tables.guide_eval, "eval_task_id") if dataset == "guide_eval" else (settings.tables.guide_narr, "request_id")
        rows = [(key_from_source(dataset, src), rid) for rid, src in _record_sources(tname, idc)]
    elif dataset == "img_label":
        t = ident(settings.tables.img_label_task)
        with cursor() as cur:
            if table_exists(cur, t):
                cur.execute(f"SELECT label_task_id FROM {t}")
                rows = [(r["label_task_id"], r["label_task_id"]) for r in cur.fetchall()]
    have = done_keys(dataset)
    new = [(k, rid) for k, rid in rows if k and k not in have]
    with cursor() as cur:
        for i in range(0, len(new), 2000):
            chunk = new[i:i + 2000]
            cur.executemany(f"INSERT IGNORE INTO {TABLE} (dataset, gen_key, status, record_id, run_id, note) VALUES (%s,%s,'done',%s,'backfill','从已有数据补')",
                            [(dataset, k[:255], rid) for k, rid in chunk])
    have.update(k for k, _ in new)
    extra = [k for k in set(file_keys) if k not in have]
    n_file = mark_many(dataset, extra, note="从本机进度文件补") if extra else 0
    if new or n_file:
        log(f"水印：{DATASETS.get(dataset, dataset)} 从已有数据补了 {len(new)} 条" + (f"、从本机进度文件补了 {n_file} 条" if n_file else ""))
    return len(new) + n_file


def resume_keys(dataset, file_keys=(), log=print):
    """开始生成前调用：第一次（水印表里这个数据集还没有记录）先按已有数据补，然后返回全部已完成的 key。"""
    keys = done_keys(dataset)
    if not keys or set(file_keys) - keys:
        backfill(dataset, file_keys, log=log)
        keys = done_keys(dataset)
    return keys
