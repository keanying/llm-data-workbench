"""景区用户问答表用到客服改写 / 扩写，携程优待政策 / 讲解服务按画像进 NAR 参观须知。"""
from types import SimpleNamespace

from workbench.services.synth import cs_synth, guide_synth as G, scenic_ctrip as C, scenic_qa as Q


def _q(qid, text, sid="S1", t="2024-05-01 10:00:00", ask=None):
    return dict(scenic_id=sid, scenic_name="甲景区", channel="ctrip", ask_url=f"https://you.ctrip.com/asks/detail?askId={ask or qid}", qa_id=str(ask or qid),
                an_id="", qa_type="question", qa_content=text, qa_time=t)


def _a(an, ask, text, t="2024-05-02 10:00:00", sid="S1"):
    """回答行：qa_id 填所属问题ID，an_id 是回答ID。"""
    return dict(_q(ask, text, sid, t), an_id=str(an), qa_type="answer")


def test_thread_picks_fresh_useful_answer():
    rows = [_q(100, "门票多少钱？"), _a(1, 100, "不知道"), _a(2, 100, "成人60元，学生半价", t="2024-06-01"), _a(3, 100, "50元", t="2024-01-01"),
            _q(200, "门票多少钱一张"), _a(4, 200, "以前是40元", t="2019-01-01"),  # 门票类只用 2023 年以后的回答
            _q(300, "可以带狗进去吗"), _a(5, 300, "可以，要牵绳", t="2018-03-01"),  # 不涉及价格时间的老回答可以用
            _q(400, "里面有吃饭的地方吗"), _a(6, 400, "有餐厅，套餐30元", t="2018-03-01"),  # 老回答里有价格：不用
            _q(500, "人多吗"), _a(7, 500, "你哪天去？", t="2024-03-01"),  # 反问不算回答
            _q(600, "从市区怎么去"), _a(8, 600, "坐地铁2号线到终点站", t="2015-01-01")]
    out = Q.group(rows)["S1"]
    by = {t["ask_id"]: t for t in out}
    assert set(by) == {"100", "300", "600"}
    t = by["100"]
    assert t["id"] == "ctrip_qa_100" and t["intent"] == "门票" and t["scene"] == "预订购票" and t["turns"][1]["text"] == "成人60元，学生半价"
    assert [x["role"] for x in t["turns"]] == ["游客", "客服"] and t["dataset"] == "景区问答" and t["date"] == "2024-06-01"
    assert by["300"]["intent"] == "其他" and by["300"]["kind"] == "服务规则" and by["600"]["intent"] == "交通"
    assert t["row"]["question_id"] == "100" and t["row"]["answer_id"] == "2"  # 只有问答 ID，没有回答人信息


def test_split_cap_and_supplement_filter():
    assert {Q.split_of(i) for i in range(500)} == {"train", "dev", "test"} and Q.split_of(123) == Q.split_of(123)
    rows = []
    for i in range(30):
        rows += [_q(i, f"第{i}个景点怎么坐公交去"), _a(1000 + i, i, f"坐{i}路公交车就到")]
    assert len(Q.group(rows, cap=5)["S1"]) == 5
    plan = dict(Q.thread(_q(1, "西湖和乌镇哪个更有意思"), [_a(2, 1, "看个人喜好，我更喜欢乌镇")]), split="train")
    rule = dict(Q.thread(_q(3, "能带婴儿车吗"), [_a(4, 3, "可以，有坡道")]), split="train")
    assert not Q.for_supplement(plan) and Q.for_supplement(rule) and not Q.for_supplement(dict(rule, split="test"))


