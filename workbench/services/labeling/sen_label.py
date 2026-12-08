"""业务层 · SEN 游客反馈情感：直接读客户评论表（src_opinion_social_work_comment_di），大模型看图 + 文字标注，
思维链（ai-label/2.0 标准 JSON）存思维链表（dataset = sen_label），标注结果写回评论表同一行的 AI 结果列。

    取数：按景区 / 渠道 / 发布日期 / 范围（未标注 flag 0；AI 需复核 flag 6；AI 已标 4、6 全部重标）选行，
          人工复核过的（label_review_flag 1 / 2 / 3 / 5）永远不选、不改、不清。
    标注：一行 → raw（standard.sen_raw：只留评论本身 20 个字段，JSON 列解析；文本已有的 AI 标注列给模型作起点核对修正）；
          回复类评论的上级评论只放进提示词作背景（不进 raw）；
          配图前 MAX_IMAGES 张下载后送看图模型，链接失效的也进媒体（感知写「画面质量」）；正文为空、没有配图的不调模型，
          直接标「只有评分无文字」。模型输出过 standard.validate，不通过带着问题重写（retry 次），取问题最少的一版。
    写回：standard.sen_writeback → sentiment_label / sentiment_score / dimension_tags / entity_tags / keyword_tags /
          aggregation_keyword_tags / attribution_details / label_review_flag（校验通过 4；需复核或校验不过 6）。
          调用失败的不写回（flag 还是 0，下次再跑）。标完把表里原有标注（raw 里保留的那份）和本次结果对比，写进 quality.checks 供分析。
"""
import copy
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

from workbench.config import settings
from workbench.services.labeling import cot_gen, sen_codes, standard

DATASET = standard.DATASET["SEN"]
PROMPT_VERSION = "sen_label_v6"  # v6：景区地名实体要原文点了名（名字或简称），没点名的不出、评价点 entity 写 null； v5：只有广告/推销/纯链接/引流剔除，纯情绪无实体等其余类别都不移除、照常判情感； v4：与景区无关不移除、整体情感默认中性； v3：文本已有 AI 标注给模型作起点核对修正；补齐 T4 文档的拆分、指代、期望式、条件句、推荐劝阻、限定词等条款
# v2：剔除口径写细：纯表情 / 符号归「纯情绪无实体」，只有链接 / 联系方式归「广告/竞品引流」（剔除取值以字段手册为准，不新增）
MAX_IMAGES = 4  # 一条评论最多送几张图（其余只留在 raw）
DEFAULTS = dict(scenic="", channel="", date_from="", date_to="", scope="todo", limit=50, workers=3, retry=1, ai_model="", relabel=False)
# relabel：工作台之前（任何任务）标过的也重标。默认 False：有思维链的跳过、沿用已有结果，不重复调模型；
# 「按旧口径剔除的重标」本身就是要重标工作台标过的，不看这个开关
SCOPES = {"todo": "新评论：还没标过的（flag 0）", "review": "复核件重标：AI 拿不准的（flag 6）", "redo": "全部重标：AI 标过的（flag 4、6）",
          "discarded": "口径修正：旧规则标成剔除的"}
# 新建任务时下拉里每个范围下面那行说明（页面上的 ⓘ 也用它）
SCOPE_DESC = {"todo": "评论表里还没有 AI 标注的新评论，第一次标",
              "review": "flag 6 的：客户自己 AI 标成需复核的 + 工作台之前标成需复核的；工作台标过的（思维链表有记录）默认跳过，只标客户的",
              "redo": "flag 4、6 的：客户自己 AI 标的 + 工作台之前标的；工作台标过的（思维链表有记录）默认跳过，只标客户的",
              "discarded": "工作台用旧规则（12-08 前）标成「纯情绪无实体」等剔除类别的，按新规则（只剔除广告）重标"}
# flag 4 / 6 是评论表自己的字段：客户 AI 标的、工作台写回的都是 4 / 6，单看 flag 分不出来。
# 区分靠思维链表 dwd_ai_cot_label_di：工作台标过的每一条都记了 comment_uk（record_id）和任务批次（run_id），客户自己 AI 标的没有记录。
# 口径改过（2026-12-08 只有广告引流才剔除）：工作台用旧版提示词标成剔除类别（纯情绪无实体等）的，按新口径重标；用当前版本标过的不再选
# flag 4 / 6 也包括客户自己的 AI 已经标过的行：重标时已有标注照表取，写回前的原值备份在思维链表里，清理时原样还原
SCOPE_FLAGS = {"todo": (sen_codes.FLAG_NONE,), "review": (sen_codes.FLAG_AI_REVIEW,), "redo": (sen_codes.FLAG_AI_OK, sen_codes.FLAG_AI_REVIEW),
               "discarded": (sen_codes.FLAG_AI_OK, sen_codes.FLAG_AI_REVIEW)}
AI_COLS = ["sentiment_label", "sentiment_score", "dimension_tags", "entity_tags", "keyword_tags", "aggregation_keyword_tags", "attribution_details"]
EXAMPLE_ID = "senl_ctrip_684170023_v1"  # 提示词里的示例：图文评论，感知 + 推理 + 结果都有

