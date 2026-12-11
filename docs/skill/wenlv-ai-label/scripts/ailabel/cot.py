# 由 docs/skill/build_wenlv_skill.py 从工作台 workbench/services/labeling/cot.py 生成，不要手改：改工作台的原文件后重新构建。
"""文旅 CoT 标注协议 v1.2：标注样本（Annotation Sample）→ 质检 → 训练样本（Train Sample）。

    templates()                       任务模板注册表（docs/schema/cot/task_templates.json）
    check(sample) → (errs, warns)     三层质检：通用结构 → 通用模板（步骤、构件、字段引用回查、逐项覆盖、答案 schema）→ 任务规则
    render_train(sample, mode)        inline：<think>…</think><answer>…</answer>；field：reasoning_content + content
    new_sample(task, input)           按模板生成空白骨架

    python run.py cot check  样本.jsonl              # 有 FAIL 退出码 1
    python run.py cot render 样本.jsonl -o train.jsonl --mode inline|field
    python run.py cot clean  raw.json --truncated 1137004 -o input.json
    python run.py cot new REC --input input.json --id REC_000123 -o sample.json

协议：docs/CoT标注协议v1.2.md（修订 1.2.1）。skill 源码在 docs/skill/cot-annotation-protocol/（打包文件 docs/skill/cot-annotation-protocol.skill），
两边的模板、Schema 相同，质检、清洗、渲染结果逐条一致（tests/test_cot.py 比对）；改规则时两边一起改。1.2.1 相对协议原版的修订：
  - 没有票 ID 的产品按 product_id 认（模板 item_id）；field 模式用 system_prompt_field，不再要求输出标签；
  - REC 话术：禁用词不再一刀切「最」（「最晚入园」「最怕」是事实 / 叙述），只拦绝对化搭配；行动召唤看最后一句（句号分句）；
  - REC 四维系数：库存、价格系数可由输入算出，按分档回查；客群只能 1.0 / 0.6，痛点只能 1.0 / 0.5 / 0；
  - REC 模板加 input_schema；说明只做格式清洗；说明截断（desc_truncated）的产品没在 meta.data_flags 上报「说明截断」时给提醒。
修订 1.2.2（客户真实语料，核销事件）：trigger_product 就是已购（重复消费）；同行里有的那类人的同园普通入园票按已含权益排除（按整笔订单算），夜场 / 演出等附加项目和套票 / 联票等升级票不算；
  票名算票面人数，同行结构取画像和票面的较大值，儿童多于登记的年龄、票面多于画像要上报数据矛盾；话术不写同行人数；平均票价不参与评分。
工作台另有：from_standard（ai-label/2.0 标准 JSON → 协议标注样本）。现在 REC 按本协议出样本；其余 6 类模板还是 draft（且本协议没有媒体 / 感知层），继续用 ai-label/2.0。
"""
import argparse
import json
import re
import sys
from pathlib import Path

from ._root import ROOT

COT_DIR = ROOT / "schemas" / "cot"
ADOPTED = {"REC"}  # 工作台按 v1.2 出样本的任务
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
_SEG = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[([^\]]+)\])?")


def _load(name):
    return json.loads((COT_DIR / name).read_text(encoding="utf-8"))


def registry():
    return _load("task_templates.json")


def templates():
    return registry()["tasks"]


def schema(name):
    return _load(f"{name}.schema.json")


def is_cot(x):
    """v1.2 标注样本（有 protocol_version + reasoning_content），区别于 ai-label/2.0 标准 JSON。"""
    return isinstance(x, dict) and "protocol_version" in x and "reasoning_content" in x


# ---------------------------------------------------------------- 字段路径
class RefError(Exception):
    pass


def resolve(obj, ref):
    """按路径取值。语法：a.b、a[0]、a[key=value].b、a[*].b（返回列表）。"""
    cur, multi = [obj], False
    for part in ref.split("."):
        m = _SEG.fullmatch(part)
        if not m:
            raise RefError(f"路径段非法: {part}")
        name, sel = m.groups()
        nxt = []
        for c in cur:
            if not isinstance(c, dict) or name not in c:
                raise RefError(f"找不到字段 {name}")
            v = c[name]
            if sel is None:
                nxt.append(v)
            elif sel == "*":
                if not isinstance(v, list):
                    raise RefError(f"{name} 不是数组")
                nxt.extend(v)
                multi = True
            elif sel.isdigit():
                try:
                    nxt.append(v[int(sel)])
                except (IndexError, TypeError):
                    raise RefError(f"{name}[{sel}] 越界") from None
            elif "=" in sel:
                k, val = sel.split("=", 1)
                hit = [e for e in v if isinstance(e, dict) and str(e.get(k)) == val]
                if not hit:
                    raise RefError(f"{name} 中没有 {k}={val}")
                nxt.append(hit[0])
            else:
                raise RefError(f"选择器非法: [{sel}]")
        cur = nxt
    return cur if multi else cur[0]


def concrete(obj, ref):
    """带筛选的路径 → 下标路径（available_products[ticket_id=1137004].ticket_price → available_products[2].ticket_price）；取不到返回 None。"""
    out, cur = [], obj
    for part in ref.split("."):
        m = _SEG.fullmatch(part)
        if not m or not isinstance(cur, dict) or m.group(1) not in cur:
            return None
        name, sel = m.groups()
        cur = cur[name]
        if sel is None:
            out.append(name)
        elif sel.isdigit() and isinstance(cur, list) and int(sel) < len(cur):
            out.append(f"{name}[{sel}]")
            cur = cur[int(sel)]
        elif sel and "=" in sel and isinstance(cur, list):
            k, val = sel.split("=", 1)
            i = next((i for i, e in enumerate(cur) if isinstance(e, dict) and str(e.get(k)) == val), None)
            if i is None:
                return None
            out.append(f"{name}[{i}]")
            cur = cur[i]
        else:
            return None
    return ".".join(out)


def item_key(x, keys=("ticket_id", "product_id")):
    """候选对象的编号：按 keys 依次取第一个非空值（REC 产品：有票 ID 用票 ID，产品示例没有票的用产品 ID）。"""
    if not isinstance(x, dict):
        return str(x)
    return str(next((x[k] for k in keys if x.get(k) is not None), None))


def same_value(a, b):
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) < 1e-9
    return a == b


# ---------------------------------------------------------------- 渲染（结构化思维链 → 文本；和协议附带的 cotlib 逐字一致）
def _fmt(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, list):
        return "/".join(_fmt(x) for x in v) if v else "[]"
    return str(v)


def _display_ref(ref):
    return ref[len("user_profile."):] if ref.startswith("user_profile.") else ref


def render_step(step):
    no = step["no"]
    lines = [f"【{CIRCLED[no - 1] if no <= len(CIRCLED) else no} {step['name']}】"]
    if step["evidence"]:
        lines.append("依据：" + "；".join(f"{_display_ref(e['ref'])}={_fmt(e['value'])}" for e in step["evidence"]))
    for it in step["items"]:
        label = it["target_id"] + (f" {it['target_name']}" if it.get("target_name") else "")
        if it.get("facts"):
            label += f"（{it['facts']}）"
        line = f"- {label}：{it['verdict']}——{it['reason']}"
        if it.get("reason_code"):
            line += f"（{it['reason_code']}）"
        lines.append(line)
    calc = step["calc"]
    if calc:
        terms = calc["terms"]
        if terms and all("weight" in t and "coef" in t for t in terms):
            expr = " + ".join(f"{t['name']} {_fmt(t['weight'])}×{float(t['coef']):.1f}（{_fmt(t['value'])}）" for t in terms)
            prefix = f"{calc['target_id']} = " if calc.get("target_id") else ""
            lines.append(f"{prefix}{expr} = {_fmt(calc['result'])}{calc.get('unit', '')}")
        elif calc.get("expr"):
            lines.append(f"{calc['expr']}{calc.get('unit', '')}")
        elif terms:
            lines.append("；".join(f"{t['name']} {_fmt(t['value'])}" for t in terms) + f"，结果 {_fmt(calc['result'])}{calc.get('unit', '')}")
        for c in calc.get("checks", []):
            lines.append(f"- {c['id']}：{c['expr']} {'✓' if c['pass'] else '✗'}")
        cmp_ = calc.get("compare")
        if cmp_:
            if cmp_["status"] == "无次优":
                lines.append("次优：无")
            else:
                lines.append(f"次优：{cmp_.get('runner_up_id')}，{_fmt(cmp_.get('runner_up_score'))} 分，分差 {_fmt(cmp_.get('gap'))}，{cmp_['status']}")
    lines.append(step["conclusion"])
    return "\n".join(lines)


def render_reasoning(cot):
    return "\n".join(render_step(s) for s in cot["steps"])


def render_train(sample, mode="inline", tpl=None):
    """Annotation Sample → Train Sample。inline：思维链在 <think>，答案在 <answer>；field：思维链在 reasoning_content，content 只放答案 JSON。"""
    tpl = tpl or templates()[sample["task_type"]]
    think = render_reasoning(sample["reasoning_content"])
    # field 模式没有 <think> / <answer> 标签，提示词不能再要求标签（有 system_prompt_field 就用它）
    system = tpl.get("system_prompt_field", tpl["system_prompt"]) if mode == "field" else tpl["system_prompt"]
    answer = json.dumps(sample["content"], ensure_ascii=False, indent=2)
    if mode == "inline":
        assistant = {"role": "assistant", "content": f"<think>\n{think}\n</think>\n<answer>\n{answer}\n</answer>"}
    elif mode == "field":
        assistant = {"role": "assistant", "reasoning_content": think, "content": answer}
    else:
        raise ValueError("mode 只能是 inline 或 field")
    return {"sample_id": sample["sample_id"], "task_type": sample["task_type"], "protocol_version": sample["protocol_version"], "render_mode": mode,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(sample["input"], ensure_ascii=False, separators=(",", ":"))},
                         assistant]}


