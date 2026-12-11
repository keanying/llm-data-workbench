"""AI 标注输出标准 ai-label/2.0：多模态思维链（Multimodal CoT），七个数据集一个结构。

按「三层数据模型」组织，原始数据保持真实结构，思维链统一一套体系：

    raw          L1 原始记录：字段名、层级、取值与交付数据 / 原始数据字典完全一致（Schema 按任务锁定字段，不改名、不压平）
    raw_hidden   不给模型看的 raw 顶层字段（IMG 的来源景区等会泄漏答案的字段）
    prelabel     L2 平台注入的预标 / 候选集（IMG 的 3 个候选，和标注时模型看到的候选资料一致）；没有为 null
    media        多模态索引：不搬运数据，只用路径指向 raw 里的图片链接 / 转写 / 卡片文字（image_url、images[0]、turns[2].text、guide_clip.asr_text）
    perception   感知层：逐个媒体的客观观察，每条带定位 —— 图片 bbox（0~1000 归一化）、转写 / 卡片的字符区间（可加时间）
    reasoning    推理层：固定 5 步 观察 → 提取 → 对照 → 排除 → 结论；证据引用感知编号或 raw 路径（引用原文必须逐字取自该路径）
    output       L3 标注结果（各任务字段，英文 key）
    quality / meta

整条样本都是对象，不出现「字符串里套 JSON」。只有导出成对话微调格式（messages）时，因为对话协议的 content 只能是字符串，
才在最后一步把模型输入、模型输出各序列化一次（to_sft / to_swift）。

多模态规则（validate 逐条检查，编号写在问题前面）：
    MM1 模态声明    modalities = media 的类型 + text，顺序固定；media id 不重复；url_path / text_path 在 raw 里取得到
    MM2 媒体全覆盖  每个媒体至少 1 条感知（无关 / 失效也写一条「画面质量」），不能静默忽略
    MM3 定位合法    图片要 bbox 或 whole；bbox 在 0~1000 内且 x1<x2、y1<y2；字符区间在文本长度内、quote 与原文逐字一致；时间不超时长
    MM4 证据可追溯  感知编号存在且每条感知都被推理用到；raw / knowledge / prelabel 的路径取得到，quote 是该处原文
    MM5 推理落地    有媒体的样本，第 1、2 步都要引用感知（先看再想）
    MM6 感知中立    感知不写候选景区名（文字标识除外）、不写「显然」「一看就是」
    MM7 任务约束    IMG 选中结果至少 2 条带 bbox 的可验证视觉特征且结论写出所选景区；raw_hidden 字段不能出现在推理和感知里
"""
import copy
import json
import re

from workbench.config import ROOT
from workbench.services.labeling import sen_codes
from workbench.services.synth import cs_intents

SCHEMA_VERSION = "ai-label/2.0"
SCHEMA_FILE = ROOT / "docs" / "schema" / "ai_label.schema.json"
STAGES = ["观察", "提取", "对照", "排除", "结论"]
TASK_NAME = {"IMG": "景点图像识别", "CS": "智能客服对话", "GE": "讲解内容评价", "SEN": "游客反馈情感分析", "NAR": "智能叙事与个性化讲解",
             "REC": "票务产品组合推荐", "PRI": "票务产品动态定价"}
DATASET = {"IMG": "img_label", "CS": "cs_label", "GE": "ge_label", "SEN": "sen_label", "NAR": "nar_label", "REC": "rec_label", "PRI": "pri_label"}
RAW_ID = {"IMG": "record_id", "CS": "session_id", "GE": "eval_task_id", "SEN": "comment_uk", "NAR": "request_id", "REC": "request_id",
          "PRI": "pricing_task_id"}
# 每个任务的 5 步在固定阶段（观察 → 提取 → 对照 → 排除 → 结论）下的业务含义（产品文档《AI 模型标注用例》的步骤）
STAGE_HINT = {
    "IMG": ["看图：主体、结构、文字", "提取可验证视觉特征", "与 3 个候选逐个对照", "逐个点名排除另 2 个", "选中并写出景区"],
    "CS": ["感知图片 / 语音 / 卡片", "对齐指代、拆诉求", "对照知识与订单", "排除无依据回复", "意图、槽位、回复"],
    "GE": ["听转写、看置信度", "抽取事实陈述", "与知识库属性对照", "排除 ASR 错字与盲区", "三维评价与评分"],
    "SEN": ["看图与文字（上级评论只作背景）", "抽取实体与评价点、关键词", "对照实体表 / 维度表归一", "排除无依据情感与剔除项", "整体情感、标签与归因"],
    "NAR": ["读画像", "推风格", "选知识库内容", "排除无依据内容", "成稿与字数"],
    "REC": ["分析用户画像", "遍历可用库存", "排除项归因（一票否决）", "四维评分定唯一推荐", "构思话术"],
    "PRI": ["读取外部时空特征", "评估预订与预测客流（一致性校验）", "决策树 T1~T5 命中即停", "套用公式：取整，夹进限价 ∩ 限幅区间", "合规自检 C1~C4，给出建议"],
}
# REC 按《文旅 CoT 标注协议 v1.2》（docs/CoT标注协议v1.2.md）：校验、渲染都走 labeling/cot.py，这里不另写一套规则
COT_TASKS = {"REC"}

MEDIA_TYPES = ["image", "video", "audio", "card"]
MODALITY_ORDER = MEDIA_TYPES + ["text"]
MEDIA_NAME = {"image": "图片", "video": "视频", "audio": "音频", "card": "卡片"}
BBOX_SCALE = 1000  # bbox：[x1,y1,x2,y2] 整数，按图片宽高归一化到 0~1000，左上角为原点（Qwen3-VL 原生格式；Qwen2.5-VL 等用像素坐标的导出时 bbox="abs" 换算）
# SEN 码表（客户 2026-12 提供的实体标签表 + 评价维度表）在 sen_codes.py
# IMG 边界 → 允许的结果类型（《标注规则 T1》边界与丢弃）：局部特写或遮挡（>60%）只能无法判断；同框多主体面积差 <20% 无法判断、一主一次照常选；
# 主体与候选不符（串图）= 错配；纯色或文字截图 / 链接失效 = 无效；夜景雾天逆光但轮廓可辨照常选
IMG_BOUNDARY_RESULT = {"无": {"match"}, "局部特写或遮挡": {"unsure"}, "同框多主体": {"match", "unsure"}, "夜景雾天逆光": {"match"},
                       "主体与候选不符": {"mismatch"}, "纯色或文字截图": {"invalid"}}
SEN_COPY_MAX = 0.7  # T4 核心观点：与原文重合率 >70% 退回


def copy_rate(opinion, content):
    """核心观点照抄原文的比例：观点里落在和原文相同的连续片段（≥2 字）上的字数 / 观点字数。"""
    from difflib import SequenceMatcher
    if not opinion:
        return 0.0
    m = SequenceMatcher(None, opinion, content, autojunk=False)
    return sum(b.size for b in m.get_matching_blocks() if b.size >= 2) / len(opinion)


IMG_VERIFIABLE = {"主体形态", "层数", "顶部造型", "颜色", "材质结构", "参照物", "倒影", "文字标识"}
ASSERT_RE = re.compile(r"显然|一看就是|一眼就(能|可)?(看出|认出)|毫无疑问|众所周知|肯定是")
MM_RULES = {"MM1": "模态声明与媒体索引", "MM2": "媒体全覆盖（每个媒体都有感知）", "MM3": "定位合法（bbox / 字符区间 / 时间）",
            "MM4": "证据可追溯（感知被引用、raw 路径与原文一致）", "MM5": "推理落地（第 1、2 步引用感知）", "MM6": "感知中立（不认名字、不下断言）",
            "MM7": "任务约束与答案隔离"}

# ---------------------------------------------------------------- 微调样本的系统提示
SFT_SYSTEM_HEAD = (
    "你是文旅多模态数据标注助手。输入是一条原始记录（JSON，字段保持业务系统原样）和其中的媒体（[img1]、[aud1]、[card1] 等）。先感知、再推理：\n"
    "1. 感知：逐个媒体写客观观察，编号 p1、p2…；图片写 bbox [x1,y1,x2,y2]（按宽高归一化到 0~1000），转写 / 卡片写字符区间并原样引用；"
    "只写看到 / 听到的，不认名字、不下结论；看不清、听不清如实写。\n"
    "2. 推理：按本任务的五步（【① 步骤名】…【⑤ 步骤名】，对应 观察 → 提取 → 对照 → 排除 → 结论）逐步写，每步先写依据（感知编号、原始记录字段路径=原文、知识条目、规则），"
    "候选对象逐个表态，有计算的写出算式；"
    "不使用输入以外的知识，不做无依据断言，信息不足时如实说明。\n")
