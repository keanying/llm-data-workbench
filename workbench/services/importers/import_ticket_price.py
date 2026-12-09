"""景区 OTA 门票价格宽表（dws_prd_scenic_ota_ticket_price_f）：建表 + 从 CSV 导入。客服「按景区数据扩展」报价、推荐票型时用。

用法：
    python run.py import-ticket-price                      # 默认读 data/ticket/ 下最新的 CSV
    python run.py import-ticket-price 文件.csv             # 指定文件
表名 tables.ticket_price（默认 dws_prd_scenic_ota_ticket_price_f），按 scenic_id 覆盖写入（同一景区新数据替换旧数据，别的景区不动）。
命名按《建表命名规范》：dws（主题宽表）_prd（产品域）_scenic_ota_ticket_price（景区 OTA 门票价格）_f（非分区全量）；
CSV 用规范字段名，或采集原始列名（ctrip_price、ctrip_comment_count…，见 COLS 第二列）都能导。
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
  scenic_id VARCHAR(64) NOT NULL, scenic_name VARCHAR(255) DEFAULT NULL, scenic_alias VARCHAR(255) DEFAULT NULL,
  province_name VARCHAR(64) DEFAULT NULL, city_name VARCHAR(64) DEFAULT NULL, district_name VARCHAR(64) DEFAULT NULL,
  scenic_grade_level VARCHAR(16) DEFAULT NULL, scenic_main_type VARCHAR(32) DEFAULT NULL, scenic_sub_type VARCHAR(64) DEFAULT NULL,
  open_status_type VARCHAR(32) DEFAULT NULL, is_free_flag TINYINT DEFAULT NULL,
  ticket_adult_weekday_amt DECIMAL(18,6) DEFAULT NULL, ticket_adult_peak_amt DECIMAL(18,6) DEFAULT NULL, ticket_adult_low_amt DECIMAL(18,6) DEFAULT NULL,
  ticket_preferential_amt DECIMAL(18,6) DEFAULT NULL, ticket_transit_amt DECIMAL(18,6) DEFAULT NULL, ticket_combo_amt DECIMAL(18,6) DEFAULT NULL,
  ota_platform_code VARCHAR(16) NOT NULL DEFAULT 'ctrip', ota_match_type VARCHAR(32) NOT NULL,
  ota_poi_id BIGINT DEFAULT NULL, ota_business_id BIGINT DEFAULT NULL, ota_poi_name VARCHAR(255) DEFAULT NULL,
  ota_district_name VARCHAR(64) DEFAULT NULL, ota_grade_level VARCHAR(16) DEFAULT NULL, ota_is_free_flag TINYINT DEFAULT NULL,
  ota_price_type VARCHAR(32) DEFAULT NULL, ota_ticket_price_amt DECIMAL(10,2) DEFAULT NULL, ota_market_price_amt DECIMAL(10,2) DEFAULT NULL,
  ota_discount_amt DECIMAL(10,2) DEFAULT NULL, ota_comment_score DECIMAL(3,1) DEFAULT NULL, ota_comment_qty INT DEFAULT NULL,
  ota_heat_score DECIMAL(4,1) DEFAULT NULL, ota_booking_tag_desc VARCHAR(255) DEFAULT NULL, ota_distance_km DECIMAL(10,2) DEFAULT NULL,
  ota_detail_url VARCHAR(512) DEFAULT NULL, ota_fetch_time DATETIME DEFAULT NULL,
  PRIMARY KEY (scenic_id),
  KEY idx_province_city (province_name, city_name),
  KEY idx_grade_level (scenic_grade_level),
  KEY idx_ota_match_type (ota_match_type),
  KEY idx_ota_poi_id (ota_poi_id),
  KEY idx_ota_ticket_price_amt (ota_ticket_price_amt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='景区 OTA 门票价格与热度宽表'""", "ticket_price")

# (表字段, 采集原始 CSV 的列名)
COLS = [("scenic_id", None), ("scenic_name", None), ("scenic_alias", None), ("province_name", None), ("city_name", None), ("district_name", None),
        ("scenic_grade_level", None), ("scenic_main_type", None), ("scenic_sub_type", None), ("open_status_type", None), ("is_free_flag", None),
        ("ticket_adult_weekday_amt", None), ("ticket_adult_peak_amt", None), ("ticket_adult_low_amt", None), ("ticket_preferential_amt", None),
        ("ticket_transit_amt", None), ("ticket_combo_amt", None), ("ota_platform_code", None), ("ota_match_type", "ctrip_match_status"),
        ("ota_poi_id", "ctrip_poi_id"), ("ota_business_id", "ctrip_business_id"), ("ota_poi_name", "ctrip_poi_name"),
        ("ota_district_name", "ctrip_district_name"), ("ota_grade_level", "ctrip_grade"), ("ota_is_free_flag", "ctrip_is_free"),
        ("ota_price_type", "ctrip_price_type_desc"), ("ota_ticket_price_amt", "ctrip_price"), ("ota_market_price_amt", "ctrip_market_price"),
        ("ota_discount_amt", "ctrip_discount_amt"), ("ota_comment_score", "ctrip_comment_score"), ("ota_comment_qty", "ctrip_comment_count"),
        ("ota_heat_score", "ctrip_heat_score"), ("ota_booking_tag_desc", "ctrip_booking_tags"), ("ota_distance_km", "ctrip_distance_km"),
        ("ota_detail_url", "ctrip_detail_url"), ("ota_fetch_time", "ctrip_fetch_time")]
NAMES = [c for c, _ in COLS]


def default_csv():
    """data/ticket/ 下最新的 CSV；没有返回 None。"""
    fs = sorted(DIR.glob(PATTERN)) if DIR.is_dir() else []
    return fs[-1] if fs else None


def read_rows(path):
    """CSV → [{表字段: 值}]（规范列名或采集原始列名都认；空串转 None；scenic_id 去重取最后一行；缺列报错）。"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return []
    have = set(rows[0])
    pick = {c: (c if c in have else src if src in have else None) for c, src in COLS}
    missing = [c for c, k in pick.items() if k is None and c != "ota_platform_code"]
    if missing:
        raise ValueError(f"{path} 缺少列：{missing}")
    out = {}
    for r in rows:
        sid = (r[pick["scenic_id"]] or "").strip()
        if sid:
            x = {c: ((r[k] or "").strip() or None) if k else None for c, k in pick.items()}
            x["ota_platform_code"] = x["ota_platform_code"] or "ctrip"
            out[sid] = x
    return list(out.values())


def write(cur, rows, batch=1000):
    """按 scenic_id 覆盖写入，返回写入行数。"""
    sql = (f"INSERT INTO {TABLE} ({','.join(NAMES)}) VALUES ({','.join(['%s'] * len(NAMES))}) "
           f"ON DUPLICATE KEY UPDATE {','.join(f'{c}=VALUES({c})' for c in NAMES if c != 'scenic_id')}")
    n = 0
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        cur.executemany(sql, [[r[c] for c in NAMES] for r in part])
        n += len(part)
    return n


def main(path=None):
    path = path or default_csv()
    if not path:
        sys.exit(f"没找到票价文件：把 CSV 放到 {DIR}，或 python run.py import-ticket-price 文件.csv")
    rows = read_rows(path)
    conn = pymysql.connect(**{**db.DB, "autocommit": False})
    try:
        with conn.cursor() as cur:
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
