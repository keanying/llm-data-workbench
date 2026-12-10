"""讲解类样本（GE 讲解内容评价 / NAR 子景点个性化讲解）的自检自修：质检没过（需复核）的，先程序能改的就改，再交给模型自查自修，
按生成时同一套规则复检，问题少了才用新版。生成时（guide_synth.run）和历史需复核（labeling/review_fix.py）都走这里。

只靠样本本身就能复检：知识、计划放的问题、画像、字数上限、参观须知都在记录里，不用再读知识库。
结果记在 source.self_fix（和客服对话同一个结构：status fixed / partial、before、actions、self_check、calls）。
"""
import copy
import json
import re

from workbench.core import llm
from workbench.services.synth import guide_synth as G

ATTEMPTS = 2


def task_of(rec):
    return "eval" if "eval_task_id" in rec else "narr"


def rid(rec):
    return rec.get("eval_task_id") or rec.get("request_id")


# ---------------------------------------------------------------- 从记录还原生成计划 / 模型输出
def plan_of(task, rec):
    """记录 → (u, plan)：复检要用的知识、计划（eval_result / narr_check 的入参）。"""
    g = rec.get("source") or {}
    if task == "eval":
        facts = [dict(seq=f"S{i}", attr=f["attr"], value=f["value"]) for i, f in enumerate((rec.get("kb_entry") or {}).get("facts") or [], 1)]
        clip = rec.get("guide_clip") or {}
        plan = dict(facts=facts, refuse=str(g.get("category") or "").startswith("拒答"), source=clip.get("source") or G.RECORDER,
                    conf=clip.get("asr_confidence"), issues=[(x.get("type"), x.get("attr")) for x in g.get("planned_issues") or []])
        if plan["source"] not in G.SOURCE_STYLE:
            plan["source"] = G.RECORDER
        return dict(facts=facts), plan
    k = rec.get("sub_poi_knowledge") or {}
    facts = [dict(seq=f"S{i}", attr=f["attr"], value=f["value"]) for i, f in enumerate(k.get("facts") or [], 1)]
    return dict(facts=facts), dict(task_params=rec.get("task_params") or {}, visit_rules=k.get("visit_rules") or [], taboos=k.get("taboos") or [])


def js_of(task, rec):
    """记录里的模型输出 → 生成时的 JSON 格式（自修就在这个格式上改）。"""
    if task == "eval":
        r = rec.get("eval_result") or {}
        return dict(asr_text=(rec.get("guide_clip") or {}).get("asr_text") or "", gaps=list((rec.get("kb_entry") or {}).get("gaps") or []),
                    issues=[dict(type=x.get("type"), attr=x.get("attr") or "", said=x.get("guide_said") or "", said2=x.get("guide_said_2") or "",
                                 correct=x.get("kb_value") or "") for x in r.get("issues") or []],
                    covered_attrs=list(r.get("covered_facts") or []), suggestions=list(r.get("suggestions") or []))
    ref = rec.get("reference_narration") or {}
    out = dict(text=ref.get("text") or "", used_attrs=list(ref.get("used_facts") or []), personalization=list(ref.get("personalization") or []),
               style=ref.get("style"))
    if ref.get("shortened_from"):
        out["shortened_from"] = ref["shortened_from"]
    return out


def flags_of(task, rec, js):
    """按生成时同一套规则复检（guide_synth.build_record）。→ (flags, 新的结果部分)"""
    u, plan = plan_of(task, rec)
    if task == "narr":
        ref, flags = G.narr_check(u, plan, js)
        return flags, dict(ref=ref)
    text = str(js.get("asr_text") or "").strip()
    if not text:
        raise ValueError("没有讲解文字")
    res, flags = G.eval_result(u, plan, js)
    kb_text = " ".join(f["value"] for f in plan["facts"])
    gaps = [str(x) for x in (js.get("gaps") or []) if str(x).strip() and str(x) not in kb_text][:3]
    if not gaps:
        flags.append("没有 gaps")
    n = len(re.sub(r"\s", "", text))
    if n < 90:
        flags.append(f"讲解只有 {n} 字（不到 20 秒）")
    return flags, dict(res=res, gaps=gaps, text=text, n=n)


