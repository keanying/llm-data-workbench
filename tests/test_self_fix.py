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


def test_fix_turn_refs_role_off_by_one():
    """卡片插了一轮、模型数错一位：「第 5 轮游客…」但第 5 轮是客服卡片，相邻只有第 6 轮是游客 → 改成第 6 轮；说对的不动。"""
    std = {"raw": {"turns": [dict(turn=1, role="user", text="问一下门票"), dict(turn=2, role="agent", text="您说"), dict(turn=3, role="user", text="网上和现场一样价吗"),
                             dict(turn=4, role="agent", text="一样，30 元"), dict(turn=5, role="agent", text="[门票卡片] 成人票 ¥30"), dict(turn=6, role="user", text="那就放心了")]},
           "reasoning": {"steps": [{"no": 1, "content": "第 5 轮是客服发的门票卡片；第 5 轮游客对价格表示放心"}], "summary": ""},
           "output": {"intents": [{"no": 1, "turn": 3}]}}
    fixes = cot_gen.fix_turn_refs(std)
    assert std["reasoning"]["steps"][0]["content"] == "第 5 轮是客服发的门票卡片；第 6 轮游客对价格表示放心" and len(fixes) == 1
    assert cot_gen.turn_problems(std) == []


def test_fix_dup_intents_merges_same_category():
    """生成计划只有一个「票务政策 / 退改签规则」，模型拆成两条一样的 → 合成一条、槽位互补、整段分类改回单意图。"""
    rec = dict(source=dict(intent_class=dict(level1="票务政策", level2="退改签规则", items=[dict(level1="票务政策", level2="退改签规则")])))
    std = {"output": {"intent_class": {"level1": "多意图复合", "level2": "2 个诉求"},
                      "intents": [dict(no=1, turn=1, category="票务政策", subcategory="退改签规则", slots={"order_id": None}, answer="可以退"),
                                  dict(no=2, turn=3, category="票务政策", subcategory="退改签规则", slots={"order_id": "123"}, answer=None)]}}
    fixes = cot_gen.fix_dup_intents(std, rec)
    o = std["output"]
    assert len(fixes) == 1 and len(o["intents"]) == 1 and o["intents"][0]["slots"]["order_id"] == "123" and o["intents"][0]["answer"] == "可以退"
    assert o["intent_class"] == {"level1": "票务政策", "level2": "退改签规则"}
    assert cot_gen.fix_dup_intents(std, rec) == []  # 没有重复的不动


# ---------------------------------------------------------------- 历史需复核：启动后自动修
def test_review_fix_run_order_and_stats(monkeypatch):
    from workbench.services.labeling import review_fix
    seen = []
    monkeypatch.setattr(review_fix, "fix_samples", lambda ds, cfg, *a: seen.append("samples") or dict(samples=2, self_fixed=1, still_review=1, cot_ok=1))
    monkeypatch.setattr(review_fix, "fix_cots", lambda ds, cfg, *a: seen.append("cot:" + ds) or dict(cot_todo=3, cot_ok=2, cot_review=1))
    stages, logs = [], []
    st = review_fix.run("cs", {}, log=logs.append, stage=stages.append)
    assert seen == ["samples", "cot:cs"] and stages == ["fix_samples", "fix_cot"]
    assert st["self_fixed"] == 1 and st["cot_ok"] == 3 and st["cot_review"] == 1 and st["run_id"]
    assert "样本修好 1" in logs[-1]
    seen.clear()
    st = review_fix.run("ge", {}, log=logs.append, stage=stages.append)
    assert seen == ["samples", "cot:ge"]  # GE / NAR 也先修样本


