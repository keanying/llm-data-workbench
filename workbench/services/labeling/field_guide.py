"""多模态思维链字段手册：七个数据集的标准 JSON 样例 + 每个字段的解释 + 字段之间的引用连线（给工作台「字段手册」页用）。

    build() → {tasks, samples, fields, links, ...}

字段解释 = Schema 的 description（类型、枚举、必填、约束也从 Schema 读）+ 下面 COMMON / RAW 按原始数据字典、标注规则补的说明。
连线 = 一条样本里「谁引用谁」：媒体索引 → raw 字段、感知 → 媒体、字符区间 → 原文、推理证据 → 感知 / raw / 知识 / 候选、
输出 → 输入、隐藏字段 → raw、meta.source_record_id → raw 主键。路径都是具体路径（raw.images[0]），前端按行定位画线。
样例来自 docs/样例/标准JSON_七个数据集.json（python docs/样例/build_standard_samples.py 生成并逐条校验）。
"""
import copy
import functools
import json
import re

from workbench.config import ROOT
from workbench.services.labeling import standard as S

SAMPLES_FILE = ROOT / "docs" / "样例" / "标准JSON_七个数据集.json"
IMG_DIR = ROOT / "docs" / "样例" / "img"
IMAGES = {  # 样例用到的真实点评图 → 本地文件（页面不依赖外网）
    "https://dimg04.c-ctrip.com/images/1mh6c12000h7w8zjk3C96_W_640_10000.jpg?proc=autoorient": "qiniandian.jpg",
    "https://dimg04.c-ctrip.com/images/0EQ0d12000e4zfo527B1A_W_640_10000.jpg?proc=autoorient": "bajiaoting.jpg",
}
TASK_ORDER = ["IMG", "CS", "GE", "NAR", "SEN", "REC", "PRI"]
TITLES = {  # 样例短标题 + 看点
    "imgl_PFTSCE01001756_2565650886173364356_v1": ("选中天坛公园", "9 条带 bbox 的感知，逐个排除 2 个干扰项，选中来源景区"),
    "imgl_PFTSCE01001756_5360155062386798170_v1": ("局部特写 → 无法判断", "只拍到附属井亭局部 + 逆光，遮挡超过六成，按 T1 边界标无法判断、写明信息不足，不硬给答案"),
    "csl_cs_20260701_3056388360_v1": ("卡片与文字报价", "客服门票卡片与文字报价互证；卡片没写优惠条件，就不补数字"),
    "csl_cs_20260815_000231_v1": ("照片 + 语音指代", "「这个大殿」靠第 3 轮照片消解指代，语音诉求用字符区间定位；客服没给确切答复的回复置空"),
    "gel_ge_20260630_00373484_v1": ("讲解录音评价", "转写逐句定位事实点，面积偏差超 ±2% 记中级、一处轻微错评 3 分；知识库未收录的说法不判错"),
    "narl_nar_20260630_05058812_v1": ("亲子画像讲解", "纯文本任务，感知层为空，证据全是 raw / 知识库路径"),
    "senl_ctrip_684169641_v1": ("一评三维（配图失效）", "产品示例同一条：演出、门票负面，厕所正面；配图 404 也要写一条感知"),
    "senl_ctrip_684169702_v1": ("5 分但有差评", "情感以文字为准，评分只作参考；商家回复不参与标注；带娃只进实体不出评价点"),
    "senl_ctrip_684169815_v1": ("中性陈述 + 疑似串景区", "游览时长记中性；故宫没有索道，照原文标注并转人工复核（写回 flag 6）"),
    "senl_ctrip_772157863_v1": ("纯文字评论", "无配图，image_support 全为「无图」；同一观光车的接驳和安全分属两个维度"),
    "senl_ctrip_684170023_v1": ("图文评论", "「台阶上全是人」与图中人群区域互证；检票在图里无对应，记「无关」"),
    "senl_ctrip_805192382_v1": ("客户表真实行 · 一评两景", "天池、博格达雪山归景区地名；索道只出现不评价，只进实体；台阶路多记内部步行负面"),
    "senl_ctrip_804326447_v1": ("客户表真实行 · 短评", "9 个字也有对象和评价点，不算纯情绪；评分 4 分但文字负面"),
    "recl_5a97da24f924f00a642e32fb0b5e3c4e_v1": ("独自出行 · 4 选 1", "客户语料：3 个产品客群不符一票否决，只推红叶节直通车成人票"),
    "recl_demo_V90010101_P102_v1": ("亲子家庭 · 6 选 1", "产品示例：已购去重、客群不符、售罄逐个归因，四维评分 95.5 推 P102"),
    "recl_demo_V90010101_none_v1": ("全部否决 → 没有推荐", "产品示例改 1 个库存：最契合的套票售罄，其余重复消费 / 客群不符，不凑推荐；第 4 步不打分，话术不报价、引导下次再来"),
    "pril_demo_P101_2026-12-26_v1": ("强需求上调 120 → 168", "产品示例：一致性校验、决策树命中 T2 即停、取整夹紧限幅、C1~C4 写数值"),
    "pril_demo_T4_2026-11-20_v1": ("滞销下调 120 → 90", "构造：决策树 T4 命中即停；折扣向上取整得 84，距上次调价不足 24 小时上限减半，按限幅下限取 90"),
    "pril_dp_2026-10-05_433572_5027984_v1": ("口径缺失 → 停标上报", "客户语料：当前价和限价为 0、库存对不上，不自行补算，列出缺失口径"),
}
LINK_KINDS = {  # 连线类型 → 图例
    "media": "媒体索引 → raw 字段",
    "see": "感知 → 媒体",
    "span": "字符区间 → 原文",
    "ev_p": "推理证据 → 感知",
    "ev_raw": "推理证据 → raw / 知识库",
    "ev_pre": "推理证据 → 候选",
    "out": "输出 → 输入",
    "hidden": "隐藏字段 → raw",
    "id": "主键回查",
}

