"""AI 标注输出标准 ai-label/2.0（多模态思维链）：样例都要通过 Schema、通用规则和多模态规则；raw 是真实结构；整条样本不出现字符串里套 JSON。

    python -m pytest -q tests
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.services.labeling import standard  # noqa: E402
from workbench.services.synth import cs_synth  # noqa: E402

EXAMPLES = json.loads((ROOT / "docs" / "样例" / "标准JSON_七个数据集.json").read_text(encoding="utf-8"))
BY_ID = {x["sample_id"]: x for x in EXAMPLES}


def test_examples_cover_all_tasks_and_modalities_and_validate():
    assert {x["task"] for x in EXAMPLES} == set(standard.TASK_NAME)
    mods = {m for x in EXAMPLES for m in x["modalities"]}
    assert {"image", "audio", "card", "text"} <= mods
    for x in EXAMPLES:
        assert standard.validate(x) == [], (x["sample_id"], standard.validate(x))
        assert all(c["pass"] for c in x["quality"]["checks"]), x["sample_id"]


def test_raw_keeps_real_l1_structure():
    """raw 的顶层字段与交付 L1 结构一致（客服 / 讲解评价 / 个性化讲解用 cs_synth.L1_KEYS，不改名、不压平）。"""
    kind = {"CS": "cs", "GE": "eval", "NAR": "narr"}
    for x in EXAMPLES:
        if x["task"] in kind:
            assert list(x["raw"]) == cs_synth.L1_KEYS[kind[x["task"]]], x["sample_id"]
        if x["task"] == "CS":
            assert {t["role"] for t in x["raw"]["turns"]} <= {"user", "agent"}
    x = copy.deepcopy(EXAMPLES[0])
    x["raw"]["imageUrl"] = x["raw"].pop("image_url")
    assert any("imageUrl" in p for p in standard.validate(x))


def _strings(o):
    if isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)
    elif isinstance(o, str):
        yield o


def test_no_json_inside_strings():
    """标准 JSON 是纯对象：任何字符串值都不能本身是一段 JSON 对象 / 数组。"""
    for x in EXAMPLES:
        for s in _strings(x):
            t = s.strip()
            if t[:1] in "{[":
                try:
                    json.loads(t)
                except ValueError:
                    continue
                raise AssertionError(f"{x['sample_id']} 有字符串里套 JSON：{t[:60]}")


def test_same_reasoning_shape_for_every_task():
    for x in EXAMPLES:
        steps = x["reasoning"]["steps"]
        assert [s["stage"] for s in steps] == standard.STAGES
        assert all(set(s) == {"no", "stage", "title", "content", "evidence"} for s in steps)
        if x["media"]:  # 有媒体就有感知，第 1、2 步都引用感知
            assert x["perception"]
            assert all(any(e["type"] == "perception" for e in s["evidence"]) for s in steps[:2])


def test_media_resolve_from_raw():
    cs = BY_ID["csl_cs_20260815_000231_v1"]
    img, aud = cs["media"]
    assert standard.media_url(cs, img) == cs["raw"]["turns"][2]["text"]
    assert standard.media_text(cs, aud) == cs["raw"]["turns"][3]["text"]
    p = next(p for p in cs["perception"] if p["media"] == "aud1" and "char" in p["region"])
    s, e = p["region"]["char"]
    assert standard.media_text(cs, aud)[s:e] == p["quote"]


def test_sft_formats():
    for x in EXAMPLES:
        think = standard.to_sft(x, "think")
        assert [m["role"] for m in think["messages"]] == ["system", "user", "assistant"]
        body = think["messages"][2]["content"]
        assert body.startswith("<think>\n") and "【推理】" in body
        assert json.loads(body.split("</think>")[1]) == x["output"]
        split = standard.to_sft(x, "split")
        assert json.loads(split["messages"][2]["content"]) == x["output"] and "【推理】" in split["messages"][2]["reasoning_content"]
        js = json.loads(standard.to_sft(x, "json")["messages"][2]["content"])
        assert set(js) == {"perception", "reasoning", "output"}
        s = json.dumps(think, ensure_ascii=False)
        assert "quality" not in s and '"meta"' not in s
        for k in x["raw_hidden"]:  # 隐藏字段不进模型输入
            assert f'"{k}":' not in think["messages"][1]["content"][-1]["text"].split("候选 / 预标：")[0]
    img = standard.to_sft(EXAMPLES[0], "think")["messages"][1]["content"]
    assert img[1]["type"] == "image_url"
    sw = standard.to_swift(BY_ID["csl_cs_20260815_000231_v1"])
    assert sw["messages"][1]["content"].count("<image>") == 1 and len(sw["images"]) == 1


def test_bbox_abs_conversion():
    x = EXAMPLES[0]
    js = json.loads(standard.to_sft(x, "json", bbox="abs")["messages"][2]["content"])
    assert js["perception"][0]["region"]["bbox"] == standard.bbox_abs(x["perception"][0]["region"]["bbox"], 1736, 2312)
    assert x["perception"][0]["region"]["bbox"] == [110, 50, 945, 640]  # 原样不被改


def test_validate_catches_multimodal_violations():
    x = copy.deepcopy(EXAMPLES[0])
    x["reasoning"]["steps"] = x["reasoning"]["steps"][:4]
    x["reasoning"]["summary"] = "太短"
    p = standard.validate(x)
    assert any("阶段" in s for s in p) and any("80~200" in s for s in p)

    def broken(i, f):
        y = copy.deepcopy(EXAMPLES[i])
        f(y)
        return standard.validate(y)

    assert any(s.startswith("MM3") for s in broken(0, lambda y: y["perception"][1]["region"].update(bbox=[500, 50, 400, 600])))
    assert any(s.startswith("MM3") for s in broken(4, lambda y: y["perception"][5].update(quote="面积155亩")))
    assert any(s.startswith("MM2") for s in broken(6, lambda y: y.update(perception=[])))
    assert any(s.startswith("MM4") for s in broken(2, lambda y: y["reasoning"]["steps"][4]["evidence"][0].update(quote="成人票100元")))
    assert any(s.startswith("MM5") for s in broken(1, lambda y: y["reasoning"]["steps"][1].update(evidence=[y["reasoning"]["steps"][1]["evidence"][0] | {"type": "rule"}])))
    assert any(s.startswith("MM6") for s in broken(0, lambda y: y["perception"][0].update(desc="天坛公园的圆形殿宇")))
    assert any(s.startswith("MM7") for s in broken(0, lambda y: y["reasoning"]["steps"][2]["evidence"].append(
        {"type": "raw", "ref": "scenic_name", "quote": "天坛公园"})))
    assert any(s.startswith("MM1") for s in broken(4, lambda y: y.update(modalities=["text"])))


def test_settled_task_conventions():
    """SEN 子类必须属于大类、image_support 与配图一致；GE 评分按严重度口径；bbox 是整数；CS 槽位取值受控。"""
    def broken(sid, f):
        y = copy.deepcopy(BY_ID[sid])
        f(y)
        return standard.validate(y)

    assert any("不属于大类" in s for s in broken("senl_772157863_v1", lambda y: y["output"]["feedbacks"][0].update(level2="门票")))
    assert any(s.startswith("MM7") and "无图" in s for s in broken("senl_684170023_v1", lambda y: y["output"]["feedbacks"][2].update(image_support="无图")))
    assert any(s.startswith("MM7") for s in broken("senl_772157863_v1", lambda y: y["output"]["feedbacks"][0].update(image_support="佐证")))
    assert any("GE 评分应为 2" in s for s in broken("gel_ge_20260630_00373484_v1", lambda y: y["output"].update(score=3)))
    assert any("GE 评分应为 3" in s for s in broken("gel_ge_20260630_00373484_v1",
                                                 lambda y: y["output"]["fact_accuracy"]["errors"][0].update(severity="中")))
    assert broken("imgl_PFTSCE01001756_2565650886173364356_v1", lambda y: y["perception"][0]["region"].update(bbox=[110.5, 50, 945, 640]))
    assert broken("csl_cs_20260815_000231_v1", lambda y: y["output"]["intents"][0]["slots"].update(need_type="能不能进"))
    assert standard.ge_expected_score({"fact_accuracy": {"value": "正确", "errors": []}, "logic": {"value": "连贯"},
                                       "compliance": {"value": "违规"}}) == 1


def test_rec_rules():
    """REC：唯一推荐、逐个产品留痕、价格锚点与列表一致、话术 80~150 字且不用绝对化用语。"""
    for sid in ("recl_5a97da24f924f00a642e32fb0b5e3c4e_v1", "recl_demo_V90010101_P102_v1"):
        assert standard.validate(BY_ID[sid]) == []
    def probs(**mut):
        x = copy.deepcopy(BY_ID["recl_demo_V90010101_P102_v1"])
        for f in mut.values():
            f(x["output"])
        return " | ".join(standard.validate(x))
    assert "价格锚点 120" in probs(a=lambda o: o["recommend"].update(price=120))
    assert "只能推 1 个" in probs(a=lambda o: o["product_checks"][3].update(verdict="推", reason_code="推荐"))
    assert "漏了产品 P106" in probs(a=lambda o: o["product_checks"].pop())
    p = probs(a=lambda o: o.update(pitch=o["pitch"] + "全网最低价，仅剩最后3张！"))
    assert "绝对化" in p and "pitch_char_count" in p
    assert "推荐品不是评分最高的" in probs(a=lambda o: o["scores"][1].update(crowd=40, pain=30, stock=15, price=15, total=100))

def test_pri_rules():
    """PRI：建议价整数、在保底 ~ 封顶之间、调幅不超限、action 与涨跌一致、C1~C4 写数值；停标上报要列缺失口径。"""
    x = copy.deepcopy(BY_ID["pril_demo_P101_2026-12-26_v1"])
    x["output"].update(suggest_price=210, change_ratio=0.75, action="下调")
    x["output"]["checks"][1]["value"] = "已合规"
    probs = " | ".join(standard.validate(x))
    for frag in ("超出保底 80 ~ 封顶 200", "超过限幅 50%", "action 应为「上调」", "C1 要写数值"):
        assert frag in probs, frag
    y = copy.deepcopy(BY_ID["pril_dp_2026-10-05_433572_5027984_v1"])
    assert standard.validate(y) == []
    y["output"]["missing"] = []
    y["output"]["suggest_price"] = 100
    probs = " | ".join(standard.validate(y))
    assert "停标上报时 suggest_price" in probs and "missing" in probs


def test_field_guide():
    """字段手册：每个样例字段都有说明；每条非规则证据都画得出连线；七个数据集都有样例。"""
    from workbench.services.labeling import field_guide
    d = field_guide.build()
    assert [t["task"] for t in d["tasks"]] == field_guide.TASK_ORDER and set(field_guide.TASK_ORDER) == set(standard.TASK_NAME)
    assert all(t["samples"] for t in d["tasks"])
    assert field_guide.undocumented() == []
    for sid, x in d["samples"].items():
        assert sid in field_guide.TITLES, sid
        ls = d["links"][sid]
        ev = [(s, e) for s, st in enumerate(x["reasoning"]["steps"]) for e, v in enumerate(st["evidence"]) if v["type"] != "rule"]
        froms = {l["from"] for l in ls}
        for s, e in ev:
            assert f"reasoning.steps[{s}].evidence[{e}]" in froms, (sid, s, e)
        for l in ls:
            assert l["kind"] in d["link_kinds"]
            for end in (l["from"], l["to"]):
                assert standard.get_path(x, end, None) is not None or end.startswith("raw."), (sid, end)
    assert field_guide.image_file("qiniandian.jpg") and field_guide.image_file("../config.yaml") is None
