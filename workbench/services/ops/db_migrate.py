"""运维 · 数据库迁移：把现有库（config.yaml 的 mysql 段）的表和数据迁到另一个 MySQL 实例 / 库，自动建库建表、分批推数。

    python run.py migrate --to mysql://user@10.0.0.8:3306/opinionhub_bak --dry-run        # 先看要迁哪些表、多少行、目标上有没有
    python run.py migrate --to mysql://user@10.0.0.8:3306/opinionhub_bak                  # 全部表：建库 → 建表 → 推数 → 核对行数
    python run.py migrate --to ... --tables 'dwd_ai_*,src_opinion_social_work_comment_di'  # 只迁部分表（逗号分隔，支持通配符）
    python run.py migrate --to ... --exclude '*_bak,tmp_*' --workers 4                     # 排除部分表；4 张表并行
    python run.py migrate --to ... --resume                                               # 断了接着推：从目标表已有的最大主键往后
    python run.py migrate --to ... --if-exists drop                                       # 目标已有同名表：删了重建（默认 keep：保留、只补数据）

目标密码不写在命令行里：放环境变量 MIGRATE_TO_PASSWORD，或运行时按提示输入（URL 里写了也认，但会留在 shell 历史里）。
源库默认用 config.yaml / config.local.yaml 的 mysql 段，也可以用 --from mysql://user@host:port/db 指定（密码 MIGRATE_FROM_PASSWORD）。

怎么迁：
- 建库：目标库不存在就按源库的字符集 / 排序规则建；表结构用源库的 SHOW CREATE TABLE（含索引、注释、生成列），
  目标是 MySQL 5.7 / MariaDB 时把 8.0 才有的 utf8mb4_0900_* 排序规则换成 utf8mb4_unicode_ci。
- 推数：只读源库（会话只读事务），生成列（如评论表的 comment_uk）不推，由目标自己算；有主键的按主键分段读
  （WHERE 主键 > 上一段末尾 ORDER BY 主键 LIMIT n），没主键的整表流式读；按行数和字节数分批写入。
  默认 INSERT IGNORE（主键 / 唯一键冲突的跳过，可以放心重跑）；--mode replace 用源数据覆盖目标同主键的行。
- 写目标时关外键检查、保留 0 值自增 ID、允许 0000-00-00 这类老日期（和源库一致）；结束后逐表核对行数。
- 视图（--views）在表之后按依赖顺序重建，去掉 DEFINER；触发器、存储过程不迁。
"""
import argparse
import fnmatch
import getpass
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlparse

import pymysql

IF_EXISTS = ("keep", "drop", "truncate", "skip")
MODES = {"ignore": "INSERT IGNORE INTO", "replace": "REPLACE INTO", "insert": "INSERT INTO"}
MAX_BATCH_BYTES = 8 * 1024 * 1024  # 一次 executemany 大约多少字节（低于常见 max_allowed_packet 16M）
_print_lock = threading.Lock()


def q(name):
    """反引号转义标识符。"""
    return "`" + str(name).replace("`", "``") + "`"


# ---------------------------------------------------------------- 连接
def parse_url(url, password_env):
    """mysql://user[:password]@host[:port]/db → 连接参数。密码优先 URL，其次环境变量，最后交互输入。"""
    u = urlparse(url if "://" in url else "mysql://" + url)
    if u.scheme not in ("mysql", "mariadb") or not u.hostname:
        raise SystemExit(f"连接串格式不对：{url}（写 mysql://用户@主机:端口/库名）")
    db = unquote(u.path.lstrip("/"))
    pw = unquote(u.password) if u.password is not None else os.environ.get(password_env)
    return {"host": u.hostname, "port": u.port or 3306, "user": unquote(u.username or "root"), "password": pw, "database": db, "_pw_env": password_env}


def source_from_settings():
    from workbench.config import settings
    m = settings.mysql
    return {"host": m.host, "port": int(m.port), "user": m.user, "password": str(m.password or ""), "database": m.database, "charset": m.charset or "utf8mb4"}


