"""ai_label（AI 标注 · 景点图像识别）的规则测试：候选、校验（含 bbox 定位）、四表组装、标准 JSON、微调样本。不连数据库、不调模型。

    python -m pytest -q tests
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workbench.services.labeling import img_label as ai_label  # noqa: E402
from workbench.services.labeling import standard  # noqa: E402


def row(i, name, city, sub="湖泊湿地型", main="自然风光", grade="4A", province="某省"):
    return dict(scenic_id=f"S{i}", scenic_name=name, province_name=province, city_name=city, district_name="", scenic_main_type=main,
                scenic_sub_type=sub, scenic_grade_level=grade, scenic_core_spots="", scenic_desc="", scenic_alias="")


POOL = ai_label.Pool([
    row(1, "博斯腾湖景区", "巴州"), row(2, "查干湖景区", "松原市"), row(3, "暨阳湖生态旅游区", "苏州市"), row(4, "博斯腾湖大河口", "巴州"),
    row(5, "西湖景区", "巴州"), row(6, "佛山市文创古镇景区", "佛山市", sub="古镇型", main="历史文化"), row(7, "微山湖旅游区", "济宁市"),
])
IMG = dict(record_id="img_S1_42", image_id="42", image_url="https://example.com/a.jpg", scenic_id="S1", scenic_name="博斯腾湖景区", poi_id="9",
           poi_name="博斯腾湖", province="某省", city="巴州", district="", width="640", height="480", review_id="1")


def test_place_names_are_not_visual_keywords():
    assert ai_label.name_kw(ai_label.place_free("佛山市文创古镇景区", "广东省", "佛山市", "")) == {"古镇"}
    assert "山" not in POOL.by_id["S6"]["kw"]


def test_candidates_one_source_two_distractors_deterministic():
    a = ai_label.make_candidates(IMG, POOL, 7, 1)
    b = ai_label.make_candidates(IMG, POOL, 7, 1)
    assert [c["scenic_id"] for c in a] == [c["scenic_id"] for c in b]
    assert [c["no"] for c in a] == ["A", "B", "C"]
    assert [c["role"] for c in a].count("来源") == 1
    picked = {c["scenic_id"] for c in a if c["role"] == "干扰项"}
    assert len(picked) == 2
    assert not picked & {"S1", "S4", "S5"}  # 不选同一景区、名字包含的（同一个地方）、同城的
    assert all(c["pick_rule"].startswith("同子类型") for c in a if c["role"] == "干扰项")


def src_no(cands):
    return next(c["no"] for c in cands if c["role"] == "来源")


def good(cands, pick=None):
    pick = pick or src_no(cands)  # v3 引导标注：默认选来源
    by = {c["no"]: c["scenic_name"] for c in cands}
    others = [n for n in by if n != pick]
    text = (f"图中主体为开阔湖面，近处有木质栈道和亲水平台，远处为低缓的荒漠山体轮廓，水色蓝绿，岸边芦苇成片，天空晴朗顺光。"
            f"排除{by[others[0]]}：图中没有其应有的城市楼群背景；排除{by[others[1]]}：图中芦苇荡与荒漠山体不符合其平原湖区外观。"
            f"综合判断为{by[pick]}。")
    return {"features": [{"type": "主体形态", "desc": "开阔湖面", "bbox": [0, 300, 1000, 800]}, {"type": "参照物", "desc": "木质栈道", "bbox": [100, 650, 520, 980]},
                         {"type": "颜色", "desc": "蓝绿水色", "bbox": [0, 320, 1000, 700]}, {"type": "环境光线", "desc": "晴朗顺光", "bbox": None}],
            "candidates": [{"no": n, "decision": "选中" if n == pick else "排除", "reason": "图中芦苇和栈道与该候选外观" + ("一致" if n == pick else "不符，缺少其城市背景")} for n in by],
            "steps": [{"step": s, "text": s + "的描述：按图中细节逐条说明" + (f"，判为{by[pick]}" if s == "结论" else "")} for s in ai_label.STEPS],
            "reasoning": text, "result": pick, "boundary": "无", "confidence": 0.9}


def test_check_accepts_rule_compliant_output():
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    norm, flags = ai_label.check(good(cands), cands)
    assert flags == [], flags
    assert norm["result_type"] == "match" and len(norm["features"]) == 4 and len(norm["steps"]) == 5
    assert norm["features"][0]["bbox"] == [0, 300, 1000, 800] and norm["features"][3]["bbox"] is None


def test_check_requires_grounded_features():
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    js = good(cands)
    for f in js["features"]:
        f["bbox"] = [500, 500, 400, 600]  # x1 > x2：无效
    _, flags = ai_label.check(js, cands)
    assert any("有效 bbox" in f for f in flags)
    js = good(cands)
    js["features"][1]["desc"] = f"{cands[0]['scenic_name']}的木质栈道"
    _, flags = ai_label.check(js, cands)
    assert any("写了景区名" in f for f in flags)
    assert ai_label.norm_bbox([0.1, 0.2, 0.5, 0.9]) == [100, 200, 500, 900]  # 0~1 小数换算
    assert ai_label.norm_bbox("[1,2,3,4]") is None


def test_check_flags_rule_violations():
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    js = good(cands)
    js["reasoning"] = js["reasoning"].replace("图中主体为", "显然这是始建于1977年的著名景区，图中主体为")
    _, flags = ai_label.check(js, cands)
    assert any("无依据断言" in f for f in flags) and any("图外知识" in f for f in flags)
    js = good(cands)
    js["features"] = js["features"][:1]
    js["candidates"][1]["reason"] = "不像"
    js["reasoning"] = "图中是湖。" * 20
    _, flags = ai_label.check(js, cands)
    assert any("至少要有 2 个" in f for f in flags)
    assert any("太笼统" in f for f in flags)
    assert any("没有点名排除" in f for f in flags)


def test_guided_prompt_names_the_source_and_keeps_t1_boundaries():
    """v4：告诉模型来源，看得出就选它；T1 边界（遮挡 >60%、同框面积相近、串图）照规则标无法判断 / 错配，不硬给答案。"""
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    src = next(c for c in cands if c["role"] == "来源")
    p = ai_label.build_prompt(cands)
    assert f"这张图来自 {src['no']}（{src['scenic_name']}）" in p and f'"result":"{src["no"]}|无法判断|错配|无效"' in p
    assert "遮挡 >60%" in p and "面积差 <20%" in p and "信息不足" in p and "3%~8%" in p and ai_label.PROMPT_VERSION == "img_label_v4"


def test_check_requires_the_source_candidate():
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    src = src_no(cands)
    wrong = next(c["no"] for c in cands if c["role"] == "干扰项")
    _, flags = ai_label.check(good(cands, wrong), cands)
    assert any(f.startswith(f"选中的只能是 {src}") for f in flags)
    js = good(cands)
    js.update(result="无法判断", candidates=[{"no": c["no"], "decision": "无法区分", "reason": "只拍到局部，无法与该候选对比"} for c in cands])
    js["reasoning"] = js["reasoning"][:60] + "只拍到檐角，信息不足，标无法判断。" + "缺少整体轮廓与层数。" * 2
    _, flags = ai_label.check(js, cands)  # 边界写「无」却答无法判断：边界和结果对不上
    assert any("boundary「无」" in f for f in flags)
    js["boundary"] = "局部特写或遮挡"
    norm, flags = ai_label.check(js, cands)
    assert flags == [] and norm["result_type"] == "unsure", flags
    js = good(cands)
    js["boundary"] = "局部特写或遮挡"  # 遮挡 >60% 还硬选来源：T1 错误示例「硬给答案」
    _, flags = ai_label.check(js, cands)
    assert any("边界与丢弃" in f for f in flags)
    js = good(cands)
    js.update(result="错配", boundary="主体与候选不符", candidates=[{"no": c["no"], "decision": "不符", "reason": "图中是一盘菜，不是景区"} for c in cands])
    norm, flags = ai_label.check(js, cands)
    assert norm["result_type"] == "mismatch" and flags == [], flags
    rows = ai_label.build_rows(IMG, 1, cands, norm=norm, flags=flags, model="m")
    assert rows["task"]["label_result"] == "错配" and rows["task"]["is_consistent"] is None


def test_check_flags_answer_leak():
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    js = good(cands)
    js["reasoning"] = js["reasoning"].replace("综合判断为", "正确答案是")
    _, flags = ai_label.check(js, cands)
    assert any("不能提到答案是给定的" in f for f in flags)


def test_rows_assemble_and_sft():
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    src = next(c["no"] for c in cands if c["role"] == "来源")
    wrong = next(c["no"] for c in cands if c["role"] == "干扰项")
    for pick, consistent in ((src, 1), (wrong, 0)):
        norm, flags = ai_label.check(good(cands, pick), cands)
        rows = ai_label.build_rows(IMG, 1, cands, norm=norm, flags=flags, model="m")
        assert len(rows["candidates"]) == 3 and len(rows["steps"]) == 5 and len(rows["features"]) == 4
        assert rows["task"]["is_consistent"] == consistent and rows["task"]["needs_review"] == (0 if consistent else 1)
        rec = ai_label.assemble(rows)
        assert rec["features"][0]["bbox"] == [0, 300, 1000, 800] and rec["features"][3]["bbox"] is None
        std = standard.from_img_record(rec)
        assert standard.validate(std) == [], standard.validate(std)
        assert std["raw"]["record_id"] == IMG["record_id"] and "scenic_name" in std["raw_hidden"]
        assert std["perception"][0]["region"] == {"bbox": [0, 300, 1000, 800]} and std["perception"][3]["region"] == {"whole": True}
        sft = ai_label.sft_sample(rec)
        content = sft["messages"][2]["content"]
        assert content.startswith("<think>\n【感知】") and "bbox[0,300,1000,800]" in content
        out = standard.answer_json(content)
        assert out["result"] == rec["label"]["result"] and len(out["candidates"]) == 3
        s = json.dumps(sft, ensure_ascii=False)  # 候选是来源还是干扰项、怎么挑的、来源景区，不能进训练样本
        assert all(x not in s for x in ("pick_rule", "candidate_role", "图片来源景区", "同子类型", "(来源)", IMG["record_id"]))


def test_v1_rows_without_bbox_go_to_review():
    """img_label_v1 的旧数据没有 bbox：转成标准 JSON 时标需复核，不进微调样本。"""
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    src = next(c["no"] for c in cands if c["role"] == "来源")
    norm, flags = ai_label.check(good(cands, src), cands)
    rows = ai_label.build_rows(IMG, 1, cands, norm=norm, flags=flags, model="m")
    for f in rows["features"]:
        f.update(bbox_x1=None, bbox_y1=None, bbox_x2=None, bbox_y2=None)
    std = standard.from_img_record(ai_label.assemble(rows))
    assert std["quality"]["needs_review"] and any(f.startswith("MM7") for f in std["quality"]["flags"])


def test_precheck_invalid_rows_without_model():
    cands = ai_label.make_candidates(IMG, POOL, 7, 1)
    rows = ai_label.build_rows(IMG, 1, cands, precheck="纯色图")
    t = rows["task"]
    assert t["label_result_type"] == "invalid" and t["model_called"] == 0 and t["precheck_status"] == "纯色图"
    assert all(c["ai_decision"] == "不符" for c in rows["candidates"]) and not rows["features"]
