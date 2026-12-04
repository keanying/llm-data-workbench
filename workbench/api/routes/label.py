"""接口层 · AI 标注：参数、预估、启动 / 停止、进度、标注结果列表与详情、汇总、导出、清理。"""
import asyncio
import collections
import time
from pathlib import Path
from types import SimpleNamespace
from fastapi import Body, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from workbench.core import llm
from workbench.config import settings
from workbench.services.labeling import field_guide, img_label

from workbench.api.service import Job


def register(app, svc):
    # ---------------- AI 标注（services/labeling/img_label.py）：大模型按标注规则打标签，输出带推理链的训练数据；结果分四张表存 MySQL
    LABEL_DEFAULTS = dict(task="img", file="", city="", scenic="", per_poi=5, variants=1, limit=20, workers=3, retry=1, seed=7, ai_model="")
    Q_DATA = settings.path("delivery_dir")  # 交付文件目录：config.yaml paths.delivery_dir

    def label_args(p):
        a = dict(LABEL_DEFAULTS)
        a.update({k: v for k, v in (p or {}).items() if k in LABEL_DEFAULTS and v is not None})
        for k in ("per_poi", "variants", "limit", "workers", "retry", "seed"):
            a[k] = int(a[k] or 0)
        a["workers"], a["variants"], a["retry"] = max(1, min(a["workers"], 64)), max(1, min(a["variants"], 10)), max(0, min(a["retry"], 3))
        if a["file"]:
            f = Path(a["file"])
            f = f if f.is_absolute() else (Q_DATA / f if (Q_DATA / f).exists() else settings.rel(f))
            if not f.exists():
                raise HTTPException(400, f"找不到图片文件 {a['file']}")
            a["file"] = str(f)
        return SimpleNamespace(**a, dry_run=False)

    def label_current():
        return next((j for j in sorted(svc.jobs.values(), key=lambda j: -j.id) if j.type == "ai_label" and j.status in ("queued", "running")), None)

    def label_light(it):
        rec, img = it.get("record") or {}, it["img"]
        lb, q = rec.get("label") or {}, rec.get("quality") or {}
        return dict(n=it["n"], time=it["time"], kind=it["kind"], id=rec.get("label_task_id"), scenic_name=img.get("scenic_name"), poi_name=img.get("poi_name"),
                    image_url=img.get("image_url"), result=lb.get("result"), result_type=lb.get("result_type"), consistent=lb.get("is_consistent"),
                    needs_review=bool(q.get("needs_review")), flags=q.get("check_flags") or [], error=it.get("error"),
                    elapsed=(rec.get("source") or {}).get("elapsed_s"), calls=len((it.get("exchange") or {}).get("calls") or []))

    # ---------------- 字段手册（services/labeling/field_guide.py）：七个数据集的标准 JSON 样例、字段解释、字段之间的引用连线
    @app.get("/api/label/field-guide")
    def label_field_guide():
        return field_guide.build()

    @app.get("/api/label/field-guide.html")
    def label_field_guide_html():
        """字段手册单页 HTML（离线可看），浏览器直接下载。"""
        from urllib.parse import quote
        from fastapi.responses import Response
        from workbench.services.labeling import field_guide_html
        return Response(field_guide_html.render(), media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote('字段手册.html')}"})

    @app.get("/api/label/field-guide/img/{name}")
    def label_field_guide_img(name: str):
        f = field_guide.image_file(name)
        if not f:
            raise HTTPException(404, "没有这张样例图")
        return FileResponse(f)

    @app.get("/api/label/params")
    def label_params():
        files = sorted(p.name for p in Q_DATA.glob("*") if p.suffix.lower() in (".zip", ".csv") and "图片" in p.name) if Q_DATA.exists() else []
        cfg = llm.config(svc.prefs)
        return dict(params=svc.prefs.get("label_params") or {}, files=files, default_model=llm.vision_model(cfg), has_key=bool(cfg.get("ai_api_key")),
                    running=(lambda j: j and j.brief())(label_current()), formats=img_label.EXPORT_FMTS,
                    tables=dict(task=img_label.TASK_TABLE, candidate=img_label.CAND_TABLE, feature=img_label.FEATURE_TABLE, step=img_label.STEP_TABLE))

    @app.post("/api/label/preview")
    async def label_preview(payload: dict = Body(default={})):
        """不调模型：按条件有多少张图、计划标多少条、已标多少条。"""
        a = label_args(payload)
        logs = []
        try:
            res = await asyncio.to_thread(img_label.preview, a, logs.append)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e
        svc.prefs["label_params"] = {k: getattr(a, k) for k in LABEL_DEFAULTS if k != "file"} | {"file": payload.get("file") or ""}
        svc.prefs.save()
        return dict(res, log=logs)

    @app.post("/api/label/start")
    async def label_start(payload: dict = Body(default={})):
        if label_current():
            raise HTTPException(409, "已经有 AI 标注任务在跑，先停止它")
        a = label_args(payload)
        cfg = llm.config(svc.prefs)
        # 看图要用支持图片输入的模型：页面上填的（只对这次任务生效）> config.yaml llm.vision_model > 设置页的模型
        cfg["ai_model"] = (a.ai_model or "").strip() or llm.vision_model(cfg)
        if not cfg.get("ai_api_key"):
            raise HTTPException(400, "没有 AI 的 API Key：先在「设置 → AI 判断」里填")
        svc.prefs["label_params"] = {k: getattr(a, k) for k in LABEL_DEFAULTS if k != "file"} | {"file": payload.get("file") or ""}
        svc.prefs.save()
        job = Job("ai_label", {k: v for k, v in vars(a).items()})
        job.items = collections.deque(maxlen=1000)
        job.stats = {}
        job.write(f"AI 标注 · 景点图像识别 · 开始：模型 {cfg['ai_model']}（需支持图片输入；非流式，不联网）")

        def on_item(it):
            it["n"] = job.items[-1]["n"] + 1 if job.items else 1
            it["time"] = time.strftime("%H:%M:%S")
            job.items.append(it)
            k = it["kind"]
            job.stats[k] = job.stats.get(k, 0) + 1
            rec = it.get("record") or {}
            if (rec.get("quality") or {}).get("needs_review"):
                job.stats["review"] = job.stats.get("review", 0) + 1
            rt = (rec.get("label") or {}).get("result_type")
            if rt:
                job.stats[rt] = job.stats.get(rt, 0) + 1
            c = (rec.get("label") or {}).get("is_consistent")
            if c is not None:
                job.stats["consistent" if c else "inconsistent"] = job.stats.get("consistent" if c else "inconsistent", 0) + 1

        def fn(progress):
            return img_label.run(a, cfg, log=job.write, should_stop=lambda: job.cancel, progress=progress, on_item=on_item)
        asyncio.get_running_loop().create_task(svc.launch(job, fn))
        return job.brief()

    @app.post("/api/label/stop")
    def label_stop(payload: dict = Body(default={})):
        j = svc.jobs.get(int((payload or {}).get("job_id") or 0)) or label_current()
        if not j or j.status not in ("queued", "running"):
            return dict(ok=False, message="当前没有在跑的 AI 标注任务")
        j.cancel = True
        j.write("已请求停止：正在标注的几条返回后停止")
        return dict(ok=True, job=j.brief())

    @app.get("/api/label/state")
    def label_state(job_id: int = 0, offset: int = 0, limit: int = 100):
        jobs = sorted([j for j in svc.jobs.values() if j.type == "ai_label"], key=lambda j: -j.id)
        j = svc.jobs.get(job_id) if job_id else (jobs[0] if jobs else None)
        if not j:
            return dict(job=None, history=[], items=[], total_items=0)
        items = list(getattr(j, "items", []) or [])[::-1]
        return dict(job=dict(j.brief(), stats=getattr(j, "stats", {}), log=list(j.log)[-200:]), history=[x.brief() for x in jobs[:20]],
                    items=[label_light(x) for x in items[offset:offset + limit]], total_items=len(items))

    @app.get("/api/label/run_item/{job_id}/{n}")
    def label_run_item(job_id: int, n: int):
        """处理记录里一条的完整过程：候选 → 每次发给模型的提示词和原始返回 → 结果（或失败原因）。"""
        j = svc.jobs.get(job_id)
        it = next((x for x in getattr(j, "items", []) or [] if x["n"] == n), None) if j else None
        if not it:
            raise HTTPException(404, "没有这条（只保留最近 1000 条）")
        return dict(kind=it["kind"], error=it.get("error"), img=it["img"], record=it.get("record"), exchange=it.get("exchange"))

    def label_f(**kw):
        return {k: v for k, v in kw.items() if v not in (None, "")}

    @app.get("/api/label/summary")
    def label_summary():
        try:
            return img_label.summary()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e

    @app.get("/api/label/list")
    def label_list(city: str = "", scenic: str = "", result: str = "", consistent: str = "", review: str = "", gen_date: str = "", sid: str = "",
                   offset: int = 0, limit: int = 50):
        try:
            return img_label.list_page(label_f(city=city, scenic=scenic, result=result, consistent=consistent, review=review, gen_date=gen_date, sid=sid),
                                      offset, min(limit, 200))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e

    @app.get("/api/label/item")
    def label_item(id: str):  # noqa: A002
        """一条的完整结构（四张表拼好）+ 四张表各自的原始行 + 微调样本 + 模型原始输出。"""
        it = img_label.get_item(id)
        if not it:
            raise HTTPException(404, f"MySQL 里没有 {id}（可能已被清理）")
        return it

    @app.get("/api/label/export/count")
    def label_export_count(city: str = "", scenic: str = "", result: str = "", consistent: str = "", review: str = "", gen_date: str = "", sid: str = ""):
        return img_label.export_count(label_f(city=city, scenic=scenic, result=result, consistent=consistent, review=review, gen_date=gen_date, sid=sid))

    @app.get("/api/label/export")
    def label_export(fmt: str = "full_jsonl", city: str = "", scenic: str = "", result: str = "", consistent: str = "", review: str = "", gen_date: str = "",
                     sid: str = "", limit: int = 0):
        if fmt not in img_label.EXPORT_FMTS:
            raise HTTPException(400, f"不支持的格式 {fmt}")
        f = label_f(city=city, scenic=scenic, result=result, consistent=consistent, review=review, gen_date=gen_date, sid=sid, limit=limit)
        ext = "csv" if fmt.startswith("csv_") else "json" if fmt == "full_json" else "jsonl"
        tag = {"csv_task": "task", "csv_candidate": "candidate", "csv_feature": "feature", "csv_step": "step"}.get(fmt, fmt.replace("_jsonl", "").replace("_json", ""))
        name = f"img_label_{tag}_{time.strftime('%Y%m%d_%H%M%S')}.{ext}"
        mt = "text/csv; charset=utf-8" if ext == "csv" else "application/json; charset=utf-8"
        return StreamingResponse(img_label.export_iter(f, fmt), media_type=mt, headers={"Content-Disposition": f"attachment; filename={name}"})

    @app.post("/api/label/clear")
    def label_clear(payload: dict = Body(...)):
        if label_current():
            raise HTTPException(409, "有 AI 标注任务在跑，先停止")
        scope = (payload or {}).get("scope")
        scope = scope if scope in ("review", "legacy") else "all"
        return dict(deleted=img_label.clear(scope), scope=scope)
