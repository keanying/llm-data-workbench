"""CS 生成后自检自修：质检没过（要标需复核）的样本，先按规则把会话设定改成实际（如实），再让模型自查 + 自修，
修完程序用生成时同一套质检复检，模型再核对一遍改过的客服消息有没有新编资料外的说法（有就退回原话）。
修好的照常入库（source.self_fix 记修前问题、改了什么、模型自查出的问题）；修不好的仍标需复核。

用法（cs_synth / cs_expand 生成时调用）：
    res = self_fix.run(rec, ref_text, checks, cfg)   # checks(rec) → 质检问题列表（和生成时同一套）
"""
import copy
import json
import re

from workbench.core import llm

ATTEMPTS = 2  # 模型自修最多几次（第 2 次带着复检没过的问题再改）
RULE = re.compile(r"^(?:消息条数|设定有语音|去掉了开头)")  # 只改设定 / 程序已处理的，不用调模型
LEAK = "不要提「携程」「资料」「数据表」「知识库」「网友」"


def plan_p(rec):
    sp = (rec.get("source") or {}).get("session_plan") or {}
    return dict(n=sp.get("target_msgs") or len(rec["turns"]), order=sp.get("order"), noise=sp.get("noise"), coref=sp.get("coref"))


def session_flags(rec):
    """会话设定核对（消息条数、订单号、语音、指代、复读），设定从 source.session_plan 取。"""
    from workbench.services.synth import cs_synth  # cs_synth 也 import 本模块：用时再取
    sp = (rec.get("source") or {}).get("session_plan")
    return cs_synth.session_checks(plan_p(rec), rec, sp.get("coref_annotation")) if sp else []


def _coref_ok(rec):
    """模型标的指代里对得上原文的：[(用指代的序号, 隔了几条)]。"""
    turns, out = rec["turns"], []
    for c in ((rec.get("source") or {}).get("session_plan") or {}).get("coref_annotation") or []:
        try:
            ti, ri = int(c.get("turn")), int(c.get("ref_turn"))
        except (TypeError, ValueError, AttributeError):
            continue
        e = str(c.get("expr") or "")
        if 1 <= ti <= len(turns) and turns[ti - 1]["role"] == "user" and e and e in turns[ti - 1]["text"] and ri < ti:
            out.append((ti, ti - ri))
    return out


def rules(rec, flags, actions):
    """不用调模型的：设定改成实际（消息条数、语音）；开头的客服消息生成时已去掉。返回剩下要模型修的问题。"""
    sp = (rec.get("source") or {}).get("session_plan")
    left = []
    for f in flags:
        if f.startswith("消息条数") and sp is not None:
            actions.append(f"规则：会话设定的消息条数 {sp.get('target_msgs')} → 实际 {len(rec['turns'])}（对话本身没问题，设定改成如实）")
            sp["target_msgs"] = len(rec["turns"])
        elif f.startswith("设定有语音") and sp is not None:
            actions.append("规则：会话设定的语音消息没写出来，设定改为无")
            sp["noise"] = None
        elif f.startswith("去掉了开头"):
            actions.append(f"规则：{f}")
        else:
            left.append(f)
    return left


def coref_fallback(rec, actions):
    """指代还是没做到：设定改成实际（有近距离指代就改成近距离，一个都没有就改为无）。"""
    sp = rec["source"]["session_plan"]
    ok = _coref_ok(rec)
    new = "near" if ok else None
    actions.append(f"规则：指代设定「{ {'far': '远距离', 'near': '近距离'}.get(sp.get('coref'), sp.get('coref'))}」没做到，改成实际（{'近距离' if new else '无'}）")
    sp["coref"] = new
    if not new:
        sp["coref_annotation"] = []


def _dialog(rec):
    out = []
    for t in rec["turns"]:
        who = "游客" if t["role"] == "user" else ("客服·机器人" if t.get("agent_id") == "ROBOT" else "客服·人工")
        out.append(f"[{t['turn']}] {who}（{t['msg_type']}）：{t['text']}")
    return "\n".join(out)


def _setting(rec):
    p = plan_p(rec)
    o = p["order"] or {}
    s = [f"消息约 {p['n']} 条"]
    if p["coref"]:
        s.append("游客要用指代 / 省略（「那个」「刚才说的」），" + ("被指的东西要在至少 3 条消息之前出现" if p["coref"] == "far" else "指前面说过的东西"))
    if o:
        s.append(f"游客要说出订单号 {o.get('order_id')}（{o.get('ticket') or '门票'} {o.get('qty') or 1} 张，游玩日期 {o.get('visit_date') or '—'}）")
    return "；".join(s)