SFT_SYSTEM_TAIL = {
    "think": "先在 <think></think> 里写【感知】和五步推理，再在 <answer></answer> 里输出标注结果 JSON。",
    "split": "思考过程写【感知】和五步推理；最终回答只输出标注结果 JSON。",
    "json": "只输出一个 JSON 对象，包含 perception、reasoning、output 三部分。",
}
SFT_SYSTEM_TASK = {
    "IMG": "任务：景点图像识别。从 3 个候选景区中选出图中景点：至少 2 个带 bbox 的可验证视觉特征，选中 1 个，逐个点名排除另外 2 个并给出图中依据；局部特写、逆光等画面条件如实写进推理。",
    "CS": "任务：智能客服对话标注。游客发的图片 / 语音、客服发的卡片先感知，再和文字里的指代（这个、那张）对上；识别诉求意图（政策 / 状态 / 收费 / 导览 / 办理 / 未覆盖），同一对象同一诉求不拆，最多 3 个；每个诉求按业务对象记一级 / 二级分类（如 价格咨询 / 门票价格），整段记 intent_class（多个诉求记多意图复合，无诉求记无业务意图）；槽位用英文 key，取不到就不写；回复只用对话里有依据的内容，没有依据（客服没给确切答复、缺关键槽位）置为 null，不写「以公告为准」。",
    "GE": "任务：讲解内容评价。先听录音转写：看识别置信度，逐句找事实陈述并标出字符区间；再按事实准确性 → 逻辑连贯性 → 服务合规性评价；只比知识库已有属性，数值容差 ±2%，ASR 同音错字先还原，未提及不算错，盲区不下结论；知识库没收录的说法记「未判定」、不算错；判错的点按严重度记（年代 / 朝代错误为高，数值、结构等为中，措辞为低）；合规只认硬推销、绝对化、低俗、歧视、缺安全提示 5 类，命中即违规；评分 1~5：5 无瑕疵、4 只有措辞可优化、3 一处轻微错（或逻辑不连贯）、2 多处事实错或一处严重错、1 事实系统崩塌或违规，多维度命中取最低分；拒答或任一维度无法判断时评分为 null；评语固定三段。",
    "SEN": "任务：游客反馈情感分析（评论表一行）。评论配图先感知，再和文字对齐：图能佐证、无关或与文字矛盾都要写明；情感以文字为准，图只作佐证，不单凭图新增情感；回复类评论（level_2）的上级评论只作背景，只标这条自己的内容。先判是否剔除（广告 / 无关 / 纯情绪无实体 / 外语等）；正常的评论：识别实体（实体标签表 8 大类 + 景区地名），逐个评价点按评价维度表（一级 / 二级 / 三级）归类，褒贬分开，最多 5 条，每条给原文关键词、归集关键字和归因；整体情感只用正面 / 中性 / 负面，评分不作依据。",
    "NAR": "任务：个性化讲解。风格由画像推出（出游客群优先），只用知识库里的内容，宁可讲得薄、不可讲得假；不超过字数上限。",
    "REC": "任务：票务组合推荐（按 CoT 协议 v1.2，导出时用协议模板的系统提示）。先读画像，再逐个遍历可售产品和携程票种（scenic_tickets，有就一起遍历、可以推荐，价格锚点取 ticket_price_num，在售状态不是 1 的按售罄）：重复消费、已含权益、客群不符、售罄、年龄不符一票否决，其余按客群 40 + 痛点 30 + 库存 15 + 价格 15 打分，只推 1 个，写出次优与分差；全部不合适就不推。核销 / 已购的触发票按重复消费排除，同行里有的那类人的同园普通入园票按已含权益排除（按整笔订单算；夜场、演出等附加项目和套票、联票等升级票不算；只买了游船这类附加项目的，含同一项目的产品也算已含）；同行人数按票名票面和画像取大，儿童没登记年龄要上报数据矛盾；平均票价不参与评分。话术 80~150 字，价格与列表一致，权益只取产品说明，不用绝对化用语、不虚构稀缺、不暴露画像字段、不写同行人数，最后一句行动召唤。",
    "PRI": "任务：票务动态定价。先读时空特征，再核对预订数据（剩余库存 = 总库存 − 已售，差异 ≤5%）；按决策树自上而下命中即停（T1 预测客流 > 承载 → 溢价上调；T2 水位 > 80% 且节假日、非户外恶劣天气 → 溢价上调；T3 水位 ≥ 60% → 维持；T4 水位 < 30%、非节假日、距目标日 ≤ 7 天且近 3 日日均 ≤ 近 7 日 → 折扣下调；T5 其余维持）；库存水位按票数算；当前执行价优先，缺失回落展示价，同一批不混用；建议价：溢价 = 当前价 × 溢价系数向下取整、折扣 = 当前价 × 折扣系数向上取整 → 夹进「限价 ∩ 限幅」区间（限幅默认 0.5，距上次调价不足最小间隔时上限减半；区间为空停标上报），整数元、不给区间；C1~C4 合规自检逐条写数值；不用实际入园、实际销量等事后数据。口径缺失或规则没定义时停标上报，不自行定算法。",
}


def schema():
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def _chars(s):
    return len(re.sub(r"\s", "", str(s or "")))


def _norm_name(n):
    return re.sub(r"(国家)?(AAAAA|AAAA|AAA|5A|4A|3A)?(级)?(旅游)?(风景名胜区|风景区|旅游区|旅游景区|景区|度假区|景点|游览区)$", "", str(n or ""))


# ---------------------------------------------------------------- 路径：在 raw / prelabel 里取值
def review_reasons(std):
    """校验通过、可以抽查的提示（不算错误，不挡导出）：REC 第 ④ 步分差 < 10（接近），已按画像选了一个。"""
    out = []
    if std.get("task") == "REC":
        for s in (std.get("reasoning") or {}).get("steps") or []:
            c = s.get("calc")
            if isinstance(c, dict) and (c.get("compare") or {}).get("status") == "接近":
                out.append(f"提示：分差 {c['compare'].get('gap')} < 10（接近），已按画像在推荐与次优 {c['compare'].get('runner_up_id')} 里选了一个，可抽查")
    return out


def _ref_hint(std, ref):
    """引用取不到时给个方向：按 [键=值] 找这一项实际在哪个列表（REC：raw.available_products / knowledge.scenic_tickets），或这一项有哪些字段。"""
    m = re.match(r"(\w+)\[(\w+)=([^\]]+)\]\.?(\w*)", ref or "")
    if not m:
        return ""
    root, key, val, field = m.groups()
    homes = (("available_products", std.get("raw") or {}, "raw"), ("scenic_tickets", std.get("knowledge") or {}, "knowledge"))
    for name, base, typ in homes:
        hit = next((x for x in base.get(name) or [] if isinstance(x, dict) and str(x.get(key)) == val), None)
        if hit is None:
            continue
        if name != root:
            return f"：{val} 在 {typ} 的 {name} 里，type 写 {typ}，ref 写 {name}[{key}={val}].字段（字段名以那里为准：{'、'.join(list(hit)[:12])}）"
        if field and field not in hit:
            return f"：这一项没有字段 {field}，可用的有 {'、'.join(list(hit)[:15])}"
    return ""


_MISSING = object()  # get_path 不给 default 时：取不到就抛 KeyError
_ABSENT = object()   # validate 用：取不到返回它
_TOKEN = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def get_path(obj, path, default=_MISSING):
    """按路径取值：turns[2].text、kb_entry.facts[4].value、images[0]。取不到返回 default（不给则抛 KeyError）。"""
    if "=" in str(path or ""):  # 协议的筛选路径：available_products[ticket_id=1137004].ticket_price
        from workbench.services.labeling import cot
        try:
            return cot.resolve(obj, path)
        except cot.RefError:
            if default is _MISSING:
                raise KeyError(path) from None
            return default
    cur = obj
    for name, idx in _TOKEN.findall(str(path or "")):
        try:
            cur = cur[int(idx)] if idx else cur[name]
        except (KeyError, IndexError, TypeError):
            if default is _MISSING:
                raise KeyError(path) from None
            return default
    return cur


def media_url(std, m):
    return get_path(std["raw"], m["url_path"], None) if m.get("url_path") else None


def media_text(std, m):
    return (get_path(std["raw"], m["text_path"], None) or "") if m.get("text_path") else ""


def locate(text, quote, start=0):
    """quote 在 text 里的字符区间 [s, e)（Python 切片）。找不到抛 ValueError。"""
    s = text.find(quote, start)
    if s < 0:
        raise ValueError(f"原文里找不到「{quote}」")
    return [s, s + len(quote)]


def bbox_abs(bbox, width, height):
    """0~1000 归一化 bbox → 像素坐标。"""
    x1, y1, x2, y2 = bbox
    return [round(x1 * width / BBOX_SCALE), round(y1 * height / BBOX_SCALE), round(x2 * width / BBOX_SCALE), round(y2 * height / BBOX_SCALE)]


def modalities_of(std):
    types = {m.get("type") for m in std.get("media") or []}
    types.add("text")  # raw 总有文本字段（候选、对话、知识库、评论正文……）
    return [t for t in MODALITY_ORDER if t in types]


def model_view(std):
    """模型看到的原始记录：raw 去掉 raw_hidden 字段，其余原样（顺序、字段名、层级不变）。"""
    hidden = set(std.get("raw_hidden") or [])
    return {k: v for k, v in (std.get("raw") or {}).items() if k not in hidden}


# ---------------------------------------------------------------- 校验
def _region_problems(std, p, m):
    out, r = [], p.get("region") or {}
    pid, t = p.get("id"), m.get("type")
    if "bbox" in r:
        b = r["bbox"]
        if t not in ("image", "video"):
            out.append(f"MM3 感知 {pid}：{MEDIA_NAME.get(t, t)}不能用 bbox")
        elif not (isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b)):
            out.append(f"MM3 感知 {pid}：bbox 要 4 个数字 [x1,y1,x2,y2]")
        elif not (all(0 <= v <= BBOX_SCALE for v in b) and b[0] < b[2] and b[1] < b[3]):
            out.append(f"MM3 感知 {pid}：bbox {b} 越界或坐标顺序不对（0~{BBOX_SCALE}，x1<x2，y1<y2）")
    if t == "image" and not ("bbox" in r or r.get("whole") is True):
        out.append(f"MM3 感知 {pid}：图片感知要写 bbox，整图属性写 whole: true")
    if "char" in r:
        text, c = media_text(std, m), r["char"]
        if not text:
            out.append(f"MM3 感知 {pid}：媒体 {m.get('id')} 没有 text_path，不能用字符区间")
        elif not (isinstance(c, list) and len(c) == 2 and 0 <= c[0] < c[1] <= len(text)):
            out.append(f"MM3 感知 {pid}：字符区间 {c} 超出 {m.get('text_path')} 的长度 {len(text)}")
        elif p.get("quote") != text[c[0]:c[1]]:
            out.append(f"MM3 感知 {pid}：quote 与 {m.get('text_path')}[{c[0]}:{c[1]}] 不一致（原文是「{text[c[0]:c[1]]}」）")
    elif t in ("audio", "card") and not r.get("whole"):
        out.append(f"MM3 感知 {pid}：{MEDIA_NAME[t]}感知要写字符区间 char（整段属性写 whole: true）")
    if "time" in r:
        a, dur = r["time"], m.get("duration_sec")
        if not (isinstance(a, list) and len(a) == 2 and 0 <= a[0] < a[1] and (dur is None or a[1] <= dur)):
            out.append(f"MM3 感知 {pid}：时间区间 {a} 不合法（时长 {dur} 秒）")
    return out


def _in_text(q, text):
    """q 是 text 的原文片段：客户语料里有 HTML 转义（&amp; &lt; &quot;…），模型常按还原后的字符引用，两种写法都认。"""
    import html
    q, text = str(q), str(text)
    return q in text or html.unescape(q) in html.unescape(text)


_EMPTY_QUOTES = {"[]", "null", "空", "无", "没有", "（没有）", ""}


def _quote_ok(val, quote):
    if quote is None:
        return True
    if val in (None, [], ""):  # 引用空字段：写 [] / null / 没有 都算（提示词里空字段显示为「[]（没有）」）
        return re.sub(r"[（(]没有[）)]|\s", "", str(quote)) in _EMPTY_QUOTES or str(quote).strip() in _EMPTY_QUOTES
    if isinstance(val, str):
        return _in_text(quote, val)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return quote == str(val)
    if isinstance(val, list) and all(isinstance(x, str) for x in val):
        return quote in val or all(q in val for q in re.split(r"\s*[、,，;；/]\s*", str(quote).strip()) if q)  # 列表引用：「、」「，」「,」分隔都认
    return True