def new_sample(task, inp=None, sample_id=None):
    tpl = templates()[task]
    return {"sample_id": sample_id or f"{task}_000000", "task_type": task, "protocol_version": f"{task}/{registry()['registry_version']}",
            "input": inp or {},
            "reasoning_content": {"cot_version": "1.0", "template_id": tpl["template_id"],
                                  "steps": [{"no": s["no"], "key": s["key"], "name": s["name"], "evidence": [], "items": [], "calc": None, "conclusion": ""}
                                            for s in tpl["steps"]]},
            "content": {k: None for k in tpl["answer_schema"].get("required", [])},
            "meta": {"annotator_id": "", "reviewer_id": None, "review_status": "draft", "data_flags": []}}


# ---------------------------------------------------------------- 质检
def _validator(sch):
    import jsonschema
    return jsonschema.Draft202012Validator(sch)


def _schema_errors(sch, obj, prefix=""):
    out = []
    for e in sorted(_validator(sch).iter_errors(obj), key=lambda e: list(e.path)):
        msg = e.message[:160]
        if e.validator in ("maxLength", "minLength") and isinstance(e.instance, str):  # 长文本截断后看不出是字数问题：只报字数
            msg = f"{len(e.instance)} 字（{'上限' if e.validator == 'maxLength' else '下限'} {e.validator_value}）is too {'long' if e.validator == 'maxLength' else 'short'}"
        out.append(f"{prefix}结构错误 @ {'/'.join(str(p) for p in e.path) or '(根)'}: {msg}")
    return out


def _all_evidence(cot):
    for s in cot["steps"]:
        for e in s["evidence"]:
            yield s["no"], e
        for it in s["items"]:
            for e in it.get("evidence", []):
                yield s["no"], e


def cover_items(inp, paths):
    """逐项覆盖的对象：items_cover 是一个路径或路径列表（REC：上游可售列表 + 携程票种）；输入里没有的可选数组（没挂票种）算空。"""
    out = []
    for ref in [paths] if isinstance(paths, str) else paths:
        if ref.split("[")[0].split(".")[0] not in inp:
            continue
        out += resolve(inp, ref)
    return out


def check_template(sample, tpl):
    """第 2 层：步骤与模板一致、必填构件、字段引用回查、逐项覆盖、答案 schema（+ 工作台：input_schema）。"""
    errs, warns = [], []
    cot, inp = sample["reasoning_content"], sample["input"]
    if tpl["status"] != "confirmed":
        warns.append(f"{sample['task_type']} 模板为 draft，步骤待客户确认")
    if cot["template_id"] != tpl["template_id"]:
        errs.append(f"template_id 应为 {tpl['template_id']}")
    if not sample["protocol_version"].startswith(sample["task_type"] + "/"):
        errs.append("protocol_version 前缀与 task_type 不一致")
    if tpl.get("input_schema"):
        errs += _schema_errors(tpl["input_schema"], inp, "输入")
    steps, tsteps = cot["steps"], tpl["steps"]
    if len(steps) != len(tsteps):
        errs.append(f"步骤数应为 {len(tsteps)}，实际 {len(steps)}")
    for s, t in zip(steps, tsteps):
        tag = f"第 {t['no']} 步"
        if (s["no"], s["key"], s["name"]) != (t["no"], t["key"], t["name"]):
            errs.append(f"{tag} 应为 no={t['no']} key={t['key']} name={t['name']}")
            continue
        for part in t.get("require", []):
            if part == "calc" and sample["content"].get("decision") == "没有推荐":
                continue  # 全部否决 / 不匹配时没有可打分的候选（REC 规则「无推荐也是答案」）
            if not s[part]:
                errs.append(f"{tag}「{t['name']}」缺少 {part}")
        if len(s["evidence"]) < t.get("min_evidence", 0):
            errs.append(f"{tag} 字段引用至少 {t['min_evidence']} 条")
        if "verdicts" in t:
            for it in s["items"]:
                if it["verdict"] not in t["verdicts"]:
                    errs.append(f"{tag} {it['target_id']} 结论「{it['verdict']}」不在 {t['verdicts']}")
                if it["verdict"] == t.get("negative_verdict"):
                    codes = tpl["reason_codes"]["veto"] + tpl["reason_codes"]["soft"]
                    if codes and it.get("reason_code") not in codes:
                        errs.append(f"{tag} {it['target_id']} 归因码缺失或不在枚举内")
                    if t.get("item_evidence_required") and not it.get("evidence"):
                        errs.append(f"{tag} {it['target_id']} 否定结论必须带字段引用")
        if "items_cover" in t:
            try:
                xs = cover_items(inp, t["items_cover"])
                # item_id：按几个键依次认编号（REC：ticket_id，没有票 ID 的用 product_id）
                expect = {item_key(x, t["item_id"]) for x in xs} if t.get("item_id") else {str(x) for x in xs}
            except RefError as e:
                errs.append(f"{tag} 覆盖路径无法解析: {e}")
                expect = None
            if expect is not None:
                got = [it["target_id"] for it in s["items"]]
                if len(got) != len(set(got)):
                    errs.append(f"{tag} 有重复的 target_id")
                if set(got) != expect:
                    errs.append(f"{tag} 未逐项覆盖：缺 {sorted(expect - set(got))}，多 {sorted(set(got) - expect)}")
    for no, e in _all_evidence(cot):
        try:
            real = resolve(inp, e["ref"])
        except RefError as ex:
            errs.append(f"第 {no} 步引用 {e['ref']} 无法回查: {ex}")
            continue
        if not same_value(real, e["value"]):
            errs.append(f"第 {no} 步引用 {e['ref']} 的值 {e['value']!r} 与输入 {real!r} 不一致")
    errs += _schema_errors(tpl["answer_schema"], sample["content"], "答案")
    return errs, warns


# ---- 第 3 层：REC（客户 PPT 第 24~27 页 + 协议第 5 节）
REC_BANNED = ["第一", "唯一", "独家", "顶级", "限时", "仅剩", "抢光", "名额有限", "史上", "全网", "错过再等", "手慢无"]
# 「最」只拦绝对化搭配：最便宜 / 最低价 / 最美 / 最好……；「最晚入园」「最怕」是事实或叙述，不拦
REC_ABSOLUTE = re.compile(r"最(便宜|低价?|划算|美|好|佳|全|强|优|热门?|火|大|值|棒|受欢迎|超值)|最后\d*(张|个|名|份|天)")
REC_PROFILE_LEAK = ["价格敏感", "会员等级", "V1", "V2", "V3", "画像", "标签"]
REC_CTA = ["加入行程", "下单", "点击", "预订", "购买", "立即", "现在就", "加购"]
REC_RULE_WORDS = ["无需取票", "免取票", "无忧退", "随时退", "未使用可退", "免费退", "携程优惠", "随买随用", "电子票", "无需预约", "免预约"]
REC_AGE_UNKNOWN = re.compile(r"未登记|没登记|没有登记|未填|无法核对|无法确认|不能确认|无法判断|不详|未知|不清楚|没法核对")
REC_NONE_GUIDE = ["基础票", "门票", "下次", "再来", "改天", "下回"]  # 没有推荐时话术要引导买基础票或下次再来
REC_COEF = {"客群": {1.0, 0.6}, "痛点": {1.0, 0.5, 0.0}}


def rec_stock_coef(stock):
    return 1.0 if stock >= 500 else 0.85 if stock >= 100 else 0.7 if stock >= 1 else 0.0


def rec_price_coef(price, sensitivity, on_sale):
    """价格系数（协议 5.4）：敏感度低 1.0；中：不高于在售中位价 1.0，否则 0.7；高：在售最低价 1.0，不高于中位价 0.7，否则 0.4。在售 = 库存 > 0。"""
    if sensitivity not in ("中", "高") or not on_sale:
        return 1.0
    xs = sorted(on_sale)
    n = len(xs)
    median = xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2
    if sensitivity == "中":
        return 1.0 if price <= median else 0.7
    return 1.0 if price <= xs[0] else 0.7 if price <= median else 0.4


# 修订 1.2.2（2026-12）：上游同行人数按实名游客汇总，一张「1大1小」这类多人票带进来的人可能没登记（人数偏少、儿童没有年龄）；
# 触发票（trigger_product）就是本次已购的票：按票名算票面人数，和画像同行人数逐项取大；核销 / 已购 / 预定后，同行里有的那类人
# （成人 / 儿童 / 长者），同园的普通入园票一律算已含（已含权益）——同行按整笔订单统计，触发票只是订单里 idx 最小那位的票，
# 订单里其他人的票 raw 里看不到，不能按触发票的票面人数判断谁还没票。
# 不算同一权益的（照常打分）：附加项目（夜场、演出、讲解、餐饮、索道……）；升级票（套票、联票、通票，或费用包含里有附加项目的票，
# 客户示例里已买成人大门票仍推「含门票 + 儿童讲解 + 手工」的亲子研学套票）。
REC_BOUGHT_EVENTS = ("核销", "已购", "预定", "预订", "购买")
REC_ADDON = re.compile(r"夜场|夜游|演出|表演|讲解|导览|餐|索道|缆车|观光车|小火车|游船|船票|漂流|温泉|住宿|酒店|停车|寄存|年卡|次卡|研学|手工")
REC_UPGRADE = re.compile(r"套票|联票|通票|一票通|全景")
REC_ADMISSION = re.compile(r"门票|入园|大门|首道")  # 附加项目的票名里写明含门票的，也含入园
# 话术不写同行人数：上游人数可能按票数算、不准，写出来也是暴露画像
REC_COMPANION_LEAK = re.compile(r"\d+\s*(名|位|个)\s*(儿童|孩子|小孩|小朋友|老人|长者|成人|大人)|\d+\s*大\s*\d+\s*小|独自一人|一个人出行|独自出行")
REC_KINDS = (("adult", "成人"), ("child", "儿童"), ("elder", "长者"))
# 写明「16:00后入园」这类入园时间的夜场票只是晚入园的门票（携程「冰雪季夜场票(16:00后入园)」）：全天入园票的订单已含，按已含权益排除；
# 没写入园时间的夜场（演出、活动场次）仍是附加项目，照常打分。「不限人群 / 单人票」的入园票：同行里有人就算已含
REC_NIGHT_ENTRY = re.compile(r"(\d{1,2}[:：]\d{2}|\d{1,2}\s*点)\s*(以?后|之后)入园")
REC_ANYONE = ("不限人群", "单人票", "可选人群")
REC_GENERIC_GROUP = ("全客群", "不限人群", "可选人群", "不限")  # 协议 5.4：泛化客群，客群系数 0.6
REC_PERSON_GROUP = ("成人", "儿童", "长者", "老人", "学生")  # 产品适配客群里的人群类型（不是游客客群字典里的值）