def prompt(rec, ref_text, problems, feedback=None):
    user_ok = any("指代" in p or "订单号" in p or "参考对话" in p for p in problems)
    fb = ("\n\n【上一次改完复检仍没过，原因】\n" + "\n".join(f"- {x}" for x in feedback)) if feedback else ""
    return f"""你在检查并修正自己生成的「景区在线客服对话」训练数据。会话景区：「{rec.get('scenic_name')}」。

【参考资料】（客服说的事实只能来自这里，数字原样）
{ref_text or '（无）'}

【会话设定】{_setting(rec)}

【会话】
{_dialog(rec)}

【程序质检发现的问题】
{chr(10).join(f'- {p}' for p in problems)}{fb}

请先自查，再自修：
1. 自查：逐条看客服消息，找出参考资料里没有依据的价格、时间、电话、地址、政策、设施等说法，以及答非所问、前后矛盾、复读；连同上面程序发现的问题，写进 self_check。
2. 自修：只改有问题的消息，其余原样。不增删消息、不改顺序、角色和类型；卡片消息（card）不改；{'游客消息只在指代 / 订单号 / 景区名的要求下改 1～2 条' if user_ok else '游客消息不改'}。
3. 资料回答不了的，客服自然地引导（有咨询电话就给号码），不要编，也不要顺带下结论（「免费」「一样」「包含」「可以」）。
4. 指代：改写 1 条游客消息（第 2 条游客消息以后），用「那个 / 这个 / 那边 / 它」指前面出现过的东西，在 coref 里标出（turn = 用指代的消息序号，ref_turn = 被指的东西第一次出现的序号，expr = 指代原话）。
5. 改后的话要和上下文接得上，口吻和原来一致；游客不许新增问题 / 诉求、不换话题（改游客消息只改说法）；{LEAK}。

只输出一个 JSON 对象（字符串里需要引号时用「」）：
{{"self_check":[{{"turn":序号,"problem":"问题"}}],"edits":[{{"turn":序号,"text":"改后的完整内容"}}],"coref":[{{"turn":序号,"ref_turn":序号,"expr":"指代原话"}}]}}
没有指代任务时 coref 给 []。"""


def apply(rec, js, problems):
    """把 edits 套上去（只改文字；卡片、越权改游客消息的忽略）。→ (新记录, 改了哪几条, 备注)"""
    r = copy.deepcopy(rec)
    user_ok = any("指代" in p or "订单号" in p or "参考对话" in p for p in problems)
    by = {t["turn"]: t for t in r["turns"]}
    changed, notes = [], []
    for e in js.get("edits") or []:
        if not isinstance(e, dict):
            continue
        try:
            n = int(e.get("turn"))
        except (TypeError, ValueError):
            continue
        txt, t = str(e.get("text") or "").strip(), by.get(n)
        if not t or not txt or txt == t["text"]:
            continue
        if t["msg_type"] == "card" or (t["role"] == "user" and not user_ok):
            notes.append(f"模型改了不该改的第 {n} 条，已忽略")
            continue
        t["text"] = txt
        changed.append(n)
    if any("指代" in p for p in problems) and isinstance(js.get("coref"), list):
        r["source"]["session_plan"]["coref_annotation"] = [c for c in js["coref"] if isinstance(c, dict)]
    return r, changed, notes


def verify_prompt(rec, before, ref_text, changed):
    bt = {t["turn"]: t["text"] for t in before["turns"]}
    items = "\n".join(f"[{n}] 原话：{bt.get(n)}\n    改后：{next(t['text'] for t in rec['turns'] if t['turn'] == n)}" for n in changed)
    return f"""你在核对客服对话训练数据的修改。下面是参考资料和几条改过的客服回复（改前 / 改后）。

【参考资料】
{ref_text or '（无）'}

【改过的客服回复】
{items}

找出「改后」里有、但参考资料和「原话」里都没有依据的事实性说法或结论（价格 / 免费、是否包含、能不能办、时间 / 季节、设施有无、规定要求、资料外的常识建议）。
不算：引导用语（建议电话确认、到现场问工作人员、以购票页面为准）、礼貌用语、复述游客的话、复述资料里有的内容。

只输出 JSON：{{"unsupported":[{{"turn":序号,"text":"没有依据的那句原文"}}]}}；都没问题就 {{"unsupported":[]}}。"""


