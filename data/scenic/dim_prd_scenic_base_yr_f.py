#!/usr/bin/python
# -*- coding: utf-8 -*-
"""
@Time ：2026/12/10 18:54
@Auth ：keanying
@File ：dim_prd_scenic_base_yr_f.py
@IDE  ：PyCharm
@Motto：ABC(Always Be Coding)

携程景区与问答数据 MySQL 批量入库脚本
====================================
使用方式：
1. 安装依赖（仅需纯 Python 驱动）：
   pip install pymysql

2. 在下方 MYSQL_CONFIG 填写你的 MySQL 连接信息，并核对 CSV / SQL 文件路径。

3. 运行脚本：
   python3 import_to_mysql.py

特性：
- 自动按 DDL 创建表（CREATE TABLE IF NOT EXISTS），支持 utf8mb4（含表情与长图文 Markdown）
- 自动处理空字符串 -> NULL（兼容 MySQL 严格模式，不报数值/日期格式错误）
- 默认采用 INSERT ... ON DUPLICATE KEY UPDATE，支持断点重跑、幂等覆盖更新
- 分批提交并实时输出入库速度与预计剩余时间；若单批异常会自动降级逐行定位报错行
"""

import csv
import os
import re
import sys
import time

try:
    import pymysql
except ImportError:
    print("请先安装 pymysql：pip install pymysql")
    sys.exit(1)

# 放开单列文本长度限制（适配 longtext 图文 Markdown 字段）
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))

# ============================================================================
# 1. 在此处填写你的 MySQL 连接信息
# ============================================================================
MYSQL_CONFIG = {
    "host": "192.168.110.250",          # MySQL 服务器地址
    "port": 3306,                 # 端口
    "user": "llmdataworkbench",               # 用户名
    "password": "AGtX7Af8ASCHGS4b",  # 密码
    "database": "llmdataworkbench",  # 目标数据库名（需提前创建）
    "charset": "utf8mb4",
    "connect_timeout": 15,
    "read_timeout": 120,
    "write_timeout": 120,
}

# ============================================================================
# 2. 导入任务开关与文件路径配置（默认将脚本与 CSV/SQL 放在同一目录即可）
# ============================================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

TASKS = [
    {
        "enabled": True,  # True=执行入库，False=跳过
        "table": "dim_prd_scenic_base_yr_f",
        "csv_path": os.path.join(BASE_DIR, "dim_prd_scenic_base_yr_f.csv"),
        "sql_path": os.path.join(BASE_DIR, "dim_prd_scenic_base_yr_f.sql"),
        "batch_size": 500,  # 含 longtext 图文 Markdown，建议 500 行/批（防止超过 max_allowed_packet）
        "not_null_str_cols": {"scenic_id", "travel_date", "data_source"},
        "skip_rows": 0,     # 如需断点续传，可填已入库行数跳过前 N 行
    },
    {
        "enabled": False,  # 如需同时导入用户问答表，改为 True 即可
        "table": "ods_opr_scenic_qa_detail_di",
        "csv_path": os.path.join(BASE_DIR, "ods_opr_scenic_qa_detail_di.csv"),
        "sql_path": os.path.join(BASE_DIR, "ods_opr_scenic_qa_detail_di.sql"),
        "batch_size": 2000,
        "not_null_str_cols": {"scenic_id", "channel", "qa_id", "an_id", "qa_type"},
        "skip_rows": 0,
    },
]

# 入库模式：
#   "upsert" -> INSERT INTO ... ON DUPLICATE KEY UPDATE（推荐，可重复执行且自动更新）
#   "ignore" -> INSERT IGNORE INTO ...（已存在主键直接跳过，速度略快）
WRITE_MODE = "upsert"

# 是否在建表前自动尝试根据 SQL DDL 执行 CREATE TABLE IF NOT EXISTS
AUTO_CREATE_TABLE = True


# ============================================================================
# 内部工具函数（一般无需修改）
# ============================================================================
COL_SPEC_RE = re.compile(
    r"^\s*`([a-zA-Z0-9_]+)`\s+([a-zA-Z]+)(?:\((\d+)(?:,(\d+))?\))?",
    re.MULTILINE,
)


def parse_ddl_column_types(sql_path):
    """从建表 DDL 解析每个字段的数据类型与长度，用于严格模式类型清洗。"""
    specs = {}
    if not sql_path or not os.path.exists(sql_path):
        return specs
    with open(sql_path, "r", encoding="utf-8") as f:
        sql_txt = f.read()
    for m in COL_SPEC_RE.finditer(sql_txt):
        col = m.group(1)
        tp = m.group(2).lower()
        max_len = int(m.group(3)) if m.group(3) else None
        specs[col] = (tp, max_len)
    return specs


def ensure_table_exists(conn, table_name, sql_path):
    """读取对应 .sql 文件并执行 CREATE TABLE IF NOT EXISTS。"""
    if not sql_path or not os.path.exists(sql_path):
        print(f"  [提示] 未找到建表文件 {sql_path}，跳过自动建表（假定表 `{table_name}` 已存在）。")
        return
    with open(sql_path, "r", encoding="utf-8") as f:
        ddl = f.read()
    # 替换为 CREATE TABLE IF NOT EXISTS，防止表已存在时报错
    ddl = re.sub(
        r"CREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS)",
        "CREATE TABLE IF NOT EXISTS ",
        ddl,
        count=1,
        flags=re.IGNORECASE,
    )
    # 去掉纯注释行后按分号执行
    lines = [ln for ln in ddl.splitlines() if not ln.strip().startswith("--")]
    cleaned_sql = "\n".join(lines).strip()
    with conn.cursor() as cur:
        for stmt in cleaned_sql.split(";"):
            stmt = stmt.strip()
            if stmt:
                cur.execute(stmt)
    conn.commit()
    print(f"  [建表校验] 表 `{table_name}` 已就绪。")


