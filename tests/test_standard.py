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
        # 必有 5 个字段；items（逐项判定）/ calc（计算）是 CoT 协议 v1.2 的可选构件
        assert all({"no", "stage", "title", "content", "evidence"} <= set(s) <= {"no", "stage", "title", "content", "evidence", "items", "calc"} for s in steps)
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
        assert body.startswith("<think>\n") and "\n【① " in body and "</think>\n<answer>\n" in body and body.endswith("</answer>")
        assert standard.answer_json(body) == x["output"]
        split = standard.to_sft(x, "split")
        assert standard.answer_json(split["messages"][2]["content"]) == x["output"] and "【① " in split["messages"][2]["reasoning_content"]
        assert "<answer>" not in split["messages"][0]["content"]  # field / split 模式没有标签，提示词也不能要标签
        js = json.loads(standard.to_sft(x, "json")["messages"][2]["content"])
        assert set(js) == {"perception", "reasoning", "output"}
        s = json.dumps(think, ensure_ascii=False)
        assert '"quality"' not in s and '"meta"' not in s
        if x["task"] in standard.COT_TASKS:  # REC：协议模板的系统提示，input 原样（清洗后）
            assert think["messages"][0]["content"].startswith("你是景区票务组合推荐助手") and think["messages"][1]["content"].startswith("{")
            continue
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

    T, I = "senl_ctrip_772157863_v1", "senl_ctrip_684170023_v1"
    assert any("不在实体标签表" in s for s in broken(T, lambda y: y["output"]["entities"][1].update(subtype="门票")))
    assert any("不在实体标签表" in s for s in broken(T, lambda y: y["output"]["entities"][0].update(subtype="自然景点")))  # 景区地名没有子类
    assert any("不在评价维度表" in s for s in broken(T, lambda y: y["output"]["feedbacks"][0].update(dim3="门票价格")))
    assert any("逐字摘出" in s for s in broken(T, lambda y: y["output"]["feedbacks"][0].update(keyword="故事很精彩")))
    assert any("要是 entities 里" in s for s in broken(T, lambda y: y["output"]["feedbacks"][1].update(entity="博格达雪山")))
    assert any("重复" in s for s in broken(T, lambda y: y["output"]["feedbacks"][1].update(keyword="故事吸引人")))
    assert any("整体情感" in s for s in broken(T, lambda y: y["output"].update(sentiment=None)))
    assert any("剔除" in s for s in broken(T, lambda y: y["output"].update(discard="广告/竞品引流")))
    assert broken("senl_ctrip_804326447_v1", lambda y: y["output"].update(sentiment="正面")) == ["SEN 评价点全是负面，整体情感却是正面"]
    assert any(s.startswith("MM7") and "无图" in s for s in broken(I, lambda y: y["output"]["feedbacks"][2].update(image_support="无图")))
    assert any(s.startswith("MM7") for s in broken(T, lambda y: y["output"]["feedbacks"][0].update(image_support="佐证")))
    assert any("commenter_name" in s for s in broken(T, lambda y: y["reasoning"]["steps"][0]["evidence"].append(
        {"type": "raw", "ref": "commenter_name", "quote": "张三"})))  # 评论人不在 raw 里：引用就退回
    assert any("GE 评分应为 3" in s for s in broken("gel_ge_20260630_00373484_v1", lambda y: y["output"].update(score=2)))
    assert any("GE 评分应为 2" in s for s in broken("gel_ge_20260630_00373484_v1",
                                                 lambda y: y["output"]["fact_accuracy"]["errors"][0].update(severity="高")))
    assert broken("imgl_PFTSCE01001756_2565650886173364356_v1", lambda y: y["perception"][0]["region"].update(bbox=[110.5, 50, 945, 640]))
    assert broken("csl_cs_20260815_000231_v1", lambda y: y["output"]["intents"][0]["slots"].update(need_type="能不能进"))
    assert standard.ge_expected_score({"fact_accuracy": {"value": "正确", "errors": []}, "logic": {"value": "连贯"},
                                       "compliance": {"value": "违规"}}) == 1


def ge_out(sevs, logic="连贯", comp="合规", fact=None):
    return {"fact_accuracy": {"value": fact or ("错误" if sevs else "正确"), "errors": [{"severity": s} for s in sevs]},
            "logic": {"value": logic}, "compliance": {"value": comp}}


