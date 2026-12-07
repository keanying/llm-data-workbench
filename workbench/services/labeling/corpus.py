"""AI 标注 · 原始语料阅览：每个数据集用到的原始资料（MySQL 表），分页看、搜、点开看全文。只读，不改任何表。

    CS   客服对话包（改写的原始对话）、WOZ 景点对话（问法参考）、景区讲解包 / RedAttractionQA（扩展用的事实）
    GE / NAR  景区讲解包、RedAttractionQA（讲解知识）
    IMG  携程点评图片（scenic_poi_image）
    SEN  客户评论表（src_opinion_social_work_comment_di）：评论人 ID / 昵称、头像、详情链接不展示

参考资料表由 python run.py import-ref 从 data/ 建表入库；没入库时列表给出提示。
列按表里实际有的取（不同批次的数据包列可能不一样），字段说明用表的列注释。
"""
import json
import time
from datetime import date, datetime
from decimal import Decimal

from workbench.config import settings
from workbench.core.db import cursor, ident
from workbench.services.labeling import standard

T = settings.tables
GUIDE = "dwd_prd_scenic_guide_{}_di"
CAP = 100000  # 计数最多数到这里（大表按条件计数太慢），超过显示「10 万+」
PREVIEW = 300  # 列表里长文本只取前这么多字
SEN_PRIVATE = ("commenter_id", "commenter_name")  # 评论人：阅览也不展示