# CS 回复「没有依据」的说法：以…为准、请咨询 / 留意公告、无法确认……；复述问题（是否 / 能否……）也不算答案
CS_DEFER_RE = re.compile(r"以.{0,30}为准|(咨询|联系|致电|留意|关注|询问).{0,20}(公告|通知|客服|工作人员|官方|现场|景区)|(暂时?|目前)?(无法|不能|没法)(确认|确定|回答|答复)|不(太)?清楚|"
                         r"^(亲|您好|你好|哈+|呢|哦|嗯)$|^.{0,20}(是否|能否|能不能|有没有|可不可以).{0,20}$")


def cs_answer_clean(ans):
    """T2 回复规则：没有依据就置空。回复里每一句都是「以…为准 / 请咨询 / 无法确认」或复述问题 → None；有一句实质内容就原样保留。"""
    if ans is None:
        return None
    s = str(ans).strip()
    parts = [x.strip(" ～~、") for x in re.split(r"[，。；！？,;!?\n]+", s) if x.strip(" ～~、")]
    if not parts or all(CS_DEFER_RE.search(x) and not re.search(r"\d", x) for x in parts):
        return None
    return s


def _cs_problems(out):
    """CS 意图分类：每个诉求的二级要属于一级；整段的 intent_class 要和诉求个数、无业务意图、超限对得上（码表 cs_intents.TAXONOMY）。"""
    problems, intents = [], out.get("intents") or []
    for i, x in enumerate(intents):
        if x.get("category") in (cs_intents.MULTI, cs_intents.NO_INTENT) or not cs_intents.valid(x.get("category"), x.get("subcategory")):
            problems.append(f"CS intents[{i}] 二级「{x.get('subcategory')}」不属于一级「{x.get('category')}」（意图分类表）")
        if x.get("answer") is not None and cs_answer_clean(x.get("answer")) is None:
            problems.append(f"CS intents[{i}].answer「{str(x['answer'])[:30]}」没有实质依据（以…为准 / 请咨询），按 T2 回复规则置空为 null")
    c = out.get("intent_class") or {}
    if out.get("no_business_intent"):
        want = None if intents else cs_intents.NO_INTENT
        if intents:
            problems.append("CS no_business_intent 为 true 时 intents 应为空")
        elif c.get("level1") != want or not cs_intents.valid(want, c.get("level2")):
            problems.append("CS 无业务诉求的会话 intent_class 应为 无业务意图 / 纯情绪·催单·辱骂·闲聊")
        return problems
    exp = cs_intents.make([(x.get("category"), x.get("subcategory")) for x in intents])
    if out.get("over_limit"):
        exp = dict(level1=cs_intents.MULTI, level2="多意图超限")
    if intents and (c.get("level1"), c.get("level2")) != (exp.get("level1"), exp.get("level2")):
        problems.append(f"CS intent_class 应为 {exp.get('level1')} / {exp.get('level2')}（按 intents 的个数和分类），现在是 {c.get('level1')} / {c.get('level2')}")
    return problems


def validate(std):
    """校验一条标准 JSON：结构（JSON Schema，含各任务 raw 的真实字段）+ 通用规则 + 多模态规则 MM1~MM7。返回问题列表，空 = 通过。"""
    problems = []
    try:
        import jsonschema
        v = jsonschema.Draft202012Validator(schema())
        for e in sorted(v.iter_errors(std), key=lambda e: list(e.absolute_path)):
            problems.append(f"{'/'.join(str(p) for p in e.absolute_path) or '(根)'}：{e.message}")
    except ImportError:
        problems += [f"缺少字段 {k}" for k in ("schema", "sample_id", "task", "modalities", "raw", "raw_hidden", "prelabel", "media", "perception",
                                               "reasoning", "output", "quality", "meta") if k not in std]
    raw = std.get("raw") or {}
    media = std.get("media") or []
    percs = std.get("perception") or []
    steps = (std.get("reasoning") or {}).get("steps") or []

    # 思维链形状
    if [s.get("stage") for s in steps] != STAGES:
        problems.append(f"思维链阶段必须是 {' → '.join(STAGES)}")
    n = _chars((std.get("reasoning") or {}).get("summary"))
    if not 80 <= n <= 200:
        problems.append(f"推理描述 {n} 字，要求 80~200 字")
    for s in steps[1:4]:
        if not s.get("evidence") and not any(it.get("evidence") for it in s.get("items") or []):
            problems.append(f"第 {s.get('no')} 步（{s.get('stage')}）没有写证据")
    task = std.get("task")
    rid_ok = (str((std.get("meta") or {}).get("source_record_id")) in sen_uk_candidates(raw) if task == "SEN"
              else str(record_id_of(task, raw)) == str((std.get("meta") or {}).get("source_record_id")))
    if task in RAW_ID and not rid_ok:
        problems.append(f"meta.source_record_id 应为 {record_id_of(task, raw)}（评论表 comment_uk，由 raw 的 scenic_id、channel、work_id、comment_id 算出）"
                        if task == "SEN" else f"meta.source_record_id 应等于 raw.{RAW_ID[task]}")

    # MM1 模态声明与媒体索引
    if std.get("modalities") != modalities_of(std):
        problems.append(f"MM1 modalities 应为 {modalities_of(std)}，现在是 {std.get('modalities')}")
    by_media = {}
    for m in media:
        if m.get("id") in by_media:
            problems.append(f"MM1 媒体 id 重复：{m.get('id')}")
        by_media[m.get("id")] = m
        for k in ("url_path", "text_path"):
            if m.get(k) and get_path(raw, m[k], _ABSENT) is _ABSENT:
                problems.append(f"MM1 媒体 {m.get('id')} 的 {k}「{m[k]}」在 raw 里取不到")
        if not m.get("url_path") and not m.get("text_path"):
            problems.append(f"MM1 媒体 {m.get('id')} 的 url_path、text_path 至少要有一个")

    # MM2 / MM3 / MM6 感知
    by_perc, covered = {}, set()
    cand_names = [c.get("name") for c in (std.get("prelabel") or {}).get("candidates") or [] if c.get("name")]
    for p in percs:
        pid = p.get("id")
        if pid in by_perc:
            problems.append(f"MM4 感知编号重复：{pid}")
        by_perc[pid] = p
        m = by_media.get(p.get("media"))
        if m is None:
            problems.append(f"MM2 感知 {pid} 引用的媒体 {p.get('media')} 不存在")
            continue
        covered.add(m["id"])
        problems += _region_problems(std, p, m)
        desc = str(p.get("desc") or "")
        hit = ASSERT_RE.search(desc)
        if hit:
            problems.append(f"MM6 感知 {pid} 出现无依据断言「{hit.group(0)}」")
        if p.get("aspect") != "文字标识":
            for nm in cand_names:
                if nm in desc or (len(_norm_name(nm)) >= 2 and _norm_name(nm) in desc):
                    problems.append(f"MM6 感知 {pid} 写了候选名「{nm}」：感知只写看到的，认名字放到推理里")
    for mid in by_media:
        if mid not in covered:
            problems.append(f"MM2 媒体 {mid} 没有任何感知：无关或失效也要写一条说明")

    # MM4 证据可追溯 / MM5 推理落地
    used = set()
    for s in steps:
        for e in list(s.get("evidence") or []) + [e for it in s.get("items") or [] for e in it.get("evidence") or []]:
            t, ref = e.get("type"), e.get("ref")
            if t == "perception":
                if ref not in by_perc:
                    problems.append(f"MM4 第 {s.get('no')} 步引用的感知 {ref} 不存在")
                used.add(ref)
            elif t in ("raw", "knowledge", "prelabel"):
                src = raw if t != "prelabel" else (std.get("prelabel") or {})
                val = get_path(src, ref, _ABSENT)
                if val is _ABSENT and t == "knowledge":  # raw 之外补充的资料（REC 的携程票种 knowledge.scenic_tickets）
                    val = get_path(std.get("knowledge") or {}, ref, _ABSENT)
                if val is _ABSENT:
                    problems.append(f"MM4 第 {s.get('no')} 步引用的 {t} 路径「{ref}」取不到" + _ref_hint(std, ref))
                elif not _quote_ok(val, e.get("quote")):
                    problems.append(f"MM4 第 {s.get('no')} 步引用 {ref} 的 quote「{e.get('quote')}」不是该处原文")
                elif t != "prelabel" and ref.split(".")[0].split("[")[0] in set(std.get("raw_hidden") or []):
                    problems.append(f"MM7 第 {s.get('no')} 步引用了不给模型看的字段 {ref}")
    for pid in by_perc:
        if pid not in used:
            problems.append(f"MM4 感知 {pid} 没有被推理引用")
    if media:
        for s in steps[:2]:
            if not any(e.get("type") == "perception" for e in s.get("evidence") or []):
                problems.append(f"MM5 第 {s.get('no')} 步（{s.get('stage')}）要引用感知：先看再想")

    # MM7 任务约束
    out = std.get("output") or {}
    if task == "IMG":
        rt, bd = out.get("result_type"), out.get("boundary") or "无"
        if rt not in IMG_BOUNDARY_RESULT.get(bd, {rt}):
            problems.append(f"MM7 IMG 边界「{bd}」时结果类型应为 {'/'.join(sorted(IMG_BOUNDARY_RESULT[bd]))}，现在是 {rt}（T1 边界与丢弃：遮挡 >60% 标无法判断，不硬给答案）")
        if rt == "unsure" and "信息不足" not in str((std.get("reasoning") or {}).get("summary") or ""):
            problems.append("MM7 IMG 无法判断时推理描述要写明「信息不足」")
    if task == "IMG" and out.get("result_type") == "match":
        grounded = [p for p in percs if p.get("aspect") in IMG_VERIFIABLE and "bbox" in (p.get("region") or {})]
        if len(grounded) < 2:
            problems.append("MM7 IMG 选中结果至少要 2 条带 bbox 的可验证视觉特征")
        last = steps[-1].get("content", "") if steps else ""
        if out.get("result") and out["result"] not in last and _norm_name(out["result"]) not in last:
            problems.append(f"MM7 结论步没有写出所选景区「{out['result']}」")
    if task == "SEN":
        problems += _sen_problems(raw, out)
    if task == "GE":
        exp = ge_expected_score(out)
        if exp is None and out.get("score") is not None:
            problems.append("GE 拒答或有维度无法判断时 score 应为 null（T3：给了无法判断就不打总分）")
        elif exp is not None and out.get("score") != exp:
            problems.append(f"GE 评分应为 {exp}（T3 评分口径，多维度取最低），现在是 {out.get('score')}")
        fa = out.get("fact_accuracy") or {}
        if (fa.get("value") == "错误") != bool(fa.get("errors")):
            problems.append("GE 事实准确性为「错误」时要列出 errors，没有错误点时不能判「错误」（知识库未收录的写进 not_judged）")
        for i, e in enumerate(fa.get("errors") or []):
            if not str(e.get("correct") or "").strip() or "未收录" in str(e.get("correct")):
                problems.append(f"GE errors[{i}] 要给出知识库里的正确信息；知识库没收录的说法不算错，写进 not_judged")
        if not re.match(r"^①事实[：:].+②逻辑[：:].+③合规[：:].+", str(out.get("comment") or ""), re.S) and not out.get("refused"):
            problems.append("GE 评语要固定三段：①事实 ②逻辑 ③合规")
    if task == "NAR":
        n = len(re.sub(r"\s", "", str(out.get("text") or "")))
        if out.get("char_count") != n:
            problems.append(f"NAR char_count 应为正文去空白后的字数 {n}")
        if out.get("char_limit") and n > out["char_limit"]:
            problems.append(f"NAR 正文 {n} 字，超过字数上限 {out['char_limit']}（篇幅是硬约束，超字数退回）")
    if task == "CS":
        problems += _cs_problems(out)
    if task == "REC":
        problems += _cot_problems(std)
    if task == "PRI":
        problems += _pri_problems(raw, out, steps)
        alias = [f"{a} → {b}" for a, b in PRI_ALIAS.items() if get_path(raw, a, _ABSENT) is not _ABSENT]
        if alias:
            problems.append("PRI raw 字段名按字段手册（对接版）写：" + "；".join(alias)
                            + "（客户导出的原始记录用 scripts/new_sample.py PRI 生成骨架会自动换名）")
    return problems