def rec_ticket_face(name):
    """票名 → 每张票可入园的人 {adult, child, elder, known}：「1大1小」按数字；双人 / 情侣 2 个成人；家庭 / 亲子 / 多人没写数字的未知（known=False）；
    儿童票（含大童 / 中童 / 小童、童票）1 个儿童，老人票 1 个长者；其余（成人、全价、学生、单人……）1 个成人。"""
    n = name or ""
    m = re.search(r"(\d+)\s*大\s*(\d+)\s*小", n)
    if m:
        return {"adult": int(m[1]), "child": int(m[2]), "elder": 0, "known": True}
    if re.search(r"双人|情侣|两人|2人", n):
        return {"adult": 2, "child": 0, "elder": 0, "known": True}
    if re.search(r"家庭|亲子|多人", n):
        return {"adult": 0, "child": 0, "elder": 0, "known": False}
    if re.search(r"儿童|童票|[大中小]童|孩子|学龄前|婴|幼", n):
        return {"adult": 0, "child": 1, "elder": 0, "known": True}
    if re.search(r"老人|长者|老年|敬老", n):
        return {"adult": 0, "child": 0, "elder": 1, "known": True}
    return {"adult": 1, "child": 0, "elder": 0, "known": True}


# 携程票种（ods_prd_scenic_tickets_d_f，2026-12 接入）：REC 是基于历史（raw，原始流水，不改）推荐新票，本景区在携程在售的票种放在标准 JSON 的
# knowledge.scenic_tickets，转成协议样本后是 input.scenic_tickets，和上游可售列表 available_products 一起逐项遍历、打分；推荐它时 recommend 按 rec_products 的映射填（ticket_id 是携程票 ID 字符串，产品名取票组名）。
# 票种表没有余量数字：stock_status「1」在售（库存系数 1.0）；空 = 状态未知，按在售、库存系数 0.85；其他值按售罄（暂定，待数仓确认码值）。
# 门票 / 精选（ticket_type 1、2）按票名判断是不是普通入园票；体验、联票、年卡、套票、夜游、讲解、交通、VIP 是附加项目或升级票。
REC_TICKET_TYPE = {1: "门票", 2: "精选", 3: "体验", 4: "联票", 5: "年卡", 6: "套票", 7: "夜游", 8: "讲解", 9: "交通", 10: "VIP及其他"}
REC_TICKET_KEEP = ("ticket_id", "ticket_type", "ticket_type_name", "ticket_group_name", "ticket_name", "people_type", "suitable_people_desc",
                   "ticket_desc", "ticket_price", "ticket_price_num", "market_price_num", "is_free_flag", "is_main_ticket_flag", "stock_status",
                   "advance_booking_days", "reservation_tag", "refund_tag", "valid_period_tag", "promotion_tags", "included_elements",
                   "product_id", "yearly_sale_count", "fetch_time")
REC_TICKET_INT = ("ticket_type", "is_free_flag", "is_main_ticket_flag", "advance_booking_days", "yearly_sale_count")
REC_TICKET_NUM = ("ticket_price_num", "market_price_num")
REC_TICKET_MAX = 30  # 每个景区最多挂 30 个票种（按主票、年销量排序后截断）


def rec_ticket_row(row):
    """票种表一行（CSV / JSON，值可能全是字符串）→ knowledge.scenic_tickets 的一项：只留推荐要用的字段，空串记 null，
    整数 / 金额字段转数字，ticket_id、product_id、stock_status 是字符串，说明做格式清洗。没有票 ID 或价格的返回 None（没法锚定）。"""
    out = {}
    for k in REC_TICKET_KEEP:
        v = row.get(k)
        v = v.strip() if isinstance(v, str) else v
        if v in ("", None):
            v = None
        elif k in REC_TICKET_INT:
            try:
                v = int(float(v))
            except (TypeError, ValueError):
                v = None
        elif k in REC_TICKET_NUM:
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = None
        elif k in ("ticket_id", "product_id", "stock_status"):
            v = str(v)
        elif k == "ticket_desc" and isinstance(v, str):
            v = clean_desc(v)
        out[k] = v
    if out["ticket_price_num"] is None and out["is_free_flag"] == 1:
        out["ticket_price_num"] = 0.0
    if not out["ticket_id"] or out["ticket_price_num"] is None or not out["ticket_name"]:
        return None
    return out


def rec_tickets_for(raws, rows):
    """按 scenic.scenic_id 给每条 REC 原始请求找携程票种（ID 对不上可能不是同一个景区，不找）。raw 是原始流水，不改；
    票种放在标准 JSON 的 knowledge.scenic_tickets（转协议样本时并进 input.scenic_tickets）。
    同名同人群同价同类的票只留一个，每个景区最多 REC_TICKET_MAX 个。返回与 raws 一一对应的票种列表；None = 票种表里没有这个景区。"""
    by_id = {}
    for r in rows:
        sid = str(r.get("scenic_id") or "").strip()
        if sid:
            by_id.setdefault(sid, []).append(r)
    out = []
    for raw in raws:
        sid = str((raw.get("scenic") or {}).get("scenic_id") or "")
        if sid not in by_id:
            out.append(None)
            continue
        seen, ts = set(), []
        cand = sorted(by_id[sid], key=lambda r: (-(int(float(r.get("is_main_ticket_flag") or 0))), -(int(float(r.get("yearly_sale_count") or 0)))))
        for r in cand:
            t = rec_ticket_row(r)
            if not t:
                continue
            dk = (t["ticket_name"], t["people_type"], t["ticket_price_num"], t["ticket_type"], t["ticket_group_name"])
            if dk in seen or any(q["ticket_id"] == t["ticket_id"] for q in ts):
                continue
            seen.add(dk)
            ts.append(t)
        out.append(ts[:REC_TICKET_MAX])
    return out


def rec_ticket_sold_out(t):
    s = t.get("stock_status")
    return s is not None and s != "1"


def rec_products(inp):
    """REC 的全部候选：上游可售列表 available_products 原样，加上携程票种 scenic_tickets 映射成同样的字段——
    product_id 取票种的 product_id，product_name 取票组名（没有取景区名），product_desc 取票种说明，ticket_price 取 ticket_price_num，
    ticket_stock 售罄为 0、在售为 None（票种表没有余量数字），applicable_tourist_group_name 取 people_type，fee_include 取 included_elements；
    另带 source（available_products / scenic_tickets）和票种原行 row。"""
    out = [dict(p, source="available_products") for p in inp.get("available_products") or []]
    scenic = (inp.get("scenic") or {}).get("scenic_name")
    for t in inp.get("scenic_tickets") or []:
        out.append({"product_id": t.get("product_id"), "product_name": t.get("ticket_group_name") or scenic, "product_desc": t.get("ticket_desc"),
                    "ticket_id": t.get("ticket_id"), "ticket_name": t.get("ticket_name"), "ticket_price": t.get("ticket_price_num"),
                    "ticket_stock": 0 if rec_ticket_sold_out(t) else None, "applicable_tourist_group_name": t.get("people_type"),
                    "fee_include": t.get("included_elements"), "source": "scenic_tickets", "row": t})
    return out


def rec_on_sale(p):
    """能推：上游产品余量 > 0；携程票种没标售罄。"""
    return p.get("ticket_stock") is None if p.get("source") == "scenic_tickets" else (p.get("ticket_stock") or 0) > 0


def rec_stock_of(p):
    """库存系数和说明：上游产品按余量分档；携程票种在售 1.0、状态未知 0.85。"""
    if p.get("source") == "scenic_tickets":
        if not rec_on_sale(p):
            return 0.0, f"携程状态 {p['row'].get('stock_status')}，按售罄"
        return (1.0, "携程在售") if p["row"].get("stock_status") == "1" else (0.85, "携程在售状态未知")
    s = p.get("ticket_stock") or 0
    return rec_stock_coef(s), f"余 {s}"


def rec_face_of(p):
    """候选票面人数：携程票种按「人群 + 票名」（people_type 是 成人票 / 亲子票1大1小 / 老人票……），上游产品按票名。"""
    if p.get("source") == "scenic_tickets":
        return rec_ticket_face(f"{p['row'].get('people_type') or ''} {p.get('ticket_name') or ''}")
    return rec_ticket_face(p.get("ticket_name"))


def rec_trigger(inp):
    """本次已购的触发票：trigger_event 是核销 / 已购 / 预定，且 trigger_product 在可售列表里找得到（有票 ID 按票比，没有按产品比）；否则 None。"""
    tp = inp.get("trigger_product")
    if not isinstance(tp, dict) or not any(w in (inp.get("trigger_event") or "") for w in REC_BOUGHT_EVENTS):
        return None
    for p in inp.get("available_products") or []:
        if (str(p.get("ticket_id")) == str(tp["ticket_id"])) if tp.get("ticket_id") is not None else (str(p.get("product_id")) == str(tp.get("product_id"))):
            return p
    return None