# 列：(列名, 标题, 类型)。类型：id 编号 / long 长文本（列表里截断）/ img 图片链接 / imgs 图片 JSON 数组 / time 时间 / num 数字 / "" 普通
SOURCES = {
    "cs_dialogue": {
        "name": "客服对话包", "use": "CS 改写：每通原始对话改写成我们景区的会话（只学问法和流程，事实以景区表为准）；点开看逐轮发言和工具调用",
        "table": "dwd_cus_service_dialogue_df", "id": "dialogue_id", "order": "`travel_date` DESC, `dialogue_id`",
        "cols": [("dialogue_id", "对话 ID", "id"), ("city_name", "城市", ""), ("attraction_name", "景区", ""), ("intent_type", "意图", ""),
                 ("scene_type", "场景", ""), ("first_question_content", "游客首问", "long"), ("turn_qty", "轮次", "num"), ("data_type", "类型", "")],
        "search": ["dialogue_id", "attraction_name", "dialogue_content"], "scenic": ["attraction_id", "attraction_name"], "city": "city_name",
        "enums": [("intent_type", "意图"), ("scene_type", "场景"), ("data_type", "类型"), ("dataset_split_type", "划分")],
        "import_hint": "python run.py import-ref --only cs"},
    "cs_master": {
        "name": "携程景点主档", "use": "CS 改写：原始对话里的携程景点（attraction_id = ctrip_<businessId>）先对到 poiId，再对到我们的景区；七城、一行一个景点",
        "table": "dim_prd_attraction_df", "id": "ctrip_poi_id", "order": "`city_name`, `seq_no`",
        "cols": [("ctrip_poi_id", "poiId", "id"), ("attraction_name", "景区", ""), ("city_name", "城市", ""), ("attraction_level", "等级", ""),
                 ("rating_score", "评分", "num"), ("ticket_min_price_amt", "最低票价", ""), ("open_time_recent_desc", "近期开放时间", "long"),
                 ("ctrip_business_id", "businessId", "")],
        "search": ["ctrip_poi_id", "ctrip_business_id", "attraction_name", "tag_names"], "scenic": ["ctrip_poi_id", "attraction_name"],  # 城市用下拉（七城）
        "enums": [("city_name", "城市"), ("attraction_level", "等级"), ("poi_type", "类型")], "import_hint": "python run.py import-ref --only cs"},
    "woz": {
        "name": "WOZ 景点对话", "use": "CS 扩展：RiSAWOZ / CrossWOZ 训练集里景点领域的对话，只学游客怎么问、客服怎么接，景点名和事实一律不用",
        "table": "dwd_ref_woz_dialogue_df", "id": "dialogue_id", "order": "`dialogue_id`",
        "cols": [("dialogue_id", "对话 ID", "id"), ("dataset_name", "数据集", ""), ("topic_names", "话题", ""), ("attraction_names", "景点", ""),
              ("first_question_content", "游客首问", "long"), ("turn_qty", "发言", "num")],
        "search": ["dialogue_id", "attraction_names", "dialogue_content"], "enums": [("dataset_name", "数据集")], "import_hint": "python run.py import-ref --only woz"},
    "guide": {
        "name": "景区讲解包", "use": "CS 扩展 / GE / NAR：讲解正文 + 带出处的事实（只有 OTA / 旅游社区出处的事实生成时不用）",
        "table": GUIDE.format("content"), "id": "content_id", "order": "`travel_date` DESC, `scenic_id`, `content_id`",
        "cols": [("content_id", "讲解 ID", "id"), ("scenic_name", "景区", ""), ("attraction_name", "景点", ""), ("city_name", "城市", ""),
                 ("guide_topic_name", "主题", ""), ("guide_title_name", "标题", ""), ("guide_content_text", "讲解正文", "long"), ("guide_fact_qty", "事实", "num")],
        "search": ["content_id", "guide_title_name", "guide_content_text"], "scenic": ["scenic_id", "scenic_name", "attraction_name", "poi_id"], "city": "city_name",
        "enums": [("guide_topic_name", "主题"), ("collect_batch_id", "批次")], "import_hint": "python run.py import-ref --only guide"},
    "redqa": {
        "name": "RedAttractionQA", "use": "CS 扩展 / GE / NAR：红色景点阅读理解问答，段落里点名的景点能唯一对上我们景区表的当这个景区的事实（只用 train）",
        "table": "dwd_ref_red_attraction_qa_df", "id": "qa_id", "order": "`split_type` DESC, `item_seq`",
        "cols": [("qa_id", "问答 ID", "id"), ("split_type", "划分", ""), ("question_content", "问题", ""), ("answer_content", "答案", ""),
              ("passage_content", "段落", "long")],
        "search": ["qa_id", "question_content", "passage_content"], "enums": [("split_type", "划分")], "import_hint": "python run.py import-ref --only redqa"},
    "image": {
        "name": "点评图片", "use": "IMG：已核对 POI 的携程点评图片，每张图标注是哪个景点（候选 + 图特征 + 推理链）",
        "table": T.image, "id": "id", "order": "`id` DESC",
        "cols": [("image_url", "图片", "img"), ("id", "ID", "id"), ("scenic_name", "景区", ""), ("poi_name", "POI", ""), ("city", "城市", ""),
              ("review_score", "评分", "num"), ("review_content", "点评", "long"), ("review_publish_time", "点评时间", "time")],
        "search": ["record_id", "review_content", "poi_name"], "scenic": ["scenic_id", "scenic_name", "poi_name"], "city": "city",
        "enums": [("tourist_type", "出游类型")], "import_hint": "「图片采集」页采集，或任务中心跑采集任务"},
    "sen_comment": {
        "name": "评论表", "use": "SEN：客户社交媒体评论，一行一条；AI 标注结果写回同一行的 AI 结果列（人工复核的 flag 1/2/3/5 不动）",
        "table": T.sen_comment, "id": "comment_uk", "order": "`id` DESC", "private": SEN_PRIVATE,
        "cols": [("id", "ID", "id"), ("scenic_name", "景区", ""), ("channel", "渠道", ""), ("content", "评论", "long"), ("image_list", "配图", "imgs"),
              ("publish_time", "发布时间", "time"), ("sentiment_label", "AI 情感", ""), ("label_review_flag", "标注状态", "num")],
        "search": ["comment_uk", "comment_id", "content"], "scenic": ["scenic_id", "scenic_name"],
        "enums": [("channel", "渠道"), ("label_review_flag", "标注状态")], "import_hint": "客户评论表，由客户侧写入"},
    # 前身项目（hq_data/tools/q_data）的交付数据：python run.py import-delivery 入库，或数据地图「补齐缺的表」自动从 data/delivery 写入
    "dlv_cs": {
        "name": "已交付 · 客服会话", "use": "前身项目交付的客服会话（一通一行，逐轮在轮次表；source 是生成溯源）：看已经交过的口径和问法，CS 生成时别重复",
        "table": T.cs_session, "id": "session_id", "order": "`travel_date` DESC, `session_id`",
        "cols": [("session_id", "会话 ID", "id"), ("scenic_name", "景区", ""), ("channel", "渠道", ""), ("start_time", "开始时间", "time"),
                 ("end_type", "结束方式", ""), ("turn_cnt", "消息", "num"), ("satisfaction_score", "满意度", "num")],
        "search": ["session_id", "scenic_name"], "scenic": ["scenic_id", "scenic_name"],
        "enums": [("channel", "渠道"), ("end_type", "结束方式")], "import_hint": "python run.py import-delivery --only cs（文件放 data/delivery/客服会话.zip）"},
    "dlv_ge": {
        "name": "已交付 · 讲解内容评价", "use": "前身项目交付的 GE 样本：讲解转写 + 知识条目 + 标准答案（结论、分项分、问题清单）",
        "table": T.guide_eval, "id": "eval_task_id", "order": "`travel_date` DESC, `eval_task_id`",
        "cols": [("eval_task_id", "样本 ID", "id"), ("scenic_name", "景区", ""), ("poi_name", "景点", ""), ("city_name", "城市", ""),
                 ("verdict", "结论", ""), ("total_score", "总分", "num"), ("issue_cnt", "问题", "num"), ("needs_review", "需复核", "num")],
        "search": ["eval_task_id", "poi_name"], "scenic": ["scenic_id", "scenic_name", "poi_name"], "city": "city_name",
        "enums": [("verdict", "结论"), ("kb_kind", "知识来源")], "import_hint": "python run.py import-delivery --only eval（文件放 data/delivery/讲解内容评价.zip）"},
    "dlv_nar": {
        "name": "已交付 · 个性化讲解", "use": "前身项目交付的 NAR 样本：子景点知识 + 游客画像 + 任务参数 + 参考讲解词",
        "table": T.guide_narr, "id": "request_id", "order": "`travel_date` DESC, `request_id`",
        "cols": [("request_id", "样本 ID", "id"), ("scenic_name", "景区", ""), ("sub_poi_name", "子景点", ""), ("city_name", "城市", ""),
                 ("visitor_group", "客群", ""), ("char_count", "字数", "num"), ("char_limit", "上限", "num"), ("needs_review", "需复核", "num")],
        "search": ["request_id", "sub_poi_name"], "scenic": ["scenic_id", "scenic_name", "sub_poi_name"], "city": "city_name",
        "enums": [("visitor_group", "客群"), ("kb_kind", "知识来源")], "import_hint": "python run.py import-delivery --only narr（文件放 data/delivery/个性化讲解.zip）"},
    "dlv_img": {
        "name": "已交付 · 景区景点图片", "use": "景点图片交付表（客户的按天分区表）：前身项目交付的图片，以及工作台采集同步写入的",
        "table": T.ods_image, "id": "record_id", "order": "`travel_date` DESC, `record_id`",
        "cols": [("image_url", "图片", "img"), ("record_id", "记录 ID", "id"), ("scenic_name", "景区", ""), ("poi_name", "POI", ""), ("city", "城市", ""),
                 ("width", "宽", "num"), ("height", "高", "num"), ("collect_time", "采集时间", "time")],
        "search": ["record_id", "poi_name", "scenic_name"], "scenic": ["scenic_id", "scenic_name", "poi_name"], "city": "city",
        "enums": [("province", "省份"), ("data_source", "来源")], "import_hint": "python run.py import-delivery --only img（文件放 data/delivery/景区景点图片.zip）"},
}
DS_SOURCES = {"cs": ["cs_dialogue", "cs_master", "woz", "guide", "redqa", "dlv_cs"], "ge": ["guide", "redqa", "dlv_ge"], "nar": ["guide", "redqa", "dlv_nar"],
              "img": ["image", "dlv_img"], "sen": ["sen_comment"]}