def test_ge_score_follows_t3():
    """T3 评分：5 无瑕疵 / 4 仅措辞 / 3 一处轻微错 / 2 多处事实错或一处严重错 / 1 系统崩塌或违规；多维取最低；无法判断不打分。"""
    f = standard.ge_expected_score
    assert f(ge_out([])) == 5 and f(ge_out(["低"])) == 4 and f(ge_out(["中"])) == 3 and f(ge_out([], logic="不连贯")) == 3
    assert f(ge_out(["高"])) == 2 and f(ge_out(["中", "中"])) == 2
    assert f(ge_out(["高", "中", "中"])) == 2  # 客户样例：朝代 + 结构 + 高度三处硬错 → 2 分
    assert f(ge_out(["中"] * 4)) == 1 and f(ge_out(["低"], comp="违规")) == 1
    assert f(ge_out(["中"], fact="无法判断")) is None and f(ge_out([], logic="无法判断")) is None
    y = copy.deepcopy(BY_ID["gel_ge_20260630_00373484_v1"])
    y["output"]["logic"]["value"] = "无法判断"
    assert any("score 应为 null" in s for s in standard.validate(y))
    y = copy.deepcopy(BY_ID["gel_ge_20260630_00373484_v1"])
    y["output"]["fact_accuracy"]["errors"][0]["correct"] = "知识库未收录该细节，不能当作事实讲"
    assert any("not_judged" in s for s in standard.validate(y))
    y = copy.deepcopy(BY_ID["gel_ge_20260630_00373484_v1"])
    y["output"]["comment"] = "面积讲错了。"
    assert any("三段" in s for s in standard.validate(y))


def test_cs_answer_without_basis_is_null():
    """T2 回复规则：没有依据就置空。只说「以公告为准」的回复要为 null，有实质内容的保留。"""
    clean = standard.cs_answer_clean
    assert clean("殿内是否开放参观请以景区当天公告和现场指引为准。") is None and clean("暂时无法确认，请咨询现场工作人员") is None
    assert clean("景区有停车场，共200个车位。") and clean("成人票120元；儿童优惠以官方公告为准") and clean(None) is None
    y = copy.deepcopy(BY_ID["csl_cs_20260815_000231_v1"])
    assert y["output"]["intents"][0]["answer"] is None and standard.validate(y) == []
    y["output"]["intents"][0]["answer"] = "请以景区当天公告为准"
    assert any("置空为 null" in s for s in standard.validate(y))


def test_img_boundary_and_result():
    """T1 边界：遮挡 >60% 只能无法判断并写明信息不足；串图 = 错配。"""
    y = copy.deepcopy(BY_ID["imgl_PFTSCE01001756_5360155062386798170_v1"])
    assert y["output"]["result_type"] == "unsure" and standard.validate(y) == []
    y["reasoning"]["summary"] = y["reasoning"]["summary"].replace("信息不足", "看不全")
    assert any("信息不足" in s for s in standard.validate(y))
    y = copy.deepcopy(BY_ID["imgl_PFTSCE01001756_2565650886173364356_v1"])
    y["output"]["boundary"] = "局部特写或遮挡"
    assert any("边界「局部特写或遮挡」" in s for s in standard.validate(y))
    y["output"]["boundary"] = "主体与候选不符"
    assert any("mismatch" in s for s in standard.validate(y))


def test_sen_opinion_rules():
    """T4 核心观点：重合率 >70% 退回、结尾不加句号；疑问句不出情感。"""
    sid = "senl_ctrip_684169702_v1"
    content = BY_ID[sid]["raw"]["content"]
    assert standard.copy_rate("演出敷衍且音响效果差", "这景区的演出太敷衍了，音响还差") <= 0.7  # 客户示例
    y = copy.deepcopy(BY_ID[sid])
    y["output"]["feedbacks"][0]["opinion"] = "检票员小姐姐超有耐心帮我们推车"
    y["output"]["feedbacks"][1]["opinion"] = y["output"]["feedbacks"][1]["opinion"] + "。"
    probs = standard.validate(y)
    assert "检票员小姐姐超有耐心" in content and any("重合" in s for s in probs) and any("句号" in s for s in probs)


