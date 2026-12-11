"""REC 批量标注（调模型）：骨架 → 模型只写第 ② 步待判项和其余步骤 → 程序并回预填项、按 --fix 修算术和格式 → 质检，
没过把问题交回模型重写（最多 --tries 版，取问题最少的一版）；只剩 summary / 话术超长时让模型只压缩那一段。
只用标准库、不依赖工作台；接 OpenAI 兼容的 /chat/completions（方舟、百炼、DeepSeek、vLLM 等都支持）。

    export LLM_API_KEY=...      # Key 只从环境变量读（--key-env 可换变量名），不要写进文件或命令行参数
    python scripts/label_rec.py --raw raw.jsonl --tickets 票种.csv -o 已标.jsonl \\
        --base-url https://ark.cn-beijing.volces.com/api/v3 --model <模型名或接入点 ID> \\
        --extra '{"thinking": {"type": "disabled"}}'          # 方舟的深度思考模型建议关掉，否则很慢
    python scripts/label_rec.py 待标.jsonl -o 已标.jsonl --base-url ... --model ...   # 已有骨架（new_sample.py 生成）
    python scripts/label_rec.py --raw raw.jsonl --tickets 票种.csv --dry-run          # 只打印第一条的提示词，不调模型

-o 里已有的样本会跳过：中断后重跑同一条命令接着标；加 --redo-failed 把没通过的重标。每条写完就落盘。
跑完照常 validate.py / render.py。脚本查不出编造：痛点、系数、话术里的事实仍要人看（实测出现过把说明里没有的「坐着玩、省力」当依据）。
"""
import argparse
import copy
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import SKILL, read_samples, standard  # noqa: E402
from ailabel import cot  # noqa: E402

PROMPT_VERSION = "skill-label_rec/1"
PPT_POINTS = """1. 场景：购基础票后按画像从给定库存挑最契合痛点的一个，转成种草话术。
2. 第 ① 步痛点要具体（PPT 例：「古建看不懂、家长讲太累、孩子逛半小时就想走」），只用输入里有的信息，不编年龄、不编行程。
3. 第 ② 步每个候选一行「推 / 不推 —— 一句归因到字段原文」。
4. 一票否决：重复消费、已含权益、客群不符、售罄、年龄不符；非否决：价格过高、评分较低。
5. 唯一推荐，一定要给一个：只要还有没被一票否决的候选就必须推一个；分数相同或相近、摸不清时，按画像（客群、兴趣标签、年龄、出行方式、消费习惯）推相对最合适的那个。只有候选全被一票否决才「没有推荐」，话术引导一张具体的票（下次买哪张、为什么）。
6. 第 ④ 步四维 客群40 痛点30 库存15 价格15，写次优与分差。
7. 话术 80~150 字：先痛点、再权益（只用说明 / 包含项目原文）、价格锚点与列表一致，禁绝对化、禁虚构稀缺、不写同行人数，最后一句行动召唤。"""
LEN_RE = re.compile(r"is too( long| short)?\s*$|^推理描述 \d+ 字")  # 只有字数问题：schema 的 maxLength / minLength 和推理描述字数


def only_length(probs):
    return bool(probs) and all(LEN_RE.search(p) for p in probs)


def load_refs():
    rec_md = (SKILL / "references" / "REC.md").read_text(encoding="utf-8")
    proto = (SKILL / "references" / "rec_protocol.md").read_text(encoding="utf-8")
    a, b = proto.find("### 5.2"), proto.find("## 6.")
    proto = proto[a:b] if 0 <= a < b else proto
    shot = json.loads((SKILL / "examples" / "REC.json").read_text(encoding="utf-8"))
    shot = shot[0] if isinstance(shot, list) else shot
    shot.pop("quality", None)
    return rec_md, proto, json.dumps(shot, ensure_ascii=False)


def rec_input(std):
    kn = (std.get("knowledge") or {}).get("scenic_tickets")
    return cot.clean_rec_input(std["raw"] if kn is None else dict(std["raw"], scenic_tickets=kn))


def todo(std):
    return [it for it in std["reasoning"]["steps"][1]["items"] if not it.get("verdict")]


