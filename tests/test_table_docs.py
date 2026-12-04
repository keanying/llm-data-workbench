"""建表语句和注释：37 张表都有项目的建表语句，表 / 每个字段都有注释；commented() 只换注释不改定义；
sql/ 下的建表文件和代码一致；同步注释只改注释、生成列不动；缺的表补数据从哪来。"""
import re

from workbench.config import settings
from workbench.repositories import table_docs
from workbench.services.ops import datamap, table_ddl, table_sync

T = settings.tables


def test_every_catalog_table_has_ddl():
    all_ddl = table_ddl.all_ddl()
    assert set(all_ddl) == {t["name"] for t in datamap.catalog()}
    assert len(all_ddl) == 37


def test_every_table_and_column_has_comment():
    for name, ddl in table_ddl.all_ddl().items():
        cols, tc = table_docs.columns(ddl)
        assert tc and len(tc) >= 4, f"{name} 没有表注释"
        assert cols, name
        for col, _, com in cols:
            assert com and com.strip(), f"{name}.{col} 没有字段注释"
        assert table_docs.parse(ddl)[3] == name


def test_customer_ddl_covers_customer_tables():
    for k in ("scenic", "ods_image", "sen_comment", "cs_session", "cs_turn", "review_legacy"):
        assert k in table_docs.CUSTOMER_DDL
        assert table_docs.parse(table_docs.customer_ddl(k))[3] == table_docs.plain(getattr(T, k))


def test_docs_keys_are_config_keys():
    for k in table_docs.DOCS:
        assert k in list(T.keys()) or k in table_docs.REF_TABLES, k


def test_commented_replaces_comments_keeps_definitions():
    ddl = """CREATE TABLE IF NOT EXISTS gen_watermark (
  dataset VARCHAR(16) NOT NULL COMMENT 'old', gen_key VARCHAR(255) NOT NULL,
  extra_col INT NULL DEFAULT 3 COMMENT 'keep me',
  PRIMARY KEY (dataset, gen_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='x'"""
    out = table_docs.commented(ddl, "watermark")
    cols, tc = table_docs.columns(out)
    by = {c: (item, com) for c, item, com in cols}
    assert tc == table_docs.DOCS["watermark"][0]
    assert by["dataset"][1] == table_docs.DOCS["watermark"][1]["dataset"]
    assert by["extra_col"][1] == "keep me"  # 注册表里没有的列保留原注释
    assert "DEFAULT 3" in by["extra_col"][0] and "VARCHAR(255) NOT NULL" in by["gen_key"][0]
    assert "PRIMARY KEY (dataset, gen_key)" in out and "ENGINE=InnoDB" in out
    assert table_docs.commented(out, "watermark") == out  # 幂等


def test_schema_sql_files_match_code():
    assert table_ddl.SQL_MAIN.read_text(encoding="utf-8") == table_ddl.main_sql()
    if table_ddl.SQL_REF.is_file():
        stmts = [s for s in table_ddl.SQL_REF.read_text(encoding="utf-8").split(";") if "CREATE TABLE" in s]
        assert len(stmts) == 12


def test_comment_sql_only_changes_comments_and_skips_generated():
    show = """CREATE TABLE `t1` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT COMMENT '主键',
  `name` varchar(64) DEFAULT NULL COMMENT '旧说明',
  `uk` char(32) GENERATED ALWAYS AS (md5(`name`)) STORED COMMENT '旧',
  `same` int(11) DEFAULT NULL COMMENT '一样',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='旧表注释'"""
    sql, skipped = table_sync.comment_sql(show, "新表注释", {"name": "新说明", "uk": "新", "same": "一样", "id": "主键"})
    assert skipped == ["uk"]
    assert sql.startswith("ALTER TABLE `t1` ")
    assert "MODIFY COLUMN `name` varchar(64) DEFAULT NULL COMMENT '新说明'" in sql
    assert "`id`" not in sql and "`same`" not in sql and "GENERATED" not in sql
    assert sql.endswith("COMMENT = '新表注释'")
    assert table_sync.comment_sql(show, "旧表注释", {"name": "旧说明"}) == (None, [])


def test_create_uses_target_collation(monkeypatch):
    seen = []

    class Cur:
        def execute(self, sql, *a):
            seen.append(sql)
    table_sync.create(Cur(), T.watermark, "DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci")
    assert "COLLATE=utf8mb4_0900_ai_ci" in seen[0] and seen[0].count("DEFAULT CHARSET") == 1
    assert re.match(r"CREATE TABLE IF NOT EXISTS gen_watermark \(", seen[0])


def test_plan_says_where_data_comes_from():
    assert "客户景区 CSV" in table_sync.plan(T.scenic)["how"]
    assert "携程景区主档" in table_sync.plan(T.ctrip_master)["how"]
    assert "客服会话" in table_sync.plan(T.cs_turn)["how"]
    assert "讲解内容评价" in table_sync.plan(T.guide_eval)["how"]
    assert "游客反馈情感" in table_sync.plan(T.sen_comment)["how"]
    assert "景区讲解包" in table_sync.plan("dwd_prd_scenic_guide_fact_di")["how"]
    p = table_sync.plan(T.status)
    assert "建空表" in p["how"] and p["files"] is False