def test_sen_table_row_and_writeback():
    """SEN：评论表一行 → raw（只留评论本身 20 个字段，JSON 列解析；文本已有的 AI 标注列：情感 / 分数单值、没值为 null，三个 *_tags 没值为 []）；comment_uk 不进 raw、按字段算出与表的生成列一致；output → AI 结果列。"""
    row = {"id": 7, "scenic_id": "PFTSCA01009835", "scenic_name": "天山天池", "channel": "ctrip", "work_id": "76471", "comment_level": "level_1",
           "comment_parent_id": "", "comment_id": "804326447", "commenter_id": "u", "commenter_name": "n", "image_list": None, "video_list": "\\N",
           "location": "陕西", "content": "一般，感觉不值155", "likes": 0, "sub_comment_count": 0, "root_comment_id": "804326447",
           "extra_content": '{"score": 4.0, "user_avatar": "https://x/a.jpg", "detail_url": "https://x/d"}', "publish_time": "2026-08-26 16:55:25",
           "sentiment_label": "负向", "sentiment_score": "-1", "dimension_tags": '[{"dim1": "游玩体验", "dim2": "性价比", "dim3": "门票价格", "sentiment": -1}]',
           "entity_tags": None, "keyword_tags": '["不值155"]', "label_review_flag": 4, "mark_word_tags": None, "source_box": "", "crawl_time": None}
    raw = standard.sen_raw(row)
    assert standard.record_id_of("SEN", raw) == "b1f723a11b51461980896647a31ddc84"  # 客户表里这一行的 comment_uk
    assert raw["video_list"] == [] and raw["image_list"] == [] and list(raw) == standard.SEN_RAW_COLS and len(raw) == 20 and standard.SEN_HIDDEN == []
    assert not {"id", "comment_uk", "commenter_id", "commenter_name", "extra_content", "crawl_time", "source_box", "mark_word_tags"} & set(raw)
    assert (raw["sentiment_label"], raw["sentiment_score"], raw["entity_tags"], raw["keyword_tags"]) == ("负向", -1, [], ["不值155"])  # 表里已有的标注；空值为 []
    empty = standard.sen_raw(dict(row, sentiment_label=None, sentiment_score=None, dimension_tags=None, entity_tags="", keyword_tags="\\N"))
    assert empty["sentiment_label"] is None and empty["sentiment_score"] is None  # 单值：没值为 null，不是 []
    assert all(empty[k] == [] for k in ("dimension_tags", "entity_tags", "keyword_tags"))
    bad = standard.sen_raw(dict(row, sentiment_label="[]", sentiment_score="[]"))
    assert bad["sentiment_label"] is None and bad["sentiment_score"] is None
    assert raw["dimension_tags"][0]["dim3"] == "门票价格"
    view = standard.model_view({"raw": raw, "raw_hidden": standard.SEN_HIDDEN})
    assert set(standard.SEN_TABLE_LABEL_COLS) <= set(view)  # 文本已有的 AI 标注给模型看（作为起点）
    x = BY_ID["senl_ctrip_804326447_v1"]
    assert standard.record_id_of("SEN", x["raw"]) == standard.record_id_of("SEN", raw) == x["meta"]["source_record_id"]
    c = standard.sen_table_check(x)  # 样例里表的旧标签与本次一致
    assert c["pass"] and "维度：一致 1/1" in c["note"] and "关键词：一致 1/1" in c["note"]
    y = copy.deepcopy(x)
    y["raw"].update(sentiment_label="正向", keyword_tags=["一般"])
    c = standard.sen_table_check(y)
    assert not c["pass"] and "表里「正向」≠本次「负向」" in c["note"] and "表里有本次没有「一般」" in c["note"] and "本次新增「不值155」" in c["note"]
    y["raw"].update({k: [] for k in standard.SEN_TABLE_LABEL_COLS})
    assert standard.sen_table_check(y) is None  # 表里没标过：不对比
    y = copy.deepcopy(x)
    y["reasoning"]["steps"][2]["evidence"].append({"type": "raw", "ref": "dimension_tags[0].dim3", "quote": "门票价格"})
    assert standard.validate(y) == []  # 推理可以引用已有标注（核对沿用 / 改动）
    y["reasoning"]["steps"][2]["evidence"][-1]["quote"] = "门票太贵"
    assert any("不是该处原文" in s for s in standard.validate(y))
    wb = standard.sen_writeback(x["output"])
    assert (wb["sentiment_label"], wb["sentiment_score"], wb["label_review_flag"]) == ("负向", -1, 4)
    assert json.loads(wb["dimension_tags"]) == [{"dim1": "游玩体验", "dim2": "性价比", "dim3": "门票价格", "sentiment": -1}]  # 与表里已有格式一致
    assert json.loads(wb["keyword_tags"]) == ["不值155"] and json.loads(wb["attribution_details"])[0]["word"] == "不值155"
    assert json.loads(wb["entity_tags"]) == [{"type": "票务类型", "value": "门票", "subtype": "门票"}]
    v = standard.sen_writeback(BY_ID["senl_ctrip_805192382_v1"]["output"], needs_review=True)
    assert v["label_review_flag"] == 6 and len(json.loads(v["dimension_tags"])) == 2  # 同维度去重
    assert {"type": "景区地名", "value": "天山天池"} in json.loads(v["entity_tags"])  # 景区地名不带 subtype
    d = standard.sen_writeback({"discard": "广告/竞品引流", "sentiment": None, "entities": [], "feedbacks": []})
    assert (d["sentiment_label"], d["sentiment_score"], d["dimension_tags"], d["keyword_tags"]) == ("无效", None, None, None)