SEN_UNRELATED = "与景区无关"  # 客户 2026-12-07 定：不移除，整体情感默认中性
# 客户 2026-12-08 定：只有广告 / 推销 / 纯链接 / 引流才剔除（写回无效）；其余类别只是标记，不移除，照常写整体情感
SEN_REMOVE = ("广告/竞品引流",)
SEN_NEUTRAL = (SEN_UNRELATED, "只有评分无文字", "评论已删除")  # 不移除、看不出对景区的情感：默认中性
SEN_NO_POINTS = (*SEN_NEUTRAL, "纯情绪无实体", *SEN_REMOVE)  # 没有评价对象：不出实体和评价点


def _names_it(quote, value):
    """quote 里提到了这个地名：和 value 有连续两个字相同（天池很美 ↔ 天山天池、博格达雪山顶 ↔ 博格达雪山）。"""
    return any(value[i:i + 2] in quote for i in range(len(value) - 1)) if len(value) > 1 else value in quote


def _sen_problems(raw, out):
    """SEN 任务约束：码表（实体表 / 维度表）、剔除、关键词与归因、T4 情感与核心观点、图文一致。"""
    P = []
    content = str(raw.get("content") or "")
    has_img = bool(raw.get("image_list"))
    disc, senti = out.get("discard"), out.get("sentiment")
    ents, fbs = out.get("entities") or [], out.get("feedbacks") or []
    if disc in SEN_NO_POINTS and (fbs or ents):
        P.append(f"SEN {disc}的评论没有评价对象，不出实体和评价点")
    if disc in SEN_REMOVE:  # 只有广告 / 推销 / 纯链接 / 引流剔除：sentiment 为 null，写回无效
        if senti is not None:
            P.append(f"SEN 剔除（{disc}）的评论 sentiment 为 null（写回 sentiment_label「{sen_codes.INVALID_LABEL}」）")
    elif disc in SEN_NEUTRAL:
        if senti != "中性":
            P.append(f"SEN {disc}的评论不移除，sentiment 默认写「中性」（写回 sentiment_label 中性、sentiment_score 0），现在是 {senti}")
    elif senti is None:
        P.append(("SEN 正常标注" if disc in (None, "", "正常标注") else f"SEN {disc}的评论不移除（只有广告/推销/纯链接/引流才剔除）")
                 + "，要给整体情感（正面 / 中性 / 负面，按文字判断）")
    values = set()
    for i, e in enumerate(ents):
        if not sen_codes.entity_ok(e.get("type"), e.get("subtype")):
            P.append(f"SEN entities[{i}] 「{e.get('type')} / {e.get('subtype')}」不在实体标签表里"
                     + ("（景区地名 subtype 写 null）" if e.get("type") == sen_codes.PLACE else "（子类要属于该大类，具体人员 / 餐厅名称本期不标）"))
        if e.get("quote") and not _in_text(e["quote"], content):
            P.append(f"SEN entities[{i}].quote 不是评论原文片段")
        elif e.get("type") == sen_codes.PLACE and not _names_it(str(e.get("quote") or ""), str(e.get("value") or "")):
            P.append(f"SEN entities[{i}] 景区地名「{e.get('value')}」原文没提到（quote「{e.get('quote')}」里没有它的名字或简称）："
                     "只说「景色很美」「值得去」没点名的不出景区地名实体，评价点 entity 写 null")
        values.add(e.get("value"))
    seen = set()
    for i, f in enumerate(fbs):
        tag = f"SEN feedbacks[{i}]"
        if not sen_codes.dim_ok(f.get("dim1"), f.get("dim2"), f.get("dim3")):
            P.append(f"{tag} 维度「{f.get('dim1')} / {f.get('dim2')} / {f.get('dim3')}」不在评价维度表里")
        if f.get("entity") is not None and f["entity"] not in values:
            P.append(f"{tag}.entity「{f['entity']}」要是 entities 里的某个 value")
        kw = str(f.get("keyword") or "")
        if kw and not _in_text(kw, content):
            P.append(f"{tag}.keyword「{kw}」要从评论原文逐字摘出")
        if kw in seen:
            P.append(f"{tag}.keyword「{kw}」重复（keyword_tags 不重复）")
        seen.add(kw)
        if kw and f.get("reason") and kw not in str(f["reason"]) and str(f.get("keyword_norm") or "") not in str(f["reason"]):
            P.append(f"{tag}.reason 要说明为什么提取「{kw}」（写进 attribution_details，与关键词一一对应）")
        if (f.get("image_support") == "无图") == has_img:
            P.append(f"MM7 {tag}.image_support「{f.get('image_support')}」与配图情况不符："
                     + ("有配图不能写「无图」" if has_img else "没有配图只能写「无图」"))
        if f.get("quote") and not _in_text(f["quote"], content):
            P.append(f"{tag}.quote 不是评论原文片段")
        op = str(f.get("opinion") or "")
        if re.search(r"[。．.！!]$", op):
            P.append(f"{tag}.opinion 结尾不加句号（T4 核心观点）")
        rate = copy_rate(op, content)
        if rate > SEN_COPY_MAX:
            P.append(f"{tag}.opinion 与原文重合 {rate:.0%}，超过 {SEN_COPY_MAX:.0%}：要概括成「对象 + 评价点」，不复述原句（T4 核心观点）")
        if re.search(r"[？?]\s*$|吗\s*$", str(f.get("quote") or "")):
            P.append(f"{tag} 引的是疑问句：疑问句不算评价，不产出情感（T4 情感判定）")
    pols = {f.get("polarity") for f in fbs} - {"中性"}
    if len(pols) == 1 and senti is not None and senti != next(iter(pols)):
        P.append(f"SEN 评价点全是{next(iter(pols))}，整体情感却是{senti}")
    return P


def sen_writeback(out, needs_review=False):
    """标注结果 → 客户评论表的 AI 结果列（src_opinion_social_work_comment_di）。"""
    senti = out.get("sentiment")
    fbs = out.get("feedbacks") or []
    label, score = sen_codes.POLARITY.get(senti, (sen_codes.INVALID_LABEL, None))
    dims, norms = [], []
    for f in fbs:
        d = {"dim1": f["dim1"], "dim2": f["dim2"], "dim3": f.get("dim3") or "", "sentiment": sen_codes.POLARITY[f["polarity"]][1]}
        if d not in dims:
            dims.append(d)
        if f.get("keyword_norm") and f["keyword_norm"] not in norms:
            norms.append(f["keyword_norm"])
    ents = []
    for e in out.get("entities") or []:
        d = {"type": e["type"], "value": e["value"]}
        if e.get("subtype"):
            d["subtype"] = e["subtype"]
        if d not in ents:
            ents.append(d)
    J = lambda v: json.dumps(v, ensure_ascii=False) if v else None
    return {
        "sentiment_label": label,
        "sentiment_score": score,
        "dimension_tags": J(dims),
        "entity_tags": J(ents),
        "keyword_tags": J([f["keyword"] for f in fbs]),
        "aggregation_keyword_tags": J(norms),
        "attribution_details": J([{"word": f["keyword"], "reason": f["reason"]} for f in fbs]),
        "label_review_flag": sen_codes.FLAG_AI_REVIEW if needs_review else sen_codes.FLAG_AI_OK,
    }

def _cot_problems(std):
    """按 CoT 协议 v1.2 的任务（REC）：转成协议标注样本，跑协议的三层质检（结构、模板、任务规则），问题前面加任务代码。
    warn（如说明截断没上报）不算不通过。"""
    from workbench.services.labeling import cot
    try:
        errs, _ = cot.check(cot.from_standard(std))
    except (KeyError, TypeError, ValueError) as e:
        errs = [f"转成协议标注样本失败：{type(e).__name__}: {e}"]
    return [f"{std['task']} {e}" for e in errs]


def _hours(a, b):
    from datetime import datetime
    try:
        f = lambda v: datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")  # noqa: E731
        return (f(a) - f(b)).total_seconds() / 3600
    except (TypeError, ValueError):
        return None