def connect(p, database=True, stream=False):
    if p.get("password") is None:
        if not sys.stdin.isatty():
            raise SystemExit(f"没有 {p['user']}@{p['host']} 的密码：设环境变量 {p.get('_pw_env')}，或在终端里运行按提示输入")
        p["password"] = getpass.getpass(f"{p['user']}@{p['host']}:{p['port']} 的密码：")
    kw = {"host": p["host"], "port": int(p["port"]), "user": p["user"], "password": p["password"] or "", "charset": p.get("charset") or "utf8mb4",
              "autocommit": True, "connect_timeout": 15, "read_timeout": 600, "write_timeout": 600,
              "cursorclass": pymysql.cursors.SSCursor if stream else pymysql.cursors.Cursor}
    if database and p.get("database"):
        kw["database"] = p["database"]
    return pymysql.connect(**kw)


def server_version(conn):
    with conn.cursor() as c:
        c.execute("SELECT VERSION()")
        v = c.fetchone()[0]
    m = re.match(r"(\d+)\.(\d+)", v)
    return v, (int(m.group(1)), int(m.group(2))) if m else (0, 0), "mariadb" in v.lower()


def prep_source(conn):
    """源库只读：本会话开只读事务的默认值，误写会直接报错。"""
    with conn.cursor() as c:
        c.execute("SET SESSION TRANSACTION READ ONLY")


def prep_target(conn):
    with conn.cursor() as c:
        c.execute("SET SESSION FOREIGN_KEY_CHECKS = 0")
        c.execute("SET SESSION sql_mode = 'NO_AUTO_VALUE_ON_ZERO,NO_ENGINE_SUBSTITUTION'")  # 保留 id = 0、允许老数据里的 0 日期


# ---------------------------------------------------------------- 源库信息
def list_tables(conn, db, include=None, exclude=None, views=False):
    """[(表名, 类型 BASE TABLE / VIEW)]，按通配符筛选。"""
    with conn.cursor() as c:
        c.execute(f"SHOW FULL TABLES FROM {q(db)}")
        rows = list(c.fetchall())
    out = []
    for name, kind in rows:
        if kind == "VIEW" and not views:
            continue
        if kind not in ("BASE TABLE", "VIEW"):
            continue
        if include and not any(fnmatch.fnmatchcase(name, p) for p in include):
            continue
        if exclude and any(fnmatch.fnmatchcase(name, p) for p in exclude):
            continue
        out.append((name, kind))
    return out


def table_info(conn, db, table):
    """列（去掉生成列）、主键列、估算行数、DDL。"""
    with conn.cursor() as c:
        c.execute("SELECT COLUMN_NAME, EXTRA FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION",
                  (db, table))
        cols = [(n, e or "") for n, e in c.fetchall()]
        c.execute("SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
                  "AND CONSTRAINT_NAME = 'PRIMARY' ORDER BY ORDINAL_POSITION", (db, table))
        pk = [r[0] for r in c.fetchall()]
        c.execute("SELECT TABLE_ROWS, DATA_LENGTH FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s", (db, table))
        est = c.fetchone() or (None, None)
        c.execute(f"SHOW CREATE TABLE {q(db)}.{q(table)}")
        ddl = c.fetchone()[1]
    copy_cols = [n for n, e in cols if not is_generated(e)]
    return {"name": table, "cols": copy_cols, "generated": [n for n, e in cols if is_generated(e)], "pk": pk, "rows_est": est[0], "bytes_est": est[1], "ddl": ddl}


def is_generated(extra):
    """VIRTUAL / STORED / PERSISTENT GENERATED 是生成列；DEFAULT_GENERATED（默认值是表达式）不是。"""
    return bool(re.search(r"\b(VIRTUAL|STORED|PERSISTENT)\b", (extra or "").upper()))


def db_charset(conn, db):
    with conn.cursor() as c:
        c.execute("SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = %s", (db,))
        r = c.fetchone()
    return r or ("utf8mb4", "utf8mb4_general_ci")


