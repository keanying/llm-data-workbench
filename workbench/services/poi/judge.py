"""业务层 · AI 辅助核对：把客户景区和携程候选交给大模型，判断每个 POI 是否属于这个景区。"""
import hashlib
import json
import time
from workbench.services.poi import match
from workbench.core.llm import AIError, call, log_call, parse


MAX_ITEMS = 30  # 一次最多给模型看的候选数


# ---------------------------------------------------------------- 提示词
def _fmt_dist(m):
    if m is None:
        return "未知"
    return f"{m:.0f}m" if m < 1000 else f"{m / 1000:.1f}km"


def build_prompt(scenic, items, rule=None):
    rule = rule or {}
    flags = {}
    for name, keys in (("名称一致", rule.get("name_match")), ("子景点名", rule.get("sub_match")), ("地址相近", rule.get("similar")),
                       ("门牌一致", rule.get("door_match")), ("核心景点", rule.get("spot_match")), ("同名多个", rule.get("ambiguous"))):
        for k in keys or []:
            flags.setdefault(k, []).append(name)
    lines = []
    for n, it in enumerate(items, 1):
        d = match.distance_m(it.get("lat"), it.get("lng"), scenic.get("lat"), scenic.get("lng"))
        area = " / ".join(x for x in (it.get("city"), it.get("district")) if x) or "未知"
        hint = "、".join(flags.get(it.get("key"), [])) or "无"
        lines.append(f"{n}. {it.get('name') or ''} | 类型 {it.get('type') or '未知'} | {area} | 地址 {it.get('address') or '未知'}"
                     f" | 距客户坐标 {_fmt_dist(d)} | 规则提示 {hint}")
    spots = "、".join(match.core_spots(scenic)) or "无"
    return f"""你是旅游景区数据核对员。客户有一个景区，下面是在携程上搜到的 POI，请逐个判断它是否属于这个景区。

属于：就是这个景区本身（名称可能带省市区前缀、或「景区/旅游区/风景区/公园」等后缀差异），或者是这个景区里面的子景点、场馆、分区、游客中心。
不属于：同名但在别的城市/区县的、只是附近的酒店/餐馆/商店/停车场、名字相似但其实是另一个景点的。
请综合名称、别名、地址（路名、门牌、乡镇）、省/市/区县是否一致、坐标距离、核心景点来判断；地址和区县冲突时以地址和距离为准。

客户景区：
- 名称：{scenic.get('name') or ''}
- 别名：{scenic.get('alias') or '无'}
- 省市区：{' / '.join(x for x in (scenic.get('province'), scenic.get('city'), scenic.get('district')) if x) or '未知'}
- 地址：{scenic.get('address') or '未知'}
- 坐标（GCJ02 经度,纬度）：{scenic.get('lng') or '?'}, {scenic.get('lat') or '?'}
- 等级：{scenic.get('grade') or '未知'}
- 核心景点：{spots}

携程候选（编号. 名称 | 类型 | 城市/区县 | 地址 | 距客户坐标 | 规则提示）：
{chr(10).join(lines)}

只输出一个 JSON 对象，不要输出其他文字：
{{"decisions":[{{"n":编号,"keep":true或false,"relation":"本体|子景点|无关|同名别处","confidence":0到1的小数,"reason":"不超过30字"}}],
 "approve":true或false,"confidence":0到1的小数,"summary":"不超过40字的结论"}}
approve=true 表示：至少有一个 keep=true 且 relation=本体 的 POI，并且你有把握这个景区可以审核通过。"""


def _num(v, default=0.0):
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return default


def judge(cfg, scenic, items, rule=None, cache_get=None, cache_put=None):
    """items: [{key, name, type, city, district, address, lat, lng}]（带 poiId 的）。
    返回 {decisions: {key: {keep, relation, confidence, reason}}, approve, confidence, summary, model, elapsed, cached}"""
    items = [it for it in items if it.get("key")][:MAX_ITEMS]
    if not items:
        return dict(decisions={}, approve=False, confidence=0.0, summary="没有可判断的携程候选", model=cfg.get("ai_model"), elapsed=0, cached=False)
    sig = hashlib.sha1(json.dumps([cfg.get("ai_model"), bool(cfg.get("ai_web_search")), sorted(str(it["key"]) for it in items)],
                                  ensure_ascii=False).encode("utf-8")).hexdigest()
    if cache_get:
        hit = cache_get(scenic["id"], sig)
        if hit:
            return dict(hit, cached=True)
    base = dict(scenic_id=scenic.get("id"), scenic_name=scenic.get("name"), model=cfg.get("ai_model"),
                web_search=bool(cfg.get("ai_web_search")), thinking=bool(cfg.get("ai_thinking")), stream=False, items=len(items))
    t0 = time.time()
    try:
        text, elapsed, meta = call(cfg, build_prompt(scenic, items, rule))
        js = parse(text)
    except AIError as e:
        log_call(dict(base, ok=False, elapsed=round(time.time() - t0, 1), error=str(e), http_status=e.http_status,
                      request_id=e.request_id, raw=(e.raw or "")[:500]))
        raise
    except Exception as e:  # noqa: BLE001
        log_call(dict(base, ok=False, elapsed=round(time.time() - t0, 1), error=f"{type(e).__name__}: {e}"))
        raise
    dec = {}
    for d in js.get("decisions") or []:
        try:
            n = int(d.get("n"))
        except (TypeError, ValueError):
            continue
        if 1 <= n <= len(items):
            dec[items[n - 1]["key"]] = dict(keep=bool(d.get("keep")), relation=str(d.get("relation") or ""),
                                            confidence=_num(d.get("confidence")), reason=str(d.get("reason") or "")[:80])
    res = dict(decisions=dec, approve=bool(js.get("approve")) and any(v["keep"] for v in dec.values()),
               confidence=_num(js.get("confidence")), summary=str(js.get("summary") or "")[:120], model=cfg.get("ai_model"),
               elapsed=elapsed, cached=False)
    log_call(dict(base, ok=True, elapsed=elapsed, request_id=meta.get("request_id"), usage=meta.get("usage"), note=meta.get("note"),
                  approve=res["approve"], confidence=res["confidence"], summary=res["summary"],
                  kept=sum(1 for v in dec.values() if v["keep"]), raw=text[:500]))
    if cache_put:
        cache_put(scenic["id"], sig, res)
    return res
