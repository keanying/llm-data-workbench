"""生成数据附带多模态思维链（cot_gen / cot_store / cot-fill）：离线测试，不连模型、不连数据库。

docs/样例 的三条人工样例（CS / GE / NAR）拆成「生成记录 + 模型回复」：
生成记录 = raw + 生成时的答案（source.intent_class / eval_result / reference_narration），
模型回复 = 样例的感知、推理和模型要补的字段。用假模型跑 label()，应还原出通过校验的标准 JSON。

    python -m pytest -q tests
"""
import copy
import json
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.config import settings  # noqa: E402
from workbench.repositories import cot_store  # noqa: E402
from workbench.services.labeling import cot_gen, standard  # noqa: E402

SAMPLES = json.loads((ROOT / "docs" / "样例" / "标准JSON_七个数据集.json").read_text(encoding="utf-8"))
CS1, CS2 = [x for x in SAMPLES if x["task"] == "CS"][:2]  # 单卡片两诉求 / 图片 + 语音三诉求
GE = next(x for x in SAMPLES if x["task"] == "GE")
NAR = next(x for x in SAMPLES if x["task"] == "NAR")
CFG = {"ai_model": "fake-model"}


# ---------------------------------------------------------------- 样例 → 生成记录 / 模型回复
def gen_record(s):
    rec = copy.deepcopy(s["raw"])
    rec["source"] = {"generate_method": "llm_expand", "watermark": {"key": s["meta"]["watermark"]["key"], "run_id": "r_test"}}
    out = s["output"]
    if s["task"] == "CS":
        c = out["intent_class"]
        items = [{"level1": x["category"], "level2": x["subcategory"]} for x in out["intents"]]
        rec["source"]["intent_class"] = dict(c, items=items if c["level1"] == "多意图复合" else items[:1])
    elif s["task"] == "GE":
        facts = s["raw"]["kb_entry"]["facts"]
        issues = []
        for e in out["fact_accuracy"]["errors"]:
            i = int(e["kb_ref"].split("[")[1].rstrip("]"))
            issues.append({"category": "事实错误", "type": e["point"], "attr": facts[i]["attr"], "guide_said": e["said"],
                           "kb_value": e["correct"], "severity": e["severity"]})
        rec["eval_result"] = {"verdict": "有问题" if issues else "通过", "issues": issues}
    else:
        rec["reference_narration"] = {k: out[k] for k in ("style", "used_facts", "text", "char_count")}
    return rec


def model_reply(s):
    percs = []
    for p in s["perception"]:
        x = {k: p[k] for k in ("id", "media", "aspect", "desc", "clarity") if k in p}
        if p.get("quote"):
            x["quote"] = p["quote"]
        if "bbox" in p.get("region", {}):
            x["bbox"] = p["region"]["bbox"]
        percs.append(x)
    out = s["output"]
    fields = {"CS": ("intents", "no_business_intent"), "NAR": ("style_basis", "dropped_facts")}.get(s["task"])
    got = {k: out[k] for k in fields} if fields else {k: out["fact_accuracy"][k] for k in ("not_judged", "asr_restored")}
    return {"perception": percs, "reasoning": copy.deepcopy(s["reasoning"]), "output": copy.deepcopy(got)}


def fake_llm(*replies, prompts=None):
    """依次返回给定回复（Exception 实例就抛出）；prompts 收集每次的提示词。"""
    seq = list(replies)

    def call(text):
        if prompts is not None:
            prompts.append(text)
        r = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(r, Exception):
            raise r
        return None, None, {"request_id": f"req{len(prompts or [])}"}, copy.deepcopy(r)
    return call