def hints(std):
    """程序按规则算好的事实：触发票、同行结构、价格档、每个待判候选的库存系数和推荐时该填的字段。"""
    inp = rec_input(std)
    trig = cot.rec_trigger(inp)
    g, probs = cot.rec_companion(inp)
    h = []
    if trig:
        f = cot.rec_ticket_face(trig.get("ticket_name"))
        h.append(f"本次已购 / 核销「{trig.get('ticket_name')}」，票面 成人{f['adult']} 儿童{f['child']} 长者{f['elder']}{'' if f['known'] else '（票面人数未知）'}。")
    h.append(f"同行结构（画像与票面取大，写「至少」）：成人{g['adult']} 儿童{g['child']} 长者{g['elder']}。")
    if probs:
        h.append("同行人数存疑（骨架已在 meta.data_flags 预填「数据矛盾」，不要删）：" + "；".join(probs))
    h.append(f"价格敏感度「{inp['user_profile'].get('price_sensitivity')}」→ 价格系数按 5.4 分档；avg_ticket_price 不参与评分。")
    if (std.get("knowledge") or {}).get("scenic_tickets"):
        h.append("knowledge.scenic_tickets 是本景区携程在售票种（不在 raw 里，raw 是历史流水），和 raw.available_products 一样是候选；"
                 "引用票种的证据 type 写 knowledge，ref 写 scenic_tickets[ticket_id=…].字段，quote 照原值。注意提前预订天数、说明里的年龄身高限制、有效期。")
    left = {it["target_id"] for it in todo(std)}
    for p in cot.rec_products(inp):
        k = cot.item_key(p)
        if k not in left:
            continue
        st, why = cot.rec_stock_of(p)
        h.append(f"待判 {k}「{p['product_name']}·{p['ticket_name']}」¥{p['ticket_price']:g}，{why}（库存系数 {st}），"
                 + ("附加项目 / 升级票" if cot.rec_extra(p) else "入园票") + f"；推荐它时 recommend = product_id {json.dumps(p['product_id'])}、ticket_id {json.dumps(p['ticket_id'])}、"
                 f"product_name「{p['product_name']}」、ticket_name「{p['ticket_name']}」、price_anchor {p['ticket_price']:g}。")
    return h