def rec_companion(inp):
    """同行结构：画像同行人数和触发票票面人数逐项取大。返回 (人数 {adult, child, elder}, 存疑说明列表)：
    票面人数多于画像、儿童人数多于登记的年龄个数，都说明人数可能是按票数推的，要在 meta.data_flags 上报。"""
    up = inp.get("user_profile") or {}
    g = {"adult": up.get("companion_adult_num") or 0, "child": up.get("companion_child_num") or 0, "elder": up.get("companion_elder_num") or 0}
    probs = []
    tp = rec_trigger(inp)
    if tp:
        f = rec_ticket_face(tp.get("ticket_name"))
        more = [f"{zh} {f[k]}（画像 {g[k]}）" for k, zh in REC_KINDS if f["known"] and f[k] > g[k]]
        if more:
            probs.append(f"本次已购「{tp.get('ticket_name')}」票面可入园 " + "、".join(more) + "，画像同行人数偏少")
            g = {k: max(g[k], f[k]) if f["known"] else g[k] for k in g}
    ages = up.get("companion_child_age") or []
    if g["child"] > len(ages):
        probs.append(f"同行儿童 {g['child']} 人只登记了 {len(ages)} 个年龄，儿童人数可能按票面推算，年龄限制没法核对")
    return g, probs


def rec_extra(p):
    """附加项目或升级票（不是普通入园票）：票名、产品名命中附加项目 / 套票联票，或费用包含里有附加项目。"""
    if p.get("source") == "scenic_tickets" and (p["row"].get("ticket_type") or 1) not in (1, 2):
        return True  # 携程票种：体验、联票、年卡、套票、夜游、讲解、交通、VIP
    name = f"{p.get('ticket_name') or ''} {p.get('product_name') or ''}"
    return bool(REC_ADDON.search(name) or REC_UPGRADE.search(name) or REC_ADDON.search(p.get("fee_include") or ""))


def rec_night_entry(p):
    """晚入园的夜场门票：票名、产品名（携程票种是票组名）写明「X点后入园」，不是套票联票，也没有费用包含。"""
    name = f"{p.get('ticket_name') or ''} {p.get('product_name') or ''}"
    return bool(REC_NIGHT_ENTRY.search(name)) and not REC_UPGRADE.search(name) and not p.get("fee_include")


def rec_joint_here(inp, p):
    """含本景区门票的多景区联票（「长沙海底世界门票+长沙世界之窗门票」）：已购本景区全天入园时其中一半重复，按「已含权益」排除（客户口径）。
    只认名称里有本景区名、又是「A门票+B门票」这种多个景区组合的；同园的全景联票 / 通票、门票加讲解手工的套票照常打分（PPT 示例推了含门票的研学套票）。"""
    here = re.sub(r"(风景名胜区|风景区|旅游区|景区)$", "", str((inp.get("scenic") or {}).get("scenic_name") or "").strip())
    if len(here) < 2:
        return False
    for name in (p.get("ticket_name"), p.get("product_name"), (p.get("row") or {}).get("ticket_group_name")):
        parts = re.split(r"[+＋]", str(name or ""))  # 「+」两边：一边是本景区，另一边是别的景区的门票（「门票+儿童讲解」不算）
        if len(parts) > 1 and any(here in x for x in parts) and any(here not in x and re.search(r"门票|入园", x) for x in parts):
            return True
    return False


def rec_addon_only(p):
    """只有附加项目（夜场、游船……），不含入园、也不是套票联票。"""
    name = f"{p.get('ticket_name') or ''} {p.get('product_name') or ''}"
    return bool(REC_ADDON.search(name)) and not (REC_ADMISSION.search(name) or REC_UPGRADE.search(name))


def rec_covered(inp):
    """核销 / 已购 / 预定后已含权益的产品：触发票含入园（不是只有附加项目）时，是候选票面上每类人同行里都有的同园普通入园票（不是附加项目、升级票），
    人数不比：同行按整笔订单统计，订单里其他人的票 raw 里看不到；触发票只有附加项目时，是名称里含同一个附加项目、又不是套票联票的产品。
    返回 {产品编号: 触发票}。"""
    tp = rec_trigger(inp)
    if not tp:
        return {}
    tname = f"{tp.get('ticket_name') or ''} {tp.get('product_name') or ''}"
    g, _ = rec_companion(inp)
    out = {}
    if rec_addon_only(tp):
        # 只买了夜场、游船这类附加项目：白天入园票不算已含；名称里含同一个附加项目的（游船票 → 游船票+景区交通）算已含（客户 PPT「已购产品不再推」），
        # 套票 / 联票 / 通票照常打分（PPT 示例：已买门票，联票不按已含权益排除）
        same = set(REC_ADDON.findall(tname))
        for p in rec_products(inp):
            name = f"{p.get('ticket_name') or ''} {p.get('product_name') or ''}"
            if item_key(p) != item_key(tp) and not REC_UPGRADE.search(name) and same & set(REC_ADDON.findall(name)):
                out[item_key(p)] = tp
        return out
    for p in rec_products(inp):
        if item_key(p) != item_key(tp) and rec_joint_here(inp, p):
            out[item_key(p)] = tp
            continue
        if item_key(p) == item_key(tp) or (rec_extra(p) and not rec_night_entry(p)):
            continue
        if p.get("source") == "scenic_tickets" and (p["row"].get("people_type") or "") in REC_ANYONE:
            if any(g.values()):
                out[item_key(p)] = tp
            continue
        f = rec_face_of(p)
        kinds = [k for k, _ in REC_KINDS if f[k]]
        if f["known"] and kinds and all(g[k] >= 1 for k in kinds):
            out[item_key(p)] = tp
    return out


def rec_amounts(p):
    """话术里能写的金额：这个候选的票价，和说明 / 费用包含里写的金额。"""
    text = (p.get("product_desc") or "") + (p.get("fee_include") or "")
    return {float(p["ticket_price"])} | {float(x) for x in re.findall(r"(\d+(?:\.\d+)?)元", text)}