# ---------------------------------------------------------------- 骨架
@pytest.mark.parametrize("s", [CS1, CS2, GE, NAR], ids=lambda s: s["sample_id"])
def test_skeleton(s):
    t, rec = s["task"], gen_record(s)
    sk = cot_gen.skeleton(t, rec, "r_run")
    assert sk["sample_id"] == s["sample_id"] and sk["schema"] == standard.SCHEMA_VERSION
    assert sk["raw"] == s["raw"]  # 生成记录的 L1 字段原样，答案 / source 不进 raw
    assert [(m["id"], m["type"]) for m in sk["media"]] == [(m["id"], m["type"]) for m in s["media"]]
    assert sk["modalities"] == s["modalities"]
    assert sk["perception"] == [] and sk["reasoning"]["steps"] == []
    m = sk["meta"]
    assert (m["dataset"], m["source_record_id"], m["prompt_version"]) == (s["meta"]["dataset"], s["meta"]["source_record_id"], cot_gen.PROMPT_VERSION)
    assert m["watermark"]["key"] == s["meta"]["watermark"]["key"] and m["watermark"]["run_id"] == "r_run"
    if t == "CS":
        assert sk["output"]["intent_class"] == s["output"]["intent_class"] and sk["output"]["intents"] == []
    elif t == "NAR":
        assert {k: sk["output"][k] for k in ("style", "used_facts", "text", "char_count", "char_limit")} == \
               {k: s["output"][k] for k in ("style", "used_facts", "text", "char_count", "char_limit")}
        assert sk["output"]["style_basis"] == "" and sk["output"]["dropped_facts"] == []


def test_skeleton_cs_turn_keys_and_old_data():
    rec = gen_record(CS1)
    rec["turns"][0]["intent_hint"] = "生成时的内部字段"
    rec["turns"][0].pop("ts", None)
    rec["source"] = {}  # 老数据：没有 intent_class、认不出分类
    sk = cot_gen.skeleton("CS", rec)
    assert "intent_hint" not in sk["raw"]["turns"][0] and sk["raw"]["turns"][0]["ts"] is None
    assert sk["output"]["intent_class"] is None
    assert sk["meta"]["watermark"]["key"] == rec["session_id"]


# ---------------------------------------------------------------- GE：生成时的问题清单 → 三维度、评分、评语
def test_ge_output_matches_sample():
    o = cot_gen.ge_output(GE["raw"], gen_record(GE)["eval_result"])
    assert o["score"] == GE["output"]["score"] == 3  # 1 处数值偏差（中级）= 一处轻微错
    assert o["fact_accuracy"]["errors"] == GE["output"]["fact_accuracy"]["errors"]
    assert (o["fact_accuracy"]["value"], o["logic"]["value"], o["compliance"]["value"]) == ("错误", "连贯", "合规")
    assert o["comment"].startswith("①事实：「景区总面积是120亩左右」有误") and "②逻辑：无。③合规：合规。" in o["comment"]


def test_ge_output_logic_compliance_and_gaps():
    """T3：知识库没收录的说法不判错（not_judged）；合规命中枚举即违规；严重度按当前类型表（旧数据存的不算）。"""
    res = {"issues": [
        {"category": "事实错误", "attr": "不在库里", "guide_said": "据说有三百年", "type": "无依据说法", "severity": "中"},
        {"category": "逻辑问题", "type": "前后矛盾", "guide_said": "建于明代", "guide_said_2": "清代始建"},
    ]}
    o = cot_gen.ge_output(GE["raw"], res)
    assert o["fact_accuracy"] == {"value": "正确", "errors": [], "asr_restored": [], "not_judged": ["据说有三百年（知识库未收录，不作判断）"]}
    assert o["logic"] == {"value": "不连贯", "conflicts": ["前后矛盾：「建于明代」与「清代始建」"]}
    assert o["score"] == 3 and "「据说有三百年」知识库未收录，不作判断" in o["comment"]
    res["issues"].append({"category": "合规违规", "type": "绝对化用语", "guide_said": "全国最美", "severity": "中"})
    o = cot_gen.ge_output(GE["raw"], res)
    assert o["compliance"]["value"] == "违规" and o["score"] == 1
    old = {"issues": [dict(x, type="数值偏差", severity="高") for x in gen_record(GE)["eval_result"]["issues"]]}  # 旧数据把数值偏差存成高级
    assert cot_gen.ge_output(GE["raw"], old)["fact_accuracy"]["errors"][0]["severity"] == "中"
    clean = cot_gen.ge_output(GE["raw"], {"issues": []})
    assert clean["score"] == 5 and clean["comment"] == "①事实：无。②逻辑：无。③合规：合规。"


def test_ge_output_refusal():
    o = cot_gen.ge_output(GE["raw"], {"verdict": "拒答", "refusal": {"reason": "识别置信度 0.52，多处听不清"}})
    assert o["refused"] and o["score"] is None and o["fact_accuracy"]["value"] == "无法判断"
    assert o["comment"] == "拒答：识别置信度 0.52，多处听不清。"
    assert cot_gen.ge_output(GE["raw"], {"verdict": "拒答"})["comment"].startswith("拒答：识别质量不足")


