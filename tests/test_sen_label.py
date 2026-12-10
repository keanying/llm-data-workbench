"""SEN 评价情感：评论表一行 → 模型标注 → 校验 → 写回 AI 结果列（模型、数据库都用替身）。"""
import copy
import json
from pathlib import Path
import pytest

from workbench.services.labeling import sen_codes, sen_label, standard


@pytest.fixture(autouse=True)
def _no_history(monkeypatch):
    """默认没有工作台历史思维链（单测不连库）；测历史跳过的用例自己再改。"""
    from workbench.services.labeling import sen_label as _sl
    monkeypatch.setattr(_sl, "count_labeled", lambda a, cur=None: 0)
    monkeypatch.setattr(_sl, "history_ids", lambda cur, uks: set())

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = json.loads((ROOT / "docs" / "样例" / "标准JSON_七个数据集.json").read_text(encoding="utf-8"))
BY_ID = {x["sample_id"]: x for x in EXAMPLES}


def table_row(x, **kw):
    """样例 raw → 评论表导出的一行（JSON 列是文本，带 AI 结果列）。"""
    r = copy.deepcopy(x["raw"])
    for k in standard.SEN_JSON_COLS:
        r[k] = None if r[k] is None else json.dumps(r[k], ensure_ascii=False)
    r.update(label_review_flag=0, id=1, comment_uk=x["meta"]["source_record_id"], commenter_id="u123", commenter_name="张小三",  # 表里还有的列：不进 raw
             extra_content=json.dumps({"score": 5.0, "user_avatar": "https://a/av.jpg"}), crawl_time="2026-08-27 09:27:44", source_box="b1", mark_word_tags=None)
    r.update({k: None for k in standard.SEN_TABLE_LABEL_COLS if r[k] in ([], "[]")})  # 文本已有的 AI 标注列照样例 raw；没值在表里是 NULL
    r.update(kw)
    return r


def model_answer(x, **out):
    return {"perception": [{k: v for k, v in p.items() if k not in ("id", "region")} | ({"id": p["id"]})
                           | ({"bbox": p["region"]["bbox"]} if "bbox" in p["region"] else {}) for p in x["perception"]],
            "reasoning": x["reasoning"], "output": dict(x["output"], **out), "review_reason": None}


def fake_call(answers, seen=None):
    it = iter(answers)

    def call(text):
        if seen is not None:
            seen.append(text)
        return "", {}, next(it)
    return call


def test_label_one_text_ok():
    x = BY_ID["senl_ctrip_805192382_v1"]
    prompts = []
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, "r1", call=fake_call([model_answer(x)], prompts))
    assert res["status"] == "ok", res["problems"]
    std = res["std"]
    assert std["output"] == x["output"] and std["meta"]["source_record_id"] == x["meta"]["source_record_id"] and list(std["raw"]) == standard.SEN_RAW_COLS and std["sample_id"] == x["sample_id"]
    p = prompts[0]
    assert "张小三" not in p and "u123" not in p and "av.jpg" not in p and "extra_content" not in p and "天池很美" in p  # 评论人、渠道附加不进 raw、不进提示词
    assert "sentiment_label = 正向" in p and "entity_tags = []（没有）" in p and "T4-已有标注" in p and "T4-情感判定(7)" in p  # 文本已有的 AI 标注给模型作起点
    cmp = next(c for c in std["quality"]["checks"] if "原标注" in c["rule"])
    assert std["raw"]["keyword_tags"] == ["天池很美", "清晰可见"] and cmp["pass"] and "表里有本次没有「清晰可见」" in cmp["note"]
    assert "游玩体验 / 景色观赏" in p and "T4-情感判定(4)" in p


def test_label_one_retry_then_review():
    x = BY_ID["senl_ctrip_804326447_v1"]
    bad = model_answer(x, feedbacks=[dict(x["output"]["feedbacks"][0], dim3="票价")])
    prompts = []
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, retry=1, call=fake_call([bad, model_answer(x)], prompts))
    assert res["status"] == "ok" and res["attempts"] == 2 and "不在评价维度表" in prompts[1]
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, retry=0, call=fake_call([bad]))
    assert res["status"] == "review" and res["std"]["quality"]["needs_review"]
    flagged = model_answer(x)
    flagged["review_reason"] = "疑似串景区"
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, call=fake_call([flagged]))
    assert res["status"] == "review" and not res["problems"] and "疑似串景区" in res["std"]["quality"]["flags"][0]


def test_label_one_image_and_dead_link():
    x = BY_ID["senl_ctrip_684170023_v1"]

    from workbench.services.labeling import img_label

    def fetch(url):
        raise img_label.DeadImage("链接失效 HTTP 404")
    prompts = []
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, call=fake_call([model_answer(x)], prompts), fetch=fetch)
    assert res["status"] == "ok", res["problems"]
    assert [m["url_path"] for m in res["std"]["media"]] == ["image_list[0]"] and "画面质量" in prompts[0]


def test_empty_content_no_model():
    x = BY_ID["senl_ctrip_804326447_v1"]
    res = sen_label.label_one(table_row(x, content=""), {"ai_model": "m"}, call=lambda t: 1 / 0)
    assert res["status"] == "ok", res["problems"]
    assert res["std"]["output"] == {"discard": "只有评分无文字", "sentiment": "中性", "entities": [], "feedbacks": []}  # 不移除，默认中性
    w = standard.sen_writeback(res["std"]["output"])
    assert (w["sentiment_label"], w["sentiment_score"]) == ("中性", 0)


@pytest.mark.parametrize("content,discard", [("https://t.cn/abc123 戳", "广告/竞品引流"),
                                             ("需要门票的加我微信 abc12345 优惠", "广告/竞品引流"), ("门票折扣票找我 13812345678", "广告/竞品引流")])