# 《标注规则 T4》里和本任务有关的条款（编号即推理里 rule 证据的 ref）
RULES = """T4-剔除 只有「广告/竞品引流」（推销、纯链接、联系方式拉客引流）剔除：sentiment 写 null（写回无效），不出实体和评价点。其余类别（纯情绪无实体、与景区无关、评论已删除、只有评分无文字、多景区串味、外语评论）都只是标记类别，不移除，照常给整体情感
T4-剔除(1) 与景区无关（评的是酒店、外地餐馆、别的城市等，没有这个景区的景点、设施、服务）：不移除，discard 写「与景区无关」，sentiment 默认「中性」（写回 中性 / 0），不出实体和评价点；只要评了景区里的任何一项，就按正常标注只标景区那部分
T4-剔除(2) 广告/竞品引流：推销商品或服务、代购代订、刷单返现、「加微信 / 私信领优惠」、给别的景区或商家拉客；有对景区的真实体验、顺带提到联系方式的不算
T4-剔除(3) 纯情绪无实体：只有总评、没有具体对象（「非常值得」「好」「垃圾」「推荐」，或只有表情 / 颜文字 / [微笑] 这类表情代码 / 符号）：不移除，discard 写「纯情绪无实体」，sentiment 按文字（表情）表达的情绪判（「非常值得」→ 正面、「垃圾」→ 负面、看不出倾向 → 中性），不出实体和评价点。笔误、谐音不影响判断（「非常NG值得」读作「非常值得」→ 正面）
T4-剔除(4) 只有链接 / 联系方式 → 剔除为「广告/竞品引流」：正文主要是网址、二维码、口令，或电话 / 微信 / QQ 号，没有对景区的评价；有评价、只是附了一个链接的照常标注
T4-剔除(5) 评论已删除、只有评分无文字：不移除，sentiment 写「中性」，不出实体和评价点；多景区串味：不移除，只标本景区那部分；外语评论：不移除，按意思判情感，能对上码表的照常出实体和评价点（keyword 仍从原文逐字摘）
T4-实体识别(1) 同义词归一到实体标签表（区间车 → 观光车；洗手间 → 厕所）；景区、山峰、湖泊等专名记 景区地名
T4-实体识别(2) 只出现、没被评价的实体（出游类型、时间、上山方式）也进 entities，但不出评价点
T4-情感判定(1) 三值：正面 / 中性 / 负面，不设混合；有褒有贬拆成对立条目
T4-情感判定(2) 纯事实陈述（用时、路线）不给褒贬，记中性
T4-情感判定(3) 反讽按真实意思判；疑问句不算评价，不出情感
T4-情感判定(4) 评分不作为依据，必须独立判断文本情感
T4-抽取粒度 一条评论最多 5 个评价点；一条 = 一个对象的一个维度
T4-抽取粒度(2) 同一维度内多条相近表达合并 1 条
T4-关键词 keyword 从原文逐字摘出（2~12 字的短语），不重复；keyword_norm 是同义合并后的标准说法；reason 说明为什么提这个关键词
T4-核心观点(1)(2) 含对象 + 评价点，10~30 字，不加句号，不照抄原句
T4-多模态(1) 情感以文字为准，图只作佐证；图文矛盾以文字为准并写明
T4-多模态(2) 不单凭图片新增情感
T4-多模态(3) 图中能定位到支持区域记佐证，有图但无关记无关，图文相反记矛盾；没有配图记无图
T4-会话 回复类评论（level_2 及以下）的上级评论只用来理解指代，只标这条自己的内容
T4-抽取粒度(3) 同一维度情感相反必须拆 2 条；一条只覆盖 1 个维度，禁止跨维度合并（「演出和门票都不行」拆 2 条）
T4-实体识别(3) 只认码表内实体：码表外的对象不标、不新造
T4-实体识别(4) 具体人员先归岗位再定维度：能判断岗位（导游、检票员、保安、司机…）按 工作人员/岗位 标；判断不了岗位的具体人员、店铺 / 品牌名（餐饮商品/餐厅名称）本期不标实体，评价点照出、entity 写 null
T4-实体识别(6) 景区地名要原文点了名（全称或简称，如「天池」「八大处」）才出：只说「景色很美」「值得去」「环境优美」没点名的，不按 raw.scenic_name 补景区地名实体，评价点 entity 写 null；entity 的 quote 写原文里提到它的短片段（含名字），不要拿整句凑
T4-实体识别(5) 指代消解：「那个东西太脏了」这类找不到所指对象（上级评论里也没有）的，不出评价点；整条都是这样的记 纯情绪无实体（不移除，按文字判情感）
T4-情感判定(5) 期望式表达 → 负面（隐含现状不足）：「希望能多设几个厕所」→ 负面
T4-情感判定(6) 程度修饰影响措辞不影响极性：「有点脏」「太脏了」都是负面
T4-情感判定(7) 条件句只标事实部分：「如果下雨就惨了」→ 中性（假设不是事实）
T4-情感判定(8) 明确推荐 / 劝阻（「强烈推荐」「别来」）→ 正面 / 负面
T4-情感判定(9) 正面要明确赞许、没有保留条件；带「但是」的句子先拆再判
T4-核心观点(3) 只总结本条评价点，不引入评论其他部分的观点，不替游客延伸；与原文重合率 >70% 退回
T4-核心观点(4) 去掉表情、@官方、纯语气词（哈哈哈、？？？）；保留关键限定词（旺季、节假日、下午）
T4-已有标注 raw 里 sentiment_label / sentiment_score / dimension_tags / entity_tags / keyword_tags 是这条评论文本已有的 AI 标注（情感、维度、实体、关键词已提取）：以它为起点逐条核对，符合原文和以上规则的沿用，错的、漏的、违反规则的改正；有配图的结合配图补感知、判断图证；为 [] 时按原文从头标注"""

MODEL_OUTPUT = f"""\"discard\"：{' / '.join(standard.schema()['$defs']['out_sen']['properties']['discard']['enum'])}，能标注写「正常标注」
\"sentiment\"：整体情感 正面 / 中性 / 负面；只有「广告/竞品引流」写 null；纯情绪无实体、多景区串味、外语评论按文字判；与景区无关、评论已删除、只有评分无文字写「中性」
\"entities\"：实体列表（最多 10 个），每个 {{"type":"大类","subtype":"子类（景区地名写 null）","value":"归一后的实体名","quote":"原文里提到它的片段"}}
\"feedbacks\"：评价点列表（最多 5 条），每条 {{"dim1":"一级","dim2":"二级","dim3":"三级（排队时长写空串）","polarity":"正面/中性/负面","entity":"评价对象，= entities 里某个 value；没有具体对象写 null","keyword":"原文逐字关键词","keyword_norm":"归集关键字（≤12 字）","reason":"为什么提取这个关键词（要写出关键词）","opinion":"核心观点 10~30 字","quote":"对应的原文片段","image_support":"无图/佐证/无关/矛盾"}}
广告/竞品引流、纯情绪无实体、与景区无关、评论已删除、只有评分无文字：entities、feedbacks 都是 []"""


def args(p):
    a = dict(DEFAULTS)
    a.update({k: v for k, v in (p or {}).items() if k in DEFAULTS and v is not None})
    a["scope"] = a["scope"] if a["scope"] in SCOPES else "todo"
    a["limit"], a["workers"], a["retry"] = max(0, int(a["limit"] or 0)), max(1, min(int(a["workers"] or 1), 32)), max(0, min(int(a["retry"] or 0), 3))
    a["relabel"] = a["relabel"] in (True, 1, "1", "true", "True", "on")
    a["channel"] = ",".join(sen_codes.channel_list(a["channel"]))  # 渠道可多选：存成逗号分隔的代码（老任务的单个渠道照样认）
    for k in ("scenic", "date_from", "date_to", "ai_model"):
        a[k] = str(a[k] or "").strip()
    for k in ("date_from", "date_to"):  # 20260801 / 2026-08-01 / 2026/8/1 → 2026-08-01
        m = re.match(r"^(\d{4})[-/]?(\d{1,2})[-/]?(\d{1,2})", a[k])
        if a[k] and not m:
            raise ValueError(f"日期格式不对：{a[k]}（写 2026-08-01）")
        a[k] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
    return SimpleNamespace(**a)


def table():
    from workbench.core.db import ident
    return ident(settings.tables.sen_comment)


def where(a, flags=None):
    """选行条件：范围对应的 flag + 景区（ID 或名字）/ 渠道 / 发布日期。人工复核过的 flag 永远排除。"""
    flags = [f for f in (flags or SCOPE_FLAGS[a.scope]) if f not in sen_codes.FLAG_HUMAN]
    sql, ps = [f"label_review_flag IN ({','.join(['%s'] * len(flags))})"], list(flags)
    if a.scope == "discarded":
        uks = old_discarded(a)
        sql.append(f"comment_uk IN ({','.join(['%s'] * len(uks))})" if uks else "1 = 0")
        ps += uks
    if a.scenic:
        sql.append("(scenic_id = %s OR scenic_name = %s)")
        ps += [a.scenic, a.scenic]
    chs = sen_codes.channel_list(a.channel)
    if chs:
        sql.append(f"channel IN ({','.join(['%s'] * len(chs))})")
        ps += chs
    if a.date_from:
        sql.append("publish_time >= %s")
        ps.append(a.date_from[:10] + " 00:00:00")
    if a.date_to:
        sql.append("publish_time <= %s")
        ps.append(a.date_to[:10] + " 23:59:59")
    return " AND ".join(sql), ps