FLAG_NAME = {0: "未标注", 1: "人工 1", 2: "人工 2", 3: "人工 3", 4: "AI 成功", 5: "人工 5", 6: "AI 需复核"}

_cache = {}


def _cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    v = fn()
    _cache[key] = (time.time(), v)
    return v


def columns(table):
    """{列名: 列注释}（按表里的顺序）；表不存在为 None。"""
    def load():
        with cursor() as cur:
            cur.execute("SELECT COLUMN_NAME, COLUMN_COMMENT FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
                        "ORDER BY ORDINAL_POSITION", (table,))
            rows = cur.fetchall()
        return {r["COLUMN_NAME"]: r["COLUMN_COMMENT"] or "" for r in rows} or None
    return _cached(("cols", table), 60, load)


def source(key):
    if key not in SOURCES:
        raise ValueError(f"没有这个语料：{key}")
    return SOURCES[key]


def _plain(v):
    if isinstance(v, (datetime, date)):
        return str(v)[:19]
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray)):
        return f"<{len(v)} 字节>"
    return v


def _imgs(v):
    try:
        x = json.loads(v) if isinstance(v, str) else v
    except ValueError:
        return []
    x = x if isinstance(x, list) else [x] if x else []
    return [u if isinstance(u, str) else (u.get("url") or u.get("src") or "") for u in x if u][:6]