# ---------------------------------------------------------------- DDL 适配
COLLATION_FALLBACK = "utf8mb4_unicode_ci"


def adapt_ddl(ddl, target_ver, mariadb=False):
    """源库 DDL → 目标可执行的 DDL：去掉 AUTO_INCREMENT 起始值（推数后自然对齐）；目标不支持 0900 排序规则时换掉。"""
    ddl = re.sub(r"\s+AUTO_INCREMENT=\d+", "", ddl)
    if mariadb or target_ver < (8, 0):
        ddl = re.sub(r"utf8mb4_0900_\w+", COLLATION_FALLBACK, ddl)
        ddl = re.sub(r"\s*/\*!80016 DEFAULT ENCRYPTION='N' \*/", "", ddl)
    return ddl


def adapt_collation(name, target_ver, mariadb=False):
    return COLLATION_FALLBACK if (mariadb or target_ver < (8, 0)) and name.startswith("utf8mb4_0900") else name


def view_ddl(conn, db, view):
    with conn.cursor() as c:
        c.execute(f"SHOW CREATE VIEW {q(db)}.{q(view)}")
        ddl = c.fetchone()[1]
    ddl = re.sub(r"\s+DEFINER=`[^`]*`@`[^`]*`", "", ddl)
    ddl = re.sub(r"\s+SQL SECURITY DEFINER", "", ddl)
    return ddl.replace(f"{q(db)}.", "")  # 视图里引用的源库名去掉，落到目标库


# ---------------------------------------------------------------- 分批读
def keyset_where(pk, last):
    """(a, b) > (%s, %s)：多列主键也能分段。"""
    if last is None:
        return "", []
    if len(pk) == 1:
        return f"WHERE {q(pk[0])} > %s", [last[0]]
    return f"WHERE ({', '.join(q(c) for c in pk)}) > ({', '.join(['%s'] * len(pk))})", list(last)


def select_sql(db, t, last=None, chunk=5000):
    cols = ", ".join(q(c) for c in t["cols"])
    if not t["pk"]:
        return f"SELECT {cols} FROM {q(db)}.{q(t['name'])}", []
    w, ps = keyset_where(t["pk"], last)
    order = ", ".join(q(c) for c in t["pk"])
    return f"SELECT {cols} FROM {q(db)}.{q(t['name'])} {w} ORDER BY {order} LIMIT {int(chunk)}", ps


def insert_sql(t, mode="ignore"):
    cols = ", ".join(q(c) for c in t["cols"])
    return f"{MODES[mode]} {q(t['name'])} ({cols}) VALUES ({', '.join(['%s'] * len(t['cols']))})"


def row_bytes(row):
    return sum(len(v) if isinstance(v, (bytes, str)) else 8 for v in row)


def batches(rows, max_rows, max_bytes=MAX_BATCH_BYTES):
    """按行数、字节数切批（大字段多的表一批少放几行，免得超 max_allowed_packet）。"""
    cur, size = [], 0
    for r in rows:
        b = row_bytes(r)
        if cur and (len(cur) >= max_rows or size + b > max_bytes):
            yield cur
            cur, size = [], 0
        cur.append(r)
        size += b
    if cur:
        yield cur


def pk_positions(t):
    return [t["cols"].index(c) for c in t["pk"]]


