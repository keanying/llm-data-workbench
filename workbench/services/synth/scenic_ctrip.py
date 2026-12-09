"""景区携程资料（表 dim_prd_scenic_ctrip_ticket_price_f，python run.py import-ticket-price 导入）：读取、清洗、挂到景区行上。

    load(data_dir, log, use_db, ids)   {scenic_id: 原始行}：先查库，库连不上 / 没这张表 / 空表时读 data/ticket/ 下最新的 CSV；只留能用的
    attach(rows, data_dir, log, ...)   把清洗后的字段挂到景区行上（row["ctrip_*"]），返回票种列表（给 cs_expand.attach_tickets）

能用 = 匹配上了携程景点，且不是「按名称匹配但坐标离景区超过 5 公里」（可能对错了景点）。
挂到景区行上的字段（客服扩写 cs_expand、讲解 GE / NAR guide_synth 用）：
    ctrip_intro               景区介绍（按句截到 500 字）
    ctrip_open_time           开放时间（和景区表开门时间对不上的不用）
    ctrip_preferential_policy 优待政策（儿童 / 老人 / 学生 / 军人…，去掉「以上信息仅供参考，以景区当天披露为准」这类话）
    ctrip_official_phone      官方电话
    ctrip_fac_parking / ctrip_fac_transport / ctrip_fac_guide / ctrip_fac_service   服务设施按用途分四组（WIFI 账号密码不用）
"""
import re
from pathlib import Path

OTA_FAR_KM = 5
FIELDS = ("ctrip_intro", "ctrip_open_time", "ctrip_preferential_policy", "ctrip_official_phone",
          "ctrip_fac_parking", "ctrip_fac_transport", "ctrip_fac_guide", "ctrip_fac_service")
LABELS = {"ctrip_intro": "景区介绍（携程）", "ctrip_open_time": "开放时间（携程）", "ctrip_preferential_policy": "优待政策",
          "ctrip_official_phone": "官方电话", "ctrip_fac_parking": "停车场", "ctrip_fac_transport": "园内交通",
          "ctrip_fac_guide": "讲解 / 导览", "ctrip_fac_service": "服务设施"}
FAC_GROUP = {"停车场": "ctrip_fac_parking",
             "园内交通": "ctrip_fac_transport", "缆车": "ctrip_fac_transport", "魔毯": "ctrip_fac_transport", "观光车": "ctrip_fac_transport",
             "游船": "ctrip_fac_transport", "索道": "ctrip_fac_transport",
             "景区讲解": "ctrip_fac_guide", "讲解器租赁": "ctrip_fac_guide", "景区地图": "ctrip_fac_guide"}
FAC_SKIP = {"WIFI", "WiFi", "wifi"}  # 账号密码不给模型；有 WIFI 只说「有免费 WIFI」
TAGS = {"随买随用": "买完即可入园", "可订今日": "当天可订", "可订明日": "最早订明天", "随时退": "未使用可随时退",
        "需提前预约": "需提前预约", "预售中": "预售中", "无需换票": "无需换票"}
TAG_RE = re.compile(r"^提前(\d+)天预约$")
DISCLAIM_RE = re.compile(r"[^；。]*(?:仅供参考|以[^；。]{0,12}(?:披露|公布|公告|为准)|留意[^；。]{0,16}(?:公告|通知|官网|网站))[^；。]*[；。]?")
TIME_RE = re.compile(r"(\d{1,2})[:：](\d{2})")


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _s(v):
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _cut(text, cap, seps="。！？；"):
    """按句截到 cap 字以内（至少保留第一句的前 cap 字）。"""
    if len(text) <= cap:
        return text
    head = text[:cap]
    i = max(head.rfind(s) for s in seps)
    return head[:i + 1] if i >= cap // 3 else head.rstrip("，、,") + "…"


def usable(r):
    mt = str(r.get("ctrip_match_status") or "")
    return bool(mt) and mt != "unmatched" and not (mt.startswith("name_") and _f(r.get("ctrip_distance_km")) > OTA_FAR_KM)