def test_obvious_junk_discarded_without_model(content, discard):
    """只有链接、留联系方式拉客的：规则直接剔除，不调模型；推理、结论齐全，过校验，写回「无效」。纯表情不再规则剔除（要判情感，交给模型）。"""
    x = BY_ID["senl_ctrip_804326447_v1"]
    res = sen_label.label_one(table_row(x, content=content), {"ai_model": "m"}, call=lambda t: 1 / 0)
    assert res["status"] == "ok", res["problems"]
    out = res["std"]["output"]
    assert out == {"discard": discard, "sentiment": None, "entities": [], "feedbacks": []}
    assert res["std"]["meta"]["model"] == "规则（不调模型）" and len(res["std"]["reasoning"]["steps"]) == 5
    assert standard.sen_writeback(out)["sentiment_label"] == sen_codes.INVALID_LABEL


@pytest.mark.parametrize("content,has_media", [("天池很美，湖水清澈，观光车排队半小时，工作人员态度好，有问题打景区电话13812345678", False),
                                               ("景色很美，就是排队太久了，大家可以看看攻略 https://a.com/x", False),
                                               ("[微笑]", True), ("哈哈哈哈", False), ("好", False), ("😀😀👍[微笑]！！", False)])
def test_prefilter_leaves_real_reviews_to_model(content, has_media):
    """有正经评价、顺带留了电话 / 链接的，配图可能是表情包的，纯情绪词：规则不判，交给模型按 T4-剔除 判断。"""
    assert sen_label.prefilter(content, has_media) is None


def test_rules_tell_model_new_discards():
    assert "T4-剔除(3) 纯情绪无实体" in sen_label.RULES and "不移除" in sen_label.RULES and "剔除为「广告/竞品引流」" in sen_label.RULES
    assert "只有「广告/竞品引流」写 null" in sen_label.MODEL_OUTPUT
    assert "纯表情/符号" not in sen_label.MODEL_OUTPUT and "链接/联系方式" not in sen_label.MODEL_OUTPUT  # 剔除取值以字段手册为准，不新增


def test_output_of_sanitizes():
    o = sen_label.output_of({"sentiment": "混合", "entities": [{"type": "景区地名", "subtype": "自然景点", "value": "天池", "quote": "天池"}, {"value": ""}],
                             "feedbacks": [{"dim1": "游玩体验", "entity": "null", "keyword_norm": "一二三四五六七八九十一二三"}] * 7})
    assert o["sentiment"] is None and o["entities"] == [{"type": "景区地名", "subtype": None, "value": "天池", "quote": "天池"}]
    assert len(o["feedbacks"]) == 5 and o["feedbacks"][0]["entity"] is None and len(o["feedbacks"][0]["keyword_norm"]) == 12


class Cur:
    def __init__(self):
        self.sql = []
        self.rowcount = 1

    def execute(self, sql, ps=()):
        self.sql.append((" ".join(sql.split()), list(ps)))

    def fetchall(self):
        return []


def test_where_never_touches_human_review():
    a = sen_label.args({"scope": "redo", "scenic": "天山天池", "channel": "ctrip", "date_from": "2026-08-01", "date_to": "2026-08-31"})
    w, ps = sen_label.where(a)
    assert ps[:2] == [4, 6] and "label_review_flag IN (%s,%s)" in w and "publish_time <= %s" in w and ps[-1] == "2026-08-31 23:59:59"
    assert sen_label.where(a, [0, 1, 2, 3, 5])[1][:1] == [0]  # 人工复核的 flag 传进来也会被去掉
    assert sen_label.args({"scope": "乱写"}).scope == "todo"


def test_writeback_sql():
    x = BY_ID["senl_ctrip_804326447_v1"]
    cur = Cur()
    sen_label.writeback(cur, x)
    sql, ps = cur.sql[0]
    assert sql.startswith("UPDATE `src_opinion_social_work_comment_di` SET `sentiment_label` = %s") and "label_review_flag NOT IN (1,2,3,5)" in sql
    assert ps[0] == "负向" and ps[-2] == 4 and ps[-1] == x["meta"]["source_record_id"]
    assert json.loads(ps[sen_label.AI_COLS.index("attribution_details")])[0]["word"] == "不值155"


def test_threads_context():
    rows = [{"comment_uk": "u2", "channel": "douyin", "work_id": "w1", "comment_id": "c2", "comment_level": "level_2",
             "comment_parent_id": "c1", "root_comment_id": "c1"}, {"comment_uk": "u1", "channel": "douyin", "work_id": "w1", "comment_id": "c1",
                                                                    "comment_level": "level_1", "comment_parent_id": "", "root_comment_id": "c1"}]

    class C(Cur):
        def fetchall(self):
            return [{"comment_id": "c1", "content": "上山的索道几点开？"}]
    cur = C()
    th = sen_label.threads(cur, rows)
    assert list(th) == ["u2"] and th["u2"]["parent"] == {"comment_id": "c1", "content": "上山的索道几点开？"}
    assert "commenter" not in cur.sql[0][0]


def test_dimension_regex_hints():
    """评价维度表的正则列：每个维度都有；逐句匹配给模型当提示（跨句不连）；提示进提示词。"""
    assert set(sen_codes.DIM_RE) == sen_codes.DIMS
    got = {(a, b, c, p) for a, b, c, p, _ in sen_codes.mark_dims("天池风景太美了！观光车排队等了一个小时太久了。厕所很脏没纸。")}
    assert {("游玩体验", "景色观赏", "自然风光", "正面"), ("游玩体验", "排队时长", "", "负面"), ("设施环境", "基础设施", "厕所", "负面")} <= got
    assert not sen_codes.mark_dims("风景。很美")  # 对象和评价词在两句里：不连
    x = BY_ID["senl_ctrip_804326447_v1"]
    base = sen_label.skeleton(standard.sen_raw(table_row(x, content="天池风景太美了，像仙境一样")))
    assert "【维度正则命中】" in sen_label.build_prompt(base) and "自然风光 正面" in sen_label.build_prompt(base)
    assert "门票" not in sen_codes.ENTITY["票务类型"][0][2].split("|")  # 和客户表一致