# ---------------------------------------------------------------- 提示词
def test_prompt_contents():
    rec = gen_record(CS2)
    p = cot_gen.build_prompt("CS", cot_gen.skeleton("CS", rec), rec=rec)
    assert "T2-多意图拆分(2)" in p and "【意图分类表" in p and "设施状态 / 是否开放" in p
    assert "turns[0].text = " in p and "img1（图片" in p and "aud1（" in p
    assert '"level1": "多意图复合"' in p
    p2 = cot_gen.build_prompt("NAR", cot_gen.skeleton("NAR", gen_record(NAR)), problems=["推理要固定 5 步"])
    assert "perception 返回 []" in p2 and "【上一次输出没通过校验" in p2 and "- 推理要固定 5 步" in p2
    assert "style_basis" in p2 and "NAR-风格(P1)" in p2 and "T2-意图判定" not in p2 and "【意图分类表" not in p2


# ---------------------------------------------------------------- 组装 + 校验 + 调模型（假模型）
@pytest.mark.parametrize("s", [CS1, CS2, GE, NAR], ids=lambda s: s["sample_id"])
def test_label_roundtrip(s):
    prompts = []
    res = cot_gen.label(s["task"], gen_record(s), CFG, "r_run", call=fake_llm(model_reply(s), prompts=prompts))
    assert res["status"] == "ok", res["problems"]
    assert res["attempts"] == 1 and res["request_ids"] == ["req1"] and len(prompts) == 1
    std = res["std"]
    assert standard.validate(std) == []
    assert std["perception"] == s["perception"]  # 字符区间由程序按 quote 重新定位，和人工样例一致
    assert std["reasoning"] == s["reasoning"]
    assert std["meta"]["model"] == "fake-model" and std["meta"]["labeled_at"]
    assert std["quality"]["needs_review"] is False and std["quality"]["checks"][0]["pass"] is True
    if s["task"] == "CS":
        assert std["output"] == s["output"]
    if s["task"] == "NAR":
        assert std["output"] == s["output"]


def test_assemble_renumbers_perception_and_locates_quotes():
    reply = model_reply(CS2)
    for p in reply["perception"]:
        p["id"] = "x" + p["id"]
    for st in reply["reasoning"]["steps"]:
        for e in st["evidence"]:
            if e["type"] == "perception":
                e["ref"] = "x" + e["ref"]
    std, probs = cot_gen.assemble("CS", cot_gen.skeleton("CS", gen_record(CS2)), reply)
    assert probs == [] and std["perception"] == CS2["perception"]
    assert std["reasoning"]["steps"] == CS2["reasoning"]["steps"]


def test_assemble_reports_bad_quote_and_step_count():
    reply = model_reply(GE)
    reply["perception"][1]["quote"] = "原文里没有这句话"
    reply["reasoning"]["steps"] = reply["reasoning"]["steps"][:4]
    std, probs = cot_gen.assemble("GE", cot_gen.skeleton("GE", gen_record(GE)), reply)
    assert any("p2 的 quote「原文里没有这句话」在 aud1 原文里找不到" in p for p in probs)
    assert any("现在是 4 步" in p for p in probs)
    assert std["perception"][1]["region"] == {"whole": True}


def test_assemble_cs_cleans_model_fields():
    reply = model_reply(CS1)
    reply["output"]["intents"][0]["slots"]["visit_date"] = "未知"
    reply["output"]["intents"][0]["slots"]["facility"] = ["观光车", "索道"]
    reply["output"]["intents"][0]["turn"] = "3"
    reply["output"]["intents"].extend(copy.deepcopy(reply["output"]["intents"]) * 2)  # 5 个：只留前 3 个
    reply["output"]["no_business_intent"] = True  # 有诉求时不能为 true
    std, _ = cot_gen.assemble("CS", cot_gen.skeleton("CS", gen_record(CS1)), reply)
    ints = std["output"]["intents"]
    assert [x["no"] for x in ints] == [1, 2, 3] and "visit_date" not in ints[0]["slots"] and ints[0]["turn"] == 3
    assert ints[0]["slots"]["facility"] == "观光车、索道"  # 槽位值是字符串
    assert std["output"]["no_business_intent"] is False


