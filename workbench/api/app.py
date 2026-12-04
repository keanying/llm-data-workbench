"""景区 POI 数据工作台 —— 常驻服务（网页 + 接口）。

    python run.py serve --channel chrome            # 默认 http://127.0.0.1:8800 ，浏览器打开即是工作台
    python run.py serve --cities 北京市,上海市 --port 8800   # 只看部分城市（默认全国）

- 网页：总览 / 核对 / 图片采集 / 数据预览 / 图片预览 / 任务中心（web/ 目录，React + Semi Design 本地副本，无需构建、不依赖 CDN）
- 核对：网页里的核对面板（与 panel.js 同一份代码），搜索由服务端浏览器在携程搜索框里输入、读下拉结果
- 任务队列：自动审核（auto_review）、点评图片采集（images）逐个执行；进度、日志、取消；遇到登录/验证停在「需要人工」
- 服务端浏览器两个标签页：一个给核对搜索，一个给后台任务，互不打断；浏览器目录和 `run.py review run` 分开，可以同时开
"""
import argparse
import asyncio
import contextlib
import re
import uvicorn
from fastapi import Body, FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from workbench.repositories import migrations
from workbench.repositories import schema
from workbench.services.poi import review

from workbench.api.routes import datamap as datamap_routes, images, jobs, label, label_tasks, review as review_routes, settings as settings_routes, synth
from workbench.api.service import Service
from workbench.config import WEB_DIR, settings


def create_app(args, on_ready=None):
    """装配 FastAPI：服务状态（Service）+ 页面 / 静态文件 + 各路由模块。on_ready：服务就绪后调用一次。"""
    svc = Service(args)
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        loop = asyncio.get_running_loop()
        loop.create_task(svc.worker())
        loop.create_task(svc.follow_worker())
        loop.create_task(svc.browser_scheduler())
        if getattr(svc, "label_kick", None):
            svc.label_kick()  # AI 标注任务排队执行器
        url = f"http://{args.host}:{args.port}"
        loop.call_later(0.5, lambda: print(f"服务已就绪：{url}  （浏览器打开即是工作台；Ctrl+C 停止）", flush=True))
        if on_ready:
            loop.call_later(0.8, on_ready)
        yield
        await svc.browser.close()

    app = FastAPI(title="携程 POI 核对 / 景点图像采集服务", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=2048)  # web/vendor 里的前端库较大，压缩后传输

    @app.get("/", response_class=HTMLResponse)
    def index():
        # 给页面里引用的 css/js 加上版本号（文件修改时间），升级后浏览器不会用旧缓存
        def ver(m):
            f = WEB_DIR / m.group(2)
            try:
                return f"{m.group(1)}{m.group(2)}?v={int(f.stat().st_mtime)}"
            except OSError:
                return m.group(0)
        page = re.sub(r"(/web/|/)((?:vendor/)?[\w.-]+\.(?:css|js))(?=\")", ver, (WEB_DIR / "index.html").read_text(encoding="utf-8"))
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    @app.get("/panel.js")
    def panel_js():
        return FileResponse(WEB_DIR / "panel.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"})

    @app.middleware("http")
    async def no_stale_assets(request, call_next):
        """网页文件每次都向服务确认是否有更新（没变会返回 304，不重复下载），避免升级后浏览器用旧的 app.js。"""
        resp = await call_next(request)
        if request.url.path.startswith("/web/"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    app.mount("/web", StaticFiles(directory=WEB_DIR), name="web")

    @app.get("/api/health")
    def health():
        return dict(migrations.health(), current_job=svc.current.id if svc.current else None, queued=svc.queue.qsize(),
                    need_human=sum(1 for j in svc.jobs.values() if j.status == "need_human"), reviewer=svc.prefs.get("reviewer") or "")

    @app.post("/api/rpc/{method}")
    async def rpc(method: str, payload: dict = Body(default={})):
        """核对面板的后端方法（hello / list / detail / search / poi / status / prefs / fetch_address / locate_input / export）。"""
        try:
            return await svc.rpc(method, payload)
        except Exception as e:  # noqa: BLE001  错误以 {error} 返回给面板显示
            return dict(error=f"{type(e).__name__}: {e}")

    @app.get("/api/follow")
    def follow_state():
        return dict(svc.follow, enabled=svc.follow_enabled(), pending=len(svc.follow_pending), log=list(svc.follow_log)[-50:],
                    active=svc.active_brief())

    @app.post("/api/follow")
    def follow_set(payload: dict = Body(default={})):
        if "enabled" in payload:
            svc.prefs["auto_collect"] = bool(payload["enabled"])
            svc.prefs.save()
        if payload.get("resume"):
            svc.follow.update(paused=False, message="")
            if svc.follow.get("cool_until"):  # 冷却中点「继续」= 提前结束冷却
                svc.follow["cool_until"] = 0
                if svc.follow_throttle:
                    svc.follow_throttle.until = 0
        if payload.get("pause"):
            svc.follow["paused"] = True
        return follow_state()

    for mod in (review_routes, images, jobs, synth, label, label_tasks, settings_routes, datamap_routes):
        mod.register(app, svc)
    return app


def build_parser():
    """服务参数：默认都取 config.yaml（server / browser / poi_review 段），命令行给了就以命令行为准。"""
    b, sv = settings.browser, settings.server
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=sv.host, help=f"监听地址（config.yaml server.host，现在 {sv.host}）")
    ap.add_argument("--port", type=int, default=int(sv.port), help=f"端口（config.yaml server.port，现在 {sv.port}）")
    ap.add_argument("--profile", default=str(settings.rel(b.profile_dir)), help="服务用的浏览器目录（config.yaml browser.profile_dir；和 run.py review run 分开）")
    ap.add_argument("--channel", default=b.channel, help="chrome / msedge：用本机浏览器（config.yaml browser.channel）")
    ap.add_argument("--executable-path", default=b.executable_path)
    ap.add_argument("--headless", action="store_true", default=bool(b.headless), help="无界面（遇到验证码没法人工处理，不建议）")
    ap.add_argument("--start-url", default=b.start_url or review.DEFAULT_START_URL)
    ap.add_argument("--throttle-ms", type=int, default=int(b.throttle_ms or 0), help="两次搜索最小间隔（毫秒），0 = 用设置页的（默认 2500）")
    ap.add_argument("--cities", default="", help="只看这些城市（逗号分隔，按顺序依次跑）；默认 config.yaml poi_review.cities，空 = 全国")
    ap.add_argument("--all-cities", action="store_true", help="全国（忽略 config.yaml 里的城市）")
    return ap


def serve(args, ready=None):
    """自检 MySQL → 启动服务（阻塞直到 Ctrl+C）。ready：服务就绪后调用一次（run.py 用来打开浏览器）。"""
    args.pattern = review.DEFAULT_PATTERNS
    if args.cities:
        schema.DEFAULT_CITIES[:] = [c.strip() for c in args.cities.split(",") if c.strip()]
    if args.all_cities:
        schema.DEFAULT_CITIES[:] = []
    print("检查 MySQL（第一次升级到新版本时会顺带升级数据，表大时要等一会，进度会打印在下面）…", flush=True)
    review.check_db()
    uvicorn.run(create_app(args, on_ready=ready), host=args.host, port=args.port, log_level="warning")


def main(argv=None):
    serve(build_parser().parse_args(argv))


if __name__ == "__main__":
    main()
