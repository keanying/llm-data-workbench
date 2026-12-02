"""基础设施层 · MySQL：连接参数（来自 config.yaml）、游标、标识符转义、表是否存在。不含任何业务表。"""
import re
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