# ---------------------------------------------------------------- 读取
def load(data_dir=None, log=print, use_db=True, ids=None):
    """{scenic_id: 原始行}（只留能用的；ids 给了就只要这些景区）。"""
    from workbench.services.importers import import_ticket_price as tp
    rows, where = [], ""
    if use_db:
        try:
            from workbench.core import db
            with db.cursor() as cur:
                if db.table_exists(cur, tp.TABLE):
                    cur.execute(f"SELECT {','.join(tp.NAMES)} FROM {tp.TABLE}")
                    rows, where = cur.fetchall(), f"库表 {tp.TABLE.strip('`')}"
        except Exception as e:  # 库连不上 / 旧版表缺列：读本地文件
            log(f"景区携程资料：查库失败（{type(e).__name__}），改读本地文件")
            rows = []
    if not rows:
        d = Path(data_dir) / "ticket" if data_dir else None
        fs = sorted(d.glob(tp.PATTERN)) if d and d.is_dir() else []
        f = fs[-1] if fs else tp.default_csv()
        if f:
            rows, where = tp.read_rows(f), f"本地文件 {Path(f).name}"
    out = {str(r["scenic_id"]): r for r in rows if usable(r) and (ids is None or str(r["scenic_id"]) in ids)}
    if rows:
        log(f"景区携程资料（{where}）：{len(rows)} 个景区，" + (f"本次景区里能用的 {len(out)} 个" if ids is not None else f"能用的 {len(out)} 个"))
    return out


# ---------------------------------------------------------------- 票种
def tickets(r):
    """一行 → 票种（和补充模板同一格式）。和景区表自相矛盾（一边免费一边收费、起售价超过成人票两倍）的不用。"""
    if not usable(r):
        return []
    kind = _s(r.get("ctrip_price_type_desc"))
    orig_free = _s(r.get("is_free_flag")) in ("1", "True")
    orig_max = max(_f(r.get(c)) for c in ("ticket_adult_weekday_amt", "ticket_adult_peak_amt", "ticket_adult_low_amt"))
    tags = []
    for t in re.split(r"[,，|]", _s(r.get("ctrip_booking_tags"))):
        t = t.strip()
        m = TAG_RE.match(t)
        if t in TAGS or m:
            tags.append(TAGS.get(t) or f"需提前 {m.group(1)} 天预约")
    base = dict(scenic_id=_s(r.get("scenic_id")), scenic_name=_s(r.get("scenic_name")), who="", min_people="", advance="", include="",
                updated=_s(r.get("ctrip_fetch_time"))[:10], source="ctrip")
    price = _f(r.get("ctrip_price"))
    num = lambda x: f"{x:g}"  # noqa: E731
    if kind in ("门票", "门市价") and price > 0:
        if orig_free or (orig_max and price > 2 * orig_max):
            return []
        market = _f(r.get("ctrip_market_price"))
        if kind == "门票":
            return [dict(base, name="线上购票起售价", price=num(price), list_price=num(market) if market > price else "",
                         who="不同票种价格不同，这是最低一档", channel="线上购票", note="；".join(tags))]
        return [dict(base, name="门市价", price=num(price), list_price="", channel="景区窗口", note="；".join(tags))]
    if kind in ("免费", "免费预约", "限时免费"):
        if not orig_free and orig_max > 0:
            return []
        note = {"免费": "免费开放", "免费预约": "免费，但需提前预约", "限时免费": "限时免费"}[kind]
        return [dict(base, name="门票", price="0", list_price="", channel="", note="；".join([note] + tags))]
    return []


# ---------------------------------------------------------------- 详情字段清洗
def policy(r, cap=600):
    """优待政策：去掉免责话术（「以上信息仅供参考」「以景区当天披露为准」），整理标点，按条截断。"""
    t = _s(r.get("ctrip_preferential_policy"))
    if not t:
        return None
    t = DISCLAIM_RE.sub("", t)
    t = re.sub(r"补充说明：\s*(?=；|$)", "", t)
    t = re.sub(r"[。.]\s*[，,]", "，", t)
    t = re.sub(r"；{2,}", "；", t).strip("；，。 ")
    return _cut(t, cap, "；") if len(t) >= 4 else None


CROWD = {"儿童": r"^(儿童|未成年|婴幼儿|幼儿|小童|身高)", "老人": r"^(老人|老年|长者)", "学生": r"^(学生|大学生|中小学生|未成年)"}
_HEAD = re.compile(r"^([^：，。；]{1,12})：")


def policy_items(text):
    """优待政策（policy() 清洗后的）→ [(人群, 这一条)]。「儿童：…；6 周岁至 18 周岁…，优惠；学生：…」里没有人群开头的半句归到上一条。"""
    out = []
    for seg in (text or "").split("；"):
        seg = seg.strip()
        if not seg:
            continue
        m = _HEAD.match(seg)
        if m or not out:
            out.append([m.group(1) if m else "", seg])
        else:
            out[-1][1] += "；" + seg
    return [(h, t) for h, t in out if h and h != "补充说明"]


