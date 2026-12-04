"""接口层 · 运行时：后台任务（Job）、服务状态（Service：设置、浏览器、任务队列、边核对边采集）。路由模块共用这里的对象。"""
import asyncio
import collections
import itertools
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from workbench.core import llm
from workbench.services.poi import crawler
from workbench.repositories import image as image_repo
from workbench.repositories import settings as settings_repo
from workbench.services.poi import review


JOB_TYPES = {"auto_review": "自动审核", "images": "采集点评图片", "cs_synth": "客服对话生成", "cs_load": "训练数据写入 MySQL", "ai_label": "AI 标注", "label_task": "AI 标注任务"}
CS_MODE_NAMES = {"rewrite": "客服对话改写", "expand": "客服对话扩展", "guide_eval": "讲解内容评价生成", "guide_narr": "个性化讲解生成"}


class Job:
    _ids = itertools.count(1)

    def __init__(self, type_, params):
        self.id = next(self._ids)
        self.type, self.params = type_, params
        self.status = "queued"  # queued / running / done / failed / cancelled / need_human
        self.done = self.total = 0
        self.created = time.strftime("%Y-%m-%d %H:%M:%S")
        self.started = self.finished = None
        self.result = self.error = None
        self.cancel = False
        self.log = collections.deque(maxlen=2000)

    def write(self, msg):
        self.log.append(f"{time.strftime('%H:%M:%S')} {msg}")

    def brief(self):
        name = CS_MODE_NAMES.get((self.params or {}).get("mode")) if self.type == "cs_synth" else None
        return dict(id=self.id, type=self.type, type_name=name or JOB_TYPES.get(self.type, self.type), params=self.params,
                    status=self.status, done=self.done, total=self.total, created=self.created, started=self.started,
                    finished=self.finished, result=self.result, error=self.error, last=self.log[-1] if self.log else "")


