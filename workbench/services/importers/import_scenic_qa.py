"""景区用户问答明细表（ods_opr_scenic_qa_detail_di）：建表 + 从 CSV / ZIP 导入。

用法：
    python run.py import-scenic-qa                       # 默认读 data/qa/ 下最新的 .zip / .csv
    python run.py import-scenic-qa 文件.zip|文件.csv      # 指定文件（zip 里取第一个 CSV，不用解压）
表名 tables.scenic_qa（默认 ods_opr_scenic_qa_detail_di），按主键（scenic_id, channel, qa_id, qa_type, an_id）覆盖写入，重复导入不会多出行。
命名按《建表命名规范》：ods（贴源层）_opr（运营域）_scenic_qa_detail（景区问答明细）_di（按天增量，分区字段 travel_date 取 qa_time 的日期）。
一行一条提问或回答：qa_id 是问题ID（提问行和回答行都填所属问题的 askId），an_id 是回答ID（提问行为空串，回答行为 replyId）；
按 scenic_id + qa_id 就能取到一个问题和它的全部回答，问 / 答用 qa_type 区分。
旧格式文件（没有 an_id 列，回答行的 qa_id 是 replyId、靠 ask_url 里的 askId 对提问）导入时自动转成新格式；
库里的旧结构表（没有 an_id 列）导入前会删掉重建（表里只有导入的数据，重导即可恢复）。
数据地图「补齐缺的表」、python run.py ensure-tables 也会用默认文件建表补数。
"""
import csv
import io
import re
import sys
import zipfile

import pymysql

from workbench.config import settings
from workbench.core import db
from workbench.repositories import schema
from workbench.repositories.table_docs import commented

TABLE = schema.ident(settings.tables.scenic_qa)
DIR = settings.path("data_dir") / "qa"
CHARSET = "DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci"