def policy_for(text, crowds, cap=90, n=2):
    """挑出和这些人群（儿童 / 老人 / 学生）相关的优待政策，每条按句截到 cap 字，最多 n 条。"""
    out = []
    for head, seg in policy_items(text):
        if any(re.match(CROWD[c], head) for c in crowds if c in CROWD):
            out.append(_cut(seg, cap, "；，。"))
    return out[:n]


def guide_service(row, cap=80):
    """服务设施里的讲解服务（景区讲解 / 讲解器租赁）：一句话，没有返回 None。"""
    for item in str(row.get("ctrip_fac_guide") or "").split(" | "):
        if "讲解" in item.split("：", 1)[0]:
            t = re.sub(r"备注：", "", item).replace("：：", "：").strip("；。 ")
            return _cut(t, cap, "。；，") if len(t) > 6 else None
    return None


def _times(text):
    return {f"{int(h)}:{m}" for h, m in TIME_RE.findall(text or "")}


def open_time(r, row=None, cap=300):
    """开放时间：景区表有开门时间、携程写的时间里却没有它，或最晚入园和携程的停止入园对不上 → 两边矛盾，不用（免得模型说出两个时间）。"""
    t = _s(r.get("ctrip_open_time"))
    if not t:
        return None
    t = DISCLAIM_RE.sub("", t).strip("；。 ")
    if row is not None:
        mine = _times(" ".join(str(row.get(c) or "") for c in ("open_time_peak", "open_time_low")))
        theirs = _times(t)
        if mine and theirs and not (mine & theirs):
            return None
        last = _times(str(row.get("last_entry_time") or ""))
        stop = {f"{int(h)}:{m}" for h, m in re.findall(r"(\d{1,2})[:：](\d{2})\s*(?:停止入园|停止检票|停止售票)", t)}
        if last and stop and not (last & stop):  # 景区表最晚入园 21:00、携程写 21:30 停止入园 → 对不上
            return None
    return _cut(t, cap, "；") or None


def facilities(r, cap=500):
    """服务设施 → {分组字段: 文字}。一类设施一条（「停车场：名称：…；参考价格：…」），WIFI 只说有、不给账号密码。"""
    t = str(r.get("ctrip_service_facilities") or "")
    out = {}
    for seg in t.split("|"):
        seg = _s(seg)
        if "：" not in seg:
            continue
        kind, rest = seg.split("：", 1)
        kind = kind.strip()
        if kind in FAC_SKIP:
            item = "WIFI：有" + (f"（{m.group(1)}）" if (m := re.search(r"范围：([^；]+)", rest)) else "")
        else:
            rest = DISCLAIM_RE.sub("", rest).strip("；。 ")
            if not rest:
                continue
            item = f"{kind}：{_cut(rest, 200, '；')}"
        key = FAC_GROUP.get(kind, "ctrip_fac_service")
        if key == "ctrip_fac_parking":  # 字段名已经是「停车场」
            item = item[len("停车场："):] if item.startswith("停车场：") else item
        out.setdefault(key, []).append(item)
    return {k: _cut("；".join(v) if len(v) == 1 else " | ".join(v), cap, "|；") for k, v in out.items()}


def intro(r, cap=500):
    t = str(r.get("ctrip_intro") or "").strip()
    if not t:
        return None
    t = re.sub(r"[ \t　]+", " ", t)
    return _cut(re.sub(r"\s*\n+\s*", "", t), cap)


def phone(r):
    return _s(r.get("ctrip_official_phone")) or None


def fields(r, row=None):
    """清洗后的字段 {ctrip_*: 文字}（空的不给）。"""
    out = {"ctrip_intro": intro(r), "ctrip_open_time": open_time(r, row), "ctrip_preferential_policy": policy(r),
           "ctrip_official_phone": phone(r)}
    out.update(facilities(r))
    return {k: v for k, v in out.items() if v}


def attach(rows, data_dir=None, log=print, use_db=True, skip_tickets=()):
    """把携程资料挂到景区行上：row["ctrip_*"] = 清洗后的字段，row["_ctrip"] = 原始行；返回票种列表（skip_tickets 里的景区不要票种）。"""
    ids = {r["_id"] for r in rows}
    src = load(data_dir, log, use_db, ids)
    tks, n = [], 0
    for row in rows:
        r = src.get(row["_id"])
        if not r:
            continue
        row["_ctrip"] = r
        fs = fields(r, row)
        row.update(fs)
        n += bool(fs)
        if row["_id"] not in skip_tickets:
            tks += tickets(r)
    if src:
        log(f"景区携程资料：{n} 个景区挂上了介绍 / 开放时间 / 优待政策 / 电话 / 设施，{len({t['scenic_id'] for t in tks})} 个有票价")
    return tks
