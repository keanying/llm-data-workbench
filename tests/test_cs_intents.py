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
    picked = ["inpark_transport", "facility_item", "facility_status", "inpark_guide", "service", "complaint", "no_intent", "mixed", "mixed_over"]
    have = E.available(ROW, picked + ["ticket", "hours", "plan"])  # 单独勾选：不打折
    for t in picked:
        assert t in have, t
    rows = [dict(ROW, _id=f"S{i}") for i in range(400)]  # 选全部主题：资料里没有答案的主题约 3 成景区生成
    n = sum("facility_status" in E.available(r, E.ALL_TOPICS) for r in rows)
    assert 80 < n < 160 and all("complaint" in E.available(r, E.ALL_TOPICS) for r in rows[:20])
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



def test_meaningful_content_only():
    """资料占位值不当事实；资料单薄时用同景区真实问答补充；照抄资料要查出来；会话日期 / 季节写进设定。"""
    assert E.fmt_value("scenic_desc", "暂无") is None and E.fmt_value("special_open_rule_desc", "详见官网") is None
    assert E.fmt_value("is_free_flag", "0") == "否" and E.fmt_value("scenic_desc", "山水景区") == "山水景区"
    thin_row = {"_id": "S9", "_name": "某某乐园", "is_free_flag": "0", "scenic_tel_consult": "010-1"}
    f = E.topic_facts(thin_row, "ticket")
    assert f and E.thin("ticket", f) and not E.thin("ticket", E.topic_facts(ROW, "ticket"))
    qa = dict(id="q1", dataset="客服对话包", attraction_name="某某乐园", city="北京", intent="门票",
              turns=[dict(role="游客", text="门票多少钱"), dict(role="客服", text="成人票 120 元，网上买便宜点")])
    ctx = {"pool": {"门票": [qa]}, "woz": None}
    ctx["qa"] = E.map_qa(ctx["pool"], [dict(thin_row, city_name="北京市")])
    p = E.plan_job(thin_row, "ticket", 1, ctx, 7)
    assert p["supp"] and not p["thin"] and "补充资料" in E.build_prompt(thin_row, p) and "成人票 120 元" in E.build_prompt(thin_row, p)
    assert not E.useful_qa(dict(qa, turns=[dict(role="游客", text="医护有优惠吗"), dict(role="客服", text="景区介绍" * 50)]))
    assert not E.useful_qa(dict(qa, turns=[dict(role="游客", text="几点开门"), dict(role="客服", text="不清楚哦，没去过")]))
    p0 = E.plan_job(thin_row, "ticket", 1, {"pool": {}, "woz": None}, 7)
    assert p0["thin"] and E.guided(p0)
    rec = dict(turns=[dict(turn=1, role="user", text="景区怎么样"), dict(turn=2, role="agent", text="亲，" + ROW["scenic_desc"] * 1)])
    pl = dict(plan("intro"), facts={"scenic_desc": "这是一段很长的景区简介，" * 5, "scenic_core_spots": "甲山、乙湖、丙寺、丁塔、戊桥、己园、庚亭"})
    rec["turns"][1]["text"] = "亲，这是一段很长的景区简介，这是一段很长的景区简介，这是一段很长的景区简介，主要景点有甲山、乙湖、丙寺、丁塔、戊桥、己园"
    flag = E.dump_flag(pl, rec)
    assert flag and "照抄" in flag and "罗列" in flag
    sp = cs_synth.plan_session(cs_synth._seeded("season", 1))
    assert f"{sp['start'].month} 月" in cs_synth.plan_rules(sp)


def test_ticket_supplement(tmp_path):
    """补充票种价格：读模板、按景区ID 挂上，门票主题直接报价、出团体票 / 套票情境，算出来的总价不算编。"""
    import shutil
    shutil.copy(ROOT / "docs" / "模板" / "景区票价补充模板.csv", tmp_path / "景区票价_示例.csv")
    tks = E.load_tickets(tmp_path, log=lambda *a: None)
    assert len(tks) == 6 and tks[0]["price"] == "120"
    row = {"_id": "PFTSC_EXAMPLE", "_name": "示例山水景区", "scenic_tel_consult": "010-1"}  # 景区表里没有票价
    E.attach_tickets([row], tks, log=lambda *a: None)
    f = E.topic_facts(row, "ticket")
    assert "团体票 90 元" in f["ticket_products"] and "20 人起" in f["ticket_products"] and not E.thin("ticket", f)
    assert "ticket_products" in E.topic_facts(row, "booking") and "ticket" in E.available(row, ["ticket"])
    sits = {E.plan_job(row, "ticket", v, {"pool": {}, "woz": None}, 7)["situation"] for v in range(1, 120)}
    assert any("团体票" in x for x in sits) and any("年卡" in x for x in sits)
    assert not any("团体票" in x for x in {plan("ticket", v)["situation"] for v in range(1, 60)})  # 没补充票种的景区不出这类情境
    p = E.plan_job(row, "ticket", 1, {"pool": {}, "woz": None}, 7)
    assert "票种与价格" in E.build_prompt(row, p) and "推荐最合适的" in E.build_prompt(row, p)
    rec = dict(turns=[dict(turn=1, role="user", text="两大一小多少钱"), dict(turn=2, role="agent", text="成人票 120 元 × 2 + 儿童票 60 元 = 300 元，买家庭套票 280 元更划算")])
    assert not [x for x in E.quality_flags(row, p, rec) if "金额" in x] and E.dump_flag(p, rec) is None
    rec["turns"][1]["text"] = "一共 333 元"
    assert any("333" in x for x in E.quality_flags(row, p, rec))
    assert E._snap(row).strftime("%Y-%m-%d") == "2026-11-01"