def sources(ds):
    """这个数据集的语料：名称、用途、表、是否已入库、估算行数、可筛选的枚举列（取值 + 条数）。"""
    out = []
    for k in DS_SOURCES.get(ds, []):
        s = SOURCES[k]
        cols = columns(s["table"])
        info = {"key": k, "name": s["name"], "use": s["use"], "table": s["table"], "exists": cols is not None, "hint": s["import_hint"],
                    "columns": [{"col": c, "title": t, "kind": kind} for c, t, kind in s["cols"] if cols and c in cols],
                    "scenic": bool(cols and any(c in cols for c in s.get("scenic", []))), "city": bool(cols and s.get("city") in (cols or {})),
                    "rows": None, "enums": []}
        if cols:
            info["rows"] = _cached(("rows", s["table"]), 300, lambda s=s: _estimate(s["table"]))
            info["enums"] = [{"col": c, "title": t, "options": _cached(("enum", s["table"], c), 600, lambda s=s, c=c: _enum(s["table"], c))}
                             for c, t in s.get("enums", []) if c in cols]
        out.append(info)
    return out


def _estimate(table):
    with cursor() as cur:
        cur.execute("SELECT TABLE_ROWS FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s", (table,))
        r = cur.fetchone()
    return int(r["TABLE_ROWS"] or 0) if r else 0


def _enum(table, col):
    with cursor() as cur:
        cur.execute(f"SELECT {ident(col)} AS v, COUNT(*) AS n FROM {ident(table)} GROUP BY {ident(col)} ORDER BY n DESC LIMIT 40")
        rows = cur.fetchall()
    out = []
    for r in rows:
        v = _plain(r["v"])
        label = "（空）" if v in (None, "") else FLAG_NAME.get(v, str(v)) if col == "label_review_flag" else str(v)
        out.append({"value": "" if v is None else str(v), "label": label, "n": int(r["n"])})
    return out


