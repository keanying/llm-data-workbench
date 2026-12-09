"""全国景区基础信息与携程实时门票价格及主页详情表（dim_prd_scenic_ctrip_ticket_price_f）：建表 + 从 CSV 导入。

用法：
    python run.py import-ticket-price                      # 默认读 data/ticket/ 下最新的 CSV
    python run.py import-ticket-price 文件.csv             # 指定文件
表名 tables.ticket_price（默认 dim_prd_scenic_ctrip_ticket_price_f），按 scenic_id 覆盖写入（同一景区新数据替换旧数据，别的景区不动）。
命名按《建表命名规范》：dim（维度表）_prd（产品域）_scenic_ctrip_ticket_price（景区携程门票价格）_f（非分区全量）。
谁用：客服「按景区数据扩展」（票价、优待政策、开放时间、官方电话、服务设施、景区介绍），讲解评价 GE / 个性化讲解 NAR（景区介绍、开放时间）。
读取见 workbench/services/synth/scenic_ctrip.py：先查库，库连不上 / 没表 / 空表时读本地 CSV。
数据地图「补齐缺的表」、python run.py ensure-tables 也会用默认文件建表补数。
"""
import csv
import sys

import pymysql

from workbench.config import settings
from workbench.core import db
from workbench.repositories import schema
from workbench.repositories.table_docs import commented

TABLE = schema.ident(settings.tables.ticket_price)
DIR = settings.path("data_dir") / "ticket"
PATTERN = "*.csv"