OLD_DISCARD_VERSIONS = ("sen_label_v1", "sen_label_v2", "sen_label_v3", "sen_label_v4")  # 「只有广告引流才剔除」之前的版本（v5 起是新口径）


def old_discarded(a):
    """工作台按旧口径标成剔除类别的 comment_uk（思维链里 discard 不是正常标注、提示词不是当前版本）。一个任务里只查一次。"""
    from workbench.repositories import cot_store
    if getattr(a, "_old_discarded", None) is None:
        a._old_discarded = cot_store.discarded_ids(DATASET, OLD_DISCARD_VERSIONS)
    return a._old_discarded


def count(a, cur=None):
    """符合条件的行数（新建任务前预览）。"""
    from workbench.core import db
    w, ps = where(a)
    if cur is None:
        with db.cursor() as c:
            return count(a, c)
    cur.execute(f"SELECT COUNT(*) AS n FROM {table()} WHERE {w}", ps)
    return int(cur.fetchone()["n"])


def skip_history(a):
    """这个任务要不要跳过工作台之前（任何任务）标过的行。"""
    return not getattr(a, "relabel", False) and a.scope != "discarded"


def count_labeled(a, cur=None):
    """符合条件的行里，工作台之前已经标过（有思维链）的条数；查不了（思维链表还没建等）返回 0。"""
    from workbench.core import db
    from workbench.repositories import cot_store
    if cur is None:
        with db.cursor() as c:
            return count_labeled(a, c)
    w, ps = where(a)
    try:
        cur.execute(f"SELECT COUNT(*) AS n FROM {table()} t WHERE {w} AND EXISTS "
                    f"(SELECT 1 FROM {cot_store.TABLE} c WHERE c.dataset = %s AND c.record_id = {db.same_as(cur, 't.comment_uk', cot_store.TABLE, 'record_id')})", ps + [DATASET])
        return int(cur.fetchone()["n"])
    except Exception as e:  # noqa: BLE001
        if "doesn't exist" in str(e) or "1146" in str(e):
            return 0
        raise


def history_ids(cur, uks):
    """这几条里工作台之前（任何任务）标过的（有思维链）。"""
    from workbench.repositories import cot_store
    return cot_store.ids_in_runs(DATASET, uks, None, cur)


def plan(a, cur=None):
    """预估：(符合条件, 其中之前已标过, 这次要标)。"""
    from workbench.core import db
    if cur is None:
        with db.cursor() as c:
            return plan(a, c)
    n = count(a, cur)
    h = count_labeled(a, cur) if a.scope != "discarded" else n
    fresh = n - h if skip_history(a) else n
    return n, h, min(fresh, a.limit) if a.limit else fresh


def scope_counts(p, cur=None):
    """新建任务的范围下拉：按当前筛选（景区 / 渠道 / 日期），每个范围有多少条、其中工作台已标过多少（默认跳过）、实际会标多少。"""
    from workbench.core import db
    if cur is None:
        with db.cursor() as c:
            return scope_counts(p, c)
    out = {}
    for k in SCOPES:
        a = args(dict(p or {}, scope=k, relabel=False, limit=0))
        n, h, fresh = plan(a, cur)
        out[k] = dict(available=n, labeled_before=0 if k == "discarded" else h, fresh=fresh)
    return out


def fetch(cur, a, after_id=0, n=200):
    w, ps = where(a)
    cols = ", ".join(f"`{c}`" for c in standard.SEN_FETCH_COLS)
    cur.execute(f"SELECT {cols} FROM {table()} WHERE {w} AND id > %s ORDER BY id LIMIT %s", ps + [after_id, n])
    return list(cur.fetchall())


def threads(cur, rows):
    """回复类评论的上级评论（同渠道同作品）：{comment_uk: {root, parent}}。只取正文，不取用户信息。"""
    need = [r for r in rows if str(r.get("comment_level") or "level_1") != "level_1"]
    if not need:
        return {}
    want = {}
    for r in need:
        for k in ("comment_parent_id", "root_comment_id"):
            if r.get(k) and r[k] != r.get("comment_id"):
                want.setdefault((r["channel"], r["work_id"]), set()).add(r[k])
    found = {}
    for (ch, wk), ids in want.items():
        ids = list(ids)
        cur.execute(f"SELECT comment_id, content FROM {table()} WHERE channel = %s AND work_id = %s AND comment_id IN ({','.join(['%s'] * len(ids))})",
                    [ch, wk] + ids)
        for x in cur.fetchall():
            found[(ch, wk, x["comment_id"])] = {"comment_id": x["comment_id"], "content": x.get("content") or ""}
    out = {}
    for r in need:
        g = lambda k: found.get((r["channel"], r["work_id"], r.get(k))) if r.get(k) and r[k] != r.get("comment_id") else None  # noqa: E731
        t = {"root": g("root_comment_id"), "parent": g("comment_parent_id")}
        if t["root"] or t["parent"]:
            out[r["comment_uk"]] = t
    return out


# ---------------------------------------------------------------- 标准 JSON
def skeleton(raw, run_id="", uk=None):
    uk = uk or standard.record_id_of("SEN", raw)  # 评论表 comment_uk：raw 不带，取表里这一行的（label_one 传进来），没有再按字段算
    imgs = (raw.get("image_list") or [])[:MAX_IMAGES]
    std = {"schema": standard.SCHEMA_VERSION, "sample_id": f"senl_{raw['channel']}_{raw['comment_id']}_v1", "task": "SEN",
           "task_name": standard.TASK_NAME["SEN"], "modalities": [], "raw": raw, "raw_hidden": list(standard.SEN_HIDDEN), "prelabel": None,
           "media": [{"id": f"img{i + 1}", "type": "image", "role": f"评论配图第 {i + 1} 张", "url_path": f"image_list[{i}]", "text_path": None}
                     for i in range(len(imgs))],
           "perception": [], "reasoning": {"steps": [], "summary": ""},
           "output": {"discard": "正常标注", "sentiment": None, "entities": [], "feedbacks": []},
           "quality": {"needs_review": False, "checks": [], "flags": []},
           "meta": {"dataset": DATASET, "model": "", "prompt_version": PROMPT_VERSION, "labeled_at": "",
                    "watermark": {"dataset": DATASET, "key": uk, "run_id": run_id or ""},
                    "source_record_id": uk, "origin": "真实",
                    "notes": f"客户评论表 {settings.tables.sen_comment} 的一行（raw 只留评论本身 20 个字段，评论人、extra_content、采集信息不进 raw）；"
                             "sentiment_label 等是文本已有的 AI 标注，作为起点核对修正，标完与本次结果对比写进质检"}}
    std["modalities"] = standard.modalities_of(std)
    return std