def test_ota_ticket_price_table(tmp_path):
    """景区携程门票价格维表：表名 / 字段按命名规范；采集原始列名也能导；对不上、离得远、和景区表矛盾的不用；库没有时读本地 CSV。"""
    from workbench.services.importers import import_ticket_price as tp
    name = tp.TABLE.strip("`").split(".")[-1]
    assert name == "dim_prd_scenic_ctrip_ticket_price_f" and "ctrip_price" not in tp.DDL and "ota_ticket_price_amt" in tp.DDL
    src = ["scenic_id", "scenic_name", "is_free_flag", "ticket_adult_weekday_amt", "ticket_adult_peak_amt", "ticket_adult_low_amt",
           "ctrip_match_status", "ctrip_price_type_desc", "ctrip_price", "ctrip_market_price", "ctrip_booking_tags", "ctrip_distance_km", "ctrip_fetch_time"]
    rest = [s for c, s in tp.COLS if s and s not in src] + [c for c, s in tp.COLS if not s and c not in src and c != "ota_platform_code"]
    head = src + rest
    data = [["S1", "甲景区", "0", "120", "120", "", "poi_id_exact", "门票", "99", "120", "随买随用,可订今日,随时退,冬日特惠", "0.2", "2026-12-09 02:18:22"],
            ["S2", "乙景区", "1", "0", "0", "", "poi_id_exact", "免费预约", "", "", "提前3天预约", "0.1", "2026-12-09 02:18:22"],
            ["S3", "丙景区", "0", "50", "", "", "name_exact_match", "门票", "40", "", "", "30", "2026-12-09 02:18:22"],   # 按名称匹配但离 30 公里
            ["S4", "丁景区", "1", "", "", "", "poi_id_exact", "门票", "60", "", "", "0.1", "2026-12-09 02:18:22"],          # 景区表免费、OTA 收费
            ["S5", "戊景区", "0", "", "", "", "unmatched", "", "", "", "", "", "2026-12-09 02:18:22"]]
    d = tmp_path / "ticket"
    d.mkdir()
    with open(d / "dim_prd_scenic_ctrip_ticket_price_f_20261209.csv", "w", encoding="utf-8-sig", newline="") as f:
        import csv
        w = csv.writer(f)
        w.writerow(head)
        for r in data:
            w.writerow(r + [""] * len(rest))
    rows = tp.read_rows(d / "dim_prd_scenic_ctrip_ticket_price_f_20261209.csv")
    assert len(rows) == 5 and rows[0]["ota_ticket_price_amt"] == "99" and rows[0]["ota_platform_code"] == "ctrip"
    tks = E.load_ota_tickets(tmp_path, log=lambda *a: None, use_db=False)
    by = {t["scenic_id"]: t for t in tks}
    assert set(by) == {"S1", "S2"}
    assert by["S1"]["name"] == "线上购票起售价" and by["S1"]["price"] == "99" and by["S1"]["list_price"] == "120"
    assert "当天可订" in by["S1"]["note"] and "随时退" in by["S1"]["note"] and "特惠" not in by["S1"]["note"]
    assert by["S2"]["price"] == "0" and "需提前预约" in by["S2"]["note"] and "需提前 3 天预约" in by["S2"]["note"]
    row = {"_id": "S1", "_name": "甲景区", "is_free_flag": 0, "ticket_adult_weekday_amt": 120}
    E.attach_tickets([row], tks, log=lambda *a: None)
    f = E.topic_facts(row, "ticket")
    assert "线上购票起售价 99 元" in f["ticket_products"] and "当天可订" in E.topic_facts(row, "booking")["ticket_products"]
    p = E.plan_job(row, "ticket", 1, {"pool": {}, "woz": None}, 7)
    assert "只能说「XX 元起」" in E.build_prompt(row, p)


def test_zero_amount_is_not_a_price():
    """收费景区票价填 0 = 没填：不当「成人票 0 元」给模型，门票主题算单薄（有携程票价时用携程的）。"""
    row = {"_id": "Z1", "_name": "某收费景区", "is_free_flag": 0, "ticket_adult_weekday_amt": "0.000000", "ticket_adult_peak_amt": 0,
           "ticket_adult_low_amt": "0", "ticket_combo_amt": "0", "scenic_tel_consult": "010-1"}
    f = E.topic_facts(row, "ticket")
    assert not any(k.endswith("_amt") for k in f) and E.thin("ticket", f)
    row["_tickets"] = [dict(scenic_id="Z1", scenic_name="某收费景区", name="线上购票起售价", price="88", list_price="", who="", min_people="",
                            channel="线上购票", advance="", include="", note="", updated="2026-12-09")]
    f = E.topic_facts(row, "ticket")
    assert "线上购票起售价 88 元" in f["ticket_products"] and not E.thin("ticket", f)