DDL = commented(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
  scenic_id VARCHAR(32) NOT NULL, scenic_name VARCHAR(255) DEFAULT NULL, scenic_alias VARCHAR(512) DEFAULT NULL,
  province_name VARCHAR(64) DEFAULT NULL, city_name VARCHAR(64) DEFAULT NULL, district_name VARCHAR(64) DEFAULT NULL,
  scenic_grade_level VARCHAR(16) DEFAULT NULL, scenic_main_type VARCHAR(64) DEFAULT NULL, scenic_sub_type VARCHAR(64) DEFAULT NULL,
  open_status_type VARCHAR(32) DEFAULT NULL, is_free_flag TINYINT(1) DEFAULT NULL,
  ticket_adult_weekday_amt DECIMAL(18,6) DEFAULT NULL, ticket_adult_peak_amt DECIMAL(18,6) DEFAULT NULL, ticket_adult_low_amt DECIMAL(18,6) DEFAULT NULL,
  ticket_preferential_amt DECIMAL(18,6) DEFAULT NULL, ticket_transit_amt DECIMAL(18,6) DEFAULT NULL, ticket_combo_amt DECIMAL(18,6) DEFAULT NULL,
  ctrip_match_status VARCHAR(32) DEFAULT NULL, ctrip_poi_id BIGINT(20) DEFAULT NULL, ctrip_business_id BIGINT(20) DEFAULT NULL,
  ctrip_poi_name VARCHAR(255) DEFAULT NULL, ctrip_district_name VARCHAR(64) DEFAULT NULL, ctrip_grade VARCHAR(16) DEFAULT NULL,
  ctrip_is_free TINYINT(1) DEFAULT NULL, ctrip_price_type_desc VARCHAR(32) DEFAULT NULL, ctrip_price DECIMAL(10,2) DEFAULT NULL,
  ctrip_market_price DECIMAL(10,2) DEFAULT NULL, ctrip_discount_amt DECIMAL(10,2) DEFAULT NULL,
  ctrip_comment_score DECIMAL(3,1) DEFAULT NULL, ctrip_comment_count INT(11) DEFAULT NULL, ctrip_heat_score DECIMAL(4,1) DEFAULT NULL,
  ctrip_booking_tags VARCHAR(128) DEFAULT NULL, ctrip_distance_km DECIMAL(10,2) DEFAULT NULL, ctrip_detail_url VARCHAR(512) DEFAULT NULL,
  ctrip_fetch_time DATETIME DEFAULT NULL,
  ctrip_intro MEDIUMTEXT DEFAULT NULL, ctrip_open_time TEXT DEFAULT NULL, ctrip_preferential_policy TEXT DEFAULT NULL,
  ctrip_official_phone VARCHAR(255) DEFAULT NULL, ctrip_service_facilities TEXT DEFAULT NULL,
  PRIMARY KEY (scenic_id),
  KEY idx_ctrip_poi_id (ctrip_poi_id),
  KEY idx_province_city_grade (province_name, city_name, scenic_grade_level),
  KEY idx_match_status_price (ctrip_match_status, ctrip_is_free, ctrip_price)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国景区基础信息与携程实时门票价格及主页详情表'""", "ticket_price")

NAMES = ["scenic_id", "scenic_name", "scenic_alias", "province_name", "city_name", "district_name", "scenic_grade_level", "scenic_main_type",
         "scenic_sub_type", "open_status_type", "is_free_flag", "ticket_adult_weekday_amt", "ticket_adult_peak_amt", "ticket_adult_low_amt",
         "ticket_preferential_amt", "ticket_transit_amt", "ticket_combo_amt", "ctrip_match_status", "ctrip_poi_id", "ctrip_business_id",
         "ctrip_poi_name", "ctrip_district_name", "ctrip_grade", "ctrip_is_free", "ctrip_price_type_desc", "ctrip_price", "ctrip_market_price",
         "ctrip_discount_amt", "ctrip_comment_score", "ctrip_comment_count", "ctrip_heat_score", "ctrip_booking_tags", "ctrip_distance_km",
         "ctrip_detail_url", "ctrip_fetch_time", "ctrip_intro", "ctrip_open_time", "ctrip_preferential_policy", "ctrip_official_phone",
         "ctrip_service_facilities"]
DETAIL = ["ctrip_intro", "ctrip_open_time", "ctrip_preferential_policy", "ctrip_official_phone", "ctrip_service_facilities"]  # 主页详情：旧版文件没有也能导


def default_csv():
    """data/ticket/ 下最新的 CSV；没有返回 None。"""
    fs = sorted(DIR.glob(PATTERN)) if DIR.is_dir() else []
    return fs[-1] if fs else None


def read_rows(path):
    """CSV → [{字段: 值}]（空串转 None；scenic_id 去重取最后一行；缺列报错，主页详情 5 列可缺）。"""
    csv.field_size_limit(1 << 30)  # 景区介绍、优待政策可能很长
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return []
    missing = [c for c in NAMES if c not in rows[0] and c not in DETAIL]
    if missing:
        raise ValueError(f"{path} 缺少列：{missing}")
    out = {}
    for r in rows:
        sid = (r.get("scenic_id") or "").strip()
        if sid:
            out[sid] = {c: ((r.get(c) or "").strip() or None) for c in NAMES}
    return list(out.values())


def write(cur, rows, batch=500):
    """按 scenic_id 覆盖写入，返回写入行数。"""
    sql = (f"INSERT INTO {TABLE} ({','.join(NAMES)}) VALUES ({','.join(['%s'] * len(NAMES))}) "
           f"ON DUPLICATE KEY UPDATE {','.join(f'{c}=VALUES({c})' for c in NAMES if c != 'scenic_id')}")
    n = 0
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        cur.executemany(sql, [[r[c] for c in NAMES] for r in part])
        n += len(part)
    return n


def upgrade(cur):
    """旧版表（没有主页详情 5 列 / 列名是 ota_*）→ 当前结构：缺的列补上。旧的 ota_* 版本直接重建（表里只有导入的数据，重导即可）。"""
    if not db.table_exists(cur, TABLE):
        return
    cur.execute(f"SHOW COLUMNS FROM {TABLE}")
    have = {r["Field"] for r in cur.fetchall()}
    if "ctrip_price" not in have:  # 旧版 ota_* 字段名
        cur.execute(f"DROP TABLE {TABLE}")
        return
    for c in DETAIL:
        if c not in have:
            typ = {"ctrip_intro": "MEDIUMTEXT", "ctrip_official_phone": "VARCHAR(255)"}.get(c, "TEXT")
            cur.execute(f"ALTER TABLE {TABLE} ADD COLUMN {c} {typ} DEFAULT NULL")


def main(path=None):
    path = path or default_csv()
    if not path:
        sys.exit(f"没找到票价文件：把 CSV 放到 {DIR}，或 python run.py import-ticket-price 文件.csv")
    rows = read_rows(path)
    conn = pymysql.connect(**{**db.DB, "autocommit": False, "cursorclass": pymysql.cursors.DictCursor})
    try:
        with conn.cursor() as cur:
            upgrade(cur)
            cur.execute(DDL.replace("DEFAULT CHARSET=utf8mb4", schema.charset_clause(cur)))
            schema.align_collation(cur, TABLE, "scenic_id")
            n = write(cur, rows)
        conn.commit()
    finally:
        conn.close()
    print(f"导入 {n} 行 -> {TABLE}（{path}）")


def cli(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) > 1 or (argv and argv[0] in ("-h", "--help")):
        sys.exit(__doc__)
    main(argv[0] if argv else None)


if __name__ == "__main__":
    cli()
