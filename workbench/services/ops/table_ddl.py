"""全部 39 张表的建表语句（带完整的表 / 字段注释）：数据地图补表、迁移时源库没有的表、sql/ 下的建表文件都从这里取。

    python run.py schema-sql            # 重新生成 sql/schema.sql（工作台的 26 张）和 sql/schema_ref.sql（参考资料 12 张）
    python run.py schema-sql --check    # 只检查两个文件和代码是否一致（不一致返回 1）

来源：工作台自建的表取各模块的建表语句（repositories/schema.py、cot_store、label_runs、watermark、importers、
img_label、guide_synth），客户的表取 repositories/table_docs.CUSTOMER_DDL，参考资料表取 import-ref 的建表语句
（sql/schema_ref.sql，由数据包生成）。注释统一取 repositories/table_docs.DOCS。
"""
import argparse
import re

from workbench.config import ROOT, settings
from workbench.repositories import cot_store, label_runs, schema, table_docs, watermark

T = settings.tables
SQL_MAIN = ROOT / "sql" / "schema.sql"
SQL_REF = ROOT / "sql" / "schema_ref.sql"
REF_HEADER = "-- 参考资料表（import_ref_data.py 自动建表；这里是同样的语句，供查看 / 手工建表）。由 python run.py schema-sql 生成，别手改\n\n"


def _plain_head(ddl):
    """CREATE TABLE IF NOT EXISTS `db`.`t` ( → CREATE TABLE IF NOT EXISTS t (（在哪个库建由连接决定）。"""
    return re.sub(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?((?:`[^`]+`|\w+)(?:\.(?:`[^`]+`|\w+))?)\s*\(",
                  lambda m: f"CREATE TABLE IF NOT EXISTS {table_docs.plain(m.group(1))} (", ddl, count=1)


def _workbench_ddl():
    """{config 键: 建表语句}：工作台自建的表 + 客户的表。"""
    from workbench.services.importers import import_candidates, import_scenic_qa, import_ticket_price
    from workbench.services.labeling import img_label
    from workbench.services.synth import guide_synth
    by_name = {}
    for d in (list(schema.DDL) + [schema.SETTINGS_DDL, schema.MASTER_DDL, cot_store.DDL, label_runs.DDL, watermark.DDL, import_candidates.DDL, import_ticket_price.DDL, import_scenic_qa.DDL]
              + img_label.ddl() + [guide_synth.ddl("eval"), guide_synth.ddl("narr")]):
        by_name[table_docs.parse(d)[3]] = d
    out = {}
    for k in T.keys():
        name = table_docs.plain(getattr(T, k))
        if k in table_docs.CUSTOMER_DDL:
            out[k] = table_docs.customer_ddl(k)
        elif name in by_name:
            out[k] = by_name[name]
    return out


def _ref_ddl():
    """{表名: 建表语句}：参考资料表，取 sql/schema_ref.sql（套上 table_docs 的注释）。"""
    text = SQL_REF.read_text(encoding="utf-8") if SQL_REF.is_file() else ""
    out = {}
    for stmt in text.split(";"):
        if "CREATE TABLE" in stmt:
            stmt = stmt[stmt.index("CREATE TABLE"):].strip()
            out[table_docs.parse(stmt)[3]] = table_docs.commented(stmt)
    return out


def all_ddl():
    """{表名: 建表语句（表名不带库名）}，39 张。"""
    out = {table_docs.plain(getattr(T, k)): _plain_head(d) for k, d in _workbench_ddl().items()}
    out.update({n: _plain_head(d) for n, d in _ref_ddl().items()})
    return out


def ddl(name):
    d = all_ddl().get(table_docs.plain(name))
    if not d:
        raise ValueError(f"{name} 没有建表语句（不是工作台的表，或 sql/schema_ref.sql 缺这张）")
    return d


def comments(name):
    """代码里这张表的 (表注释, {列: 注释})：同步注释用。"""
    cols, tc = table_docs.columns(ddl(name))
    return tc, {c: com for c, _, com in cols}


# ---------------------------------------------------------------- sql/ 文件
GROUP_NOTE = {
    "客户的表": "客户提供的表：客户库里以客户的表为准；新环境 / 新库没有时数据地图「补齐缺的表」按这里建",
    "景区核对": "工作台自建：启动时自动建表，并把排序规则对齐客户景区表",
    "景点图片": "工作台自建：record_id = img_<景区ID>_<image_id>；image_id = 图片链接文件名（去尺寸后缀）SHA1 前 16 位十六进制转十进制，取 63 位",
    "训练数据生成": "工作台自建：生成时自动建表",
    "AI 标注": "工作台自建：第一次用时自动建表",
    "系统": "工作台设置：含 AI Key 和数据源密码",
}


def main_sql():
    from workbench.services.ops import datamap
    d = {table_docs.plain(getattr(T, k)): v for k, v in _workbench_ddl().items()}
    parts = [("-- 工作台用到的表（config.yaml tables 段，共 26 张）的建表语句，表 / 字段注释取 workbench/repositories/table_docs.py。\n"
              "-- 由 python run.py schema-sql 生成，别手改；参考资料表见 schema_ref.sql。表名是默认名，config.yaml 改了表名以配置为准。\n")]
    for g, desc, items in datamap.GROUPS:
        names = [table_docs.plain(full) for key, full, _ in items if key]
        if not names:
            continue
        parts.append(f"\n-- ================================================================ {g}：{GROUP_NOTE.get(g, desc)}\n")
        for n in names:
            parts.append(_plain_head(d[n]) + ";\n\n")
    return "".join(parts).rstrip() + "\n"


def ref_sql():
    from workbench.services.importers import import_ref_data as ref
    tables = []
    for g in ref.GROUPS:
        tables += ref.LOADERS[g](str(ref.DATA))
    return REF_HEADER + ";\n\n".join(t.ddl() for t in tables) + ";\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="只检查 sql/schema.sql、sql/schema_ref.sql 和代码是否一致")
    ap.add_argument("--no-ref", action="store_true", help="不重新生成 schema_ref.sql（没有 data/ 数据包时用）")
    a = ap.parse_args(argv)
    todo = [(SQL_MAIN, main_sql)] + ([] if a.no_ref else [(SQL_REF, ref_sql)])
    bad = 0
    for path, fn in todo:
        text = fn()
        old = path.read_text(encoding="utf-8") if path.is_file() else ""
        if a.check:
            ok = old == text
            bad += not ok
            print(f"{'✓' if ok else '✗'} {path.relative_to(ROOT)}{'' if ok else '：和代码不一致，运行 python run.py schema-sql 重新生成'}")
        elif old != text:
            path.write_text(text, encoding="utf-8")
            print(f"已写 {path.relative_to(ROOT)}")
        else:
            print(f"{path.relative_to(ROOT)} 没变")
    return 1 if bad else 0