def where(s, cols, f):
    """筛选条件 → (WHERE 子句, 参数)。f：q 关键词、scenic 景区（逗号分隔，ID 精确 / 名称包含）、city 城市、enum {列: 值}。"""
    conds, ps = [], []
    q = (f.get("q") or "").strip()
    if q:
        parts = [f"{ident(s['id'])} = %s"]
        ps.append(q)
        for c in s.get("search", []):
            if c in cols and c != s["id"]:
                parts.append(f"{ident(c)} LIKE %s")
                ps.append(f"%{q}%")
        conds.append("(" + " OR ".join(parts) + ")")
    scen = [x.strip() for x in str(f.get("scenic") or "").replace("，", ",").split(",") if x.strip()]
    scols = [c for c in s.get("scenic", []) if c in cols]
    if scen and scols:
        parts = []
        for v in scen:
            for c in scols:
                parts.append(f"{ident(c)} = %s" if c.endswith("_id") else f"{ident(c)} LIKE %s")
                ps.append(v if c.endswith("_id") else f"%{v}%")
        conds.append("(" + " OR ".join(parts) + ")")
    city = (f.get("city") or "").strip()
    if city and s.get("city") in cols:
        conds.append(f"{ident(s['city'])} LIKE %s")
        ps.append(f"%{city.rstrip('市')}%")
    for c, v in (f.get("enum") or {}).items():
        if c in cols and c in dict(s.get("enums", [])) and v != "":
            conds.append(f"{ident(c)} = %s")
            ps.append(v)
    return (" WHERE " + " AND ".join(conds)) if conds else "", ps


def list_page(key, f, offset=0, limit=50):
    s = source(key)
    cols = columns(s["table"])
    if cols is None:
        raise RuntimeError(f"表 {s['table']} 还没有：{s['import_hint']}")
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, min(int(offset or 0), CAP))
    w, ps = where(s, cols, f)
    sel = []
    for c, _, kind in s["cols"]:
        if c in cols:
            sel.append(f"LEFT({ident(c)}, {PREVIEW}) AS {ident(c)}" if kind == "long" else ident(c))
    if s["id"] not in [c for c, _, _ in s["cols"]]:
        sel.append(ident(s["id"]))
    t = ident(s["table"])
    with cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS n FROM (SELECT 1 FROM {t}{w} LIMIT {CAP + 1}) x", ps)
        total = int(cur.fetchone()["n"])
        cur.execute(f"SELECT {', '.join(sel)} FROM {t}{w} ORDER BY {s['order']} LIMIT %s OFFSET %s", [*ps, limit, offset])
        rows = cur.fetchall()
    items = []
    for r in rows:
        x = {k: _plain(v) for k, v in r.items()}
        for c, _, kind in s["cols"]:
            if kind == "imgs" and c in x:
                x[c] = _imgs(x[c])
        x["_id"] = str(x.get(s["id"]) if x.get(s["id"]) is not None else "")
        items.append(x)
    return {"items": items, "total": min(total, CAP), "capped": total > CAP}


def get_item(key, rid):
    """一条的全文：字段（列注释作说明）+ 按语料类型展开的内容（对话逐轮、讲解事实和出处、配图、问答段落、评论的写回结果）。"""
    s = source(key)
    cols = columns(s["table"])
    if cols is None:
        raise RuntimeError(f"表 {s['table']} 还没有：{s['import_hint']}")
    private = set(s.get("private", ()))
    sel = ", ".join(ident(c) for c in cols if c not in private)
    order = " ORDER BY `travel_date` DESC" if "travel_date" in cols else ""
    with cursor() as cur:
        cur.execute(f"SELECT {sel} FROM {ident(s['table'])} WHERE {ident(s['id'])} = %s{order} LIMIT 1", (rid,))
        row = cur.fetchone()
        if not row:
            return None
        extra = EXTRA.get(key, lambda cur, row: {})(cur, row)
    fields = [{"col": c, "label": cols[c], "value": _plain(v)} for c, v in row.items() if not (c == "record_json" and extra.get("record"))]
    title = next((row.get(c) for c in ("guide_title_name", "attraction_name", "scenic_name", "question_content", "dialogue_id") if row.get(c)), rid)
    return dict(key=key, id=str(rid), title=str(title)[:60], fields=fields, **extra)


