"""补表、补数据、同步注释：数据地图「补齐缺的表」「同步注释」、迁移时源库没有的表、python run.py ensure-tables 共用。

    python run.py ensure-tables                     # 工作台当前库：缺的表按项目建表语句建好，能从 data/ 补数据的补上
    python run.py ensure-tables --no-data           # 只建表
    python run.py ensure-tables --comments          # 另外把已有表的表 / 字段注释同步成代码里的（只改注释）

缺的表怎么来数据：
    参考资料 12 张      data/ 的数据包（客服对话包、景区讲解包、RedAttractionQA、WOZ），同 import-ref
    客户景区表          data/scenic/ 的 CSV，同 import-scenic
    携程景区主档        data/cs_package/dim.dim_prd_attraction_df.csv，同 import-master
    客服会话 / 逐轮、GE / NAR 样本、客户评论表、景点图片交付表
                        data/delivery/ 的前身项目交付数据（客服会话 / 讲解内容评价 / 个性化讲解 / 游客反馈情感 / 景区景点图片），同 import-delivery
    别的表              工作台运行时写入（核对、采集、生成、标注），建空表；也可以指定从另一个数据源复制
只往空表里写：表里已有数据的不动。
"""
import argparse
import re
import time

import pymysql

from workbench.config import settings
from workbench.repositories import table_docs
from workbench.services.ops import table_ddl

T = settings.tables
_GROUP_OF = {"dim_prd_attraction_df": "cs", "dwd_cus_service_dialogue_df": "cs", "dwd_cus_service_dialogue_turn_df": "cs",
             "dwd_ref_red_attraction_qa_df": "redqa", "dwd_ref_woz_dialogue_df": "woz", "dwd_ref_woz_dialogue_turn_df": "woz"}
GROUP_NAME = {"cs": "客服对话包", "guide": "景区讲解包", "redqa": "RedAttractionQA", "woz": "WOZ 景点对话"}


def _group(name):
    return _GROUP_OF.get(name) or ("guide" if name.startswith("dwd_prd_scenic_guide_") else None)


def _master_csv():
    return settings.path("data_dir") / "cs_package" / "dim.dim_prd_attraction_df.csv"


def plan(name):
    """这张表缺的时候数据从哪来：{how, files}。files = data/ 里有没有对应文件。"""
    from workbench.services.importers import import_ref_data as ref
    from workbench.services.importers import import_scenic
    n = table_docs.plain(name)
    g = _group(n)
    if g:
        d = ref.DATA
        exists = {"cs": (d / "cs_package").is_dir(), "guide": (d / "guide").is_dir(), "redqa": (d / "redqa").is_dir(), "woz": (d / "woz").is_dir()}[g]
        return {"how": f"data/ 数据包（{GROUP_NAME[g]}）", "files": exists}
    if n == table_docs.plain(T.scenic):
        return {"how": "data/scenic 的客户景区 CSV", "files": import_scenic.DEFAULT_CSV.is_file()}
    from workbench.services.importers import import_delivery as dl
    k = dl.dataset_of(n)
    if k:
        return {"how": f"data/delivery 的交付数据（{dl.DATASETS[k][0]}）", "files": dl.locate(k) is not None}
    if n == table_docs.plain(T.ctrip_master):
        return {"how": "data/cs_package 的携程景区主档 CSV", "files": _master_csv().is_file()}
    if n == table_docs.plain(T.ticket_price):
        from workbench.services.importers import import_ticket_price as tp
        return {"how": "data/ticket 的景区携程门票价格 CSV", "files": tp.default_csv() is not None}
    if n == table_docs.plain(T.scenic_qa):
        from workbench.services.importers import import_scenic_qa as qa
        return {"how": "data/qa 的景区用户问答 ZIP / CSV", "files": qa.default_file() is not None}
    if n == table_docs.plain(T.candidate):
        return {"how": "离线候选 CSV（python run.py import-candidates 文件）；这里建空表", "files": False}
    if n == table_docs.plain(T.review_legacy):
        return {"how": "老版核对结果，只读兼容；建空表", "files": False}
    return {"how": "工作台运行时写入；建空表", "files": False}


