"""基础设施层 · 大模型调用（火山方舟 Responses API）：配置合并、调用（支持图片）、JSON 解析与修复、调用日志、连通测试。"""
import collections
import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request

from workbench.config import settings

_L, _P = settings.llm, settings.poi_review
# 「设置 → AI 判断」的默认值：来自 config.yaml（llm、poi_review 段）；页面上改过的存在数据库里，优先于这里。
# API Key 不放进默认值（否则会被存进数据库）：页面没填时用 config.yaml / config.local.yaml / 环境变量 ARK_API_KEY 的。
DEFAULTS = dict(ai_enabled=bool(_P.ai_enabled), ai_base_url=str(_L.base_url), ai_model=str(_L.model), ai_api_key="",
                ai_web_search=bool(_L.web_search), ai_max_keyword=int(_L.max_keyword), ai_min_confidence=float(_P.ai_min_confidence),
                ai_auto_approve=bool(_P.ai_auto_approve), ai_timeout_s=float(_L.timeout_s), ai_thinking=bool(_L.thinking), ai_mode=str(_P.ai_mode))

# 调用日志：每次调用（成功 / 失败）一行 JSON，写 <log_dir>/ai_calls.jsonl，内存里留最近 300 条给设置页看
LOG_PATH = settings.path("log_dir") / "ai_calls.jsonl"
RECENT = collections.deque(maxlen=300)
_log_lock = threading.Lock()


def log_call(entry):
    entry = dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), **entry)
    RECENT.append(entry)
    with _log_lock:
        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
    if not entry.get("ok"):
        print(f"[AI] {entry.get('scenic_id') or ''} {entry.get('scenic_name') or ''} 调用失败：{entry.get('error')}"
              + (f"（request_id {entry['request_id']}）" if entry.get("request_id") else ""), flush=True)
    return entry


def recent_calls(limit=100):
    if not RECENT and LOG_PATH.exists():  # 服务刚启动：从日志文件尾部读
        try:
            for line in LOG_PATH.read_text(encoding="utf-8").splitlines()[-300:]:
                RECENT.append(json.loads(line))
        except (OSError, ValueError):
            pass
    return list(RECENT)[-limit:][::-1]


def config(prefs):
    """一次调用用的配置 = 页面设置（数据库）覆盖 config.yaml 默认值。"""
    cfg = {k: (prefs.get(k) if prefs.get(k) not in (None, "") else v) for k, v in DEFAULTS.items()}
    page_key = str(prefs.get("ai_api_key") or "").strip()
    cfg["ai_api_key"] = page_key or str(_L.api_key or "").strip()
    cfg["key_source"] = "设置页" if page_key else ("config.yaml / 环境变量 ARK_API_KEY" if cfg["ai_api_key"] else "")
    cfg["ai_base_url"] = str(cfg["ai_base_url"]).rstrip("/")
    return cfg


def vision_model(cfg):
    """看图任务用的模型：config.yaml llm.vision_model，没填用当前模型。"""
    return str(_L.vision_model or "").strip() or cfg.get("ai_model")


def mask(key):
    key = str(key or "")
    if not key:
        return ""
    return key[:4] + "****" + key[-4:] if len(key) > 10 else "****"


def ready(cfg):
    return bool(cfg.get("ai_enabled") and cfg.get("ai_api_key") and cfg.get("ai_model"))


# ---------------------------------------------------------------- 调用
class AIError(RuntimeError):
    def __init__(self, msg, http_status=None, request_id=None, raw=None):
        super().__init__(msg)
        self.http_status, self.request_id, self.raw = http_status, request_id, raw


class JSONParseError(AIError):
    """模型返回了内容，但修复后仍不是合法 JSON（重问过也不行）。raw = 最后一次的原文。"""


