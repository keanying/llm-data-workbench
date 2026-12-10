"""接口层 · AI 标注任务（/api/lt/*）：每个数据集新建标注任务 → 后台跑（CS / GE / NAR 从生成训练数据到思维链一套做完，
IMG 直接标注，SEN 读客户评论表标注并写回）；任务记录、进度、详情、处理明细；标注结果列表 / 详情 / 导出；清理标注结果和运行记录。"""
import asyncio
import collections
import time

from fastapi import Body, HTTPException, Request
from fastapi.responses import StreamingResponse

from workbench.api.service import Job
from workbench.core import llm
from workbench.config import settings
from workbench.repositories import label_runs
from workbench.services.labeling import cot_gen, label_tasks as lt

LIVE = ("queued", "running")
PARALLEL, PARALLEL_MAX = 3, 5  # AI 标注任务同时最多跑几个：默认 3，设置里可改 1～5


def sen_writeback(std):
    """SEN：这条写回评论表的 AI 结果列（页面上对照看）。"""
    from workbench.services.labeling import standard
    if not std:
        return {}
    v = standard.sen_writeback(std.get("output") or {}, (std.get("quality") or {}).get("needs_review"))
    return {"writeback": v, "table": settings.tables.sen_comment}


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def register(app, svc, store=None):
    store = store or label_runs.MysqlStore()
    svc.label_store = store
    live = {}  # 任务 ID → 内存里的 Job（处理明细、日志、实时进度）

    def err(e):
        return HTTPException(400, f"{type(e).__name__}: {e}" if not isinstance(e, ValueError) else str(e))

    def busy(ds):
        """这个数据集有没有在跑的任务（AI 标注任务，或旧接口起的生成 / 图像标注任务）。"""
        if any(j.status in LIVE and j.params["dataset"] == ds for j in live.values()):
            return True
        legacy = {"img": ("ai_label",), "cs": ("cs_synth",), "ge": ("cs_synth",), "nar": ("cs_synth",)}.get(ds, ())
        modes = {"cs": ("rewrite", "expand"), "ge": ("guide_eval",), "nar": ("guide_narr",)}.get(ds)
        return any(j.type in legacy and j.status in LIVE and (modes is None or (j.params or {}).get("mode") in modes) for j in svc.jobs.values())

    def counts(rows):
        """给任务补上从标注表数出来的条数（table：已标注 / 目标 / 待标注…），有目标条数的任务进度也按它显示。
        边标边审、边删：删了进度就退回去，跑着的任务会接着补满。数不出来（库连不上等）就照旧显示内存 / 记录里的进度。"""
        try:
            got = lt.task_counts(rows, detail=len(rows) == 1)
        except Exception as e:  # noqa: BLE001
            for r in rows:
                r["table_error"] = f"{type(e).__name__}: {e}"[:200]
            return rows
        for r in rows:
            c = got.get(r["id"])
            if not c:
                continue
            r["table"] = c
            main = {"img": "label", "sen": "sen", "cs": "gen", "ge": "gen", "nar": "gen"}.get(r["dataset"])
            if c["target"] and (r.get("status") != "running" or (r.get("stage") or main) == main):
                r["done"], r["total"] = c["labeled"], c["target"]
        return rows

    adopted = set()  # 这次服务启动后已经归过老结果的数据集

    def adopt(ds):
        """把没记到任何任务批次里的老结果按时间归到这个数据集的任务名下（见 lt.adopt_runs）。出错不影响任务。"""
        adopted.add(ds)
        try:
            rows = store.list(ds, 0, 1000)["items"]
            stats = {r["id"]: dict(r.get("stats") or {}) for r in rows}
            touched = set()

            def add(tid, rid):
                j = live.get(tid)
                if j and j.status in LIVE:
                    lt.add_run_id(j.stats, rid)
                else:
                    lt.add_run_id(stats[tid], rid)
                    touched.add(tid)

            def note(tid, n):
                msg = f"标注表里有 {n} 条之前没记到任务批次里的结果（早先的版本跑的），按时间归到本任务，算进已标注"
                j = live.get(tid)
                if j and j.status in LIVE:
                    j.write(msg)
                else:
                    row = store.get(tid) or {}
                    store.update(tid, log=list(row.get("log") or [])[-299:] + [f"{time.strftime('%H:%M:%S')} {msg}"])
            got = lt.adopt_runs(ds, rows, add, log=note)
            for tid in touched:
                store.update(tid, stats=stats[tid])
            return got
        except Exception:  # noqa: BLE001
            return {}

    def merge(row):
        """数据库里的记录 + 内存里的实时状态。"""
        j = live.get(row["id"])
        if j and j.status in LIVE:
            row.update(done=j.done, total=j.total, stage=j.stage, stats=j.stats, error=j.error, cancel=j.cancel, status="running",
                       last=j.log[-1] if j.log else "")
        elif j:
            row.update(last=j.log[-1] if j.log else "")
        row["stage_name"] = lt.stage_names().get(row.get("stage") or "", "")
        row["has_items"] = bool(j and j.items)
        return row

    def persist(tid, job, final=False):
        now = time.time()
        if not final and now - job.synced < 2:
            return
        job.synced = now
        st = {"queued": "running", "running": "running"}.get(job.status, job.status)
        try:
            store.update(tid, status=st, stage=job.stage, done=job.done, total=job.total, stats=job.stats, log=list(job.log)[-300:],
                         error=job.error, **({"finished_at": job.finished or _now()} if final else {}))
        except Exception:  # noqa: BLE001  记录写不进去不影响任务本身
            pass

    async def run_one(row):
        """跑一个任务直到结束（排队执行器调用）。"""
        if row.get("action") not in ("fill", "fix") and await asyncio.to_thread(adopt, row["dataset"]):  # 老结果归到任务名下后重新取一次（批次变了）
            row = await asyncio.to_thread(store.get, row["id"]) or row
        tid, ds, action, p = row["id"], row["dataset"], row["action"], row["params"] or {}
        job = Job("label_task", dict(task_id=tid, dataset=ds, action=action, mode=p.get("mode")))
        job.items, job.stats, job.stage, job.synced = collections.deque(maxlen=1000), {}, None, 0
        prev = dict(row.get("stats") or {})
        resume = prev.pop("resume_from", None)  # 从哪个状态接着跑：interrupted（服务重启）/ cancelled / failed；None = 新任务或完成后再跑
        done0 = 0  # 断点续跑时上次已处理的条数：进度、统计接着算，「本次最多」只跑剩下的
        if resume:
            job.log.extend((row.get("log") or [])[-300:])  # 接着上次的日志写
            job.stats = prev  # 统计接着累加（生成任务：已生成的算在目标条数里）
            job.stats.pop("repair", None)
            job.stats.pop("deleted", None)  # 旧版本的「删后补标」计数：现在按标注表里的条数补，不用了
            if action == "fill":  # 补写任务没有标注表可数：接着上次处理的条数，「本次最多」只跑剩下的
                done0 = int(row.get("done") or 0)
                lim = int(p.get("limit") or 0)
                if lim:
                    p = dict(p, limit=max(lim - done0, 0))
        live[tid] = job
        log = job.write

        def write(msg):
            log(msg)
            persist(tid, job)
        job.write = write
        base = llm.config(svc.prefs)
        if not base.get("ai_api_key"):
            job.status, job.error = "failed", "没有 AI 的 API Key：先在「设置 → AI 判断」里填"
            job.write(job.error)
            persist(tid, job, final=True)
            return
        cfg = lt.make_cfg(ds, action, p, base)
        cfg["face_mask"] = svc.prefs.get("face_label", True) is not False  # 图片送模型前给人脸打码

        def fn(progress):
            def prog(d, t):
                progress(done0 + d, done0 + t)  # 补写任务续跑：接着上次的进度；其他任务的进度本来就是标注表里的条数
                persist(tid, job)

            def on_item(it):
                it["n"] = job.items[-1]["n"] + 1 if job.items else 1
                it["time"] = time.strftime("%H:%M:%S")
                job.items.append(it)
                persist(tid, job)

            def stage(key):
                job.stage = key
                job.done = job.total = 0
                persist(tid, job)
            ctx = lt.Ctx(log=write, should_stop=lambda: job.cancel, progress=prog, on_item=on_item, stage=stage)
            ctx.stats = job.stats
            return lt.execute(ds, action, p, cfg, ctx)
        lim0 = int((row.get("params") or {}).get("limit") or 0)
        if resume and action == "fill" and lim0 and not p.get("limit"):
            job.status, job.done, job.total = "done", done0, done0
            job.write(f"本次最多 {done0} 条已经跑满，没有剩下的")
            persist(tid, job, final=True)
            return
        have = 0
        if resume and action == "label" and lim0:  # 标注表里本任务的条数已经够了：不用再跑（审核时删了就不够，会接着补）
            have = (counts([dict(row, stats=job.stats)])[0].get("table") or {}).get("labeled", 0)
            if have >= lim0:
                job.status, job.done, job.total = "done", have, lim0
                job.write(f"标注表里本任务已有 {have} 条，够了本次最多 {lim0} 条，没有要补的")
                persist(tid, job, final=True)
                return
        await asyncio.to_thread(store.update, tid, status="running", stage=None, done=done0, total=done0, error=None, started_at=_now(), finished_at=None)
        rest = int(p.get("limit") or 0) if done0 else 0
        how = {"interrupted": "服务重启后自动接着跑", "cancelled": "继续", "failed": "失败后重跑", "refill": "补满审核时删掉的",
               "more": "接着修剩下的需复核"}.get(resume)
        write(f"{'—— ' + how + '（断点续跑：已完成的不会重复调用模型）' if how else '开始'}：{row.get('name') or ''}（{lt.ACTIONS[action]}）· 模型 {cfg.get('ai_model')}"
              + (f" · 之前已生成 {int(job.stats.get('ok') or 0)} 条" if resume and action == "generate" and job.stats.get("ok") else "")
              + (f" · 之前已处理 {done0} 条" + (f"，这次只跑剩下的 {rest} 条" if rest else "") if done0 else "")
              + (f" · 标注表里本任务已有 {have} 条，还差 {lim0 - have} 条" if have else ""))
        await svc.launch(job, fn)
        if job.status == "done":
            job.write("全部完成")
        job.stage = None
        persist(tid, job, final=True)

    wake = asyncio.Event()
    runner = []
    running = {}  # 任务 ID → (asyncio.Task, 数据集)：已经从队列里取出来在跑的

    def parallel():
        """同时最多跑几个任务（设置 → AI 判断 → 标注任务并行，默认 3，1～5）。"""
        try:
            n = int(svc.prefs.get("label_parallel") or PARALLEL)
        except (TypeError, ValueError):
            n = PARALLEL
        return max(1, min(n, PARALLEL_MAX))

    async def guard(row):
        try:
            await run_one(row)
        except Exception as e:  # noqa: BLE001
            await asyncio.to_thread(store.update, row["id"], status="failed", error=f"{type(e).__name__}: {e}", finished_at=_now())
        finally:
            running.pop(row["id"], None)
            wake.set()  # 空出一个位置：叫醒执行器取下一个

    def pick(rows):
        """按创建顺序挑能开跑的：并行没满；同一个数据集同时只跑一个（同数据集的任务会取到同一批数据，并行会重复标）。"""
        out, taken = [], {d for _, d in running.values()}
        for r in rows:
            if len(running) + len(out) >= parallel():
                break
            if r["id"] in running or r["dataset"] in taken or busy(r["dataset"]):
                continue
            out.append(r)
            taken.add(r["dataset"])
        return out

    def why_wait(x):
        """排队的为什么还没开始：same_ds = 同数据集有任务在跑；slot = 并行已满，等空位。"""
        if x.get("status") == "queued" and x["id"] not in running:
            x["wait"] = "same_ds" if x["dataset"] in {d for _, d in running.values()} or busy(x["dataset"]) else "slot"
        return x

    async def queue_loop():
        """排队执行：按创建顺序取，最多同时跑 parallel() 个，不同数据集并行、同一数据集排队。"""
        try:  # 服务刚起来：上次被重启打断的放回队列，自动接着跑（排队的照常接着排）
            ids = await asyncio.to_thread(store.requeue_running)
            if ids:
                print(f"AI 标注：上次没跑完的 {len(ids)} 个任务（#{', #'.join(map(str, ids))}）自动接着跑", flush=True)
        except Exception as e:  # noqa: BLE001  数据库暂时连不上不影响服务
            print(f"AI 标注任务表检查失败：{type(e).__name__}: {e}", flush=True)
        try:
            await asyncio.to_thread(auto_fix)
        except Exception as e:  # noqa: BLE001
            print(f"AI 标注：检查历史需复核失败：{type(e).__name__}: {e}", flush=True)
        while True:
            try:
                await asyncio.wait_for(wake.wait(), 5)
            except asyncio.TimeoutError:
                pass
            wake.clear()
            if len(running) >= parallel():
                continue
            try:
                rows = await asyncio.to_thread(store.queued)
            except Exception:  # noqa: BLE001  数据库暂时连不上：下一轮再试
                continue
            for row in pick(rows):
                running[row["id"]] = (asyncio.get_running_loop().create_task(guard(row)), row["dataset"])

    def auto_fix():
        """服务启动后：库里有历史需复核（CS / GE / NAR 样本没自修过的、思维链这一版规则没修过的）就自动排队自检修复。
        这个数据集已经有自检修复任务（停了 / 中断 / 失败 / 跑完）：在最近那个任务里接着跑剩下的（日志、统计接着记，本次不限条数）；
        一个都没有才新建「自修复_…」任务。设置 lt_auto_fix = false 关掉；没有 AI Key 不跑；已经在排队 / 在跑的不动。"""
        if svc.prefs.get("lt_auto_fix", True) is False or not llm.config(svc.prefs).get("ai_api_key"):
            return []
        from workbench.services.labeling import review_fix
        queued = {(r["dataset"], r["action"]) for r in store.queued()}
        made = []
        for ds in ("cs", "ge", "nar"):
            if (ds, "fix") in queued:
                continue
            try:
                n = review_fix.pending(ds)
            except Exception:  # noqa: BLE001  表还没建 / 连不上：这个数据集跳过
                continue
            if not (n["samples"] or n["cot"]):
                continue
            old = next((r for r in store.list(dataset=ds, limit=200)["items"] if r["action"] == "fix"), None)
            if old and old["status"] == "running":
                continue
            if old:  # 接着最近那个任务修剩下的
                p0 = dict(old.get("params") or {})
                stats = dict(old.get("stats") or {}, resume_from=old["status"] if old["status"] in ("cancelled", "interrupted", "failed") else "more")
                store.update(old["id"], status="queued", error=None, params=dict(p0, limit=0), stats=stats)
                made.append(old["id"])
                print(f"AI 标注：{lt.DATASETS[ds]['name']} 还有需复核（样本 {n['samples']} 条、思维链 {n['cot']} 条），"
                      f"在已有的自检修复任务 #{old['id']}「{old.get('name') or ''}」里接着修" + ("（原来限了条数，这次不限）" if p0.get("limit") else ""), flush=True)
                continue
            p = vars(lt.fix_args(dict(auto=True)))
            name = f"自修复_{lt.DATASETS[ds]['name'].split()[0]}_样本{n['samples']}_思维链{n['cot']}_{time.strftime('%m%d-%H%M')}"
            tid = store.create(dataset=ds, action="fix", name=name, params=p, status="queued", stats={}, log=[],
                               created_by="启动时自动")
            made.append(tid)
            print(f"AI 标注：{lt.DATASETS[ds]['name']} 有历史需复核（样本 {n['samples']} 条、思维链 {n['cot']} 条），已自动建自检修复任务 #{tid} 排队", flush=True)
        return made

    def kick():
        """确保排队执行器在跑，并叫醒它（只能在异步接口里调用）。"""
        if not runner or runner[0].done():
            runner[:] = [asyncio.get_running_loop().create_task(queue_loop())]
        wake.set()

    svc.label_kick = kick  # 服务启动时（app.py 的 lifespan）调用：重启前排着队的接着跑

    # ---------------- 参数 / 预估
    @app.get("/api/lt/meta")
    def lt_meta():
        cfg = llm.config(svc.prefs)
        q = settings.path("delivery_dir")
        files = sorted(x.name for x in q.glob("*") if x.suffix.lower() in (".zip", ".csv") and "图片" in x.name) if q.exists() else []
        from workbench.services.labeling import img_label
        from workbench.services.synth import cs_synth
        from workbench.services.labeling import sen_codes, sen_label
        return dict(datasets=lt.DATASETS, actions=lt.ACTIONS, stages=lt.STAGES, ds_stages=lt.DS_STAGES, cs_modes=lt.CS_MODES,
                    sen_scopes=sen_label.SCOPES, sen_scope_desc=sen_label.SCOPE_DESC, sen_defaults=sen_label.DEFAULTS, sen_channels=sen_codes.CHANNELS, sen_table=settings.tables.sen_comment, params=svc.prefs.get("lt_params") or {},
                    data_dir=svc.prefs.get("cs_data_dir") or "", data_dir_default=str(cs_synth.DATA_DIR) if cs_synth.DATA_DIR.exists() else "",
                    has_key=bool(cfg.get("ai_api_key")), default_model=cfg.get("ai_model"), vision_model=llm.vision_model(cfg), files=files,
                    img_formats=img_label.EXPORT_FMTS, cot_formats=cot_gen.EXPORT_FORMATS,
                    busy={ds: busy(ds) for ds in lt.DATASETS}, gen_caps=lt.CAP, parallel=parallel())

    def remember(ds, action, p):
        allp = dict(svc.prefs.get("lt_params") or {})
        allp[f"{ds}:{action}" + (f":{p.get('mode')}" if ds == "cs" and action == "generate" else "")] = p
        if ds == "cs" and action == "generate":
            allp["cs:generate"] = p  # 最近一次用的方式
        svc.prefs["lt_params"] = allp
        if p.get("data_dir"):
            svc.prefs["cs_data_dir"] = p["data_dir"]
        svc.prefs.save()

    @app.post("/api/lt/preview")
    async def lt_preview(payload: dict = Body(default={})):
        """不调模型：按参数估一下这次会处理多少条。"""
        ds, action = payload.get("ds") or "", payload.get("action") or "generate"
        try:
            action, p = lt.normalize(ds, action, payload.get("params") or {}, svc.prefs.get("cs_data_dir") or "")
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        logs = []
        try:
            if ds == "sen":
                from workbench.services.labeling import sen_label
                a = sen_label.args(p)
                n, h, planned = await asyncio.to_thread(sen_label.plan, a)
                res = dict(available=n, labeled_before=h if a.scope != "discarded" else 0, planned=planned, relabel=a.relabel,
                           skip_history=sen_label.skip_history(a), table=settings.tables.sen_comment)
                logs.append(f"评论表 {settings.tables.sen_comment}：「{sen_label.SCOPES[a.scope]}」符合条件 {n:,} 条"
                            + ((f"，其中工作台之前已标过 {h:,} 条（" + ("默认跳过、沿用" if sen_label.skip_history(a) else "勾了重标，也会重新标") + "）")
                               if h and a.scope != "discarded" else "") + f"，本次标 {planned:,} 条")
            elif action == "label":
                from workbench.services.labeling import img_label
                res = await asyncio.to_thread(img_label.preview, lt.img_args(p), logs.append)
            elif action == "generate":
                res = await asyncio.to_thread(lt.gen_module(p["mode"]).preview, lt.gen_args(p), logs.append)
            else:
                res = {}
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        remember(ds, action, p)
        return dict(res, action=action, log=logs[-20:])

    @app.post("/api/lt/sen/scopes")
    async def lt_sen_scopes(payload: dict = Body(default={})):
        """SEN 新建任务的范围下拉：按当前筛选，每个范围多少条、其中已标过多少、实际会标多少（不调模型）。"""
        from workbench.services.labeling import sen_label
        try:
            counts = await asyncio.to_thread(sen_label.scope_counts, payload.get("params") or {})
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        return dict(counts=counts, names=sen_label.SCOPES, desc=sen_label.SCOPE_DESC)

    # ---------------- 任务
    @app.get("/api/lt/tasks")
    async def lt_tasks(ds: str = "", offset: int = 0, limit: int = 50):
        kick()
        try:
            for x in ([ds] if ds else list(lt.DATASETS)):
                if x not in adopted and x in lt.DATASETS:  # 服务启动后第一次看任务列表：先把老结果归到任务名下
                    await asyncio.to_thread(adopt, x)
            r = await asyncio.to_thread(store.list, ds, offset, min(limit, 200))
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        r["items"] = [why_wait(x) for x in counts([merge(x) for x in r["items"]])]
        r.update(parallel=parallel(), running=len(running))
        return r

    @app.post("/api/lt/tasks")
    async def lt_create(payload: dict = Body(...)):
        """新建标注任务（tasks=[...] 一次建多个，不同数据集也行）；start=true（默认）建好就排队，按创建顺序依次跑。"""
        items = payload.get("tasks") or [payload]
        made = []
        for x in items:
            ds, action = x.get("ds") or "", x.get("action") or "generate"
            try:
                action, p = lt.normalize(ds, action, x.get("params") or {}, svc.prefs.get("cs_data_dir") or "")
            except Exception as e:  # noqa: BLE001
                raise err(ValueError(f"{lt.DATASETS.get(ds, {}).get('name', ds)}：{e}")) from e
            made.append((ds, action, p, (x.get("name") or "").strip()[:200]))
        out = []
        for ds, action, p, name in made:
            remember(ds, action, p)
            tid = await asyncio.to_thread(store.create, dataset=ds, action=action, name=name or lt.default_name(ds, action, p), params=p,
                                          status="queued" if payload.get("start", True) else "created", stats={}, log=[],
                                          created_by=svc.prefs.get("reviewer") or None)
            out.append(merge(await asyncio.to_thread(store.get, tid)))
        kick()
        return dict(items=out, queued=sum(1 for x in out if x["status"] == "queued"))

    def must(tid):
        row = store.get(tid)
        if not row:
            raise HTTPException(404, f"没有任务 #{tid}（可能已删除）")
        return row

    @app.get("/api/lt/tasks/{tid}")
    def lt_task(tid: int, offset: int = 0, limit: int = 100):
        """任务详情：参数、状态、阶段、进度、统计、日志、处理明细（最近 1000 条，只在服务内存里）。"""
        row = why_wait(counts([merge(must(tid))])[0])
        j = live.get(tid)
        items = list(j.items)[::-1] if j else []
        if row["dataset"] == "sen":
            from workbench.services.labeling import sen_label
            light = sen_label.light
        else:
            light = lt.img_light if row["dataset"] == "img" else lt.gen_light
        if j:
            row["log"] = list(j.log)[-300:]
        return dict(task=row, stages=lt.stages_of(row["dataset"], row["action"]), items=[light(x) for x in items[offset:offset + limit]],
                    total_items=len(items), items_note="" if j else "处理明细只在服务内存里（最近 1000 条），服务重启后看不到；结果在「标注结果」里")

    @app.get("/api/lt/tasks/{tid}/item/{n}")
    def lt_item(tid: int, n: int):
        j = live.get(tid)
        it = next((x for x in (j.items if j else []) if x["n"] == n), None)
        if not it:
            raise HTTPException(404, "没有这条（只保留最近 1000 条，服务重启后清空）")
        if j.params["dataset"] == "img":
            return dict(kind=it["kind"], error=it.get("error"), img=it["img"], record=it.get("record"), exchange=it.get("exchange"))
        if j.params["dataset"] == "sen":  # 不回评论表原行（有评论用户信息），只回标准 JSON（raw 里的用户字段由页面按 raw_hidden 隐去）
            res = it.get("result") or {}
            std = res.get("std")
            return dict(kind=it["kind"], error=it.get("error"), std=std, problems=res.get("problems"), elapsed=res.get("elapsed"),
                        attempts=res.get("attempts"), **sen_writeback(std))
        return it

    @app.patch("/api/lt/tasks/{tid}")
    async def lt_edit(tid: int, payload: dict = Body(...)):
        """修改任务的名称 / 参数（数据集、任务类型不能改）。在跑的先停止再改；排队的、停了的、跑完的都能改，改完点「继续」按新参数接着跑
        （本任务已经标过的照样跳过，不重复调模型）。"""
        row = must(tid)
        j = live.get(tid)
        if (j and j.status in LIVE) or row["status"] == "running":
            raise HTTPException(409, "任务在跑，先停止再改")
        upd = {}
        if "params" in payload:
            try:
                _, p = lt.normalize(row["dataset"], row["action"], payload.get("params") or {}, svc.prefs.get("cs_data_dir") or "")
            except Exception as e:  # noqa: BLE001
                raise err(e) from e
            if row["action"] == "generate" and row["dataset"] == "cs" and p.get("mode") != (row.get("params") or {}).get("mode"):
                raise HTTPException(400, "客服会话的生成方式（改写 / 扩展）不能改：断点水印、已生成的样本是按方式分开记的，换方式请新建任务")
            upd["params"] = p
        if "name" in payload:
            upd["name"] = str(payload.get("name") or "").strip()[:200] or lt.default_name(row["dataset"], row["action"], upd.get("params") or row.get("params") or {})
        if upd:
            old = row.get("params") or {}
            diff = [f"{k}: {old.get(k)!r} → {v!r}" for k, v in (upd.get("params") or {}).items() if old.get(k) != v]
            if diff:  # 记一笔改了什么（日志里能看到）
                line = f"{time.strftime('%H:%M:%S')} 修改了任务参数：{'；'.join(diff)}"
                if j:  # 服务里还有这个任务上次跑的日志（详情页显示的是它）：也记一笔
                    j.log.append(line)
                upd["log"] = (list(j.log) if j else list(row.get("log") or []) + [line])[-300:]
            await asyncio.to_thread(store.update, tid, **upd)
        return counts([merge(store.get(tid))])[0]

    @app.post("/api/lt/tasks/{tid}/start")
    async def lt_start(tid: int):
        """开始 / 继续：按同样的参数排队再跑（有断点水印，已完成的不会重复调用模型；生成任务接着生成到目标条数）。"""
        row = must(tid)
        j = live.get(tid)
        if (j and j.status in LIVE) or row["status"] in ("queued", "running"):
            raise HTTPException(409, "这个任务已经在排队或在跑")
        upd = dict(status="queued", error=None)
        refill = False
        if row["status"] == "done" and lt.target_of(row["dataset"], row["action"], row.get("params")):
            c = (counts([dict(row)])[0].get("table") or {})
            refill = bool(c.get("pending"))  # 跑完后审核删了一些：接着补满到目标条数（不是从头再标一批）
        if row["status"] in ("cancelled", "interrupted", "failed") or refill:  # 继续：记下从哪接着跑（已标的条数接着算）
            upd["stats"] = dict(row.get("stats") or {}, resume_from="refill" if refill else row["status"])
        await asyncio.to_thread(store.update, tid, **upd)
        kick()
        return counts([merge(store.get(tid))])[0]

    @app.post("/api/lt/tasks/{tid}/stop")
    async def lt_stop(tid: int):
        """停止：在跑的停下来；排队的移出队列。"""
        j = live.get(tid)
        if j and j.status in LIVE:
            j.cancel = True
            j.write("已请求停止：正在处理的几条返回后停止，没开始的不再请求")
            return dict(ok=True)
        row = must(tid)
        if row["status"] == "queued":
            await asyncio.to_thread(store.update, tid, status="cancelled", finished_at=_now())
            return dict(ok=True, message="已移出队列")
        return dict(ok=False, message="这个任务没有在跑")

    @app.delete("/api/lt/tasks/{tid}")
    def lt_delete(tid: int):
        j = live.get(tid)
        if j and j.status in LIVE:
            raise HTTPException(409, "任务在跑，先停止")
        live.pop(tid, None)
        return dict(deleted=store.delete([tid]))

    @app.post("/api/lt/tasks/clear")
    def lt_clear_runs(payload: dict = Body(...)):
        """清理运行记录：删这个数据集所有不在跑的任务记录（连同内存里的处理明细、日志）。标注结果不动。"""
        ds = payload.get("ds") or ""
        if ds not in lt.DATASETS:
            raise HTTPException(400, "没选数据集")
        ids = [i for i in store.finished_ids(ds) if not (live.get(i) and live[i].status in LIVE) and (store.get(i) or {}).get("status") != "queued"]
        for i in ids:
            live.pop(i, None)
        return dict(deleted=store.delete(ids))

    # ---------------- 标注结果（CS / GE / NAR：思维链表；IMG 用 /api/label/*）
    def cot_ds(ds):
        if ds not in lt.COT_DATASET:
            raise HTTPException(400, f"{ds} 的标注结果不在思维链表里")
        return lt.COT_DATASET[ds]

    @app.get("/api/lt/results/summary")
    def lt_results_summary(ds: str):
        from workbench.repositories import cot_store
        from workbench.services.fix import data_clean
        if ds == "sen":
            from workbench.services.labeling import sen_label
            try:
                s = cot_store.stats(cot_ds(ds))
                s["flags"] = sen_label.flag_stats()
            except Exception as e:  # noqa: BLE001
                raise err(e) from e
            return s
        try:
            s = cot_store.stats(cot_ds(ds))
            sets = lt.clean_sets(ds)
            gen_all, gen_review = data_clean.count(sets, "all"), data_clean.count(sets, "review")
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        num = lambda d: sum(v for v in d.values() if isinstance(v, int))  # noqa: E731
        return dict(s, samples=num(gen_all), samples_review=num(gen_review), by_set=gen_all,
                    no_cot=max(0, num(gen_all) - s["total"]))

    @app.get("/api/lt/results")
    def lt_results(ds: str, review: str = "", run_id: str = "", q: str = "", discard: str = "", offset: int = 0, limit: int = 50):
        from workbench.repositories import cot_store
        try:
            r = cot_store.page(cot_ds(ds), dict(review=review, run_id=run_id, q=q.strip(), discard=discard if ds == "sen" else ""), offset, min(limit, 200))
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        r["items"] = [lt.result_light(ds, x) for x in r["items"]]
        return r

    @app.get("/api/lt/result")
    def lt_result(ds: str, id: str):  # noqa: A002
        """一条标注结果：标准 JSON（感知 + 五步推理 + 结果 + 质检）+ 对应的生成样本。"""
        from workbench.repositories import cot_store
        from workbench.services.synth import td_view
        std = cot_store.load(cot_ds(ds), [id]).get(id)
        if not std:
            raise HTTPException(404, f"没有 {id} 的标注结果（可能已被清理）")
        try:
            rec = td_view.get_record({"cs": "cs", "ge": "eval", "nar": "narr"}[ds], id, None) if ds != "sen" else None
        except Exception:  # noqa: BLE001
            rec = None
        return dict(std=std, record=rec, sft=cot_gen.export_line(std, "sft_jsonl"), **(sen_writeback(std) if ds == "sen" else {}))

    @app.get("/api/lt/export")
    def lt_export(ds: str, fmt: str = "std_jsonl", review: str = "", run_id: str = "", q: str = "", discard: str = ""):
        from workbench.repositories import cot_store
        if fmt not in cot_gen.EXPORT_FORMATS:
            raise HTTPException(400, f"不支持的格式 {fmt}")
        dataset = cot_ds(ds)

        def gen():
            buf = []
            for std in cot_store.iter_std(dataset, dict(review=review, run_id=run_id, q=q.strip(), discard=discard if ds == "sen" else "")):
                line = cot_gen.export_line(std, fmt)
                if line:
                    buf.append(line)
                if len(buf) >= 200:
                    yield "".join(buf)
                    buf = []
            if buf:
                yield "".join(buf)
        name = f"{ds}_label_{fmt.replace('_jsonl', '')}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
        return StreamingResponse(gen(), media_type="application/json; charset=utf-8", headers={"Content-Disposition": f"attachment; filename={name}"})

    @app.post("/api/lt/results/delete")
    async def lt_results_delete(payload: dict = Body(...)):
        """标注结果多选删除：IMG 删四张表；CS / GE / NAR 删生成的样本 + 思维链；SEN 评论表 AI 结果列置空、flag 回 0（人工复核过的不动）。
        都从断点水印里去掉，下次会重新标。删的是正在跑的任务的结果时：任务按标注表里的条数标，少了就接着补满目标条数。"""
        ds = payload.get("ds") or ""
        ids = [str(x) for x in (payload.get("ids") or []) if x][:5000]
        if ds not in lt.DATASETS or not lt.DATASETS[ds]["ready"]:
            raise HTTPException(400, "这个数据集不能删")
        if not ids:
            raise HTTPException(400, "没选要删的")
        try:
            gone = None
            if ds == "img":
                from workbench.services.labeling import img_label
                n, runs, gone = await asyncio.to_thread(img_label.delete_ids, ids, bool(payload.get("with_source")), svc.prefs.get("reviewer") or "web")
            elif ds == "sen":
                from workbench.services.labeling import sen_label
                n, runs = await asyncio.to_thread(sen_label.delete_ids, ids)
            else:
                from workbench.services.fix import data_clean
                n, runs = await asyncio.to_thread(data_clean.delete_records, {"cs": "cs", "ge": "eval", "nar": "narr"}[ds], ids, lambda *_: None)
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        refill = []
        for tid, j in live.items():  # 正在跑的任务：删了它自己的结果 → 多标同样条数补满
            if j.status not in LIVE or j.params["dataset"] != ds:
                continue
            mine = sum(runs.get(r, 0) for r in lt.run_list(j.stats))
            if not mine:
                continue
            row = await asyncio.to_thread(store.get, tid) or {}
            if not lt.target_of(ds, j.params["action"], row.get("params")):
                continue  # 补写任务、不限条数的任务没有目标条数，不用补
            j.write(f"标注结果里删了本任务的 {mine} 条：标注表里少了，接着标补满")
            refill.append(dict(task=tid, n=mine))
        msg = f"已删 {n} 条" + ("".join(f"，任务 #{x['task']} 会接着补标 {x['n']} 条" for x in refill) if refill else "")
        msg += (f"；源图片删了 {gone['deleted']} 张（图片表 + 交付表 {gone.get('ods_deleted', 0)} 行），之后重采也不会写回" if gone
                else "；删掉的已从断点水印去掉，下次会重新标")
        return dict(deleted=n, refill=refill, source=gone, message=msg)

    # ---------------- 清理标注结果
    # ---------------- 原始语料阅览（只读）
    @app.get("/api/lt/corpus/sources")
    def lt_corpus_sources(ds: str = "cs"):
        """这个数据集用到的原始语料：表、是否已入库、估算行数、可筛选的列。"""
        from workbench.services.labeling import corpus
        try:
            return dict(sources=corpus.sources(ds))
        except Exception as e:  # noqa: BLE001  连不上库
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e

    @app.get("/api/lt/corpus/list")
    def lt_corpus_list(request: Request, src: str, q: str = "", scenic: str = "", city: str = "", offset: int = 0, limit: int = 50):
        """分页列出（长文本截断）；枚举列筛选用 f_<列名>=值。"""
        from workbench.services.labeling import corpus
        enum = {k[2:]: v for k, v in request.query_params.items() if k.startswith("f_")}
        try:
            return corpus.list_page(src, dict(q=q, scenic=scenic, city=city, enum=enum), offset, limit)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/lt/corpus/item")
    def lt_corpus_item(src: str, id: str):  # noqa: A002
        """一条的全文：字段 + 对话逐轮 / 讲解事实和出处 / 配图 / 问答段落 / 评论写回结果。"""
        from workbench.services.labeling import corpus
        try:
            x = corpus.get_item(src, id)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(400, str(e)) from e
        if not x:
            raise HTTPException(404, f"没有这条：{id}")
        return x

    @app.get("/api/lt/clear/count")
    def lt_clear_count(ds: str, scope: str = "all", methods: str = "", scenic: str = "", channel: str = "", date_from: str = "", date_to: str = ""):
        from workbench.services.fix import data_clean
        if ds == "sen":
            from workbench.services.labeling import sen_label
            a = sen_label.args(dict(scope="review" if scope == "review" else "redo", scenic=scenic, channel=channel, date_from=date_from, date_to=date_to))
            return dict(count=sen_label.clear_count(a))  # 只算工作台标过的：客户自己的 AI 标的 4 / 6 不动
        if ds == "img":
            from workbench.services.labeling import img_label
            s = img_label.summary()
            return dict(count={"review": s.get("review"), "legacy": s.get("legacy_n")}.get(scope, s.get("total")))
        sets = lt.clean_sets(ds, [m for m in methods.split(",") if m])
        if not sets:
            raise HTTPException(400, "没选要清理的数据")
        c = data_clean.count(sets, "review" if scope == "review" else "all")
        return dict(count=sum(v for v in c.values() if isinstance(v, int)), by_set=c)

    @app.post("/api/lt/clear")
    async def lt_clear(payload: dict = Body(...)):
        """清理标注结果。CS / GE / NAR：删生成的样本和它们的思维链，并清断点水印（清掉的下次重新生成）；
        scope=review 只清样本或思维链需复核的。IMG：review / legacy / all，同原来的清理。"""
        ds, scope = payload.get("ds") or "", payload.get("scope") or "all"
        if ds not in lt.DATASETS or not lt.DATASETS[ds]["ready"]:
            raise HTTPException(400, "这个数据集不能清理")
        if busy(ds):
            raise HTTPException(409, f"{lt.DATASETS[ds]['name']} 有任务在跑，先停止")
        if ds == "img":
            from workbench.services.labeling import img_label
            scope = scope if scope in ("review", "legacy") else "all"
            return dict(deleted=await asyncio.to_thread(img_label.clear, scope), scope=scope, log=[])
        if ds == "sen":  # 评论表 AI 结果列置空、flag 回 0，删对应思维链；人工复核过的不动
            from workbench.services.labeling import sen_label
            f = {k: payload.get(k) or "" for k in ("scenic", "channel", "date_from", "date_to")}
            a = sen_label.args(dict(f, scope="review" if scope == "review" else "redo"))
            try:
                n = await asyncio.to_thread(sen_label.clear, a)
            except Exception as e:  # noqa: BLE001
                raise err(e) from e
            return dict(deleted=n, scope=scope, log=[f"评论表 {n} 行的 AI 标注已清空（label_review_flag 回 0），思维链表同步删除"])
        from workbench.services.fix import data_clean
        sets = lt.clean_sets(ds, payload.get("methods") or None)
        if not sets:
            raise HTTPException(400, "没选要清理的数据")
        logs = []
        try:
            res = await asyncio.to_thread(data_clean.clear, sets, "review" if scope == "review" else "all", logs.append)
        except Exception as e:  # noqa: BLE001
            raise err(e) from e
        return dict(deleted=sum(v for v in res.values() if isinstance(v, int)), by_set=res, scope=scope, log=logs[-20:])