# 明显该剔除的不调模型（省调用）：只有链接、微信 / QQ 引流（剔除只剩 广告/竞品引流 一类）。拿不准的都交给模型按 T4-剔除 判
_BRACKET_EMOJI = re.compile(r"\[[^\[\]\s]{1,8}\]")  # [微笑] [doge] 这类表情代码
_URL = re.compile(r"(?:https?://|www\.)[^\s，。！？、]+|\b[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:com|cn|net|org|top|cc|vip|xyz|me|io|ink|link)\b(?:/[^\s，。！？、]*)?", re.I)
_CONTACT = re.compile(r"(?:微信|威信|薇信|徽信|v信|vx|wx|weixin|扣扣|qq)\s*(?:号)?\s*[:：]?\s*[A-Za-z][A-Za-z0-9_-]{5,19}|(?:微信|威信|薇信|v信|vx|wx|扣扣|qq)\s*(?:号)?\s*[:：]?\s*\d{5,12}", re.I)
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_AD_WORD = re.compile(r"加我|加v|加微|私信|私聊|代购|代订|代买|低价|特价|优惠券|返现|刷单|招代理|兼职|咨询请|联系我|有需要的|需要的(?:朋友|找我)|折扣票|内部价|团购价", re.I)


def _wordy(text):
    """去掉表情代码以后，文字（字母 / 汉字 / 数字）有几个。"""
    import unicodedata
    return sum(1 for ch in _BRACKET_EMOJI.sub("", text) if unicodedata.category(ch)[0] in "LN")


def prefilter(content, has_media):
    """规则先筛一遍：(剔除类别, 依据说明, 原文片段, 规则编号) 或 None（交给模型）。剔除类别只用字段手册里的取值。"""
    text = str(content or "").strip()
    if not text:
        return None
    # 只有表情 / 符号的（纯情绪无实体）不再规则剔除：不移除，要按表情判情感（👍 → 正面），交给模型
    urls = _URL.findall(text)
    if urls and _wordy(_URL.sub("", text)) < 4:
        return "广告/竞品引流", "正文只有链接，没有对景区的评价", urls[0][:60], "T4-剔除(4)"
    m = _CONTACT.search(text)
    if m or (_PHONE.search(text) and _AD_WORD.search(text)):
        q = (m or _PHONE.search(text)).group(0)
        if m and not _AD_WORD.search(text) and _wordy(text.replace(q, "")) >= 20:
            return None  # 有正经内容、顺带留了个联系方式：交给模型判断
        return "广告/竞品引流", "正文留了微信 / QQ / 电话等联系方式在拉客引流", q[:40], "T4-剔除(2)"
    return None


def rule_discard(std, discard, why, quote, ref="T4-剔除"):
    """规则直接剔除（不调模型）：推理和结论按 T4-剔除 写，sentiment 为 null，写回情感标签「无效」。"""
    std = copy.deepcopy(std)
    r = {"type": "rule", "ref": ref, "quote": f"{discard}：剔除"}
    std["reasoning"] = {"steps": [
        {"no": 1, "stage": "观察", "title": "看正文和配图", "content": f"{why}。原文：「{quote}」。", "evidence": [{"type": "raw", "ref": "content", "quote": quote}]},
        {"no": 2, "stage": "提取", "title": "抽取实体与评价点", "content": "没有对景区的评价内容，抽不出实体、评价点和关键词。", "evidence": [r]},
        {"no": 3, "stage": "对照", "title": "对照码表", "content": "没有可对照实体标签表、评价维度表的内容。", "evidence": [{"type": "rule", "ref": "T4-剔除", "quote": "剔除的评论不出实体和评价点"}]},
        {"no": 4, "stage": "排除", "title": "判断剔除", "content": f"按标注规则属于「{discard}」，剔除。", "evidence": [r]},
        {"no": 5, "stage": "结论", "title": "整体情感与标签", "content": f"剔除：{discard}；整体情感为空，写回情感标签「无效」。", "evidence": []}],
        "summary": f"{why}，看不到对景区设施、服务、景色等任何方面的评价，也就抽不出实体、评价点和关键词。按标注规则剔除为「{discard}」"
                   f"（规则判定，没有调用模型）：整体情感为空，实体和评价点都不出，写回评论表时情感标签记为无效。"}
    std["output"] = {"discard": discard, "sentiment": None, "entities": [], "feedbacks": []}
    return std


def no_text(std):
    """正文为空、没有配图：不调模型，标「只有评分无文字」——不移除，整体情感默认中性（写回 中性 / 0），不出实体和评价点。"""
    std = copy.deepcopy(std)
    r = lambda q: {"type": "rule", "ref": "T4-剔除", "quote": q}  # noqa: E731
    std["reasoning"] = {"steps": [
        {"no": 1, "stage": "观察", "title": "看正文和配图", "content": "正文为空，没有配图，只有渠道附加的评分等信息。", "evidence": [{"type": "raw", "ref": "content"}]},
        {"no": 2, "stage": "提取", "title": "抽取实体与评价点", "content": "没有文字，抽不出实体、评价点和关键词。", "evidence": [r("只有评分无文字：不移除，不出实体和评价点")]},
        {"no": 3, "stage": "对照", "title": "对照码表", "content": "没有可对照实体标签表、评价维度表的内容。", "evidence": [r("只有评分无文字：不出实体和评价点")]},
        {"no": 4, "stage": "排除", "title": "判断类别", "content": "不是广告、推销、链接引流，不剔除；评分不作为情感依据，没有文字看不出倾向，整体情感记中性。",
         "evidence": [{"type": "rule", "ref": "T4-情感判定(4)", "quote": "评分不作为依据，必须独立判断文本情感"}, {"type": "rule", "ref": "T4-剔除(5)", "quote": "只有评分无文字：不移除，sentiment 写「中性」"}]},
        {"no": 5, "stage": "结论", "title": "整体情感与标签", "content": "只有评分无文字：不移除，整体情感中性，不出实体和评价点。", "evidence": []}],
        "summary": "这条评论正文为空，也没有配图，只有渠道附加的评分。评分不作为情感依据，没有文字就抽不出实体、评价点和关键词；"
                   "它不是广告、推销或链接引流，按标注规则不移除，标为只有评分无文字，整体情感记中性，写回评论表 中性 / 0。"}
    std["output"] = {"discard": "只有评分无文字", "sentiment": "中性", "entities": [], "feedbacks": []}
    return std


def _example():
    try:
        xs = json.loads(cot_gen.SAMPLES.read_text(encoding="utf-8"))
        x = next((x for x in xs if x.get("sample_id") == EXAMPLE_ID), None) or next(x for x in xs if x["task"] == "SEN")
        return json.dumps({"perception": x["perception"], "reasoning": x["reasoning"], "output": x["output"]}, ensure_ascii=False)
    except (OSError, ValueError, KeyError, StopIteration):
        return ""


_EX = []


