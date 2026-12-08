"""智能客服对话的意图分类（一级 / 二级）：分类表、生成规划、生成数据带分类、老数据推导、标注校验。不连数据库、不调模型。

    python -m pytest -q tests
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.services.synth import cs_expand as E, cs_intents as I, cs_synth  # noqa: E402
from workbench.services.labeling import standard  # noqa: E402

ROW = {"_id": "S1", "_name": "某某山湖景区", "is_free_flag": "0", "ticket_adult_weekday_amt": "60", "ticket_adult_peak_amt": "80",
       "has_online_ticket_flag": "1", "ticket_advance_days_qty": "7", "open_time_peak": "08:00", "close_time_peak": "17:00",
       "scenic_address": "某路 1 号", "has_parking_flag": "1", "scenic_tel_consult": "010-12345678", "scenic_mountain_river": "青山、碧湖",
       "scenic_core_spots": "山顶,湖心岛", "suggest_duration_desc": "半天", "scenic_desc": "山水景区", "has_guide_flag": "1"}


def plan(topic, v=1):
    return E.plan_job(ROW, topic, v, {"pool": {}, "woz": None}, 7)


def test_taxonomy_shape():
    assert len(I.LEVEL1) == 12 and len(I.rows()) == 51
    assert all(len(set(v)) == len(v) for v in I.LEVEL2.values())
    for k, (a, b) in I.REWRITE_MAP.items():
        assert I.valid(a, b), k


def test_every_level2_is_generated():
    """分类表里每个二级都有生成来源：主题下的情境 / 景点讲解 / 多意图复合。"""
    cov = {(x["l1"], x["l2"]) for t in E.TOPICS.values() for x in t["situations"]}
    cov |= {("游玩咨询", "景点讲解")} | {(I.MULTI, x) for x in I.LEVEL2[I.MULTI]}
    assert {(r["level1"], r["level2"]) for r in I.rows()} == cov
    for t in E.TOPICS.values():
        assert I.valid(*t["cat"])
        for x in t["situations"]:
            assert I.valid(x["l1"], x["l2"]), x


def test_no_data_topics_generate_guidance_only():
    """景区表没有园内资料的主题照样能生成，资料里写明未收录，提示词带不编答案的规则。"""
    have = E.available(ROW, E.ALL_TOPICS)
    for t in ("inpark_transport", "facility_item", "facility_status", "inpark_guide", "service", "complaint", "no_intent", "mixed", "mixed_over"):
        assert t in have, t
    p = plan("service")
    pr = E.build_prompt(ROW, p)
    assert "没有收录" in pr and "\n9. " in pr and "不能编" in pr
    assert E.topic_facts({"_id": "S2", "_name": "空景区"}, "facility_item")  # 没有任何字段也有「未收录」说明


def test_plan_classification():
    for t in E.TOPICS:
        for v in range(1, 6):
            p = plan(t, v)
            c = E.classify_plan(p["topic"], p["situation"], p["meta"]["name"], p["parts"])
            assert I.valid(c["level1"], c["level2"]) and c["level1"] != I.MULTI, (t, p["situation"], c)
    p = plan("mixed")
    c = E.classify_plan(p["topic"], p["situation"], p["meta"]["name"], p["parts"])
    assert c["level1"] == I.MULTI and c["level2"] == f"{len(p['parts'])} 个诉求" and len(c["items"]) == len(p["parts"])
    p = plan("mixed_over")
    assert len(p["parts"]) == 4
    c = E.classify_plan(p["topic"], p["situation"], p["meta"]["name"], p["parts"])
    assert (c["level1"], c["level2"], len(c["items"])) == (I.MULTI, "多意图超限", 3)
    # 只给主题名（老数据没存 parts）也能拆回来
    c2 = E.classify_plan(p["topic"], p["situation"], p["meta"]["name"])
    assert c2["level2"] == "多意图超限" and c2["items"] == c["items"]
    assert E.classify_plan("culture", "x")["level2"] == "景点讲解"


def test_classify_old_and_rewrite_data():
    """source 里有 intent_class 直接用；没有的按生成方式 / 主题 / 情境 / 原始意图推出来（导出、数据查看都走这里）。"""
    fixed = dict(level1="价格咨询", level2="门票价格", items=[dict(level1="价格咨询", level2="门票价格")])
    assert I.classify({"intent_class": fixed}) is fixed
    assert I.classify({"generate_method": "llm_expand", "topic": "ticket", "situation": "问有没有联票 / 套票，买哪个划算"})["level2"] == "联票套票"
    assert I.classify({"generate_method": "llm_expand", "topic": "hours", "situation": "没见过的情境"})["level2"] == "景区开放时间"
    assert I.classify({"generate_method": "llm_rewrite", "intent_type": "退改规则"})["level2"] == "退改签规则"
    assert I.classify({"generate_method": "llm_rewrite", "intent_type": "住宿"})["level1"] is None  # 认不出的留空，交给标注
    m = I.make([("价格咨询", "门票价格"), ("服务设施", "停车")])
    assert I.items_text(m) == "价格咨询/门票价格；服务设施/停车" and I.items_text(fixed) == ""


def test_generated_and_exported_record_carries_class():
    src = {"generate_method": "llm_expand", "topic": "service", "situation": "问里面能不能买到水和吃的", "topic_name": "服务设施"}
    r = {"session_id": "cs_1", "channel": "小程序", "visitor_id": "V1", "scenic_id": "S1", "scenic_name": "x", "start_time": None,
         "related_order_id": None, "end_type": "用户主动结束", "satisfaction_score": 5, "session_duration_sec": 60, "source": json.dumps(src)}
    rec = cs_synth.session_record(r, [])
    assert rec["source"]["intent_class"]["level1"] == "服务设施" and rec["source"]["intent_class"]["level2"] == "餐厅"
    assert cs_synth._ic_cols(src)[:2] == ["服务设施", "餐厅"]


def cs_sample():
    x = json.loads((ROOT / "docs" / "样例" / "标准JSON_七个数据集.json").read_text(encoding="utf-8"))
    return next(e for e in x if e["sample_id"] == "csl_cs_20260815_000231_v1")


def test_label_validation():
    base = cs_sample()
    assert standard.validate(base) == []

    def probs(f):
        x = copy.deepcopy(base)
        f(x["output"])
        return " | ".join(standard.validate(x))
    assert "不属于一级" in probs(lambda o: o["intents"][0].update(subcategory="停车"))
    assert "应为 多意图复合 / 2 个诉求" in probs(lambda o: o["intents"].pop())
    assert "多意图超限" in probs(lambda o: o.update(over_limit=True))
    assert "intent_class" in probs(lambda o: o.pop("intent_class"))
    assert "intents 应为空" in probs(lambda o: o.update(no_business_intent=True))
    ok = probs(lambda o: o.update(intents=[], no_business_intent=True, intent_class={"level1": "无业务意图", "level2": "催单"}))
    assert ok == "", ok


def test_no_deflection_padding():
    """客服不要什么都答不了：推诿话术按设定限次，条数按原文 / 资料量封顶，提示词写明只问答得了的。"""
    turns = [dict(turn=1, role="user", text="16个月宝宝适合去吗"), dict(turn=2, role="agent", text="很合适，馆内不会冷"),
             dict(turn=3, role="user", text="婴儿车能借吗"), dict(turn=4, role="agent", text="这边没有详细信息，建议到馆后咨询现场工作人员"),
             dict(turn=5, role="agent", text="为您转接人工客服"), dict(turn=6, role="agent", text="儿童票以身高为准，入园出示给现场工作人员即可")]
    rec = dict(turns=turns)
    assert [n for n, _ in cs_synth.deflections(rec)] == [4, 5]
    assert "允许 0" in cs_synth.deflect_flag(rec, dict(resolved=True, end_type="用户主动结束"))
    assert cs_synth.deflect_flag(rec, dict(resolved=False, end_type="转人工后结束")) is None
    assert cs_synth.deflect_flag(rec, dict(resolved=False, end_type="静默离开")) and \
        cs_synth.deflect_flag(rec, dict(resolved=False, end_type="静默离开"), guided=True) is None
    src = dict(turns=[dict(role="游客", text="16个月的宝宝适合带去玩吗"), dict(role="客服", text="16个月的宝宝去水族馆挺好的，不会冷的")])
    assert cs_synth.source_cap(src) == 8
    for i in range(30):
        p = cs_synth.plan_session(cs_synth._seeded("cap", i), max_n=6)
        assert p["n"] <= (8 if p["coref"] == "far" else 6)
    pr = cs_synth.build_prompt(dict(src, attraction_name="", city="", intent="游玩建议", scene="游中服务", full=""), "某水族馆", "人设", "H5",
                               cs_synth.plan_session(cs_synth._seeded("p", 1)))
    assert "不要为了凑条数" in pr and "推诿话术" in pr
    p = plan("ticket")
    assert p["session"]["n"] <= cs_synth.facts_cap(len(p["facts"])) or p["session"]["coref"]
    assert "不要为了凑条数" in E.build_prompt(ROW, p) and not E.guided(p) and E.guided(plan("service"))


def test_chitchat_is_rarest():
    """闲聊进训练集，但占比最低：在「无业务意图」里约 3%，其余主题情境等权抽取不受影响。"""
    import collections
    c = collections.Counter(plan("no_intent", v)["situation"] for v in range(1, 1201))
    chat = sum(n for s, n in c.items() if "聊" in s)
    assert 0 < chat < 1200 * 0.08
    assert "自然" in E.TOPICS["no_intent"]["rule"] and "不进意图训练集" not in I.TAXONOMY[I.NO_INTENT][3][1][0]


def test_intent_table_doc_in_sync():
    """docs/客服意图分类.md 和码表一致（改了分类 / 主题后运行 python docs/build_cs_intents.py）。"""
    sys.path.insert(0, str(ROOT / "docs"))
    import build_cs_intents
    assert build_cs_intents.check()