def _extract_text(js):
    if isinstance(js, dict):
        if isinstance(js.get("output_text"), str) and js["output_text"].strip():
            return js["output_text"]
        out = []
        for item in js.get("output") or []:
            if isinstance(item, dict) and item.get("type") in ("message", None):
                for c in item.get("content") or []:
                    if isinstance(c, dict) and c.get("type") in ("output_text", "text") and c.get("text"):
                        out.append(c["text"])
        if out:
            return "\n".join(out)
        for ch in js.get("choices") or []:  # 兼容 chat/completions 风格
            msg = (ch or {}).get("message") or {}
            if msg.get("content"):
                return msg["content"]
    raise AIError("模型没有返回文字结果：" + json.dumps(js, ensure_ascii=False)[:300])


def _rid(headers):
    for k in ("x-request-id", "X-Request-Id", "x-tt-logid", "X-Tt-Logid"):
        v = headers.get(k) if headers else None
        if v:
            return v
    return None


# 网络抖动 / 被对方断开（如 Windows 的 WinError 10054）/ 超时 / 限流 429 / 服务端 5xx：自动重试。
# 次数：设置页「AI 判断 → 失败重试」（存数据库）> config 的 llm.retries > 默认 5；单次调用也可以用 cfg["ai_retries"] 覆盖。
# 间隔 2、4、8、16、30… 秒（最长 30 秒），限流翻倍。连接被断开（10054）多是网络 / 代理抖动，多等几轮通常就好了，调大超时没用。
_r = getattr(_L, "retries", None)
RETRIES = 5 if _r in (None, "") else max(0, int(_r))
DEFAULTS["ai_retries"] = RETRIES
RETRY_HTTP = {429, 500, 502, 503, 504}
NET_ERRORS = (ConnectionError, http.client.HTTPException, ssl.SSLError, socket.timeout, TimeoutError, urllib.error.URLError)


def budget(cfg):
    """外层要给一次调用留多少秒（含重试）：超时 + 10 秒，再加重试的等待（2 + 4 + 8 + 16 + 30 秒）。连接被断开这种很快就报错的，能在这个时间里重试完。"""
    n = RETRIES if cfg.get("ai_retries") is None else max(0, int(cfg["ai_retries"]))
    return float(cfg.get("ai_timeout_s") or 60) + 10 + sum(min(30.0, 2.0 * 2 ** k) for k in range(n))


def _retry_wait(k, http_status=None, headers=None):
    """第 k 次重试前等几秒：2、4、8…；限流翻倍；接口给了 Retry-After 就按它（最长 30 秒）。"""
    try:
        ra = float((headers or {}).get("Retry-After") or 0)
    except (TypeError, ValueError):
        ra = 0
    return min(30.0, max(ra, 2.0 * (2 ** k) * (2 if http_status == 429 else 1)))


def _net_reason(e, timeout):
    """把网络异常翻成看得懂的话。"""
    r = e.reason if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError) else e
    if isinstance(r, (socket.timeout, TimeoutError)):
        return f"{timeout:.0f} 秒没返回（超时；开了联网搜索会更慢，可在设置里调大超时）"
    if isinstance(r, (ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected, http.client.IncompleteRead)) \
            or getattr(r, "winerror", None) in (10053, 10054):
        return f"连接被对方断开（{r}）：多半是网络不稳 / 代理或防火墙掐断 / 请求太大（图片太大）"
    return f"连不上：{r}"


def _post(url, key, body, timeout):
    """发一次请求，返回 (原始文字, request id)；HTTP 错误原样抛出给上层处理。"""
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace"), _rid(r.headers)


