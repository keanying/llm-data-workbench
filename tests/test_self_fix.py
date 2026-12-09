"""CS 生成后自检自修（services/synth/self_fix.py）和思维链轮次就地改对（cot_gen.fix_turn_refs）。"""
import copy

from workbench.services.labeling import cot_gen
from workbench.services.synth import self_fix as F


def _rec(turns, coref=None, n=None, noise=None, ann=None):
    ts = [dict(turn=i, role=r, msg_type="text", text=t, ts="10:00:00", **({"agent_id": "ROBOT"} if r == "agent" else {}))
          for i, (r, t) in enumerate(turns, 1)]
    plan = dict(target_msgs=n or len(ts), coref=coref, coref_annotation=ann or [], order=None, noise=noise)
    rec = dict(session_id="cs_1", scenic_name="甲景区", turns=ts, source=dict(session_plan=plan))
    flags = F.session_flags(copy.deepcopy(rec))
    rec["source"].update(needs_review=bool(flags), check_flags=flags)
    return rec


TURNS = [("user", "你好，想问下甲景区的门票"), ("agent", "成人票 60 元"), ("user", "学生票多少钱"), ("agent", "学生半价 30 元"),
         ("user", "好的谢谢"), ("agent", "不客气")]


def _money(r):
    return ["金额「80元」原文没有" for t in r["turns"] if t["role"] == "agent" and "80元" in t["text"]]


def never(_):
    raise AssertionError("不该调模型")


def test_rule_only_no_model_call():
    rec = _rec(TURNS, n=15, noise="voice")
    assert any(f.startswith("消息条数") for f in rec["source"]["check_flags"]) and any(f.startswith("设定有语音") for f in rec["source"]["check_flags"])
    out = F.run(rec, "", F.session_flags, {}, call=never)
    sp = rec["source"]["session_plan"]
    assert out["status"] == "fixed" and out["calls"] == 0 and sp["target_msgs"] == 6 and sp["noise"] is None
    assert rec["source"]["needs_review"] is False and rec["source"]["check_flags"] == [] and rec["source"]["self_fix"] is out


def test_model_fixes_coref_and_fact_then_verify_passes():
    rec = _rec(TURNS, coref="near")
    rec["turns"][3]["text"] = "学生 80元"
    rec["source"]["check_flags"] = F.session_flags(copy.deepcopy(rec)) + _money(rec)
    assert any("指代" in f for f in rec["source"]["check_flags"]) and any("80元" in f for f in rec["source"]["check_flags"])
    prompts = []

    def call(text):
        prompts.append(text)
        if text.startswith("你在核对"):
            return {"unsupported": []}
        return {"self_check": [{"turn": 4, "problem": "学生票价资料里没有"}],
                "edits": [{"turn": 5, "text": "那个学生票要带证件吗"}, {"turn": 4, "text": "学生票价格请以购票页面为准"}],
                "coref": [{"turn": 5, "ref_turn": 3, "expr": "那个"}]}
    out = F.run(rec, "- 成人票：60 元", lambda r: F.session_flags(r) + _money(r), {}, call=call)
    assert out["status"] == "fixed" and out["calls"] == 2 and rec["turns"][4]["text"].startswith("那个")
    assert "资料里没有" in out["self_check"][0] and rec["source"]["needs_review"] is False
    assert "【程序质检发现的问题】" in prompts[0] and "自查" in prompts[0] and prompts[1].startswith("你在核对")


def test_verify_reverts_new_unsupported_claim():
    rec = _rec(TURNS)
    rec["turns"][3]["text"] = "学生 80元"
    rec["source"].update(needs_review=True, check_flags=_money(rec))

    def call(text):
        if text.startswith("你在核对"):
            return {"unsupported": [{"turn": 4, "text": "学生免费"}]}
        return {"edits": [{"turn": 4, "text": "学生免费"}]}
    out = F.run(rec, "- 成人票：60 元", lambda r: F.session_flags(r) + _money(r), {}, call=call)
    assert rec["turns"][3]["text"] == "学生 80元"  # 新编的说法退回原话
    assert out["status"] == "partial" and rec["source"]["needs_review"] and any("退回原话" in a for a in out["actions"])


def test_coref_fallback_when_model_cannot():
    rec = _rec(TURNS, coref="far")
    out = F.run(rec, "", F.session_flags, {}, call=lambda text: {"edits": []}, verify=False)
    assert out["status"] == "fixed" and rec["source"]["session_plan"]["coref"] is None
    assert any("改成实际（无）" in a for a in out["actions"]) and out["calls"] == 2


def test_user_edits_ignored_without_user_task():
    rec = _rec(TURNS)
    rec["turns"][3]["text"] = "学生 80元"
    rec["source"].update(needs_review=True, check_flags=_money(rec))
    F.run(rec, "", _money, {}, call=lambda t: {"edits": [{"turn": 3, "text": "改游客"}, {"turn": 4, "text": "学生票请以购票页面为准"}]}, verify=False)
    assert rec["turns"][2]["text"] == "学生票多少钱" and rec["turns"][3]["text"].startswith("学生票请")


def test_call_failure_keeps_review():
    rec = _rec(TURNS)
    rec["turns"][3]["text"] = "学生 80元"
    rec["source"].update(needs_review=True, check_flags=_money(rec))

    def boom(_):
        raise RuntimeError("401")
    out = F.run(rec, "", _money, {}, call=boom)
    assert out["status"] == "partial" and rec["source"]["needs_review"] and "调用失败" in out["actions"][0]


def test_fix_turn_refs_corrects_turn_numbers():
    std = {"raw": {"turns": [dict(turn=1, role="user", text="几点关门"), dict(turn=2, role="agent", text="下午五点"),
                             dict(turn=3, role="user", text="门票多少钱"), dict(turn=4, role="agent", text="60 元")]},
           "reasoning": {"steps": [{"no": 1, "content": "第 2 轮「门票多少钱」是诉求"}], "summary": "游客第 1 轮「几点关门」"},
           "output": {"intents": [{"no": 1, "turn": 4}]}}
    fixes = cot_gen.fix_turn_refs(std)
    assert std["reasoning"]["steps"][0]["content"] == "第 3 轮「门票多少钱」是诉求" and std["reasoning"]["summary"] == "游客第 1 轮「几点关门」"
    assert std["output"]["intents"][0]["turn"] == 3 and len(fixes) == 2
    assert cot_gen.turn_problems(std) == []
