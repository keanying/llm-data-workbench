"""AI 标注 · 原始语料阅览：筛选 SQL、评论人隐私、每个数据集都有语料（数据库用替身）。"""
import json

from workbench.services.labeling import corpus, label_tasks


def test_every_dataset_has_sources():
    assert set(corpus.DS_SOURCES) == set(label_tasks.DATASETS)
    for keys in corpus.DS_SOURCES.values():
        for k in keys:
            s = corpus.SOURCES[k]
            assert s["id"] and s["cols"] and s["use"] and s["import_hint"]


def test_where_only_uses_existing_columns():
    s = corpus.SOURCES["cs_dialogue"]
    cols = {c: "" for c in ("dialogue_id", "attraction_id", "attraction_name", "city_name", "intent_type", "travel_date")}  # 没有 dialogue_content
    w, ps = corpus.where(s, cols, {"q": "门票", "scenic": "A1,故宫", "city": "北京市", "enum": {"intent_type": "门票", "nope": "x", "dataset_split_type": "train"}})
    assert "`dialogue_content`" not in w and "`nope`" not in w and "`dataset_split_type`" not in w
    assert w.startswith(" WHERE (`dialogue_id` = %s OR `attraction_name` LIKE %s)")
    assert "`attraction_id` = %s" in w and "`attraction_name` LIKE %s" in w and "`city_name` LIKE %s" in w and "`intent_type` = %s" in w
    assert ps == ["门票", "%门票%", "A1", "%A1%", "故宫", "%故宫%", "%北京%", "门票"]
    assert corpus.where(s, cols, {}) == ("", [])


class Cur:
    def __init__(self, rows):
        self.rows, self.sql = rows, []

    def execute(self, sql, ps=()):
        self.sql.append(sql)

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        return []


def test_sen_item_hides_commenter(monkeypatch):
    cols = {c: "" for c in ("id", "comment_uk", "scenic_id", "scenic_name", "channel", "work_id", "comment_id", "commenter_id", "commenter_name",
                            "content", "image_list", "extra_content", "publish_time", "sentiment_label", "dimension_tags", "label_review_flag")}
    row = {"id": 7, "comment_uk": "u7", "scenic_id": "S", "scenic_name": "天山天池", "channel": "ctrip", "work_id": "w", "comment_id": "c", "content": "天池很美",
               "image_list": '["https://x/1.jpg"]', "extra_content": json.dumps({"score": 5, "user_avatar": "https://x/a.png", "detail_url": "https://x/d"}),
               "publish_time": None, "sentiment_label": "正向", "dimension_tags": '[{"dim1": "游玩体验"}]', "label_review_flag": 4}
    cur = Cur([row])
    monkeypatch.setattr(corpus, "columns", lambda t: cols)

    class Ctx:
        def __enter__(self):
            return cur

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(corpus, "cursor", Ctx)
    x = corpus.get_item("sen_comment", "u7")
    assert "commenter_id" not in cur.sql[0] and "commenter_name" not in cur.sql[0]  # 根本不查
    dump = json.dumps(x, ensure_ascii=False)
    assert "user_avatar" not in dump and "detail_url" not in dump and "commenter" not in dump
    assert x["images"] == ["https://x/1.jpg"] and x["text"] == "天池很美" and x["flag"] == "AI 成功"
    assert x["writeback"]["dimension_tags"] == [{"dim1": "游玩体验"}]


def test_imgs_parse():
    assert corpus._imgs('["a", {"url": "b"}, ""]') == ["a", "b"] and corpus._imgs("坏的") == [] and corpus._imgs(None) == []
