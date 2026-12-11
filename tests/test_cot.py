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