def test_load_reads_file_when_no_db(tmp_path, monkeypatch):
    from workbench.services.importers import import_scenic_qa as imp
    d = tmp_path / "qa"
    d.mkdir()
    head = ",".join(imp.NAMES) + "\n"
    (d / "x.csv").write_text(head + "S1,甲景区,ctrip,https://you.ctrip.com/asks/detail?askId=9,9,,question,几点开门,2025-01-01 08:00:00,,,\n"
                             "S1,甲景区,ctrip,https://you.ctrip.com/asks/detail?askId=9,9,10,answer,早上八点半开门,2025-01-02 08:00:00,,,\n"
                             "S2,乙景区,ctrip,https://you.ctrip.com/asks/detail?askId=11,11,,question,几点开门,2025-01-01 08:00:00,,,\n"
                             "S2,乙景区,ctrip,https://you.ctrip.com/asks/detail?askId=11,11,12,answer,九点,2025-01-02 08:00:00,,,\n", encoding="utf-8")
    monkeypatch.setattr(imp, "DIR", d)
    out = Q.load(lambda *a: None, use_db=False, ids=["S1"])
    assert list(out) == ["S1"] and out["S1"][0]["intent"] == "开放时间"


def test_rewrite_uses_qa_threads(monkeypatch):
    """改写：问答表的一问一答直接按景区ID 对上（不需要携程 POI 对应关系），和包里的问答一起筛。"""
    pkg = dict(id="ctrip_qa_1", row={}, turns=[dict(seq=1, role="游客", text="几点开门", tool=None)], data_type="真实", split="train", city="上海",
               attraction_id="ctrip_99", attraction_name="某景点", intent="开放时间", scene="游前咨询", action="none", full="", url="")
    sc = dict(scenic_id="S1", scenic_name="甲景区", city="某市", province="某省", own=["甲景区"])
    qa = dict(Q.thread(_q(7, "甲景区可以带狗吗"), [_a(8, 7, "可以，要牵绳")]), city="某", split="train", _hits=[sc])
    monkeypatch.setattr(cs_synth, "load_source", lambda d, log: [pkg])
    monkeypatch.setattr(cs_synth, "qa_sources", lambda args, have, log: [qa] if "ctrip_qa_7" not in have else [])
    monkeypatch.setattr(cs_synth, "scenic_map", lambda log, d: {})
    monkeypatch.setattr(cs_synth, "name_index", lambda d, log: {})
    a = SimpleNamespace(data_dir="x", data_type="真实", split="train", city="", intent="", scenic="", scenic_city="", allow_unmapped=False,
                        no_db=False, scenic_qa=True)
    src, picked = cs_synth.select(a, log=lambda *x: None)
    assert [(s["id"], h["scenic_id"]) for s, h, _ in picked] == [("ctrip_qa_7", "S1")]  # 包里那通对不到景区（没有 POI 对应）不要
    assert cs_synth.select(SimpleNamespace(**dict(vars(a), scenic_qa=False)), log=lambda *x: None)[1] == []


def test_policy_for_profile():
    text = ("儿童：6周岁(含)以下或身高1.3米(含)以下的儿童，免费；6周岁（不含）—18周岁（含）未成年人，优惠；学生：全日制大学本科及以下学历学生，半价；"
            "老人：65周岁（含）以上的老年人门票免费；军人：凭证件免费；补充说明：以景区公告为准")
    items = C.policy_items(text)
    assert [h for h, _ in items] == ["儿童", "学生", "老人", "军人"] and "未成年人，优惠" in items[0][1]  # 没有人群开头的半句归到上一条
    assert C.policy_for(text, ["老人"]) == ["老人：65周岁（含）以上的老年人门票免费"]
    assert len(C.policy_for(text, ["儿童", "学生", "老人"])) == 2
    row = {"ctrip_preferential_policy": text, "ctrip_fac_guide": "景区讲解：备注：提供免费讲解服务，可前往一楼咨询台咨询。 | 讲解器租赁：备注：5元一个"}
    assert C.guide_service(row).startswith("景区讲解：提供免费讲解服务")
    kid = G.visit_rules_for(row, {"同行儿童数": 1, "年龄": 35})
    old = G.visit_rules_for(row, {"同行儿童数": 0, "同行长者数": 1, "年龄": 40})
    assert any(x.startswith("优待政策：儿童") for x in kid) and not any("老人" in x for x in kid)
    assert any(x.startswith("优待政策：老人") for x in old) and any("讲解" in x for x in old)
    assert G.crowds_of({"出游客群编码": "G07", "年龄": 15}) == ["儿童", "学生"]
    assert G.visit_rules_for(row) == []  # 不给画像（老调用）：不加优待政策