# ---------------------------------------------------------------- 字段说明（补 Schema 没写的；键 = 通用路径，数组元素用 []）
COMMON = {
    "schema": "标准版本号，固定 ai-label/2.0",
    "sample_id": "样本 ID：<数据集前缀>_<raw 主键>_v<版本>，与库里主键一致",
    "task": "数据集代码：IMG 景点图像识别 / CS 智能客服对话 / GE 讲解内容评价 / NAR 个性化讲解 / SEN 游客反馈情感分析 / REC 票务组合推荐 / PRI 票务动态定价",
    "task_name": "数据集中文名，与 task 一一对应",
    "raw_hidden[]": "一个隐藏的 raw 顶层字段名",
    "knowledge": "raw 之外补充的资料（raw 是原始流水，原样不改）：目前只有 REC 的携程票种 scenic_tickets；证据 type 写 knowledge",
    "media": "媒体索引：raw 里每个图片 / 音频 / 卡片记一条，只记「是什么、在 raw 哪个字段」，不搬运内容；纯文本样本为空数组",
    "media[]": "一个媒体",
    "media[].type": "媒体类型：image 图片 / video 视频 / audio 音频（含语音消息）/ card 卡片",
    "media[].height": "图片高（像素）",
    "media[].duration_sec": "音频 / 视频时长（秒）",
    "perception": "感知层：先看再想。逐个媒体写客观观察，每条都带定位（图片 bbox / 文本字符区间）；纯文本样本为空数组",
    "perception[]": "一条感知：某个媒体上的一处客观观察",
    "perception[].id": "感知编号 p1、p2…，推理证据里用它引用",
    "perception[].region": "定位：bbox / char / time / whole 至少写一种",
    "reasoning": "推理层：五步固定顺序「观察 → 提取 → 对照 → 排除 → 结论」，七个数据集同一形状；每个数据集在这五个阶段下有自己的步骤名（title）。"
                 "步骤可带 CoT 协议 v1.2 的构件：items 逐项判定、calc 计算与自检（REC 必带）",
    "reasoning.steps": "5 步，顺序与阶段名固定",
    "reasoning.steps[]": "一步推理",
    "reasoning.steps[].no": "步序 1~5",
    "reasoning.steps[].stage": "阶段：观察 / 提取 / 对照 / 排除 / 结论",
    "reasoning.steps[].title": "这一步具体做什么（各数据集自己的说法）",
    "reasoning.steps[].content": "这一步的推理内容；有媒体的样本，第 1、2 步必须引用感知（MM5）",
    "reasoning.steps[].evidence": "这一步的依据；每条都能回查（MM4）",
    "reasoning.steps[].evidence[]": "一条依据",
    "reasoning.steps[].items[]": "一个候选对象的判定（REC：一个产品一行，「推」只能有 1 个）",
    "reasoning.steps[].items[].evidence[]": "这个判定的依据（字段引用）",
    "reasoning.steps[].calc.terms[]": "一个评分维度",
    "reasoning.steps[].items[].evidence": "判定依据：否定结论必须带字段引用（REC 第 2 步）",
    "reasoning.steps[].calc.terms[].name": "维度名（REC 固定：客群 / 痛点 / 库存 / 价格）",
    "reasoning.steps[].calc.terms[].weight": "权重（REC 固定 40 / 30 / 15 / 15）",
    "reasoning.steps[].calc.terms[].coef": "系数，按分档取：客群 1.0 / 0.6；痛点 1.0 / 0.5 / 0；库存 ≥500 → 1.0、100~499 → 0.85、1~99 → 0.7；价格按敏感度和在售最低 / 中位价",
    "reasoning.steps[].calc.terms[].value": "得分 = 权重 × 系数",
    "reasoning.steps[].calc.terms[].basis": "系数依据（一句话，落到字段）",
    "reasoning.steps[].calc.unit": "结果单位（REC 为「分」）",
    "reasoning.steps[].calc.checks[]": "一条计算自检",
    "reasoning.steps[].calc.checks[].id": "自检编号",
    "reasoning.steps[].calc.checks[].expr": "自检算式，写出数值",
    "reasoning.steps[].calc.checks[].pass": "是否通过",
    "reasoning.steps[].calc.compare.runner_up_id": "次优对象编号；无次优为 null",
    "reasoning.steps[].calc.compare.runner_up_score": "次优总分",
    "reasoning.steps[].calc.compare.gap": "分差 = 推荐分 − 次优分",
    "reasoning.steps[].calc.compare.status": "正常（分差 ≥ 10）/ 接近（< 10，送人工复核）/ 无次优",
    "meta.data_flags[]": "一条数据问题上报",
    "meta.data_flags[].code": "问题类型：数据矛盾 / 说明截断 / 字段缺失 / 串图错配 / 资源失效 / 其他",
    "meta.data_flags[].target_id": "涉及的对象编号（REC：ticket_id / product_id）；整条数据的问题为 null",
    "meta.data_flags[].note": "问题说明",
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
        "output.intents[].no": "意图编号 1~3", "output.intents[].category": "一级分类（业务对象）：票务政策 / 票务办理 / 价格咨询 / 园内交通 / 设施项目 / 设施状态 / 导览路径 / 服务设施 / 游玩咨询 / 投诉建议",
        "output.intents[].subcategory": "二级分类，必须属于一级（如 价格咨询 → 门票价格 / 优惠价格 / 联票套票）；和生成数据 source.intent_class 同一张表",
        "output.intent_class": "整段会话的意图分类：1 个诉求 = 它的一级 / 二级；2~3 个 = 多意图复合 / N 个诉求；超过 3 个 = 多意图超限；无诉求 = 无业务意图",
        "output.intent_class.level1": "一级分类", "output.intent_class.level2": "二级分类（多意图记诉求个数，无业务意图记 纯情绪 / 催单 / 辱骂 / 闲聊）",
        "output.intents[].intent": "意图族：政策 / 状态 / 收费 / 导览 / 办理 / 未覆盖",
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
        "raw.scenic_id": "景区 ID", "raw.scenic_name": "景区名字", "raw.channel": "渠道：ctrip、douyin、xiaohongshu……",
        "raw.work_id": "作品 / 帖子 / 笔记 ID（携程为 POI ID）", "raw.comment_level": "评论层级：level_1 一级评论 / level_2 回复……",
        "raw.comment_parent_id": "父评论 ID，一级评论为空", "raw.comment_id": "评论 ID", "raw.root_comment_id": "所属一级评论 ID",
        "raw.image_list": "评论配图链接数组 → media img1、img2…；没有配图为 []", "raw.image_list[]": "一张配图链接",
        "raw.video_list": "评论视频链接数组（只留在 raw，不送模型）；没有视频为 []", "raw.location": "发布地址（IP 属地）",
        "raw.content": "评论正文 —— 情感以它为准", "raw.likes": "点赞数", "raw.sub_comment_count": "子评论数",
        "raw.sentiment_label": "文本已有的 AI 整体情感（单值）：正向 / 中性 / 负向（剔除即广告/竞品引流的为 无效）；表里没值为 null —— 模型以它为起点核对修正，标完和 output 对比",
        "raw.sentiment_score": "文本已有的 AI 情感分（单值）：1 / 0 / -1；表里没值为 null",
        "raw.dimension_tags": "文本已有的 AI 维度标签 [{dim1, dim2, dim3, sentiment}]；表里没值为 []", "raw.dimension_tags[]": "一个已有维度标签",
        "raw.dimension_tags[].dim1": "一级维度", "raw.dimension_tags[].dim2": "二级维度", "raw.dimension_tags[].dim3": "三级维度",
        "raw.dimension_tags[].sentiment": "维度极性 1 / 0 / -1",
        "raw.entity_tags": "文本已有的 AI 实体标签 [{type, value, subtype}]；表里没值为 []", "raw.entity_tags[]": "一个已有实体标签",
        "raw.entity_tags[].type": "实体大类", "raw.entity_tags[].value": "实体名称", "raw.entity_tags[].subtype": "实体子类（景区地名没有）",
        "raw.keyword_tags": "文本已有的 AI 关键词；表里没值为 []", "raw.keyword_tags[]": "一个已有关键词",
        "raw.publish_time": "发布时间",
        "output.discard": "评论类别；能标注时为「正常标注」。只有「广告/竞品引流」是剔除（sentiment_label 写回「无效」），其余类别只标记、不移除，照常写回情感",
        "output.sentiment": "整体情感：正面 / 中性 / 负面 → sentiment_label 正向 / 中性 / 负向、sentiment_score 1 / 0 / -1",
        "output.entities": "识别到的实体 → entity_tags（含只出现、没被评价的实体）", "output.entities[]": "一个实体",
        "output.feedbacks": "评价点，最多 5 条：一个对象的一个评价维度一条 → dimension_tags / keyword_tags / attribution_details / aggregation_keyword_tags",
        "output.feedbacks[]": "一个评价点", "output.feedbacks[].dim1": "一级维度（评价维度表）", "output.feedbacks[].dim2": "二级维度（评价维度表）",
        "output.feedbacks[].polarity": "极性：正面 / 中性 / 负面（不设混合）→ dimension_tags[].sentiment 1 / 0 / -1",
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
    "REC": {
        "raw.request_id": "推荐请求 ID", "raw.request_time": "请求时间", "raw.trigger_event": "触发事件：预定 / 已购 / 浏览……",
        "raw.scenic": "游客所在景区", "raw.scenic.scenic_id": "景区 ID", "raw.scenic.scenic_name": "景区名称", "raw.scenic.scenic_province": "省",
        "raw.scenic.scenic_city": "市", "raw.user_profile": "游客画像 —— 第 1 步「分析用户画像」只看这里",
        **{f"raw.user_profile.{k}": v for k, v in {
            "visitor_id": "游客 ID", "visitor_sex": "性别", "visitor_age": "年龄（岁）—— 年龄超限一票否决", "visitor_age_group": "年龄段",
            "visitor_province": "客源省份", "visitor_city": "客源城市", "visitor_city_tier": "客源城市等级", "visitor_group_code": "出游客群编码",
            "visitor_group_name": "出游客群名称 —— 和产品适配客群比，不符一票否决", "companion_desc": "同行结构描述，如 2大1小",
            "companion_adult_num": "同行成人数", "companion_child_num": "同行儿童数", "companion_elder_num": "同行长者数",
            "companion_child_age": "儿童年龄（岁）数组", "companion_child_age[]": "一个儿童的年龄", "price_sensitivity": "价格敏感度 —— 影响「价格」维度得分",
            "member_level": "会员等级", "prefer_sales_channel": "首选购票渠道", "prefer_pre_booking_habit": "提前预订习惯",
            "prefer_scenic_type_top3": "偏好景区类别（前 3）", "prefer_scenic_type_top3[]": "一个类别",
            "interest_tags_top3": "兴趣标签（前 3）—— 决定「痛点」维度得分", "interest_tags_top3[]": "一个兴趣标签"}.items()},
        "raw.available_products": "可售产品（实时库存快照）—— 只能从这里选，每个都要在第 2 步 items 里留一行结论",
        "raw.available_products[]": "一个可售产品", "raw.available_products[].product_id": "产品 ID", "raw.available_products[].product_name": "产品名称",
        "raw.available_products[].product_desc": "产品说明 —— 话术里的权益、规则只能取这里的原文", "raw.available_products[].ticket_id": "票 ID",
        "raw.available_products[].ticket_name": "票名", "raw.available_products[].ticket_price": "列表价 —— 话术里的价格锚点必须与它一致",
        "raw.available_products[].ticket_stock": "库存；0 = 售罄，一票否决", "raw.available_products[].applicable_tourist_group_name": "适配客群",
        "knowledge.scenic_tickets": "携程票种（ods_prd_scenic_tickets_d_f，skill 按景区 ID 找的；不在 raw 里，raw 是原始流水不改）—— 和可售产品一起逐项遍历、打分，推荐它也可以",
        "knowledge.scenic_tickets[]": "一个携程票种", "knowledge.scenic_tickets[].ticket_id": "携程票 ID（字符串）", "knowledge.scenic_tickets[].ticket_type": "票种类型：1 门票 2 精选 3 体验 4 联票 5 年卡 6 套票 7 夜游 8 讲解 9 交通 10 VIP及其他",
        "knowledge.scenic_tickets[].ticket_type_name": "票种类型名", "knowledge.scenic_tickets[].ticket_group_name": "票组名 —— 推荐时作产品名",
        "knowledge.scenic_tickets[].ticket_name": "票名", "knowledge.scenic_tickets[].people_type": "人群（成人票 / 儿童票 / 老人票 / 亲子票1大1小……）—— 算票面人数",
        "knowledge.scenic_tickets[].suitable_people_desc": "适用人群说明", "knowledge.scenic_tickets[].ticket_desc": "票种说明 —— 话术里的权益、规则只能取这里的原文",
        "knowledge.scenic_tickets[].ticket_price": "原始价格文本", "knowledge.scenic_tickets[].ticket_price_num": "售价 —— 推荐它时价格锚点必须与它一致",
        "knowledge.scenic_tickets[].market_price_num": "门市价", "knowledge.scenic_tickets[].is_free_flag": "是否免费", "knowledge.scenic_tickets[].is_main_ticket_flag": "是否主票",
        "knowledge.scenic_tickets[].stock_status": "在售状态：1 在售；空 = 未知（库存系数 0.85）；其他按售罄，一票否决",
        "knowledge.scenic_tickets[].advance_booking_days": "需提前几天预订", "knowledge.scenic_tickets[].reservation_tag": "预订标签", "knowledge.scenic_tickets[].refund_tag": "退改标签",
        "knowledge.scenic_tickets[].valid_period_tag": "有效期", "knowledge.scenic_tickets[].promotion_tags": "优惠标签", "knowledge.scenic_tickets[].included_elements": "包含项目 —— 作费用包含",
        "knowledge.scenic_tickets[].product_id": "携程产品 ID —— 推荐它时作 recommend.product_id", "knowledge.scenic_tickets[].yearly_sale_count": "年销量", "knowledge.scenic_tickets[].fetch_time": "抓取时间",
        "raw.purchased_orders[]": "一张已购订单", "raw.purchased_orders[].order_id": "订单号", "raw.purchased_orders[].product_id": "已购产品 ID —— 再推它就是重复消费",
        "raw.purchased_orders[].product_name": "已购产品名称", "raw.purchased_orders[].ticket_qty": "票数", "raw.purchased_orders[].paid_amount": "实付金额",
        "raw.purchased_orders[].visit_date": "游玩日期", "raw.purchased_orders[].order_status": "订单状态",
        "output.recommend.product_id": "推荐产品 ID", "output.recommend.ticket_id": "推荐票 ID（产品示例没有票时为 null）",
        "output.recommend.product_name": "产品名称，与列表一致", "output.recommend.ticket_name": "票名，与列表一致（没有票时为 null）",
        "output.runner_up.product_id": "次优产品 ID", "output.runner_up.ticket_id": "次优票 ID", "output.runner_up.score": "次优总分",
        "output.runner_up.gap": "与推荐品的分差（< 10 为接近，送人工复核）",
    },
    "PRI": {
        "raw.pricing_task_id": "定价任务 ID", "raw.product": "定价对象（票）", "raw.product.ticket_id": "票 / 产品 ID", "raw.product.ticket_name": "票名",
        "raw.product.scenic_id": "景区 ID", "raw.product.scenic_name": "景区名称", "raw.product.province": "省", "raw.product.city": "市",
        "raw.product.is_indoor": "是否室内（影响天气敏感度）", "raw.target_date": "目标日期（给哪一天定价；T4 看距目标日天数）", "raw.weekday": "星期",
        "raw.booking_data": "预订数据 —— 第 2 步算已售、库存水位（决策树 T2~T4 用）并做一致性校验",
        **{f"raw.booking_data.{k}": v for k, v in {
            "today_count": "今日实时预订量", "last_day_count": "昨日累计预订量", "total_stock_qty": "总库存",
            "last_stock_qty": "剩余库存 —— 一致性校验：总库存 − 已售 = 剩余，偏差 ≤5%", "last_3_day_count": "近 3 日日均预订量",
            "last_7_day_count": "近 7 日日均预订量", "yoy_last_3_day_count": "近 3 日预订同比", "last_7_day_refund_count": "近 7 日退款订单量",
            "online_reserved_t7": "截至 T-7 累计线上预约人数", "online_reserved_t3": "截至 T-3 累计线上预约人数"}.items()},
        "raw.forecast.model_name": "客流预测模型名称", "raw.forecast.predict_time": "预测时间（不得晚于快照时点，禁止数据穿越）",
        "raw.forecast.p90_upper": "预测客流 p90 上界",
        **{f"raw.region_feature.{k}": v for k, v in {
            "is_holiday": "是否节假日", "holiday_name": "法定节假日名称", "business_season": "业务季节", "cold_or_summer_vacation": "寒暑假",
            "tmp_info": "天气预报", "min_tmp": "最低气温", "max_tmp": "最高气温", "actity_name": "节庆活动名称（客户字段名原样拼写）"}.items()},
        "raw.region_feature": "外部时空特征 —— 第 1 步读取", "raw.supply.max_capacity": "日最大承载量（决策树 T1 用）",
        "raw.supply.competitor_avg_price": "周边竞品均价", "raw.supply.channel_prices": "各渠道价格（渠道名 → 价格）",
        "raw.pricing_rules": "定价规则 / 约束 —— 第 4 步公式和第 5 步合规自检的全部参数",
        **{f"raw.pricing_rules.{k}": v for k, v in {
            "cur_price": "当前执行价（优先当日执行票价，缺失回落展示价）", "max_guaranteed_price": "最高限价（C1）", "min_guaranteed_price": "最低保底价（C2）",
            "premium_coef": "溢价系数（上调：当前价 × 系数，向下取整）", "discount_coef": "折扣系数（下调：当前价 × 系数，向上取整）",
            "max_change_ratio": "调价幅度上限，默认 0.5（C3）", "min_interval_hours": "最小调价间隔小时（C4；不足时幅度上限再减半）",
            "last_adjust_time": "上次调价时间"}.items()},
        "output.calc[]": "一步计算：写出算式和数值", "output.checks[]": "一条校验", "output.checks[].id": "编号：D 数据一致性 / C1~C4 合规自检",
        "output.checks[].rule": "校验规则", "output.checks[].value": "实际数值（必须写数字）", "output.checks[].pass": "是否通过",
        "output.missing[]": "一项缺失的口径 / 字段", "output.confidence": "置信度 0~1", "output.current_price": "当前执行价（= raw.pricing_rules.cur_price）",
        "raw.forecast": "客流预测（产品示例有，客户语料暂无）", "raw.supply": "供给与竞品（产品示例有，客户语料暂无）",
    },
}


