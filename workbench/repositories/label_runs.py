"""数据访问层 · AI 标注任务记录（工作台「AI 标注 → 标注任务」）。

一次标注任务一行：哪个数据集、什么参数、状态、阶段、进度、统计、最近的日志。服务重启后记录还在；
任务排队依次跑（status=queued，按 ID 先后）；服务重启时还在跑的任务自动放回队列接着跑（stats.resume_from = interrupted），排队的重启后接着排；
点「继续」按同样参数重跑——生成和标注都有断点水印，不会重复调用模型，生成任务接着生成到目标条数。
逐条的处理明细（提示词、模型返回）量大，只在服务内存里保留最近 1000 条。
"""
import json

from workbench.config import settings
from workbench.repositories.table_docs import commented
from workbench.core.db import cursor, ident

TABLE = ident(settings.tables.label_run)
DDL = commented(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
  id BIGINT NOT NULL AUTO_INCREMENT,
  dataset VARCHAR(16) NOT NULL COMMENT 'img / cs / ge / nar / sen',
  action VARCHAR(16) NOT NULL COMMENT 'generate 生成 + 思维链 / fill 补写思维链 / label 已有语料直接标注 / fix 自检修复历史需复核',
  name VARCHAR(200) NULL,
  params TEXT NULL COMMENT '任务参数（JSON）',
  status VARCHAR(16) NOT NULL DEFAULT 'created' COMMENT 'created 未开始 / queued 排队 / running / done / failed / cancelled / interrupted',
  stage VARCHAR(32) NULL COMMENT '当前阶段',
  done INT NOT NULL DEFAULT 0, total INT NOT NULL DEFAULT 0,
  stats TEXT NULL COMMENT '统计（JSON）',
  log MEDIUMTEXT NULL COMMENT '最近的日志（JSON 数组）',
  error TEXT NULL,
  created_by VARCHAR(64) NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP, started_at DATETIME NULL, finished_at DATETIME NULL,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id), KEY idx_ds (dataset, id), KEY idx_status (status)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 标注任务记录（参数、状态、进度、统计、日志）'""")
JSON_COLS = ("params", "stats", "log")
COLS = ("dataset", "action", "name", "params", "status", "stage", "done", "total", "stats", "log", "error", "created_by",
        "started_at", "finished_at")
_ready = []


def ensure(cur):
    if not _ready:
        cur.execute(DDL)
        _ready.append(1)


def _out(row):
    if not row:
        return None
    for k in JSON_COLS:
        try:
            row[k] = json.loads(row[k]) if row.get(k) else ({} if k != "log" else [])
        except ValueError:
            row[k] = {} if k != "log" else []
    for k in ("created_at", "started_at", "finished_at", "updated_at"):
        if hasattr(row.get(k), "isoformat"):
            row[k] = row[k].isoformat(sep=" ")
    return row


def _val(k, v):
    return json.dumps(v, ensure_ascii=False, default=str) if k in JSON_COLS and v is not None else v