# ---------------------------------------------------------------- 按语料展开
def _turns(table, did, date=None):
    def go(cur, row):
        cols = columns(table)
        if cols is None:
            return {}
        w, ps = "`dialogue_id` = %s", [row.get(did)]
        if date and "travel_date" in cols and row.get(date) is not None:
            w += " AND `travel_date` = %s"
            ps.append(row[date])
        extra = "".join(f", {ident(c)}" for c in ("tool_name", "tool_args_content", "knowledge_ref_codes") if c in cols)
        cur.execute(f"SELECT `turn_seq`, `role_type`, `turn_content`{extra} FROM {ident(table)} WHERE {w} ORDER BY `turn_seq`", ps)
        return {"turns": [{"seq": r["turn_seq"], "role": r["role_type"] or "", "text": r["turn_content"] or "", "tool": r.get("tool_name"),
                           "tool_args": r.get("tool_args_content"), "refs": r.get("knowledge_ref_codes")} for r in cur.fetchall()]}
    return go


def _src(r):
    return {"id": r["source_id"], "url": r["source_url"], "title": r["source_title_name"], "publisher": r["source_publisher_name"],
            "type": SOURCE_TYPE.get(str(r["source_type"]), str(r["source_type"]))}


def _guide(cur, row):
    """讲解正文 + 事实（每条带出处）+ 整条讲解的出处。讲解包按采集批次入库，同一个讲解 ID 只取这一行所在批次的。"""
    cid = row.get("content_id")
    out = {"text": row.get("guide_content_text") or ""}
    fact, rel, crel, src = GUIDE.format("fact"), GUIDE.format("fact_source_rel"), GUIDE.format("content_source_rel"), GUIDE.format("source")
    batch = row.get("collect_batch_id")

    def scope(alias, table):
        if batch is not None and "collect_batch_id" in (columns(table) or {}):
            return f" AND {alias}`collect_batch_id` = %s", [batch]
        return "", []
    if columns(fact) is None:
        return out
    w, ps = scope("", fact)
    cur.execute(f"SELECT DISTINCT `fact_seq_no`, `fact_attr_name`, `fact_attr_value` FROM {ident(fact)} WHERE `content_id` = %s{w} ORDER BY `fact_seq_no`", [cid, *ps])
    facts = [{"seq": r["fact_seq_no"], "attr": r["fact_attr_name"], "value": r["fact_attr_value"], "sources": []} for r in cur.fetchall()]
    if columns(src) is not None:
        sel = "s.`source_id`, s.`source_type`, s.`source_url`, s.`source_title_name`, s.`source_publisher_name`"
        sw = " AND s.`collect_batch_id` = r.`collect_batch_id`" if "collect_batch_id" in (columns(src) or {}) and "collect_batch_id" in (columns(rel) or {}) else ""
        if columns(rel) is not None:
            w, ps = scope("r.", rel)
            cur.execute(f"SELECT DISTINCT r.`fact_seq_no`, {sel} FROM {ident(rel)} r JOIN {ident(src)} s ON s.`source_id` = r.`source_id`{sw} "
                        f"WHERE r.`content_id` = %s{w}", [cid, *ps])
            by = {}
            for r in cur.fetchall():
                by.setdefault(str(r["fact_seq_no"]), []).append(_src(r))
            for x in facts:
                x["sources"] = by.get(str(x["seq"]), [])
        if columns(crel) is not None:
            sw2 = sw if "collect_batch_id" in (columns(crel) or {}) else ""
            w, ps = scope("r.", crel)
            cur.execute(f"SELECT DISTINCT {sel} FROM {ident(crel)} r JOIN {ident(src)} s ON s.`source_id` = r.`source_id`{sw2} WHERE r.`content_id` = %s{w}",
                        [cid, *ps])
            out["sources"] = [_src(r) for r in cur.fetchall()]
    out["facts"] = facts
    return out


def _master(cur, row):
    return {"text": row.get("attraction_brief_desc") or ""}


