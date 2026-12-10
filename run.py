#!/usr/bin/env python3
"""llm-data-workbench 一键启动。

    python run.py                    # 检查环境 → 自动装缺的依赖 → 检查数据库 → 启动工作台并打开浏览器
    python run.py check              # 只检查环境（Python、依赖、配置、MySQL、模型 Key、数据目录），不启动
    python run.py config             # 打印生效的配置（密码、Key 打码）和来源
    python run.py <命令> [参数]       # 其他功能，如 python run.py label img --limit 20；python run.py <命令> -h 看参数

全局选项（放在命令前面）：
    --config FILE    用别的配置文件（默认项目根目录 config.yaml；同目录 config.local.yaml 会自动叠加）
    --no-install     缺依赖时不自动 pip install，只提示
    --no-browser     启动后不自动打开浏览器
"""
import importlib.util
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MIN_PY = (3, 9)
# import 名 → pip 包名
REQUIRED = {"yaml": "pyyaml", "pymysql": "pymysql", "fastapi": "fastapi", "uvicorn": "uvicorn", "playwright": "playwright", "PIL": "pillow", "cv2": "opencv-python-headless", "onnxruntime": "onnxruntime"}


def say(msg="", ok=None):
    mark = {True: "✓", False: "✗", None: "·"}[ok]
    print(f" {mark} {msg}" if msg else "", flush=True)


def take_global(argv):
    """取出全局选项，剩下的是命令和它的参数。"""
    opts = dict(config=None, install=True, browser=True)
    rest, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--config" and i + 1 < len(argv):
            opts["config"] = argv[i + 1]
            i += 2
            continue
        if a.startswith("--config="):
            opts["config"] = a.split("=", 1)[1]
        elif a == "--no-install":
            opts["install"] = False
        elif a == "--no-browser":
            opts["browser"] = False
        else:
            rest = argv[i:]
            break
        i += 1
    return opts, rest


# ---------------------------------------------------------------- 环境检查
def check_python():
    if sys.version_info < MIN_PY:
        raise SystemExit(f"需要 Python {'.'.join(map(str, MIN_PY))} 或更高版本，现在是 {sys.version.split()[0]}")
    say(f"Python {sys.version.split()[0]}", True)


def ensure_packages(install):
    missing = [pip for mod, pip in REQUIRED.items() if importlib.util.find_spec(mod) is None]
    if not missing:
        say("依赖已安装", True)
        return
    if not install:
        say(f"缺少依赖：{' '.join(missing)}。请运行：{sys.executable} -m pip install -r requirements.txt", False)
        raise SystemExit(1)
    say(f"缺少依赖 {' '.join(missing)}，正在安装（pip install -r requirements.txt）…")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
    if r.returncode != 0:
        raise SystemExit("依赖安装失败，请看上面 pip 的报错（常见：网络 / 需要换 pip 源）")
    importlib.invalidate_caches()
    say("依赖安装完成", True)


def ensure_browser(settings, install):
    """服务端浏览器：配置了本机 Chrome / Edge 或可执行文件就不用装；否则确认 Playwright 自带的 Chromium 在。"""
    b = settings.browser
    if b.channel or b.executable_path:
        say(f"浏览器：{b.channel or b.executable_path}", True)
        return
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exe = p.chromium.executable_path
        if exe and Path(exe).exists():
            say("浏览器：Playwright Chromium", True)
            return
    except Exception:  # noqa: BLE001
        pass
    if not install:
        say(f"没装 Playwright 的 Chromium：{sys.executable} -m playwright install chromium（或在 config.yaml 设 browser.channel: chrome）", False)
        return
    say("正在安装 Playwright Chromium（只需一次，用于核对搜索和图片采集）…")
    r = subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"])
    say("Chromium 安装完成" if r.returncode == 0 else "Chromium 安装失败：核对和图片采集用不了，其他功能不受影响。也可在 config.yaml 设 browser.channel: chrome",
        r.returncode == 0)


def check_dirs(settings):
    for k in ("out_dir", "log_dir"):
        settings.path(k).mkdir(parents=True, exist_ok=True)
    data, deliv = settings.path("data_dir"), settings.path("delivery_dir")
    has_scenic = (data / "scenic" / "pft_ai_dim_prd_scenic_base_yr_f.csv").exists()
    say(f"数据目录 {data}" + ("" if data.exists() else "（不存在：训练数据生成要用里面的参考资料，见 README「数据」一节）"), data.exists() or None)
    if data.exists() and not has_scenic:
        say("  没有 scenic/ 下的客户景区表 CSV（数据库里已有景区表的话可以忽略）")
    say(f"交付数据目录 {deliv}" + ("" if deliv.exists() else "（不存在：AI 标注 / 数据修正读交付文件时才需要）"), deliv.exists() or None)