class Service:
    def __init__(self, args):
        self.args = args
        self.jobs: dict[int, Job] = {}
        self.queue: asyncio.Queue = asyncio.Queue()
        profile = Path(args.profile)
        profile.mkdir(parents=True, exist_ok=True)
        self.prefs = settings_repo.DbPrefs(profile / "hq_prefs.json")  # 设置存在 MySQL（hq_app_settings），浏览器目录里留一份备份
        self.browser = review.LazyBrowser(args, prefs=self.prefs)
        self.gate = review.BrowserGate()  # 浏览器使用中 / 重建中的协调
        self.current: Job | None = None
        self.review_searcher = None
        self._rs_lock = asyncio.Lock()
        self._rpc = review.make_rpc(self.get_review_searcher, self.prefs, export_url="/api/export.csv")
        # 边核对边采集：审核通过的景区排进采图队列，用单独的标签页在后台采
        self.follow_q: asyncio.Queue = asyncio.Queue()
        self.follow_pending: list[str] = []
        self.follow = dict(paused=False, current=None, done=0, images=0, failed=0, limited=0, message="", cool_until=0, cool_reason="")
        self.follow_throttle = None
        self.follow_log = collections.deque(maxlen=300)
        self.follow_page = None
        # 正在采集的 POI（follow = 边核对边采集，job = 任务中心的采集任务），用于展示进度和「下一个 POI」
        self.active: dict[str, dict] = {}

    def track(self, source, c, target, job_id=None):
        if c is None:
            self.active.pop(source, None)
            return
        info = dict(source=source, job_id=job_id, scenic_id=target["scenic"]["id"], scenic_name=target["scenic"].get("name"),
                    poi_id=target["poi"].get("poiId"), poi_name=target["poi"].get("poiName"), poi_uri=target["poi"].get("poiUri"),
                    pages=0, images=0, empty_run=0, max_pages=c.max_pages, empty_limit=c.empty_limit,
                    started=time.strftime("%H:%M:%S"), crawler=c)

        def on_progress(stat):
            info.update(pages=stat["pages"], images=stat["images"], empty_run=stat["empty_run"])
        c.on_progress = on_progress
        self.active[source] = info

    def active_brief(self):
        return [{k: v for k, v in a.items() if k != "crawler"} for a in self.active.values()]

    def empty_limit(self):
        v = self.prefs.get("collect_empty_pages")
        return 10 if v in (None, "") else int(v)

    async def rpc(self, method, payload):
        if method == "browser_state":  # 核对面板：搜索等太久时看看是不是在等浏览器重建
            return dict(restarting=self.gate.restarting, in_use=self.gate.active)
        if method in ("search", "fetch_address", "locate_input"):  # 要用浏览器的：重建时等一等
            async with self.gate.use():
                res = await self._rpc(method, payload)
        else:
            res = await self._rpc(method, payload)
        if method == "status" and (payload or {}).get("status") == "done":
            self.enqueue_follow(payload.get("scenic_id"))
        return res

    def follow_enabled(self):
        return self.prefs.get("auto_collect", True) is not False

    def enqueue_follow(self, scenic_id):
        if scenic_id and self.follow_enabled() and scenic_id not in self.follow_pending:
            self.follow_pending.append(scenic_id)
            self.follow_q.put_nowait(scenic_id)

    def flog(self, msg):
        self.follow_log.append(f"{time.strftime('%H:%M:%S')} {msg}")

    async def follow_worker(self):
        while True:
            sid = await self.follow_q.get()
            while self.follow["paused"]:
                await asyncio.sleep(2)
            try:
                if sid in self.follow_pending:
                    self.follow_pending.remove(sid)
                st0 = {}
                targets = image_repo.crawl_targets(dict(scenic_id=sid), stats=st0)
                if not targets:
                    if st0.get("skipped"):
                        self.flog(f"{sid}：保留的 {st0['skipped']} 个 POI 之前都采过，跳过")
                    continue
                th = self.follow_throttle = self.follow_throttle or crawler.Throttle.from_prefs(self.prefs)
                th.streak_limit = max(1, int(self.prefs.get("collect_limit_streak") or 3))  # 设置页改了立即生效
                th.cooldown_min = max(1, float(self.prefs.get("collect_cooldown_min") or 30))
                th.daily_cap = int(self.prefs.get("collect_daily_poi_cap") or 0)
                mp = int(self.prefs.get("collect_max_pages") or 20)
                mi = int(self.prefs.get("collect_max_images") if self.prefs.get("collect_max_images") is not None else 300)
                for t in targets:
                    if th.daily_full():
                        await self.follow_cool(th)
                    name = f"{t['scenic']['name']} / {t['poi'].get('poiName')}"
                    self.follow["current"] = name
                    for _attempt in range(3):  # 被浏览器重建打断的，重建后接着采这个 POI
                        async with self.gate.use():  # 采一个 POI 期间不重建浏览器；重建后用新的标签页
                            if self.follow_page is None or self.follow_page.is_closed():
                                self.follow_page = await self.browser.new_page()
                            c = crawler.CommentImageCrawler(self.follow_page, max_pages=mp, max_images=mi, log=self.flog,
                                                            empty_limit=self.empty_limit())
                            self.track("follow", c, t)
                            try:
                                st = await c.crawl(t)
                            finally:
                                self.track("follow", None, None)
                        if not st.get("interrupted"):
                            break
                        self.flog(f"{name}：浏览器重建打断，已采 {st['pages']} 页，重建后接着采")
                    self.follow["images"] += st["images"]
                    self.follow["limited"] += bool(st.get("limited"))
                    self.flog(f"{name}：{st['pages']} 页，新增图片 {st['images']}；{st['stop']}")
                    if th.record(st):
                        self.follow["current"] = None
                        await self.follow_cool(th)
                self.follow["done"] += 1
            except crawler.NeedHuman as e:
                self.follow.update(paused=True, message=str(e))
                self.flog(f"暂停：{e}")
                self.follow_pending.insert(0, sid)
                self.follow_q.put_nowait(sid)
            except Exception as e:  # noqa: BLE001
                self.follow["failed"] += 1
                self.flog(f"{sid} 采集失败：{type(e).__name__}: {e}")
            finally:
                self.follow["current"] = None

    async def follow_cool(self, th):
        """疑似限流 / 到每日上限：冷却等待（页面上显示原因和剩余时间，可点「立即继续」提前结束）。"""
        self.follow.update(cool_until=th.until, cool_reason=th.reason)
        self.flog(f"冷却：{th.reason}")
        await th.wait(lambda: not self.follow.get("cool_until"), self.flog, tick=300)
        self.follow.update(cool_until=0, cool_reason="")
        self.flog("冷却结束，继续采集")

    async def restart_browser(self, reason="手动重启"):
        """重建浏览器：等正在用浏览器的操作做完（最多 5 分钟），关掉整个浏览器，下次用的时候重新启动（用户目录不变，登录状态保留）。"""
        async def do():
            await self.browser.restart(reason)
            self.review_searcher = None
            self.follow_page = None
        self.flog(f"浏览器重建：{reason}")
        # 正在采的 POI 在当前这一页处理完就停下（记为「中断」，重建后接着采），不让核对搜索一直等
        n = 0
        for a in list(self.active.values()):
            a["crawler"].skip(interrupt=True)
            n += 1
        if n:
            self.flog(f"让正在采的 {n} 个 POI 先停下")
        await self.gate.exclusive(do, wait_s=90)
        self.flog("浏览器已关闭，下次用到时重新启动")

    async def browser_scheduler(self):
        """每 browser_restart_min 分钟（默认 20，0 = 不自动）重建一次浏览器。只在浏览器开着时计时。"""
        while True:
            await asyncio.sleep(20)
            try:
                mins = float(self.prefs.get("browser_restart_min") or 0)
                st = self.browser.started_at
                if mins > 0 and st and time.time() - st >= mins * 60 and not self.gate.restarting:
                    await self.restart_browser(f"定时重建（每 {mins:g} 分钟）")
            except Exception as e:  # noqa: BLE001
                self.flog(f"浏览器重建失败：{type(e).__name__}: {e}")

    async def get_review_searcher(self):
        """核对用的搜索：服务端浏览器里单独一个标签页，不和后台任务抢。"""
        async with self._rs_lock:
            if self.review_searcher is not None and self.review_searcher.page.is_closed():
                self.review_searcher = None
            if self.review_searcher is None:
                page = await self.browser.new_page()
                self.review_searcher = review.CtripSearcher(page, self.prefs, self.args.start_url, self.args.pattern)
                await page.goto(self.args.start_url, wait_until="domcontentloaded")
                await page.wait_for_timeout(1500)
            return self.review_searcher

    async def worker(self):
        while True:
            job = await self.queue.get()
            if job.cancel:
                job.status = "cancelled"
                continue
            self.current = job
            job.status, job.started = "running", time.strftime("%Y-%m-%d %H:%M:%S")
            try:
                job.result = await self.run(job)
                job.status = "cancelled" if job.cancel else "done"
            except crawler.NeedHuman as e:
                job.status, job.error = "need_human", str(e)
                job.write(f"需要人工：{e}")
            except Exception as e:  # noqa: BLE001
                job.status, job.error = "failed", f"{type(e).__name__}: {e}"
                job.write(traceback.format_exc(limit=3))
            finally:
                job.finished = time.strftime("%Y-%m-%d %H:%M:%S")
                self.current = None

    async def run(self, job):
        p = job.params
        stop = lambda: job.cancel  # noqa: E731

        def progress(done, total):
            job.done, job.total = done, total

        if job.type == "auto_review":
            on_ok = self.enqueue_follow if not p.get("dry_run") else (lambda sid: None)
            ns = SimpleNamespace(city=p.get("city") or "", grade=p.get("grade") or "", q=p.get("q") or "",
                                 limit=int(p.get("limit") or 0), no_alias=bool(p.get("no_alias")), spots=bool(p.get("spots")),
                                 max_extra=int(p.get("max_extra") or 8), cache_only=bool(p.get("cache_only")),
                                 dry_run=bool(p.get("dry_run")), verbose=bool(p.get("verbose", True)),
                                 reviewer=p.get("reviewer") or "auto", max_fail=5)
            ai_cfg = llm.config(self.prefs) if p.get("use_ai", True) else None
            guarded = review.GuardedSearcher(self.browser.get_searcher, self.gate)

            async def get_guarded():
                return guarded
            return await review.auto_review(ns, get_guarded, log=job.write, should_stop=stop, progress=progress,
                                            on_approved=on_ok, ai_cfg=ai_cfg)
        if job.type == "images":
            f = dict(city=p.get("city") or "", grade=p.get("grade") or "", q=p.get("q") or "")
            return await crawler.crawl_all(self.browser.get_page, f, max_pages=int(p.get("max_pages") or 20),
                                           max_images=int(p.get("max_images") if p.get("max_images") not in (None, "") else 300),
                                           limit=int(p.get("limit") or 0), refresh=bool(p.get("refresh")),
                                           log=job.write, should_stop=stop, progress=progress,
                                           empty_limit=int(p["empty_pages"]) if p.get("empty_pages") not in (None, "") else self.empty_limit(),
                                           on_crawler=lambda c, t: self.track("job", c, t, job.id),
                                           throttle=crawler.Throttle.from_prefs(self.prefs), guard=self.gate.use)
        raise ValueError(f"未知任务类型 {job.type}")

    async def launch(self, job, fn):
        """在线程里跑一个生成 / 标注任务（不占核对、采集的任务队列）：登记、更新进度、记录结果或失败原因。"""
        self.jobs[job.id] = job
        job.status, job.started = "running", time.strftime("%Y-%m-%d %H:%M:%S")

        def progress(done, total):
            job.done, job.total = done, total
        try:
            job.result = await asyncio.to_thread(fn, progress)
            job.status = "cancelled" if job.cancel else "done"
        except Exception as e:  # noqa: BLE001
            job.status, job.error = "failed", f"{type(e).__name__}: {e}"
            job.write(f"失败：{job.error}")
        finally:
            job.finished = time.strftime("%Y-%m-%d %H:%M:%S")