def run(rec, ref_text, checks, cfg, call=None, attempts=ATTEMPTS, verify=True, log=None):
    """一条需复核的样本：规则改设定 → 模型自查自修（最多 attempts 次）→ 复检 → 模型核对改动 → 指代兜底。
    就地更新 rec（turns、session_plan、needs_review、check_flags、self_fix）。返回 source.self_fix。"""
    call = call or (lambda text: llm.call_json(cfg, text)[3])
    src = rec["source"]
    before_flags = list(src.get("check_flags") or [])
    actions, found, calls = [], [], 0
    left = rules(rec, before_flags, actions)
    cur = rec
    if left:
        base, feedback = copy.deepcopy(rec), None
        for k in range(1, attempts + 1):
            try:
                js = call(prompt(cur, ref_text, left, feedback))
                calls += 1
            except Exception as e:  # noqa: BLE001  调用失败：保留现状，标需复核
                actions.append(f"模型自修第 {k} 次调用失败：{type(e).__name__}: {str(e)[:80]}")
                break
            js = js if isinstance(js, dict) else {}
            found += [f"第 {x.get('turn')} 条：{x.get('problem')}" for x in js.get("self_check") or [] if isinstance(x, dict) and x.get("problem")]
            nxt, changed, notes = apply(cur, js, left)
            if [t["role"] for t in nxt["turns"]] != [t["role"] for t in base["turns"]]:
                actions.append(f"模型自修第 {k} 次改乱了消息角色，丢弃")
                continue
            remain = rules(nxt, checks(nxt), [])
            actions += [f"模型自修第 {k} 次：改了第 {'、'.join(map(str, changed))} 条" if changed else f"模型自修第 {k} 次：没有改动"] + notes
            if changed and verify:  # 自检：改过的客服消息有没有新编资料外的说法
                agent = [n for n in changed if nxt["turns"][n - 1]["role"] == "agent"]
                if agent:
                    try:
                        vj = call(verify_prompt(nxt, base, ref_text, agent))
                        calls += 1
                        bad = sorted({int(u["turn"]) for u in (vj or {}).get("unsupported") or []
                                      if isinstance(u, dict) and str(u.get("turn", "")).isdigit() and int(u["turn"]) in agent})
                    except Exception as e:  # noqa: BLE001
                        bad = []
                        actions.append(f"核对改动调用失败：{type(e).__name__}")
                    if bad:
                        for n in bad:
                            nxt["turns"][n - 1]["text"] = base["turns"][n - 1]["text"]
                        actions.append(f"模型核对：第 {'、'.join(map(str, bad))} 条改后有资料外的说法，退回原话")
                        remain = rules(nxt, checks(nxt), [])
                    else:
                        actions.append("模型核对改动：没有新编资料外的说法")
            if len(remain) <= len(left):
                cur, left = nxt, remain
            else:
                actions.append(f"模型自修第 {k} 次复检问题反而更多（{len(remain)} 处），不用这一版")
            if not left:
                break
            feedback = remain
    if any("指代" in f for f in left):
        coref_fallback(cur, actions)
        left = rules(cur, checks(cur), actions)
    if cur is not rec:
        rec["turns"] = cur["turns"]
        rec["source"]["session_plan"] = cur["source"]["session_plan"]
    src["needs_review"], src["check_flags"] = bool(left), sorted(set(left))
    out = dict(status="fixed" if not left else "partial", before=before_flags, actions=actions, self_check=found[:10], calls=calls)
    src["self_fix"] = out
    if log:
        log(f"  自检自修 {rec.get('session_id')}：{'修好' if not left else '仍需复核：' + '；'.join(left)[:120]}")
    return out


def ref_from_facts(facts):
    """扩展模式的参考资料：source.facts。"""
    return "\n".join(f"- {k}：{v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in (facts or {}).items())


def ref_from_dialog(s):
    """改写模式的参考资料：原始对话。"""
    return "原始对话：\n" + (s.get("full") or "\n".join(f"{t.get('role')}：{t.get('text')}" for t in s.get("turns") or []))
