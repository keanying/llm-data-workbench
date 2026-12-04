"""数据库迁移：连接串、DDL 适配、生成列、分段 SQL、分批（不连数据库）。"""
import pytest

from workbench.services.ops import db_migrate as m

DDL8 = """CREATE TABLE `t` (
  `id` bigint NOT NULL AUTO_INCREMENT,
  `content` text COLLATE utf8mb4_0900_ai_ci,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB AUTO_INCREMENT=23457 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci /*!80016 DEFAULT ENCRYPTION='N' */"""


def test_parse_url(monkeypatch):
    monkeypatch.setenv("MIGRATE_TO_PASSWORD", "p@ss:word")
    p = m.parse_url("mysql://bot@10.0.0.8:3307/opinion_bak", "MIGRATE_TO_PASSWORD")
    assert (p["host"], p["port"], p["user"], p["database"], p["password"]) == ("10.0.0.8", 3307, "bot", "opinion_bak", "p@ss:word")
    p = m.parse_url("bot:a%40b@db.local/x", "NOPE_UNSET")  # 没写 scheme、URL 里带转义密码
    assert (p["host"], p["port"], p["password"]) == ("db.local", 3306, "a@b")
    with pytest.raises(SystemExit):
        m.parse_url("postgres://u@h/db", "X")


def test_adapt_ddl():
    assert "AUTO_INCREMENT=" not in m.adapt_ddl(DDL8, (8, 0)) and "AUTO_INCREMENT," in m.adapt_ddl(DDL8, (8, 0))
    assert "0900" in m.adapt_ddl(DDL8, (8, 0))
    old = m.adapt_ddl(DDL8, (5, 7))
    assert "0900" not in old and "utf8mb4_unicode_ci" in old and "ENCRYPTION" not in old
    assert "0900" not in m.adapt_ddl(DDL8, (10, 11), mariadb=True)
    assert m.adapt_collation("utf8mb4_0900_ai_ci", (5, 7)) == "utf8mb4_unicode_ci" and m.adapt_collation("utf8mb4_general_ci", (5, 7)) == "utf8mb4_general_ci"


def test_is_generated():
    assert m.is_generated("STORED GENERATED") and m.is_generated("VIRTUAL GENERATED") and m.is_generated("PERSISTENT GENERATED")
    assert not m.is_generated("DEFAULT_GENERATED on update CURRENT_TIMESTAMP") and not m.is_generated("auto_increment") and not m.is_generated("")


def test_select_and_insert_sql():
    t = {"name": "c`t", "cols": ["id", "content"], "pk": ["id"]}
    sql, ps = m.select_sql("db", t, None, 100)
    assert sql == "SELECT `id`, `content` FROM `db`.`c``t`  ORDER BY `id` LIMIT 100" and ps == []
    sql, ps = m.select_sql("db", t, (42,), 100)
    assert "WHERE `id` > %s ORDER BY `id` LIMIT 100" in sql and ps == [42]
    t2 = {"name": "p", "cols": ["a", "b", "v"], "pk": ["a", "b"]}
    sql, ps = m.select_sql("db", t2, (1, "k"), 10)
    assert "WHERE (`a`, `b`) > (%s, %s) ORDER BY `a`, `b`" in sql and ps == [1, "k"] and m.pk_positions(t2) == [0, 1]
    assert "LIMIT" not in m.select_sql("db", {"name": "n", "cols": ["x"], "pk": []})[0]  # 无主键：整表流式
    assert m.insert_sql(t) == "INSERT IGNORE INTO `c``t` (`id`, `content`) VALUES (%s, %s)"
    assert m.insert_sql(t, "replace").startswith("REPLACE INTO")


def test_batches_by_rows_and_bytes():
    rows = [(i, "x" * 10) for i in range(25)]
    assert [len(b) for b in m.batches(rows, 10)] == [10, 10, 5]
    big = [(i, b"x" * 400) for i in range(10)]
    assert [len(b) for b in m.batches(big, 100, max_bytes=1000)] == [2, 2, 2, 2, 2]
    assert [len(b) for b in m.batches([(1, b"x" * 5000)], 100, max_bytes=1000)] == [1]  # 单行超限也要发出去


class Cur:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, ps=()):
        self.sql = sql

    def fetchall(self):
        return self.rows


class Conn:
    def __init__(self, rows):
        self.rows = rows

    def cursor(self):
        return Cur(self.rows)


def test_list_tables_filters():
    conn = Conn([("src_opinion_social_work_comment_di", "BASE TABLE"), ("dwd_ai_cot_label_di", "BASE TABLE"), ("tmp_x", "BASE TABLE"),
                 ("v_neg", "VIEW"), ("seq", "SEQUENCE")])
    names = lambda **kw: [n for n, _ in m.list_tables(conn, "db", **kw)]
    assert names() == ["src_opinion_social_work_comment_di", "dwd_ai_cot_label_di", "tmp_x"]
    assert names(views=True)[-1] == "v_neg"
    assert names(include=["dwd_*", "src_*"]) == ["src_opinion_social_work_comment_di", "dwd_ai_cot_label_di"]
    assert names(exclude=["tmp_*"]) == ["src_opinion_social_work_comment_di", "dwd_ai_cot_label_di"]


def test_refuses_same_place(monkeypatch):
    monkeypatch.setenv("MIGRATE_TO_PASSWORD", "x")
    monkeypatch.setattr(m, "source_from_settings", lambda: {"host": "DB1", "port": 3306, "user": "u", "password": "p", "database": "opinion", "charset": "utf8mb4"})
    with pytest.raises(SystemExit, match="同一个"):
        m.main(["--to", "mysql://u@db1:3306/opinion"])
    with pytest.raises(SystemExit, match="同一个"):
        m.main(["--to", "mysql://u@db1:3306"])  # 不写库名 = 同名库


def test_cli_registered():
    from workbench import cli
    assert cli.COMMANDS["migrate"][0] == "workbench.services.ops.db_migrate"