# ---------------------------------------------------------------- 连接、建表
def connect(p, database=True, autocommit=True):
    kw = {"host": p["host"], "port": int(p["port"]), "user": p["user"], "password": p.get("password") or "", "charset": p.get("charset") or "utf8mb4",
          "autocommit": autocommit, "connect_timeout": 10, "read_timeout": 600, "write_timeout": 600, "cursorclass": pymysql.cursors.DictCursor}
    if database:
        kw["database"] = p["database"]
    return pymysql.connect(**kw)


def ensure_database(p):
    c = connect(p, database=False)
    try:
        with c.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{p['database']}` DEFAULT CHARACTER SET utf8mb4")
    finally:
        c.close()


def table_opts(cur):
    """新建表的字符集 / 排序规则：跟客户景区表的 scenic_id 一致（关联查询不报 Illegal mix of collations），没有景区表就跟库的默认。"""
    cur.execute("SELECT CHARACTER_SET_NAME cs, COLLATION_NAME co FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = %s AND COLUMN_NAME = 'scenic_id'", (table_docs.plain(T.scenic),))
    r = cur.fetchone()
    if not r or not r["co"]:
        cur.execute("SELECT DEFAULT_CHARACTER_SET_NAME cs, DEFAULT_COLLATION_NAME co FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = DATABASE()")
        r = cur.fetchone()
    if r and r["cs"] == "utf8mb4" and re.match(r"^\w+$", r["co"] or ""):
        return f"DEFAULT CHARSET=utf8mb4 COLLATE={r['co']}"
    return "DEFAULT CHARSET=utf8mb4"


def existing(cur):
    cur.execute("SELECT TABLE_NAME n FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")
    return {r["n"] for r in cur.fetchall()}


def create(cur, name, opts=None):
    """按项目建表语句建表（已存在不动）。"""
    ddl = table_ddl.ddl(name)
    ddl = re.sub(r"DEFAULT CHARSET=utf8mb4(\s+COLLATE=\w+)?", opts or table_opts(cur), ddl, count=1)
    cur.execute(ddl)


def is_empty(cur, name):
    cur.execute(f"SELECT 1 FROM `{table_docs.plain(name)}` LIMIT 1")
    return cur.fetchone() is None


# ---------------------------------------------------------------- 从 data/ 补数据
class Filler:
    """从 data/ 文件往空表里写数据；同一组数据包只读一次。"""

    def __init__(self, log=print, should_stop=lambda: False):
        self.log, self.should_stop, self._groups = log, should_stop, {}

    def _ref_table(self, name):
        from workbench.services.importers import import_ref_data as ref
        g = _group(name)
        if g not in self._groups:
            ts = ref.LOADERS[g](str(ref.DATA))
            for t in ts:
                ref.check_rows(t)
            self._groups[g] = {t.name: t for t in ts}
        return self._groups[g].get(name)

    def fill(self, conn, name):
        """往 conn 所在库的空表 name 里写 data/ 的数据，返回写入行数；没有可用文件返回 None。conn 是 DictCursor、autocommit=False。"""
        from workbench.services.importers import import_ctrip_master, import_scenic
        from workbench.services.importers import import_delivery as dl
        from workbench.services.importers import import_ref_data as ref
        n = table_docs.plain(name)
        p = plan(n)
        if not p["files"]:
            return None
        k = dl.dataset_of(n)
        if k:
            tk = next(x for x in dl.DATASETS[k][1] if table_docs.plain(getattr(T, x)) == n)
            got = dl.write(conn, k, [tk], self.log, self.should_stop)
            return None if got is None else got[n]
        if _group(n):
            t = self._ref_table(n)
            if t is None:
                return None
            ref.write(conn, t, False, 1000, lambda m: self.log(m.strip()))
            return len(t.rows)
        try:
            with conn.cursor() as cur:
                cur.execute(f"SHOW COLUMNS FROM `{n}`")
                have = [r["Field"] for r in cur.fetchall()]
                if n == table_docs.plain(T.ticket_price):
                    from workbench.services.importers import import_ticket_price as tp
                    got = tp.write(cur, tp.read_rows(tp.default_csv()))
                    conn.commit()
                    return got
                if n == table_docs.plain(T.scenic_qa):
                    from workbench.services.importers import import_scenic_qa as qa
                    got = qa.write(cur, qa.iter_rows(qa.default_file()), commit=conn.commit)
                    conn.commit()
                    return got
                if n == table_docs.plain(T.scenic):
                    cols, rows = import_scenic.read_csv()
                    cols = [c for c in cols if c in have]
                    got = import_scenic.insert_rows(cur, f"`{n}`", cols, rows)
                else:  # 携程主档
                    data = import_ctrip_master.read_rows(str(_master_csv()))
                    cols = import_ctrip_master.COLS
                    got = 0
                    for i in range(0, len(data), 1000):
                        got += cur.executemany(f"INSERT IGNORE INTO `{n}` ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})",
                                               data[i:i + 1000]) or 0
            conn.commit()
            return got
        except BaseException:
            conn.rollback()
            raise


def ensure(p, names, fill=True, copy_from=None, log=print, should_stop=lambda: False, on_result=None):
    """在数据源 p 上补齐 names：没有的建表；空表从 copy_from（另一个数据源）复制，或从 data/ 补。返回逐表结果。"""
    from workbench.services.ops import db_migrate as dm
    ensure_database(p)
    filler = Filler(log, should_stop)
    results = []
    conn = connect(p, autocommit=False)
    migrator = None
    try:
        with conn.cursor() as cur:
            have = existing(cur)
            opts = table_opts(cur)
        conn.commit()
        src_have = set()
        if copy_from:
            sc = connect(copy_from)
            try:
                with sc.cursor() as cur:
                    src_have = existing(cur)
            finally:
                sc.close()
        for name in names:
            n = table_docs.plain(name)
            r = {"name": n, "action": "", "rows": 0, "written": 0, "seconds": 0.0, "src_count": None, "dst_count": None, "error": None}
            t0 = time.time()
            if should_stop():
                r["action"] = "已停止，没处理"
                results.append(r)
                on_result and on_result(r)
                continue
            try:
                acts = []
                with conn.cursor() as cur:
                    if n not in have:
                        create(cur, n, opts)
                        have.add(n)
                        acts.append("按项目建表语句建表")
                    empty = is_empty(cur, n)
                conn.commit()
                if fill and not empty:
                    acts.append("表里已有数据，不补")
                elif fill and copy_from and n in src_have:
                    if migrator is None:
                        a = dm.build_parser().parse_args(["--to", "x"])
                        migrator = dm.Migrator(dict(copy_from), dict(p), a, log, should_stop)
                        migrator.ensure_db()
                    m = migrator.table(n)
                    if m["error"]:
                        raise RuntimeError(m["error"])
                    r["rows"], r["written"] = m["rows"], m["written"]
                    acts.append(f"从 {copy_from.get('name') or copy_from['host']} 复制 {m['written']:,} 行")
                elif fill:
                    got = filler.fill(conn, n)
                    if got is None:
                        how = plan(n)["how"]
                        acts.append(f"空表（{how.replace('；建空表', '').replace('；这里建空表', '')}）" if "建空表" in how else f"{how}：文件不在，没补数据")
                    else:
                        r["rows"] = r["written"] = got
                        acts.append(f"从 {plan(n)['how']} 写入 {got:,} 行")
                r["action"] = "，".join(acts) or "已存在"
            except Exception as e:  # noqa: BLE001  一张表失败不影响别的
                conn.rollback()
                r["error"] = f"{type(e).__name__}: {e}"
            r["seconds"] = round(time.time() - t0, 1)
            log(f"{'✗' if r['error'] else '✓'} {n}：{r['error'] or r['action']}")
            results.append(r)
            on_result and on_result(r)
    finally:
        conn.close()
    return results


# ---------------------------------------------------------------- 同步注释
_NOT_COL = re.compile(r"^\s*(PRIMARY|KEY|INDEX|UNIQUE|CONSTRAINT|FULLTEXT|SPATIAL|FOREIGN|CHECK)\b", re.IGNORECASE)


def comment_diff(p, names):
    """库里的表 / 字段注释和代码不一样的：[{name, table: {old, new} | None, columns: [{name, old, new, generated}]}]。"""
    out = []
    c = connect(p)
    try:
        with c.cursor() as cur:
            have = existing(cur)
            for name in names:
                n = table_docs.plain(name)
                if n not in have:
                    continue
                want_t, want_c = table_ddl.comments(n)
                cur.execute(f"SHOW CREATE TABLE `{n}`")
                row = cur.fetchone()
                ddl = row.get("Create Table")
                if not ddl:  # 视图
                    continue
                cols, tc = table_docs.columns(ddl)
                diff = [{"name": col, "old": old, "new": want_c[col], "generated": bool(re.search(r"\bGENERATED\b|\bAS\s*\(", item, re.IGNORECASE))}
                        for col, item, old in cols if want_c.get(col) and want_c[col] != old]
                tdiff = {"old": tc, "new": want_t} if want_t and want_t != tc else None
                if diff or tdiff:
                    out.append({"name": n, "table": tdiff, "columns": diff})
    finally:
        c.close()
    return out


def comment_sql(ddl, want_t, want_c):
    """按 SHOW CREATE TABLE 的原列定义只换注释，拼一条 ALTER TABLE（生成列不改：改了要重建表）。返回 (sql 或 None, 跳过的生成列)。"""
    _, items, _, name = table_docs.parse(ddl)
    parts, skipped = [], []
    _, tc = table_docs.columns(ddl)
    for it in items:
        col = table_docs.col_name(it)
        if not col or not want_c.get(col) or table_docs.comment_of(it) == want_c[col]:
            continue
        if re.search(r"\bGENERATED\b|\bAS\s*\(", it, re.IGNORECASE):
            skipped.append(col)
            continue
        parts.append("MODIFY COLUMN " + table_docs._COMMENT.sub("", it) + f" COMMENT '{table_docs._esc(want_c[col])}'")
    if want_t and want_t != tc:
        parts.append(f"COMMENT = '{table_docs._esc(want_t)}'")
    return (f"ALTER TABLE `{name}` " + ", ".join(parts)) if parts else None, skipped


def comment_apply(p, names, log=print):
    """把库里表 / 字段的注释同步成代码里的（只改注释：沿用库里原来的列定义）。返回逐表结果。"""
    res = []
    c = connect(p)
    try:
        with c.cursor() as cur:
            have = existing(cur)
            for name in names:
                n = table_docs.plain(name)
                if n not in have:
                    continue
                cur.execute(f"SHOW CREATE TABLE `{n}`")
                ddl = cur.fetchone().get("Create Table")
                if not ddl:
                    continue
                want_t, want_c = table_ddl.comments(n)
                sql, skipped = comment_sql(ddl, want_t, want_c)
                r = {"name": n, "changed": 0, "skipped": skipped, "error": None}
                if sql:
                    try:
                        cur.execute(sql)
                        r["changed"] = sql.count("MODIFY COLUMN") + ("COMMENT = '" in sql)
                    except pymysql.MySQLError as e:
                        r["error"] = str(e.args[-1] if e.args else e)
                if sql or skipped:
                    msg = r["error"] or f"改了 {r['changed']} 处注释"
                    if skipped:
                        msg += f"；生成列 {'、'.join(skipped)} 的注释没改（改会重建表，需要时请 DBA 手工改）"
                    log(f"{'✗' if r['error'] else '✓'} {n}：{msg}")
                    res.append(r)
    finally:
        c.close()
    return res


def main(argv=None):
    from workbench.services.ops import datamap
    from workbench.services.ops import db_migrate as dm
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-data", action="store_true", help="只建表，不补数据")
    ap.add_argument("--copy-from", default="", help="空表从这个库复制数据：mysql://用户@主机:端口/库名（密码 MIGRATE_FROM_PASSWORD）")
    ap.add_argument("--comments", action="store_true", help="另外把已有表的注释同步成代码里的（只改注释）")
    ap.add_argument("--tables", default="", help="只处理这些表，逗号分隔（默认全部 39 张）")
    a = ap.parse_args(argv)
    p = dm.source_from_settings()
    names = [x.strip() for x in a.tables.split(",") if x.strip()] or [t["name"] for t in datamap.catalog()]
    src = dm.parse_url(a.copy_from, "MIGRATE_FROM_PASSWORD") if a.copy_from else None
    if src:
        src.setdefault("charset", "utf8mb4")
    try:
        res = ensure(p, names, fill=not a.no_data, copy_from=src, log=print)
        if a.comments:
            comment_apply(p, names)
    except pymysql.MySQLError as e:
        raise SystemExit(f"数据库报错：{e}") from None
    bad = [r for r in res if r["error"]]
    print(f"完成：{len(res) - len(bad)} / {len(res)} 张表成功" + (f"；失败：{'、'.join(r['name'] for r in bad)}" if bad else ""))
    return 1 if bad else 0