def test_reply_parent_in_prompt_not_raw():
    """回复类评论：上级评论只进提示词作背景，不进 raw（raw 只留评论本身 20 个字段）。"""
    x = BY_ID["senl_ctrip_804326447_v1"]
    prompts = []
    th = {"root": {"comment_id": "1", "content": "门票多少钱一张？"}, "parent": None}
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, thread=th, call=fake_call([model_answer(x)], prompts))
    assert res["status"] == "ok", res["problems"]
    assert "thread" not in res["std"]["raw"] and "【上级评论】" in prompts[0] and "门票多少钱一张？" in prompts[0]


def test_run_fetches_paging_columns(monkeypatch):
    """跑一批：取数的列里要有分页用的 id 和写回用的 comment_uk（它们不进 raw）；整批跑通、写回按 comment_uk。"""
    import contextlib
    from workbench.core import db
    x = BY_ID["senl_ctrip_804326447_v1"]
    row = {k: v for k, v in table_row(x).items() if k in standard.SEN_FETCH_COLS}
    assert {"id", "comment_uk"} <= set(standard.SEN_FETCH_COLS) and not {"id", "comment_uk"} & set(standard.SEN_RAW_COLS)

    class C(Cur):
        def execute(self, sql, ps=()):
            super().execute(sql, ps)
            self.last = " ".join(sql.split())

        def fetchone(self):
            return {"n": 1}

        def fetchall(self):
            if self.last.startswith("SELECT `scenic_id`"):  # 取数：只回表里 SEN_FETCH_COLS 这些列
                assert "`id`" in self.last and "`comment_uk`" in self.last
                return [] if self.sql[-1][1][-2] else [dict(row)]
            return []
    curs = []

    @contextlib.contextmanager
    def cursor(*a, **k):
        curs.append(C())
        yield curs[-1]
    monkeypatch.setattr(db, "cursor", cursor)
    monkeypatch.setattr(sen_label, "count", lambda a, cur: 1)
    monkeypatch.setattr(sen_label, "save", lambda cur, res, run_id="", snap=None: 1)
    st = sen_label.run(sen_label.args({"scope": "todo", "channel": "ctrip"}), {"ai_model": "m"},
                       label=lambda r, cfg, run_id, retry, th: sen_label.label_one(r, cfg, run_id, retry, th, call=fake_call([model_answer(x)])))
    assert st["ok"] == 1 and st["failed"] == 0 and st["written"] == 1


def test_comment_uk_matches_table_when_work_id_null():
    """表的生成列是 md5(concat_ws(char(31), …))：concat_ws 跳过 NULL。work_id 为 NULL 的行，样本主键、写回都要用表里的 comment_uk。"""
    assert standard.sen_comment_uk("PFTSCA01009835", "ctrip", None, "805192382") == "e5a8fe399c0742c0d1722e978a7c2e6e"  # 客户表里这一行的 comment_uk
    x = BY_ID["senl_ctrip_804326447_v1"]
    row = table_row(x, work_id=None)
    row["comment_uk"] = standard.sen_comment_uk(row["scenic_id"], row["channel"], None, row["comment_id"])
    res = sen_label.label_one(row, {"ai_model": "m"}, call=fake_call([model_answer(x)]))
    assert res["status"] == "ok", res["problems"]
    assert res["std"]["meta"]["source_record_id"] == row["comment_uk"] and res["std"]["raw"]["work_id"] == ""
    cur = Cur()
    sen_label.writeback(cur, res["std"])
    assert cur.sql[0][1][-1] == row["comment_uk"]
    bad = copy.deepcopy(res["std"])
    bad["meta"]["source_record_id"] = "0" * 32
    assert any("source_record_id" in p for p in standard.validate(bad))


def test_unrelated_not_removed_neutral():
    """与景区无关（评的是酒店）：不移除，整体情感默认中性，写回 中性 / 0；客户语料里的 &amp; 按 & 引用也算原文。"""
    content = "酒店各方面都比较满意，床品柔软舒适&amp;打扫的很干净。位置好找，配套齐全，服务不敷衍&amp;整体入住感受很棒。"
    x = BY_ID["senl_ctrip_804326447_v1"]
    raw = standard.sen_raw(table_row(x, content=content))
    std = sen_label.skeleton(raw)
    R, rule = lambda q: {"type": "raw", "ref": "content", "quote": q}, lambda r, q: {"type": "rule", "ref": r, "quote": q}
    std["reasoning"] = {"steps": [
        {"no": 1, "stage": "观察", "title": "读评论", "content": "没有配图；正文全是对酒店的评价，没有天山天池的景点、设施、服务。", "evidence": [R("酒店各方面都比较满意")]},
        {"no": 2, "stage": "提取", "title": "抽取", "content": "评价对象是酒店的床品、卫生、位置、服务，都不是景区里的。", "evidence": [R("床品柔软舒适&打扫的很干净")]},
        {"no": 3, "stage": "对照", "title": "对照", "content": "评的是酒店住宿，不是景区，属于与景区无关。", "evidence": [rule("T4-剔除(1)", "与景区无关：不移除，整体情感默认中性")]},
        {"no": 4, "stage": "排除", "title": "排除", "content": "不是广告、不是纯情绪、不是外语；酒店的好评不算景区的正面评价。", "evidence": [R("整体入住感受很棒")]},
        {"no": 5, "stage": "结论", "title": "结论", "content": "与景区无关，不移除，整体情感中性，不出实体和评价点。", "evidence": []}],
        "summary": "评论没有配图，正文全部是对酒店住宿的评价：床品舒适、打扫干净、位置好找、配套齐全、服务好，没有涉及天山天池景区的景点、设施和服务。按与景区无关处理：不移除，整体情感默认中性，不出实体和评价点。"}
    std["output"] = {"discard": "与景区无关", "sentiment": "中性", "entities": [], "feedbacks": []}
    assert standard.validate(std) == []
    w = standard.sen_writeback(std["output"])
    assert (w["sentiment_label"], w["sentiment_score"], w["dimension_tags"]) == ("中性", 0, None)
    std["output"]["sentiment"] = None  # 按旧口径剔除：退回
    assert any("默认写「中性」" in p for p in standard.validate(std))
    assert "T4-剔除(1) 与景区无关" in sen_label.RULES and "与景区无关、评论已删除、只有评分无文字写「中性」" in sen_label.MODEL_OUTPUT