# ---------------------------------------------------------------- Schema → 每个数据集的字段表
def _defs():
    return S.schema()["$defs"]


def _resolve(n):
    defs = _defs()
    while "$ref" in n:
        n = {**defs[n["$ref"].split("/")[-1]], **{k: v for k, v in n.items() if k != "$ref"}}
    if "allOf" in n:
        m = {k: v for k, v in n.items() if k != "allOf"}
        for a in n["allOf"]:
            a = _resolve(a)
            m.setdefault("properties", {}).update(a.get("properties", {}))
            m["required"] = list(dict.fromkeys(m.get("required", []) + a.get("required", [])))
        n = m
    return n


def _typ(t):
    return " | ".join(t) if isinstance(t, list) else t


def _cons(n):
    c = []
    for k, f in (("minItems", "≥{} 项"), ("maxItems", "≤{} 项"), ("minLength", "≥{} 字"), ("maxLength", "≤{} 字"), ("minimum", "≥{}"), ("maximum", "≤{}")):
        if k in n:
            c.append(f.format(n[k]))
    if "pattern" in n:
        c.append(f"格式 {n['pattern']}")
    return "，".join(c)


def collect(task):
    """一个数据集的字段表：{通用路径: {t 类型, e 枚举, r 必填, c 约束, d 说明}}。"""
    schema = S.schema()
    root = copy.deepcopy(schema)
    then = next(a["then"] for a in schema["allOf"] if a["if"]["properties"]["task"]["const"] == task)
    for k, v in then["properties"].items():
        if "$ref" in v:
            d = _defs()[v["$ref"].split("/")[-1]]
            root["properties"][k] = {**d, "description": root["properties"][k].get("description", "") + "。本数据集：" + d.get("description", "")}
        elif "const" in v:
            root["properties"][k] = {**root["properties"][k], "const": v["const"]}
    out = {}

    def walk(n, path, req):
        n = _resolve(n)
        if "oneOf" in n:  # null | 对象：按对象分支展开字段，类型记成「object | null」
            obj = next((b for b in map(_resolve, n["oneOf"]) if b.get("properties")), None)
            if obj:
                n = {**obj, "type": "object | null", "description": n.get("description") or obj.get("description", "")}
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
            if "enum" in it and not it.get("properties"):
                out[path]["e"] = it["enum"]
            else:
                walk(n["items"], path + "[]", False)
        if "prefixItems" in n:
            walk({"$ref": "#/$defs/step"}, path + "[]", False)

    walk(root, "", False)
    for k, v in {**COMMON, **RAW.get(task, {})}.items():  # Schema 自带的说明优先，手写的只补空缺
        out.setdefault(k, {}).setdefault("d", v)
    return out