def test_assemble_cs_old_data_infers_class():
    rec = gen_record(CS1)
    rec["source"] = {}
    std, _ = cot_gen.assemble("CS", cot_gen.skeleton("CS", rec), model_reply(CS1))
    assert std["output"]["intent_class"] == {"level1": "多意图复合", "level2": "2 个诉求"}
    std, _ = cot_gen.assemble("CS", cot_gen.skeleton("CS", rec), {"output": {"intents": [], "no_business_intent": True}})
    assert std["output"]["intent_class"] == {"level1": "无业务意图", "level2": "纯情绪"} and std["output"]["no_business_intent"]


def test_check_cs_must_match_generation_plan():
    rec = gen_record(CS1)
    reply = model_reply(CS1)
    reply["output"]["intents"][1]["subcategory"] = "寄存"
    std, _ = cot_gen.assemble("CS", cot_gen.skeleton("CS", rec), reply)
    probs = cot_gen.check("CS", std, rec)
    assert any("各诉求分类应为 价格咨询 / 门票价格；服务设施 / 停车" in p for p in probs)
    std["output"]["intent_class"] = {"level1": "价格咨询", "level2": "门票价格"}
    assert any("整段分类应为生成时的 多意图复合 / 2 个诉求" in p for p in cot_gen.check("CS", std, rec))


def test_check_nar_dropped_facts_must_be_kb_attrs():
    reply = model_reply(NAR)
    reply["output"]["dropped_facts"].append({"attr": "门票价格", "why": "库里没有"})
    std, _ = cot_gen.assemble("NAR", cot_gen.skeleton("NAR", gen_record(NAR)), reply)
    assert any("门票价格 不是知识库的知识点" in p for p in cot_gen.check("NAR", std))
    reply["output"]["style_basis"] = ""
    _, probs = cot_gen.assemble("NAR", cot_gen.skeleton("NAR", gen_record(NAR)), reply)
    assert any("style_basis 没写" in p for p in probs)


def test_label_retries_with_problems_then_passes():
    bad = model_reply(GE)
    bad["reasoning"]["steps"] = bad["reasoning"]["steps"][:3]
    prompts = []
    res = cot_gen.label("GE", gen_record(GE), CFG, call=fake_llm(bad, model_reply(GE), prompts=prompts))
    assert res["status"] == "ok" and res["attempts"] == 2 and len(res["request_ids"]) == 2
    assert "【上一次输出没通过校验" not in prompts[0] and "现在是 3 步" in prompts[1]


def test_label_keeps_best_and_marks_review():
    bad = model_reply(NAR)
    bad["output"]["style_basis"] = ""
    worse = copy.deepcopy(bad)
    worse["reasoning"]["steps"] = []
    res = cot_gen.label("NAR", gen_record(NAR), CFG, call=fake_llm(bad, worse))
    assert res["status"] == "review" and res["attempts"] == 1 + cot_gen.RETRIES == 3  # 带着问题自修 2 次
    assert len(res["std"]["reasoning"]["steps"]) == 5  # 取问题最少的第一版
    q = res["std"]["quality"]
    assert q["needs_review"] and q["checks"][0]["pass"] is False and q["flags"] == res["problems"]


def test_label_call_failure():
    res = cot_gen.label("CS", gen_record(CS1), CFG, call=fake_llm(ValueError("JSON 修不好")))
    assert res["status"] == "failed" and res["std"] is None and res["problems"] == ["ValueError: JSON 修不好"]
    # 第一次成功（有问题）、重写时调用失败：保留第一次的结果
    bad = model_reply(CS1)
    bad["reasoning"]["steps"] = bad["reasoning"]["steps"][:4]
    res = cot_gen.label("CS", gen_record(CS1), CFG, call=fake_llm(bad, RuntimeError("超时")))
    assert res["status"] == "review" and res["std"] is not None