def call(cfg, text, images=None):
    """返回 (文字结果, 用时秒, 附加信息 {request_id, usage, note, retries})；失败抛 AIError（带 HTTP 状态码、request id、原始返回片段）。
    非流式（stream: false），默认关闭深度思考（thinking: disabled）；模型不认 thinking 参数时自动去掉重试一次。
    images：图片链接或 data:image/...;base64,... 列表，放在文字前面（需要支持图片输入的模型）。
    网络断开 / 超时 / 429 / 5xx 自动重试（见 RETRIES）；Key 不对、没权限、地址或模型名不对（4xx）不重试，直接报。
    cfg["ai_deadline"]（time.time() 时间戳）：外层只等到这个时候，过了就不再重试（避免外层已放弃、后台还在一直重试）。"""
    n = RETRIES if cfg.get("ai_retries") is None else max(0, int(cfg["ai_retries"]))
    t0 = time.time()
    errs = []
    for k in range(n + 1):
        try:
            out, _, meta = _call_once(cfg, text, images)
        except AIError as e:
            if not getattr(e, "retryable", False) or k >= n:
                if errs:
                    e.args = (f"{e}（已自动重试 {k} 次）",)
                raise
            errs.append(str(e))
            wait = _retry_wait(k, e.http_status, getattr(e, "headers", None))
            if cfg.get("ai_deadline") and time.time() + wait + 1 >= float(cfg["ai_deadline"]):
                e.args = (f"{e}（已自动重试 {k} 次，没时间再试了）" if k else str(e),)
                raise
            print(f"[AI] 第 {k + 1} 次调用失败，{wait:.0f} 秒后重试：{e}", flush=True)
            time.sleep(wait)
            continue
        if errs:
            meta["retries"] = len(errs)
            meta["note"] = "；".join(x for x in (meta.get("note"), f"自动重试 {len(errs)} 次后成功（{errs[-1][:80]}）") if x)
        return out, round(time.time() - t0, 1), meta
    raise AssertionError("unreachable")


def _retryable(err, headers=None):
    err.retryable = True
    err.headers = headers
    return err


def _call_once(cfg, text, images=None):
    """调一次（不含网络重试）。网络类 / 429 / 5xx 抛出的 AIError 带 retryable=True。"""
    if not cfg.get("ai_api_key"):
        raise AIError("没有配置 API Key（设置页填写，或写进 config.local.yaml 的 llm.api_key / 环境变量 ARK_API_KEY）")
    content = [dict(type="input_image", image_url=u) for u in (images or [])] + [dict(type="input_text", text=text)]
    body = dict(model=cfg["ai_model"], stream=False,
                thinking=dict(type="enabled" if cfg.get("ai_thinking") else "disabled"),
                input=[dict(role="user", content=content)])
    if cfg.get("ai_web_search"):
        body["tools"] = [dict(type="web_search", max_keyword=int(cfg.get("ai_max_keyword") or 3))]
    url = cfg["ai_base_url"] + "/responses"
    t0 = time.time()
    timeout = float(cfg.get("ai_timeout_s") or 60)
    note = None
    try:
        try:
            raw, rid = _post(url, cfg["ai_api_key"], body, timeout)
        except urllib.error.HTTPError as e:
            raw0 = e.read().decode("utf-8", "replace")
            if e.code == 400 and "thinking" in raw0.lower():  # 这个模型 / 接口不认 thinking 参数：去掉重试一次
                body.pop("thinking", None)
                note = "模型不支持 thinking 参数，已去掉后重试"
                raw, rid = _post(url, cfg["ai_api_key"], body, timeout)
            else:
                e.raw_text = raw0
                raise
    except urllib.error.HTTPError as e:
        raw = getattr(e, "raw_text", None)
        if raw is None:
            raw = e.read().decode("utf-8", "replace")
        rid = _rid(e.headers)
        msg = raw[:300]
        try:  # 方舟的错误格式：{"error": {"code": "...", "message": "...", "type": "..."}}
            ej = json.loads(raw).get("error") or {}
            msg = f"{ej.get('code') or ''} {ej.get('message') or ''}".strip() or msg
        except (ValueError, AttributeError):
            pass
        hint = {401: "（API Key 不对或已失效）", 403: "（没有这个模型的权限，或账号未开通）", 404: "（接口地址或模型名不对）",
                429: "（请求太频繁或额度用完）"}.get(e.code, "")
        err = AIError(f"接口返回 HTTP {e.code}{hint}：{msg}", e.code, rid, raw[:1000])
        raise (_retryable(err, e.headers) if e.code in RETRY_HTTP else err) from e
    except NET_ERRORS as e:  # 连接被断开（WinError 10054）、读到一半断了、超时、DNS / 连不上
        raise _retryable(AIError(f"AI 接口 {url} {_net_reason(e, timeout)}")) from e
    try:
        js = json.loads(raw)
    except ValueError as e:
        raise _retryable(AIError("AI 接口返回的不是 JSON（可能是网关 / 代理返回的错误页）：" + raw[:200], None, rid, raw[:1000])) from e
    if isinstance(js, dict) and js.get("error"):
        ej = js["error"] if isinstance(js["error"], dict) else {"message": str(js["error"])}
        raise _retryable(AIError(f"AI 接口返回错误：{ej.get('code') or ''} {ej.get('message') or ''}".strip(), None, rid, raw[:1000]))
    try:
        out = _extract_text(js)
    except AIError as e:
        e.request_id, e.raw = rid, raw[:1000]
        raise
    return out, round(time.time() - t0, 1), dict(request_id=rid, usage=js.get("usage") if isinstance(js, dict) else None, note=note)