def test_original_labels_kept_on_redo_and_restored_on_clear(monkeypatch):
    """文本已有的标注：重标时取第一次写回前的原值（思维链 raw 里存着），不拿上次 AI 的结果当「已有」；清掉 AI 标注时把原值写回表，不置空。"""
    from workbench.repositories import cot_store
    x = BY_ID["senl_ctrip_805192382_v1"]  # raw 里有原标注：正向 / 1 / 天池很美、清晰可见
    stored = {x["meta"]["source_record_id"]: x}
    stored["other"] = dict(x, raw={})  # 有思维链但 raw 里没原值
    monkeypatch.setattr(cot_store, "load", lambda ds, uks, cur=None: {u: stored[u] for u in uks if u in stored})
    monkeypatch.setattr(cot_store, "snapshots", lambda ds, uks, cur=None: {u: None for u in uks if u in stored})  # 老思维链：没存备份
    monkeypatch.setattr(cot_store, "delete", lambda ds, uks: None)
    uk = x["meta"]["source_record_id"]
    assert sen_label.original_labels(None, [uk, "nope"]) == {uk: {k: x["raw"][k] for k in standard.SEN_TABLE_LABEL_COLS}}
    cur = Cur()
    n, chained = sen_label._restore(cur, [uk, "other", "client"])
    (sql1, ps1), (sql2, ps2) = cur.sql
    assert "`sentiment_label` = %s" in sql1 and ps1[:2] == ["正向", 1] and json.loads(ps1[4]) == ["天池很美", "清晰可见"] and ps1[-1] == uk
    assert "`attribution_details` = NULL" in sql1 and "label_review_flag IN (4,6)" in sql1  # 人工复核过的不动
    assert "`sentiment_label` = NULL" in sql2 and ps2 == ["other"] and n == 0  # 替身游标不回行数
    assert sorted(chained) == sorted([uk, "other"]) and not any("client" in ps for _, ps in cur.sql)  # 没思维链的不动


def _client_row(flag):
    return {"comment_uk": f"uk{flag}", "sentiment_label": "正向", "sentiment_score": 1, "dimension_tags": '[{"dim1": "景观"}]',
            "entity_tags": "[]", "keyword_tags": '["好看"]', "aggregation_keyword_tags": '["景色好"]',
            "attribution_details": '[{"word": "好看"}]', "label_review_flag": flag}


def test_restore_from_snapshot_puts_client_labels_and_flag_back(monkeypatch):
    """客户自己的 AI 标过的行（flag 6）被工作台重标后清掉：7 个 AI 结果列和 flag 原样回去，聚合关键词 / 归因也不丢。"""
    from workbench.repositories import cot_store
    row = _client_row(6)
    snap = json.loads(json.dumps(sen_label.snapshot(row)))  # 存进库再读出来
    assert snap["label_review_flag"] == 6 and snap["aggregation_keyword_tags"] == '["景色好"]'
    monkeypatch.setattr(cot_store, "snapshots", lambda ds, uks, cur=None: {"uk6": snap} if "uk6" in uks else {})
    cur = Cur()
    n, chained = sen_label._restore(cur, ["uk6", "client"])
    (sql, ps), = cur.sql
    assert chained == ["uk6"] and ps == ["正向", 1, '[{"dim1": "景观"}]', "[]", '["好看"]', '["景色好"]', '[{"word": "好看"}]', 6, "uk6"]
    assert "label_review_flag = %s" in sql and "label_review_flag IN (4,6)" in sql


def test_clear_and_delete_skip_client_rows_without_chain(monkeypatch):
    """flag 4 / 6 里没有工作台思维链的（客户自己的 AI 标的）：清理 / 删除都不动、不算数。"""
    from workbench.repositories import cot_store
    deleted = []

    class C(Cur):
        def fetchall(self):
            return [{"comment_uk": u} for u in ("mine", "client1", "client2")] if self.sql and self.sql[-1][0].startswith("SELECT comment_uk") else []
    monkeypatch.setattr(cot_store, "snapshots", lambda ds, uks, cur=None: {"mine": sen_label.snapshot(_client_row(4))} if "mine" in uks else {})
    monkeypatch.setattr(cot_store, "delete", lambda ds, uks: deleted.append(list(uks)))
    monkeypatch.setattr(cot_store, "run_ids", lambda ds, uks: {"r1": 1} if "mine" in uks else {})
    monkeypatch.setattr(cot_store, "all_ids", lambda ds, cur=None: ["mine"])
    cur = C()
    assert sen_label.clear(sen_label.args({}), cur) == 1 and deleted == [["mine"]]
    sel = [(q, ps) for q, ps in cur.sql if q.startswith("SELECT comment_uk")]
    assert sel and sel[0][1][-1] == "mine" and "label_review_flag IN (%s,%s)" in sel[0][0]  # 从思维链出发，不扫客户的 4 / 6
    cur = C()
    sen_label.clear(sen_label.args({"scope": "review"}), cur)
    assert "label_review_flag IN (%s)" in cur.sql[0][0] and cur.sql[0][1][0] == 6  # 清理需复核的只动 flag 6
    assert all("client" not in str(ps) for _, ps in cur.sql[1:])
    deleted.clear()
    assert sen_label.delete_ids(["client1"], C()) == (0, {}) and deleted == []
    assert sen_label.delete_ids(["mine", "client1"], C())[1] == {"r1": 1} and deleted == [["mine"]]