def clean_cell(val, col, col_specs, not_null_str_cols):
    """将 CSV 字符串按 MySQL 字段类型清洗为安全参数。"""
    if val is None:
        return "" if col in not_null_str_cols else None
    s = val.strip() if col not in ("scenic_desc", "ctrip_intro", "qa_content") else val

    if s == "" or s in ("\\N", "NULL"):
        if col in not_null_str_cols:
            return ""
        return None

    spec = col_specs.get(col)
    if not spec:
        return s

    tp, max_len = spec
    if tp in ("int", "bigint", "tinyint", "smallint", "mediumint"):
        try:
            return int(float(s)) if "." in s else int(s)
        except ValueError:
            return None
    if tp in ("decimal", "float", "double"):
        try:
            float(s)
            return s
        except ValueError:
            return None
    if tp in ("datetime", "timestamp", "date"):
        return s if s else None
    if tp == "varchar" and max_len and len(s) > max_len:
        # 兜底截断，避免极个别超长脏字符中断整批导入
        return s[:max_len]
    return s


def build_insert_sql(table, cols, mode):
    col_list = ", ".join(f"`{c}`" for c in cols)
    placeholders = ", ".join(["%s"] * len(cols))
    if mode == "ignore":
        return f"INSERT IGNORE INTO `{table}` ({col_list}) VALUES ({placeholders})"
    update_clause = ", ".join(f"`{c}` = VALUES(`{c}`)" for c in cols)
    return (
        f"INSERT INTO `{table}` ({col_list}) VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {update_clause}"
    )


def import_one_table(conn, task):
    table = task["table"]
    csv_path = task["csv_path"]
    sql_path = task.get("sql_path")
    batch_size = task.get("batch_size", 500)
    not_null_str_cols = set(task.get("not_null_str_cols", set()))
    skip_rows = int(task.get("skip_rows", 0))

    if not os.path.exists(csv_path):
        print(f"[跳过] 未找到数据文件：{csv_path}")
        return

    print(f"\n{'=' * 72}")
    print(f"开始导入表 `{table}`")
    print(f"数据文件：{csv_path} ({os.path.getsize(csv_path) / 1024 / 1024:.2f} MB)")

    if AUTO_CREATE_TABLE:
        ensure_table_exists(conn, table, sql_path)

    col_specs = parse_ddl_column_types(sql_path)

    t0 = time.time()
    total_ok = 0
    total_err = 0
    batch = []

    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = list(reader.fieldnames)
        insert_sql = build_insert_sql(table, cols, WRITE_MODE)
        print(f"字段数量：{len(cols)} | 写入模式：{WRITE_MODE} | 批大小：{batch_size}")

        def flush_batch(cur, rows_buf, row_end_idx):
            nonlocal total_ok, total_err
            try:
                cur.executemany(insert_sql, rows_buf)
                conn.commit()
                total_ok += len(rows_buf)
            except Exception as batch_err:
                conn.rollback()
                print(f"  [警告] 第 {row_end_idx - len(rows_buf) + 1}~{row_end_idx} 行批量写入失败({batch_err})，自动切换逐行重试...")
                for offset, single_row in enumerate(rows_buf):
                    rno = row_end_idx - len(rows_buf) + 1 + offset
                    try:
                        cur.execute(insert_sql, single_row)
                        total_ok += 1
                    except Exception as row_err:
                        total_err += 1
                        print(f"    [错误] 第 {rno} 行 (pk={single_row[0]}) 写入失败：{row_err}")
                conn.commit()

        with conn.cursor() as cur:
            # 设置会话级字符集与超时保护
            cur.execute("SET NAMES utf8mb4")
            for idx, r in enumerate(reader, 1):
                if idx <= skip_rows:
                    continue
                cleaned_row = tuple(
                    clean_cell(r.get(c), c, col_specs, not_null_str_cols)
                    for c in cols
                )
                batch.append(cleaned_row)
                if len(batch) >= batch_size:
                    flush_batch(cur, batch, idx)
                    batch.clear()
                    if total_ok % (batch_size * 10) == 0 or total_ok == batch_size:
                        dt = time.time() - t0
                        speed = total_ok / dt if dt > 0 else 0
                        print(
                            f"  [{dt:6.1f}s] 已入库 {total_ok:,} 行 | 失败 {total_err} 行 | 速度 {speed:,.0f} 行/秒",
                            flush=True,
                        )

            if batch:
                flush_batch(cur, batch, idx)
                batch.clear()

    dt = time.time() - t0
    print(f"完成表 `{table}` 导入！成功：{total_ok:,} 行 | 失败：{total_err} 行 | 总耗时：{dt:.1f} 秒")


def main():
    enabled_tasks = [t for t in TASKS if t.get("enabled")]
    if not enabled_tasks:
        print("没有启用的导入任务，请将 TASKS 中对应任务的 enabled 改为 True。")
        return

    print(f"正在连接 MySQL：{MYSQL_CONFIG['user']}@{MYSQL_CONFIG['host']}:{MYSQL_CONFIG['port']}/{MYSQL_CONFIG['database']} ...")
    conn = pymysql.connect(**MYSQL_CONFIG)
    try:
        for task in enabled_tasks:
            import_one_table(conn, task)
    finally:
        conn.close()
        print("\nMySQL 连接已关闭，全部导入任务结束。")


if __name__ == "__main__":
    main()