def build_prompt(std, media_note=None, problems=None, thread=None):
    if not _EX:
        _EX.append(_example())
    raw = standard.model_view(std)
    media_note = media_note or {}
    media = "\n".join(f"- {m['id']}（图片，{m['role']}）：{media_note.get(m['id']) or '已按顺序附在本条消息里'}" for m in std["media"]) \
        or "（这条评论没有配图，perception 返回 []，image_support 一律写「无图」，推理证据引用 raw / rule）"
    hits = sen_codes.mark_words(raw.get("content") or "")
    dims = sen_codes.mark_dims(raw.get("content") or "")
    hint = "；".join(f"{s} = {h}" for s, h in zip(standard.STAGES, standard.STAGE_HINT["SEN"]))
    fix = ("\n【上一次输出没通过校验，请逐条改正后重新输出完整 JSON】\n" + "\n".join(f"- {p}" for p in problems[:20])) if problems else ""
    return f"""你是文旅多模态数据标注员。{standard.SFT_SYSTEM_TASK['SEN']}
请先看图（如有）和文字，写出「感知 + 五步推理」，再给出标注结果。

【标注规则】（推理里引用规则时 ref 写规则编号，quote 写要点）
{RULES}

【码表】
{sen_codes.prompt_text()}

【评论 raw 的字段】（推理里 raw 证据的 ref 写这里的路径；sentiment_label…keyword_tags 是文本已有的 AI 标注，按 T4-已有标注 核对修正）
{chr(10).join(cot_gen._leaves(raw) + [f"{k} = {'null' if k in ('sentiment_label', 'sentiment_score') else '[]'}（没有）" for k in standard.SEN_TABLE_LABEL_COLS if raw.get(k) in (None, [], "")])}
{_thread_text(thread)}{('【码表关键词命中】（程序按识别关键词匹配，只作提示，不一定对）' + chr(10) + '、'.join(f'{w}→{a}/{b}' for a, b, w in hits[:20])) if hits else ''}
{('【维度正则命中】（程序按评价维度表的正则逐句匹配，只作提示：极性、维度以原文语义为准，反讽、否定、疑问要自己判断）' + chr(10) + '、'.join(f'「{w}」→{a}/{b}/{c or "（无三级）"} {p}' for a, b, c, p, w in dims[:12])) if dims else ''}

【媒体】
{media}

【需要你填写的 output】
{MODEL_OUTPUT}

【写法】
1. perception：每张图至少 1 条，编号 p1、p2…，字段 media（img1…）、aspect（主体形态 / 人流 / 设施状况 / 环境光线 / 画面质量…）、desc（只写看到的，不认景区名、不下结论）、bbox（[x1,y1,x2,y2]，按宽高归一化到 0~1000 的整数；说整图属性时不写）、clarity（清晰 / 模糊 / 推测）。图看不到（链接失效）也写一条「画面质量」。
2. reasoning.steps：固定 5 步，stage 依次为 观察、提取、对照、排除、结论（本任务含义：{hint}），每步 {{"no":1,"stage":"观察","title":"这一步做什么","content":"具体点名对象、关键词和码表项","evidence":[…]}}。
   evidence 写法：{{"type":"perception","ref":"p1"}}；{{"type":"raw","ref":"content","quote":"原文片段"}}；{{"type":"rule","ref":"T4-情感判定(4)","quote":"规则要点"}}。
   raw 的 quote 必须逐字取自该路径的值（数字字段写数字本身，如 likes 写 3）；第 2~4 步必须有证据；有配图时第 1、2 步必须引用感知；每条感知至少被一步引用。
3. reasoning.summary：80~200 字，概括整条推理和结论。
4. 不写「显然」「一看就是」「毫无疑问」；不用评论以外的常识补充评价。
5. 文本已有标注（不为 [] 时）：第 3 步「对照」逐项核对已有的情感、维度、实体、关键词（证据可引用 raw 的 dimension_tags[0]、keyword_tags[1] 等），第 4 步「排除」写明改了哪些、为什么（码表外、跨维度合并、用评分定情感、关键词不是原文、漏了评价点…），没改的写「与已有标注一致」。output 写核对后的完整结果，不是只写改动。
6. review_reason：拿不准、疑似串景区、图文严重矛盾等需要人工复核时写原因，否则写 null。
{('【示例】（另一条评论，只示范格式和详略）' + chr(10) + _EX[0]) if _EX[0] else ''}{fix}

只输出一个 JSON 对象：{{"perception":[…],"reasoning":{{"steps":[…],"summary":"…"}},"output":{{…}},"review_reason":null}}；字符串里需要引号时用「」。"""


def _s(v):
    return v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def _null(v):
    v = _s(v)
    return None if v in ("", "null", "None", "无", "—") else v


def output_of(got):
    """模型的 output → 合规形状（只保留 Schema 里的字段；取值是否合规交给 standard.validate）。"""
    got = got if isinstance(got, dict) else {}
    ents = []
    for e in (got.get("entities") or [])[:10]:
        if isinstance(e, dict) and _s(e.get("value")):
            t = _s(e.get("type"))
            ents.append({"type": t, "subtype": None if t == sen_codes.PLACE else _null(e.get("subtype")), "value": _s(e.get("value")),
                         "quote": _s(e.get("quote"))})
    fbs = []
    for f in (got.get("feedbacks") or [])[:5]:
        if isinstance(f, dict):
            fbs.append({"dim1": _s(f.get("dim1")), "dim2": _s(f.get("dim2")), "dim3": _s(f.get("dim3")), "polarity": _s(f.get("polarity")),
                        "entity": _null(f.get("entity")), "keyword": _s(f.get("keyword")), "keyword_norm": _s(f.get("keyword_norm"))[:12],
                        "reason": _s(f.get("reason")), "opinion": _s(f.get("opinion")), "quote": _s(f.get("quote")),
                        "image_support": _s(f.get("image_support")) or "无图"})
    senti = _null(got.get("sentiment"))
    return {"discard": _s(got.get("discard")) or "正常标注", "sentiment": senti if senti in sen_codes.POLARITY else None,
            "entities": ents, "feedbacks": fbs}


def assemble(base, js):
    std, problems = cot_gen.assemble("SEN", base, js if isinstance(js, dict) else {})
    std["output"] = output_of((js or {}).get("output"))
    if not std.get("media") and std.get("perception"):  # 没有配图：模型常写一条「无配图」感知，按约定去掉（连同引用它的证据）
        std["perception"] = []
        for st in (std.get("reasoning") or {}).get("steps") or []:
            st["evidence"] = [e for e in st.get("evidence") or [] if not (isinstance(e, dict) and e.get("type") == "perception")]
    return std, problems


def _images(std, fetch=None, cfg=None):
    """下载配图 → (data URI 列表, {媒体 id: 说明})。失效的不送模型，在提示词里说明。"""
    from workbench.services.labeling import img_label
    fetch = fetch or img_label.fetch_image
    uris, note = [], {}
    for m in std["media"]:
        url = standard.media_url(std, m)
        try:
            data, ctype = fetch(url)
            problem, _, _ = img_label.inspect_image(data)
        except img_label.DeadImage as e:
            problem = str(e)
        except Exception as e:  # noqa: BLE001  网络问题：这张不送，照失效处理（感知写画面质量）
            problem = f"下载失败（{type(e).__name__}）"
        if problem:
            note[m["id"]] = f"{problem}，看不到画面：写一条「画面质量」感知，image_support 记「无关」"
        else:
            data, masks = img_label.privacy_mask(data, cfg)  # 评论配图里的人脸打码后再送模型
            uris.append(img_label.data_uri(data, "image/jpeg" if masks else ctype))
            note[m["id"]] = f"已附在本条消息里（第 {len(uris)} 张）"
    return uris, note