DDL = commented(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
  scenic_id VARCHAR(32) NOT NULL, scenic_name VARCHAR(255) DEFAULT NULL, channel VARCHAR(20) NOT NULL, ask_url VARCHAR(255) DEFAULT NULL,
  qa_id VARCHAR(64) NOT NULL, an_id VARCHAR(64) NOT NULL DEFAULT '', qa_type VARCHAR(16) NOT NULL, qa_content TEXT DEFAULT NULL, qa_time DATETIME DEFAULT NULL,
  create_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, update_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  travel_date DATE NOT NULL,
  PRIMARY KEY (scenic_id, channel, qa_id, qa_type, an_id),
  KEY idx_qa_id (qa_id),
  KEY idx_scenic_qa (scenic_id, qa_id),
  KEY idx_travel_date (travel_date),
  KEY idx_scenic_date (scenic_id, travel_date),
  KEY idx_qa_time (qa_time)
) ENGINE=InnoDB {CHARSET} COMMENT='景区用户问答明细表（ODS层）'""", "scenic_qa")

NAMES = ["scenic_id", "scenic_name", "channel", "ask_url", "qa_id", "an_id", "qa_type", "qa_content", "qa_time", "create_time", "update_time", "travel_date"]
NEED = ["scenic_id", "channel", "qa_id", "qa_type"]  # 主键（an_id 提问行为空串，单独校验）
PK = [*NEED, "an_id"]
ASK_RE = re.compile(r"askId=(\d+)")
TYPES = ("question", "answer")


def default_file():
    """data/qa/ 下最新的 .zip / .csv；没有返回 None。"""
    fs = sorted([*DIR.glob("*.zip"), *DIR.glob("*.csv")]) if DIR.is_dir() else []
    return fs[-1] if fs else None


def _open(path):
    path = str(path)
    if path.lower().endswith(".zip"):
        z = zipfile.ZipFile(path)
        names = [n for n in z.namelist() if n.lower().endswith(".csv") and not n.startswith("__MACOSX")]
        if not names:
            raise ValueError(f"{path} 里没有 CSV")
        return io.TextIOWrapper(z.open(names[0]), encoding="utf-8-sig", newline="")
    return open(path, encoding="utf-8-sig", newline="")


def iter_rows(path, bad=None):
    """逐行读（文件 200 多 MB，不一次读进内存）→ {字段: 值}：空串转 None（an_id 提问行为空串），
    主键缺 / qa_type 不认识 / 回答缺 an_id 的跳过（记进 bad 计数）。
    旧格式（没有 an_id 列）：回答行的 qa_id（replyId）挪到 an_id，qa_id 换成 ask_url 里的 askId；提问行 an_id 填空串。
    travel_date 空时取 qa_time 的日期；create_time / update_time 空时交给库默认值。"""
    csv.field_size_limit(1 << 30)
    bad = bad if bad is not None else {}
    with _open(path) as f:
        r = csv.DictReader(f)
        cols = r.fieldnames or []
        old = "an_id" not in cols
        missing = [c for c in NAMES if c not in cols and c not in ("an_id", "create_time", "update_time", "travel_date")]
        if missing:
            raise ValueError(f"{path} 缺少列：{missing}")
        for row in r:
            v = {c: ((row.get(c) or "").strip() or None) for c in NAMES}  # 只去首尾空白，正文里的换行保留
            if old and v["qa_type"] == "answer":
                m = ASK_RE.search(v["ask_url"] or "")
                v["an_id"], v["qa_id"] = v["qa_id"], (m.group(1) if m else None)
            if v["qa_type"] == "question":
                v["an_id"] = ""  # 提问行回答ID固定空串（主键的一部分，不能是 NULL）
            why = ("缺主键" if not all(v[c] for c in NEED) else "qa_type 不认识" if v["qa_type"] not in TYPES
                   else "回答缺 an_id" if v["qa_type"] == "answer" and not v["an_id"] else None)
            if why:
                bad[why] = bad.get(why, 0) + 1
                continue
            if not v["travel_date"] and v["qa_time"]:
                v["travel_date"] = v["qa_time"][:10]
            if not v["travel_date"]:
                bad["没有日期"] = bad.get("没有日期", 0) + 1
                continue
            v["travel_date"] = v["travel_date"][:10]
            yield v


def write(cur, rows, batch=2000, commit=None, log=None):
    """按主键覆盖写入（rows 可以是生成器），返回写入行数。commit：每批后调用（大文件分批提交）。"""
    vals = ["COALESCE(%s,CURRENT_TIMESTAMP)" if c in ("create_time", "update_time") else "%s" for c in NAMES]  # 文件里没给时间用库的当前时间
    sql = (f"INSERT INTO {TABLE} ({','.join(NAMES)}) VALUES ({','.join(vals)}) "
           f"ON DUPLICATE KEY UPDATE {','.join(f'{c}=VALUES({c})' for c in NAMES if c not in PK and c != 'create_time')}")
    n, part = 0, []

    def flush():
        nonlocal n
        cur.executemany(sql, [[r[c] for c in NAMES] for r in part])
        n += len(part)
        part.clear()
        if commit:
            commit()
        if log and n % 100_000 < batch:
            log(f"  已写入 {n} 行")
    for r in rows:
        part.append(r)
        if len(part) >= batch:
            flush()
    if part:
        flush()
    return n


def _count(cur, sql, args):
    cur.execute(sql, args)
    row = cur.fetchone()
    return (list(row.values()) if isinstance(row, dict) else list(row or [0]))[0] or 0


def upgrade(cur):
    """旧结构的表（没有 an_id 列）删掉，好按新结构重建。返回是否删了。"""
    parts = settings.tables.scenic_qa.split(".")
    db_name, name = (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])
    q = ("SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=" + ("%s" if db_name else "DATABASE()") + " AND TABLE_NAME=%s")
    a = (db_name, name) if db_name else (name,)
    if not _count(cur, q, a) or _count(cur, q + " AND COLUMN_NAME='an_id'", a):
        return False
    cur.execute(f"DROP TABLE {TABLE}")
    return True


def ensure(cur):
    upgrade(cur)
    cur.execute(DDL.replace(CHARSET, schema.charset_clause(cur)))
    schema.align_collation(cur, TABLE, "scenic_id")


def main(path=None):
    path = path or default_file()
    if not path:
        sys.exit(f"没找到问答文件：把 ZIP / CSV 放到 {DIR}，或 python run.py import-scenic-qa 文件.zip")
    bad = {}
    conn = pymysql.connect(**{**db.DB, "autocommit": False, "cursorclass": pymysql.cursors.DictCursor})
    try:
        with conn.cursor() as cur:
            ensure(cur)
            conn.commit()
            n = write(cur, iter_rows(path, bad), commit=conn.commit, log=print)
        conn.commit()
    finally:
        conn.close()
    print(f"导入 {n} 行 -> {TABLE}（{path}）" + (f"；跳过 {sum(bad.values())} 行：{bad}" if bad else ""))
    return n


def cli(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) > 1 or (argv and argv[0] in ("-h", "--help")):
        sys.exit(__doc__)
    main(argv[0] if argv else None)


if __name__ == "__main__":
    cli()