def parse(text):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise AIError("模型返回的不是 JSON：" + text[:200])
    body = t[a:b + 1]
    try:
        js = json.loads(body)
    except json.JSONDecodeError as e:
        # 常见情况：字符串里夹了没转义的英文双引号（如 "七绝"）或换行、两个值之间漏了逗号，修一下再解析。
        # 先补逗号再修引号：漏逗号后面的 "键" 会被修引号的当成正文里的引号
        js = None
        for fix in (lambda x: repair_json(add_missing_commas(x)), lambda x: add_missing_commas(repair_json(add_missing_commas(x)))):
            try:
                js = json.loads(fix(body))
                break
            except json.JSONDecodeError:
                continue
        if js is None:
            near = body[max(0, e.pos - 80):e.pos].replace("\n", " ")
            raise AIError(f"模型返回的 JSON 解析失败：{e}；出错位置前：…{near}⟪此处⟫{body[e.pos:e.pos + 30]}…") from e
    return js


_VALUE_END = set('"}]0123456789el')  # 一个值的最后一个字符（字符串 / 对象 / 数组 / 数字 / true false null）
_VALUE_START = set('"{[-0123456789tfn')


def add_missing_commas(s, limit=50):
    """两个值 / 键值对之间漏了逗号（模型常见错误：`"a": 1 "b": 2`、`} {`）：只在前一个字符是值的结尾、
    出错位置是值的开头时补一个逗号，字符串里面的内容不动；补不了就原样返回，由调用方报错。"""
    for _ in range(limit):
        try:
            json.loads(s)
            return s
        except json.JSONDecodeError as e:
            if not e.msg.startswith("Expecting ',' delimiter") or e.pos >= len(s) or s[e.pos] not in _VALUE_START:
                return s
            j = e.pos - 1
            while j >= 0 and s[j] in " \t\r\n":
                j -= 1
            if j < 0 or s[j] not in _VALUE_END:
                return s
            s = s[:j + 1] + "," + s[j + 1:]
    return s


def _looks_key(s, i, nxt):
    """位置 i 的引号开始的是不是一个「"短键名":」。"""
    k = s.find('"', i + 1)
    return 0 < k - i <= 40 and "\n" not in s[i:k] and nxt(k + 1) < len(s) and s[nxt(k + 1)] == ":"


QUOTE_NOTE = "（字符串里需要引号时用「」，不要用英文双引号）"