def generic(path):
    """具体路径 → 通用路径：raw.images[0] → raw.images[]。"""
    return re.sub(r"\[\d+\]", "[]", path)


MAP_FIELDS = {"raw.supply.channel_prices"}  # 键不固定的对象（渠道名 → 价格）：子键用父字段的说明


def field_doc(fields, path):
    """按具体路径找字段说明；键不固定的对象（MAP_FIELDS）的子键回落到父字段。"""
    g = generic(path)
    if g in fields:
        return fields[g]
    parent = g.rsplit(".", 1)[0]
    return fields.get(parent, {}) if parent in MAP_FIELDS else {}


def leaf_paths(x):
    out = []

    def walk(o, p):
        out.append(p)
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{p}.{k}" if p else k)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{p}[{i}]")

    walk(x, "")
    return [p for p in out if p]


# ---------------------------------------------------------------- 连线
def _cpath(prefix, ref):
    """raw 里的相对路径 → 样本里的具体路径（turns[2].text → raw.turns[2].text）。"""
    return f"{prefix}.{ref}" if not ref.startswith("[") else prefix + ref


def _exists(x, path):
    return S.get_path(x, path, None) is not None or _has(x, path)


def _has(x, path):
    sentinel = object()
    return S.get_path(x, path, sentinel) is not sentinel