def check_mysql(settings):
    m = settings.mysql
    where = f"{m.user}@{m.host}:{m.port}/{m.database}"
    try:
        import pymysql
        conn = pymysql.connect(host=m.host, port=int(m.port), user=m.user, password=str(m.password or ""), database=m.database,
                               charset=m.charset or "utf8mb4", connect_timeout=8)
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION()")
            ver = cur.fetchone()[0]
        conn.close()
        say(f"MySQL {where}（{ver}）", True)
        return True
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "args", [None])[0]
        hint = {1045: "用户名或密码不对", 1049: f"数据库 {m.database} 不存在：先建库 CREATE DATABASE {m.database} CHARACTER SET utf8mb4",
                2003: "连不上：检查 host / port、MySQL 是否启动、防火墙"}.get(code, "")
        say(f"MySQL {where} 连接失败：{type(e).__name__}: {e}" + (f"\n     → {hint}" if hint else ""), False)
        say("  在 config.yaml 的 mysql 段改连接信息；密码写 config.local.yaml 或环境变量 MYSQL_PASSWORD")
        return False


def ensure_scenic_table(settings, install):
    """一键启动的新库：没有客户景区表、但数据目录里有景区表 CSV 时，自动建表导入（只建新表、只插入缺的行，不动已有数据）。"""
    from workbench.core import db
    from workbench.repositories import schema
    with db.cursor() as cur:
        if db.table_exists(cur, schema.SCENIC_TABLE):
            return True
    csv_file = settings.path("data_dir") / "scenic" / "pft_ai_dim_prd_scenic_base_yr_f.csv"
    if not csv_file.exists() or not install:
        return False
    say(f"库里没有客户景区表 {schema.SCENIC_TABLE}，从 {csv_file} 建表导入…")
    from workbench.services.importers import import_scenic
    import_scenic.main([])
    return True


def check_llm(settings):
    from workbench.core import llm
    key = str(settings.llm.api_key or "")
    say(f"大模型 {settings.llm.base_url} · 模型 {settings.llm.model}" + (f" · 看图模型 {settings.llm.vision_model}" if settings.llm.vision_model else "")
        + (f" · Key {llm.mask(key)}" if key else " · config.yaml 没填 Key（工作台「设置 → AI 判断」里填也行）"), True if key else None)


def show_config(settings, cfg_mod):
    import json
    say(f"配置来源：{' → '.join(['默认值'] + settings.sources)}")
    print(json.dumps(cfg_mod.masked(), ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- 入口
def main(argv=None):
    opts, rest = take_global(sys.argv[1:] if argv is None else argv)
    if rest[:1] in (["-h"], ["--help"], ["help"]):
        from workbench.cli import usage
        print(__doc__ + "\n命令：\n  check      只检查环境\n  config     打印生效的配置\n" + usage())
        return
    if opts["config"]:
        os.environ["WORKBENCH_CONFIG"] = str(Path(opts["config"]).resolve())
    sys.path.insert(0, str(ROOT))
    named = bool(rest) and not rest[0].startswith("-")  # python run.py --port 9000 这种直接跟服务参数的，也是 serve
    cmd = rest[0] if named else "serve"
    args = rest[1:] if named else rest

    print("llm-data-workbench", flush=True)
    check_python()
    ensure_packages(opts["install"])
    from workbench import config as cfg_mod
    settings = cfg_mod.settings
    say(f"配置文件：{settings.file or '没找到 config.yaml，用默认值'}" + ("（+ config.local.yaml）" if any("local" in s for s in settings.sources) else ""),
        True if settings.file else None)

    if cmd == "config":
        show_config(settings, cfg_mod)
        return
    if cmd in ("serve", "check"):
        check_dirs(settings)
        check_llm(settings)
        db_ok = check_mysql(settings)
        ensure_browser(settings, opts["install"])
        if cmd == "check":
            print()
            say("环境检查完成" if db_ok else "MySQL 没连上：先改好 config.yaml 再启动", db_ok)
            raise SystemExit(0 if db_ok else 1)
        if not db_ok:
            raise SystemExit(1)
        ensure_scenic_table(settings, opts["install"])
        from workbench.api import app as app_mod
        a = app_mod.build_parser().parse_args(args)
        url = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '::') else a.host}:{a.port}"
        open_it = opts["browser"] and settings.server.open_browser and not os.environ.get("CI")
        print(f"\n启动工作台：{url}{'（就绪后自动打开浏览器）' if open_it else ''}\n", flush=True)
        app_mod.serve(a, ready=(lambda: threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()) if open_it else None)
        return
    from workbench import cli
    if cmd not in cli.COMMANDS:
        print(f"没有这个命令：{cmd}\n\n命令：\n  check      只检查环境\n  config     打印生效的配置\n" + cli.usage())
        raise SystemExit(2)
    cli.run(cmd, args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已停止")