# ---------------------------------------------------------------- 生成流程里的挂接 / 统计 / 存文件
def test_attach_take_count_summary(monkeypatch):
    rec = gen_record(NAR)
    res = cot_gen.attach("narr", rec, CFG, "r1", call=fake_llm(model_reply(NAR)))
    assert rec["source"]["cot"] == {"status": "ok", "dataset": "nar_label", "prompt_version": cot_gen.PROMPT_VERSION, "problems": 0}
    assert cot_gen.take(rec) is res and "_cot" not in rec and cot_gen.take(rec) is None
    assert cot_gen.attach("img", {}, CFG) is None
    stats = {}
    cot_gen.count(stats, res)
    cot_gen.count(stats, {"status": "review"})
    cot_gen.count(stats, None)
    assert stats == {"cot_ok": 1, "cot_review": 1}
    assert cot_gen.summary(stats) == "思维链：通过 1，需复核 1，失败 0。" and cot_gen.summary({}) == ""

    def boom(*a, **k):
        raise ConnectionError("断网")
    monkeypatch.setattr(cot_gen, "attach", boom)
    logs, rec2 = [], gen_record(GE)
    assert cot_gen.safe_attach("eval", rec2, CFG, log=logs.append) is None
    assert rec2["_cot"]["status"] == "failed" and rec2["source"]["cot"]["status"] == "failed" and "断网" in logs[0]
    assert cot_gen.safe_attach("eval", gen_record(GE), CFG, enabled=False) is None