# ---------------------------------------------------------------- 迁一张表
class Migrator:
    def __init__(self, src, dst, a, log=print, should_stop=None):
        self.src, self.dst, self.a, self.log = src, dst, a, log
        self.stop = False
        self.should_stop = should_stop or (lambda: False)

    def stopped(self):
        return self.stop or self.should_stop()

    def say(self, msg):
        with _print_lock:
            self.log(msg)

    def ensure_db(self):
        sconn = connect(self.src)
        try:
            cs, coll = db_charset(sconn, self.src["database"])
        finally:
            sconn.close()
        dconn = connect(self.dst, database=False)
        try:
            ver, vt, maria = server_version(dconn)
            coll = adapt_collation(coll, vt, maria)
            with dconn.cursor() as c:
                c.execute(f"CREATE DATABASE IF NOT EXISTS {q(self.dst['database'])} DEFAULT CHARACTER SET {cs} COLLATE {coll}")
        finally:
            dconn.close()
        self.target_ver, self.target_maria = vt, maria
        self.say(f"目标 {self.dst['host']}:{self.dst['port']} MySQL {ver}：库 {self.dst['database']} 已就绪（{cs} / {coll}）")

    def table(self, name):
        """建表 + 推数 + 核对。返回 dict(name, rows, skipped, seconds, src_count, dst_count, error)。"""
        a, t0 = self.a, time.time()
        res = {"name": name, "rows": 0, "written": 0, "seconds": 0.0, "src_count": None, "dst_count": None, "error": None, "action": ""}
        if self.stopped():
            res["action"] = "已停止，没迁"
            return res
        sconn = connect(self.src)
        dconn = connect(self.dst)
        try:
            prep_source(sconn)
            prep_target(dconn)
            t = table_info(sconn, self.src["database"], name)
            with dconn.cursor() as c:
                c.execute("SHOW TABLES LIKE %s", (name,))
                exists = c.fetchone() is not None
                if exists and a.if_exists == "skip":
                    res["action"] = "目标已有，跳过"
                    return res
                if exists and a.if_exists == "drop":
                    c.execute(f"DROP TABLE {q(name)}")
                    exists = False
                if not exists:
                    c.execute(adapt_ddl(t["ddl"], self.target_ver, self.target_maria))
                    res["action"] = "建表"
                elif a.if_exists == "truncate" and not a.schema_only:
                    c.execute(f"TRUNCATE TABLE {q(name)}")
                    res["action"] = "清空后重推"
                else:
                    res["action"] = "表已存在，补数据"
            if a.schema_only:
                return res
            if not t["pk"] and res["action"] == "表已存在，补数据" and count(dconn, self.dst["database"], name):
                res["action"] = "无主键且目标已有数据，跳过（重推会重复；要重推用 --if-exists truncate）"
                return res
            res["rows"], res["written"] = self.copy(sconn, dconn, t)
            if a.verify:
                res["src_count"], res["dst_count"] = count(sconn, self.src["database"], name), count(dconn, self.dst["database"], name)
        except Exception as e:  # noqa: BLE001  一张表失败不影响别的表
            res["error"] = f"{type(e).__name__}: {e}"
        finally:
            sconn.close()
            dconn.close()
            res["seconds"] = round(time.time() - t0, 1)
        return res

    def resume_from(self, dconn, t):
        """--resume：目标表已有的最大主键（多列主键取按主键排序的最后一行）。"""
        if not t["pk"]:
            return None
        order = ", ".join(f"{q(c)} DESC" for c in t["pk"])
        with dconn.cursor() as c:
            c.execute(f"SELECT {', '.join(q(x) for x in t['pk'])} FROM {q(t['name'])} ORDER BY {order} LIMIT 1")
            r = c.fetchone()
        return tuple(r) if r else None

    def copy(self, sconn, dconn, t):
        a, db, name = self.a, self.src["database"], t["name"]
        ins = insert_sql(t, a.mode)
        done, t0, last_log = 0, time.time(), time.time()
        written = [0]
        est = t["rows_est"] or 0
        last = self.resume_from(dconn, t) if a.resume else None
        if last is not None:
            self.say(f"  {name}：从主键 {last if len(last) > 1 else last[0]} 之后接着推")
        if t["generated"]:
            self.say(f"  {name}：生成列 {'、'.join(t['generated'])} 不推，目标按表定义自己算")
        pos = pk_positions(t) if t["pk"] else []

        def write(rows):
            with dconn.cursor() as c:
                for b in batches(rows, a.batch):
                    written[0] += max(c.executemany(ins, b) or 0, 0)

        if not t["pk"]:  # 没主键：整表流式读一遍（不能断点续推）
            stream = connect(self.src, stream=True)
            try:
                prep_source(stream)
                with stream.cursor() as c:
                    sql, ps = select_sql(db, t)
                    c.execute(sql + (f" LIMIT {int(a.limit)}" if a.limit else ""), ps)
                    while not self.stopped():
                        rows = c.fetchmany(a.chunk)
                        if not rows:
                            break
                        write(rows)
                        done += len(rows)
                        last_log = self.progress(name, done, est, t0, last_log)
            finally:
                stream.close()
            return done, written[0]
        while not self.stopped():
            n = a.chunk if not a.limit else min(a.chunk, a.limit - done)
            if n <= 0:
                break
            sql, ps = select_sql(db, t, last, n)
            with sconn.cursor() as c:
                c.execute(sql, ps)
                rows = c.fetchall()
            if not rows:
                break
            write(rows)
            done += len(rows)
            last = tuple(rows[-1][i] for i in pos)
            last_log = self.progress(name, done, est, t0, last_log)
            if len(rows) < n:
                break
        return done, written[0]

    def progress(self, name, done, est, t0, last_log):
        now = time.time()
        if now - last_log < 10:
            return last_log
        rate = done / max(now - t0, 0.001)
        tail = f"，约 {done / est:.0%}" if est and est > done else ""
        self.say(f"  {name}：已推 {done:,} 行（{rate:,.0f} 行/秒{tail}）")
        return now


