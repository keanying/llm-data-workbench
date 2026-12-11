"""文旅 CoT 标注协议 v1.2（REC）：协议原例原样通过、渲染逐字一致；工作台的 REC 标准 JSON 转成协议标注样本后通过三层质检；故意改坏的能拦住。

    python -m pytest -q tests
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.services.labeling import cot, standard  # noqa: E402

DIR = ROOT / "docs" / "样例" / "cot"
ORIG = json.loads((DIR / "REC_000001_协议原例.json").read_text(encoding="utf-8"))
STD = {x["sample_id"]: x for x in json.loads((ROOT / "docs" / "样例" / "标准JSON_七个数据集.json").read_text(encoding="utf-8"))}
CORPUS = STD["recl_5a97da24f924f00a642e32fb0b5e3c4e_v1"]
DEMO = STD["recl_demo_V90010101_P102_v1"]
NONE = STD["recl_demo_V90010101_none_v1"]


def errs(s):
    return " | ".join(cot.check(s)[0])


def test_protocol_example_passes_and_renders_identically():
    assert cot.check(ORIG) == ([], [])
    want = json.loads((DIR / "REC_000001_协议原例.inline.jsonl").read_text(encoding="utf-8"))
    assert cot.render_train(ORIG, "inline") == want
    field = cot.render_train(ORIG, "field")
    assert field["messages"][1:] != want["messages"][1:] and field["messages"][2]["content"].startswith("{")
    # field 模式没有标签：系统提示不能再要求 <think> / <answer>
    assert "<think>" not in field["messages"][0]["content"] and "<answer>" not in field["messages"][0]["content"]
    assert "<think>" in want["messages"][0]["content"]


def test_standard_converts_to_protocol_sample():
    a = cot.from_standard(CORPUS)
    assert cot.check(a) == ([], [])
    # 同一条客户语料：画像、库存与协议原例一致；产品说明只做格式清洗，不补标点、不改编号
    assert a["input"]["user_profile"] == ORIG["input"]["user_profile"]
    keep = ("product_id", "ticket_id", "product_name", "ticket_name", "ticket_price", "ticket_stock", "applicable_tourist_group_name", "desc_truncated")
    assert [{k: p[k] for k in keep} for p in a["input"]["available_products"]] == [{k: p[k] for k in keep} for p in ORIG["input"]["available_products"]]
    assert list(a["input"]) == list(ORIG["input"]) and a["input"]["purchased_products"] == []
    assert "&nbsp;" not in json.dumps(a["input"], ensure_ascii=False) and "4、提供赛车服租赁" in a["input"]["available_products"][3]["product_desc"]
    # 推理与原例同构：步骤、逐项判定、四维评分、答案（话术去掉了无依据的「趁秋天」）
    for x, y in zip(a["reasoning_content"]["steps"], ORIG["reasoning_content"]["steps"]):
        assert (x["key"], x["name"]) == (y["key"], y["name"])
        assert [(i["target_id"], i["verdict"], i.get("reason_code")) for i in x["items"]] == [(i["target_id"], i["verdict"], i.get("reason_code")) for i in y["items"]]
        assert x["calc"] == y["calc"]
    assert {k: v for k, v in a["content"].items() if k != "pitch"} == {k: v for k, v in ORIG["content"].items() if k != "pitch"}
    assert "秋天" not in a["content"]["pitch"]
    assert a["meta"]["data_flags"] == ORIG["meta"]["data_flags"]
    # 下标路径换成协议的筛选路径
    assert a["reasoning_content"]["steps"][1]["items"][0]["evidence"][0]["ref"] == "available_products[ticket_id=1405830].applicable_tourist_group_name"


def test_demo_without_ticket_ids():
    """产品示例只有产品没有票：按 product_id 认产品；已购订单改名 purchased_products；缺失字段自动上报。"""
    a = cot.from_standard(DEMO)
    assert cot.check(a) == ([], [])
    assert [i["target_id"] for i in a["reasoning_content"]["steps"][1]["items"]] == ["P101", "P102", "P103", "P104", "P105", "P106"]
    assert a["input"]["purchased_products"][0]["order_id"] == "DD20261126000101"
    assert a["reasoning_content"]["steps"][2]["evidence"] == [{"ref": "purchased_products[order_id=DD20261126000101].product_id", "value": "P101"}]
    assert any(f["code"] == "字段缺失" and "travel_date" in f["note"] for f in a["meta"]["data_flags"])


def test_no_recommendation():
    """全部否决 → 没有推荐：第 4 步可不打分；不能有「推」、runner_up 为 null，话术要引导基础票或下次再来。"""
    s = cot.from_standard(NONE)
    assert errs(s) == ""
    assert s["reasoning_content"]["steps"][3]["calc"] is None
    bad = copy.deepcopy(s)
    bad["content"]["pitch"] = "亲子研学套票这次没有余量了，它含儿童讲解和2小时导师带领的手工制作，适合6到12岁的孩子动手体验故宫文化，家长也能轻松一些，孩子更坐得住。点击收藏这个页面吧。"
    bad["content"]["runner_up"] = {"product_id": "P103", "ticket_id": None, "score": 69, "gap": 0}
    e = errs(bad)
    assert "引导买基础票或下次再来" in e and "runner_up 须为 null" in e
    bad = copy.deepcopy(s)
    bad["content"]["decision"] = "推荐"
    assert "缺少 calc" in errs(bad)


def test_broken_samples_are_caught():
    base = cot.from_standard(DEMO)

    def broken(f):
        x = copy.deepcopy(base)
        f(x, x["reasoning_content"]["steps"], x["content"])
        return errs(x)
    assert "与输入" in broken(lambda x, st, c: st[0]["evidence"][3].update(value="高"))  # 画像写错，值回查
    assert "无法回查" in broken(lambda x, st, c: st[0]["evidence"].append({"ref": "user_profile.no_such", "value": 1}))
    assert "步骤名" in broken(lambda x, st, c: st[3].update(name="综合评分")) or "应为 no=4" in broken(lambda x, st, c: st[3].update(name="综合评分"))
    assert "未逐项覆盖" in broken(lambda x, st, c: st[1]["items"].pop(0))
    assert "归因码" in broken(lambda x, st, c: st[1]["items"][2].pop("reason_code"))
    assert "库存为 0 却未排除" in broken(lambda x, st, c: st[1]["items"][5].update(verdict="推"))
    assert "总分应为" in broken(lambda x, st, c: st[3]["calc"].update(result=99))
    assert "结构错误" in broken(lambda x, st, c: c.update(pitch="太短了，点击下单"))
    assert "多余" in broken(lambda x, st, c: x.update(extra=1)) or "结构错误" in broken(lambda x, st, c: x.update(extra=1))
    # 「最晚入园」「最怕」是事实 / 叙述，不算绝对化；「最低价」算
    assert "绝对化" not in errs(base) and "绝对化" in broken(lambda x, st, c: c.update(pitch=c["pitch"].replace("最怕", "最低价也怕")))


def test_only_approved_samples_render():
    a = cot.from_standard(CORPUS)
    b = copy.deepcopy(a)
    b["meta"]["review_status"] = "submitted"
    c = copy.deepcopy(a)
    c["content"]["recommend"]["price_anchor"] = 20.0
    got = cot.render_all([a, b, c], log=lambda *_: None)
    assert [t["sample_id"] for t in got] == [a["sample_id"]]
    assert cot.check_train(got[0]) == []


def test_standard_sft_uses_protocol_rendering():
    """七个数据集的微调导出里，REC 直接用协议渲染（inline / field）；其余任务同样是 【① 步骤名】 + <answer>。"""
    t = standard.to_sft(CORPUS, "think")
    assert t["messages"] == cot.render_train(cot.from_standard(CORPUS), "inline")["messages"]
    assert standard.to_sft(CORPUS, "split")["messages"] == cot.render_train(cot.from_standard(CORPUS), "field")["messages"]
    assert standard.answer_json(t["messages"][2]["content"]) == CORPUS["output"]
    files = {m: [json.loads(x) for x in (DIR / f"REC_训练样本.{m}.jsonl").read_text(encoding="utf-8").splitlines()] for m in ("inline", "field")}
    assert [x["sample_id"] for x in files["inline"]] == [CORPUS["sample_id"], DEMO["sample_id"], NONE["sample_id"]]
    assert all(cot.check_train(x) == [] for xs in files.values() for x in xs)


def test_skill_matches_workbench():
    """docs/skill/ 里的 skill（标注团队独立运行的脚本）和工作台同一套规则：模板、Schema 相同，质检、清洗、渲染结果逐条一致；skill 样例通过。"""
    import importlib
    sk = ROOT / "docs" / "skill" / "cot-annotation-protocol"
    for a, b in (("templates/task_templates.json", "task_templates.json"), ("schemas/annotation_sample.schema.json", "annotation_sample.schema.json"),
                 ("schemas/train_sample.schema.json", "train_sample.schema.json")):
        assert json.loads((sk / a).read_text(encoding="utf-8")) == json.loads((ROOT / "docs" / "schema" / "cot" / b).read_text(encoding="utf-8")), a
    sys.path.insert(0, str(sk / "scripts"))
    try:
        cotlib, validate = importlib.import_module("cotlib"), importlib.import_module("validate")
    finally:
        sys.path.remove(str(sk / "scripts"))
    T = cotlib.load_templates()
    ex = json.loads((sk / "examples" / "REC_annotation_sample.json").read_text(encoding="utf-8"))
    samples = [ORIG, ex, cot.from_standard(CORPUS), cot.from_standard(DEMO)]
    base = cot.from_standard(DEMO)
    for f in (lambda st, c: st[3]["calc"]["terms"][2].update(coef=0.85, value=12.75), lambda st, c: c.update(pitch=c["pitch"] + "孩子一定会喜欢的。"),
              lambda st, c: st[1]["items"].pop(0), lambda st, c: c.update(pitch=c["pitch"].replace("最怕", "最低价也怕"))):
        x = copy.deepcopy(base)
        f(x["reasoning_content"]["steps"], x["content"])
        samples.append(x)
    for s in samples:
        assert validate.check_annotation(s, T) == cot.check(s), s["sample_id"]
        for m in ("inline", "field"):
            assert cotlib.render_train(s, T["REC"], m) == cot.render_train(s, m)
    assert validate.check_annotation(ex, T) == ([], [])
    for m in ("inline", "field"):
        got = [json.loads(x) for x in (sk / "examples" / f"REC_train_sample.{m}.jsonl").read_text(encoding="utf-8").splitlines()]
        assert got == [cot.render_train(ex, m)]
    # 清洗：skill 的 clean_input 与工作台一致，客户语料清洗后就是 skill 样例的 input
    assert cotlib.clean_rec_input(CORPUS["raw"], ["1137004"]) == cot._clean_rec(CORPUS["raw"], {"1137004"}) == ex["input"]
    assert cotlib.clean_rec_input(DEMO["raw"]) == cot._clean_rec(DEMO["raw"], set()) == cot.from_standard(DEMO)["input"]


def _rec_after_checkin(recommend_child=True, pitch=None, flags=()):
    """核销后推荐（协议修订 1.2.2）的构造样本：核销了一张「1大1小」亲子票，画像儿童 1 人但没有登记年龄。"""
    P = lambda pid, tid, name, price, grp: {"product_id": pid, "product_name": "某乐园", "product_desc": "含游乐项目", "ticket_id": tid, "ticket_name": name,
                                            "ticket_price": price, "ticket_stock": 600, "applicable_tourist_group_name": grp}
    inp = {"trigger_event": "核销", "trigger_product": {"product_id": 1, "ticket_id": 11},
           "user_profile": {"companion_adult_num": 1, "companion_child_num": 1, "companion_elder_num": 0, "companion_child_age": [], "price_sensitivity": "低"},
           "available_products": [P(1, 11, "【秋假】1大1小亲子票", 200.0, "亲子家庭"), P(2, 12, "儿童票", 120.0, "亲子家庭"),
                                  P(3, 13, "成人票", 195.0, "成人"), P(4, 14, "单人夜场票", 150.0, "独自旅行")]}
    it = lambda tid, v, code=None: dict({"target_id": tid, "verdict": v, "reason": "…"}, **({"reason_code": code} if code else {}))
    items = [it("11", "不推", "重复消费"), it("12", "推") if recommend_child else it("12", "不推", "已含权益"), it("13", "不推", "已含权益"), it("14", "不推", "客群不符")]
    concl3 = "重复消费：11；已含权益：" + ("13" if recommend_child else "12、13") + "；客群不符：14。"
    rcm = {"product_id": 2, "ticket_id": 12, "product_name": "某乐园", "ticket_name": "儿童票", "price_anchor": 120.0, "score": 100.0}
    calc = {"target_id": "12", "terms": [{"name": n, "weight": w, "coef": 1.0, "value": float(w)} for n, w in (("客群", 40), ("痛点", 30), ("库存", 15), ("价格", 15))],
            "result": 100.0, "compare": {"runner_up_id": None, "runner_up_score": None, "gap": None, "status": "无次优"}}
    return {"input": inp, "meta": {"data_flags": list(flags)},
            "content": {"decision": "推荐" if recommend_child else "没有推荐", "recommend": rcm if recommend_child else None, "runner_up": None,
                        "pitch": pitch or "这次买的「【秋假】1大1小亲子票」已经含大人和孩子的入园。下次想带孩子再来，记得提前预订门票。"},
            "reasoning_content": {"steps": [{"key": "traverse", "items": items}, {"key": "exclusion", "conclusion": concl3},
                                            {"key": "score", "calc": calc if recommend_child else None}]}}


def test_rec_ticket_face_trigger_and_covered():
    """协议修订 1.2.2：票名算票面人数；核销的触发票按重复消费排除，它已含的同园入园票按已含权益排除，夜场等附加项目不算；同行人数存疑要上报。"""
    face = lambda n: {k: v for k, v in cot.rec_ticket_face(n).items() if v}
    assert face("【秋假1】1大1小亲子随买随用(抖音期票)") == {"adult": 1, "child": 1, "known": True}
    assert face("2大1小家庭票") == {"adult": 2, "child": 1, "known": True}
    assert face("情侣双人票") == {"adult": 2, "known": True} and face("家庭套票") == {}
    assert face("儿童票(美团自营随买随用)") == {"child": 1, "known": True} and face("长者票") == {"elder": 1, "known": True}
    assert face("【常规】美团大学生票(随买随用)") == face("【常规】全价(抖音期票)") == {"adult": 1, "known": True}
    assert face("【遛娃节】大童|半价随买随用(美团期票)") == face("【遛娃节】小童|半价随买随用(新微信扫码)") == {"child": 1, "known": True}
    s = _rec_after_checkin()
    inp = s["input"]
    assert cot.item_key(cot.rec_trigger(inp)) == "11" and set(cot.rec_covered(inp)) == {"12", "13"}
    assert cot.rec_trigger(dict(inp, trigger_event="取消")) is None  # 取消 / 过期的订单不算已购
    g, probs = cot.rec_companion(inp)
    assert g == {"adult": 1, "child": 1, "elder": 0} and len(probs) == 1 and "年龄" in probs[0]
    # 画像只记了 1 人（一张多人票只算 1 人），按票面取大，并说明存疑
    g, probs = cot.rec_companion(dict(inp, user_profile=dict(inp["user_profile"], companion_child_num=0)))
    assert g["child"] == 1 and "画像同行人数偏少" in probs[0]
    tpl = cot.templates()["REC"]
    errs, _ = cot.check_rec(s, tpl)
    assert any("12 是同园的普通入园票" in e for e in errs) and any("同行人数存疑没上报" in e for e in errs)
    flag = {"code": "数据矛盾", "target_id": None, "note": "同行人数存疑：儿童没有登记年龄"}
    errs, _ = cot.check_rec(_rec_after_checkin(False, flags=[flag]), tpl)
    assert errs == []
    # 话术写同行人数拦下；票名里的「1大1小」是列表原文，不算
    errs, _ = cot.check_rec(_rec_after_checkin(False, pitch="带1名儿童出行，这次买的「【秋假】1大1小亲子票」已经够了。下次再来记得提前预订门票。", flags=[flag]), tpl)
    assert errs == ["话术写了同行人数「1名儿童」：上游同行人数可能按票数推算、不准，也算暴露画像，改成不带人数的说法"]


def test_rec_after_checkin_skill_matches_workbench():
    """skill（cot-annotation-protocol）的 REC 任务规则和工作台逐条一致。"""
    import importlib
    sk = ROOT / "docs" / "skill" / "cot-annotation-protocol" / "scripts"
    sys.path.insert(0, str(sk))
    try:
        validate = importlib.import_module("validate")
    finally:
        sys.path.remove(str(sk))
    tpl = cot.templates()["REC"]
    for s in (_rec_after_checkin(), _rec_after_checkin(False), _rec_after_checkin(False, pitch="带1名儿童出行，下次再来记得提前预订门票。")):
        assert validate.check_rec(s, tpl) == cot.check_rec(s, tpl)


def test_rec_covered_by_order_not_by_ticket_face():
    """已含权益按整笔订单算：同行里有的那类人，同园普通入园票都算已含（触发票只是订单里一张，其他人的票 raw 里没有）；
    套票、联票、费用包含有附加项目的升级票和夜场等附加项目照常打分（客户示例：已买成人大门票仍推亲子研学套票）；只买了夜场的不含白天入园。"""
    P = lambda tid, name, grp, **kw: dict({"product_id": tid, "product_name": "某景区", "ticket_id": tid, "ticket_name": name, "ticket_price": 100.0,
                                           "ticket_stock": 500, "applicable_tourist_group_name": grp}, **kw)
    up = {"companion_adult_num": 2, "companion_child_num": 1, "companion_elder_num": 0, "companion_child_age": [7]}
    prods = [P(1, "1大1小亲子票", "亲子家庭"), P(2, "全价票", "全客群"), P(3, "儿童票", "亲子家庭"), P(4, "全景深度游联票", "成人"),
             P(5, "亲子研学票", "亲子家庭", fee_include="门票+儿童讲解+手工材料"), P(6, "长者优惠票", "银发游"), P(7, "夜场灯光秀专场票", "情侣/朋友")]
    inp = {"trigger_event": "核销", "trigger_product": {"product_id": 1, "ticket_id": 1}, "user_profile": up, "available_products": prods}
    assert set(cot.rec_covered(inp)) == {"2", "3"}  # 2 个大人：触发票票面只有 1 大，另一位的票在同一订单里，全价票照样算已含
    night = dict(inp, trigger_product={"product_id": 7, "ticket_id": 7})
    assert cot.rec_covered(night) == {}  # 只买了夜场，白天入园票不算已含
    # 只买了游船：含同一个游船项目的组合票算已含（客户 PPT「已购产品不再推」）；不含游船的桨板、含游船的套票照常打分
    boat = [P(21, "汉仙湖游船票(线上)", "全客群"), P(22, "汉仙湖游船票+景区交通", "全客群"), P(23, "汉仙山+汉仙湖+游船(套票)", "全客群"),
            P(24, "桨板/皮划艇(单人票)", "独自旅行")]
    one = {"companion_adult_num": 1, "companion_child_num": 0, "companion_elder_num": 0, "companion_child_age": []}
    binp = {"trigger_event": "核销", "trigger_product": {"product_id": 21, "ticket_id": 21}, "user_profile": one, "available_products": boat}
    assert set(cot.rec_covered(binp)) == {"22"}
    assert cot.rec_extra(P(8, "门票+索道套票", "全客群")) and not cot.rec_extra(P(9, "【常规】美团成人票(随买随用)", "成人"))


def _ticket_rows():
    """构造的票种表导出行（ods_prd_scenic_tickets_d_f，CSV 读出来全是字符串）。"""
    base = {"ticket_type": "1", "ticket_type_name": "门票", "ticket_group_name": "全天票", "is_free_flag": "0", "is_main_ticket_flag": "1", "stock_status": "1",
            "advance_booking_days": "0", "yearly_sale_count": "100", "refund_tag": "无忧退", "create_time": "2026-12-11 04:00:00", "ctrip_poi_id": "1"}
    R = lambda sid, sname, tid, name, people, price, **kw: {**base, "scenic_id": sid, "scenic_name": sname, "ticket_id": tid, "ticket_name": name,
                                                            "people_type": people, "ticket_price": price, "ticket_price_num": price, "product_id": tid,
                                                            "ticket_desc": f"适用人群：{people}。 | 规则：随买随用", **kw}
    return [R("SC1", "某乐园", "901", "成人票", "成人票", "200.00", yearly_sale_count="5000"),
            R("SC1", "某乐园", "902", "老人票", "老人票", "100.00"),
            R("SC1", "某乐园", "903", "夜游票", "不限人群", "80.00", ticket_type="7", ticket_type_name="夜游", ticket_group_name="夜游",
              is_main_ticket_flag="0", ticket_desc="19:00 入园，含灯光秀，加购立减10元"),
            R("SC1", "某乐园", "904", "讲解器租赁", "不限人群", "20.00", ticket_type="8", stock_status="0", is_main_ticket_flag="0"),
            R("SC1", "某乐园", "905", "成人票", "成人票", "200.00", yearly_sale_count="1"),  # 同名同价重复的只留一个
            R("SC1", "某乐园", "906", "儿童票", "儿童票", ""),  # 没有价格，不挂
            R("SC2", "某岩", "P77", "成人票", "成人票", "14.90", ticket_group_name="某岩门票")]


def _rec_with_tickets(decision="没有推荐", pitch=None, stock_status="1"):
    s = _rec_after_checkin(False, flags=[{"code": "数据矛盾", "target_id": None, "note": "同行人数存疑：儿童没有登记年龄"}])
    raw = dict(s["input"], scenic={"scenic_id": "SC1", "scenic_name": "某乐园"})
    (ts,) = cot.rec_tickets_for([raw], [r if r["ticket_id"] != "903" else dict(r, stock_status=stock_status) for r in _ticket_rows()])
    s["input"] = dict(raw, scenic_tickets=ts)  # 协议 input 里携程票种和可售列表并列（标准 JSON 里在 knowledge，raw 不动）
    it = lambda tid, v, code=None: dict({"target_id": tid, "verdict": v, "reason": "…"}, **({"reason_code": code} if code else {}))
    items = s["reasoning_content"]["steps"][0]["items"]
    items += [it("901", "不推", "已含权益"), it("902", "不推", "客群不符"), it("904", "不推", "售罄")]
    concl = s["reasoning_content"]["steps"][1]
    concl["conclusion"] = "重复消费：11；已含权益：12、13、901；客群不符：14、902；售罄：904。"
    if decision == "推荐":
        items.append(it("903", "推"))
        terms = [{"name": n, "weight": w, "coef": c, "value": w * c} for n, w, c in (("客群", 40, 0.6), ("痛点", 30, 1.0), ("库存", 15, 1.0), ("价格", 15, 1.0))]
        s["reasoning_content"]["steps"][2]["calc"] = {"target_id": "903", "terms": terms, "result": 84.0,  # 903 不限人群：泛化客群 0.6
                                                       "compare": {"runner_up_id": None, "runner_up_score": None, "gap": None, "status": "无次优"}}
        s["content"] = {"decision": "推荐", "recommend": {"product_id": "903", "ticket_id": "903", "product_name": "夜游", "ticket_name": "夜游票",
                                                          "price_anchor": 80.0, "score": 84.0}, "runner_up": None,
                        "pitch": pitch or "白天玩累了也别急着走，夜游票 19:00 入园，含灯光秀，加购 80 元就能把这一天延长到晚上。现在就加购夜游票吧。"}
    else:
        items.append(it("903", "不推", "客群不符"))
        concl["conclusion"] = concl["conclusion"].replace("902；", "902、903；")
        if pitch:
            s["content"]["pitch"] = pitch
    return s, ts


def test_rec_scenic_tickets_attach():
    """携程票种按景区 ID 找：CSV 字符串转类型、同名同价去重、没有价格的不要；ID 对不上的不找（名字相近也不找）；raw 不动。
    标准 JSON 里票种放在 knowledge.scenic_tickets，转协议样本时并进 input；证据 type 写 knowledge。"""
    raws = [{"request_id": "r1", "scenic": {"scenic_id": "SC1", "scenic_name": "某乐园"}, "available_products": []},
            {"request_id": "r2", "scenic": {"scenic_id": "OTHER", "scenic_name": "某县某岩景区"}, "available_products": []}]
    before = copy.deepcopy(raws)
    ts = cot.rec_tickets_for(raws, _ticket_rows())
    assert raws == before and ts[1] is None
    assert [t["ticket_id"] for t in ts[0]] == ["901", "902", "903", "904"]  # 主票、年销量在前；905 重复、906 没价格
    t = ts[0][0]
    assert t["ticket_price_num"] == 200.0 and t["ticket_type"] == 1 and t["stock_status"] == "1" and t["ticket_desc"] == "适用人群：成人票。| 规则：随买随用"
    assert "scenic_id" not in t and "create_time" not in t and "ctrip_poi_id" not in t
    assert cot.rec_tickets_for([dict(raws[1], scenic={"scenic_id": "SC2", "scenic_name": "某岩"})], _ticket_rows())[0][0]["ticket_id"] == "P77"
    assert cot.rec_ticket_row(dict(_ticket_rows()[0], ticket_price_num="", is_free_flag="1"))["ticket_price_num"] == 0.0  # 免费票按 0 元
    # 标准 JSON：raw 原样、票种在 knowledge；协议 input 带上票种；knowledge 证据能回查
    std = copy.deepcopy(DEMO)
    std["knowledge"] = {"scenic_tickets": ts[0]}
    st = std["reasoning"]["steps"][0]
    st["evidence"].append({"type": "knowledge", "ref": "scenic_tickets[0].people_type", "quote": "成人票"})
    x = cot.from_standard(std)
    assert x["input"]["scenic_tickets"] == ts[0] and "scenic_tickets" not in std["raw"]
    assert {"ref": "scenic_tickets[ticket_id=901].people_type", "value": "成人票"} in x["reasoning_content"]["steps"][0]["evidence"]
    probs = standard.validate(std)
    assert not [p for p in probs if "knowledge" in p or "scenic_tickets[0]" in p or "Schema" in p], probs


def test_rec_scenic_tickets_rules():
    """携程票种和上游可售产品一起逐项遍历：同行已有那类人的入园票按已含权益排除、不可售的不能推、推荐它时按映射字段核对、库存系数按在售状态。"""
    tpl = cot.templates()["REC"]
    s, _ = _rec_with_tickets()
    inp = cot.clean_rec_input(s["input"])
    assert [cot.item_key(x) for x in cot.cover_items(inp, next(t for t in tpl["steps"] if t["key"] == "traverse")["items_cover"])] == \
        ["11", "12", "13", "14", "901", "902", "903", "904"]
    assert cot.cover_items({"available_products": [{"ticket_id": 1}]}, ["available_products[*]", "scenic_tickets[*]"]) == [{"ticket_id": 1}]  # 没挂票种
    assert set(cot.rec_covered(inp)) == {"12", "13", "901"}  # 携程成人票：同行有成人，已含；老人票、夜游、讲解不算
    assert cot.check_rec(s, tpl) == ([], [])
    bad = copy.deepcopy(s)
    bad["reasoning_content"]["steps"][0]["items"][4].update(verdict="推", reason_code=None)
    assert any("901 是同园的普通入园票" in e for e in cot.check_rec(bad, tpl)[0])
    bad = copy.deepcopy(s)
    bad["reasoning_content"]["steps"][0]["items"][6].update(verdict="推", reason_code=None)
    assert any("904 携程票种不可售（stock_status 0）却未排除" in e for e in cot.check_rec(bad, tpl)[0])
    # 含本景区门票的多景区联票（A门票+本景区门票）：本景区入园已含 → 已含权益；同园套票 / 全景联票照常打分（PPT P102、P103）
    joint = copy.deepcopy(s)
    prods = joint["input"]["available_products"]
    base = dict(prods[0], applicable_tourist_group_name="不限人群", ticket_price=260.0)
    prods += [dict(base, product_id=7, ticket_id=21, product_name="某水世界+某乐园", ticket_name="某水世界门票+某乐园门票"),
              dict(base, product_id=8, ticket_id=22, product_name="某乐园", ticket_name="某乐园亲子研学套票（门票+儿童讲解+手工）"),
              dict(base, product_id=9, ticket_id=23, product_name="某乐园", ticket_name="某乐园全景深度游联票")]
    jinp = cot.clean_rec_input(joint["input"])
    cov = cot.rec_covered(jinp)
    assert "21" in cov and "22" not in cov and "23" not in cov
    items, fixed = cot.rec_prefill(jinp)
    j21 = next(i for i in items if i["target_id"] == "21")
    assert "21" in fixed and j21["reason_code"] == "已含权益" and "联票" in j21["reason"]
    assert any(e["ref"] == "scenic.scenic_name" for e in j21["evidence"])
    joint["reasoning_content"]["steps"][0]["items"] += [{"target_id": "21", "verdict": "推", "reason": "…"}]
    assert any("21 是含本景区门票的联票" in e for e in cot.check_rec(joint, tpl)[0])
    # 一定要给一个推荐：还有没被一票否决的候选（评分较低）就不能「没有推荐」
    left = copy.deepcopy(s)
    it903 = next(i for i in left["reasoning_content"]["steps"][0]["items"] if i["target_id"] == "903")
    it903.update(reason_code="评分较低")
    assert any("903 没被一票否决，不能「没有推荐」" in e for e in cot.check_rec(left, tpl)[0])
    it903.update(reason_code="年龄不符", reason="说明限 7 周岁以上，同行儿童年龄未登记，无法核对")
    assert any("903 判「年龄不符」的理由是年龄 / 身高没登记" in e for e in cot.check_rec(left, tpl)[0])
    # 没有推荐时引导买票可以写票价，但要是候选里的价格
    ok, _ = _rec_with_tickets(pitch="这次买的「【秋假】1大1小亲子票」已经含入园。下次带家里老人一起来，老人票 100 元，记得提前预订门票。")
    assert cot.check_rec(ok, tpl) == ([], [])
    bad, _ = _rec_with_tickets(pitch="这次买的「【秋假】1大1小亲子票」已经含入园。下次带家里老人一起来，老人票 90 元，记得提前预订门票。")
    assert cot.check_rec(bad, tpl)[0] == ["话术金额 90 元不是候选票价，也不在说明里"]
    # 推荐携程夜游票：产品名取票组名、价格锚点取 ticket_price_num、说明里的金额也能写；在售 1.0，状态未知 0.85
    rec, _ = _rec_with_tickets("推荐")
    assert cot.check_rec(rec, tpl) == ([], [])
    leak = copy.deepcopy(rec)  # 话术写了推荐票自己说明里没有的票务规则（串用别的票）
    leak["content"]["pitch"] = leak["content"]["pitch"].replace("现在就加购", "无需取票，现在就加购")
    assert any("话术写了「无需取票」" in e for e in cot.check_rec(leak, tpl)[0])
    # 产品适配客群（游客客群字典里的值）和游客客群不一致，客群系数不能 1.0；分差接近的校验通过但要人工复核
    std = copy.deepcopy(DEMO)
    rid = cot.item_key(std["output"]["recommend"])
    prod = next(p for p in std["raw"]["available_products"] if cot.item_key(p) == rid)
    prod["applicable_tourist_group_name"] = "学生团体"
    assert any("和游客客群「" in e and "客群不符" in e for e in standard.validate(std))  # 明确不一致：不管系数几档都要排除
    std = copy.deepcopy(DEMO)
    std["reasoning"]["steps"][3]["calc"]["compare"].update(status="接近")
    assert standard.review_reasons(std) and standard.review_reasons(DEMO) == []
    full = copy.deepcopy(rec)  # 不限人群的票客群系数写成 1.0：协议 5.4 泛化客群只能 0.6
    t0 = full["reasoning_content"]["steps"][2]["calc"]["terms"][0]
    t0.update(coef=1.0, value=40.0)
    full["reasoning_content"]["steps"][2]["calc"]["result"] = full["content"]["recommend"]["score"] = 100.0
    assert any("「客群」系数应为 0.6" in e for e in cot.check_rec(full, tpl)[0])
    bad = copy.deepcopy(rec)
    bad["content"]["recommend"]["product_name"] = "某乐园"
    assert "推荐品名称与库存不一致" in cot.check_rec(bad, tpl)[0]
    unk, _ = _rec_with_tickets("推荐", stock_status="")
    assert any("「库存」系数应为 0.85（携程在售状态未知" in e for e in cot.check_rec(unk, tpl)[0])
    gone, _ = _rec_with_tickets("推荐", stock_status="0")
    assert "推荐的携程票种不可售" in cot.check_rec(gone, tpl)[0]
    # skill（cot-annotation-protocol）逐条一致；清洗一致
    import importlib
    sk = ROOT / "docs" / "skill" / "cot-annotation-protocol" / "scripts"
    sys.path.insert(0, str(sk))
    try:
        validate, cotlib = importlib.import_module("validate"), importlib.import_module("cotlib")
    finally:
        sys.path.remove(str(sk))
    for x in (s, ok, bad, rec, unk, gone):
        assert validate.check_rec(x, tpl) == cot.check_rec(x, tpl)
    assert cotlib.clean_rec_input(s["input"]) == cot._clean_rec(s["input"], set())
    assert validate.cover_items(inp, ["available_products[*]", "scenic_tickets[*]"]) == cot.cover_items(inp, ["available_products[*]", "scenic_tickets[*]"])


def test_ev_value_tolerates_non_string_quote():
    """模型把数组字段的 quote 写成数组、数字写成数字时，按原值比对，不报异常。"""
    inp = {"user_profile": {"interest_tags_top3": ["主题游乐", "古建美学"], "visitor_age": 35}}
    ev = lambda ref, q: {"type": "raw", "ref": ref, "quote": q}
    assert cot._ev_value(inp, ev("user_profile.interest_tags_top3", ["主题游乐", "古建美学"]))["value"] == ["主题游乐", "古建美学"]
    assert cot._ev_value(inp, ev("user_profile.visitor_age", 35))["value"] == 35
    assert cot._ev_value(inp, ev("user_profile.interest_tags_top3", ["主题游乐"])) is None
    long = {"scenic_tickets": [{"ticket_id": "9", "suitable_people_desc": "此票适用于1名成人+1名儿童共同使用，2人须同时入园。1.3米以下免票。"}]}
    assert cot._ev_value(long, {"type": "knowledge", "ref": "scenic_tickets[ticket_id=9].suitable_people_desc", "quote": "2人须同时入园"})["value"].startswith("此票")
    assert cot._ev_value(long, {"type": "knowledge", "ref": "scenic_tickets[ticket_id=9].suitable_people_desc", "quote": "3人须同时入园"}) is None


def test_rec_night_entry_ticket_is_covered():
    """写明「16:00后入园」的夜场票是晚入园的门票：全天入园票的订单已含（不限人群：同行有人就算）；没写入园时间的夜场（活动场次）照常打分。"""
    s, _ = _rec_with_tickets()
    row = dict(_ticket_rows()[2], ticket_id="907", ticket_group_name="冰雪季夜场票(16:00后入园)", ticket_name="可选人群", people_type="不限人群")
    inp = cot.clean_rec_input(dict(s["input"], scenic_tickets=s["input"]["scenic_tickets"] + [cot.rec_ticket_row(row)]))
    cov = cot.rec_covered(inp)
    assert "907" in cov and "903" not in cov and "14" not in cov  # 903「夜游票」、14「单人夜场票」没写入园时间
    p = next(x for x in cot.rec_products(inp) if cot.item_key(x) == "907")
    assert cot.rec_night_entry(p) and not cot.rec_night_entry(dict(p, fee_include="含灯光秀观演位"))


def test_rec_prefill_and_autofix():
    """提速：程序能定的一票否决预填（重复消费、已含权益、售罄、同行没有的那类人的入园票），其余留空；rec_autofix 只修算术和格式。"""
    s, _ = _rec_with_tickets()
    inp = cot.clean_rec_input(s["input"])
    items, fixed = cot.rec_prefill(inp)
    got = {x["target_id"]: (x["verdict"], x.get("reason_code")) for x in items}
    assert [x["target_id"] for x in items] == ["11", "12", "13", "14", "901", "902", "903", "904"]
    assert got == {"11": ("不推", "重复消费"), "12": ("不推", "已含权益"), "13": ("不推", "已含权益"), "14": ("", None), "901": ("不推", "已含权益"),
                   "902": ("不推", "客群不符"), "903": ("", None), "904": ("不推", "售罄")} and fixed == {"11", "12", "13", "901", "902", "904"}
    ev = {x["target_id"]: x["evidence"] for x in items}
    assert ev["901"][-1] == {"type": "knowledge", "ref": "scenic_tickets[ticket_id=901].people_type", "quote": "成人票"}
    assert {"type": "raw", "ref": "user_profile.companion_elder_num", "quote": "0"} in ev["902"]
    # autofix：DEMO 的算术改坏、quote 写成数字 / 数组，修回来后和原样一致；判断不动
    std = copy.deepcopy(DEMO)
    calc = std["reasoning"]["steps"][3]["calc"]
    calc["terms"][0]["value"], calc["result"] = 1.0, 1.0
    std["output"]["recommend"]["score"] = 2.0
    e0 = std["reasoning"]["steps"][0]["evidence"]
    num = next(e for e in std["reasoning"]["steps"][1]["items"][0]["evidence"] if e["type"] == "raw")
    changes = cot.rec_autofix(std)
    assert calc["result"] == DEMO["reasoning"]["steps"][3]["calc"]["result"] == std["output"]["recommend"]["score"] and changes
    assert std["output"]["pitch"] == DEMO["output"]["pitch"] and e0 == DEMO["reasoning"]["steps"][0]["evidence"] and num
    assert cot.rec_autofix(copy.deepcopy(DEMO)) == []
    # 规则能算出来的系数（库存、价格）写错：按规则改回，分数跟着重算
    std = copy.deepcopy(DEMO)
    terms = std["reasoning"]["steps"][3]["calc"]["terms"]
    want = {t["name"]: t["coef"] for t in terms}
    for t in terms:
        if t["name"] in ("库存", "价格"):
            t["coef"] = 0.4 if t["coef"] != 0.4 else 1.0
    ch = cot.rec_autofix(std)
    assert {t["name"]: t["coef"] for t in terms} == want and any("系数按规则改为" in c for c in ch)
    assert standard.validate(std) == []
    # 引用路径取不到：报错说明这个编号实际在哪个列表 / 这一项有哪些字段
    std = copy.deepcopy(DEMO)
    tid = std["raw"]["available_products"][0]["ticket_id"]
    std["reasoning"]["steps"][4]["evidence"].append({"type": "knowledge", "ref": f"scenic_tickets[ticket_id={tid}].ticket_desc", "quote": "x"})
    std["reasoning"]["steps"][4]["evidence"].append({"type": "raw", "ref": f"available_products[ticket_id={tid}].no_such", "quote": "x"})
    msgs = [m for m in standard.validate(std) if m.startswith("MM4")]
    assert any("在 raw 的 available_products 里" in m for m in msgs) and any("没有字段 no_such" in m for m in msgs)
    # 长说明里两段原文调了顺序：quote 换成原文里覆盖这几段的那一整段
    std = copy.deepcopy(DEMO)
    prod = std["raw"]["available_products"][0]
    prod["product_desc"] = "【开放时间】09:00-17:00 【取票地点】景区售票处 【入园凭证】商家电子票 【联系电话】0000"
    ref = f"available_products[ticket_id={prod['ticket_id']}].product_desc"
    std["reasoning"]["steps"][4]["evidence"].append({"type": "raw", "ref": ref, "quote": "【入园凭证】商家电子票 【取票地点】景区售票处"})
    assert any("换成原文" in c for c in cot.rec_autofix(std))
    assert std["reasoning"]["steps"][4]["evidence"][-1]["quote"] == "【取票地点】景区售票处 【入园凭证】商家电子票"


def test_rec_autofix_calc_aliases_and_step3():
    """模型自起字段名的 calc（dims / dimensions、recommend 包一层、runner_up 嵌套）改回协议结构；第 ③ 步漏列的不推项按归因码补上；推的项去掉 null 归因码。"""
    std = copy.deepcopy(DEMO)
    calc = std["reasoning"]["steps"][3]["calc"]
    cmp_ = calc["compare"]
    alias = {"recommend": {"ticket_id": calc["target_id"], "dims": [{"dim": t["name"], "weight": t["weight"], "coef": t["coef"], "basis": t.get("basis", "")}
                                                                    for t in calc["terms"]], "total": 0},
             "compare": {"runner_up": {"ticket_id": cmp_["runner_up_id"], "score": cmp_["runner_up_score"]}, "gap": cmp_["gap"], "level": cmp_["status"]}}
    std["reasoning"]["steps"][3]["calc"] = alias
    no = [it for it in std["reasoning"]["steps"][1]["items"] if it["verdict"] == "不推"]
    std["reasoning"]["steps"][2]["content"] = std["reasoning"]["steps"][2]["content"].replace(no[-1]["target_id"], "")
    yes = next(it for it in std["reasoning"]["steps"][1]["items"] if it["verdict"] == "推")
    yes["reason_code"] = None
    std["reasoning"]["steps"][3]["evidence"] = []
    changes = cot.rec_autofix(std)
    assert std["reasoning"]["steps"][3]["evidence"][0]["ref"] == "REC-四维评分"
    got = std["reasoning"]["steps"][3]["calc"]
    assert [t["name"] for t in got["terms"]] == [t["name"] for t in calc["terms"]] and got["result"] == calc["result"]
    assert got["target_id"] == calc["target_id"] and got["compare"] == cmp_
    assert no[-1]["target_id"] in std["reasoning"]["steps"][2]["content"] and "reason_code" not in yes
    assert any("补列" in c for c in changes) and standard.validate(std) == []
    # 没有推荐时骨架留下的空 calc 清成 null
    blank = {"target_id": "", "terms": [{"name": "", "weight": None, "coef": None, "value": None, "basis": ""}], "result": 0,
             "compare": {"runner_up_id": None, "runner_up_score": None, "gap": None, "status": ""}}
    assert cot.rec_calc_normalize(blank, {"decision": "没有推荐", "recommend": None})[0] is None


def test_skill_scripts_tickets_prefill_and_fix(tmp_path):
    """skill 脚本：new_sample.py REC --tickets 从票种 CSV 生成骨架（raw 原样、票种在 knowledge、第 ② 步预填）；validate.py --fix 另存修正后的样本。"""
    import csv
    import importlib
    import importlib.util
    sk = ROOT / "docs" / "skill" / "wenlv-ai-label" / "scripts"

    def load(name):  # 两个 skill 都有 validate.py / new_sample.py，按文件路径加载，不和已导入的同名模块混
        spec = importlib.util.spec_from_file_location(f"wenlv_{name}", sk / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(sk))
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.path.remove(str(sk))
        return mod
    new_sample, sk_validate = load("new_sample"), load("validate")
    s, _ = _rec_with_tickets()
    raw = {k: v for k, v in s["input"].items() if k != "scenic_tickets"}
    raw.update(request_id="r1", request_time="2026-11-15", user_profile=dict(raw["user_profile"], visitor_id="v1", visitor_group_name="亲子家庭"))
    (tmp_path / "raw.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    rows = _ticket_rows()
    with open(tmp_path / "t.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    assert new_sample.main(["REC", "--raw", str(tmp_path / "raw.json"), "--tickets", str(tmp_path / "t.csv"), "-o", str(tmp_path / "s.json")]) == 0
    (tmp_path / "t_gbk.csv").write_text((tmp_path / "t.csv").read_text(encoding="utf-8-sig"), encoding="gb18030")  # Excel 另存的 GBK
    assert new_sample.main(["REC", "--raw", str(tmp_path / "raw.json"), "--tickets", str(tmp_path / "t_gbk.csv"), "-o", str(tmp_path / "s2.json")]) == 0
    assert (tmp_path / "s2.json").read_text(encoding="utf-8") == (tmp_path / "s.json").read_text(encoding="utf-8")
    x = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    assert x["raw"] == raw and [t["ticket_id"] for t in x["knowledge"]["scenic_tickets"]] == ["901", "902", "903", "904"]
    assert [(i["target_id"], i["verdict"]) for i in x["reasoning"]["steps"][1]["items"]][-4:] == [("901", "不推"), ("902", "不推"), ("903", ""), ("904", "不推")]
    std = copy.deepcopy(DEMO)
    std["reasoning"]["steps"][3]["calc"]["result"] = 1.0
    (tmp_path / "d.json").write_text(json.dumps(std, ensure_ascii=False), encoding="utf-8")
    with __import__("pytest").raises(SystemExit):
        sk_validate.main([str(tmp_path / "d.json"), "--fix"])  # 不给 --write 不改
    sk_validate.main([str(tmp_path / "d.json"), "--fix", "--write", str(tmp_path / "d2.json")])
    assert json.loads((tmp_path / "d2.json").read_text(encoding="utf-8"))["reasoning"]["steps"][3]["calc"]["result"] == DEMO["reasoning"]["steps"][3]["calc"]["result"]


def test_skill_label_rec_offline(tmp_path, capsys, monkeypatch):
    """skill 的 label_rec.py（不联网，用假模型）：--raw 自动生成骨架和预填；模型只回待判项和其余步骤，程序并回预填、--fix、质检通过；
    第一版输出不是 JSON 时把问题交回重写；--dry-run 只打印提示词；没设 Key 环境变量时报错。"""
    import importlib.util
    sk = ROOT / "docs" / "skill" / "wenlv-ai-label" / "scripts"
    spec = importlib.util.spec_from_file_location("wenlv_label_rec", sk / "label_rec.py")
    lr = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(sk))
    try:
        spec.loader.exec_module(lr)
    finally:
        sys.path.remove(str(sk))
    (tmp_path / "raw.jsonl").write_text(json.dumps(DEMO["raw"], ensure_ascii=False) + "\n", encoding="utf-8")
    lr.main(["--raw", str(tmp_path / "raw.jsonl"), "--dry-run"])
    assert "# 程序算好的提示" in capsys.readouterr().out
    a = lr.argparse.Namespace(raw=str(tmp_path / "raw.jsonl"), tickets=None, skeletons=None, annotator="llm", origin="真实")
    skel = lr.load_skeletons(a)[0]
    left = {it["target_id"] for it in lr.todo(skel)}
    steps = DEMO["reasoning"]["steps"]
    answer = {"items": [it for it in steps[1]["items"] if it["target_id"] in left],
              "steps": [{k: v for k, v in s.items() if k != "items"} for s in steps], "summary": DEMO["reasoning"]["summary"],
              "output": DEMO["output"], "data_flags": DEMO["meta"].get("data_flags") or [], "tags": ["测试"], "difficulty": "中", "notes": "假模型"}

    class Fake:
        model, calls = "fake-model", 0

        def json(self, prompt):
            self.calls += 1
            if self.calls == 1:
                raise ValueError("模型没有输出 JSON")
            assert "上一版输出不是合法 JSON" in prompt
            return copy.deepcopy(answer)
    fake = Fake()
    std, probs, _ = lr.label_one(fake, lr.load_refs(), skel, 4, lambda m: None)
    assert probs == [] and fake.calls == 2 and std["quality"]["needs_review"] is False and std["meta"]["model"] == "fake-model"
    assert std["raw"] == DEMO["raw"] and std["output"]["recommend"] == DEMO["output"]["recommend"]
    # 第一版问题少但要模型改（两个「推」），第二版只剩话术超长：取第二版交给压缩，不退回第一版
    two = copy.deepcopy(answer)
    i = next(k for k, it in enumerate(two["items"]) if it["verdict"] == "不推" and it["target_id"] != DEMO["output"]["recommend"].get("product_id"))
    two["items"][i] = dict(two["items"][i], verdict="推", reason_code=None)
    long_ = copy.deepcopy(answer)
    pitch = DEMO["output"]["pitch"]
    long_["output"] = dict(long_["output"], pitch="园区环境很好，适合慢慢逛。" * 8 + pitch)

    class Fake2:
        model, calls, short = "fake-model", 0, 0

        def json(self, prompt):
            self.calls += 1
            if prompt.startswith("把下面这段改写到"):
                self.short += 1
                return {"text": DEMO["output"]["pitch"]}
            return copy.deepcopy(two if self.calls == 1 else long_)
    fake = Fake2()
    std, probs, _ = lr.label_one(fake, lr.load_refs(), skel, 4, lambda m: None)
    assert probs == [] and fake.short >= 1 and std["output"]["pitch"] == DEMO["output"]["pitch"]
    # 程序按规则改了系数、总分变了，正文还写着模型原来的总分：交回模型同步
    stale = copy.deepcopy(answer)
    calc = stale["steps"][3]["calc"]
    price = next(t for t in calc["terms"] if t["name"] == "价格")
    old = calc["result"] + 15 * (1 - price["coef"]) if price["coef"] < 1 else calc["result"] - 15 * 0.3
    price.update(coef=1.0 if price["coef"] < 1 else 0.7, value=15 * (1.0 if price["coef"] < 1 else 0.7))
    calc["result"] = old
    stale["steps"][3]["content"] = f"推荐总分 {old:g} 分。"
    got = lr.assemble(skel, stale)
    if abs(got["reasoning"]["steps"][3]["calc"]["result"] - old) > 0.01:
        assert any(f"总分从 {old:g} 改成了" in x for x in got.pop("_stale"))
    assert lr.assemble(skel, copy.deepcopy(answer)).pop("_stale") == []
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with __import__("pytest").raises(SystemExit):
        lr.Model(lr.argparse.Namespace(base_url="http://127.0.0.1:9", model="m", timeout=1, extra={}, key_env="LLM_API_KEY"))
