"""数据访问层 · 生成数据的多模态思维链（ai-label/2.0 标准 JSON）。

一条生成记录（客服会话 / 讲解评价 / 个性化讲解 / 票务推荐）一行：dataset + record_id 为主键，std_json 是完整标准 JSON
（raw + media + perception + reasoning + output + quality + meta）。生成记录本身的表不动：客服会话的 source 每轮都存一份，
把思维链塞进去太占空间，所以单独一张表，导出标准 JSON / 微调样本时按 ID 取。
"""
import json

from workbench.config import settings
from workbench.core.db import cursor, ident

TABLE = ident(settings.tables.cot_label)
DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
  dataset VARCHAR(32) NOT NULL COMMENT 'cs_label / ge_label / nar_label / rec_label',
  record_id VARCHAR(96) NOT NULL COMMENT '生成记录的 ID（session_id / eval_task_id / request_id）',
  status VARCHAR(16) NOT NULL COMMENT 'ok 校验通过 / review 需复核',
  needs_review TINYINT NOT NULL DEFAULT 0,
  model VARCHAR(128) NULL, prompt_version VARCHAR(32) NULL, run_id VARCHAR(40) NULL,
  problems TEXT NULL COMMENT '校验问题（JSON 数组）',
  std_json LONGTEXT NOT NULL COMMENT 'ai-label/2.0 标准 JSON（感知 + 五步推理 + 结果）',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (dataset, record_id), KEY idx_status (dataset, status), KEY idx_updated (dataset, updated_at)
) DEFAULT CHARSET=utf8mb4 COMMENT='生成数据的多模态思维链（ai-label/2.0 标准 JSON）'"""
_READY = set()


def ensure(cur=None):
    if cur is not None:
        cur.execute(DDL)
        return
    with cursor() as c:
        c.execute(DDL)


def save(cur, std, status, problems=(), run_id=""):
    """存一条（同一条记录再来一次就覆盖）。cur 用写生成记录的同一个连接。"""
    key = id(cur.connection) if hasattr(cur, "connection") else None
    if key not in _READY:
        cur.execute(DDL)
        _READY.add(key)
    m = std.get("meta") or {}
    cur.execute(f"""INSERT INTO {TABLE} (dataset, record_id, status, needs_review, model, prompt_version, run_id, problems, std_json)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE status=VALUES(status), needs_review=VALUES(needs_review), model=VALUES(model),
                    prompt_version=VALUES(prompt_version), run_id=VALUES(run_id), problems=VALUES(problems), std_json=VALUES(std_json)""",
                (m.get("dataset"), str(m.get("source_record_id"))[:96], status, int(bool((std.get("quality") or {}).get("needs_review"))),
                 (m.get("model") or None) and str(m["model"])[:128], m.get("prompt_version"), (run_id or None) and str(run_id)[:40],
                 json.dumps(list(problems), ensure_ascii=False), json.dumps(std, ensure_ascii=False)))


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
