"""通用 CoT 标注工具库：加载模板与 Schema、字段路径回查、候选编号、输入清洗、结构化思维链渲染。"""
import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
_SEG = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[([^\]]+)\])?")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_templates():
    return load_json(ROOT / "templates" / "task_templates.json")["tasks"]


def load_schema(name):
    return load_json(ROOT / "schemas" / f"{name}.schema.json")


def read_samples(path):
    """支持 .jsonl（每行一条）、.json（单条对象或数组）。"""
    text = Path(path).read_text(encoding="utf-8")
    if str(path).endswith(".jsonl"):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    return data if isinstance(data, list) else [data]


# ---------- 字段路径 ----------
class RefError(Exception):
    pass


def resolve(obj, ref):
    """按路径取值。语法：a.b、a[0]、a[key=value].b、a[*].b（返回列表）。"""
    cur = [obj]
    multi = False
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
                    raise RefError(f"{name}[{sel}] 越界")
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


def item_key(x, keys=("ticket_id", "product_id")):
    """候选对象的编号：按 keys 依次取第一个非空值。
    REC 产品有票 ID 用票 ID；只有产品、没有票的（如产品文档示例 P101~P106）用产品 ID。模板里用 item_id 声明。"""
    if not isinstance(x, dict):
        return str(x)
    return str(next((x[k] for k in keys if x.get(k) is not None), None))


def same_value(a, b):
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) < 1e-9
    return a == b


# ---------- 渲染 ----------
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
    head = CIRCLED[no - 1] if no <= len(CIRCLED) else str(no)
    lines = [f"【{head} {step['name']}】"]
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


def render_train(sample, template, mode="inline"):
    """Annotation Sample → Train Sample。
    field 模式没有 <think> / <answer> 标签，系统提示用模板的 system_prompt_field（不再要求输出标签）；模板没写时退回 system_prompt。"""
    think = render_reasoning(sample["reasoning_content"])
    system = template.get("system_prompt_field", template["system_prompt"]) if mode == "field" else template["system_prompt"]
    answer = json.dumps(sample["content"], ensure_ascii=False, indent=2)
    if mode == "inline":
        assistant = {"role": "assistant", "content": f"<think>\n{think}\n</think>\n<answer>\n{answer}\n</answer>"}
    elif mode == "field":
        assistant = {"role": "assistant", "reasoning_content": think, "content": answer}
    else:
        raise ValueError("mode 只能是 inline 或 field")
    return {
        "sample_id": sample["sample_id"],
        "task_type": sample["task_type"],
        "protocol_version": sample["protocol_version"],
        "render_mode": mode,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(sample["input"], ensure_ascii=False, separators=(",", ":"))},
            assistant,
        ],
    }


# ---------- 输入清洗（协议 5.1） ----------
def clean_desc(text):
    """产品说明只做格式清洗：去 HTML 实体（&nbsp; 等）、合并连续空白、去掉中文标点两侧的空格、去掉紧挨着重复的标签（【开放时间】【开放时间】）。
    不改字词、不补标点、不改编号；截断、编号错乱照原样保留，在 meta.data_flags 上报。"""
    t = html.unescape(text).replace("\xa0", " ")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r" *([，。；：、！？）】]) *", r"\1", t)
    t = re.sub(r"([，。；：、！？（【]) +", r"\1", t)
    return re.sub(r"(【[^】]{1,12}】)(?:\s*\1)+", r"\1", t)


def clean_rec_input(raw, truncated=()):
    """REC 原始请求 → 清洗后的 input（字段顺序按协议样例）：
    trigger_product / travel_date 没有填 null；已购订单（purchased_products 或 purchased_orders）统一为 purchased_products，缺失为 []；
    产品说明格式清洗；携程票种 scenic_tickets 有就带上（说明格式清洗）；truncated 里的产品编号（ticket_id，没有则 product_id）加 desc_truncated: true，其余 false。"""
    truncated = {str(x) for x in truncated}
    out = {k: raw.get(k) for k in ("request_id", "request_time", "trigger_event", "trigger_product", "travel_date", "scenic", "user_profile")}
    prods = []
    for q in raw.get("available_products") or []:
        x = {}
        for k, v in q.items():
            if k == "desc_truncated":
                continue
            x[k] = clean_desc(v) if k == "product_desc" and isinstance(v, str) else v
            if k == "product_desc":
                x["desc_truncated"] = item_key(q) in truncated or bool(q.get("desc_truncated"))
        x.setdefault("desc_truncated", item_key(q) in truncated or bool(q.get("desc_truncated")))
        prods.append(x)
    out["available_products"] = prods
    if raw.get("scenic_tickets") is not None:  # 携程票种（按票种表挂上的；没挂就没有这个键）：说明再做一遍格式清洗
        out["scenic_tickets"] = [dict(t, ticket_desc=clean_desc(t["ticket_desc"])) if isinstance(t.get("ticket_desc"), str) else dict(t)
                                 for t in raw["scenic_tickets"]]
    keys = ("order_id", "product_id", "ticket_id", "product_name", "ticket_name", "ticket_qty", "paid_amount", "visit_date", "order_status")
    out["purchased_products"] = [{k: o.get(k) for k in keys} for o in raw.get("purchased_products") or raw.get("purchased_orders") or []]
    return out