def test_save_and_load_file(tmp_path, monkeypatch):
    res = cot_gen.label("GE", gen_record(GE), CFG, call=fake_llm(model_reply(GE)))
    cur = FakeCursor()
    cot_gen.save(res, cur=cur, out_dir=tmp_path, run_id="r9")
    cot_gen.save({"std": None, "status": "failed"}, cur=cur, out_dir=tmp_path)  # 失败的不存
    lines = (tmp_path / "cot_std.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0]) == res["std"]
    assert len(cur.rows) == 1 and cur.rows[("ge_label", GE["meta"]["source_record_id"])]["run_id"] == "r9"

    # 批次目录补写进库：needs_review 决定 status
    review = copy.deepcopy(res["std"])
    review["meta"]["source_record_id"] = "ge_x"
    review["quality"] = {"needs_review": True, "flags": ["要复核"]}
    with (tmp_path / "cot_std.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(review, ensure_ascii=False) + "\n\n")
    cur2 = FakeCursor()
    monkeypatch.setattr("workbench.core.db.cursor", contextmanager(lambda: (yield cur2)))
    logs = []
    assert cot_gen.load_file(tmp_path / "cot_std.jsonl", log=logs.append) == 2
    assert cur2.rows[("ge_label", "ge_x")]["status"] == "review" and json.loads(cur2.rows[("ge_label", "ge_x")]["problems"]) == ["要复核"]
    assert cot_gen.load_file(tmp_path / "没有.jsonl") == 0


# ---------------------------------------------------------------- 导出
def test_export_line_formats():
    std = cot_gen.label("CS", gen_record(CS1), CFG, call=fake_llm(model_reply(CS1)))["std"]
    assert json.loads(cot_gen.export_line(std, "std_jsonl")) == std
    sft = json.loads(cot_gen.export_line(std, "sft_jsonl"))
    assert sft == json.loads(json.dumps(standard.to_sft(std, "think"), ensure_ascii=False))
    assert json.loads(cot_gen.export_line(std, "swift_jsonl")) == json.loads(json.dumps(standard.to_swift(std, "think"), ensure_ascii=False))
    review = copy.deepcopy(std)
    review["quality"]["needs_review"] = True
    assert cot_gen.export_line(review, "std_jsonl") is not None
    assert cot_gen.export_line(review, "std_jsonl", include_review=False) is None
    assert cot_gen.export_line(review, "sft_jsonl") is None and cot_gen.export_line(review, "swift_jsonl") is None
    assert cot_gen.export_line(None, "std_jsonl") is None


def test_export_rows_skips_missing(monkeypatch):
    std = cot_gen.label("NAR", gen_record(NAR), CFG, call=fake_llm(model_reply(NAR)))["std"]
    rid = NAR["meta"]["source_record_id"]
    monkeypatch.setattr(cot_store, "load", lambda ds, ids: {rid: std} if ds == "nar_label" else {})
    rows = cot_gen.export_rows("nar_label", ["没有思维链", rid], "sft_jsonl")
    assert len(rows) == 1 and json.loads(rows[0])["messages"]


def test_export_formats_wired():
    from workbench.services.synth import cs_synth
    assert set(cot_gen.EXPORT_FORMATS) == {"std_jsonl", "sft_jsonl", "swift_jsonl", "sharegpt_jsonl", "alpaca_jsonl"}
    assert set(cot_gen.EXPORT_FORMATS) <= set(cs_synth.EXPORT_FORMATS)
    js = (ROOT / "workbench" / "web" / "app.js").read_text(encoding="utf-8")
    # 页面导出只有「完整结构 JSONL」(std_jsonl) 和「微调 JSONL」(其余四种选一种)，每种都要接上
    assert all(f"'{k}'" in js or f'"{k}"' in js for k in cot_gen.EXPORT_FORMATS)


# ---------------------------------------------------------------- 思维链表（假游标）
class FakeCursor:
    """够 cot_store 用的 pymysql 游标：执行 DDL / INSERT … ON DUPLICATE KEY UPDATE / SELECT … IN / DELETE。"""

    def __init__(self, rows=None, missing=False):
        self.rows, self.sql, self.missing, self._out = rows if rows is not None else {}, [], missing, []
        self.connection = object()

    def execute(self, sql, params=()):
        self.sql.append(sql)
        s = " ".join(sql.split())
        if s.startswith("CREATE TABLE"):
            return 0
        if s.startswith("SHOW COLUMNS"):  # 老库补列：这里当作已经有了
            self._out = [{"Field": "src_snapshot"}]
            return 1
        if self.missing:
            raise RuntimeError("(1146, \"Table 'x.dwd_ai_cot_label_di' doesn't exist\")")
        if s.startswith("INSERT"):
            keys = ("dataset", "record_id", "status", "needs_review", "model", "prompt_version", "run_id", "problems", "std_json")
            r = dict(zip(keys, params))
            self.rows[(r["dataset"], r["record_id"])] = r
            return 1
        if s.startswith("SELECT"):
            ds, ids = params[0], set(params[1:])
            self._out = [{"record_id": k[1], "std_json": v["std_json"]} for k, v in self.rows.items() if k[0] == ds and k[1] in ids]
            return len(self._out)
        if s.startswith("DELETE"):
            ds, ids = params[0], set(params[1:])
            gone = [k for k in self.rows if k[0] == ds and (not ids or k[1] in ids)]
            for k in gone:
                del self.rows[k]
            return len(gone)
        raise AssertionError(sql)

    def fetchall(self):
        return self._out


def test_cot_store_table_and_ddl():
    assert settings.tables.cot_label == "dwd_ai_cot_label_di"
    assert "dwd_ai_cot_label_di" in cot_store.TABLE and "PRIMARY KEY (dataset, record_id)" in cot_store.DDL


def test_cot_store_save_load_have_delete(monkeypatch):
    cur = FakeCursor()
    std = cot_gen.label("CS", gen_record(CS1), CFG, call=fake_llm(model_reply(CS1)))["std"]
    std["meta"]["model"] = "m" * 200
    cot_store.save(cur, std, "ok", [], "r" * 60)
    cot_store.save(cur, std, "review", ["改过一次"], "r2")  # 同一条覆盖
    rid = CS1["meta"]["source_record_id"]
    assert len(cur.rows) == 1
    row = cur.rows[("cs_label", rid)]
    assert row["status"] == "review" and row["run_id"] == "r2" and json.loads(row["problems"]) == ["改过一次"]
    assert len(row["model"]) == 128 and row["needs_review"] == 0
    assert cot_store.load("cs_label", [rid, "没有", None], cur=cur) == {rid: std}
    assert cot_store.load("ge_label", [rid], cur=cur) == {} and cot_store.load("cs_label", []) == {}
    assert cot_store.load("cs_label", [rid], cur=FakeCursor(missing=True)) == {}  # 表还没建
    monkeypatch.setattr(cot_store, "cursor", contextmanager(lambda: (yield cur)))
    assert cot_store.have("cs_label", [rid, "没有"]) == {rid}
    assert cot_store.delete("cs_label", ["没有"]) == 0 and cot_store.delete("cs_label") == 1 and cur.rows == {}


# ---------------------------------------------------------------- cot-fill：补写
def test_backfill(monkeypatch):
    from workbench.core import db
    from workbench.repositories import watermark
    recs = [gen_record(GE)] + [dict(gen_record(GE), eval_task_id=f"ge_{i}") for i in range(4)]
    cur = FakeCursor()
    cot_store.save(cur, dict(cot_gen.skeleton("GE", recs[1]), quality={}), "ok")  # ge_0 已有思维链
    monkeypatch.setattr(cot_gen, "_records", lambda kind, f: iter(copy.deepcopy(recs)))
    monkeypatch.setattr(cot_store, "cursor", contextmanager(lambda: (yield cur)))
    monkeypatch.setattr(db, "cursor", contextmanager(lambda: (yield cur)))
    monkeypatch.setattr(watermark, "new_run_id", lambda: "run_fill")
    seen, real_label = [], cot_gen.label

    def fake_label(task, rec, cfg, run_id):
        seen.append(rec["eval_task_id"])
        r = real_label(task, rec, cfg, run_id, call=fake_llm(model_reply(GE)))
        if rec["eval_task_id"] == "ge_2":
            r = dict(r, status="review", problems=["要复核"])
        if rec["eval_task_id"] == "ge_3":
            r = dict(std=None, status="failed", problems=["超时"])
        return r
    monkeypatch.setattr(cot_gen, "label", fake_label)
    logs = []
    st = cot_gen.backfill("eval", CFG, limit=0, workers=2, log=logs.append)
    assert "ge_0" not in seen and len(seen) == 4
    assert st == {"total": 4, "skipped": 1, "outdated": 0, "todo": 4, "cot_ok": 2, "cot_review": 1, "cot_failed": 1}
    assert {k[1] for k in cur.rows} == {"ge_0", "ge_1", "ge_2", GE["raw"]["eval_task_id"]}
    assert cur.rows[("ge_label", "ge_1")]["run_id"] == "run_fill"
    assert "要补写思维链 4 条（已有思维链跳过 1 条）" in logs[0] and logs[-1].startswith("完成。思维链：通过 2，需复核 1，失败 1")

    seen.clear()
    st = cot_gen.backfill("eval", CFG, limit=2, redo=True, log=lambda m: None)
    assert st["total"] == 2 and st["skipped"] == 0 and sorted(seen) == sorted([GE["raw"]["eval_task_id"], "ge_0"])  # redo：已有的也重写；limit 取前 2 条

    # recheck：按当前口径复查，只重写不符合的（旧口径评 2 分的 GE）和没有思维链的
    seen.clear()
    for r in recs:
        res = real_label("GE", copy.deepcopy(r), CFG, "r", call=fake_llm(model_reply(GE)))
        cot_store.save(cur, res["std"], "ok")
    stale = copy.deepcopy(cot_store.load("ge_label", ["ge_1"], cur=cur)["ge_1"])
    stale["output"]["score"] = 2  # 旧口径：1 处数值偏差记高级 → 2 分
    cot_store.save(cur, stale, "ok")
    cur.rows = {k: v for k, v in cur.rows.items() if k[1] != "ge_2"}  # ge_2 没有思维链
    logs = []
    st = cot_gen.backfill("eval", CFG, limit=0, workers=1, recheck=True, log=logs.append)
    assert sorted(seen) == ["ge_1", "ge_2"] and st["outdated"] == 1 and st["skipped"] == 3, (seen, st)
    assert "要重写 2 条（不符合口径 1 条" in logs[0] and "GE 评分应为 3" in logs[0]


def test_cli_cot_fill():
    from workbench import cli
    import importlib
    mod, fn, _ = cli.COMMANDS["cot-fill"]
    assert getattr(importlib.import_module(mod), fn) is cot_gen.main
    with pytest.raises(SystemExit):
        cot_gen.main(["--ds", "rec"])  # 票务推荐还没有生成流程，补写只支持 cs / eval / narr


def test_schema_sql_matches_store_ddl():
    """sql/schema.sql 里的思维链表和代码建表语句一致（文档 / 手工建表用的是 schema.sql）。"""
    sql = (ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
    body = cot_store.DDL.split("(", 1)[1]
    assert f"CREATE TABLE IF NOT EXISTS {settings.tables.cot_label} (" in sql
    assert all(line.strip() in sql for line in body.splitlines() if line.strip())


def test_cs_turn_numbers_checked():
    """推理里说「第 N 轮」要用 turn 值：引的原话、说的角色都要对得上；诉求轮次要是游客发言。"""
    from workbench.services.labeling import cot_gen
    turns = [dict(turn=1, role="user", text="在吗"), dict(turn=2, role="agent", text="您好"),
             dict(turn=3, role="user", text="上午场的票下午能进吗"), dict(turn=4, role="agent", text="可以的"),
             dict(turn=5, role="user", text="不用补票对吧？"), dict(turn=6, role="agent", text="是的")]

    def std(content, summary="", turn=3):
        return dict(raw=dict(turns=turns), reasoning=dict(steps=[dict(no=1, content=content)], summary=summary),
                    output=dict(intents=[dict(no=1, turn=turn)]))
    ok = std("第 3 轮游客问「上午场的票下午能进吗」，第 5 轮追问「不用补票对吧」；第 2、4、6 轮是客服", "客服第 4、6 轮答复")
    assert cot_gen.turn_problems(ok) == []
    bad = cot_gen.turn_problems(std("第 4 轮追问「不用补票对吧」；第 2、5 轮是客服", "游客第 7 轮", turn=4))
    assert any("实际在第 5 轮" in p for p in bad)
    assert any("第 5 轮是客服" in p for p in bad)
    assert any("第 7 轮是游客" in p for p in bad)
    assert any("turn = 4 不是游客" in p for p in bad)
    assert "turns[].turn" in cot_gen.build_prompt("CS", dict(raw=dict(turns=turns), media=[], output=dict(intents=[], intent_class=None, no_business_intent=False)))



def test_cot_auto_repairs():
    """没有媒体时编的感知去掉；引用原文少字 / 拼接的就地修；总结略超 200 字在句末截断。"""
    from workbench.services.labeling import cot_gen
    t = "基本都问完了，就是觉得你们机器人回得太慢，催了半天才来人工，体验一般般，先这样吧，谢谢"
    assert cot_gen.fix_quote(t, "就是觉得你们机器人回得太慢，催了半天才人工，体验一般般") == "就是觉得你们机器人回得太慢，催了半天才来人工，体验一般般"
    assert cot_gen.fix_quote("甲乙丙丁戊己庚。辛壬癸子丑寅卯。", "甲乙丙丁戊己庚。辛壬癸子丑寅卯辰") == "甲乙丙丁戊己庚"
    assert cot_gen.fix_quote(t, "完全不相干的一句话哈哈哈") is None
    long = "这是第一句话，说明诉求和对象。" * 13 + "最后补一句。"
    assert len(long) > 200 and 80 <= len(cot_gen.trim_summary(long)) <= 200 and cot_gen.trim_summary("短") == "短"
    base = dict(raw=dict(turns=[dict(turn=1, role="user", text="在吗")]), media=[], perception=[], output=dict(intents=[], intent_class=None, no_business_intent=True))
    js = dict(perception=[dict(id="p1", media="raw_dialogue", desc="x")],
              reasoning=dict(steps=[dict(stage="观察", content="c", evidence=[dict(type="perception", ref="p1"), dict(type="raw", ref="turns[0].text", quote="在吗")])],
                             summary="s"), output={})
    std, _ = cot_gen.assemble("CS", base, js)
    assert std["perception"] == [] and [e["type"] for e in std["reasoning"]["steps"][0]["evidence"]] == ["raw"]


def test_check_cs_no_business_intent_expects_empty_intents():
    """生成计划是无业务意图（纯情绪等）：intents 为 []、no_business_intent = true 就算对上，不再要求诉求里写「无业务意图」。"""
    rec = gen_record(CS1)
    rec["source"]["intent_class"] = {"level1": "无业务意图", "level2": "纯情绪", "items": [{"level1": "无业务意图", "level2": "纯情绪"}]}
    reply = model_reply(CS1)
    reply["output"].update(intents=[], no_business_intent=True)
    std, _ = cot_gen.assemble("CS", cot_gen.skeleton("CS", rec), reply)
    assert not any("诉求" in p or "无业务意图" in p for p in cot_gen.check("CS", std, rec))
    assert "intents 给 []" in cot_gen.build_prompt("CS", cot_gen.skeleton("CS", rec), rec=rec)
    reply["output"].update(intents=model_reply(CS1)["output"]["intents"][:1], no_business_intent=False)
    std, _ = cot_gen.assemble("CS", cot_gen.skeleton("CS", rec), reply)
    assert any("intents 应为 []" in p for p in cot_gen.check("CS", std, rec))