def check_rec(sample, tpl):
    errs, warns = [], []
    inp, ans = sample["input"], sample["content"]
    steps = {s["key"]: s for s in sample["reasoning_content"]["steps"]}
    if not {"traverse", "exclusion", "score"} <= set(steps) or not isinstance(inp.get("available_products"), list):
        return errs, warns
    prods = {item_key(p): p for p in rec_products(inp)}  # 上游可售列表 + 携程票种
    bought = inp.get("purchased_products") or []
    bought_t = {str(b.get("ticket_id")) for b in bought if b.get("ticket_id") is not None}
    bought_p = {str(b.get("product_id")) for b in bought if b.get("ticket_id") is None}
    # 重复消费：有票 ID 按票比；已购订单没写票 ID 的按产品比
    purchased = {k for k, p in prods.items() if str(p.get("ticket_id")) in bought_t or str(p.get("product_id")) in bought_p}
    trig = rec_trigger(inp)  # 1.2.2：触发票就是本次已购
    if trig:
        purchased.add(item_key(trig))
    covered = rec_covered(inp)
    items = {it["target_id"]: it for it in steps["traverse"]["items"]}
    yes = [i for i in items.values() if i["verdict"] == "推"]
    no = [i for i in items.values() if i["verdict"] == "不推"]
    for i in no:  # 年龄 / 身高没登记只是没法核对，不是不符：不能拿来一票否决（照常打分，话术提醒以说明为准）
        if i.get("reason_code") == "年龄不符" and REC_AGE_UNKNOWN.search(str(i.get("reason") or "")):
            errs.append(f"{i['target_id']} 判「年龄不符」的理由是年龄 / 身高没登记、无法核对：没登记不算不符，不能一票否决，要照常打分")
    for tid, p in prods.items():
        it = items.get(tid)
        if not it:
            continue
        if not rec_on_sale(p) and it["verdict"] != "不推":
            errs.append(f"{tid} 库存为 0 却未排除" if p.get("source") != "scenic_tickets" else f"{tid} 携程票种不可售（stock_status {p['row'].get('stock_status')}）却未排除")
        if tid in purchased and it["verdict"] != "不推":
            errs.append(f"{tid} 已购却未排除（重复消费）")
        elif tid in covered and it["verdict"] != "不推":
            errs.append(f"{tid} 是含本景区门票的联票，本次已购「{covered[tid].get('ticket_name')}」已含本景区入园，应按「已含权益」排除"
                        if rec_joint_here(inp, p) and not rec_addon_only(covered[tid]) else
                        f"{tid} 是晚入园的夜场门票，本次已购「{covered[tid].get('ticket_name')}」是全天入园票，应按「已含权益」排除"
                        if rec_night_entry(p) else
                        f"{tid} 是同园的普通入园票，本次已购「{covered[tid].get('ticket_name')}」的订单已含同行这些人的入园，应按「已含权益」排除"
                        if not rec_addon_only(covered[tid]) else
                        f"{tid} 含本次已购「{covered[tid].get('ticket_name')}」的同一个项目，应按「已含权益」排除（已购产品不再推）")
    if len(prods) >= 3 and len(no) < 2:
        errs.append("至少需排除 2 个产品")
    concl3 = steps["exclusion"]["conclusion"]
    for it in no:
        if it["target_id"] not in concl3 or (it.get("reason_code") and it["reason_code"] not in concl3):
            errs.append(f"第 3 步未归入 {it['target_id']}（{it.get('reason_code')}）")
    rcm = ans.get("recommend")
    if ans.get("decision") == "推荐":
        if not rcm or len(yes) != 1 or yes[0]["target_id"] != item_key(rcm):
            errs.append("必须有且仅有 1 个「推」，且与 content.recommend 一致")
        else:
            p = prods.get(item_key(rcm))
            if not p:
                errs.append("推荐品不在库存列表内")
            else:
                if not rec_on_sale(p):
                    errs.append("推荐品库存为 0" if p.get("source") != "scenic_tickets" else "推荐的携程票种不可售")
                if p.get("product_id") != rcm.get("product_id"):
                    errs.append("推荐品 product_id 不匹配")
                if p.get("product_name") != rcm.get("product_name") or p.get("ticket_name") != rcm.get("ticket_name"):
                    errs.append("推荐品名称与库存不一致")
                if not same_value(p.get("ticket_price"), rcm.get("price_anchor")):
                    errs.append("价格锚点与列表价不一致")
    else:
        if rcm is not None or yes:
            errs.append("没有推荐时 recommend 须为 null，第 2 步不得有「推」")
        if ans.get("runner_up") is not None:
            errs.append("没有推荐时 runner_up 须为 null")
        if not any(w in (ans.get("pitch") or "") for w in REC_NONE_GUIDE):
            errs.append("没有推荐时话术要引导买基础票或下次再来")
        left = [i["target_id"] for i in items.values() if i.get("reason_code") not in tpl["reason_codes"]["veto"]]
        if left:  # 客户口径：一定要给一个推荐，只有候选全被一票否决才能「没有推荐」
            errs.append(f"{'、'.join(left[:6])} 没被一票否决，不能「没有推荐」：必须推一个，分数相近时按画像选最合适的")

    calc = steps["score"]["calc"]
    if ans.get("decision") == "推荐" and calc and rcm:
        tterms = next(t for t in tpl["steps"] if t["key"] == "score")["calc_terms"]
        if [(t["name"], t.get("weight")) for t in calc["terms"]] != [(t["name"], t["weight"]) for t in tterms]:
            errs.append("第 4 步评分维度或权重与模板不一致（客群40/痛点30/库存15/价格15）")
        for t in calc["terms"]:
            if "coef" in t and "weight" in t and abs(t["weight"] * t["coef"] - t["value"]) > 0.01:
                errs.append(f"第 4 步「{t['name']}」{t['weight']}×{t['coef']} ≠ {t['value']}")
        total = sum(t["value"] for t in calc["terms"])
        if not isinstance(calc["result"], (int, float)) or abs(total - calc["result"]) > 0.01:
            errs.append(f"第 4 步总分应为 {total:g}")
        if calc.get("target_id") != item_key(rcm):
            errs.append("第 4 步评分对象与推荐品不一致")
        if not same_value(calc["result"], rcm.get("score")):
            errs.append("content.recommend.score 与第 4 步总分不一致")
        # 工作台：系数分档回查（库存、价格可由输入算出）
        p = prods.get(item_key(rcm))
        coef = {t["name"]: t.get("coef") for t in calc["terms"]}
        for name, allowed in REC_COEF.items():
            if name in coef and coef[name] not in allowed:
                errs.append(f"第 4 步「{name}」系数 {coef[name]} 不在分档 {sorted(allowed, reverse=True)} 内")
        if p:
            grp = str(p.get("applicable_tourist_group_name") or "").strip()
            vgrp = str((inp.get("user_profile") or {}).get("visitor_group_name") or "").strip()
            if grp in REC_GENERIC_GROUP and "客群" in coef and coef["客群"] != 0.6:
                errs.append(f"第 4 步「客群」系数应为 0.6（推荐的票适用人群「{grp}」是泛化客群，协议 5.4：完全一致 1.0、泛化 0.6）")
            elif p.get("source") != "scenic_tickets" and grp and vgrp and grp not in REC_GENERIC_GROUP + REC_PERSON_GROUP and grp != vgrp:
                errs.append(f"推荐品适配客群「{grp}」和游客客群「{vgrp}」不一致：协议 5.4 客群只有完全一致 1.0、泛化 0.6 两档，明确不一致的按「客群不符」排除，换一个推荐")
            want, why = rec_stock_of(p)
            if "库存" in coef and coef["库存"] != want:
                errs.append(f"第 4 步「库存」系数应为 {want}（{why}：余量 ≥500 → 1.0，100~499 → 0.85，1~99 → 0.7；携程票种在售 1.0、状态未知 0.85）")
            on_sale = [q["ticket_price"] for q in prods.values() if rec_on_sale(q)]
            want = rec_price_coef(p.get("ticket_price"), (inp.get("user_profile") or {}).get("price_sensitivity"), on_sale)
            if "价格" in coef and coef["价格"] != want:
                errs.append(f"第 4 步「价格」系数应为 {want}（敏感度 {(inp.get('user_profile') or {}).get('price_sensitivity')}，"
                            f"¥{p.get('ticket_price'):g}，在售最低 ¥{min(on_sale):g}）")
        cmp_, ru = calc.get("compare"), ans.get("runner_up")
        if not cmp_:
            errs.append("第 4 步缺少次优对比 compare")
        elif cmp_["status"] == "无次优":
            if ru is not None:
                errs.append("无次优时 runner_up 须为 null")
        else:
            if ru is None or item_key(ru) != cmp_.get("runner_up_id"):
                errs.append("runner_up 与第 4 步次优不一致")
            elif cmp_.get("runner_up_id") in items and items[cmp_["runner_up_id"]]["verdict"] == "不推" \
                    and items[cmp_["runner_up_id"]].get("reason_code") in tpl["reason_codes"]["veto"]:
                errs.append("次优只能在未被否决的产品里选")
            gap = calc["result"] - (cmp_.get("runner_up_score") or 0)
            if cmp_.get("gap") is None or abs(gap - cmp_["gap"]) > 0.01:
                errs.append(f"分差应为 {gap:g}")
            elif (cmp_["gap"] < 10) != (cmp_["status"] == "接近"):
                errs.append("分差 <10 须标「接近」，≥10 标「正常」")
            elif ru and (not same_value(ru.get("gap"), cmp_["gap"]) or not same_value(ru.get("score"), cmp_.get("runner_up_score"))):
                errs.append("runner_up 的 score / gap 与第 4 步 compare 不一致")

    pitch = ans.get("pitch") or ""
    for w in REC_BANNED:
        if w in pitch:
            errs.append(f"话术含绝对化/虚构稀缺用语: {w}")
    hit = REC_ABSOLUTE.search(pitch)
    if hit:
        errs.append(f"话术含绝对化/虚构稀缺用语: {hit.group(0)}")
    for w in REC_PROFILE_LEAK:
        if w in pitch:
            errs.append(f"话术暴露画像字段: {w}")
    bare = pitch  # 票名、产品名是列表原文（如「1大1小亲子票」），不算写同行人数
    for q in sorted((x for p in prods.values() for x in (p.get("ticket_name"), p.get("product_name"), (p.get("row") or {}).get("people_type")) if x),
                    key=len, reverse=True):
        bare = bare.replace(q, "")
    hit = REC_COMPANION_LEAK.search(bare)
    if hit:
        errs.append(f"话术写了同行人数「{hit.group(0)}」：上游同行人数可能按票数推算、不准，也算暴露画像，改成不带人数的说法")
    sentences = [x for x in re.split(r"[。！!？?]", pitch) if x.strip()]
    if not sentences or not any(c in sentences[-1] for c in REC_CTA):
        errs.append("话术最后一句没有行动召唤")
    if ans.get("decision") == "推荐" and rcm and item_key(rcm) in prods:
        p = prods[item_key(rcm)]
        own = re.sub(r"\s", "", json.dumps(p, ensure_ascii=False))
        for w in REC_RULE_WORDS:  # 票务规则只能写推荐这张票自己说明里有的，别串用其他票的
            if w in re.sub(r"\s", "", pitch) and w not in own:
                errs.append(f"话术写了「{w}」，但推荐的票自己的说明里没有：票务规则只写这张票说明里有的，不要串用其他票的")
        for num in re.findall(r"(\d+(?:\.\d+)?)\s*元", pitch):
            if float(num) not in rec_amounts(p):
                errs.append(f"话术金额 {num} 元与列表价/说明不一致")
        if f"{p['ticket_price']:g}" not in pitch:
            warns.append("话术未出现价格锚点")
    elif ans.get("decision") == "没有推荐":  # 引导买基础票时可以写票价，但要是候选里某张票的价格或说明里的金额
        ok = set().union(*(rec_amounts(p) for p in prods.values())) if prods else set()
        for num in re.findall(r"(\d+(?:\.\d+)?)\s*元", pitch):
            if float(num) not in ok:
                errs.append(f"话术金额 {num} 元不是候选票价，也不在说明里")
    flags = sample["meta"].get("data_flags") or []
    flagged = {(f.get("code"), f.get("target_id")) for f in flags}
    _, probs = rec_companion(inp)
    if probs and not any(f.get("code") in ("数据矛盾", "字段缺失") and "同行" in (f.get("note") or "") for f in flags):
        errs.append("同行人数存疑没上报：" + "；".join(probs) + "。在 meta.data_flags 上报「数据矛盾」，note 写明同行人数怎么存疑")
    if calc and any("平均票价" in (t.get("basis") or "") or "avg_ticket_price" in (t.get("basis") or "") for t in calc.get("terms") or []):
        warns.append("第 4 步用了平均票价：avg_ticket_price 上游混入了未支付订单，价格维度只按 price_sensitivity 分档")
    for tid, p in prods.items():
        if p.get("desc_truncated") and ("说明截断", tid) not in flagged:
            warns.append(f"{tid} 说明被截断，meta.data_flags 没有上报「说明截断」")
    return errs, warns



# ---- 提速：程序能定的先填好，机械计算由程序重算（skill new_sample.py 预填、validate.py --fix 修正，标注员 / 模型只写要判断的）
def _std_ref(p, field):
    """候选的标准 JSON 证据：上游产品 type raw，携程票种 type knowledge；ref 用筛选路径。"""
    if p.get("source") == "scenic_tickets":
        return {"type": "knowledge", "ref": f"scenic_tickets[ticket_id={p['ticket_id']}].{field}", "quote": _quote(p["row"].get(field))}
    key = "ticket_id" if p.get("ticket_id") is not None else "product_id"
    return {"type": "raw", "ref": f"available_products[{key}={p[key]}].{field}", "quote": _quote(p.get(field))}


def _quote(v):
    return "" if v is None else str(v)