def links(x):
    """一条样本里的引用关系：[{from, to, kind, tip}]，from / to 都是具体路径。"""
    out = []
    raw = x.get("raw") or {}
    by_media = {m["id"]: i for i, m in enumerate(x.get("media") or [])}
    by_perc = {p["id"]: i for i, p in enumerate(x.get("perception") or [])}

    def add(a, b, kind, tip):
        if _has(x, a) and _has(x, b):
            out.append({"from": a, "to": b, "kind": kind, "tip": tip})

    for i, m in enumerate(x.get("media") or []):
        for k, what in (("url_path", "链接"), ("text_path", "文字")):
            if m.get(k):
                add(f"media[{i}].{k}", _cpath("raw", m[k]), "media",
                    f"媒体 {m['id']} 的{what}在 raw.{m[k]}：媒体索引只记路径，不搬运内容（MM1）")
    for j, p in enumerate(x.get("perception") or []):
        mi = by_media.get(p.get("media"))
        if mi is not None:
            add(f"perception[{j}].media", f"media[{mi}]", "see", f"感知 {p['id']} 观察的是媒体 {p['media']}：每个媒体至少一条感知（MM2）")
            m = x["media"][mi]
            c = (p.get("region") or {}).get("char")
            if c and m.get("text_path"):
                add(f"perception[{j}].region.char", _cpath("raw", m["text_path"]), "span",
                    f"字符区间 [{c[0]}, {c[1]}) 落在 raw.{m['text_path']}，quote 必须与原文这一段逐字一致（MM3）")
    from workbench.services.labeling import cot
    for s, st in enumerate((x.get("reasoning") or {}).get("steps") or []):
        evs = [(f"reasoning.steps[{s}].evidence[{e}]", ev) for e, ev in enumerate(st.get("evidence") or [])]
        evs += [(f"reasoning.steps[{s}].items[{i}].evidence[{e}]", ev) for i, it in enumerate(st.get("items") or [])
                for e, ev in enumerate(it.get("evidence") or [])]
        for src, ev in evs:
            t, ref = ev.get("type"), ev.get("ref")
            if t in ("raw", "knowledge") and ref and "=" in ref:
                ref = cot.concrete(raw, ref) or cot.concrete(x.get("knowledge") or {}, ref) or ref
            if t == "perception" and ref in by_perc:
                add(src, f"perception[{by_perc[ref]}]", "ev_p", f"第 {st['no']} 步（{st['stage']}）引用感知 {ref}：推理只能从看到的出发（MM4 / MM5）")
            elif t in ("raw", "knowledge"):
                what = "知识库条目" if t == "knowledge" else "原始字段"
                root = "knowledge" if t == "knowledge" and S.get_path(raw, ref, None) is None and x.get("knowledge") else "raw"
                add(src, _cpath(root, ref), "ev_raw",
                    f"第 {st['no']} 步引用{what} {root}.{ref}" + (f"，quote「{ev['quote']}」必须是该处原文（MM4）" if ev.get("quote") else "（MM4）"))
            elif t == "prelabel":
                add(src, _cpath("prelabel", ref), "ev_pre", f"第 {st['no']} 步引用平台注入的候选 prelabel.{ref}（MM4）")
    for i, h in enumerate(x.get("raw_hidden") or []):
        add(f"raw_hidden[{i}]", f"raw.{h}", "hidden", f"raw.{h} 不给模型看：推理和感知里都不能出现（MM7 答案隔离）")
    task = x.get("task")
    if task in S.RAW_ID:
        if task == "SEN":  # raw 不带 comment_uk：由 scenic_id、channel、work_id、comment_id 算
            add("meta.source_record_id", "raw.comment_id", "id", "meta.source_record_id = 评论表 comment_uk = md5(scenic_id␟channel␟work_id␟comment_id)：标注结果按它回查、写回原评论")
        else:
            add("meta.source_record_id", f"raw.{S.RAW_ID[task]}", "id", f"meta.source_record_id 等于 raw.{S.RAW_ID[task]}：标注结果按它回查原始记录")
    out += _output_links(x, raw)
    return out