def test_nar_char_limit():
    y = next(copy.deepcopy(x) for x in EXAMPLES if x["task"] == "NAR")
    y["output"]["char_limit"] = 100
    assert any("超过字数上限" in s for s in standard.validate(y))
    y["output"]["char_count"] = 1
    assert any("char_count" in s for s in standard.validate(y))


def test_pri_formula():
    """PRI：溢价向下取整、折扣向上取整 → 夹紧 → 限幅；距上次调价不足最小间隔上限减半；执行价缺失回落展示价。"""
    raw = copy.deepcopy(BY_ID["pril_demo_P101_2026-12-26_v1"]["raw"])
    assert standard.pri_expected(raw, "上调")[0] == 168
    raw["pricing_rules"].update(discount_coef=0.67)
    assert standard.pri_expected(raw, "下调")[0] == 81  # ceil(120 × 0.67 = 80.4) = 81
    raw["pricing_rules"].update(premium_coef=1.9, max_guaranteed_price=300)
    assert standard.pri_expected(raw, "上调")[0] == 180  # 228 → 限幅 floor(120 × 1.5)
    raw["pricing_rules"]["last_adjust_time"] = "2026-12-21 10:00:00"  # 距快照 14 小时 < 24 → 上限减半 0.25
    assert standard.pri_expected(raw, "上调")[0] == 150
    raw["pricing_rules"].update(cur_price=None, display_price=100)
    assert standard.pri_expected(raw, "上调")[0] == 125
    y = copy.deepcopy(BY_ID["pril_demo_P101_2026-12-26_v1"])
    y["output"].update(suggest_price=167, change_ratio=round(47 / 120, 4))
    assert any("计算口径应为 168" in s for s in standard.validate(y))


def test_rec_rules():
    """REC 按 CoT 协议 v1.2 校验：逐项覆盖、唯一推荐、一票否决、四维权重 × 系数、系数分档、次优不含否决项、话术红线。"""
    for sid in ("recl_5a97da24f924f00a642e32fb0b5e3c4e_v1", "recl_demo_V90010101_P102_v1"):
        assert standard.validate(BY_ID[sid]) == []

    def probs(f, sid="recl_demo_V90010101_P102_v1"):
        x = copy.deepcopy(BY_ID[sid])
        f(x, x["output"], x["reasoning"]["steps"])
        return " | ".join(standard.validate(x))
    assert "价格锚点与列表价不一致" in probs(lambda x, o, st: o["recommend"].update(price_anchor=120))
    assert "有且仅有 1 个「推」" in probs(lambda x, o, st: st[1]["items"][3].update(verdict="推"))
    assert "未逐项覆盖" in probs(lambda x, o, st: st[1]["items"].pop())
    assert "已购却未排除" in probs(lambda x, o, st: st[1]["items"][0].update(verdict="推"))
    assert "第 3 步未归入 P106" in probs(lambda x, o, st: st[2].update(content="重复消费：P101。客群不符：P103、P104、P105。"))
    assert "绝对化" in probs(lambda x, o, st: o.update(pitch=o["pitch"][:-1] + "，全网最低价，仅剩最后3张！"))
    assert "最后一句没有行动召唤" in probs(lambda x, o, st: o.update(pitch=o["pitch"] + "孩子一定会喜欢的。"))
    assert "「库存」系数应为 0.7" in probs(lambda x, o, st: (st[3]["calc"]["terms"][2].update(coef=1.0, value=15), st[3]["calc"].update(result=100),
                                                          o["recommend"].update(score=100)))
    assert "≠" in probs(lambda x, o, st: st[3]["calc"]["terms"][0].update(value=30))
    p = probs(lambda x, o, st: (st[3]["calc"].update(compare={"runner_up_id": "P103", "runner_up_score": 69, "gap": 26.5, "status": "正常"}),
                                o.update(runner_up={"product_id": "P103", "ticket_id": None, "score": 69, "gap": 26.5})))
    assert "次优只能在未被否决的产品里选" in p
    assert "话术暴露画像字段" in probs(lambda x, o, st: o.update(pitch="您是 V3 会员，" + o["pitch"]))
    # 协议的筛选路径也能回查：值对不上直接报
    assert "MM4" in probs(lambda x, o, st: st[1]["items"][0]["evidence"][0].update(quote="成人"), "recl_5a97da24f924f00a642e32fb0b5e3c4e_v1")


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