def rec_prefill(inp):
    """第 ② 步逐项结论的预填：按候选顺序（上游可售列表在前、携程票种在后）每个候选一项；程序能定的一票否决直接写好——
    本次已购的触发票「重复消费」、同行已含的入园票 / 同一附加项目「已含权益」、库存 0 或携程不可售「售罄」、
    票面只给同行里没有的那类人用的入园票（同行没有长者的老人票）「客群不符」；其余只填编号、名称、价格库存，
    verdict / reason 留空给标注员（模型）判断。inp 是 clean_rec_input 的结果（带 scenic_tickets）。返回 (items, 已定的编号集合)。"""
    trig, covered = rec_trigger(inp), rec_covered(inp)
    g, _ = rec_companion(inp)
    have = "、".join(zh for k, zh in REC_KINDS if g[k]) or "同行的人"
    items, fixed = [], set()
    for p in rec_products(inp):
        k = item_key(p)
        stock = f"余{p['ticket_stock']}" if p.get("source") != "scenic_tickets" else rec_stock_of(p)[1]
        name = f"{p.get('product_name') or ''}·{p.get('ticket_name') or ''}".strip("·")
        it = {"target_id": k, "target_name": name, "facts": f"¥{p['ticket_price']:g} / {stock}", "verdict": "", "reason": "", "evidence": []}
        if trig and k == item_key(trig):
            it.update(verdict="不推", reason_code="重复消费", reason=f"本次{inp.get('trigger_event') or '已购'}的就是这张票，已购不再推",
                      evidence=[{"type": "raw", "ref": "trigger_product.ticket_id", "quote": _quote((inp.get("trigger_product") or {}).get("ticket_id"))}])
        elif not rec_on_sale(p):
            it.update(verdict="不推", reason_code="售罄", reason="库存为 0" if p.get("source") != "scenic_tickets" else "携程票种不可售",
                      evidence=[_std_ref(p, "ticket_stock" if p.get("source") != "scenic_tickets" else "stock_status")])
        elif k in covered:
            t = covered[k]
            why = (f"含本次已购「{t.get('ticket_name')}」的同一个项目，已购产品不再推" if rec_addon_only(t)
                   else f"含本景区门票的联票，本次已购「{t.get('ticket_name')}」已含本景区入园，联票里这部分重复" if rec_joint_here(inp, p)
                   else f"晚入园的夜场门票，本次已购「{t.get('ticket_name')}」是全天入园，已含" if rec_night_entry(p)
                   else f"同园入园票，本次已购「{t.get('ticket_name')}」的订单已含{have}的入园")
            joint = rec_joint_here(inp, p) and not rec_addon_only(t)
            it.update(verdict="不推", reason_code="已含权益", reason=why,
                      evidence=[{"type": "raw", "ref": "trigger_product.ticket_id", "quote": _quote((inp.get("trigger_product") or {}).get("ticket_id"))},
                                _std_ref(p, "ticket_name" if joint or p.get("source") != "scenic_tickets" else "people_type")]
                      + ([{"type": "raw", "ref": "scenic.scenic_name", "quote": _quote((inp.get("scenic") or {}).get("scenic_name"))}] if joint else []))
        elif not rec_extra(p) and (f := rec_face_of(p))["known"] and [kk for kk, _ in REC_KINDS if f[kk]] \
                and not any(g[kk] for kk, _ in REC_KINDS if f[kk]) \
                and not (p.get("source") == "scenic_tickets" and (p["row"].get("people_type") or "") in REC_ANYONE):
            miss = [(kk, zh) for kk, zh in REC_KINDS if f[kk]]
            it.update(verdict="不推", reason_code="客群不符", reason=f"票面是{'、'.join(zh for _, zh in miss)}的入园票，同行没有{'、'.join(zh for _, zh in miss)}",
                      evidence=[{"type": "raw", "ref": f"user_profile.companion_{kk}_num", "quote": _quote((inp.get("user_profile") or {}).get(f"companion_{kk}_num"))}
                                for kk, _ in miss] + [_std_ref(p, "people_type" if p.get("source") == "scenic_tickets" else "ticket_name")])
        else:
            items.append(it)
            continue
        fixed.add(k)
        items.append(it)
    return items, fixed


REC_CALC_STATUS = ("正常", "接近", "无次优")