def count(conn, db, name):
    with conn.cursor() as c:
        c.execute(f"SELECT COUNT(*) FROM {q(db)}.{q(name)}")
        return int(c.fetchone()[0])


def same_place(a, b):
    return (a["host"].lower(), int(a["port"]), a["database"]) == (b["host"].lower(), int(b["port"]), b["database"])


def split(v):
    return [x.strip() for x in (v or "").split(",") if x.strip()]


# ---------------------------------------------------------------- 入口
def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--to", required=True, help="目标：mysql://用户@主机:端口/库名（库不存在会自动建；密码用环境变量 MIGRATE_TO_PASSWORD 或按提示输入）")
    ap.add_argument("--from", dest="src", default="", help="源：默认 config.yaml 的 mysql 段；或 mysql://用户@主机:端口/库名（密码 MIGRATE_FROM_PASSWORD）")
    ap.add_argument("--tables", default="", help="只迁这些表，逗号分隔，支持通配符 * ?（默认全部）")
    ap.add_argument("--exclude", default="", help="不迁这些表，逗号分隔，支持通配符")
    ap.add_argument("--views", action="store_true", help="视图也迁（在表之后重建，去掉 DEFINER）")
    ap.add_argument("--if-exists", choices=IF_EXISTS, default="keep",
                    help="目标已有同名表：keep 保留并补数据（默认）/ drop 删了重建 / truncate 清空重推 / skip 跳过")
    ap.add_argument("--mode", choices=list(MODES), default="ignore", help="写入：ignore 主键冲突跳过（默认，可重跑）/ replace 覆盖 / insert 冲突报错")
    ap.add_argument("--schema-only", action="store_true", help="只建库建表，不推数据")
    ap.add_argument("--resume", action="store_true", help="接着上次推：从目标表已有的最大主键往后（有主键的表）")
    ap.add_argument("--chunk", type=int, default=5000, help="每次从源库读多少行（默认 5000）")
    ap.add_argument("--batch", type=int, default=1000, help="每次写入多少行（默认 1000，大字段多的表自动按 8MB 再切）")
    ap.add_argument("--limit", type=int, default=0, help="每张表最多推多少行（试跑用，0 = 全部）")
    ap.add_argument("--workers", type=int, default=2, help="几张表并行（默认 2）")
    ap.add_argument("--no-verify", dest="verify", action="store_false", help="推完不核对行数")
    ap.add_argument("--dry-run", action="store_true", help="只列出要迁的表、估算行数、目标上是否已有，不写任何东西")
    ap.add_argument("-y", "--yes", action="store_true", help="不再确认（--if-exists drop / truncate 时默认要确认）")
    return ap