def label_one(row, cfg, run_id="", retry=1, thread=None, call=None, fetch=None):
    """评论表一行 → dict(std, status ok|review|failed, problems, elapsed, attempts)。"""
    from workbench.core import llm
    t0 = time.time()
    raw = standard.sen_raw(row)  # 只留评论本身 20 个字段：评论人、extra_content、采集信息都不进
    base = skeleton(raw, run_id, standard.sen_row_uk(row))  # 写回按表里的 comment_uk（work_id 等为 NULL 时和按 raw 算的不一样）
    if not raw["content"].strip() and not base["media"]:
        std = no_text(base)
        probs = standard.validate(std)
        return _finish(std, probs, cfg, t0, 0, model="规则（不调模型）")
    pre = prefilter(raw["content"], bool(base["media"]))
    if pre:
        std = rule_discard(base, *pre)
        return _finish(std, standard.validate(std), cfg, t0, 0, model="规则（不调模型）")
    uris, note = _images(base, fetch, cfg) if base["media"] else ([], {})

    def default_call(text):
        out, _, meta = llm.call(cfg, text, images=uris)
        return out, meta, llm.parse(out)
    call = call or default_call
    best, prev, attempts = None, None, 0
    for i in range(retry + 1):
        attempts += 1
        try:
            _, _, js = call(build_prompt(base, note, prev, thread))
        except Exception as e:  # noqa: BLE001  调用失败 / JSON 修不好
            if best is not None:
                break
            if i < retry and _bad_json(e):  # 输出的 JSON 格式坏了（漏逗号、截断…）：用重试机会让模型重新输出，不直接算失败
                prev = [f"上一次输出的不是合法 JSON（{str(e)[:160]}）。请重新输出完整、合法的 JSON：键值对、数组元素之间用英文逗号，"
                        "字符串里需要引号时用「」，不要截断"]
                continue
            return dict(std=None, status="failed", problems=[f"{type(e).__name__}: {e}"], elapsed=round(time.time() - t0, 1), attempts=attempts)
        std, extra = assemble(base, js)
        probs = extra + standard.validate(std)
        why = _null((js or {}).get("review_reason")) if isinstance(js, dict) else None
        if best is None or len(probs) < len(best[1]):
            best = (std, probs, why)
        if not probs:
            break
        prev = probs
    std, probs, why = best
    return _finish(std, probs, cfg, t0, attempts, review_reason=why)


def _bad_json(e):
    """模型调通了、但返回的 JSON 解析不了（可以让模型重来）；网络 / 鉴权之类的错误不算。"""
    m = str(e)
    return "JSON 解析失败" in m or "不是 JSON" in m


def _thread_text(thread):
    """回复类评论的上级评论 → 提示词里的一段背景（不进 raw，不能当证据引用）。"""
    lines = [f"{'一级评论' if k == 'root' else '上一级评论'}：{v.get('content')}" for k, v in (thread or {}).items()
             if isinstance(v, dict) and v.get("content")]
    return ("【上级评论】（这条是回复，上级评论只用来理解指代；不在 raw 里，不标注、不作证据引用）\n" + "\n".join(lines) + "\n") if lines else ""