def test_pri_decision_tree():
    """PRI 决策树 T1~T5（工作台定稿）：自上而下命中即停；缺字段的分支跳过；rule_id 对不上、维持分支改价都退回。"""
    raw = copy.deepcopy(BY_ID["pril_demo_P101_2026-12-26_v1"]["raw"])
    assert standard.pri_branch(raw)[:2] == ("T2", "上调")
    raw["current_day_booking_count"] = 5200
    assert standard.pri_branch(raw)[:2] == ("T1", "上调")
    raw["current_day_booking_count"] = 4800
    raw["region_feature"]["tmp_info"] = "中雨"  # 户外遇恶劣天气不涨价 → 落到 T3 维持
    assert standard.pri_branch(raw)[:2] == ("T3", "维持")
    raw["supply"]["max_capacity"] = None
    assert "跳过" in standard.pri_branch(raw)[2][0]
    t4 = BY_ID["pril_demo_T4_2026-11-20_v1"]
    assert standard.pri_branch(t4["raw"])[:2] == ("T4", "下调") and standard.validate(t4) == []
    raw = copy.deepcopy(t4["raw"])
    raw["booking_data"]["last_3_day_count"] = 60  # 需求在回升 → 不清库存
    assert standard.pri_branch(raw)[:2] == ("T5", "维持")
    x = copy.deepcopy(BY_ID["pril_demo_P101_2026-12-26_v1"])
    x["output"]["rule_id"] = "T3"
    assert any("决策树应命中 T2" in p for p in standard.validate(x))


def test_pri_window_and_interval():
    """限价 ∩ 限幅：区间为空停标；间隔不足上限减半，C3 按减半后的上限判。"""
    t4 = BY_ID["pril_demo_T4_2026-11-20_v1"]
    assert standard.pri_window(t4["raw"], 120)[:3] == (90, 150, 0.25)
    assert standard.pri_expected(t4["raw"], "下调")[0] == 90  # ceil(84) 被减半后的限幅下限抬到 90
    raw = copy.deepcopy(t4["raw"])
    raw["pricing_rules"].update(cur_price=300, max_guaranteed_price=200)  # 限幅 [225, 375] 与限价 [80, 200] 不相交
    exp, calc = standard.pri_expected(raw, "下调")
    assert exp is None and calc[-1].startswith("冲突")
    y = copy.deepcopy(t4)
    y["output"].update(suggest_price=84, change_ratio=-0.3)
    probs = " | ".join(standard.validate(y))
    assert "超过限幅 25%" in probs and "计算口径应为 90" in probs


def test_pri_reason_and_no_lookahead():
    """PRI：理由要引用具体数字；客流预测时间晚于快照时点 = 数据穿越。"""
    x = copy.deepcopy(BY_ID["pril_demo_P101_2026-12-26_v1"])
    x["output"]["reason"] = "感觉偏低，建议上调"
    x["raw"]["forecast"]["predict_time"] = "2026-12-27 02:00:00"
    probs = " | ".join(standard.validate(x))
    assert "理由要引用具体数字" in probs and "数据穿越" in probs


def test_train_formats():
    """ShareGPT / Alpaca：内容与 ms-swift 一致，只换外层字段；<image> 占位数 = images 数。"""
    for x in BY_ID.values():
        sw, sg, al = standard.to_swift(x, "think"), standard.to_sharegpt(x), standard.to_alpaca(x)
        msgs = [m for m in sw["messages"] if m["role"] != "system"]
        assert [(c["from"], c["value"]) for c in sg["conversations"]] == [("human" if m["role"] == "user" else "gpt", m["content"]) for m in msgs]
        assert sg.get("images", []) == sw.get("images", []) and sg["conversations"][0]["value"].count("<image>") == len(sg.get("images", []))
        assert (al["instruction"], al["output"], al["input"]) == (msgs[0]["content"], msgs[-1]["content"], "")
        assert standard.to_train(x, "sharegpt") == sg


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