def test_run_saves_snapshot_of_table_values(monkeypatch):
    """重标客户已有标注（flag 4）：写回前表里的 7 列和 flag 作为备份交给 save。"""
    import contextlib
    from workbench.core import db
    row = dict(table_row(BY_ID["senl_ctrip_804326447_v1"]), **{k: v for k, v in _client_row(4).items() if k != "comment_uk"}, id=1)

    @contextlib.contextmanager
    def cursor(*a, **k):
        yield Cur()
    monkeypatch.setattr(db, "cursor", cursor)
    monkeypatch.setattr(sen_label, "count", lambda a, cur: 1)
    monkeypatch.setattr(sen_label, "fetch", lambda cur, a, after, n: [dict(row)] if not after else [])
    monkeypatch.setattr(sen_label, "threads", lambda cur, rs: {})
    monkeypatch.setattr(sen_label, "original_labels", lambda cur, uks: {})
    got = []
    monkeypatch.setattr(sen_label, "save", lambda cur, res, run_id="", snap=None: got.append(snap) or 1)
    seen = []
    sen_label.run(sen_label.args({"scope": "redo"}), {"ai_model": "m"},
                  label=lambda r, *a: seen.append(standard.sen_raw(r)) or dict(std={"x": 1}, status="ok", problems=[], elapsed=0, attempts=0))
    assert seen[0]["sentiment_label"] == "正向" and seen[0]["keyword_tags"] == ["好看"]  # 已有标注照表取
    assert got == [sen_label.snapshot(row)] and got[0]["label_review_flag"] == 4 and got[0]["attribution_details"] == '[{"word": "好看"}]'


def test_cot_save_keeps_first_snapshot():
    """备份只在第一次插入时存：重标（ON DUPLICATE KEY UPDATE）不改 src_snapshot，不然存进去的就是上次 AI 的结果。"""
    from workbench.repositories import cot_store
    cur = Cur()
    cot_store.save(cur, {"meta": {"dataset": "sen_label", "source_record_id": "u"}}, "ok", [], "r", snapshot={"label_review_flag": 4})
    sql, ps = cur.sql[-1]
    assert "src_snapshot" in sql.split("ON DUPLICATE")[0] and "src_snapshot" not in sql.split("ON DUPLICATE")[1]
    assert json.loads(ps[-1]) == {"label_review_flag": 4}


@pytest.mark.parametrize("flag,want", [(0, "正向"), (4, None), (6, None)])
def test_existing_labels_from_table_unless_ai_wrote_them(monkeypatch, flag, want):
    """flag 0（AI 没写过）：已有标注照表取（表里 正向 / 1 就是 正向 / 1）；flag 4 / 6：表里是上次 AI 的结果，取思维链里存的原值。"""
    import contextlib
    from workbench.core import db
    x = BY_ID["senl_ctrip_804326447_v1"]
    row = dict(table_row(x, sentiment_label="正向", sentiment_score=1), label_review_flag=flag)
    uk = row["comment_uk"]

    @contextlib.contextmanager
    def cursor(*a, **k):
        yield Cur()
    monkeypatch.setattr(db, "cursor", cursor)
    monkeypatch.setattr(sen_label, "count", lambda a, cur: 1)
    monkeypatch.setattr(sen_label, "fetch", lambda cur, a, after, n: [dict(row)] if not after else [])
    monkeypatch.setattr(sen_label, "threads", lambda cur, rs: {})
    monkeypatch.setattr(sen_label, "original_labels", lambda cur, uks: {uk: {k: (None if k.startswith("sentiment_") else []) for k in standard.SEN_TABLE_LABEL_COLS}})
    monkeypatch.setattr(sen_label, "save", lambda cur, res, run_id="", snap=None: 1)
    seen = []
    sen_label.run(sen_label.args({"scope": "redo"}), {"ai_model": "m"},
                  label=lambda r, *a: seen.append(standard.sen_raw(r)["sentiment_label"]) or dict(std=None, status="ok", problems=[], elapsed=0, attempts=0))
    assert seen == [want]


def test_quote_of_empty_field():
    """引用空的已有标注列：quote 写 []、null、「[]（没有）」都算原文；有值的字段照旧逐字比对。"""
    assert standard._quote_ok([], "[]（没有）") and standard._quote_ok([], "[]") and standard._quote_ok(None, "null")
    assert not standard._quote_ok([], "天池") and not standard._quote_ok("好好好", "[]")
    # 列表字段的引用：模型常用逗号把几项连起来写（「历史故事,宗教文化,建筑美学」），和「、」一样认；编的项照样不认
    tags = ["历史故事", "宗教文化", "建筑美学"]
    assert standard._quote_ok(tags, "历史故事,宗教文化,建筑美学") and standard._quote_ok(tags, "历史故事，建筑美学") and standard._quote_ok(tags, "宗教文化")
    assert not standard._quote_ok(tags, "历史故事,美食")


def test_bad_json_retried_not_failed():
    """模型返回的 JSON 坏了（修不好）：有重试机会就让模型重新输出，提示里说明上次 JSON 不合法；没有重试机会才算失败。"""
    from workbench.core import llm
    x = BY_ID["senl_ctrip_805192382_v1"]
    prompts, answers = [], iter([None, model_answer(x)])

    def call(text):
        prompts.append(text)
        a = next(answers)
        if a is None:
            return "", {}, llm.parse('{"perception": [], "reasoning": {"steps": [ ] } xx}')
        return "", {}, a
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, retry=1, call=call)
    assert res["status"] == "ok" and res["attempts"] == 2 and "上一次输出的不是合法 JSON" in prompts[1]
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, retry=0, call=lambda t: (_ for _ in ()).throw(llm.AIError("模型返回的 JSON 解析失败：x")))
    assert res["status"] == "failed"
    res = sen_label.label_one(table_row(x), {"ai_model": "m"}, retry=1, call=lambda t: (_ for _ in ()).throw(RuntimeError("401 鉴权失败")))
    assert res["status"] == "failed" and res["attempts"] == 1  # 网络 / 鉴权错误不白白重试