def apply(task, rec, js):
    """按新的模型输出更新记录（深拷贝），返回 (新记录, flags)。"""
    out = copy.deepcopy(rec)
    flags, part = flags_of(task, out, js)
    if task == "narr":
        out["reference_narration"] = part["ref"]
    else:
        clip = out.setdefault("guide_clip", {})
        old_n = len(re.sub(r"\s", "", clip.get("asr_text") or "")) or part["n"]
        rate = (clip.get("duration_sec") or round(old_n / 4.5)) / max(1, old_n)  # 沿用原来的语速
        clip.update(asr_text=part["text"], duration_sec=max(20, round(part["n"] * rate)))
        out.setdefault("kb_entry", {})["gaps"] = part["gaps"]
        out["eval_result"] = part["res"]
    out["source"]["needs_review"], out["source"]["check_flags"] = bool(flags), sorted(set(flags))
    return out, sorted(set(flags))


# ---------------------------------------------------------------- 程序能改的
def rules(task, rec, actions):
    """不用调模型就能改对的：拒答样本不应标问题 → 清掉问题标注。返回 (rec, flags)。"""
    js = js_of(task, rec)
    flags, _ = flags_of(task, rec, js)
    if task == "eval" and "拒答样本不应标问题" in flags and js["issues"]:
        rec, flags = apply(task, rec, dict(js, issues=[]))
        actions.append("拒答样本标了问题 → 清掉问题标注")
    return rec, flags


# ---------------------------------------------------------------- 模型自查自修
def _requirements(task, rec, plan):
    if task == "narr":
        tp = plan["task_params"]
        rules_ = "\n".join(f"- {x}" for x in plan["visit_rules"]) or "（无）"
        return (f"【禁忌】{'；'.join(plan['taboos'])}\n【参观须知】\n{rules_}\n"
                f"【任务】字数上限 {tp.get('字数上限')} 字（含标点，写到上限的 70%～90%）；风格：{tp.get('讲解风格') or '未指定'}；"
                f"禁止：{'、'.join(tp.get('禁止事项') or [])}\n"
                "要求：只用【子景点知识】里的事实，数字、年代原样；不补知识以外的细节、传说、数字；不用「最」「唯一」「第一」「绝对」等绝对化说法（知识原话除外）；"
                "不推销门票、商品、服务（参观须知里的优待政策可照原意温和提醒，不报价格）。")
    style, min_fill, _ = G.SOURCE_STYLE[plan["source"]]
    if plan["refuse"]:
        want = "这是收音很差的拒答样本：不放问题，issues 为空数组。"
    elif plan["issues"]:
        want = "必须放进且只放进下面这些问题，并在 issues 里逐字标出原话（said / said2 是 asr_text 里逐字连续的原话）：\n" + "\n".join(
            f"   - {t}：" + (f"对「{a}」这一条，" if a else "") + G.ISSUE_TYPES.get(t, ("", "", ""))[2] for t, a in plan["issues"])
    else:
        want = "这一版不放任何问题：内容都和知识库一致，issues 为空数组。"
    return (f"讲解写法：{style}。" + (f"语气词（嗯、呃、那个、啊…）每 100 字至少 {min_fill} 处。" if min_fill else "") + "\n"
            f"{want}\n除了故意放的问题，其他内容和知识库一致，不出现知识库没有的数字、年代、人名；讲解不少于 90 字。\n"
            "gaps 写 1～3 个知识库没覆盖、游客可能会问的具体话题；covered_attrs 只写讲对了的条目名；correct 写知识库里的正确说法。")


def prompt(task, rec, flags, feedback=None):
    u, plan = plan_of(task, rec)
    facts = "\n".join(f"- {f['attr']}：{f['value']}" for f in u["facts"])
    cur = js_of(task, rec)
    cur.pop("shortened_from", None)
    fields = ('{"self_check":[{"problem":"自查出的问题"}],"asr_text":"…","issues":[{"type":"…","attr":"…","said":"…","said2":"…","correct":"…"}],'
              '"covered_attrs":["…"],"gaps":["…"],"suggestions":["…"]}') if task == "eval" else \
        '{"self_check":[{"problem":"自查出的问题"}],"text":"…","used_attrs":["…"],"personalization":["…"],"style":"…"}'
    name = G.TASK_NAME[task]
    probs = "\n".join(f"- {x}" for x in flags)
    again = ("\n\n【上一次改完复检还有这些问题】\n" + "\n".join(f"- {x}" for x in feedback)) if feedback else ""
    return f"""你在修「{name}」训练数据里一条质检没通过的样本。先自查，再改正，输出改好的完整 JSON。

【知识库】（只能用这里的事实）
{facts}

【生成要求】
{_requirements(task, rec, plan)}

【程序复检发现的问题】
{probs}{again}

【现在的样本】
{json.dumps(cur, ensure_ascii=False, indent=1)}

做法：
1. 自查：对照知识库和生成要求，逐条看上面的问题出在哪，也找找还有没有别的不符合要求的地方，写进 self_check。
2. 改正：只改有问题的地方，其余内容、风格、长度尽量保持原样；不新增知识库以外的事实。
3. 输出改好后的完整 JSON（字段和现在的样本一样，再加 self_check；字符串里需要引号时用「」，不要用英文双引号）：
{fields}"""


