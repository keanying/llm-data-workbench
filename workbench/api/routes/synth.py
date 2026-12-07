"""接口层 · 训练数据生成：客服对话改写 / 扩展、讲解内容评价 / 个性化讲解的参数、预估、启动、进度、导出、清理；数据查看（td）。"""
import asyncio
import collections
import json
import time
from types import SimpleNamespace
from fastapi import Body, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from workbench.core import llm
from workbench.services.labeling import cot_gen
from workbench.services.synth import cs_expand
from workbench.services.synth import cs_synth
from workbench.services.synth import guide_synth
from workbench.services.synth import td_view
from workbench.repositories import watermark

from workbench.api.service import Job


def register(app, svc):
    # ---------------- 智能客服对话数据（大模型改写，单独运行，不占核对 / 采集的任务队列）
    # mode：rewrite = 改写真实对话（cs_synth）；expand = 按景区真实数据扩展（cs_expand：事实取自景区表，问法参考真实对话）
    CS_DEFAULTS = dict(mode="rewrite", data_dir="", data_type="真实", split="train", city="", intent="", scenic="", scenic_city="", limit=20, variants=1,
                       workers=3, allow_unmapped=False, no_db=False, mysql=True, out="", seed=7, topics="", grade="", only_approved=False, kb="",
                       ai_model="", ai_web_search=None,  # 这两个只对本次生成生效，空 = 用设置页的
                       cot=True,  # 附带多模态思维链：每条生成后再调一次模型写感知 + 五步推理（ai-label/2.0）
                       files=False)  # 工作台只写 MySQL（不写 dialogs / mapping / *_extract 文件），进度另存小文件

    def cs_args(p):
        a = dict(CS_DEFAULTS)
        a.update({k: v for k, v in (p or {}).items() if k in CS_DEFAULTS and v is not None})
        a["data_dir"] = a["data_dir"] or svc.prefs.get("cs_data_dir") or (str(cs_synth.DATA_DIR) if cs_synth.DATA_DIR.exists() else "")
        if not a["data_dir"]:
            raise HTTPException(400, "先填原始数据目录（解压后包含 dwd.dwd_cus_service_dialogue_df.csv 的目录）")
        for k in ("limit", "variants", "workers", "seed"):
            a[k] = int(a[k] or 0)
        a["workers"] = max(1, min(a["workers"], 128))
        a["mysql"] = True if not a.get("files") else a.get("mysql", True)  # 工作台默认只写 MySQL
        return SimpleNamespace(**a)

    def cs_mod(a):  # rewrite 改写客服对话 / expand 扩展客服对话 / guide_eval 讲解内容评价 / guide_narr 个性化讲解
        return guide_synth if a.mode in ("guide_eval", "guide_narr") else cs_expand if a.mode == "expand" else cs_synth

    CS_MODES = ("rewrite", "expand", "guide_eval", "guide_narr")

    def job_mode(j):
        return (j.params or {}).get("mode") or ("load" if j.type == "cs_load" else "rewrite")

    def cs_current(mode=None):
        """在跑的生成任务；给了 mode 只看这种（不同生成方式各是各的任务，可以同时跑）。"""
        return next((j for j in sorted(svc.jobs.values(), key=lambda j: -j.id) if j.type in ("cs_synth", "cs_load")
                     and j.status in ("queued", "running") and (mode is None or job_mode(j) == mode)), None)

    def save_mode_params(a):
        """每种生成方式的参数单独存（数据库里的设置），下次打开页面按方式恢复。"""
        keep = {k: getattr(a, k) for k in CS_DEFAULTS if k not in ("data_dir", "out", "mode", "files", "mysql")}
        allp = dict(svc.prefs.get("cs_params") or {})
        allp[a.mode] = keep
        svc.prefs["cs_params"] = allp
        svc.prefs.save()

    @app.get("/api/watermark")
    def watermark_summary():
        """断点水印：每个数据集已完成 / 跳过的生成单元数、其中需复核、最近一次任务（停了再开始会从这里接着跑）。"""
        try:
            out = watermark.summary()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e
        try:  # IMG 早先的结果可能没记水印：按结果表 ∪ 水印表算，和断点续跑跳过的数一致
            from workbench.services.labeling import img_label
            x = out.get("img_label")
            if x is not None:
                x["done"] = max(x["done"], img_label.done_count() - x.get("skipped", 0))
        except Exception:  # noqa: BLE001
            pass
        return out

    @app.get("/api/cs/params")
    def cs_params():
        return dict(params=svc.prefs.get("cs_params") or {}, data_dir=svc.prefs.get("cs_data_dir") or "",
                    running={m: (lambda j: j and j.brief())(cs_current(m)) for m in CS_MODES})


    @app.post("/api/cs/preview")
    async def cs_preview(payload: dict = Body(default={})):
        """不调用模型：按条件能用多少原始对话、分别对到我们哪些景区。"""
        a = cs_args(payload)
        logs = []
        try:
            res = await asyncio.to_thread(cs_mod(a).preview, a, logs.append)
        except (FileNotFoundError, RuntimeError) as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:  # noqa: BLE001  其他错误也给页面一个看得懂的原因，不要 500
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e
        if payload.get("data_dir"):
            svc.prefs["cs_data_dir"] = payload["data_dir"]
            svc.prefs.save()
        save_mode_params(a)
        return dict(res, log=logs)

    @app.post("/api/cs/capacity")
    async def cs_capacity(payload: dict = Body(default={})):
        """可生成总量（不调模型）：改写真实对话 + 按景区真实数据扩展，各自的单元数 × 版数，以及 MySQL 里已生成的。"""
        rv = max(1, min(int(payload.get("rewrite_variants") or 10), 10))
        ev = max(1, min(int(payload.get("expand_variants") or 7), 20))
        gv = max(1, min(int(payload.get("guide_variants") or 5), 50))
        tv = {"eval": max(1, min(int(payload.get("eval_variants") or gv), 50)), "narr": max(1, min(int(payload.get("narr_variants") or gv), 50))}
        logs = []

        def calc():
            ra = cs_args(dict(payload, mode="rewrite", data_type="真实", split="train", city="", intent="", scenic="", scenic_city="", variants=rv))
            rw = cs_synth.preview(ra, logs.append)
            ea = cs_args(dict(payload, mode="expand", topics="", scenic="", scenic_city="", grade="", only_approved=False, variants=ev, limit=0))
            ex = cs_expand.preview(ea, logs.append)
            ga = cs_args(dict(payload, mode="guide_eval", scenic="", scenic_city="", grade="", only_approved=False, kb="", variants=gv, limit=0))
            gd = guide_synth.preview(ga, logs.append)
            done = {}
            for t in ("eval", "narr"):
                try:
                    done["guide_" + t] = guide_synth.export_count(t, {})["rows"]
                    done["guide_" + t + "_ok"] = guide_synth.export_count(t, dict(review="ok"))["rows"]
                except Exception:  # noqa: BLE001
                    pass
            try:
                for m in ("llm_rewrite", "llm_expand"):
                    done[m] = cs_synth.export_count(dict(method=m))["sessions"]
                    done[m + "_ok"] = cs_synth.export_count(dict(method=m, review="ok"))["sessions"]
            except Exception as e:  # noqa: BLE001  没建表也能看总量
                done["error"] = str(e)
            return rw, ex, gd, done
        try:
            rw, ex, gd, done = await asyncio.to_thread(calc)
        except (FileNotFoundError, RuntimeError) as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e
        rewrite = dict(units=rw["usable"], scenics=rw["scenics"], variants=rv, total=rw["usable"] * rv, source_total=rw["source_total"],
                       generated=done.get("llm_rewrite"), generated_ok=done.get("llm_rewrite_ok"))
        expand = dict(units=ex["pairs"], scenics=ex["scenics"], variants=ev, total=ex["total"], by_topic=ex["by_topic"], sources=ex.get("sources"),
                      generated=done.get("llm_expand"), generated_ok=done.get("llm_expand_ok"))
        guide = {t: dict(units=gd["units"], scenics=gd["scenics"], variants=tv[t], total=gd["units"] * tv[t], by_kb=gd["by_kb"],
                         generated=done.get("guide_" + t), generated_ok=done.get("guide_" + t + "_ok")) for t in ("eval", "narr")}
        return dict(rewrite=rewrite, expand=expand, guide_eval=guide["eval"], guide_narr=guide["narr"],
                    total=rewrite["total"] + expand["total"], guide_total=guide["eval"]["total"] + guide["narr"]["total"],
                    mysql_error=done.get("error"), log=logs[-20:])

    @app.post("/api/cs/start")
    async def cs_start(payload: dict = Body(default={})):
        mode = (payload or {}).get("mode") or "rewrite"
        if cs_current(mode):
            raise HTTPException(409, "这种生成方式已经有任务在跑，先停止它（其他生成方式可以同时跑）")
        if cs_current("load"):
            raise HTTPException(409, "正在把批次写入 MySQL，等它完成")
        a = cs_args(payload)
        cfg = llm.config(svc.prefs)
        if (a.ai_model or "").strip():  # 页面上单独指定的模型 / 联网搜索，只对这次任务生效，不改设置页
            cfg["ai_model"] = a.ai_model.strip()
        if a.ai_web_search is not None:
            cfg["ai_web_search"] = bool(a.ai_web_search)
        if not cfg.get("ai_api_key"):
            raise HTTPException(400, "没有 AI 的 API Key：先在「设置 → AI 判断」里填")
        svc.prefs["cs_data_dir"] = a.data_dir
        save_mode_params(a)
        svc.prefs.save()
        job = Job("cs_synth", {k: v for k, v in vars(a).items()})
        job.items = collections.deque(maxlen=1000)
        job.stats = {}
        job.write({"expand": "按景区真实数据扩展", "guide_eval": "讲解内容评价", "guide_narr": "个性化讲解"}.get(a.mode, "改写真实对话") + f" · 开始：联网搜索{'开' if cfg.get('ai_web_search') else '关'} · 模型 {cfg['ai_model']}（非流式，深度思考{'开' if cfg.get('ai_thinking') else '关'}）{'，写入 MySQL' if a.mysql else ''}")

        def on_item(it):
            it["n"] = len(job.items) + 1 if not job.items else job.items[-1]["n"] + 1
            it["time"] = time.strftime("%H:%M:%S")
            job.items.append(it)
            k = it["kind"]
            job.stats[k] = job.stats.get(k, 0) + 1
            if k == "ok" and it["record"]["source"].get("needs_review"):
                job.stats["review"] = job.stats.get("review", 0) + 1

        def fn(progress):
            st = cs_mod(a).run(a, cfg, log=job.write, should_stop=lambda: job.cancel, progress=progress, on_item=on_item)
            job.stats.update(out=st.get("out"), cancelled=st.get("cancelled") or 0)
            return st
        asyncio.get_running_loop().create_task(svc.launch(job, fn))
        return job.brief()

    @app.post("/api/cs/stop")
    def cs_stop(payload: dict = Body(default={})):
        j = svc.jobs.get(int((payload or {}).get("job_id") or 0)) or cs_current((payload or {}).get("mode"))
        if j and j.status not in ("queued", "running"):
            j = None
        if not j:
            return dict(ok=False, message="当前没有在跑的任务")
        j.cancel = True
        j.write("已请求停止：正在请求的几条返回后停止，没开始的不再请求")
        return dict(ok=True, job=j.brief())

    def cs_light(it):
        rec, src = it.get("record") or {}, it["source"]
        return dict(n=it["n"], time=it["time"], kind=it["kind"], variant=it["variant"], error=it.get("error"),
                    session_id=rec.get("session_id") or rec.get("eval_task_id") or rec.get("request_id"),
                    scenic_id=rec.get("scenic_id") or src.get("scenic_id"), scenic_name=rec.get("scenic_name") or src.get("scenic_name") or src.get("attraction_name"),
                    source_id=src["dialogue_id"], summary=(f"{rec['eval_result']['verdict']}" + (f" · {rec['eval_result']['scores']['总分']} 分" if rec['eval_result'].get('scores') else "") if rec.get("eval_result")
                                                          else f"{rec['visitor_profile']['出游客群名称']} · {rec['reference_narration']['char_count']} 字" if rec.get("reference_narration") else None),
                    attraction_name=src.get("attraction_name"), intent=src.get("intent"), turns=len(rec.get("turns") or []),
                    needs_review=bool((rec.get("source") or {}).get("needs_review")), flags=(rec.get("source") or {}).get("check_flags") or [],
                    elapsed=(it.get("exchange") or {}).get("elapsed"))

    @app.get("/api/cs/state")
    def cs_state(job_id: int = 0, mode: str = "", offset: int = 0, limit: int = 100):
        """某种生成方式（mode）的当前（或指定）任务：状态、进度、统计、最近处理的条目（新的在前）、日志；history 只列这种方式的任务。"""
        jobs = sorted([j for j in svc.jobs.values() if j.type in ("cs_synth", "cs_load") and (not mode or job_mode(j) in (mode, "load"))],
                      key=lambda j: -j.id)
        j = svc.jobs.get(job_id) if job_id else (jobs[0] if jobs else None)
        if not j:
            return dict(job=None, history=[], items=[], total_items=0)
        items = list(getattr(j, "items", []) or [])[::-1]
        return dict(job=dict(j.brief(), stats=getattr(j, "stats", {}), log=list(j.log)[-200:]), history=[x.brief() for x in jobs[:20]],
                    items=[cs_light(x) for x in items[offset:offset + limit]], total_items=len(items))

    @app.get("/api/cs/item/{job_id}/{n}")
    def cs_item(job_id: int, n: int):
        """一条的完整过程：原始对话 → 发给模型的提示词 → 模型原始返回 → 生成结果（或失败原因）。"""
        j = svc.jobs.get(job_id)
        it = next((x for x in getattr(j, "items", []) or [] if x["n"] == n), None) if j else None
        if not it:
            raise HTTPException(404, "没有这条（只保留最近 1000 条）")
        return it

    @app.get("/api/cs/fact_conflicts.csv")
    def cs_fact_conflicts(scenic_city: str = "", scenic: str = ""):
        """景区表自相矛盾字段清单（票价倒挂、地址与简介不一致），生成时这些字段不用；给数据负责人修正源表。"""
        import csv as _csv
        import io
        rows = cs_expand.conflict_report(SimpleNamespace(scenic=scenic, scenic_city=scenic_city, grade="", only_approved=False), log=lambda *_: None)
        buf = io.StringIO()
        w = _csv.DictWriter(buf, fieldnames=["scenic_id", "scenic_name", "city", "field", "field_name", "issue", "detail"])
        w.writeheader()
        w.writerows(rows)
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=scenic_fact_conflicts_{time.strftime('%Y%m%d')}.csv"})

    @app.get("/api/data/clear/count")
    def data_clear_count(datasets: str = "", scope: str = "all"):
        """一键清理前先数：每个数据集会删多少条（scope=all 全部 / review 只清需复核）。"""
        from workbench.services.fix import data_clean
        ds = [x for x in datasets.split(",") if x in data_clean.DATASETS] or list(data_clean.DATASETS)
        return dict(counts=data_clean.count(ds, "review" if scope == "review" else "all"),
                    names={k: v["name"] for k, v in data_clean.DATASETS.items()})

    @app.post("/api/data/clear")
    async def data_clear(payload: dict = Body(...)):
        """一键清理：删 MySQL 里生成的样本并清进度（全部：批次目录也删；只清需复核：从进度里去掉，下次重新生成）。"""
        from workbench.services.fix import data_clean
        ds = [x for x in payload.get("datasets") or [] if x in data_clean.DATASETS]
        if not ds:
            raise HTTPException(400, "没选要清理的数据集")
        busy = {"cs_rewrite": "rewrite", "cs_expand": "expand", "eval": "guide_eval", "narr": "guide_narr"}
        running = [data_clean.DATASETS[d]["name"] for d in ds if cs_current(busy[d])]
        if running or cs_current("load"):
            raise HTTPException(409, "有任务在跑，先停止：" + "、".join(running or ["批次写入 MySQL"]))
        logs = []
        res = await asyncio.to_thread(data_clean.clear, ds, "review" if payload.get("scope") == "review" else "all", logs.append)
        # 页面上的处理记录、日志、任务历史也一起删（这些在内存里，不删的话清理后列表还在）
        modes = {busy[d] for d in ds}
        gone = [jid for jid, j in list(svc.jobs.items()) if j.type == "cs_synth" and job_mode(j) in modes and j.status not in ("queued", "running")]
        for jid in gone:
            svc.jobs.pop(jid, None)
        logs.append(f"已删除这些数据集的 {len(gone)} 个任务记录（处理记录 / 日志 / 任务历史）")
        return dict(deleted=res, jobs_removed=len(gone), log=logs[-20:])

    @app.get("/api/cs/batches")
    def cs_batches():
        return dict(items=cs_synth.batches(), session_table=cs_synth.SESSION_TABLE, turn_table=cs_synth.TURN_TABLE, formats=cs_synth.EXPORT_FORMATS,
                    data_dir_default=str(cs_synth.DATA_DIR) if cs_synth.DATA_DIR.exists() else "")

    def export_filters(q):
        return {k: q.get(k) or "" for k in ("method", "scenic", "city", "review", "date_from", "date_to", "gen_date", "sid", "limit")}

    @app.get("/api/gd/export/count")
    def gd_export_count(task: str = "eval", scenic: str = "", city: str = "", review: str = "", verdict: str = "", gen_date: str = "", sid: str = ""):
        try:
            return guide_synth.export_count("narr" if task == "narr" else "eval", dict(scenic=scenic, city=city, review=review, verdict=verdict,
                                                                                    gen_date=gen_date, sid=sid))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e

    @app.get("/api/gd/export")
    def gd_export(task: str = "eval", fmt: str = "jsonl", scenic: str = "", city: str = "", review: str = "", verdict: str = "", limit: int = 0,
                  gen_date: str = "", sid: str = ""):
        """讲解评价 / 个性化讲解样本：从 MySQL 流式导出（JSONL / JSON 数组 / CSV）。"""
        t = "narr" if task == "narr" else "eval"
        fmt = fmt if fmt in ("l1_jsonl", "prov_jsonl", "jsonl", "json", "csv", *cot_gen.EXPORT_FORMATS) else "l1_jsonl"
        f = dict(scenic=scenic, city=city, review=review, verdict=verdict, limit=limit, gen_date=gen_date, sid=sid)
        name = f"guide_{t}_{fmt.replace('_jsonl', '')}_{time.strftime('%Y%m%d_%H%M%S')}.{'jsonl' if fmt.endswith('jsonl') else fmt}"
        mt = "text/csv; charset=utf-8" if fmt == "csv" else "application/json; charset=utf-8"
        return StreamingResponse(guide_synth.export_iter(t, f, fmt), media_type=mt, headers={"Content-Disposition": f"attachment; filename={name}"})

    @app.get("/api/cs/export/count")
    def cs_export_count(method: str = "", scenic: str = "", city: str = "", review: str = "", date_from: str = "", date_to: str = "",
                        gen_date: str = "", sid: str = ""):
        """从 MySQL 两张表按条件数一下：多少会话、多少轮。"""
        try:
            return cs_synth.export_count(export_filters(locals()))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e

    @app.get("/api/cs/export")
    def cs_export(fmt: str = "l1_jsonl", method: str = "", scenic: str = "", city: str = "", review: str = "", date_from: str = "", date_to: str = "",
                  limit: int = 0, gen_date: str = "", sid: str = ""):
        """从 MySQL 两张表流式导出（会话 JSONL / JSON 数组 / 会话 CSV / 轮次 CSV），百万条也不占内存。"""
        if fmt not in cs_synth.EXPORT_FORMATS:
            raise HTTPException(400, f"不支持的格式 {fmt}")
        try:
            cs_synth.mysql_check()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, str(e)) from e
        f = export_filters(locals())
        ext = "jsonl" if fmt.endswith("jsonl") else {"json": "json"}.get(fmt, "csv")
        tag = {"llm_rewrite": "rewrite_", "llm_expand": "expand_"}.get(method, "") + {"ok": "ok_", "review": "review_"}.get(review, "")
        name = f"cs_mysql_{tag}{fmt}_{time.strftime('%Y%m%d_%H%M%S')}.{ext}"
        mt = "text/csv; charset=utf-8" if ext == "csv" else "application/json; charset=utf-8"
        return StreamingResponse(cs_synth.export_iter(f, fmt), media_type=mt, headers={"Content-Disposition": f"attachment; filename={name}"})

    # ---------------- 数据查看：直接从 MySQL 分页看已生成的样本（「处理记录」只在内存里，刷新 / 重启后看不到）
    @app.get("/api/td/summary")
    def td_summary():
        """每个数据集 MySQL 里有多少条、其中需复核多少（页签上的数字）。"""
        return td_view.summary()

    @app.get("/api/td/list")
    def td_list(ds: str = "cs", method: str = "", city: str = "", scenic: str = "", review: str = "", verdict: str = "", date_from: str = "",
                date_to: str = "", gen_date: str = "", sid: str = "", offset: int = 0, limit: int = 50):
        """按条件分页列出（新的在前），筛选条件和导出接口完全一样。"""
        f = dict(method=method, city=city, scenic=scenic, review=review, verdict=verdict, date_from=date_from, date_to=date_to, gen_date=gen_date, sid=sid)
        try:
            return td_view.list_page(ds if ds in td_view.DATASETS else "cs", f, offset, limit)
        except RuntimeError as e:  # 表没建好
            raise HTTPException(400, str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{type(e).__name__}: {e}") from e

    @app.get("/api/td/item")
    def td_item(ds: str = "cs", id: str = "", travel_date: str = ""):  # noqa: A002
        """一条样本的完整 JSON（和「完整 JSONL」导出的那一行一样）。"""
        try:
            rec = td_view.get_record(ds if ds in td_view.DATASETS else "cs", id, travel_date)
        except RuntimeError as e:
            raise HTTPException(400, str(e)) from e
        if not rec:
            raise HTTPException(404, f"MySQL 里没有 {id}（可能已被清理）")
        return rec

    @app.get("/api/cs/download")
    def cs_download(batch: str, file: str = "dialogs.jsonl", only: str = ""):
        """导出：dialogs.jsonl / dialogs.json（数组）/ mapping.csv / source_extract.jsonl / rejected.jsonl；only=review 只要需复核的，ok 只要不需复核的。"""
        try:
            d = cs_synth.batch_dir(batch)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        name = "dialogs.jsonl" if file in ("dialogs.json", "dialogs_l1.jsonl", "provenance.jsonl") else file
        if name not in cs_synth.BATCH_FILES or not (d / name).exists():
            raise HTTPException(404, f"这个批次没有 {file}")
        mt = "text/csv; charset=utf-8" if name.endswith(".csv") else "application/json; charset=utf-8"
        if file in ("dialogs_l1.jsonl", "provenance.jsonl"):  # 交付拆分：标注文件 L1 / 溯源 sidecar，从 dialogs.jsonl 现拆
            part = 0 if file == "dialogs_l1.jsonl" else 1

            def gen_split():
                with (d / name).open(encoding="utf-8") as fh:
                    for line in fh:
                        if line.strip():
                            yield json.dumps(cs_synth.split_delivery(json.loads(line))[part], ensure_ascii=False) + "\n"
            return StreamingResponse(gen_split(), media_type=mt, headers={"Content-Disposition": f"attachment; filename={batch}_{file}"})
        if name == "dialogs.jsonl" and (only or file == "dialogs.json"):
            want = None if not only else f'"needs_review": {"true" if only == "review" else "false"}'

            def gen():  # 一行一行读、一边筛一边发，大文件也不占内存
                first = True
                if file == "dialogs.json":
                    yield "[\n"
                with (d / name).open(encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line or (want and want not in line):
                            continue
                        if file == "dialogs.json":
                            yield ("" if first else ",\n") + line
                            first = False
                        else:
                            yield line + "\n"
                if file == "dialogs.json":
                    yield "\n]\n"
            fname = f"{batch}_{'review_' if only == 'review' else 'ok_' if only == 'ok' else ''}{file}"
            return StreamingResponse(gen(), media_type=mt, headers={"Content-Disposition": f"attachment; filename={fname}"})
        return FileResponse(d / name, media_type=mt, filename=f"{batch}_{name}")

    @app.post("/api/cs/load_mysql")
    async def cs_load_mysql(payload: dict = Body(...)):
        """把某个批次的 dialogs.jsonl 写进 MySQL 两张表（重复写会覆盖）。"""
        if cs_current():
            raise HTTPException(409, "已经有一个客服对话任务在跑")
        try:
            d = cs_synth.batch_dir(payload.get("batch") or "")
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        job = Job("cs_load", dict(batch=d.name))
        job.items, job.stats = collections.deque(maxlen=1), {}
        if d.name.startswith(("guide_eval_", "guide_narr_")):
            t = "eval" if d.name.startswith("guide_eval_") else "narr"
            job.write(f"写入 MySQL：{d.name}/dialogs.jsonl → {guide_synth.EVAL_TABLE if t == 'eval' else guide_synth.NARR_TABLE}")
            asyncio.get_running_loop().create_task(svc.launch(job, lambda progress: guide_synth.load_jsonl(
                t, d / "dialogs.jsonl", log=job.write, should_stop=lambda: job.cancel, progress=progress)))
            return job.brief()
        job.write(f"写入 MySQL：{d.name}/dialogs.jsonl → {cs_synth.SESSION_TABLE} / {cs_synth.TURN_TABLE}")
        asyncio.get_running_loop().create_task(svc.launch(job, lambda progress: cs_synth.load_jsonl(
            d / "dialogs.jsonl", log=job.write, should_stop=lambda: job.cancel, progress=progress)))
        return job.brief()