def main(argv=None, log=print):
    try:
        return migrate(build_parser().parse_args(argv), log)
    except pymysql.MySQLError as e:  # 连不上、密码错、没权限：给一句话，不甩堆栈
        raise SystemExit(f"数据库报错：{e}") from None


def migrate(a, log=print):
    a.chunk, a.batch, a.workers = max(100, a.chunk), max(1, a.batch), max(1, min(a.workers, 16))
    src = parse_url(a.src, "MIGRATE_FROM_PASSWORD") if a.src else source_from_settings()
    dst = parse_url(a.to, "MIGRATE_TO_PASSWORD")
    dst.setdefault("charset", "utf8mb4")
    if not dst["database"]:
        dst["database"] = src["database"]
    if not src["database"]:
        raise SystemExit("源库没指定库名")
    if same_place(src, dst):
        raise SystemExit("目标和源是同一个实例的同一个库，不迁")

    sconn = connect(src)
    try:
        prep_source(sconn)
        tables = list_tables(sconn, src["database"], split(a.tables), split(a.exclude), a.views)
        base = [n for n, k in tables if k == "BASE TABLE"]
        views = [n for n, k in tables if k == "VIEW"]
        infos = {n: table_info(sconn, src["database"], n) for n in base}
    finally:
        sconn.close()
    if not tables:
        raise SystemExit("没有符合条件的表（看看 --tables / --exclude）")
    total_rows = sum(int(i["rows_est"] or 0) for i in infos.values())
    total_mb = sum(int(i["bytes_est"] or 0) for i in infos.values()) / 1048576
    log(f"源 {src['host']}:{src['port']}/{src['database']} → 目标 {dst['host']}:{dst['port']}/{dst['database']}")
    log(f"要迁 {len(base)} 张表{f'、{len(views)} 个视图' if views else ''}，估算 {total_rows:,} 行、{total_mb:,.0f} MB（information_schema 估算值）")

    if a.dry_run:
        existing = set()
        try:
            d = connect(dst)
            with d.cursor() as c:
                c.execute("SHOW TABLES")
                existing = {r[0] for r in c.fetchall()}
            d.close()
            log("目标库已存在")
        except pymysql.err.OperationalError as e:
            if e.args and e.args[0] == 1049:
                log("目标库还不存在：正式运行时会自动建")
            else:
                log(f"目标连不上：{e}")
        for n in base:
            i = infos[n]
            tip = "无主键：整表流式读，不能 --resume" if not i["pk"] else f"主键 {','.join(i['pk'])}"
            gen = f"；生成列 {','.join(i['generated'])} 不推" if i["generated"] else ""
            log(f"  {n:<48} ~{int(i['rows_est'] or 0):>12,} 行  {'目标已有（' + a.if_exists + '）' if n in existing else '目标没有 → 建表'}  {tip}{gen}")
        for n in views:
            log(f"  {n:<48} 视图{'（目标已有）' if n in existing else ''}")
        return 0

    if a.if_exists in ("drop", "truncate") and not a.yes:
        if not sys.stdin.isatty():
            raise SystemExit(f"--if-exists {a.if_exists} 会删掉目标库里的同名表数据：确认无误后加 -y")
        if input(f"--if-exists {a.if_exists} 会删掉目标库 {dst['database']} 里同名表的数据，输入 yes 继续：").strip().lower() != "yes":
            raise SystemExit("已取消")

    return 1 if not run(src, dst, a, base, infos, views, log)["ok"] else 0