@pytest.mark.parametrize("text,want", [
    ('{"a": 1 "b": [1 2], "c": {"x": "y"} }', {"a": 1, "b": [1, 2], "c": {"x": "y"}}),
    ('{"steps": [{"no": 1} {"no": 2}], "s": "他说 "好" 吧"}', {"steps": [{"no": 1}, {"no": 2}], "s": "他说 「好」 吧"}),
    ('{"a": "x"\n "b": true}', {"a": "x", "b": True}),
    ('{"a": "他说"好"", "b": "c" "d": null}', {"a": "他说「好」", "b": "c", "d": None}),
    ('{"a": "引用 "七绝" 和 "x" 两首"}', {"a": "引用 「七绝」 和 「x」 两首"}),
])
def test_parse_repairs_missing_commas(text, want):
    """模型 JSON 常见毛病：值之间漏逗号、字符串里夹英文双引号，两种一起出现也修得好。"""
    from workbench.core import llm
    assert llm.parse(text) == want


def test_parse_error_shows_where():
    from workbench.core import llm
    with pytest.raises(llm.AIError, match="⟪此处⟫yy"):
        llm.parse('{"a": "x" yy}')


def test_channel_multi_select():
    """渠道可多选：列表 / 逗号分隔 / 中文名都认，存成逗号分隔的代码，查询用 IN；老任务的单个渠道照样能用。"""
    from workbench.services.labeling import label_tasks as lt, sen_codes
    assert sen_codes.CHANNELS == {"weibo": "微博", "douyin": "抖音", "kuaishou": "快手", "xiaohongshu": "小红书", "ctrip": "携程", "tongcheng": "同程"}
    a = sen_label.args({"channel": ["ctrip", "抖音", "ctrip", " Tongcheng "]})
    assert a.channel == "ctrip,douyin,tongcheng"
    w, ps = sen_label.where(a)
    assert "channel IN (%s,%s,%s)" in w and ps[-3:] == ["ctrip", "douyin", "tongcheng"]
    w, ps = sen_label.where(sen_label.args({"channel": "ctrip"}))  # 老任务
    assert "channel IN (%s)" in w and ps[-1] == "ctrip"
    assert "channel" not in sen_label.where(sen_label.args({"channel": ""}))[0]
    assert sen_codes.channel_text("ctrip,douyin,meituan") == "携程、抖音、meituan"
    action, p = lt.normalize("sen", "label", {"channel": "xiaohongshu,weibo", "limit": 10})
    assert p["channel"] == "xiaohongshu,weibo" and "小红书、微博" in lt.default_name("sen", action, p)


@pytest.mark.parametrize("disc,senti,ok", [
    ("纯情绪无实体", "正面", True), ("纯情绪无实体", None, False),  # 「非常NG值得」：不移除，按文字判正面
    ("外语评论", "负面", True), ("多景区串味", None, False), ("评论已删除", "中性", True), ("评论已删除", "正面", False),
    ("广告/竞品引流", None, True), ("广告/竞品引流", "正面", False)])
def test_only_ads_removed(disc, senti, ok):
    """2026-12-08 客户定：只有广告 / 推销 / 纯链接 / 引流剔除（写回无效）；其余类别只标记、不移除，要给整体情感。"""
    x = copy.deepcopy(BY_ID["senl_ctrip_804326447_v1"])
    out = {"discard": disc, "sentiment": senti, "entities": [], "feedbacks": []}
    probs = standard._sen_problems(x["raw"], out)
    assert (not [p for p in probs if "sentiment" in p or "整体情感" in p]) == ok, probs
    w = standard.sen_writeback(out)
    if ok:
        assert w["sentiment_label"] == (sen_codes.INVALID_LABEL if disc == "广告/竞品引流" else sen_codes.POLARITY[senti][0])


def test_no_image_perception_dropped():
    """没有配图：模型写的「无配图」感知和引用它的证据去掉，不算 MM2 不过。"""
    x = BY_ID["senl_ctrip_804326447_v1"]
    base = sen_label.skeleton(standard.sen_raw(table_row(x)), "r")
    assert not base["media"]
    js = {"perception": [{"id": "p1", "media": "无配图", "aspect": "画面质量", "desc": "没有配图", "region": {"whole": True}, "clarity": "清晰"}],
          "reasoning": {"steps": [{"no": 1, "stage": "观察", "title": "t", "content": "c", "evidence": [{"type": "perception", "ref": "p1"}, {"type": "raw", "ref": "content", "quote": "x"}]}],
                        "summary": "s"}, "output": {"discard": "纯情绪无实体", "sentiment": "正面", "entities": [], "feedbacks": []}}
    std, _ = sen_label.assemble(base, js)
    assert std["perception"] == [] and std["reasoning"]["steps"][0]["evidence"] == [{"type": "raw", "ref": "content", "quote": "x"}]


def test_discarded_scope_relabels_old_discards(monkeypatch):
    """口径改了：「按旧口径剔除的重标」选工作台用旧版提示词标成剔除类别的行（flag 4 / 6）；当前版本标过的不再选，查一次就缓存。"""
    from workbench.repositories import cot_store
    calls = []
    monkeypatch.setattr(cot_store, "discarded_ids", lambda ds, v: calls.append(v) or ["u1", "u2"])
    a = sen_label.args({"scope": "discarded", "channel": "ctrip"})
    w, ps = sen_label.where(a)
    assert "label_review_flag IN (%s,%s)" in w and "comment_uk IN (%s,%s)" in w and ps[:4] == [4, 6, "u1", "u2"] and ps[-1] == "ctrip"
    sen_label.where(a)
    assert calls == [sen_label.OLD_DISCARD_VERSIONS] and "sen_label_v5" not in calls[0]  # 一个任务里只查一次；v5 起是新口径，不再选
    monkeypatch.setattr(cot_store, "discarded_ids", lambda ds, v: [])
    assert "1 = 0" in sen_label.where(sen_label.args({"scope": "discarded"}))[0]
    assert "comment_uk" not in sen_label.where(sen_label.args({"scope": "redo"}))[0]
    from workbench.services.labeling import label_tasks as lt
    assert set(lt.normalize("sen", "label", {"scope": "discarded"})[1]) == set(sen_label.DEFAULTS)  # 缓存不进任务参数