# PRI 决策树（工作台定稿：客户文档只给了 T2 全文和 T1 / T3 的片段，客户确认按行业常规由我们定）。自上而下，命中即停。
# 水位 = (昨日累计 + 今日实时) / 总库存（按票数）；预测客流 = current_day_booking_count；距目标日 = target_date − snapshot_time 的日期差。
PRI_TREE = [
    ("T1", "超载风险：预测客流 > 日最大承载量 → 按溢价系数上调（同时提示限流 / 分时预约）", "上调"),
    ("T2", "旺季高水位：库存水位 > 80% 且是节假日，且不是户外景区遇恶劣天气 → 按溢价系数上调", "上调"),
    ("T3", "需求健康：库存水位 ≥ 60%（未命中 T1、T2）→ 维持，不追价", "维持"),
    ("T4", "滞销清库存：库存水位 < 30%、非节假日、距目标日 ≤ 7 天，且近 3 日日均 ≤ 近 7 日日均（需求没在回升）→ 按折扣系数下调", "下调"),
    ("T5", "其余 → 维持", "维持"),
]
PRI_BAD_WEATHER = re.compile(r"雨|雪|雷|暴|大风|沙尘|冰雹|台风|寒潮|高温|雾霾|预警")


def _days(a, b):
    from datetime import date
    try:
        f = lambda v: date.fromisoformat(str(v)[:10])  # noqa: E731
        return (f(a) - f(b)).days
    except (TypeError, ValueError):
        return None


def pri_branch(raw):
    """按 PRI_TREE 判定命中分支 → (rule_id, 动作, 逐支比对记录)。缺某一支要用的字段时该支记「跳过」，不算命中。"""
    b, rf, sup = raw.get("booking_data") or {}, raw.get("region_feature") or {}, raw.get("supply") or {}
    sold = (b.get("last_day_count") or 0) + (b.get("today_count") or 0)
    stock = b.get("total_stock_qty")
    w = sold / stock if stock else None
    fc, cap = raw.get("current_day_booking_count"), sup.get("max_capacity")
    holiday = rf.get("is_holiday") == "是"
    outdoor_bad = (raw.get("product") or {}).get("is_indoor") == "否" and bool(PRI_BAD_WEATHER.search(str(rf.get("tmp_info") or "")))
    d = _days(raw.get("target_date"), raw.get("snapshot_time"))
    r3, r7 = b.get("last_3_day_count"), b.get("last_7_day_count")
    ws = "—" if w is None else f"{w:.2%}"
    tests = [
        ("T1", None if fc is None or cap is None else fc > cap,
         f"预测 {fc}，缺日最大承载量" if cap is None else f"预测 {fc} {'>' if fc is not None and fc > cap else '≤'} 承载 {cap}"),
        ("T2", None if w is None else (w > 0.8 and holiday and not outdoor_bad),
         f"水位 {ws}，节假日 = {rf.get('is_holiday')}" + ("，户外恶劣天气" if outdoor_bad else "")),
        ("T3", None if w is None else w >= 0.6, f"水位 {ws}"),
        ("T4", None if w is None or d is None or r3 is None or r7 is None else (w < 0.3 and not holiday and d <= 7 and r3 <= r7),
         f"水位 {ws}，节假日 = {rf.get('is_holiday')}，" + ("缺快照时点、距目标日算不出" if d is None else f"距目标日 {d} 天")
         + f"，近 3 日 {r3} / 近 7 日 {r7}"),
        ("T5", True, "兜底"),
    ]
    trace = []
    for (rid, _, act), (_, hit, note) in zip(PRI_TREE, tests):
        if hit:
            trace.append(f"{rid}：{note} → 命中")
            return rid, act, trace
        trace.append(f"{rid}：{note} → {'跳过（缺字段）' if hit is None else '不命中'}")
    return "T5", "维持", trace


def pri_window(raw, cur):
    """建议价允许区间 = 限价区间 ∩ 限幅区间 → (下限, 上限, 生效的幅度上限, 说明)。
    限价（保底 / 最高）是硬约束，限幅（默认 0.5，距上次调价不足最小间隔时减半）是平滑约束；两者同时满足，区间为空就停标上报。
    客户文档两页的先后（先夹紧再限幅 / 先限幅再夹紧）只在区间为空时结果不同，这里两条都要满足，空就不出价。"""
    import math
    r = raw.get("pricing_rules") or {}
    cap = r.get("max_change_ratio") if r.get("max_change_ratio") is not None else 0.5
    notes = []
    gap = _hours(raw.get("snapshot_time"), r.get("last_adjust_time"))
    if gap is not None and r.get("min_interval_hours") is not None and gap < r["min_interval_hours"]:
        cap /= 2
        notes.append(f"距上次调价 {gap:.0f} 小时 < {r['min_interval_hours']} 小时 → 幅度上限减半为 {cap:g}")
    lo, hi = r.get("min_guaranteed_price"), r.get("max_guaranteed_price")
    down, up = math.ceil(round(cur * (1 - cap), 6)), math.floor(round(cur * (1 + cap), 6))
    a, b = max(down, lo) if lo is not None else down, min(up, hi) if hi is not None else up
    notes.append(f"允许区间 = 限价 [{lo}, {hi}] ∩ 限幅 [{down}, {up}] = [{a}, {b}]")
    return a, b, cap, notes


def pri_expected(raw, action):
    """PRI 计算口径：① 先算价：溢价 = 当前执行价 × 溢价系数，向下取整；折扣 = 当前执行价 × 折扣系数，向上取整；
    ② 夹进允许区间（限价 ∩ 限幅，见 pri_window）。当前执行价缺失时回落展示价（raw.pricing_rules.display_price，同一批不得混用）。
    返回 (建议价, 算式列表)；缺口径返回 (None, [])；限价与限幅冲突（区间为空）返回 (None, [… "冲突：…"])。"""
    import math
    r = raw.get("pricing_rules") or {}
    cur = r.get("cur_price") or r.get("display_price")
    coef = r.get("premium_coef") if action == "上调" else r.get("discount_coef") if action == "下调" else None
    if not cur or coef is None:
        return None, []
    x = round(cur * coef, 6)
    p = math.floor(x) if action == "上调" else math.ceil(x)
    calc = [f"计算价 = {'floor' if action == '上调' else 'ceil'}({cur:g} × {coef:g}) = {p}"]
    a, b, _, notes = pri_window(raw, cur)
    calc += notes
    if a > b:
        calc.append(f"冲突：限价区间与限幅区间不相交（当前价 {cur:g} 本身越界），停标上报")
        return None, calc
    q = min(b, max(a, p))
    calc.append(f"夹进区间 min({b}, max({a}, {p})) = {q}")
    return q, calc


PRI_ALIAS = {"channel_price": "supply.channel_prices", "pricing_rules.prev_change_date": "pricing_rules.last_adjust_time"}
# 停标上报时 raw 缺了就必须写进 missing 的口径：字段 → missing 里要出现的词
PRI_MUST_REPORT = {"cur_price": "执行价", "max_guaranteed_price": "最高限价", "premium_coef": "系数", "discount_coef": "系数",
                   "min_guaranteed_price": "保底", "min_interval_hours": "间隔", "last_adjust_time": "上次调价"}


def pri_raw(raw):
    """客户导出的 PRI 原始记录 → 字段手册（对接版）的字段：返回 (raw, 说明列表)。
    ① 顶层 channel_price[{channel_name, channel_price}] → supply.channel_prices{渠道名: 价格}（价格转数字）；
    ② pricing_rules.prev_change_date → pricing_rules.last_adjust_time；
    ③ 字段手册必填、记录里没有的字段补 null（如 region_feature.holiday_name）。取值一律不改。"""
    raw, notes = copy.deepcopy(raw), []
    cp = raw.pop("channel_price", None)
    if cp is not None:
        prices = {}
        for c in cp if isinstance(cp, list) else []:
            try:
                prices[str(c.get("channel_name"))] = float(c.get("channel_price"))
            except (TypeError, ValueError, AttributeError):
                notes.append(f"渠道价取不出数字，未带入：{c}")
        if prices:
            raw.setdefault("supply", {})["channel_prices"] = prices
        notes.append("channel_price → supply.channel_prices（字段手册名）")
    rules = raw.get("pricing_rules")
    if isinstance(rules, dict) and "prev_change_date" in rules:
        v = rules.pop("prev_change_date")
        if rules.get("last_adjust_time") is None:
            rules["last_adjust_time"] = v
        notes.append("pricing_rules.prev_change_date → pricing_rules.last_adjust_time（字段手册名）")
    sch = schema()["$defs"]["raw_pri"]
    for k in sch["required"]:
        if k not in raw:
            raw[k] = None
            notes.append(f"缺 {k}，补 null")
    for k, sub in sch["properties"].items():
        if isinstance(raw.get(k), dict):
            for kk in sub.get("required", []):
                if kk not in raw[k]:
                    raw[k][kk] = None
                    notes.append(f"缺 {k}.{kk}，补 null")
    return raw, notes