def _output_links(x, raw):
    out, o, task = [], x.get("output") or {}, x.get("task")

    def add(a, b, tip):
        if _has(x, a) and _has(x, b):
            out.append({"from": a, "to": b, "kind": "out", "tip": tip})

    if task == "IMG":
        cands = {c.get("no"): k for k, c in enumerate((x.get("prelabel") or {}).get("candidates") or [])}
        if o.get("candidate_no") in cands:
            add("output.candidate_no", f"prelabel.candidates[{cands[o['candidate_no']]}]", f"选中候选 {o['candidate_no']}")
        for i, c in enumerate(o.get("candidates") or []):
            if c.get("no") in cands:
                add(f"output.candidates[{i}]", f"prelabel.candidates[{cands[c['no']]}]", f"对候选 {c['no']} 的判定：{c.get('decision')}")
    elif task == "CS":
        for i, it in enumerate(o.get("intents") or []):
            t = it.get("turn")
            k = next((k for k, tu in enumerate(raw.get("turns") or []) if tu.get("turn") == t), None)
            if k is not None:
                add(f"output.intents[{i}].turn", f"raw.turns[{k}]", f"意图 {it.get('no')} 出自第 {t} 轮")
    elif task == "GE":
        for i, er in enumerate((o.get("fact_accuracy") or {}).get("errors") or []):
            if er.get("kb_ref"):
                add(f"output.fact_accuracy.errors[{i}].kb_ref", _cpath("raw", er["kb_ref"]), "判错只对照知识库这一条")
    elif task == "SEN":
        for i, f in enumerate(o.get("feedbacks") or []):
            add(f"output.feedbacks[{i}].quote", "raw.content", "quote 是评论原文片段：情感以文字为准")
            add(f"output.feedbacks[{i}].keyword", "raw.content", "关键词从原文逐字摘出 → keyword_tags，归因 reason 一一对应 → attribution_details")
        for i, e in enumerate(o.get("entities") or []):
            add(f"output.entities[{i}].quote", "raw.content", f"实体「{e.get('value')}」在原文里的出处")
    elif task == "NAR":
        add("output.char_limit", "raw.task_params.字数上限", "字数上限来自任务参数，超字数直接退回")
        facts = {f.get("attr"): k for k, f in enumerate((raw.get("sub_poi_knowledge") or {}).get("facts") or [])}
        for i, a in enumerate(o.get("used_facts") or []):
            if a in facts:
                add(f"output.used_facts[{i}]", f"raw.sub_poi_knowledge.facts[{facts[a]}]", f"讲解用到知识点「{a}」")
        for i, d in enumerate(o.get("dropped_facts") or []):
            if d.get("attr") in facts:
                add(f"output.dropped_facts[{i}]", f"raw.sub_poi_knowledge.facts[{facts[d['attr']]}]", f"舍弃知识点「{d['attr']}」：{d.get('why')}")
    elif task == "REC":
        from workbench.services.labeling import cot
        prods = {cot.item_key(p): f"raw.available_products[{k}]" for k, p in enumerate(raw.get("available_products") or [])}
        tks = {cot.item_key(t): f"knowledge.scenic_tickets[{k}]" for k, t in enumerate((x.get("knowledge") or {}).get("scenic_tickets") or [])}
        prods = {**tks, **prods}
        rec = o.get("recommend") or {}
        if rec and cot.item_key(rec) in prods:
            k = prods[cot.item_key(rec)]
            add("output.recommend", k, "唯一推荐品：必须在可售列表或携程票种里且在售，与第 2 步唯一的「推」一致")
            add("output.recommend.price_anchor", k + (".ticket_price_num" if k.startswith("knowledge.") else ".ticket_price"), "价格锚点必须与列表价一致")
        ru = o.get("runner_up") or {}
        if ru and cot.item_key(ru) in prods:
            add("output.runner_up", prods[cot.item_key(ru)], "次优：只在未被否决的产品里选，分数 / 分差与第 4 步一致")
        for s, st in enumerate((x.get("reasoning") or {}).get("steps") or []):
            for i, it in enumerate(st.get("items") or []):
                if it.get("target_id") in prods:
                    add(f"reasoning.steps[{s}].items[{i}].target_id", prods[it["target_id"]],
                        f"遍历留痕：{it.get('verdict')}" + (f"（{it['reason_code']}）" if it.get("reason_code") else ""))
            c = st.get("calc") or {}
            if c.get("target_id") in prods:
                add(f"reasoning.steps[{s}].calc.target_id", prods[c["target_id"]], f"四维评分对象，总分 {c.get('result')}")
                if rec:
                    add("output.recommend.score", f"reasoning.steps[{s}].calc.result", "推荐分 = 第 4 步四维总分")
    elif task == "PRI":
        add("output.current_price", "raw.pricing_rules.cur_price", "当前价取 pricing_rules.cur_price")
        if o.get("suggest_price") is not None:
            for k, tip in (("max_guaranteed_price", "C1 建议价 ≤ 最高限价"), ("min_guaranteed_price", "C2 建议价 ≥ 最低保底价")):
                add("output.suggest_price", f"raw.pricing_rules.{k}", tip)
            add("output.change_ratio", "raw.pricing_rules.max_change_ratio", "C3 调价幅度 ≤ 幅度上限")
    return out