def test_cot_where_discard_filter():
    from workbench.repositories import cot_store
    w, ps = cot_store._where("sen_label", {"discard": "any"})
    assert "NOT IN ('正常标注', 'null')" in w and ps == ["sen_label"]
    w, ps = cot_store._where("sen_label", {"discard": "纯情绪无实体"})
    assert "$.output.discard" in w and ps == ["sen_label", "纯情绪无实体"]


def test_result_light_old_discard_marked():
    """结果列表：写回无效的（sentiment null）显示「剔除」；不移除的显示情感 + 类别；不加多余标记。"""
    from workbench.services.labeling import label_tasks as lt
    x = copy.deepcopy(BY_ID["senl_ctrip_804326447_v1"])
    x["output"] = {"discard": "纯情绪无实体", "sentiment": None, "entities": [], "feedbacks": []}
    x["meta"]["prompt_version"] = "sen_label_v4"
    r = lt.result_light("sen", dict(record_id="u", std=x))
    assert r["lead"] == "剔除" and r["dims"] == "纯情绪无实体" and "old" not in r and "携程" in r["where"]
    x["output"]["sentiment"] = "正面"
    x["meta"]["prompt_version"] = sen_label.PROMPT_VERSION
    r = lt.result_light("sen", dict(record_id="u", std=x))
    assert r["lead"] == "正面" and r["discard"] == "纯情绪无实体" and r["dims"] == "纯情绪无实体"


def test_place_entity_must_be_named():
    """「值得去，景色很美」没点景区名：不能按 scenic_name 补「天山天池」实体（quote 拿整句凑）；「天池很美」点了简称可以。"""
    raw = {"content": "值得去，景色很美", "image_list": []}
    fb = {"dim1": "游玩体验", "dim2": "景色观赏", "dim3": "自然风光", "polarity": "正面", "keyword": "景色很美", "keyword_norm": "景色很美",
          "reason": "「景色很美」赞许自然风光", "opinion": "景区自然风光秀美值得前往", "quote": "景色很美", "image_support": "无图"}
    bad = {"discard": "正常标注", "sentiment": "正面", "entities": [{"type": "景区地名", "subtype": None, "value": "天山天池", "quote": "值得去，景色很美"}],
           "feedbacks": [dict(fb, entity="天山天池")]}
    assert any("原文没提到" in p for p in standard._sen_problems(raw, bad))
    ok = {"discard": "正常标注", "sentiment": "正面", "entities": [], "feedbacks": [dict(fb, entity=None)]}
    assert not any("原文没提到" in p for p in standard._sen_problems(raw, ok))
    assert not any("原文没提到" in p for p in standard._sen_problems({"content": "天池很美", "image_list": []},
                   {**bad, "entities": [dict(bad["entities"][0], quote="天池很美")]}))
    assert "T4-实体识别(6)" in sen_label.RULES


def test_resume_skips_rows_this_task_already_labeled(monkeypatch):
    """续跑 / 服务重启：重标范围里本任务刚写回的行还是 flag 4 / 6，从表头重新取时要跳过，不重复调模型；接着往后取没标过的。"""
    import contextlib
    from workbench.core import db
    x = BY_ID["senl_ctrip_804326447_v1"]
    rows = [dict(table_row(x), id=i, comment_uk=f"uk{i}", label_review_flag=4) for i in range(1, 8)]

    @contextlib.contextmanager
    def cursor(*a, **k):
        yield Cur()
    monkeypatch.setattr(db, "cursor", cursor)
    monkeypatch.setattr(sen_label, "count", lambda a, cur: len(rows))
    monkeypatch.setattr(sen_label, "fetch", lambda cur, a, after, n: [r for r in rows if r["id"] > after][:2])  # 一页 2 条
    monkeypatch.setattr(sen_label, "threads", lambda cur, rs: {})
    monkeypatch.setattr(sen_label, "original_labels", lambda cur, uks: {})
    labeled = {"uk1", "uk2", "uk3", "uk4"}  # 重启前本任务已经标了 4 条
    monkeypatch.setattr(sen_label, "save", lambda cur, res, run_id="", snap=None: labeled.add(res["uk"]) or 1)
    called, logs = [], []
    st = sen_label.run(sen_label.args({"scope": "redo", "limit": 6}), {"ai_model": "m"}, log=logs.append, labeled=lambda: len(labeled),
                       done_ids=lambda uks: {u for u in uks if u in labeled},
                       label=lambda r, *a: called.append(r["comment_uk"]) or dict(std={"x": 1}, uk=r["comment_uk"], status="ok", problems=[], elapsed=0, attempts=1))
    assert called == ["uk5", "uk6"] and len(labeled) == 6 and st["ok"] == 2
    assert any("跳过本任务已经标过的 4 条" in m for m in logs)
    assert any(m.startswith("取第 5~6 号评论") and "跳过本任务已标" not in m and "重标已有标注 2" in m for m in logs)  # 实时：标到哪、重标还是新标
    assert any(m.startswith("续跑：跳过已经标过的") for m in logs) or any("跳过本任务已标 2 条" in m for m in logs)
    assert any(m.startswith("进度 6 / 6（本轮处理 2：通过 2") and "评论表扫到 id 6" in m for m in logs)