def repair_json(s):
    """修模型输出的不规范 JSON：字符串里没转义的英文双引号改成「」，裸换行改成 \n。
    跟踪结构判断一个 " 是不是字符串结束：键名后面要跟 :；值后面要跟 } ] 或「, 再接下一个键 / 值」。其余的 " 当正文里的引号。"""
    out, stack, expect_key = [], [], False
    in_str, is_key, esc, open_q = False, False, False, True
    i, n = 0, len(s)

    def nxt(j):
        while j < n and s[j] in " \t\r\n":
            j += 1
        return j

    def ends(j, key):
        """位置 j 之后（跳过空白）的内容说明前面那个引号是不是字符串结束。"""
        j = nxt(j)
        ch = s[j] if j < n else ""
        if key:
            return ch == ":"
        if ch in ("", "}", "]"):
            return True
        if ch == '"' and stack and stack[-1] == "{":  # 漏了逗号、直接接下一个 "键": —— 前面那个引号是字符串结束（逗号由 add_missing_commas 补）
            k = s.find('"', j + 1)
            if 0 < k - j <= 40 and "\n" not in s[j:k]:
                return nxt(k + 1) < n and s[nxt(k + 1)] == ":"
        if ch == ",":
            k = nxt(j + 1)
            return k >= n or s[k] in '"{[-0123456789tfn}]' or s[k:k + 2] == '\\"'
        return False

    while i < n:
        c = s[i]
        if not in_str and c == "\\" and i + 1 < n and s[i + 1] == '"':  # 字符串外面的 \"（模型把键名的引号也转义了）：去掉反斜杠
            i += 1
            continue
        if in_str and not esc and c == "\\" and i + 1 < n and s[i + 1] == '"' and ends(i + 2, is_key):  # 用 \" 结束了字符串
            out.append('"')
            in_str = False
            i += 2
            continue
        if in_str:
            if esc:
                esc = False
                out.append(c)
            elif c == "\\":
                esc = True
                out.append(c)
            elif c == '"':
                if ends(i + 1, is_key):
                    in_str = False
                    out.append(c)
                else:
                    out.append("「" if open_q else "」")
                    open_q = not open_q
            elif c == "\n":
                out.append("\\n")
            elif c == "\r":
                pass
            else:
                out.append(c)
        else:
            if c == '"':
                in_str, open_q = True, True
                is_key = bool(stack) and stack[-1] == "{" and (expect_key or _looks_key(s, i, nxt))  # 漏逗号时下一个键前面没有 ,
            elif c in "{[":
                stack.append(c)
                expect_key = c == "{"
            elif c in "}]":
                if stack:
                    stack.pop()
                expect_key = False
            elif c == ",":
                expect_key = bool(stack) and stack[-1] == "{"
            elif c == ":":
                expect_key = False
            out.append(c)
        i += 1
    return "".join(out)


def call_json(cfg, text, retries=1):
    """调模型并解析 JSON；解析失败（修复后仍不行）就重新问一次。返回 (原文, 用时, meta, js)。"""
    last = None
    total = 0.0
    for attempt in range(retries + 1):
        raw, elapsed, meta = call(cfg, text)
        total += elapsed or 0
        try:
            return raw, round(total, 1), dict(meta, attempts=attempt + 1), parse(raw)
        except AIError as e:
            last = JSONParseError(f"{e}（已重问 {retries} 次）" if retries else str(e), request_id=meta.get("request_id"), raw=raw)
    raise last


def ping(cfg):
    base = dict(scenic_id="(测试连接)", model=cfg.get("ai_model"), web_search=bool(cfg.get("ai_web_search")),
                thinking=bool(cfg.get("ai_thinking")), stream=False)
    t0 = time.time()
    try:
        text, elapsed, meta = call(cfg, '只回复 JSON：{"ok":true}')
    except AIError as e:
        log_call(dict(base, ok=False, elapsed=round(time.time() - t0, 1), error=str(e), http_status=e.http_status,
                      request_id=e.request_id, raw=(e.raw or "")[:500]))
        raise
    log_call(dict(base, ok=True, elapsed=elapsed, request_id=meta.get("request_id"), usage=meta.get("usage"), note=meta.get("note"),
                  raw=text[:200]))
    return dict(ok=True, text=text[:200], elapsed=elapsed, model=cfg.get("ai_model"), web_search=bool(cfg.get("ai_web_search")),
                thinking=bool(cfg.get("ai_thinking")), request_id=meta.get("request_id"), note=meta.get("note"))