def build(std, refs, problems=None):
    rec_md, proto, shot = refs
    pre = [it for it in std["reasoning"]["steps"][1]["items"] if it.get("verdict")]
    task = {k: std[k] for k in ("sample_id", "raw", "knowledge") if k in std}
    task["meta.data_flags（骨架预填）"] = std["meta"].get("data_flags") or []
    left = [it["target_id"] for it in todo(std)]
    p = f"""你是文旅数据标注员，按 skill 规则给一条 REC（票务组合推荐）样本写标注。客户 PPT 优先。

# 客户 PPT REC 要点
{PPT_POINTS}

# skill：REC.md
{rec_md}

# 协议 v1.2 第 5.2~5.6 节
{proto}

# 一条已通过质检的完整样本（格式照抄，结论按本条重新判断）
{shot}

# 本条数据
{json.dumps(task, ensure_ascii=False)}

# 第 ② 步程序已判定的项（已写进样本，不要输出、不要改；第 ③ 步归因要把它们按归因码列进去）
{json.dumps([{k: it.get(k) for k in ("target_id", "verdict", "reason_code", "reason")} for it in pre], ensure_ascii=False)}

# 程序算好的提示（必须遵守）
""" + "\n".join("- " + x for x in hints(std)) + f"""

# 输出
只输出一个 JSON：{{"items": [第 ② 步待判的 {len(left)} 项，target_id 依次为 {"、".join(left) or "（无）"}；每项 target_id/target_name/facts/verdict/reason_code(不推时)/reason/evidence], "steps": [5 步的 no/stage/title/content/evidence，第 2 步不用写 items，第 4 步有推荐时写 calc], "summary": "...", "output": {{...}}, "data_flags": [...含预填], "tags": [...], "difficulty": "易|中|难", "notes": "一句话"}}。
要点：证据 type raw 引 raw 里的字段，type knowledge 引携程票种，quote 照原值；字符串里需要引号时用「」，不要用英文双引号；
第 ② 步最多 1 个「推」，且就是 output.recommend 那张；
第 ③ 步 content 按归因码列全第 ② 步所有「不推」项（含程序预填的和「评分较低」的）；
第 ④ 步 calc 结构固定为 {{"target_id": "推荐的 ticket_id", "terms": [{{"name": "客群", "weight": 40, "coef": 系数, "value": 得分, "basis": "依据"}}, 痛点30, 库存15, 价格15 同样写法], "result": 总分, "compare": {{"runner_up_id": "次优 ticket_id 或 null", "runner_up_score": 分数或 null, "gap": 分差或 null, "status": "正常|接近|无次优"}}}}，不要换字段名、不要嵌套，value 和总分程序会重算；
痛点系数和话术只认票种说明原文：说明里没写的体验（如「坐着玩」「省力」）不能写，也不能据此加分；
「年龄不符」只用于登记的年龄 / 身高明确不满足说明限制；孩子年龄、身高没登记只是没法核对，不能判年龄不符，要照常打分，话术里提醒以说明限制为准；
客群系数：适用人群是不限人群 / 可选人群 / 全客群等泛化客群只能 0.6，只适用成人的票推给带孩子的家庭也不是「完全一致」；
核心痛点是第 ① 步从画像提炼的游玩困扰，「想再加一个项目」是推荐本身，不算命中核心痛点；
推荐时话术只写这一张票，不顺带推别的票；无需取票、无忧退、随买随用、携程优惠这类票务规则只写这张票自己说明里有的，不要串用别的票的；
产品适配客群明确和游客客群不一致（如单人「独自旅行」的票对「亲子家庭」）按「客群不符」排除，不能推；时间要对应这张票（夜场票不要照抄景区白天开放时间）；
summary 120~180 字（超过 200 字不合格）：一句游客与已购，一句否决概况（不逐个列编号），一句推荐理由和总分，一句次优与分差；
一定要给一个推荐：还有没被一票否决的候选（含「评分较低」「价格过高」）就必须 decision「推荐」；分数相同或相近时按画像选最合适的，并在第 ④ 步 content 写一句为什么按画像选它而不是次优；
只有全部候选都被一票否决才 decision「没有推荐」、第 ④ 步 calc 写 null；话术 80~150 字。"""
    if problems:
        p += "\n\n# 上一版没通过质检，问题如下，逐条改正后重新输出完整 JSON：\n" + "\n".join("- " + x for x in problems[:30])
    return p


def assemble(skel, js):
    std = copy.deepcopy(skel)
    got = {str(it.get("target_id")): it for it in js.get("items") or [] if isinstance(it, dict)}
    st = js.get("steps") if isinstance(js.get("steps"), list) else []
    for i, s in enumerate(std["reasoning"]["steps"]):
        if i < len(st) and isinstance(st[i], dict):
            for k in ("content", "evidence", "calc"):
                if k in st[i]:
                    s[k] = st[i][k]
    std["reasoning"]["steps"][1]["items"] = [it if it.get("verdict") else got.get(it["target_id"], it) for it in std["reasoning"]["steps"][1]["items"]]
    std["reasoning"]["summary"] = js.get("summary") or ""
    std["output"] = js.get("output") or std["output"]
    keep = list(skel["meta"].get("data_flags") or [])
    for f in js.get("data_flags") if isinstance(js.get("data_flags"), list) else []:
        if isinstance(f, dict) and f not in keep:
            keep.append(f)
    std["meta"].update(data_flags=keep, tags=js.get("tags") or [], difficulty=js.get("difficulty") or "中", notes=js.get("notes") or "")
    before = _scores(std)
    cot.rec_autofix(std)
    std["_stale"] = _stale(std, before)
    return std


def _scores(std):
    """第 ④ 步 calc 的总分、次优分、分差（先按别名写法归一，不改分数）。"""
    s4 = next((s for s in std["reasoning"]["steps"] if isinstance(s.get("calc"), dict)), None)
    if not s4:
        return {}
    calc, _ = cot.rec_calc_normalize(copy.deepcopy(s4["calc"]), std.get("output") or {})
    cmp_ = (calc or {}).get("compare") or {}
    return {"总分": (calc or {}).get("result"), "次优分": cmp_.get("runner_up_score"), "分差": cmp_.get("gap")}