def test_review_fix_checks_without_source():
    """改写样本找不到原始对话：只复检会话设定，复检不了的老问题照旧留着。"""
    from workbench.services.labeling import review_fix

    class NoSrc:
        def get(self, rec):
            return None
    rec = dict(turns=[dict(role="user", text="门票多少钱"), dict(role="agent", text="成人票 80 元")],
               source=dict(generate_method="llm_rewrite", session_plan=dict(n=2), check_flags=["消息条数 2 条，和会话设定的 8 条差太多（最多允许差 2 条）", "客服回复里出现原文没有的金额"]))
    checks, ref = review_fix.cs_checks(rec, NoSrc())
    assert ref == "" and checks(rec) == ["客服回复里出现原文没有的金额"]


# ---------------------------------------------------------------- GE / NAR 讲解样本自检自修
def _narr_rec(text):
    from workbench.services.synth import guide_synth as G
    u = dict(facts=[dict(seq="S1", attr="建成", value="始建于明代"), dict(seq="S2", attr="高度", value="塔高 45 米")])
    plan = dict(task_params={"字数上限": 120, "讲解风格": None, "禁止事项": ["编造未收录事实"]}, visit_rules=[], taboos=["不得编造具体数字"])
    ref, flags = G.narr_check(u, plan, dict(text=text, used_attrs=["高度"]))
    return {"request_id": "nar_20261201_00000001", "task_params": plan["task_params"],
            "sub_poi_knowledge": dict(facts=[dict(attr=f["attr"], value=f["value"]) for f in u["facts"]], taboos=plan["taboos"], visit_rules=[]),
            "reference_narration": ref, "source": dict(needs_review=bool(flags), check_flags=flags, model="m")}


def test_guide_fix_narr_fixed_by_model():
    """NAR 讲解词有知识外的数字、绝对化：模型自查自修，复检通过 → 用新版，记 self_fix。"""
    from workbench.services.synth import guide_fix
    rec = _narr_rec("这座塔高 80 米，是全国最古老的塔。")
    assert rec["source"]["needs_review"]
    prompts = []

    def call(p):
        prompts.append(p)
        return {"self_check": [{"problem": "80 米知识里没有"}], "text": "这座塔始建于明代，塔高 45 米，值得细看。", "used_attrs": ["建成", "高度"]}
    out = guide_fix.run(rec, {}, call=call)
    assert out["status"] == "fixed" and out["calls"] == 1 and "80 米知识里没有" in out["self_check"]
    assert rec["reference_narration"]["text"].startswith("这座塔始建于明代") and not rec["source"]["needs_review"]
    assert "知识没有的数字" in prompts[0] and "塔高 45 米" in prompts[0]


def test_guide_fix_keeps_old_when_not_better():
    from workbench.services.synth import guide_fix
    rec = _narr_rec("这座塔高 80 米。")
    out = guide_fix.run(rec, {}, call=lambda p: {"text": "这座塔高 90 米，全国第一。"})
    assert out["status"] == "partial" and rec["reference_narration"]["text"] == "这座塔高 80 米。" and rec["source"]["needs_review"]
    assert "没有变少" in out["actions"][-1]


def test_guide_fix_eval_refuse_rule():
    """GE 拒答样本标了问题：程序直接清掉问题标注，不调模型。"""
    from workbench.services.synth import guide_fix
    text = "嗯这个[听不清]那个塔呢，呃，[听不清]大概是明代的，啊，那个[听不清]……" * 3
    rec = {"eval_task_id": "ge_20261201_00000001", "kb_entry": dict(facts=[dict(attr="建成", value="始建于明代")], gaps=["塔内楼梯"]),
           "guide_clip": dict(source="录音笔", asr_confidence=0.5, asr_text=text, duration_sec=40),
           "eval_result": dict(issues=[dict(type="年代错误", attr="建成", guide_said="明代", kb_value="明代")]),
           "source": dict(category="拒答（低置信度）", planned_issues=[], needs_review=True, check_flags=["拒答样本不应标问题"])}
    out = guide_fix.run(rec, {}, call=lambda p: (_ for _ in ()).throw(AssertionError("不该调模型")))
    assert out["status"] == "fixed" and out["calls"] == 0 and rec["eval_result"]["verdict"] == "拒答" and not rec["source"]["needs_review"]