SOURCE_TYPE = {"1": "景区运营方官网", "2": "政府网站", "3": "博物馆或文物机构", "4": "UNESCO官网", "5": "其他机构媒体学术",
               "6": "OTA平台", "7": "旅游内容社区", "8": "公开公众号文章", "9": "公开音视频讲解文字"}


def _redqa(cur, row):
    ps = None
    if row.get("passages_json"):
        try:
            ps = json.loads(row["passages_json"])
        except ValueError:
            ps = None
    return {"passages": ps or [{"passage": row.get("passage_content"), "answer": row.get("answer_content")}]}


def _image(cur, row):
    return {"images": [row.get("image_url")] if row.get("image_url") else [], "text": row.get("review_content") or ""}


def _sen(cur, row):
    raw = standard.sen_raw(dict(row))
    for k in SEN_PRIVATE:
        raw.pop(k, None)
    if "extra_content" in row:  # 「全部字段」里也只给去掉头像、详情链接后的（extra_content 不进 raw）
        ex = standard._json_col(row.get("extra_content"))
        if isinstance(ex, dict):
            ex = {k: v for k, v in ex.items() if k not in standard.SEN_EXTRA_HIDDEN}
        row["extra_content"] = json.dumps(ex, ensure_ascii=False) if isinstance(ex, (dict, list)) else ex
    ai = {c: _plain(row.get(c)) for c in ("sentiment_label", "sentiment_score", "dimension_tags", "entity_tags", "keyword_tags",
                                          "aggregation_keyword_tags", "attribution_details", "label_review_flag") if c in row}
    for c, v in ai.items():
        if isinstance(v, str) and v[:1] in "[{":
            try:
                ai[c] = json.loads(v)
            except ValueError:
                pass
    return {"images": raw.get("image_list") or [], "text": raw.get("content") or "", "raw": raw, "writeback": ai,
            "flag": FLAG_NAME.get(_plain(row.get("label_review_flag")), row.get("label_review_flag"))}


def _dlv_cs(cur, row):
    """已交付的客服会话 → 交付格式（会话字段 + turns + source），页面按生成结果的样子展示。"""
    if columns(T.cs_turn) is None:
        return {}
    cur.execute(f"SELECT `turn_no`, `role`, `msg_type`, `msg_text`, `agent_id`, `msg_ts`, `source` FROM {ident(T.cs_turn)} "
                "WHERE `session_id` = %s AND `travel_date` = %s ORDER BY `turn_no`", (row.get("session_id"), row.get("travel_date")))
    ts = cur.fetchall()
    src = {}
    if ts and ts[0].get("source"):
        try:
            src = json.loads(ts[0]["source"])
        except ValueError:
            src = {}
    rec = {k: _plain(row.get(k)) for k in ("session_id", "channel", "visitor_id", "scenic_id", "scenic_name", "start_time", "related_order_id")}
    rec["turns"] = [{"turn": t["turn_no"], "role": t["role"], "msg_type": t["msg_type"], "text": t["msg_text"], "ts": str(t["msg_ts"])[11:19] if t["msg_ts"] else None,
                     **({"agent_id": t["agent_id"]} if t["agent_id"] else {})} for t in ts]
    rec.update({k: _plain(row.get(k)) for k in ("end_type", "satisfaction_score", "session_duration_sec")}, source=src)
    return {"record": rec}


def _dlv_json(cur, row):
    """GE / NAR 样本：record_json 就是完整的交付格式。"""
    try:
        return {"record": json.loads(row.get("record_json") or "")}
    except ValueError:
        return {}


EXTRA = {
    "dlv_cs": _dlv_cs, "dlv_ge": _dlv_json, "dlv_nar": _dlv_json, "dlv_img": lambda cur, row: {"images": [row["image_url"]] if row.get("image_url") else []},
    "cs_dialogue": _turns("dwd_cus_service_dialogue_turn_df", "dialogue_id", "travel_date"),
    "woz": _turns("dwd_ref_woz_dialogue_turn_df", "dialogue_id"),
    "cs_master": _master, "guide": _guide, "redqa": _redqa, "image": _image, "sen_comment": _sen,
}