# ---------------------------------------------------------------- 汇总
@functools.lru_cache(maxsize=1)
def _load(mtime):
    samples = json.loads(SAMPLES_FILE.read_text(encoding="utf-8"))
    fields = {t: collect(t) for t in S.TASK_NAME}
    tasks = []
    for t in TASK_ORDER:
        xs = [x for x in samples if x["task"] == t]
        tasks.append({"task": t, "name": S.TASK_NAME[t], "dataset": S.DATASET[t], "raw_id": S.RAW_ID[t], "stage_hint": S.STAGE_HINT.get(t, []),
                      "samples": [{"id": x["sample_id"], "title": TITLES.get(x["sample_id"], (x["sample_id"], ""))[0],
                                   "note": TITLES.get(x["sample_id"], ("", ""))[1], "modalities": x["modalities"], "origin": x["meta"].get("origin")}
                                  for x in xs]})
    return {"schema": S.SCHEMA_VERSION, "tasks": tasks, "samples": {x["sample_id"]: x for x in samples}, "fields": fields,
            "links": {x["sample_id"]: links(x) for x in samples}, "link_kinds": LINK_KINDS, "stages": S.STAGES, "mm_rules": S.MM_RULES,
            "images": {u: f"/api/label/field-guide/img/{f}" for u, f in IMAGES.items() if (IMG_DIR / f).exists()}}


def build():
    return _load(SAMPLES_FILE.stat().st_mtime)


def image_file(name):
    f = IMG_DIR / name
    return f if name in IMAGES.values() and f.is_file() else None


def undocumented():
    """样例里出现、却没有说明的字段（测试用：新加字段要补说明）。"""
    d = build()
    miss = set()
    for x in d["samples"].values():
        fs = d["fields"][x["task"]]
        for p in leaf_paths(x):
            if not field_doc(fs, p).get("d"):
                miss.add((x["task"], generic(p)))
    return sorted(miss)