def test_pri_client_names_mapped_to_field_manual():
    """客户导出的 channel_price / prev_change_date → 字段手册（对接版）名；必填缺的补 null；手写成客户名 validate 退回并提示。"""
    x = copy.deepcopy(BY_ID["pril_dp_2026-10-05_433572_5027984_v1"])
    raw = copy.deepcopy(x["raw"])
    raw.pop("supply", None)
    raw["region_feature"].pop("holiday_name")
    raw["channel_price"] = [{"channel_name": "美团", "channel_price": "31.43"}, {"channel_name": "天时同城", "channel_price": "32.5"}]
    raw["pricing_rules"]["prev_change_date"] = "2026-05-04"
    got, notes = standard.pri_raw(raw)
    assert got["supply"]["channel_prices"] == {"美团": 31.43, "天时同城": 32.5} and "channel_price" not in got
    assert got["pricing_rules"]["last_adjust_time"] == "2026-05-04" and "prev_change_date" not in got["pricing_rules"]
    assert got["region_feature"]["holiday_name"] is None and any("holiday_name" in n for n in notes)
    x["raw"] = raw
    assert any("channel_price → supply.channel_prices" in p for p in standard.validate(x))


def test_pri_stop_rules():
    """停标上报：原因写成不通过的检查；缺的系数 / 间隔等口径列进 missing；第 5 步标题写停标；今日实时缺失不拿预测客流顶；第 3 步逐支写到命中。"""
    y = copy.deepcopy(BY_ID["pril_dp_2026-10-05_433572_5027984_v1"])
    for c in y["output"]["checks"]:
        c["pass"] = True
    y["output"]["missing"] = ["当前执行价为 0"]
    y["reasoning"]["steps"][4]["title"] = "合规自检 C1~C4，给出建议"
    y["reasoning"]["steps"][1]["content"] = "已售 = 昨日累计 10 + 今日实时 0 = 10"
    y["reasoning"]["steps"][2]["content"] = "T1：缺承载 → 跳过。T2：不命中。"
    probs = " | ".join(standard.validate(y))
    for frag in ("pass = false", "缺 上次调价、保底、系数、间隔", "第 5 步标题写「停标上报」", "today_count", "缺 T3"):
        assert frag in probs, frag
    z = copy.deepcopy(BY_ID["pril_demo_T4_2026-11-20_v1"])  # T5 维持但当前价不是整数 → 提示停标
    z["raw"]["booking_data"]["last_3_day_count"] = 60
    z["raw"]["pricing_rules"]["cur_price"] = 99.5
    z["output"].update(rule_id="T5", action="维持", current_price=99.5, suggest_price=100, change_ratio=0.005)
    assert any("维持不了 → 停标上报" in p for p in standard.validate(z))


def test_pri_stop_price_missing_not_zero():
    """停标：raw 的 cur_price / max_guaranteed_price 为 null 时，missing 要列执行价、最高限价；不能写成 0。"""
    y = copy.deepcopy(BY_ID["pril_dp_2026-10-05_433572_5027984_v1"])
    y["raw"]["pricing_rules"].update(cur_price=None, max_guaranteed_price=None)
    y["output"]["current_price"] = None
    y["output"]["missing"] = ["当前执行价（cur_price = 0.0 / 缺失）", "最低保底价", "溢价系数 / 折扣系数", "最小调价间隔与上次调价时间"]
    probs = " | ".join(standard.validate(y))
    assert "缺 最高限价" in probs and "不是 0" in probs
    y["output"]["missing"] = ["当前执行价 cur_price（null）", "max_guaranteed_price（null）", "最低保底价", "溢价系数 / 折扣系数", "最小调价间隔与上次调价时间"]
    assert any("不是 0" in p for p in standard.validate(y))  # checks 里还照抄样例写着 cur_price = 0.0
    for c in y["output"]["checks"]:
        c["value"] = c["value"].replace("0.0", "null")
    assert not [p for p in standard.validate(y) if "missing" in p or "不是 0" in p]