def test_narr_check_allows_policy_reminder():
    u = dict(facts=[dict(attr="简介", value="始建于明代")])
    plan = dict(task_params={"字数上限": 200, "讲解风格": None}, visit_rules=["优待政策：儿童：身高1.2米以下，免费；1.2米至1.4米，优惠"], taboos=[])
    _, flags = G.narr_check(u, plan, dict(text="这座塔始建于明代。小朋友身高1.2米以下免费，1.2米至1.4米有优惠。"))
    assert not any("推销" in f or "数字" in f for f in flags)
    _, flags = G.narr_check(u, plan, dict(text="这座塔始建于明代，记得去门口买票。"))
    assert any("推销「买票」" in f for f in flags)


def test_narr_check_advice_superlative_is_not_absolute():
    """「春秋来最舒服」「最适合带孩子」是游览建议（和「最好」一类），不算绝对化；「最美」「唯一」照样算。"""
    u = dict(facts=[dict(attr="最佳游玩季节", value="春季、秋季")])
    plan = dict(task_params={"字数上限": 200, "讲解风格": None}, visit_rules=[], taboos=[])
    _, flags = G.narr_check(u, plan, dict(text="春秋来最舒服，这里也最适合带孩子慢慢看碑刻。"))
    assert not any(f.startswith("绝对化") for f in flags), flags
    _, flags = G.narr_check(u, plan, dict(text="这是全国最美的碑林，唯一的。"))
    assert any("最美" in f for f in flags) and any("唯一" in f for f in flags)


def test_fill_kb_version_for_redqa(monkeypatch):
    """RedAttractionQA 样本没有知识库版本日期：补成景区表 update_time 的日期，source.kb_version_note 写明口径；景区表也没日期的不动。"""
    import json
    from contextlib import contextmanager

    from workbench.core import db
    recs = {
        "eval": [dict(k="ge_1", scenic_id="S1", record_json=json.dumps({"kb_entry": {"kb_version": None}, "source": {}}))],
        "narr": [dict(k="nar_1", scenic_id="S1", record_json=json.dumps({"sub_poi_knowledge": {"kb_version": None}, "source": {}})),
                 dict(k="nar_2", scenic_id="S9", record_json=json.dumps({"sub_poi_knowledge": {"kb_version": None}, "source": {}}))],
    }
    wrote = {}

    class Cur:
        def execute(self, sql, p=()):
            self.sql, self.p = sql, p

        def fetchone(self):
            return {"n": 1}

        def fetchall(self):
            if "kb_kind = 'redqa'" in self.sql:
                return recs["eval" if G.EVAL_TABLE in self.sql else "narr"]
            return [dict(sid="S1", update_time="2026-05-20 10:00:00")]

    class W(Cur):
        def execute(self, sql, p=()):
            super().execute(sql, p)
            if sql.startswith("UPDATE"):
                wrote[p[1]] = json.loads(p[0])

    @contextmanager
    def cursor():
        yield W()
    monkeypatch.setattr(db, "cursor", cursor)
    assert G.fill_kb_version(log=lambda m: None) == 2
    assert wrote["ge_1"]["kb_entry"]["kb_version"] == "2026-05-20" and "update_time" in wrote["ge_1"]["source"]["kb_version_note"]
    assert wrote["nar_1"]["sub_poi_knowledge"]["kb_version"] == "2026-05-20" and "nar_2" not in wrote
