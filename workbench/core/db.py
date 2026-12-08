"""基础设施层 · MySQL：连接参数（来自 config.yaml）、游标、标识符转义、表是否存在。不含任何业务表。"""
import re
import time
from contextlib import contextmanager

import pymysql

from workbench.config import settings

# 连接参数：config.yaml 的 mysql 段（密码建议放 config.local.yaml 或环境变量 MYSQL_PASSWORD）
DB = dict(
    host=settings.mysql.host,
    port=int(settings.mysql.port),
    user=settings.mysql.user,
    password=str(settings.mysql.password or ""),
    database=settings.mysql.database,
    charset=settings.mysql.charset or "utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
    autocommit=True,
)
_IDENT = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?$")


def ident(name):
    if not _IDENT.match(name):
        raise ValueError(f"非法表名/字段名: {name}")
    return ".".join(f"`{p}`" for p in name.split("."))


@contextmanager
def cursor():
    conn = pymysql.connect(**DB)
    try:
        with conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


def _jsonable(rows):
    for row in rows:
        if row:
            for k, v in row.items():
                if hasattr(v, "isoformat"):
                    row[k] = v.isoformat(sep=" ")
    return rows


def table_exists(cur, quoted):
    name = quoted.replace("`", "").split(".")[-1]
    cur.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name=%s", (name,))
    return cur.fetchone() is not None


def table_exists_q(quoted):
    with cursor() as cur:
        return table_exists(cur, quoted)


# ---------------------------------------------------------------- 跨表比较字符串：排序规则对齐
# 客户的表和工作台建的表排序规则可能不一样（如 MySQL 8 默认 utf8mb4_0900_ai_ci、工作台表 utf8mb4_general_ci），
# 两个字段直接 = / JOIN / IN (子查询) 会报 1267 Illegal mix of collations。跨表比较时用 same_as() 把一边转成另一边字段的规则。
_COLL = {}
_COLL_TTL = 300
_CS_NAME = re.compile(r"^[A-Za-z0-9_]+$")


def column_collation(cur, table, column):
    """某张表某个字段的（字符集, 排序规则）；不是字符串字段 / 表不存在返回 (None, None)。缓存 5 分钟。"""
    name = table.replace("`", "")
    schema, tbl = name.split(".", 1) if "." in name else (None, name)
    key = (schema, tbl, column)
    hit = _COLL.get(key)
    if hit and time.time() - hit[0] < _COLL_TTL:
        return hit[1]
    cur.execute("SELECT CHARACTER_SET_NAME AS cs, COLLATION_NAME AS co FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = COALESCE(%s, DATABASE()) AND TABLE_NAME = %s AND COLUMN_NAME = %s", (schema, tbl, column))
    r = cur.fetchone() or {}
    v = (r["cs"], r["co"]) if r.get("cs") and r.get("co") and _CS_NAME.match(r["cs"]) and _CS_NAME.match(r["co"]) else (None, None)
    _COLL[key] = (time.time(), v)
    return v


def same_as(cur, expr, table, column):
    """把 SQL 表达式 expr 转成 table.column 的字符集 / 排序规则，用在跨表比较的另一边：
    `table.column = {same_as(cur, "w.record_id", table, "column")}`。两张表规则不同也不报 1267，且 table.column 的索引照常能用。"""
    cs, co = column_collation(cur, table, column)
    return f"CONVERT({expr} USING {cs}) COLLATE {co}" if cs and co else expr