def describe(r, a):
    """一张表的结果 → 一行日志。"""
    if r["error"]:
        return f"✗ {r['name']}：{r['error']}"
    if r["action"].startswith("已停止"):
        return f"· {r['name']}：{r['action']}"
    if a.schema_only or r["action"].startswith(("目标已有，跳过", "无主键")):
        return f"✓ {r['name']}：{r['action']}"
    chk = "" if r["src_count"] is None else (f"，行数一致 {r['dst_count']:,}" if r["src_count"] == r["dst_count"]
                                             else f"，行数不一致：源 {r['src_count']:,} / 目标 {r['dst_count']:,}")
    new = f"（目标已有、跳过 {r['rows'] - r['written']:,}）" if a.mode == "ignore" and r["written"] < r["rows"] else ""
    return f"✓ {r['name']}：{r['action']}，读 {r['rows']:,} 行、写入 {r['written'] if a.mode == 'ignore' else r['rows']:,}{new}，{r['seconds']}s{chk}"


def run(src, dst, a, base, infos, views=(), log=print, should_stop=None, on_result=None):
    """建库 → 逐表建表推数（并行，大表先开始）→ 视图 → 汇总。命令行和工作台「数据地图」共用。
    返回 dict(ok, results, seconds, stopped)；on_result(每张表的结果) 用来给页面报进度。"""
    m = Migrator(src, dst, a, log, should_stop)
    m.ensure_db()
    t0 = time.time()
    order = sorted(base, key=lambda n: -int(infos[n]["bytes_est"] or 0))  # 大表先开始，并行时总时长短
    results = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        try:
            for r in ex.map(m.table, order):
                results.append(r)
                m.say(describe(r, a))
                if on_result:
                    on_result(r)
        except KeyboardInterrupt:
            m.stop = True  # 正在推的表在当前这段写完后停下
            ex.shutdown(wait=True, cancel_futures=True)
            m.say("已中断：已写入的保留，加 --resume 接着推")
            return {"ok": False, "results": results, "seconds": round(time.time() - t0, 1), "stopped": True}
    views_ok = True
    if views and not m.stopped():
        m.say(f"重建视图 {len(views)} 个")
        views_ok = rebuild_views(src, dst, views, a.if_exists, m.say)
    bad = [r for r in results if r["error"]]
    diff = [r for r in results if not r["error"] and r["src_count"] is not None and r["src_count"] != r["dst_count"]]
    halted = sum(1 for r in results if r["action"].startswith("已停止"))
    m.say(f"完成：{len(results) - len(bad) - halted} / {len(results)} 张表成功{f'，{halted} 张因停止没迁' if halted else ''}，共读 {sum(r['rows'] for r in results):,} 行，用时 {time.time() - t0:,.0f}s")
    if m.stopped():
        m.say("已停止：已写入的保留，之后选「断点续推」接着推")
    if diff:
        m.say("行数不一致的表（源库迁移期间还在写入、或目标原来就有数据时正常；否则用断点续推再跑一次）：" + "、".join(r["name"] for r in diff))
    if bad:
        m.say("失败的表：" + "、".join(r["name"] for r in bad) + "（修好后只重跑这些，选断点续推）")
    return {"ok": not bad and views_ok and not m.stopped(), "results": results, "seconds": round(time.time() - t0, 1), "stopped": m.stopped()}


def rebuild_views(src, dst, views, if_exists, say):
    """视图可能互相引用：按失败重试几轮（依赖的先建好）。"""
    s, d = connect(src), connect(dst)
    try:
        ddls = {v: view_ddl(s, src["database"], v) for v in views}
        pending = list(views)
        for _ in range(len(views)):
            nxt = []
            for v in pending:
                try:
                    with d.cursor() as c:
                        if if_exists != "keep":
                            c.execute(f"DROP VIEW IF EXISTS {q(v)}")
                        c.execute(ddls[v].replace("CREATE ", "CREATE OR REPLACE ", 1) if if_exists == "keep" else ddls[v])
                except pymysql.MySQLError:
                    nxt.append(v)
            if not nxt or len(nxt) == len(pending):
                pending = nxt
                break
            pending = nxt
        for v in pending:
            say(f"✗ 视图 {v} 建不了（引用的表没迁？）")
        return not pending
    finally:
        s.close()
        d.close()


if __name__ == "__main__":
    sys.exit(main())