def _changes(task, old, new):
    if task == "narr":
        a, b = old.get("reference_narration") or {}, new.get("reference_narration") or {}
        return ["讲解词改写"] if a.get("text") != b.get("text") else []
    out = []
    if (old.get("guide_clip") or {}).get("asr_text") != (new.get("guide_clip") or {}).get("asr_text"):
        out.append("讲解文字改写")
    ia = [(x.get("type"), x.get("guide_said")) for x in (old.get("eval_result") or {}).get("issues") or []]
    ib = [(x.get("type"), x.get("guide_said")) for x in (new.get("eval_result") or {}).get("issues") or []]
    if ia != ib:
        out.append(f"问题标注改了（{'、'.join(t for t, _ in ia) or '无'} → {'、'.join(t for t, _ in ib) or '无'}）")
    if (old.get("kb_entry") or {}).get("gaps") != (new.get("kb_entry") or {}).get("gaps"):
        out.append("gaps 改了")
    return out


def run(rec, cfg, call=None, attempts=ATTEMPTS, log=None):
    """一条需复核的讲解样本：程序改 → 模型自查自修（最多 attempts 次，复检问题少了才用）。就地更新 rec，返回 source.self_fix。"""
    task = task_of(rec)
    call = call or (lambda text: llm.call_json(cfg, text)[3])
    src = rec["source"]
    before = list(src.get("check_flags") or [])
    actions, found, calls = [], [], 0
    try:
        cur, left = rules(task, copy.deepcopy(rec), actions)
    except Exception as e:  # noqa: BLE001  记录残缺复检不了：照旧需复核
        out = dict(status="partial", before=before, actions=[f"复检不了：{type(e).__name__}: {str(e)[:80]}"], self_check=[], calls=0)
        src["self_fix"] = out
        return out
    feedback = None
    for k in range(1, attempts + 1):
        if not left:
            break
        try:
            js = call(prompt(task, cur, left, feedback))
            calls += 1
        except Exception as e:  # noqa: BLE001
            actions.append(f"模型自修第 {k} 次调用失败：{type(e).__name__}: {str(e)[:80]}")
            break
        js = js if isinstance(js, dict) else {}
        found += [str(x.get("problem") if isinstance(x, dict) else x) for x in js.get("self_check") or [] if x]
        new_js = dict(js_of(task, cur), **{k2: v for k2, v in js.items() if k2 != "self_check" and v is not None})
        try:
            nxt, remain = apply(task, cur, new_js)
        except Exception as e:  # noqa: BLE001  输出缺字段
            actions.append(f"模型自修第 {k} 次输出不能用：{type(e).__name__}: {str(e)[:60]}")
            continue
        ch = _changes(task, cur, nxt)
        if len(remain) < len(left):
            actions.append(f"模型自修第 {k} 次：{'、'.join(ch) or '没有改动'}；复检问题 {len(left)} → {len(remain)} 处")
            cur, left = nxt, remain
        else:
            actions.append(f"模型自修第 {k} 次复检问题没有变少（{len(remain)} 处），不用这一版")
        feedback = remain
    if cur is not rec:  # 整体换成修好的版本（source 里其他字段沿用）
        keep = dict(src)
        rec.clear()
        rec.update(cur)
        rec["source"] = dict(keep, needs_review=bool(left), check_flags=sorted(set(left)))
    out = dict(status="fixed" if not left else "partial", before=before, actions=actions, self_check=found[:10], calls=calls)
    rec["source"]["self_fix"] = out
    if log:
        log(f"  自检自修 {rid(rec)}：{'修好' if not left else '仍需复核：' + '；'.join(left)[:120]}")
    return out