def _first(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


def rec_calc_normalize(calc, out):
    """第 ④ 步 calc 的别名写法 → 协议结构（只改字段名和嵌套，不改分数）：维度列表 dimensions / dims / scores → terms，
    维度名 dim / dimension → name；recommend 包一层、candidates / items 列表的取推荐那一项；runner_up 各种写法 → compare。
    没有推荐时骨架留下的空 calc 清成 null。返回 (calc, 改了什么 或 "")。"""
    rcm = out.get("recommend") if isinstance(out.get("recommend"), dict) else None
    terms = calc.get("terms")
    blank = isinstance(terms, list) and all(isinstance(t, dict) and not t.get("name") and t.get("value") is None for t in terms)
    if not rcm and blank:
        return None, "是空占位，没有推荐时不写 calc"
    if isinstance(terms, list) and terms and all(isinstance(t, dict) and set(t) <= {"name", "weight", "coef", "value", "basis"} for t in terms) \
            and set(calc) <= {"target_id", "expr", "terms", "result", "unit", "checks", "compare"} \
            and set(calc.get("compare") or {}) <= {"runner_up_id", "runner_up_score", "gap", "status"}:
        return calc, ""
    want = str(_first(rcm, "ticket_id", "product_id") or "") if rcm else ""
    body = calc
    if isinstance(calc.get("recommend"), dict):
        body = calc["recommend"]
    else:
        for k in ("candidates", "items"):
            lst = calc.get(k)
            if isinstance(lst, list) and lst and all(isinstance(x, dict) for x in lst):
                body = next((x for x in lst if str(_first(x, "target_id", "ticket_id", "product_id")) == want), lst[0])
                break
    dims = next((body[k] for k in ("terms", "dimensions", "dims", "scores") if isinstance(body.get(k), list)), None)
    if dims is None:
        return calc, ""
    new_terms = []
    for t in dims:
        if not isinstance(t, dict):
            return calc, ""
        nt = {"name": str(_first(t, "name", "dim", "dimension") or "")}
        for k in ("weight", "coef", "value"):
            if isinstance(t.get(k), (int, float)) and not isinstance(t.get(k), bool):
                nt[k] = t[k]
        if t.get("basis"):
            nt["basis"] = str(t["basis"])
        nt.setdefault("value", 0)
        new_terms.append(nt)
    res = {"target_id": str(_first(body, "target_id", "ticket_id", "product_id") or _first(calc, "target_id", "ticket_id", "product_id") or want),
           "terms": new_terms}
    total = _first(body, "result", "total", "score")
    res["result"] = total if isinstance(total, (int, float, str)) else 0
    for k in ("expr", "unit", "checks"):
        if k in calc:
            res[k] = calc[k]
    cmp_src = calc.get("compare") if isinstance(calc.get("compare"), dict) else {}
    ru = cmp_src.get("runner_up") if isinstance(cmp_src.get("runner_up"), dict) else calc.get("runner_up") if isinstance(calc.get("runner_up"), dict) else {}
    ru_id = _first(cmp_src, "runner_up_id", "runner_up_ticket_id") or _first(ru, "ticket_id", "target_id", "product_id")
    ru_score = _first(cmp_src, "runner_up_score") if _first(cmp_src, "runner_up_score") is not None else _first(ru, "score")
    gap = _first(cmp_src, "gap") if _first(cmp_src, "gap") is not None else _first(ru, "gap")
    status = next((v for d in (cmp_src, ru) for v in d.values() if v in REC_CALC_STATUS), None) if (cmp_src or ru) else None
    if ru_id is None:
        status = "无次优"
    elif status not in ("正常", "接近"):
        status = "接近" if isinstance(gap, (int, float)) and gap < 10 else "正常"
    res["compare"] = {"runner_up_id": None if ru_id is None else str(ru_id),
                      "runner_up_score": ru_score if isinstance(ru_score, (int, float)) else None,
                      "gap": gap if isinstance(gap, (int, float)) and ru_id is not None else None, "status": status}
    return res, "按协议结构改写（terms / result / compare）"


def rec_autofix(std):
    """REC 标准 JSON 的机械修正（不改判断）：程序能定的一票否决按预填覆盖；第 ④ 步每维 value = 权重×系数、总分 = 求和、
    recommend.score = 总分、分差 = 总分 − 次优分、接近 / 正常按分差、runner_up 的 score / gap 跟第 ④ 步一致；数字字段的 quote 写成原值。
    原地修改，返回改了什么（list[str]）。"""
    if std.get("task") != "REC":
        return []
    raw, kn = std.get("raw") or {}, (std.get("knowledge") or {}).get("scenic_tickets")
    inp = clean_rec_input(raw if kn is None else dict(raw, scenic_tickets=kn))
    steps = (std.get("reasoning") or {}).get("steps") or []
    out, changes = std.get("output") or {}, []
    pre, fixed = rec_prefill(inp)
    pre = {x["target_id"]: x for x in pre}
    if len(steps) > 1 and isinstance(steps[1].get("items"), list):
        for i, it in enumerate(steps[1]["items"]):
            tid = str(it.get("target_id"))
            if tid in fixed and (it.get("verdict"), it.get("reason_code")) != (pre[tid]["verdict"], pre[tid]["reason_code"]):
                changes.append(f"{tid} 按程序判定改为 不推·{pre[tid]['reason_code']}（原 {it.get('verdict')}·{it.get('reason_code')}）")
                steps[1]["items"][i] = dict(pre[tid])
    if len(steps) > 1 and isinstance(steps[1].get("items"), list):
        for it in steps[1]["items"]:
            if isinstance(it, dict) and "reason_code" in it and it["reason_code"] is None:
                del it["reason_code"]  # 推的项不写归因码
    if len(steps) > 2 and isinstance(steps[1].get("items"), list) and isinstance(steps[2].get("content"), str):
        miss = {}
        for it in steps[1]["items"]:  # 第 ③ 步按归因码列全第 ② 步的不推项（只补漏列的，不改已写的）
            if isinstance(it, dict) and it.get("verdict") == "不推":
                tid, code = str(it.get("target_id")), it.get("reason_code") or "其他"
                if tid not in steps[2]["content"] or code not in steps[2]["content"]:
                    miss.setdefault(code, []).append(tid)
        if miss:
            add = "；".join(f"{c}：{'、'.join(ts)}" for c, ts in miss.items())
            steps[2]["content"] = steps[2]["content"].rstrip("。； ") + f"。补列（与第 ② 步一致）——{add}。"
            changes.append(f"第 3 步补列 {add}")
    for s in steps:
        if isinstance(s.get("calc"), dict):
            c, why = rec_calc_normalize(s["calc"], out)
            if why:
                changes.append(f"第 {s.get('no')} 步 calc {why}")
                s["calc"] = c
    for s in steps:  # 写了评分却没写证据：补上四维评分的规则引用（固定写法）
        if isinstance(s.get("calc"), dict) and s["calc"].get("terms") and not s.get("evidence"):
            s["evidence"] = [{"type": "rule", "ref": "REC-四维评分", "quote": "总分 = 客群 40×系数 + 痛点 30×系数 + 库存 15×系数 + 价格 15×系数"}]
            changes.append(f"第 {s.get('no')} 步补上四维评分的规则证据")
    calc = next((s.get("calc") for s in steps if isinstance(s.get("calc"), dict) and s["calc"].get("terms")), None)
    rcm = out.get("recommend") if isinstance(out.get("recommend"), dict) else None
    if calc and rcm:  # 规则能算出来的系数（协议 5.4）：库存、价格按输入算；泛化客群只能 0.6
        prods = rec_products(inp)
        p = next((q for q in prods if item_key(q) == item_key(rcm)), None)
        if p:
            on_sale = [q["ticket_price"] for q in prods if rec_on_sale(q)]
            want = {"库存": rec_stock_of(p)[0], "价格": rec_price_coef(p.get("ticket_price"), (inp.get("user_profile") or {}).get("price_sensitivity"), on_sale)}
            if str(p.get("applicable_tourist_group_name") or "").strip() in REC_GENERIC_GROUP:
                want["客群"] = 0.6
            for t in calc["terms"]:
                w = want.get(t.get("name"))
                if w is not None and t.get("coef") != w:
                    changes.append(f"第 4 步「{t['name']}」系数按规则改为 {w}（原 {t.get('coef')}）")
                    t["coef"] = w
    if calc:
        for t in calc["terms"]:
            if isinstance(t.get("weight"), (int, float)) and isinstance(t.get("coef"), (int, float)):
                v = round(t["weight"] * t["coef"], 2)
                if not isinstance(t.get("value"), (int, float)) or abs(t["value"] - v) > 1e-9:
                    changes.append(f"第 4 步「{t.get('name')}」{t['weight']}×{t['coef']} = {v:g}（原 {t.get('value')}）")
                    t["value"] = v
        total = round(sum(t.get("value") or 0 for t in calc["terms"]), 2)
        if calc.get("result") != total:
            changes.append(f"第 4 步总分 = {total:g}（原 {calc.get('result')}）")
            calc["result"] = total
        rcm = out.get("recommend")
        if isinstance(rcm, dict) and rcm.get("score") != total:
            changes.append(f"recommend.score = {total:g}（原 {rcm.get('score')}）")
            rcm["score"] = total
        cmp_ = calc.get("compare") or {}
        if cmp_.get("runner_up_id") is not None and isinstance(cmp_.get("runner_up_score"), (int, float)):
            gap = round(total - cmp_["runner_up_score"], 2)
            status = "接近" if gap < 10 else "正常"
            if (cmp_.get("gap"), cmp_.get("status")) != (gap, status):
                changes.append(f"分差 = {gap:g}，{status}（原 {cmp_.get('gap')}，{cmp_.get('status')}）")
                cmp_.update(gap=gap, status=status)
            ru = out.get("runner_up")
            if isinstance(ru, dict) and (ru.get("score"), ru.get("gap")) != (cmp_["runner_up_score"], gap):
                changes.append("runner_up 的 score / gap 跟第 4 步一致")
                ru.update(score=cmp_["runner_up_score"], gap=gap)
    for s in steps:
        for e in list(s.get("evidence") or []) + [e for it in s.get("items") or [] for e in it.get("evidence") or []]:
            if isinstance(e.get("quote"), list):  # 数组字段的 quote 写成了数组：按「、」拼成文本，空数组写 []
                e["quote"] = "、".join(str(x) for x in e["quote"]) or "[]"
                changes.append(f"{e.get('ref')} 的 quote 由数组改成文本「{e['quote']}」")
            if e.get("type") not in ("raw", "knowledge") or not isinstance(e.get("quote"), (str, int, float)):
                continue
            src = raw if e["type"] == "raw" or kn is None else dict(raw, scenic_tickets=kn)  # knowledge 引用和 MM4 一样：raw 里没有再找票种
            try:
                val = resolve(src, e["ref"])
            except RefError:
                val = None
            if isinstance(val, str) and isinstance(e["quote"], str) and e["quote"] not in val:  # 原文几段调了顺序 / 换了分隔：换成原文里覆盖这几段的那一整段
                segs = [x for x in re.split(r"\s+", e["quote"].strip()) if x]
                if len(segs) > 1 and all(x in val for x in segs):
                    a, b = min(val.index(x) for x in segs), max(val.index(x) + len(x) for x in segs)
                    changes.append(f"{e['ref']} 的 quote 换成原文「{val[a:b]}」")
                    e["quote"] = val[a:b]
            if isinstance(val, (int, float)) and not isinstance(val, bool) and str(e["quote"]) != str(val):
                try:
                    same = abs(float(str(e["quote"]).replace("元", "").replace("¥", "")) - val) < 1e-9
                except ValueError:
                    same = False
                if same:
                    changes.append(f"{e['ref']} 的 quote 写成原值 {val}")
                    e["quote"] = str(val)
    return changes

TASK_RULES = {"REC": check_rec}


def check(sample, tpls=None):
    """标注样本三层质检 → (errs, warns)；errs 为空才算通过。"""
    errs = _schema_errors(schema("annotation_sample"), sample)
    if errs:
        return errs, []
    tpls = tpls or templates()
    tpl = tpls[sample["task_type"]]
    errs, warns = check_template(sample, tpl)
    rule = TASK_RULES.get(sample["task_type"])
    if rule:
        e3, w3 = rule(sample, tpl)
        errs += e3
        warns += w3
    else:
        warns.append(f"{sample['task_type']} 尚无任务规则，只做了通用检查")
    if sample["meta"]["review_status"] != "approved":
        warns.append(f"review_status={sample['meta']['review_status']}，未审核通过不会被渲染")
    return errs, warns


def check_train(t):
    return _schema_errors(schema("train_sample"), t)


def render_all(samples, mode="inline", include_unapproved=False, log=print):
    """只渲染质检通过且 review_status=approved 的样本；渲染结果再按 train_sample.schema 校验一遍。"""
    tpls, out = templates(), []
    for s in samples:
        sid = s.get("sample_id")
        errs, _ = check(s, tpls)
        if errs:
            log(f"[跳过] {sid}：质检未通过（{len(errs)} 项）：{errs[0]}")
            continue
        if s["meta"]["review_status"] != "approved" and not include_unapproved:
            log(f"[跳过] {sid}：review_status={s['meta']['review_status']}")
            continue
        t = render_train(s, mode, tpls[s["task_type"]])
        terrs = check_train(t)
        if terrs:
            log(f"[跳过] {sid}：渲染结果不符合 train_sample.schema：{terrs[0]}")
            continue
        out.append(t)
    return out


# ---------------------------------------------------------------- ai-label/2.0 标准 JSON → v1.2 标注样本
# 工作台里 REC 样本先按 ai-label/2.0 写（字段手册、七个数据集合集、多模态规则都用它），每一步带 v1.2 的 items / calc 构件；
# 交付和训练按本协议：from_standard 转成标注样本，check 三层质检，render_train 渲染。两边是同一份标注，不会各写各的。
REC_RENAME = {"purchased_orders": "purchased_products"}  # 原始数据（产品示例）里的字段名 → 协议清洗后的字段名
_SELECT_KEY = {"available_products": ("ticket_id", "product_id"), "scenic_tickets": ("ticket_id",), "purchased_products": ("order_id",)}


def clean_desc(text):
    """产品说明清洗（协议 5.1）：去 HTML 实体（&nbsp; 等）、合并连续空白、去掉中文标点两侧的空格、去掉紧挨着重复的标签（【开放时间】【开放时间】）。
    只做格式清洗，不改字词、不补标点、不改编号：截断、编号错乱照原样留着（截断在 data_flags 上报）。"""
    import html
    t = html.unescape(text).replace("\xa0", " ")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r" *([，。；：、！？）】]) *", r"\1", t)
    t = re.sub(r"([，。；：、！？（【]) +", r"\1", t)
    return re.sub(r"(【[^】]{1,12}】)(?:\s*\1)+", r"\1", t)


def clean_rec_input(raw, data_flags=()):
    """REC 原始请求 → 协议 5.1 清洗后的 input：补 trigger_product / travel_date（没有为 null）、已购订单改名 purchased_products（缺失为 []）、
    产品说明去 HTML 实体，被截断的（meta.data_flags 里上报了「说明截断」）加 desc_truncated: true。字段顺序按协议样例。"""
    truncated = {str(f.get("target_id")) for f in data_flags if f.get("code") == "说明截断"}
    return _clean_rec(raw, truncated)