def _finish(std, probs, cfg, t0, attempts, review_reason=None, model=None):
    std["meta"].update(model=model or cfg.get("ai_model") or "", labeled_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    flags = list(probs[:30]) + ([f"模型提示复核：{review_reason}"] if review_reason else [])
    std["quality"] = {"needs_review": bool(flags),
                      "checks": [{"rule": "标准 JSON 校验（Schema + 实体表 / 维度表 + T4 规则）", "pass": not probs}] + standard.mm_checks(std)
                      + [c for c in [standard.sen_table_check(std)] if c],
                      "flags": flags}
    return dict(std=std, status="ok" if not flags else "review", problems=probs, elapsed=round(time.time() - t0, 1), attempts=attempts)


# ---------------------------------------------------------------- 写库
def writeback(cur, std):
    """标注结果写回评论表；人工复核过的行不动。返回影响行数。"""
    v = standard.sen_writeback(std["output"], (std.get("quality") or {}).get("needs_review"))
    cols = AI_COLS + ["label_review_flag"]
    human = ",".join(str(f) for f in sen_codes.FLAG_HUMAN)
    cur.execute(f"UPDATE {table()} SET {', '.join(f'`{c}` = %s' for c in cols)} WHERE comment_uk = %s AND label_review_flag NOT IN ({human})",
                [v[c] for c in cols] + [std["meta"]["source_record_id"]])
    return cur.rowcount


def snapshot(row):
    """写回前表里这一行的原值（AI 结果列 + flag）：存进思维链表（只存第一次），清理 / 删除时原样还原。
    客户自己的 AI 已经标过的行（flag 4 / 6）重标后清掉，回到客户原来的标注和 flag。"""
    return {**{c: row.get(c) for c in AI_COLS}, "label_review_flag": _int0(row.get("label_review_flag"))}


def save(cur, res, run_id="", snap=None):
    from workbench.repositories import cot_store
    cot_store.save(cur, res["std"], res["status"], res["problems"], run_id, snapshot=snap)
    return writeback(cur, res["std"])


def flag_stats(cur=None):
    """评论表按 label_review_flag 计数：{flag 名称: 行数}。"""
    from workbench.core import db
    if cur is None:
        with db.cursor() as c:
            return flag_stats(c)
    cur.execute(f"SELECT label_review_flag AS f, COUNT(*) AS n FROM {table()} GROUP BY label_review_flag")
    return {sen_codes.FLAG_NAME.get(int(r["f"]), str(r["f"])): int(r["n"]) for r in cur.fetchall()}


def _int0(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def original_labels(cur, uks):
    """表里这几行在 AI 第一次写回前就有的标注（文本已有的 AI 标注：sentiment_label … keyword_tags）。
    写回会覆盖同名列，原值存在思维链的 raw 里：{comment_uk: {列: 原值}}；没有思维链（没标过）的不在结果里。"""
    from workbench.repositories import cot_store
    out = {}
    for uk, std in cot_store.load(DATASET, uks, cur).items():
        raw = (std or {}).get("raw") or {}
        if all(k in raw for k in standard.SEN_TABLE_LABEL_COLS):
            out[uk] = {k: raw[k] for k in standard.SEN_TABLE_LABEL_COLS}
    return out


def _db_val(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v


def _restore(cur, uks):
    """只还原工作台标过（有思维链）的行，返回 (还原的行数, 有思维链的 comment_uk)：
    存了写回前原值备份的 → AI 结果列和 flag 原样写回（客户原来的标注和 4 / 6 都回来）；
    老思维链没备份的 → 5 个标注列取 raw 里的原值，聚合关键词 / 归因置空，flag 回 0；raw 也没有的整列置空。
    没有思维链的行（客户自己的 AI 标的 flag 4 / 6）一律不动；人工复核过的不动。"""
    from workbench.repositories import cot_store
    snaps = cot_store.snapshots(DATASET, uks, cur)
    if not snaps:
        return 0, []
    human_ok = f"AND label_review_flag IN ({sen_codes.FLAG_AI_OK},{sen_codes.FLAG_AI_REVIEW})"
    n = 0
    for uk, sn in snaps.items():
        if not sn:
            continue
        v = {c: _db_val(sn.get(c)) for c in AI_COLS}
        flag = sn.get("label_review_flag")
        flag = flag if flag in (sen_codes.FLAG_NONE, sen_codes.FLAG_AI_OK, sen_codes.FLAG_AI_REVIEW) else sen_codes.FLAG_NONE
        n += cur.execute(f"UPDATE {table()} SET {', '.join(f'`{c}` = %s' for c in v)}, label_review_flag = %s WHERE comment_uk = %s {human_ok}",
                         [*v.values(), flag, uk]) or 0
    old = [u for u, sn in snaps.items() if not sn]
    orig = original_labels(cur, old) if old else {}
    for uk, o in orig.items():
        v = {"sentiment_label": o["sentiment_label"] or None, "sentiment_score": o["sentiment_score"] if isinstance(o["sentiment_score"], int) else None,
             **{k: json.dumps(o[k], ensure_ascii=False) if o[k] else None for k in ("dimension_tags", "entity_tags", "keyword_tags")}}
        sets = ", ".join(f"`{c}` = %s" for c in v) + ", " + ", ".join(f"`{c}` = NULL" for c in AI_COLS if c not in v)
        n += cur.execute(f"UPDATE {table()} SET {sets}, label_review_flag = {sen_codes.FLAG_NONE} WHERE comment_uk = %s {human_ok}",
                         [*v.values(), uk]) or 0
    rest = [u for u in old if u not in orig]
    sets = ", ".join(f"`{c}` = NULL" for c in AI_COLS)
    for i in range(0, len(rest), 500):
        part = rest[i:i + 500]
        n += cur.execute(f"UPDATE {table()} SET {sets}, label_review_flag = {sen_codes.FLAG_NONE} WHERE comment_uk IN ({','.join(['%s'] * len(part))}) "
                         f"{human_ok}", part) or 0
    return n, list(snaps)


def chained_uks(cur, a):
    """符合条件（flag 4 / 6）且工作台标过（有思维链）的 comment_uk。从思维链表出发再回评论表筛：
    客户自己的 AI 标的几十万行 flag 4 / 6 不用扫，也不用跨表 JOIN（两张表字符集排序规则可能不一样）。"""
    from workbench.repositories import cot_store
    ids = cot_store.all_ids(DATASET, cur)
    w, ps = where(a, SCOPE_FLAGS["review" if a.scope == "review" else "redo"])  # 清理需复核的只动 flag 6
    out = []
    for i in range(0, len(ids), 1000):
        part = ids[i:i + 1000]
        cur.execute(f"SELECT comment_uk FROM {table()} WHERE {w} AND comment_uk IN ({','.join(['%s'] * len(part))})", ps + part)
        out += [r["comment_uk"] for r in cur.fetchall()]
    return out


def clear_count(a, cur=None):
    """清理会动几条（只算工作台标过的）。"""
    from workbench.core import db
    if cur is None:
        with db.cursor() as c:
            return clear_count(a, c)
    return len(chained_uks(cur, a))


def clear(a, cur=None):
    """清理工作台的 AI 标注：符合条件、flag 为 4 / 6、且工作台标过（有思维链）的行，AI 结果列和 flag 还原成写回前的原值，思维链删掉。
    flag 4 / 6 里没有思维链的是客户自己的 AI 标的，不动；人工复核过的不动。返回清掉的条数（有思维链的）。"""
    from workbench.core import db
    from workbench.repositories import cot_store
    if cur is None:
        with db.cursor() as c:
            return clear(a, c)
    uks = chained_uks(cur, a)
    if not uks:
        return 0
    _, chained = _restore(cur, uks)
    if chained:
        cot_store.delete(DATASET, chained)
    return len(chained)


def delete_ids(uks, cur=None):
    """删掉选中的 AI 标注（按 comment_uk）：工作台标过的行 AI 结果列和 flag 还原成写回前的原值，思维链删掉；
    没有思维链的（客户自己的标注）、人工复核过的不动。返回 (清掉的行数, {run_id: 条数})。"""
    from workbench.core import db
    from workbench.repositories import cot_store
    uks = [str(x) for x in uks or [] if x]
    if not uks:
        return 0, {}
    if cur is None:
        with db.cursor() as c:
            return delete_ids(uks, c)
    runs = cot_store.run_ids(DATASET, uks)
    n, chained = _restore(cur, uks)
    if chained:
        cot_store.delete(DATASET, chained)
    return max(n, sum(runs.values())), runs


# ---------------------------------------------------------------- 跑一批
def run(a, cfg, run_id="", log=print, should_stop=lambda: False, progress=lambda d, t: None, on_item=lambda it: None, label=None,
        labeled=None, done_ids=None):
    """按条件取行、并发标注、逐条存思维链并写回。返回统计 {total, ok, review, failed, written}。
    labeled()：标注表（思维链表）里本任务现在有几条（标注任务传进来）。传了就按它标到「本次最多」：边标边审、删掉的会接着补；
    不传就是老规矩，本次最多处理 limit 条。
    done_ids(uks)：这几条里本任务（所有批次）已经标过的。续跑 / 服务重启后从表头重新取行，重标范围（flag 4 / 6）里本任务刚写回的
    还是 4 / 6，不跳过就会把标过的再调一遍模型（条数不涨）。"""
    from workbench.core import db
    from workbench.repositories import cot_store
    label = label or label_one
    hist_on = skip_history(a)
    with db.cursor() as cur:
        avail, before, _ = plan(a, cur)
    fresh = avail - before if hist_on else avail

    def cap():  # 本次一共要处理几条（老规矩）
        return min(fresh, a.limit) if a.limit else fresh

    def need():  # 还要再取几条
        if a.limit and labeled:
            if st["failed"] >= max(a.limit, 10):  # 失败太多（超过目标条数）就停，免得把评论全试一遍
                return 0
            return max(0, a.limit - int(labeled() or 0))
        return cap() - done
    total = cap()
    st = dict(total=total, ok=0, review=0, failed=0, written=0, reused=0, reused_written=0)
    log(f"SEN 评价情感：评论表 {settings.tables.sen_comment}，范围「{SCOPES[a.scope]}」"
        + (f"，景区 {a.scenic}" if a.scenic else "") + (f"，渠道 {sen_codes.channel_text(a.channel)}" if a.channel else "")
        + (f"，发布 {a.date_from or '…'} ~ {a.date_to or '…'}" if a.date_from or a.date_to else "") + f"：符合条件 {avail:,} 条，并发 {a.workers}")
    if a.scope != "discarded" and before:
        log(f"其中工作台之前已经标过 {before:,} 条：" + ("默认跳过、沿用已有结果（不重复调模型）；要重新标，新建 / 编辑任务时勾选「已标过的也重标」"
                                                    if hist_on else "勾选了「已标过的也重标」，会重新调用模型覆盖之前的结果"))
    if not total:
        log("没有要标的（都标过了，或没有符合条件的）")
        return st
    progress(0, total)
    done, after, seen, skipped, hist = 0, 0, set(), 0, 0
    t0, last = None, [time.time(), 0, 0.0]  # t0：开始调模型的时间（续跑先扫过已标的那段不算）；上次报进度的时间、条数；上次报「跳过」的时间
    target = a.limit if (a.limit and labeled) else total

    def overall():  # 整个任务的进度（续跑时含之前标的）
        return min(int(labeled() or 0), target) if (a.limit and labeled) else done

    def report(force=False):  # 每 10 条或 20 秒报一次进度
        now = time.time()
        if not force and done - last[1] < 10 and now - last[0] < 20:
            return
        last[0], last[1] = now, done
        per = (now - t0) / done if done and t0 else 0  # 实际耗时 / 条（并发跑，比单条用时短）
        left = max(0, target - overall())
        eta = f"，预计还要 {_dur(per * left)}" if done >= max(10, 2 * a.workers) and left else ""  # 头几条样本太少，不估
        log(f"进度 {overall():,} / {target:,}（本轮处理 {done}：通过 {st['ok']}、需复核 {st['review']}、失败 {st['failed']}"
            f"{f'，跳过已标 {skipped:,}' if skipped else ''}{f'，沿用之前已标 {hist:,}' if hist else ''}）· 平均 {per:.1f} 秒 / 条{eta} · 评论表扫到 id {after}")
    while not should_stop() and (want := need()) > 0:
        with db.cursor() as cur:
            got = fetch(cur, a, after, min(200, want) if not (done_ids or hist_on) else 200)
            if not got:
                break
            lo, after = min(int(r["id"]) for r in got), max(int(r["id"]) for r in got)
            rows = [r for r in got if r["comment_uk"] not in seen]
            mine = done_ids([r["comment_uk"] for r in rows]) if done_ids and rows else set()
            if mine:
                skipped += len(mine)
                seen.update(mine)
                rows = [r for r in rows if r["comment_uk"] not in mine]
            old = history_ids(cur, [r["comment_uk"] for r in rows]) if hist_on and rows else set()
            if old:  # 之前别的任务（或本任务老批次）标过的：沿用；评论表里结果丢了（flag 回到 0）的按思维链写回
                hist += len(old)
                seen.update(old)
                lost = [r["comment_uk"] for r in rows if r["comment_uk"] in old and _int0(r.get("label_review_flag")) == sen_codes.FLAG_NONE]
                for std in cot_store.load(DATASET, lost, cur).values():
                    st["reused_written"] += writeback(cur, std)
                st["reused"] += len(old)
                rows = [r for r in rows if r["comment_uk"] not in old]
            if len(rows) > want:  # 一页取了 200 条、只标得了 want 条：下次从最后标的那条往后取，没轮到的不丢
                rows = rows[:want]
                after = max(int(r["id"]) for r in rows)
            if not rows:
                if time.time() - last[2] > 5:  # 一批批跳过已标的：不调模型，扫得快，隔几秒报一次扫到哪了
                    last[2] = time.time()
                    log(f"{'续跑：' if skipped else ''}跳过已经标过的 {skipped + hist:,} 条" + (f"（本任务 {skipped:,}、之前标的 {hist:,}）" if skipped and hist else "")
                        + f"，评论表扫到 id {after}，往后找没标过的…")
                continue
            t0 = t0 or time.time()
            redo = sum(1 for r in rows if _int0(r.get("label_review_flag")) != sen_codes.FLAG_NONE)
            log(f"取第 {lo}~{after} 号评论：{sum(1 for r in got if int(r['id']) <= after)} 条" + (f"，跳过本任务已标 {len(mine)} 条" if mine else "") + (f"，沿用之前已标 {len(old)} 条" if old else "")
                + f"，本批标 {len(rows)} 条（" + "、".join(x for x in (f"重标已有标注 {redo}" if redo else "", f"新标 {len(rows) - redo}" if len(rows) - redo else "") if x)
                + f"）· 任务进度 {overall():,} / {target:,}")
            th = threads(cur, rows) if rows else {}
            orig = original_labels(cur, [r["comment_uk"] for r in rows]) if rows else {}
        snaps = {r["comment_uk"]: snapshot(r) for r in rows}  # 写回前表里的原值（覆盖前），第一次写思维链时存
        # 重标（flag 4 / 6）的行，表里这几列已经是上次 AI 的结果：已有标注取第一次写回前的原值（存在思维链 raw 里）。
        # 没被 AI 写过的行（flag 0）表里就是原值，照表取，不拿残留的思维链覆盖
        ai = (sen_codes.FLAG_AI_OK, sen_codes.FLAG_AI_REVIEW)
        rows = [dict(r, **orig[r["comment_uk"]]) if r["comment_uk"] in orig and _int0(r.get("label_review_flag")) in ai else r for r in rows]
        seen.update(r["comment_uk"] for r in rows)

        def one(r):
            if should_stop():
                return r, None
            try:
                return r, label(r, cfg, run_id, a.retry, th.get(r["comment_uk"]))
            except Exception as e:  # noqa: BLE001
                return r, dict(std=None, status="failed", problems=[f"{type(e).__name__}: {e}"], elapsed=0, attempts=0)
        with ThreadPoolExecutor(max_workers=a.workers) as ex, db.cursor() as cur:
            for r, res in ex.map(one, rows):
                if res is None:
                    continue
                done += 1
                if res.get("std"):
                    try:
                        st["written"] += save(cur, res, run_id, snaps.get(r["comment_uk"]))
                    except Exception as e:  # noqa: BLE001
                        res = dict(res, status="failed", problems=[f"写库失败 {type(e).__name__}: {e}"])
                st[res["status"]] = st.get(res["status"], 0) + 1
                if res["status"] == "failed":
                    log(f"  {r.get('channel')}/{r.get('comment_id')} 失败：{'；'.join(res['problems'][:2])[:200]}")
                on_item(dict(kind=res["status"], row=r, result=res, error=None if res["status"] != "failed" else res["problems"][0]))
                progress(done, total)
                report()
    if done:
        report(force=True)
    if skipped:
        log(f"跳过本任务已经标过的 {skipped} 条（续跑不重复调用模型）")
    if hist:
        log(f"沿用工作台之前已标的 {hist} 条（没调模型）" + (f"，其中评论表里结果丢了的 {st['reused_written']} 条按已有结果写回" if st["reused_written"] else ""))
    log(f"SEN 完成：通过 {st['ok']}，需复核 {st['review']}，失败 {st['failed']}（未写回，下次再跑），写回评论表 {st['written']} 行")
    return st


def _dur(sec):
    sec = int(sec)
    return f"{sec // 3600} 小时 {sec % 3600 // 60} 分" if sec >= 3600 else f"{sec // 60} 分 {sec % 60} 秒" if sec >= 60 else f"{sec} 秒"


def light(it):
    """处理记录的一行（不带评论用户信息）。"""
    r, res = it.get("row") or {}, it.get("result") or {}
    std = res.get("std") or {}
    out = std.get("output") or {}
    return dict(n=it.get("n"), time=it.get("time"), kind=it.get("kind"), comment_uk=r.get("comment_uk"), channel=r.get("channel"),
                scenic_name=r.get("scenic_name"), content=str(r.get("content") or "")[:120], sentiment=out.get("sentiment"), discard=out.get("discard"),
                feedbacks=len(out.get("feedbacks") or []), images=len(std.get("media") or []), needs_review=(std.get("quality") or {}).get("needs_review"),
                flags=((std.get("quality") or {}).get("flags") or [])[:5], error=it.get("error"), elapsed=res.get("elapsed"))