def _pri_problems(raw, out, steps=()):
    ps = []
    rules = raw.get("pricing_rules") or {}
    act = out.get("action")
    st = {s.get("no"): s for s in steps}
    s2, s3, s5 = (str((st.get(n) or {}).get("content") or "") for n in (2, 3, 5))
    if (raw.get("booking_data") or {}).get("today_count") is None and re.search(r"今日实时(预订|实时)?(量)?\s*[=＝:：]?\s*\d", s2):
        ps.append("PRI 第 2 步：raw 没有 booking_data.today_count（今日实时），不能拿 current_day_booking_count（那是预测客流）顶替；写「今日实时缺失，已售按昨日累计计」")
    rid_, _, trace_ = pri_branch(raw)
    if re.search(r"T[1-5]", s3):
        lack = [t.split("：")[0] for t in trace_ if t.split("：")[0] not in s3]
        if lack:
            ps.append(f"PRI 第 3 步决策树要逐支写到命中为止，缺 {'、'.join(lack)}（{'；'.join(trace_)}）")
    if not re.search(r"\d", str(out.get("reason") or "")):
        ps.append("PRI 判定理由要引用具体数字，不能写「感觉偏低」")
    snap, pred = raw.get("snapshot_time"), (raw.get("forecast") or {}).get("predict_time")
    gap = _hours(snap, pred)
    if gap is not None and gap < 0:
        ps.append(f"PRI 客流预测时间 {pred} 晚于快照时点 {snap}：用了 T+N 才有的信息（数据穿越）")
    if act == "停标上报":
        if out.get("suggest_price") is not None or out.get("rule_id"):
            ps.append("PRI 停标上报时 suggest_price、rule_id 应为 null")
        if not out.get("missing"):
            ps.append("PRI 停标上报要在 missing 里写缺的口径 / 字段")
        if not any(c.get("pass") is False for c in out.get("checks") or []):
            ps.append("PRI 停标上报的原因要写成不通过的检查（pass = false，如「当前执行价在限价区间内」「当前执行价为整数元」「一致性偏差 ≤ 5%」），checks 全通过却停标对不上")
        miss = "；".join(map(str, out.get("missing") or []))
        lack = sorted({w for k, w in PRI_MUST_REPORT.items() if rules.get(k) is None and w not in miss and k not in miss
                       and not (k == "cur_price" and rules.get("display_price") is not None)})
        if lack:
            ps.append(f"PRI 停标上报要把 raw 里缺的口径一起列进 missing（一次补齐）：缺 {'、'.join(lack)}")
        said = "；".join([miss] + [str(c.get("value") or "") for c in out.get("checks") or []])
        if rules.get("cur_price") is None and re.search(r"cur_price\s*=\s*0|当前执行价\s*=?\s*0(?![.\d]*[1-9])|缺失（0）", said):
            ps.append("PRI raw.pricing_rules.cur_price 是 null（缺失），不是 0：checks / missing 照 raw 写「cur_price = null」，不要写成 0")
        t5 = str((st.get(5) or {}).get("title") or "")
        if steps and ("停标" not in t5 or re.search(r"C[1-4]", t5)):
            ps.append(f"PRI 停标时第 5 步标题写「停标上报」，不写 C1~C4（现在是「{t5}」）")
        return ps
    cur, sug = out.get("current_price"), out.get("suggest_price")
    want_cur = rules.get("cur_price") or rules.get("display_price")
    if cur != want_cur:
        ps.append(f"PRI current_price 应等于当前执行价 raw.pricing_rules.cur_price（缺失时回落展示价 display_price）：{want_cur}")
    if not isinstance(sug, int):
        ps.append("PRI 建议价必须是整数元")
        return ps
    lo, hi = rules.get("min_guaranteed_price"), rules.get("max_guaranteed_price")
    if lo is not None and sug < lo or hi is not None and sug > hi:
        ps.append(f"PRI 建议价 {sug} 超出保底 {lo} ~ 封顶 {hi}")
    rid, tree_act, trace = pri_branch(raw)
    if out.get("rule_id") != rid:
        ps.append(f"PRI 决策树应命中 {rid}（{'；'.join(trace)}）")
    if cur:
        ratio = round((sug - cur) / cur, 4)
        if out.get("change_ratio") is None or abs(out["change_ratio"] - ratio) > 1e-3:
            ps.append(f"PRI change_ratio 应为 {ratio}")
        _, _, lim, _ = pri_window(raw, cur)
        if abs(ratio) > lim + 1e-9:
            ps.append(f"PRI 单次调幅 {ratio:.0%} 超过限幅 {lim:.0%}（距上次调价不足最小间隔时上限减半）")
        want = "上调" if sug > cur else "下调" if sug < cur else "维持"
        if act != want:
            ps.append(f"PRI action 应为「{want}」")
        if tree_act in ("上调", "下调") and out.get("rule_id") == rid:
            exp, calc = pri_expected(raw, tree_act)
            if exp is None and calc:
                ps.append(f"PRI {calc[-1]}")
            elif exp is not None and sug != exp:
                ps.append(f"PRI 建议价按计算口径应为 {exp}（{'；'.join(calc)}；溢价向下取整、折扣向上取整 → 夹进限价 ∩ 限幅区间，间隔不足上限减半）")
        elif tree_act == "维持" and out.get("rule_id") == rid and sug != cur:
            lo_, hi_ = rules.get("min_guaranteed_price"), rules.get("max_guaranteed_price")
            if cur != int(cur) or lo_ is not None and cur < lo_ or hi_ is not None and cur > hi_:
                ps.append(f"PRI 命中 {rid} 应维持原价，但当前价 {cur:g} 不是整数元或越出限价 [{lo_}, {hi_}]，维持不了 → 停标上报")
            else:
                ps.append(f"PRI 命中 {rid} 应维持原价 {cur}")
    ids = {c.get("id") for c in out.get("checks") or []}
    for c in ("C1", "C2", "C3", "C4"):
        if c not in ids:
            ps.append(f"PRI 合规自检缺 {c}")
    for c in out.get("checks") or []:
        if not re.search(r"\d", str(c.get("value") or "")):
            ps.append(f"PRI 自检 {c.get('id')} 要写数值，只写结论不算")
    return ps


GE_COLLAPSE = 4  # 「事实系统崩塌」：事实错误（中、高级）≥ 4 处（暂定，待客户确认；客户样例 3 处硬错评 2 分）


def ge_expected_score(out):
    """GE 评分口径（《标注规则 T3》评分与评语）：5 无瑕疵；4 仅措辞可优化（只有低级问题）；3 一处轻微错（1 处中级事实错，或逻辑不连贯、合规有风险）；
    2 多处事实错（≥2 处中 / 高级）或 1 处严重错（高级：年代 / 朝代等时代归属错误）；1 事实系统崩塌（≥ GE_COLLAPSE 处）或合规违规。
    多个维度同时命中取最低分。拒答、或任一维度「无法判断」时评分必须为 null，返回 None。"""
    fa, lg, cp = out.get("fact_accuracy") or {}, out.get("logic") or {}, out.get("compliance") or {}
    if out.get("refused") or "无法判断" in (fa.get("value"), lg.get("value"), cp.get("value")):
        return None
    sev = [e.get("severity") for e in fa.get("errors") or []]
    errs = [s for s in sev if s != "低"]
    score = 4 if "低" in sev else 5
    if len(errs) == 1 or lg.get("value") == "不连贯" or cp.get("value") == "有风险":
        score = min(score, 3)
    if len(errs) >= 2 or "高" in errs:
        score = min(score, 2)
    if len(errs) >= GE_COLLAPSE or cp.get("value") == "违规":
        score = 1
    return score


def mm_checks(std):
    """多模态规则逐条的通过情况，用于填 quality.checks。"""
    probs = validate(std)
    out = []
    for k, name in MM_RULES.items():
        hit = [p[4:] for p in probs if p.startswith(k + " ")]
        out.append({"rule": f"{k} {name}", "pass": not hit, **({"note": "；".join(hit)[:300]} if hit else {})})
    return out


# ---------------------------------------------------------------- 思维链文本（<think> / reasoning_content）
def _region_str(p, media_by_id=None, bbox="norm"):
    r = p.get("region") or {}
    bits = []
    if "time" in r:
        bits.append(f"{r['time'][0]}~{r['time'][1]}s")
    if "bbox" in r:
        b = r["bbox"]
        m = (media_by_id or {}).get(p.get("media")) or {}
        if bbox == "abs" and m.get("width") and m.get("height"):
            b = bbox_abs(b, m["width"], m["height"])
        bits.append(f"bbox[{','.join(str(v) for v in b)}]")
    if "char" in r:
        bits.append(f"char[{r['char'][0]},{r['char'][1]}]")
    return " ".join(bits) or "整体"


def _ev_text(e):
    t, ref, q = e.get("type"), e.get("ref"), e.get("quote")
    if t == "perception":
        return ref
    if t == "rule":
        return f"规则 {ref}"
    ref = f"prelabel.{ref}" if t == "prelabel" else ref
    return f"{ref}={q}" if q else ref


def render_cot(std, bbox="norm"):
    """感知 + 五步推理 → 一段文本（放进 <think> 或 reasoning_content）。步骤写法和《CoT 标注协议 v1.2》一致：
    【① 步骤名】→ 依据：路径=原文；… → 逐项判定「- 编号 名称（事实）：结论——理由（归因码）」→ 计算 / 自检 → 本步结论；最后【小结】。"""
    from workbench.services.labeling import cot
    media_by_id = {m["id"]: m for m in std.get("media") or []}
    lines = []
    if std.get("perception"):
        lines.append("【感知】")
        for p in std["perception"]:
            q = f"「{p['quote']}」" if p.get("quote") else ""
            clar = f"（{p['clarity']}）" if p.get("clarity") and p["clarity"] != "清晰" else ""
            lines.append(f"[{p['id']}] {p['media']}·{p['aspect']} {_region_str(p, media_by_id, bbox)}{q}：{p['desc']}{clar}")
    for s in std["reasoning"]["steps"]:
        body = cot.render_step({"no": s["no"], "name": s["title"], "evidence": [], "items": s.get("items") or [], "calc": s.get("calc"),
                                "conclusion": s["content"]}).split("\n")
        evs = [_ev_text(e) for e in s.get("evidence") or []]
        lines += body[:1] + (["依据：" + "；".join(dict.fromkeys(evs))] if evs else []) + body[1:]
    lines.append("【小结】" + std["reasoning"]["summary"])
    return "\n".join(lines)


# ---------------------------------------------------------------- 微调样本（导出时的最后一步序列化）
def _is_fetchable(url):
    return isinstance(url, str) and url.startswith(("http://", "https://", "data:"))


def _media_head(m):
    bits = [f"[{m['id']}]", m.get("role") or MEDIA_NAME.get(m["type"], m["type"])]
    if m.get("width"):
        bits.append(f"{m['width']}×{m.get('height')}")
    if m.get("duration_sec"):
        bits.append(f"{m['duration_sec']} 秒")
    if m.get("text_path"):
        bits.append(f"（文字在 {m['text_path']}）")
    return " ".join(str(b) for b in bits)


def user_parts(std, audio=True):
    """user 消息内容（OpenAI / 方舟 content parts）：媒体逐个「[id] 标签 + 媒体本身」，然后是原始记录（raw 去掉隐藏字段，字段原样）和预标。
    音频 / 语音 / 卡片的文字本来就在原始记录里，不另抄一份；audio=False 时不附音频文件（目标模型听不了音频时用转写）。"""
    parts = []

    def text(s):
        if parts and parts[-1]["type"] == "text":
            parts[-1]["text"] += "\n" + s
        else:
            parts.append({"type": "text", "text": s})

    for m in std.get("media") or []:
        text(_media_head(m))
        url = media_url(std, m)
        if m["type"] == "image" and url:
            parts.append({"type": "image_url", "image_url": {"url": url}})
        elif m["type"] == "video" and _is_fetchable(url):
            parts.append({"type": "video_url", "video_url": {"url": url}})
        elif m["type"] == "audio" and audio and _is_fetchable(url):
            parts.append({"type": "audio_url", "audio_url": {"url": url}})
    text("原始记录：" + json.dumps(model_view(std), ensure_ascii=False))
    if std.get("prelabel"):
        text("候选 / 预标：" + json.dumps(std["prelabel"], ensure_ascii=False))
    return parts


