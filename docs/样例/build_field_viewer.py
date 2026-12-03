"""生成「多模态思维链字段手册」HTML：结构总览 + 样例浏览（数据结构树 + 字段解释 + 感知定位 + 推理 + 微调样本）+ 字段字典。

    python docs/样例/build_field_viewer.py      →  docs/样例/字段手册.html（单文件，图片内嵌，离线可开）

字段解释 = Schema 里的 description + 下面 DOC 里按原始数据字典 / 标注规则补的说明；类型、枚举、必填从 Schema 读。
样例改了（build_standard_samples.py）之后重跑这个脚本即可。
"""
import base64
import copy
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from workbench.services.labeling import standard as S  # noqa: E402

SAMPLES = json.loads((HERE / "标准JSON_五个数据集.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((ROOT / "docs" / "schema" / "ai_label.schema.json").read_text(encoding="utf-8"))
DEFS = SCHEMA["$defs"]
OUT = HERE / "字段手册.html"
IMAGES = {  # 样例用到的两张真实点评图 → 内嵌缩略图（页面不依赖外网）
    "https://dimg04.c-ctrip.com/images/1mh6c12000h7w8zjk3C96_W_640_10000.jpg?proc=autoorient": HERE / "img" / "qiniandian.jpg",
    "https://dimg04.c-ctrip.com/images/0EQ0d12000e4zfo527B1A_W_640_10000.jpg?proc=autoorient": HERE / "img" / "bajiaoting.jpg",
}
TITLES = {  # 样例的短标题 + 看点（与《标注输出标准》样例清单一致）
    "imgl_PFTSCE01001756_2565650886173364356_v1": ("IMG · 选中天坛公园", "9 条带 bbox 的感知，逐个排除 2 个干扰项，选中天坛公园"),
    "imgl_PFTSCE01001756_5360155062386798170_v1": ("IMG · 局部特写 → 照样选中来源", "引导标注：只拍到井亭局部 + 逆光，用井口、彩画、红墙绿瓦作依据选中天坛公园，boundary 记局部特写"),
    "csl_cs_20260701_3056388360_v1": ("CS · 卡片与文字报价", "客服门票卡片与文字报价互证；卡片没写优惠条件，就不补数字"),
    "csl_cs_20260815_000231_v1": ("CS · 照片 + 语音指代", "「这个大殿」靠第 3 轮照片消解指代，语音诉求用字符区间定位"),
    "gel_ge_20260630_00373484_v1": ("GE · 讲解录音评价", "转写逐句定位 9 个事实点，面积偏差超 ±2% 记高级、评 2 分"),
    "senl_772157863_v1": ("SEN · 纯文字评论", "无配图，image_support 全为「无图」；按通用实体标签表归类"),
    "senl_684170023_v1": ("SEN · 图文评论", "「台阶上全是人」与图中人群区域互证；检票在图里无对应，记「无关」"),
    "narl_nar_20260630_05058812_v1": ("NAR · 亲子画像讲解", "纯文本任务，感知层为空，证据全是 raw 路径"),
}

# ---------------------------------------------------------------- 字段说明（补 Schema 没写的；键 = 通用路径，数组元素用 []）
COMMON = {
    "schema": "标准版本号，固定 ai-label/2.0",
    "sample_id": "样本 ID：<数据集前缀>_<raw 主键>_v<版本>，与库里主键一致",
    "task": "数据集代码：IMG 景点图像识别 / CS 智能客服对话 / GE 讲解内容评价 / SEN 游客反馈情感分析 / NAR 个性化讲解",
    "task_name": "数据集中文名，与 task 一一对应",
    "raw_hidden[]": "一个隐藏的 raw 顶层字段名",
    "media": "媒体索引：raw 里每个图片 / 音频 / 卡片记一条，只记「是什么、在 raw 哪个字段」，不搬运内容；纯文本样本为空数组",
    "media[]": "一个媒体",
    "media[].type": "媒体类型：image 图片 / video 视频 / audio 音频（含语音消息）/ card 卡片",
    "media[].height": "图片高（像素）",
    "media[].duration_sec": "音频 / 视频时长（秒）",
    "perception": "感知层：先看再想。逐个媒体写客观观察，每条都带定位（图片 bbox / 文本字符区间）；纯文本样本为空数组",
    "perception[]": "一条感知：某个媒体上的一处客观观察",
    "perception[].id": "感知编号 p1、p2…，推理证据里用它引用",
    "perception[].region": "定位：bbox / char / time / whole 至少写一种",
    "reasoning": "推理层：五步固定顺序「观察 → 提取 → 对照 → 排除 → 结论」，五个数据集同一形状",
    "reasoning.steps": "5 步，顺序与阶段名固定",
    "reasoning.steps[]": "一步推理",
    "reasoning.steps[].no": "步序 1~5",
    "reasoning.steps[].stage": "阶段：观察 / 提取 / 对照 / 排除 / 结论",
    "reasoning.steps[].title": "这一步具体做什么（各数据集自己的说法）",
    "reasoning.steps[].content": "这一步的推理内容；有媒体的样本，第 1、2 步必须引用感知（MM5）",
    "reasoning.steps[].evidence": "这一步的依据；每条都能回查（MM4）",
    "reasoning.steps[].evidence[]": "一条依据",
    "quality": "质检：规则检查 + 多模态规则 MM1~MM7 的结果；不进微调样本",
    "quality.needs_review": "true = 转人工复核，不进微调导出",
    "quality.checks": "逐条检查结果",
    "quality.checks[]": "一条检查",
    "quality.checks[].rule": "规则名",
    "quality.checks[].pass": "是否通过",
    "quality.checks[].note": "备注 / 不通过的原因",
    "quality.flags": "需要人工注意的标记（如 与来源不一致）",
    "quality.flags[]": "一个标记",
    "meta": "管理信息：来源、模型、版本、水印；不进微调样本",
    "meta.dataset": "数据集（标注表前缀）",
    "meta.model": "产出这条标注的模型",
    "meta.prompt_version": "提示词版本",
    "meta.labeled_at": "标注时间",
    "meta.confidence": "模型给出的置信度 0~1",
    "meta.watermark": "数据水印：追溯到批次与运行",
    "meta.watermark.dataset": "水印里的数据集名",
    "meta.watermark.key": "水印键（raw 主键 | 版本）",
    "meta.watermark.run_id": "运行批次 ID",
    "meta.difficulty": "难度：易 / 中 / 难",
    "meta.tags[]": "一个难例 / 边界标签",
    "modalities[]": "一个模态",
    "perception[].region.bbox[]": "坐标值（0~1000 整数），顺序 x1, y1, x2, y2",
    "perception[].region.char[]": "字符位置，顺序 start, end（end 不含）",
    "perception[].region.time[]": "秒，顺序 开始, 结束",
}
RAW = {
    "IMG": {
        "raw.record_id": "记录 ID（交付表主键）", "raw.poi_id": "POI ID", "raw.poi_name": "POI 名称",
        "raw.scenic_id": "景区 ID（客户景区编码）", "raw.scenic_name": "来源景区名称 —— 就是答案，所以放进 raw_hidden 不给模型看",
        "raw.image_url": "点评图片链接（W_640 版）→ media img1", "raw.lon": "景区经度（客户景区表）", "raw.lat": "景区纬度（客户景区表）",
        "raw.province": "省", "raw.city": "市", "raw.district": "区 / 县", "raw.total_count": "该 POI 图片总数",
        "raw.review_id": "点评 ID", "raw.image_id": "图片 ID（由图片文件名算出）", "raw.width": "原图宽（像素）", "raw.height": "原图高（像素）",
        "raw.collect_time": "采集时间", "raw.data_source": "数据来源：OTA-图片爬取 / 官方素材库 / UGC-点评 / 社交平台",
        "raw.is_modified": "是否人工修改过：0 否 / 1 是",
        "prelabel.candidates": "3 个候选景区（1 个来源 + 2 个干扰项，顺序随机）；谁是来源不写在这里，模型盲选",
        "prelabel.candidates[]": "一个候选景区", "prelabel.candidates[].no": "候选编号 A / B / C", "prelabel.candidates[].scenic_id": "候选景区 ID",
        "prelabel.candidates[].name": "候选景区名称", "prelabel.candidates[].region": "所在地区", "prelabel.candidates[].main_type": "景区主类型",
        "prelabel.candidates[].sub_type": "景区子类型",
        "output.result_type": "结果类型：match 选中 / unsure 无法判断 / mismatch 错配 / invalid 无效",
        "output.candidate_no": "选中的候选编号；没选中为 null", "output.candidates": "对 3 个候选逐个下判定",
        "output.candidates[]": "一个候选的判定", "output.candidates[].no": "候选编号", "output.candidates[].decision": "判定：选中 / 排除 / 无法区分 / 不符",
        "output.candidates[].reason": "理由：引用图中可验证特征", "output.boundary": "边界情况；正常为「无」",
    },
    "CS": {
        "raw.session_id": "会话 ID：cs_{日期}_{序号}", "raw.channel": "渠道：小程序-在线客服 / APP-在线客服 / 公众号 / 官网H5 / 抖音私信",
        "raw.visitor_id": "游客 ID（V + 8 位）", "raw.scenic_id": "会话所属景区 ID", "raw.scenic_name": "会话所属景区名称",
        "raw.start_time": "会话开始时间", "raw.related_order_id": "关联订单号（DD + 14 位），没有为 null",
        "raw.turns": "对话轮次，按 turn 升序；图片 / 语音 / 卡片也是其中一轮", "raw.turns[]": "一轮消息",
        "raw.turns[].turn": "轮次，从 1 开始", "raw.turns[].role": "发送方：user 游客 / agent 客服",
        "raw.turns[].msg_type": "消息类型：text 文字 / image 图片 / voice 语音 / card 卡片",
        "raw.turns[].ts": "发送时间 HH:mm:ss", "raw.turns[].agent_id": "客服 ID：ROBOT 机器人 / A#### 人工（只有 agent 轮有）",
        "raw.session_duration_sec": "会话时长（秒）",
        "output.intents": "诉求意图，最多 3 个，按原文顺序编号", "output.intents[]": "一个意图（对应标注界面一行）",
        "output.intents[].no": "意图编号 1~3", "output.intents[].intent": "意图族：政策 / 状态 / 收费 / 导览 / 办理 / 未覆盖",
        "output.intents[].slots.ticket_type[]": "一个票种", "output.no_business_intent": "整段没有业务诉求（纯寒暄 / 情绪 / 催单）",
        "output.over_limit": "诉求超过 3 个、其余丢弃时为 true",
    },
    "GE": {
        "raw.eval_task_id": "评价任务 ID", "raw.poi": "讲解对应的景点", "raw.poi.poi_id": "POI ID", "raw.poi.poi_name": "景点名称",
        "raw.poi.scenic_id": "景区 ID", "raw.poi.province": "省", "raw.poi.city": "市", "raw.poi.district": "区 / 县",
        "raw.kb_entry": "景点知识库条目 —— 评价事实对错的唯一依据", "raw.kb_entry.kb_id": "知识库条目 ID",
        "raw.kb_entry.kb_version": "知识库版本（日期），要早于讲解采集日", "raw.kb_entry.source": "知识来源",
        "raw.kb_entry.facts": "知识点列表（属性 + 值）", "raw.kb_entry.facts[]": "一个知识点", "raw.kb_entry.facts[].attr": "属性名，如 面积 / 主要景点",
        "raw.kb_entry.facts[].value": "属性值；判错只对照这里", "raw.kb_entry.coverage": "知识库覆盖的主题", "raw.kb_entry.coverage[]": "一个主题",
        "raw.kb_entry.gaps": "知识库缺口：库里没有的主题，讲到时不下结论", "raw.kb_entry.gaps[]": "一个缺口主题",
        "raw.guide_clip": "讲解片段（录音）", "raw.guide_clip.clip_id": "片段 ID",
        "raw.guide_clip.source": "讲解来源：录音笔 / 音频导览 / 短视频字幕 / 直播切片", "raw.guide_clip.guide_id": "讲解员 ID",
        "raw.guide_clip.duration_sec": "时长（秒）", "raw.guide_clip.asr_confidence": "转写置信度 0~1；低于 0.7 拒答",
        "raw.guide_clip.media_url": "录音链接 → media aud1（交付数据为空）",
        "raw.guide_clip.asr_text": "录音转写全文 —— 感知按字符区间在这里定位", "raw.guide_clip.collect_time": "采集时间",
        "output.fact_accuracy": "事实准确性", "output.fact_accuracy.value": "结论：正确 / 错误 / 无法判断",
        "output.fact_accuracy.errors": "判错的点", "output.fact_accuracy.errors[]": "一处错误",
        "output.fact_accuracy.errors[].point": "错在哪（知识点）", "output.fact_accuracy.errors[].said": "讲解原话",
        "output.fact_accuracy.errors[].correct": "知识库里的正确说法", "output.fact_accuracy.asr_restored": "先还原的 ASR 同音错字（原→正）",
        "output.fact_accuracy.not_judged": "知识库未收录、不下结论的说法", "output.fact_accuracy.not_judged[]": "一条不判的说法",
        "output.logic": "逻辑连贯性", "output.logic.value": "结论：连贯 / 不连贯 / 无法判断", "output.logic.conflicts": "前后矛盾、时间线倒置的地方",
        "output.compliance": "服务合规性", "output.compliance.value": "结论：合规 / 有风险 / 违规 / 无法判断",
        "output.compliance.violations": "推销、绝对化、低俗、缺安全提示等问题", "output.comment": "评语，固定三段：①事实 ②逻辑 ③合规",
        "output.refused": "拒答（转写质量太差等）时为 true",
    },
    "SEN": {
        "raw.review_id": "评论 ID", "raw.poi_id": "POI ID", "raw.poi_name": "景点名称", "raw.user_id": "用户 ID", "raw.user_level": "用户等级 V1~V5",
        "raw.rating": "评分 1~5 —— 只作参考，不作情感依据", "raw.publish_time": "发布时间", "raw.content": "评论正文 —— 情感以它为准",
        "raw.content_len": "正文字数", "raw.images": "评论配图链接数组 → media img1、img2…；没有配图为空", "raw.images[]": "一张配图链接",
        "raw.useful_count": "有用数", "raw.source": "来源：OTA评论 / 小程序点评 / 公众号留言 / 抖音评论",
        "raw.travel_type": "出游类型：亲子游 / 情侣 / 朋友结伴 / 独自旅行 / 银发游 / 商务出行", "raw.reply": "官方回复", "raw.is_deleted": "是否已删除 0 / 1",
        "output.discard": "废弃原因；能标注时为「正常标注」", "output.feedbacks": "情感反馈，最多 5 条：一个实体的一个评价点一条",
        "output.feedbacks[]": "一条情感反馈", "output.feedbacks[].polarity": "极性：正面 / 中性 / 负面（不设混合）",
        "output.feedbacks[].opinion": "核心观点：对象 + 评价点，10~30 字",
    },
    "NAR": {
        "raw.request_id": "讲解请求 ID", "raw.scene": "请求场景", "raw.request_time": "请求时间", "raw.poi": "讲解对象（景区 + 子景点）",
        "raw.poi.poi_id": "POI ID", "raw.poi.poi_name": "景区名称", "raw.poi.scenic_id": "景区 ID", "raw.poi.sub_poi_id": "子景点 ID",
        "raw.poi.sub_poi_name": "子景点名称（讲解对象）", "raw.poi.province": "省", "raw.poi.city": "市", "raw.poi.district": "区 / 县",
        "raw.sub_poi_knowledge": "子景点知识 —— 讲解内容只能来自这里", "raw.sub_poi_knowledge.kb_id": "知识库条目 ID",
        "raw.sub_poi_knowledge.kb_version": "知识库版本", "raw.sub_poi_knowledge.facts": "知识点列表（属性 + 值）",
        "raw.sub_poi_knowledge.facts[]": "一个知识点", "raw.sub_poi_knowledge.facts[].attr": "属性名", "raw.sub_poi_knowledge.facts[].value": "属性值",
        "raw.sub_poi_knowledge.taboos": "讲解禁忌", "raw.sub_poi_knowledge.taboos[]": "一条禁忌",
        "raw.sub_poi_knowledge.visit_rules": "游览须知", "raw.sub_poi_knowledge.visit_rules[]": "一条须知",
        "raw.visitor_profile": "游客画像 —— 中文 key 是客户数据字典原样定义的，不翻译", "raw.visitor_profile.visitor_id": "游客 ID",
        **{f"raw.visitor_profile.{k}": v for k, v in {
            "性别": "性别", "年龄": "年龄（岁）", "年龄段": "年龄段，如 36-45", "客源省份": "客源省份", "客源城市": "客源城市", "客源城市等级": "客源城市等级（一线 / 新一线 …）",
            "出游客群编码": "出游客群编码（与出游客群名称对应）", "同行结构描述": "同行结构，如 父母带1个孩子", "同行成人数": "同行成人人数", "同行长者数": "同行长者人数",
            "收入水平": "收入水平", "价格敏感度": "价格敏感度", "会员等级": "会员等级", "首选购票渠道": "首选购票渠道", "提前预订习惯": "提前预订习惯",
            "年出游次数": "年出游次数", "客户价值分层": "客户价值分层", "最近到访日期": "最近到访日期"}.items()},
        "raw.visitor_profile.出游客群名称": "出游客群 —— 定讲解风格时优先看它", "raw.visitor_profile.同行儿童数": "同行儿童人数",
        "raw.visitor_profile.儿童年龄": "儿童年龄（岁）", "raw.visitor_profile.偏好景区类别Top3": "偏好的景区类别（前 3）",
        "raw.visitor_profile.兴趣标签": "兴趣标签", "raw.visitor_profile.兴趣标签[]": "一个兴趣标签", "raw.visitor_profile.偏好景区类别Top3[]": "一个类别",
        "raw.task_params": "讲解任务参数 —— 中文 key 是客户数据字典原样定义的", "raw.task_params.字数上限": "讲解正文字数上限 → output.char_limit",
        "raw.task_params.讲解风格": "指定风格；null = 由画像推出", "raw.task_params.输出语言": "输出语言",
        "raw.task_params.禁止事项": "禁止事项", "raw.task_params.禁止事项[]": "一条禁止事项", "raw.task_params.当前所处位置": "游客当前位置",
        "output.style": "讲解风格", "output.style_basis": "风格依据（画像里的哪条、按什么优先级）", "output.used_facts": "讲解里用到的知识点（attr）",
        "output.used_facts[]": "一个知识点属性名", "output.dropped_facts": "舍弃的知识点及原因", "output.dropped_facts[]": "一个舍弃的知识点",
        "output.dropped_facts[].attr": "知识点属性名", "output.dropped_facts[].why": "舍弃原因", "output.text": "讲解正文",
        "output.char_count": "正文字数", "output.char_limit": "字数上限（= task_params.字数上限）",
    },
}
LAYER = {"schema": "head", "sample_id": "head", "task": "head", "task_name": "head", "modalities": "head",
         "raw": "in", "raw_hidden": "in", "prelabel": "in", "media": "in",
         "perception": "out", "reasoning": "out", "output": "out", "quality": "adm", "meta": "adm"}


# ---------------------------------------------------------------- Schema → 每个数据集的字段表
def _resolve(n):
    while "$ref" in n:
        n = {**DEFS[n["$ref"].split("/")[-1]], **{k: v for k, v in n.items() if k != "$ref"}}
    if "allOf" in n:
        m = {k: v for k, v in n.items() if k != "allOf"}
        for a in n["allOf"]:
            a = _resolve(a)
            m.setdefault("properties", {}).update(a.get("properties", {}))
            m.setdefault("required", [])
            m["required"] = list(dict.fromkeys(m["required"] + a.get("required", [])))
        n = m
    return n


def _typ(t):
    if isinstance(t, list):
        return " | ".join(t)
    return t


def _cons(n):
    c = []
    for k, f in (("minItems", "≥{} 项"), ("maxItems", "≤{} 项"), ("minLength", "≥{} 字"), ("maxLength", "≤{} 字"), ("minimum", "≥{}"), ("maximum", "≤{}")):
        if k in n:
            c.append(f.format(n[k]))
    if "pattern" in n:
        c.append(f"格式 {n['pattern']}")
    return "，".join(c)


def collect(task):
    root = copy.deepcopy(SCHEMA)
    then = next(a["then"] for a in SCHEMA["allOf"] if a["if"]["properties"]["task"]["const"] == task)
    for k, v in then["properties"].items():
        if "$ref" in v:
            d = DEFS[v["$ref"].split("/")[-1]]
            root["properties"][k] = {**d, "description": root["properties"][k].get("description", "") + "。本数据集：" + d.get("description", "")}
    out = {}

    def walk(n, path, req):
        n = _resolve(n)
        info = {}
        if "enum" in n:
            info["t"], info["e"] = "枚举", n["enum"]
        elif "const" in n:
            info["t"], info["e"] = "常量", [n["const"]]
        elif n.get("type"):
            info["t"] = _typ(n["type"])
        if n.get("description"):
            info["d"] = n["description"]
        if req:
            info["r"] = 1
        c = _cons(n)
        if isinstance(n.get("items"), dict) and not _resolve(n["items"]).get("properties"):
            c = "，".join(filter(None, [c, _cons(_resolve(n["items"]))]))
        if c:
            info["c"] = c
        if path:
            out[path] = info
        reqs = set(n.get("required", []))
        for k, v in (n.get("properties") or {}).items():
            walk(v, f"{path}.{k}" if path else k, k in reqs)
        if isinstance(n.get("items"), dict):
            it = _resolve(n["items"])
            if "enum" in it and not it.get("properties"):  # 枚举数组：值域挂在数组本身
                out[path]["e"] = it["enum"]
            else:
                walk(n["items"], path + "[]", False)
        if "prefixItems" in n:
            walk({"$ref": "#/$defs/step"}, path + "[]", False)

    walk(root, "", False)
    for k, v in {**COMMON, **RAW[task]}.items():  # Schema 自带的说明优先，手写的只补空缺
        out.setdefault(k, {})
        out[k].setdefault("d", v)
    return out


def generic(path):
    return re.sub(r"\[\d+\]", "[]", path)


def sample_paths(x):
    out = set()

    def walk(o, p):
        out.add(p)
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{p}.{k}" if p else k)
        elif isinstance(o, list):
            for v in o:
                walk(v, p + "[]")

    walk(x, "")
    out.discard("")
    return out


def build():
    fields = {t: collect(t) for t in S.TASK_NAME}
    missing = sorted({(x["task"], p) for x in SAMPLES for p in sample_paths(x) if not fields[x["task"]].get(p, {}).get("d")})
    if missing:
        print("以下字段没有说明：")
        for t, p in missing:
            print(" ", t, p)
    rows, seen = [], set()
    for t, fs in fields.items():
        for p, f in fs.items():
            head = p.split(".")[0].split("[")[0]
            scope = t if head in ("raw", "prelabel", "output") and p not in ("raw", "prelabel", "output") else "通用"
            if (scope, p) in seen:
                continue
            seen.add((scope, p))
            rows.append({"s": scope, "p": p, **f})
    sft = {x["sample_id"]: {"think": S.to_sft(x, "think"), "split": S.to_sft(x, "split")} for x in SAMPLES}
    images = {u: "data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode() for u, f in IMAGES.items()}
    data = {"samples": SAMPLES, "titles": TITLES, "fields": fields, "dict": rows, "sft": sft, "images": images, "layer": LAYER,
            "sen_codes": S.SEN_CODES, "mm": S.MM_RULES, "task_name": S.TASK_NAME}
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.replace("/*__DATA__*/", js)
    OUT.write_text(html, encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}  {OUT.stat().st_size / 1024:.0f} KB · {len(SAMPLES)} 条样例 · 字段字典 {len(rows)} 行")


TEMPLATE = (HERE / "field_viewer.template.html").read_text(encoding="utf-8")

if __name__ == "__main__":
    build()