class MysqlStore:
    """任务记录存 MySQL。和 MemStore（测试用）接口一样。"""

    def create(self, **fields):
        ks = [k for k in COLS if k in fields]
        with cursor() as cur:
            ensure(cur)
            cur.execute(f"INSERT INTO {TABLE} ({','.join(ks)}) VALUES ({','.join(['%s'] * len(ks))})", [_val(k, fields[k]) for k in ks])
            return cur.lastrowid

    def update(self, tid, **fields):
        ks = [k for k in COLS if k in fields]
        if not ks:
            return
        with cursor() as cur:
            ensure(cur)
            cur.execute(f"UPDATE {TABLE} SET {','.join(f'{k}=%s' for k in ks)} WHERE id=%s", [_val(k, fields[k]) for k in ks] + [tid])

    def get(self, tid):
        with cursor() as cur:
            ensure(cur)
            cur.execute(f"SELECT * FROM {TABLE} WHERE id=%s", (tid,))
            return _out(cur.fetchone())

    def list(self, dataset="", offset=0, limit=50):
        where, args = ("WHERE dataset=%s", [dataset]) if dataset else ("", [])
        with cursor() as cur:
            ensure(cur)
            cur.execute(f"SELECT COUNT(*) n FROM {TABLE} {where}", args)
            total = int(cur.fetchone()["n"])
            cur.execute(f"SELECT id, dataset, action, name, params, status, stage, done, total, stats, error, created_by, created_at, started_at,"
                        f" finished_at, updated_at FROM {TABLE} {where} ORDER BY id DESC LIMIT %s OFFSET %s", args + [int(limit), int(offset)])
            return dict(total=total, items=[_out(r) for r in cur.fetchall()])

    def delete(self, ids):
        ids = [int(x) for x in ids]
        if not ids:
            return 0
        with cursor() as cur:
            ensure(cur)
            return cur.execute(f"DELETE FROM {TABLE} WHERE id IN ({','.join(['%s'] * len(ids))})", ids)

    def finished_ids(self, dataset):
        """可以删的（不在跑的）任务记录。"""
        with cursor() as cur:
            ensure(cur)
            cur.execute(f"SELECT id FROM {TABLE} WHERE dataset=%s AND status <> 'running'", (dataset,))
            return [r["id"] for r in cur.fetchall()]

    def queued(self):
        """排队中的任务（先建的先跑）。"""
        with cursor() as cur:
            ensure(cur)
            cur.execute(f"SELECT * FROM {TABLE} WHERE status='queued' ORDER BY id")
            return [_out(r) for r in cur.fetchall()]

    def requeue_running(self):
        """服务启动时：上次没跑完（被重启打断）的放回队列接着跑，记下 resume_from=interrupted。返回任务 ID。"""
        with cursor() as cur:
            ensure(cur)
            cur.execute(f"SELECT id, stats FROM {TABLE} WHERE status='running' ORDER BY id")
            rows = [_out(r) for r in cur.fetchall()]
            for r in rows:
                cur.execute(f"UPDATE {TABLE} SET status='queued', stage=NULL, stats=%s WHERE id=%s",
                            (_val("stats", dict(r.get("stats") or {}, resume_from="interrupted")), r["id"]))
            return [r["id"] for r in rows]


class MemStore:
    """内存版（测试 / 没有 MySQL 时）。"""

    def __init__(self):
        self.rows, self.seq = {}, 0

    def create(self, **fields):
        self.seq += 1
        self.rows[self.seq] = {**{k: None for k in COLS}, "done": 0, "total": 0, "status": "created", **fields, "id": self.seq}
        return self.seq

    def update(self, tid, **fields):
        if tid in self.rows:
            self.rows[tid].update({k: v for k, v in fields.items() if k in COLS})

    def get(self, tid):
        r = self.rows.get(int(tid))
        return json.loads(json.dumps(r, default=str)) if r else None

    def list(self, dataset="", offset=0, limit=50):
        rows = [r for _, r in sorted(self.rows.items(), reverse=True) if not dataset or r["dataset"] == dataset]
        return dict(total=len(rows), items=[self.get(r["id"]) for r in rows[offset:offset + limit]])

    def delete(self, ids):
        n = 0
        for i in ids:
            n += self.rows.pop(int(i), None) is not None
        return n

    def finished_ids(self, dataset):
        return [i for i, r in self.rows.items() if r["dataset"] == dataset and r["status"] != "running"]

    def queued(self):
        return [self.get(i) for i, r in sorted(self.rows.items()) if r["status"] == "queued"]

    def requeue_running(self):
        ids = []
        for i, r in sorted(self.rows.items()):
            if r["status"] == "running":
                r.update(status="queued", stage=None, stats=dict(r.get("stats") or {}, resume_from="interrupted"))
                ids.append(i)
        return ids
