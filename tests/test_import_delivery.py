"""前身项目交付数据入库：读文件（一行一条的 JSON 数组 / 排版过的 JSON / JSONL / CSV / zip）、一条 → 各表的行、隐私列。"""
import json
import zipfile

from workbench.config import settings
from workbench.services.importers import import_delivery as dl
from workbench.services.labeling import corpus
from workbench.services.synth import cs_synth, guide_synth

T = settings.tables
CS = {"session_id": "cs_20260630_0001", "channel": "小程序-在线客服", "visitor_id": "V1", "scenic_id": "PFT1", "scenic_name": "屏山景区",
      "start_time": "2026-06-30 23:59:50", "related_order_id": None, "end_type": "用户主动结束", "satisfaction_score": None, "session_duration_sec": 30,
      "turns": [{"turn": 1, "role": "user", "msg_type": "text", "text": "在吗", "ts": "23:59:50"},
                {"turn": 2, "role": "agent", "msg_type": "text", "text": "在的", "ts": "00:00:10", "agent_id": "ROBOT"}],
      "source": {"needs_review": False, "topic": "contact"}}


def test_records_reads_every_layout(tmp_path):
    a, b = dict(CS), dict(CS, session_id="cs_20260630_0002")
    one_per_line = tmp_path / "a.json"
    one_per_line.write_text("[\n" + json.dumps(a, ensure_ascii=False) + ",\n" + json.dumps(b, ensure_ascii=False) + "\n]\n", encoding="utf-8")
    pretty = tmp_path / "b.json"
    pretty.write_text(json.dumps([a, b], ensure_ascii=False, indent=2), encoding="utf-8")
    jsonl = tmp_path / "c.jsonl"
    jsonl.write_text(json.dumps(a, ensure_ascii=False) + "\n" + json.dumps(b, ensure_ascii=False) + "\n", encoding="utf-8")
    z = tmp_path / "d.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("#U5ba2.json", one_per_line.read_text(encoding="utf-8"))
    for p in (one_per_line, pretty, jsonl, z):
        assert [r["session_id"] for r in dl.records(p)] == ["cs_20260630_0001", "cs_20260630_0002"], p.name
    c = tmp_path / "e.csv"
    c.write_text("﻿review_id,content\n1,好\n2,\"差,很差\"\n", encoding="utf-8")
    assert [r["content"] for r in dl.records(c)] == ["好", "差,很差"]


def test_locate_prefers_unzipped(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "delivery_dir", lambda: tmp_path)
    assert dl.locate("cs") is None
    (tmp_path / "客服会话.zip").write_bytes(b"")
    assert dl.locate("cs").name == "客服会话.zip"
    (tmp_path / "客服会话.json").write_text("[]", encoding="utf-8")
    assert dl.locate("cs").name == "客服会话.json"


def test_dataset_of_maps_tables():
    assert dl.dataset_of(T.cs_session) == dl.dataset_of(T.cs_turn) == "cs"
    assert dl.dataset_of(T.guide_narr) == "narr" and dl.dataset_of(T.guide_eval) == "eval"
    assert dl.dataset_of(T.sen_comment) == "sen" and dl.dataset_of(T.ods_image) == "img"
    assert dl.dataset_of(T.status) is None


def test_cs_rows():
    s = dl.rows_for("cs", "cs_session", CS)[0]
    assert len(s) == len(cs_synth.SESSION_COLS) and s[-2] == 2 and s[-1] == 20260630
    turns = dl.rows_for("cs", "cs_turn", CS)
    assert len(turns) == 2 and all(len(t) == len(cs_synth.TURN_COLS) for t in turns)
    assert turns[1][7] == "2026-07-01 00:00:10"  # 跨零点顺延
    assert json.loads(turns[0][1]) == CS["source"]


def test_sample_rows():
    ge = {"eval_task_id": "ge_20260630_00000001", "poi": {"scenic_id": "S1", "poi_name": "核桃园", "city": "阿坝"}, "kb_entry": {"kb_id": "SCN_S1"},
          "eval_result": {"verdict": "不合格", "scores": {"总分": 61.5}}, "source": {"kb_kind": "scenic", "planned_issues": [1, 2], "needs_review": True, "scenic_name": "核桃园景区"}}
    r = dl.rows_for("eval", "guide_eval", ge)[0]
    assert len(r) == len(guide_synth.EVAL_COLS)
    assert r[:4] == ("ge_20260630_00000001", "S1", "核桃园景区", "核桃园") and r[7:11] == (2, "不合格", 61.5, 1) and r[-1] == 20260630
    narr = {"request_id": "nar_20260630_00000001", "poi": {"scenic_id": "S1", "poi_name": "花谷", "sub_poi_name": "温室", "city": "玉溪"},
            "sub_poi_knowledge": {"kb_id": "K"}, "visitor_profile": {"出游客群名称": "研学学生"}, "task_params": {"字数上限": 200},
            "reference_narration": {"char_count": 169}, "source": {"kb_kind": "scenic"}}
    r = dl.rows_for("narr", "guide_narr", narr)[0]
    assert len(r) == len(guide_synth.NARR_COLS) and r[7:11] == ("研学学生", 200, 169, None)


def test_sen_row_keeps_privacy_in_private_column():
    r = dict(zip(dl.SEN_COLS, dl.sen_row({"review_id": "805192382", "poi_id": "PFTSCA01009835", "poi_name": "天山天池", "user_id": "395597",
                                          "rating": "5.0", "publish_time": "2026-08-27 01:46:56", "content": "很美", "images": "",
                                          "useful_count": "0", "source": "ctrip", "travel_type": "", "reply": "", "is_deleted": "0"})))
    assert r["comment_id"] == r["root_comment_id"] == "805192382" and r["scenic_id"] == "PFTSCA01009835" and r["channel"] == "ctrip"
    assert r["commenter_id"] == "395597" and "commenter_id" in corpus.SEN_PRIVATE  # 进隐私列，阅览不展示
    ex = json.loads(r["extra_content"])
    assert ex["rating"] == "5.0" and "travel_type" not in ex and ex["from"].startswith("交付数据")
    assert r["image_list"] is None and r["likes"] == 0
    assert dl.rows_for("sen", "sen_comment", {"content": "没有 ID"}) == []


def test_img_row():
    row = {"record_id": "img_P1_1", "poi_id": "87037", "scenic_id": "P1", "image_url": "u", "lon": "101.4", "lat": "", "collect_time": "2026-11-10 16:54:59",
           "width": "750", "height": "1003", "is_modified": "0", "image_id": "248280922176631406"}
    r = dict(zip(dl.IMG_COLS, dl.img_row(row)))
    assert r["travel_date"] == 20261110 and r["poi_id"] == 87037 and r["lat"] is None and r["image_id"] == 248280922176631406
    assert dl.img_row({"record_id": "x"}) is None


def test_delivered_sources_in_corpus():
    for ds, key in (("cs", "dlv_cs"), ("ge", "dlv_ge"), ("nar", "dlv_nar"), ("img", "dlv_img")):
        assert key in corpus.DS_SOURCES[ds] and key in corpus.EXTRA
        assert "import-delivery" in corpus.SOURCES[key]["import_hint"]
    rec = corpus._dlv_json(None, {"record_json": json.dumps({"request_id": "nar_1"})})
    assert rec == {"record": {"request_id": "nar_1"}}