def _target(std, style, bbox="norm"):
    """模型要学的输出：(content, reasoning_content)。"""
    out = json.dumps(std["output"], ensure_ascii=False)
    if style == "think":
        return f"<think>\n{render_cot(std, bbox)}\n</think>\n<answer>\n{out}\n</answer>", None
    if style == "split":
        return out, render_cot(std, bbox)
    if style == "json":
        perc = copy.deepcopy(std.get("perception") or [])
        if bbox == "abs":
            mb = {m["id"]: m for m in std.get("media") or []}
            for p in perc:
                m = mb.get(p["media"]) or {}
                if "bbox" in p["region"] and m.get("width"):
                    p["region"]["bbox"] = bbox_abs(p["region"]["bbox"], m["width"], m["height"])
        return json.dumps({"perception": perc, "reasoning": std["reasoning"], "output": std["output"]}, ensure_ascii=False), None
    raise ValueError(f"未知 style：{style}（think / split / json）")


def answer_json(content):
    """训练样本 assistant.content → 标注结果 JSON：取 <answer>…</answer>；没有标签的（field / split 模式）整段就是 JSON。"""
    m = re.search(r"<answer>\s*(.*?)\s*</answer>", content, re.S)
    return json.loads(m.group(1) if m else content)


def _cot_messages(std, style):
    from workbench.services.labeling import cot
    return cot.render_train(cot.from_standard(std), "inline" if style == "think" else "field")["messages"]


def to_sft(std, style="think", audio=True, bbox="norm"):
    """标准 JSON → 对话微调样本（OpenAI / 方舟 messages）。五个任务转换方式一样，quality、meta 不进样本。
    style：think（默认）= assistant 输出 <think>感知 + 五步推理</think><answer>结果 JSON</answer>（REC 按 CoT 协议 v1.2 的 inline 渲染）；
           split = reasoning_content 放思维链、content 只放结果 JSON（方舟 / DeepSeek 风格）；
           json  = assistant 输出 {perception, reasoning, output}（结构化思维链，适合要程序解析中间过程的场景）。
    bbox：norm = 0~1000 归一化（默认）；abs = 换算成像素坐标（需要 media 有 width / height）。"""
    task = std["task"]
    if task in COT_TASKS and style in ("think", "split"):  # 按 CoT 协议 v1.2 渲染（任务自己的系统提示、input 原样、<think> + <answer>）
        return {"id": std["sample_id"], "task": task, "modalities": std.get("modalities") or [], "messages": _cot_messages(std, style)}
    content, reasoning = _target(std, style, bbox)
    asst = {"role": "assistant", "content": content}
    if reasoning is not None:
        asst["reasoning_content"] = reasoning
    return {"id": std["sample_id"], "task": task, "modalities": std.get("modalities") or [], "messages": [
        {"role": "system", "content": SFT_SYSTEM_HEAD + SFT_SYSTEM_TAIL[style] + "\n" + SFT_SYSTEM_TASK[task]},
        {"role": "user", "content": user_parts(std, audio=audio)},
        asst]}


def to_swift(std, style="think", audio=True, bbox="norm"):
    """标准 JSON → ms-swift / LLaMA-Factory 多模态格式：文本里用 <image> <audio> <video> 占位，媒体链接放 images / audios / videos。"""
    if style not in ("think", "json"):
        raise ValueError("to_swift 只支持 style=think / json")
    if std["task"] in COT_TASKS and style == "think":
        return {"id": std["sample_id"], "task": std["task"], "messages": _cot_messages(std, style)}
    lines, extra = [], {"images": [], "audios": [], "videos": []}
    for p in user_parts(std, audio=audio):
        if p["type"] == "text":
            lines.append(p["text"])
        else:
            kind = p["type"].split("_")[0]
            lines.append(f"<{kind}>")
            extra[kind + "s"].append(p[p["type"]]["url"])
    content, _ = _target(std, style, bbox)
    row = {"id": std["sample_id"], "task": std["task"], "messages": [
        {"role": "system", "content": SFT_SYSTEM_HEAD + SFT_SYSTEM_TAIL[style] + "\n" + SFT_SYSTEM_TASK[std["task"]]},
        {"role": "user", "content": "\n".join(lines)},
        {"role": "assistant", "content": content}]}
    row.update({k: v for k, v in extra.items() if v})
    return row



def to_sharegpt(std, audio=True, bbox="norm"):
    """标准 JSON → ShareGPT 格式（LLaMA-Factory formatting=sharegpt 直接读）：{system, conversations[{from: human/gpt, value}], images…}。
    内容与 to_swift(think) 相同（<image> 占位、<think> + <answer>），只换外层字段名。"""
    row = to_swift(std, "think", audio=audio, bbox=bbox)
    msgs = row.pop("messages")
    out = {"id": row.pop("id"), "task": row.pop("task")}
    sys_ = [m["content"] for m in msgs if m["role"] == "system"]
    if sys_:
        out["system"] = sys_[0]
    out["conversations"] = [{"from": "human" if m["role"] == "user" else "gpt", "value": m["content"]} for m in msgs if m["role"] != "system"]
    out.update(row)  # images / audios / videos
    return out


def to_alpaca(std, audio=True, bbox="norm"):
    """标准 JSON → Alpaca 格式（单轮指令：{system, instruction, input, output, images…}，LLaMA-Factory formatting=alpaca 直接读）。"""
    row = to_sharegpt(std, audio=audio, bbox=bbox)
    conv = row.pop("conversations")
    return {"id": row.pop("id"), "task": row.pop("task"), **({"system": row.pop("system")} if "system" in row else {}),
            "instruction": conv[0]["value"], "input": "", "output": conv[-1]["value"], **row}


TRAIN_STYLES = {"think": to_sft, "split": to_sft, "json": to_sft, "swift": to_swift, "sharegpt": to_sharegpt, "alpaca": to_alpaca}


def to_train(std, style="think"):
    """标准 JSON → 一条微调样本。style：think / split / json（messages）、swift（ms-swift）、sharegpt、alpaca。"""
    if style in ("think", "split", "json"):
        return to_sft(std, style)
    if style == "swift":
        return to_swift(std, "think")
    return TRAIN_STYLES[style](std)

# ---------------------------------------------------------------- 景点图像识别：现有结果（四张表拼好的完整结构）→ 标准 JSON
IMG_HIDDEN = ["record_id", "poi_id", "poi_name", "scenic_id", "scenic_name", "lon", "lat", "province", "city", "district", "total_count", "review_id"]


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def img_raw(img):
    """图片交付表一行（ods_prd_poi_image_di 的字段）。rec['image'] 里没有的字段为 null。"""
    return {"record_id": img["record_id"], "poi_id": _int(img.get("poi_id")), "poi_name": img.get("poi_name"),
            "scenic_id": img["scenic_id"], "scenic_name": img.get("scenic_name"), "image_url": img["image_url"],
            "lon": img.get("lon"), "lat": img.get("lat"), "province": img.get("province"), "city": img.get("city"), "district": img.get("district"),
            "total_count": _int(img.get("total_count")), "review_id": _int(img.get("review_id")), "image_id": int(img["image_id"]),
            "width": _int(img.get("image_width") or img.get("width")), "height": _int(img.get("image_height") or img.get("height")),
            "collect_time": img.get("collect_time"), "data_source": img.get("data_source"), "is_modified": _int(img.get("is_modified"))}


def from_img_record(rec, run_id=None):
    """img_label.assemble() 的结果 → ai-label/2.0。
    图特征 → 感知层（带 bbox 的成为可定位感知；img_label_v1 的旧数据没有 bbox，记成 whole，校验会报 MM7、转为需复核）。
    T1 的 5 步按统一阶段归并：观察 = 主体形态 + 环境光线；提取 = 材质结构 + 其余图特征；对照 = 3 个候选；排除 = 逐一排除；结论。"""
    st = {s["step"]: s["text"] for s in rec["reasoning"]["steps"]}
    feats, cands, img = rec["features"], rec["candidates"], rec["image"]
    lb, q, src = rec["label"], rec["quality"], rec["source"]
    perception = []
    for i, f in enumerate(feats, 1):
        bb = f.get("bbox")
        perception.append({"id": f"p{i}", "media": "img1", "aspect": f["type"], "desc": f["desc"],
                           "region": {"bbox": bb} if bb and f["type"] != "环境光线" else {"whole": True}, "clarity": "清晰"})
    if not perception:  # 预检判无效、没调模型：也要说明图怎么了
        perception.append({"id": "p1", "media": "img1", "aspect": "画面质量", "desc": f"预检：{q.get('precheck') or '无可用特征'}",
                           "region": {"whole": True}, "clarity": "模糊"})
    first = {"主体形态", "环境光线", "画面质量"}
    ev = lambda ps: [{"type": "perception", "ref": p["id"]} for p in ps]  # noqa: E731
    p1 = [p for p in perception if p["aspect"] in first] or perception[:1]
    p2 = [p for p in perception if p not in p1] or perception[:1]
    ci = {c["no"]: i for i, c in enumerate(cands)}
    steps = [
        dict(no=1, stage="观察", title="主体形态与环境光线", content=" ".join(x for x in (st.get("主体形态"), st.get("环境光线")) if x) or lb["result"],
             evidence=ev(p1)),
        dict(no=2, stage="提取", title="可验证视觉特征", content=st.get("材质结构") or "；".join(f"{p['aspect']}：{p['desc']}" for p in p2),
             evidence=ev(p2)),
        dict(no=3, stage="对照", title="逐个对照 3 个候选", content="；".join(f"{c['no']} {c['scenic_name']}：{c['reason'] or '—'}" for c in cands),
             evidence=[{"type": "prelabel", "ref": f"candidates[{ci[c['no']]}]"} for c in cands]),
        dict(no=4, stage="排除", title="排除干扰项、检查边界", content=st.get("逐一排除") or "—",
             evidence=[{"type": "prelabel", "ref": f"candidates[{ci[c['no']]}].name", "quote": c["scenic_name"]} for c in cands
                       if c["decision"] in ("排除", "无法区分", "不符")]
             + [{"type": "rule", "ref": "T1-推理描述(4)", "quote": "每条排除都要带理由，逐个点名"}]),
        dict(no=5, stage="结论", title="标注结果", content=st.get("结论") or lb["result"],
             evidence=[{"type": "rule", "ref": "T1-边界与丢弃", "quote": f"边界情况：{lb['boundary'] or '无'}"}]),
    ]
    raw = img_raw(img)
    media = {"id": "img1", "type": "image", "role": "待识别图片（游客点评图）", "url_path": "image_url", "text_path": None}
    if raw["width"] and raw["height"]:
        media.update(width=raw["width"], height=raw["height"])
    std = {
        "schema": SCHEMA_VERSION, "sample_id": rec["label_task_id"], "task": "IMG", "task_name": TASK_NAME["IMG"],
        "modalities": ["image", "text"], "raw": raw, "raw_hidden": IMG_HIDDEN,
        "prelabel": {"candidates": [{"no": c["no"], "scenic_id": c["scenic_id"], "name": c["scenic_name"],
                                     "region": f"{c['province'] or ''}{c['city'] if c['city'] != c['province'] else ''}",
                                     "main_type": c.get("main_type"), "sub_type": c.get("sub_type"), "core": c.get("core"), "desc": c.get("desc")}
                                    for c in cands]},
        "media": [media],
        "perception": perception,
        "reasoning": {"steps": steps, "summary": rec["reasoning"]["text"] or lb["result"]},
        "output": {"result_type": lb["result_type"], "result": lb["result"], "candidate_no": lb["candidate_no"],
                   "candidates": [{"no": c["no"], "decision": c["decision"] or "不符", "reason": c["reason"] or "—"} for c in cands],
                   "boundary": lb["boundary"] or "无"},
        "quality": {"needs_review": bool(q["needs_review"]), "flags": list(q["check_flags"]), "checks": []},
        "meta": {"dataset": "img_label", "model": src.get("model") or "", "prompt_version": src.get("prompt_version") or "",
                 "labeled_at": src.get("labeled_at") or "",
                 **({"confidence": lb["confidence"]} if lb.get("confidence") is not None else {}),
                 "watermark": {"dataset": "img_label", "key": rec["label_task_id"],
                               "run_id": run_id or ((src.get("watermark") or {}).get("run_id") or "")},
                 "source_record_id": img["record_id"], "origin": "真实",
                 **({"tags": [lb["boundary"]]} if lb.get("boundary") and lb["boundary"] != "无" else {})},
    }
    checks = [{"rule": "T1 规则检查（字数、特征、逐个排除、图外知识、无依据断言）", "pass": not q["check_flags"]},
              {"rule": "选中项与图片来源景区一致", "pass": lb["is_consistent"] in (1, True, None),
               **({"note": "非选中结果不比对"} if lb["is_consistent"] is None else {})}]
    mm = mm_checks(std)
    std["quality"]["checks"] = checks + mm
    if not all(c["pass"] for c in mm):
        std["quality"]["needs_review"] = True
        std["quality"]["flags"] += [f"{c['rule']}：{c.get('note', '')}" for c in mm if not c["pass"]]
    return std