def _stale(std, before):
    """程序按规则重算后分数变了，第 ④ 步正文 / summary 还写着模型原来的数：交回模型同步（只认「X 分」「分差 X」这种写法）。"""
    after = _scores(std)
    txt = " ".join([str(s.get("content") or "") for s in std["reasoning"]["steps"] if isinstance(s.get("calc"), dict)] + [str(std["reasoning"].get("summary") or "")])
    out = []
    for k, old in before.items():
        new = after.get(k)
        if not isinstance(old, (int, float)) or not isinstance(new, (int, float)) or abs(old - new) < 0.01:
            continue
        o = f"{old:g}"
        if re.search(rf"(?<![\d.]){re.escape(o)}\s*分" if k != "分差" else rf"分差\s*(?:为|是)?\s*{re.escape(o)}(?![\d.])", txt):
            out.append(f"程序按规则把{k}从 {o} 改成了 {new:g}（系数按协议 5.4 定），第 ④ 步正文和 summary 里的{k}、分差、接近 / 正常要跟着改成 {new:g}")
    return out


class Model:
    """OpenAI 兼容 /chat/completions；网络错误和 429 / 5xx 退避重试，4xx 直接报错（不带 Key）。"""

    def __init__(self, a):
        self.url = a.base_url.rstrip("/") + "/chat/completions"
        self.model, self.timeout, self.extra = a.model, a.timeout, a.extra
        self.key = os.environ.get(a.key_env, "")
        if not self.key:
            raise SystemExit(f"环境变量 {a.key_env} 没有设置（API Key 只从环境变量读）")

    def chat(self, prompt):
        body = dict({"model": self.model, "messages": [{"role": "user", "content": prompt}], "stream": False}, **self.extra)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        for k in range(4):
            req = urllib.request.Request(self.url, data=data, headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    js = json.loads(r.read().decode("utf-8"))
                return js["choices"][0]["message"]["content"] or ""
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "replace")[:300]
                if e.code != 429 and e.code < 500 or k == 3:
                    raise RuntimeError(f"HTTP {e.code}：{msg}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                if k == 3:
                    raise RuntimeError(f"网络错误：{e}") from None
            time.sleep(2 * 2 ** k)
        raise RuntimeError("重试用尽")

    def json(self, prompt):
        t = self.chat(prompt).strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
        i, j = t.find("{"), t.rfind("}")
        if i < 0 or j <= i:
            raise ValueError("模型没有输出 JSON")
        return json.loads(t[i:j + 1], strict=False)  # strict=False：字符串里的裸换行也认


def problems_of(std):
    try:
        return standard.validate(std)
    except Exception as e:  # noqa: BLE001
        return [f"校验异常 {type(e).__name__}: {e}"]


def shorten(model, std, probs):
    """只剩 summary / 话术字数问题时：让模型只改写那一段（意思、商品名、价格、分数不变）；目标比上限收紧一些，落在质检范围内就收，
    没落进去就把实际字数告诉模型再改。"""
    for field, lo, hi, ok_lo, ok_hi, path in (("summary", 120, 170, 80, 200, ("reasoning", "summary")),
                                              ("pitch", 90, 130, 80, 150, ("output", "pitch"))):
        if not any(LEN_RE.search(p) and (field in p or (field == "summary" and p.startswith("推理描述"))) for p in probs):
            continue
        text, note = std[path[0]][path[1]], ""
        for _ in range(6):
            try:
                t = str(model.json(f"把下面这段改写到 {lo}~{hi} 字（按字符数，标点也算），意思、商品名、价格、分数一字不改，不加新信息，"
                                   f"{'最后一句保留行动召唤，' if field == 'pitch' else ''}只删冗余。{note}只输出 JSON {{\"text\": \"...\"}}。\n\n{text}").get("text") or "")
            except Exception:  # noqa: BLE001
                continue
            if ok_lo <= len(t) <= ok_hi:
                std[path[0]][path[1]] = t
                break
            note = f"上一次改写后是 {len(t)} 字，不在 {lo}~{hi} 字内，请{'再删减' if len(t) > ok_hi else '补足'}。"
    return problems_of(std)


def label_one(model, refs, skel, tries, log):
    best, probs, t0 = None, None, time.time()
    sid = skel["sample_id"]
    for k in range(tries):
        try:
            js = model.json(build(skel, refs, probs))
        except Exception as e:  # noqa: BLE001
            log(f"  {sid} 第{k + 1}版调用 / 解析失败：{str(e)[:150]}")
            probs = (probs or []) + ["上一版输出不是合法 JSON：只输出一个 JSON 对象，字符串里需要引号时用「」"] if isinstance(e, ValueError) else probs
            continue
        std = assemble(skel, js if isinstance(js, dict) else {})
        stale = std.pop("_stale", [])
        probs = problems_of(std) + stale
        log(f"  {sid} 第{k + 1}版 问题 {len(probs)}")
        fixable = not probs or only_length(probs)  # 只剩字数问题的一版程序能压缩，比问题数更少但要模型改的那版好
        if best is None or fixable or len(probs) < len(best[1]):
            best = (std, probs)
        if fixable:
            break
    if best is None:
        return None, ["调用全部失败"], round(time.time() - t0, 1)
    std, probs = best
    if only_length(probs):
        probs = shorten(model, std, probs)
    std["meta"].update(model=model.model, prompt_version=PROMPT_VERSION, labeled_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    try:
        mm = standard.mm_checks(std)
    except Exception as e:  # noqa: BLE001
        mm, probs = [], probs + [f"校验异常 {type(e).__name__}: {e}"]
    review = standard.review_reasons(std) if not probs else []  # 分差接近：已按画像选定，只作提示，不挡导出
    std["quality"] = {"needs_review": bool(probs), "checks": [{"rule": "标准 JSON 校验（Schema + 通用规则 + MM1~MM7 + 任务规则）", "pass": not probs}] + mm,
                      "flags": (probs + review)[:30]}
    return std, probs, round(time.time() - t0, 1)


def load_skeletons(a):
    if a.raw:
        import importlib.util  # 同目录的 new_sample.py（生成骨架、挂票种、预填）；按路径加载，不和别处的同名模块混
        spec = importlib.util.spec_from_file_location("wenlv_new_sample", os.path.join(os.path.dirname(os.path.abspath(__file__)), "new_sample.py"))
        new_sample = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(new_sample)
        raws = read_samples(a.raw)
        how = [None] * len(raws)
        if a.tickets:
            how = cot.rec_tickets_for(raws, new_sample.read_tickets(a.tickets))
        out = [new_sample.skeleton("REC", r, None, None, a.annotator, a.origin, t) for r, t in zip(raws, how)]
        new_sample.rec_flag_duplicates(out)
        return out
    if a.tickets:
        raise SystemExit("--tickets 要和 --raw 一起用（已有骨架的票种在生成骨架时就挂好了）")
    xs = read_samples(a.skeletons)
    bad = [x.get("sample_id") for x in xs if x.get("task") != "REC" or "reasoning" not in x]
    if bad:
        raise SystemExit(f"不是 REC 骨架（先用 new_sample.py REC 生成，或改用 --raw）：{bad[:5]}")
    return xs


def main(argv=None):
    ap = argparse.ArgumentParser(description="REC 批量标注（调 OpenAI 兼容接口）")
    ap.add_argument("skeletons", nargs="?", help="new_sample.py 生成的 REC 骨架（.jsonl / .json）；或改用 --raw")
    ap.add_argument("--raw", help="原始流水（.jsonl 一行一条），脚本自己生成骨架")
    ap.add_argument("--tickets", help="携程票种表导出（.csv / .json / .jsonl），和 --raw 一起用")
    ap.add_argument("-o", "--out", help="输出 .jsonl（已有的样本跳过，每条写完就追加）")
    ap.add_argument("--base-url", help="接口地址，到 /chat/completions 之前，如 https://ark.cn-beijing.volces.com/api/v3")
    ap.add_argument("--model", help="模型名或接入点 ID")
    ap.add_argument("--key-env", default="LLM_API_KEY", help="放 API Key 的环境变量名，默认 LLM_API_KEY")
    ap.add_argument("--extra", type=json.loads, default={}, help='请求体附加字段（JSON），如 \'{"thinking": {"type": "disabled"}, "temperature": 0.3}\'')
    ap.add_argument("--workers", type=int, default=8, help="并发条数，默认 8")
    ap.add_argument("--tries", type=int, default=4, help="每条最多写几版，默认 4")
    ap.add_argument("--timeout", type=float, default=300, help="单次调用超时秒数，默认 300")
    ap.add_argument("--redo-failed", action="store_true", help="-o 里校验没通过的样本删掉重标（通过的保留）")
    ap.add_argument("--only", help="只标这些 sample_id（逗号分隔，可写前缀）")
    ap.add_argument("--annotator", default="llm", help="写进 meta.annotator_id，默认 llm")
    ap.add_argument("--origin", default="真实", choices=["真实", "构造"])
    ap.add_argument("--dry-run", action="store_true", help="只打印第一条的提示词，不调模型")
    a = ap.parse_args(argv)
    if not a.raw and not a.skeletons:
        ap.error("给骨架文件，或 --raw（+ --tickets）")
    skels = load_skeletons(a)
    if a.only:
        pre = [x.strip() for x in a.only.split(",") if x.strip()]
        skels = [x for x in skels if any(x["sample_id"].startswith(p) for p in pre)]
    refs = load_refs()
    if a.dry_run:
        print(build(skels[0], refs) if skels else "没有样本")
        return 0
    if not (a.out and a.base_url and a.model):
        ap.error("调模型需要 -o、--base-url、--model")
    model = Model(a)
    done = set()
    if os.path.exists(a.out):
        prev = read_samples(a.out)
        if a.redo_failed:
            keep = [x for x in prev if ((x.get("quality") or {}).get("checks") or [{}])[0].get("pass")]  # 通过的不重标
            with open(a.out, "w", encoding="utf-8") as f:
                f.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in keep))
            print(f"--redo-failed：{len(prev) - len(keep)} 条没通过的删掉重标", file=sys.stderr)
            prev = keep
        done = {x.get("sample_id") for x in prev}
    todo_ = [x for x in skels if x["sample_id"] not in done]
    lock = threading.Lock()

    def log(msg):
        with lock:
            print(msg, file=sys.stderr, flush=True)
    log(f"共 {len(skels)} 条，已完成 {len(skels) - len(todo_)} 条，本次 {len(todo_)} 条；模型 {a.model}，{a.workers} 路并发，每条最多 {a.tries} 版")
    t0 = time.time()

    def run(x):
        std, probs, el = label_one(model, refs, x, a.tries, log)
        if std:
            with lock, open(a.out, "a", encoding="utf-8") as f:
                f.write(json.dumps(std, ensure_ascii=False) + "\n")
        o = (std or {}).get("output") or {}
        rc = o.get("recommend") or {}
        tag = "不通过" if probs else "通过·分差接近（已按画像选定）" if any(str(f).startswith("提示：") for f in (std or {}).get("quality", {}).get("flags") or []) else "通过"
        log(f"{tag} {x['sample_id']} {el}s {o.get('decision') or ''} {rc.get('ticket_name') or ''} {rc.get('score') or ''}"
            + "".join(f"\n      {p[:160]}" for p in probs[:4]))
        return not probs
    with ThreadPoolExecutor(max(1, a.workers)) as ex:
        ok = list(ex.map(run, todo_))
    log(f"完成：本次 {len(ok)} 条，校验通过 {sum(ok)}，不通过 {len(ok) - sum(ok)}；用时 {round(time.time() - t0)}s → {a.out}")
    log("不通过的样本 quality.needs_review = true（原因在 quality.flags），render.py 默认不导出；分差接近的已按画像选定、照常导出；通过的也要人看：痛点、客群 / 痛点系数、话术里的事实是否超出输入")
    return 0


if __name__ == "__main__":
    sys.exit(main())