def _clean_rec(raw, truncated):
    """与 skill 的 cotlib.clean_rec_input 同一逻辑（tests/test_cot.py 比对）。truncated：说明被截断的产品编号；原始数据自带 desc_truncated: true 的也算。"""
    out = {}
    for k in ("request_id", "request_time", "trigger_event"):
        out[k] = raw.get(k)
    out["trigger_product"] = raw.get("trigger_product")
    out["travel_date"] = raw.get("travel_date")
    out["scenic"] = raw.get("scenic")
    out["user_profile"] = raw.get("user_profile")
    prods = []
    for q in raw.get("available_products") or []:
        x, cut = {}, item_key(q) in truncated or bool(q.get("desc_truncated"))
        for k, v in q.items():
            if k == "desc_truncated":
                continue
            x[k] = clean_desc(v) if k == "product_desc" and isinstance(v, str) else v
            if k == "product_desc":
                x["desc_truncated"] = cut
        x.setdefault("desc_truncated", cut)
        prods.append(x)
    out["available_products"] = prods
    if raw.get("scenic_tickets") is not None:  # 携程票种（skill 按票种表挂上的；没挂就没有这个键）：已是清洗后的行，说明再做一遍格式清洗
        out["scenic_tickets"] = [dict(t, ticket_desc=clean_desc(t["ticket_desc"])) if isinstance(t.get("ticket_desc"), str) else dict(t)
                                 for t in raw["scenic_tickets"]]
    out["purchased_products"] = [{"order_id": o.get("order_id"), "product_id": o.get("product_id"), "ticket_id": o.get("ticket_id"),
                                  "product_name": o.get("product_name"), "ticket_name": o.get("ticket_name"), "ticket_qty": o.get("ticket_qty"),
                                  "paid_amount": o.get("paid_amount"), "visit_date": o.get("visit_date"), "order_status": o.get("order_status")}
                                 for o in raw.get("purchased_products") or raw.get("purchased_orders") or []]
    return out


def selector_ref(inp, ref):
    """标准 JSON 的下标路径（available_products[2].ticket_price）→ 协议的筛选路径（available_products[ticket_id=1137004].ticket_price）。"""
    parts = []
    for part in ref.split("."):
        m = _SEG.fullmatch(part)
        name, sel = (m.groups() if m else (part, None))
        name = REC_RENAME.get(name, name) if not parts else name
        if sel and sel.isdigit() and name in _SELECT_KEY and not parts:
            row = (inp.get(name) or [None] * (int(sel) + 1))[int(sel)] if int(sel) < len(inp.get(name) or []) else None
            key = next((k for k in _SELECT_KEY[name] if isinstance(row, dict) and row.get(k) is not None), None)
            if key:
                sel = f"{key}={row[key]}"
        parts.append(name + (f"[{sel}]" if sel else ""))
    return ".".join(parts)


def _ev_value(inp, ev):
    """ai-label 证据 {type, ref, quote} → 协议证据 {ref, value}；只收 raw / knowledge 证据里引用字段值的（整个值，或长文本里原样的一段；规则 / 感知证据不收）。"""
    if ev.get("type") not in ("raw", "knowledge"):  # knowledge：raw 之外补充的资料（REC 的携程票种），协议样本里也在 input 下
        return None
    ref = selector_ref(inp, ev["ref"])
    try:
        val = resolve(inp, ref)
    except RefError:
        return None
    q = ev.get("quote")
    if isinstance(q, list):  # 模型偶尔把数组字段的 quote 写成数组
        q = "、".join(str(x) for x in q)
    elif q is not None and not isinstance(q, str):
        q = str(q) if not isinstance(q, float) else f"{q:g}"
    whole = q is None or (q == str(val) if not isinstance(val, list) else set(q.split("、")) == {str(x) for x in val}) \
        or (isinstance(val, (int, float)) and not isinstance(val, bool) and q in (str(val), f"{val:g}"))
    part = isinstance(val, str) and isinstance(q, str) and len(q.strip()) >= 2 and q.strip() in val  # 引长说明里的原文一句：协议证据记字段和完整原值
    return {"ref": ref, "value": val} if whole or part else None


def from_standard(std):
    """ai-label/2.0 标准 JSON（REC）→ v1.2 标注样本。步骤按模板顺序取 key / name，content → conclusion，items / calc 原样带过去；
    证据换成协议格式（筛选路径 + 原值）；meta 取 review_status、data_flags，缺失字段的上报自动补上。"""
    task = std["task"]
    tpl = templates()[task]
    meta = std.get("meta") or {}
    flags = [dict(f) for f in meta.get("data_flags") or []]
    raw = std.get("raw") or {}
    kn = std.get("knowledge") or {}
    if task == "REC" and kn.get("scenic_tickets") is not None:  # 携程票种不在 raw（原始流水不改）里，并进协议 input
        inp = clean_rec_input(dict(raw, scenic_tickets=kn["scenic_tickets"]), flags)
    else:
        inp = clean_rec_input(raw, flags) if task == "REC" else raw
    if task == "REC":
        if not raw.get("purchased_orders") and not raw.get("purchased_products") \
                and not any(f.get("code") == "字段缺失" and "purchased" in (f.get("note") or "") for f in flags):
            flags.append({"code": "字段缺失", "target_id": None, "note": "purchased_products 原始数据未提供，暂填空数组"})
        if raw.get("travel_date") is None and not any(f.get("code") == "字段缺失" and "travel_date" in (f.get("note") or "") for f in flags):
            flags.append({"code": "字段缺失", "target_id": None, "note": "travel_date 未提供"})

    def evs(xs):
        return [e for e in (_ev_value(inp, x) for x in xs or []) if e]
    steps = []
    for t, st in zip(tpl["steps"], (std.get("reasoning") or {}).get("steps") or []):
        items = []
        for it in st.get("items") or []:
            x = {k: it[k] for k in ("target_id", "target_name", "facts", "verdict", "reason_code", "reason") if it.get(k) is not None}
            if it.get("evidence"):
                x["evidence"] = evs(it["evidence"])
            items.append(x)
        steps.append({"no": t["no"], "key": t["key"], "name": t["name"], "evidence": evs(st.get("evidence")), "items": items,
                      "calc": st.get("calc"), "conclusion": st.get("content") or ""})
    m = {"annotator_id": meta.get("annotator_id") or meta.get("model") or "", "reviewer_id": meta.get("reviewer_id"),
         "review_status": meta.get("review_status") or "submitted", "data_flags": flags}
    if meta.get("labeled_at"):
        m["annotated_at"] = meta["labeled_at"]
    return {"sample_id": std["sample_id"], "task_type": task, "protocol_version": f"{task}/{registry()['registry_version']}", "input": inp,
            "reasoning_content": {"cot_version": "1.0", "template_id": tpl["template_id"], "steps": steps},
            "content": std.get("output"), "meta": m}


# ---------------------------------------------------------------- 命令行
def read_samples(path):
    text = Path(path).read_text(encoding="utf-8")
    if str(path).endswith(".jsonl"):
        return [json.loads(x) for x in text.splitlines() if x.strip()]
    data = json.loads(text)
    return data if isinstance(data, list) else [data]


def main(argv=None):
    ap = argparse.ArgumentParser(description="CoT 标注协议 v1.2（修订 1.2.1）：质检 / 渲染 / 输入清洗 / 空白骨架")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("check", help="质检标注样本（.json / .jsonl）；--train 质检训练样本")
    a.add_argument("src")
    a.add_argument("--train", action="store_true")
    a = sub.add_parser("render", help="标注样本 → 训练样本（只渲染 approved 且质检通过的）")
    a.add_argument("src")
    a.add_argument("-o", "--out", required=True)
    a.add_argument("--mode", choices=["inline", "field"], default="inline")
    a.add_argument("--include-unapproved", action="store_true")
    a = sub.add_parser("clean", help="REC 原始请求 → 清洗后的 input（只做格式清洗）")
    a.add_argument("raw")
    a.add_argument("--truncated", default="", help="说明被截断的产品编号（ticket_id，没有票的用 product_id），逗号分隔")
    a.add_argument("-o", "--out", help="写到文件（默认打印）")
    a = sub.add_parser("new", help="按模板生成空白骨架")
    a.add_argument("task", choices=sorted(templates()))
    a.add_argument("--id")
    a.add_argument("--input", help="清洗后的 input JSON 文件")
    a.add_argument("-o", "--out", help="写到文件（默认打印）")
    args = ap.parse_args(argv)

    def emit(obj):
        text = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"已写出 → {args.out}")
        else:
            print(text, end="")
    if args.cmd == "check":
        bad = 0
        for s in read_samples(args.src):
            errs, warns = (check_train(s), []) if args.train else check(s)
            print(f"[{'PASS' if not errs else 'FAIL'}] {s.get('sample_id')}")
            for e in errs:
                print("   ✗", e)
            for w in warns:
                print("   !", w)
            bad += bool(errs)
        return 1 if bad else 0
    if args.cmd == "render":
        rows = render_all(read_samples(args.src), args.mode, args.include_unapproved)
        Path(args.out).write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in rows), encoding="utf-8")
        print(f"完成：写出 {len(rows)} 条 → {args.out}")
        return 0 if rows else 1
    if args.cmd == "clean":
        raw = json.loads(Path(args.raw).read_text(encoding="utf-8"))
        if not (raw.get("purchased_products") or raw.get("purchased_orders")):
            print("! purchased_products 原始数据未提供，已填 []；请在 data_flags 上报「字段缺失」", file=sys.stderr)
        for k in ("trigger_product", "travel_date"):
            if raw.get(k) is None:
                print(f"! {k} 未提供，已填 null；请在 data_flags 上报「字段缺失」", file=sys.stderr)
        emit(_clean_rec(raw, {x.strip() for x in args.truncated.split(",") if x.strip()}))
        return 0
    inp = json.loads(Path(args.input).read_text(encoding="utf-8")) if args.input else None
    emit(new_sample(args.task, inp, args.id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