# ---------------------------------------------------------------- SEN：客户评论表一行 → raw
# raw 只留评论本身（客户 2026-12-07 定）：景区、渠道、作品、评论层级与 ID、配图 / 视频、IP 属地、正文、点赞 / 回复数、
# 文本已有的 AI 标注列（sentiment_label、sentiment_score、dimension_tags、entity_tags、keyword_tags；评论文本的情感、维度、实体、关键词
# 已由 AI 提取；sentiment_label 正向 / 中性 / 负向（/ 无效）、sentiment_score 1 / 0 / -1 是单值，三个 *_tags 是数组、表里没值为 []）、发布时间。表自增 id、comment_uk、评论人、extra_content、采集信息、mark_word_tags 都不进 raw；
# comment_uk 由 scenic_id、channel、work_id、comment_id 算出，写在 meta.source_record_id。
# SEN 以已有标注为起点：模型看评论（和配图）逐条核对，符合 T4 的沿用、错漏的改正、补图证（T4-已有标注）；标完由 sen_table_check 对比改了什么。
SEN_TABLE_LABEL_COLS = ["sentiment_label", "sentiment_score", "dimension_tags", "entity_tags", "keyword_tags"]
SEN_RAW_COLS = ["scenic_id", "scenic_name", "channel", "work_id", "comment_level", "comment_parent_id", "comment_id", "root_comment_id",
                "image_list", "video_list", "location", "content", "likes", "sub_comment_count", *SEN_TABLE_LABEL_COLS, "publish_time"]
SEN_FETCH_COLS = [*SEN_RAW_COLS, "comment_uk", "id", "label_review_flag", "aggregation_keyword_tags", "attribution_details"]
# 标注时从表里取的列：comment_uk 写回 / 去重、id 分页、flag 判断已有标注是不是 AI 写的；flag 和后两列连同 5 个标注列存一份写回前的原值备份（清理时还原），都不进 raw
SEN_JSON_COLS = ("image_list", "video_list", "dimension_tags", "entity_tags", "keyword_tags")
SEN_HIDDEN = []  # raw 里没有隐私 / 运维字段，全部给模型看
SEN_EXTRA_HIDDEN = ("user_avatar", "detail_url")  # 评论表 extra_content 里的头像、详情链接：隐私（语料阅览、迁移时去掉；extra_content 不进 raw）


def record_id_of(task, raw):
    """样本对应的原始记录 ID（meta.source_record_id 要等于它）。SEN 的 raw 不带 comment_uk，按 scenic_id、channel、work_id、comment_id 算（与表的生成列一致）。"""
    raw = raw or {}
    if task == "SEN" and not raw.get("comment_uk"):
        return sen_uk(raw)
    return raw.get(RAW_ID[task])


def sen_comment_uk(scenic_id, channel, work_id, comment_id):
    """与表里的生成列一致：md5(concat_ws(char(31), scenic_id, channel, work_id, comment_id))。
    concat_ws 跳过 NULL（空串不跳），所以 None 不参与拼接：表里 work_id 为 NULL 的行和为 '' 的行键不同。"""
    import hashlib
    return hashlib.md5("\x1f".join(str(v) for v in (scenic_id, channel, work_id, comment_id) if v is not None).encode("utf-8")).hexdigest()


def sen_row_uk(row):
    """评论表一行（导出的原始行，NULL 还是 None）的 comment_uk：表里有就用表里的，没有按生成列算。"""
    return row.get("comment_uk") or sen_comment_uk(row.get("scenic_id"), row.get("channel"), row.get("work_id"), row.get("comment_id"))


def sen_uk_candidates(raw):
    """raw 能对上的 comment_uk：raw 里表的 NULL 已变成 ''，分不出原来是 NULL 还是空串，两种都算（校验 source_record_id 用）。"""
    import itertools
    ks = ("scenic_id", "channel", "work_id", "comment_id")
    vals = [raw.get(k) for k in ks]
    opts = [[v] + ([None] if v in ("", None) else []) for v in vals]
    return {sen_comment_uk(*c) for c in itertools.product(*opts)}


def _json_col(v):
    if v is None or isinstance(v, (list, dict)):
        return v
    s = str(v).strip()
    if not s or s in ("null", "\\N"):
        return None
    try:
        return json.loads(s)
    except ValueError:
        return None


def sen_raw(row):
    """评论表一行（dict）→ raw_sen：只取 SEN_RAW_COLS（其余列丢掉）；JSON 列解析、时间转字符串；
    sentiment_label 取单值字符串（正向 / 中性 / 负向 / 无效），sentiment_score 取整数（1 / 0 / -1），表里没值为 null；
    image_list、video_list、dimension_tags、entity_tags、keyword_tags：JSON 文本解析成数组，表里没值的一律为 []。"""
    r = {}
    for k in SEN_RAW_COLS:
        v = row.get(k)
        if k in SEN_TABLE_LABEL_COLS:
            if k == "sentiment_score":
                try:
                    v = None if v in (None, "", "\\N", [], "[]") else int(float(v))
                except (TypeError, ValueError):
                    v = None
            elif k == "sentiment_label":
                v = None if v in (None, "", "\\N", [], "[]") else str(v).strip()
            else:
                v = _json_col(v)
                v = v if isinstance(v, list) else []
        elif k in SEN_JSON_COLS:  # image_list / video_list：表里没值（NULL、空串、\N）一律为 []
            v = _json_col(v)
            if v is not None and not isinstance(v, list):
                v = [v]
            v = [x if isinstance(x, str) else (x.get("url") or x.get("src") or "") for x in v or []]
            v = [x for x in v if x]
        elif k == "publish_time":
            v = str(v)[:19] if v else None
        elif k in ("likes", "sub_comment_count"):
            v = _int(v)
        elif v is None and k != "content":
            v = ""
        r[k] = v
    r["content"] = str(r.get("content") or "")
    return r


def sen_table_check(std):
    """表里已有的标注（raw 的 sentiment_label…keyword_tags）和本次 output 逐项对比 → 一条 quality.checks；表里没有标注时返回 None。
    记录模型在已有标注上改了什么：pass = 整体情感一致，不一致不算校验不过、不触发复核。"""
    raw = std.get("raw") or {}
    if all(raw.get(c) in (None, [], "") for c in SEN_TABLE_LABEL_COLS):
        return None
    ours = sen_writeback(std.get("output") or {})

    def lst(v):
        if isinstance(v, str):
            v = _json_col(v)
        return v if isinstance(v, list) else []

    def dims(v):
        return {"/".join(str(d.get(k) or "") for k in ("dim1", "dim2", "dim3")).rstrip("/") + f"({d.get('sentiment')})"
                for d in lst(v) if isinstance(d, dict)}

    def ents(v):
        return {f"{e.get('type')}:{e.get('value')}" for e in lst(v) if isinstance(e, dict)}

    def kws(v):
        return {str(k) for k in lst(v)}

    def cmp(name, a, b):
        if not a and not b:
            return f"{name}：都为空"
        same, only_t, only_o = a & b, sorted(a - b), sorted(b - a)
        t = f"{name}：一致 {len(same)}/{len(a | b)}"
        if only_t:
            t += "，表里有本次没有「" + "、".join(only_t[:5]) + "」"
        if only_o:
            t += "，本次新增「" + "、".join(only_o[:5]) + "」"
        return t

    t_lab, o_lab = raw.get("sentiment_label") or None, ours["sentiment_label"]  # 表里没值为 null
    same = t_lab == o_lab
    note = "；".join([f"整体情感：表里「{t_lab or '空'}」{'=' if same else '≠'}本次「{o_lab or '空'}」",
                      cmp("维度", dims(raw.get("dimension_tags")), dims(ours["dimension_tags"])),
                      cmp("实体", ents(raw.get("entity_tags")), ents(ours["entity_tags"])),
                      cmp("关键词", kws(raw.get("keyword_tags")), kws(ours["keyword_tags"]))])
    return {"rule": "与表里原标注对比（sentiment_label / dimension_tags / entity_tags / keyword_tags：沿用与改动）", "pass": same, "note": note}


def sen_uk(raw):
    """raw 对应的评论唯一键（和评论表的 comment_uk 生成列一致；raw 里的 '' 当空串算，原值是 NULL 的要用 sen_row_uk 从原始行算）。"""
    return sen_comment_uk(raw.get("scenic_id"), raw.get("channel"), raw.get("work_id"), raw.get("comment_id"))
