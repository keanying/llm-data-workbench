"""接口层 · 设置：AI 配置与连通测试、调用日志、服务端浏览器、当前采集。"""
import asyncio
import time
from fastapi import Body
from workbench.core import llm
from workbench.services.poi import review



def register(app, svc):
    # ---------------- 设置（AI 配置 + 核对 / 采集开关）
    SETTING_KEYS = ["browser_restart_min", "collect_limit_streak", "collect_cooldown_min", "collect_daily_poi_cap", "reviewer", "throttle_ms", "auto_search", "auto_keep_similar", "auto_approve", "auto_approve_delay_ms", "idle_skip",
                    "idle_skip_sec", "search_more", "search_core_spots", "max_extra", "auto_address", "auto_collect", "collect_max_pages",
                    "collect_max_images", "collect_empty_pages", "face_auto", "face_label", "label_parallel", "lt_auto_fix"] + [k for k in llm.DEFAULTS if k != "ai_api_key"]

    @app.get("/api/settings")
    def get_settings():
        cfg = llm.config(svc.prefs)
        return dict(review.public_prefs(svc.prefs), label_parallel=svc.prefs.get("label_parallel") or 3, lt_auto_fix=svc.prefs.get("lt_auto_fix", True) is not False, ai_key_source=cfg["key_source"], ai_defaults=llm.DEFAULTS,
                    settings_storage=getattr(svc.prefs, "storage", "文件"))

    @app.post("/api/settings")
    def set_settings(payload: dict = Body(default={})):
        for k in SETTING_KEYS:
            if k in payload:
                svc.prefs[k] = payload[k]
        key = payload.get("ai_api_key")
        if key == "__clear__":
            svc.prefs["ai_api_key"] = ""
        elif isinstance(key, str) and key.strip() and "****" not in key:  # 打码的原样回传时不改
            svc.prefs["ai_api_key"] = key.strip()
        svc.prefs.save()
        return get_settings()

    @app.post("/api/ai/test")
    async def ai_test(payload: dict = Body(default={})):
        """用当前设置（或页面上还没保存的设置）发一个很短的请求，看能不能连通。"""
        prefs = dict(svc.prefs)
        prefs.update({k: v for k, v in payload.items() if k in llm.DEFAULTS and k != "ai_api_key"})
        if isinstance(payload.get("ai_api_key"), str) and payload["ai_api_key"].strip() and "****" not in payload["ai_api_key"]:
            prefs["ai_api_key"] = payload["ai_api_key"].strip()
        cfg = llm.config(prefs)
        limit = llm.budget(cfg)
        cfg["ai_deadline"] = time.time() + limit
        try:
            return await asyncio.wait_for(asyncio.to_thread(llm.ping, cfg), timeout=limit)
        except asyncio.TimeoutError:
            return dict(ok=False, error=f"超过 {limit:.0f} 秒没返回")
        except llm.AIError as e:
            return dict(ok=False, error=str(e), http_status=e.http_status, request_id=e.request_id, raw=(e.raw or "")[:500])
        except Exception as e:  # noqa: BLE001
            return dict(ok=False, error=f"{type(e).__name__}: {e}")

    @app.get("/api/ai/log")
    def ai_log(limit: int = 100):
        """最近的 AI 调用记录（成功 / 失败、原因、用时、request id），完整日志在 logs/ai_calls.jsonl。"""
        return dict(items=llm.recent_calls(min(max(limit, 1), 300)), file=str(llm.LOG_PATH))

    @app.get("/api/browser")
    def browser_info():
        """服务用的浏览器：类型、版本（UA）、用户目录、是否在运行、运行了多久、下次定时重建、已重建次数。"""
        info = svc.browser.info()
        mins = float(svc.prefs.get("browser_restart_min") or 0)
        info.update(restart_min=mins, restarting=svc.gate.restarting, in_use=svc.gate.active,
                    next_restart=(info["started_at"] + mins * 60) if (mins > 0 and info["started_at"]) else None, now=time.time())
        return info

    @app.post("/api/browser/restart")
    async def browser_restart():
        if svc.gate.restarting:
            return dict(ok=False, message="正在重建")
        asyncio.get_running_loop().create_task(svc.restart_browser("手动重启"))
        return dict(ok=True, message="已开始：等正在用浏览器的操作做完就重启")

    @app.get("/api/crawl")
    def crawl_state():
        """正在采集的 POI：来源、景区、POI、已翻页数、新增图片、连续无新图页数。"""
        return dict(active=svc.active_brief())

    @app.post("/api/crawl/skip")
    def crawl_skip(payload: dict = Body(default={})):
        """手动跳到下一个 POI。source = follow / job，不传则全部正在采集的都跳。"""
        src = payload.get("source")
        hit = [a for k, a in svc.active.items() if not src or k == src]
        for a in hit:
            a["crawler"].skip()
            line = f"手动跳过：{a['scenic_name']} / {a['poi_name']}（已翻 {a['pages']} 页）"
            if a["source"] == "follow":
                svc.flog(line)
            elif a.get("job_id") in svc.jobs:
                svc.jobs[a["job_id"]].write(line)
        return dict(skipped=len(hit), active=svc.active_brief())