def _hist_env(monkeypatch, rows, hist):
    import contextlib
    from workbench.core import db
    from workbench.repositories import cot_store

    @contextlib.contextmanager
    def cursor(*a, **k):
        yield Cur()
    monkeypatch.setattr(db, "cursor", cursor)
    monkeypatch.setattr(sen_label, "count", lambda a, cur: len(rows))
    monkeypatch.setattr(sen_label, "count_labeled", lambda a, cur=None: len(hist))
    monkeypatch.setattr(sen_label, "history_ids", lambda cur, uks: {u for u in uks if u in hist})
    monkeypatch.setattr(sen_label, "fetch", lambda cur, a, after, n: [r for r in rows if r["id"] > after][:n])
    monkeypatch.setattr(sen_label, "threads", lambda cur, rs: {})
    monkeypatch.setattr(sen_label, "original_labels", lambda cur, uks: {})
    monkeypatch.setattr(cot_store, "load", lambda ds, uks, cur=None: {u: {"meta": {"source_record_id": u}} for u in uks if u in hist})
    wrote = []
    monkeypatch.setattr(sen_label, "writeback", lambda cur, std: wrote.append(std["meta"]["source_record_id"]) or 1)
    monkeypatch.setattr(sen_label, "save", lambda cur, res, run_id="", snap=None: 1)
    return wrote


def test_new_task_skips_rows_labeled_before_and_reuses_them(monkeypatch):
    """新任务默认感知历史：工作台之前（任何任务）标过的跳过、不调模型、不占「本次最多」名额；评论表里结果丢了（flag 0）的按思维链写回。"""
    x = BY_ID["senl_ctrip_804326447_v1"]
    rows = [dict(table_row(x), id=i, comment_uk=f"uk{i}", label_review_flag=4 if i != 2 else 0) for i in range(1, 7)]
    wrote = _hist_env(monkeypatch, rows, {"uk1", "uk2", "uk3"})
    called, logs = [], []
    st = sen_label.run(sen_label.args({"scope": "redo", "limit": 2, "workers": 1}), {"ai_model": "m"}, log=logs.append,
                       label=lambda r, *a: called.append(r["comment_uk"]) or dict(std={"x": 1}, status="ok", problems=[], elapsed=0, attempts=1))
    assert called == ["uk4", "uk5"] and st["ok"] == 2 and st["reused"] == 3
    assert wrote == ["uk2"] and st["reused_written"] == 1  # 只有结果丢了的那条写回
    assert any("其中工作台之前已经标过 3 条：默认跳过、沿用已有结果" in m for m in logs)
    assert any(m.startswith("取第 1~5 号评论") and "沿用之前已标 3 条" in m for m in logs)  # 只标到第 5 条，下次从 5 往后取
    assert any("沿用工作台之前已标的 3 条" in m and "按已有结果写回" in m for m in logs)
    assert sen_label.plan(sen_label.args({"scope": "redo", "limit": 0}), Cur()) == (6, 3, 3)


def test_relabel_option_and_discarded_scope_ignore_history(monkeypatch):
    """勾了「已标过的也重标」：之前标过的照样调模型；「按旧口径剔除的重标」本来就是重标工作台标过的，不看历史。"""
    x = BY_ID["senl_ctrip_804326447_v1"]
    rows = [dict(table_row(x), id=i, comment_uk=f"uk{i}", label_review_flag=4) for i in range(1, 4)]
    wrote = _hist_env(monkeypatch, rows, {"uk1", "uk2"})
    for p in ({"scope": "redo", "relabel": True}, {"scope": "redo", "relabel": "true"}):
        called, logs = [], []
        sen_label.run(sen_label.args(dict(p, limit=0, workers=1)), {"ai_model": "m"}, log=logs.append,
                      label=lambda r, *a: called.append(r["comment_uk"]) or dict(std={"x": 1}, status="ok", problems=[], elapsed=0, attempts=1))
        assert called == ["uk1", "uk2", "uk3"] and not wrote
        assert any("勾选了「已标过的也重标」" in m for m in logs)
    a = sen_label.args({"scope": "discarded"})
    assert not sen_label.skip_history(a) and sen_label.skip_history(sen_label.args({"scope": "todo"}))
    assert sen_label.args({}).relabel is False


def test_page_truncated_to_want_does_not_skip_rows(monkeypatch):
    """一页取 200 条、只标得了几条：下一页从最后标的那条往后取，中间没轮到的不丢。"""
    x = BY_ID["senl_ctrip_804326447_v1"]
    rows = [dict(table_row(x), id=i, comment_uk=f"uk{i}", label_review_flag=0) for i in range(1, 9)]
    _hist_env(monkeypatch, rows, set())
    done = set()
    monkeypatch.setattr(sen_label, "save", lambda cur, res, run_id="", snap=None: done.add(res["uk"]) or 1)
    called = []

    def label(r, *a):
        called.append(r["comment_uk"])
        if r["comment_uk"] == "uk2":
            done.discard("uk1")  # 审核删了一条：要接着补
        return dict(std={"x": 1}, uk=r["comment_uk"], status="ok", problems=[], elapsed=0, attempts=1)
    sen_label.run(sen_label.args({"scope": "todo", "limit": 3, "workers": 1}), {"ai_model": "m"}, log=lambda m: None, labeled=lambda: len(done), label=label)
    assert called == ["uk1", "uk2", "uk3", "uk4"] and len(done) == 3


def test_scope_counts_per_scope(monkeypatch):
    """新建任务的范围下拉：每个范围按当前筛选数条数，工作台已标过的单独列出（默认跳过），旧口径剔除的不算「已标过」。"""
    monkeypatch.setattr(sen_label, "plan", lambda a, cur=None: (100, 30 if a.scope != "discarded" else 7, 70 if a.scope != "discarded" else 7)
                        if a.scope != "todo" else (50, 0, 50))
    got = sen_label.scope_counts({"channel": "ctrip"}, Cur())
    assert set(got) == set(sen_label.SCOPES) == set(sen_label.SCOPE_DESC)
    assert got["todo"] == dict(available=50, labeled_before=0, fresh=50)
    assert got["redo"] == dict(available=100, labeled_before=30, fresh=70)
    assert got["discarded"]["labeled_before"] == 0
