"""把仓库里带的客户景区表 CSV（data/scenic/pft_ai_dim_prd_scenic_base_yr_f.csv）导进 MySQL。用于新环境 / 空库。

    python run.py import-scenic                 # 表不存在就建表，然后只插入表里还没有的景区（按 scenic_id）
    python run.py import-scenic --dry-run       # 只看会插入多少条

已有的景区一行都不改（核对结果 approval / ctrip_poi_info 等不会被覆盖）。表名在 config.yaml 的 tables.scenic，
连接参数同工作台（MYSQL_HOST / MYSQL_PORT / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DB）。导入后启动工作台会自动补上核对用的字段。
"""
import argparse
import csv

from workbench.core import db
from workbench.config import settings
from workbench.repositories import schema

DEFAULT_CSV = settings.path("data_dir") / "scenic" / "pft_ai_dim_prd_scenic_base_yr_f.csv"  # config.yaml paths.data_dir


def read_csv(path=DEFAULT_CSV):
    """景区 CSV → (列名, 行)。"""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rd = csv.DictReader(fh)
        return [c for c in rd.fieldnames if c], list(rd)


def insert_rows(cur, table, cols, rows):
    """只插入表里有的列；已有的景区不动（INSERT IGNORE）。返回插入条数。"""
    sql = f"INSERT IGNORE INTO {table} ({', '.join(db.ident(c) for c in cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
    n = 0
    for i in range(0, len(rows), 1000):
        n += cur.executemany(sql, [[(r.get(c) if r.get(c) not in ("", None) else None) for c in cols] for r in rows[i:i + 1000]]) or 0
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default=str(DEFAULT_CSV), help="景区表 CSV，默认仓库里的 data/scenic/…")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    args = ap.parse_args(argv)
    cols, rows = read_csv(args.csv)
    id_col = schema.COLS["id"]
    if id_col not in cols:
        raise SystemExit(f"CSV 里没有 {id_col} 列")
    with db.cursor() as cur:
        exists = db.table_exists(cur, schema.SCENIC_TABLE)
        have = set()
        if exists:
            cur.execute(f"SELECT {db.ident(id_col)} id FROM {schema.SCENIC_TABLE}")
            have = {str(r["id"]) for r in cur.fetchall()}
        todo = [r for r in rows if r[id_col] and r[id_col] not in have]
        print(f"CSV {len(rows)} 个景区；表{'已存在，已有 ' + str(len(have)) + ' 个' if exists else '不存在，会新建'}；要插入 {len(todo)} 个")
        if args.dry_run or not todo:
            return 0
        if not exists:  # 建表语句（字段类型、注释）见 repositories/table_docs.py；字段名和 CSV 不同的才退回按 CSV 建
            from workbench.repositories import table_docs
            ddl = table_docs.customer_ddl("scenic").replace(table_docs._q(settings.tables.scenic), schema.SCENIC_TABLE, 1)
            if id_col == "scenic_id":
                cur.execute(ddl)
            else:
                defs = ",\n  ".join(f"{db.ident(c)} {'VARCHAR(64) NOT NULL' if c == id_col else 'TEXT NULL'}" for c in cols)
                cur.execute(f"CREATE TABLE {schema.SCENIC_TABLE} (\n  {defs},\n  PRIMARY KEY ({db.ident(id_col)})\n) DEFAULT CHARSET=utf8mb4 COMMENT='客户景区表'")
        cur.execute(f"SHOW COLUMNS FROM {schema.SCENIC_TABLE}")
        table_cols = {r["Field"] for r in cur.fetchall()}
        cols = [c for c in cols if c in table_cols]
        insert_rows(cur, schema.SCENIC_TABLE, cols, todo)
        print(f"已插入 {len(todo)} 个景区到 {schema.SCENIC_TABLE.strip('`')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
