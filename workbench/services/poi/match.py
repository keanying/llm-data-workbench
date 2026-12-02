"""名称 / 地址比对与自动审核判定（面板和 `run.py review auto` 共用）。

规则：至少有一条携程 POI「名称一致」，且「地址相近」或「同省市区」→ 自动审核通过；
保留：所有「地址相近」的 POI，以及与景区同省市区的「名称一致」POI 和子景点（name_keep）；
多个同名 POI 又不在一处时拿不准，不自动保留、不自动通过，留给人。

- 名称一致：去掉省/市/区县前缀、「景区/旅游区/风景区…」后缀后，与客户景区名或任一别名完全相同
  （子景点「xx景区-棠上人家」、分店「xx(某某店)」都不算）。
- 核心景点：携程名与客户表 scenic_core_spots 中某一项一致时标出来（只提示，不作为自动通过的条件）。
- 门牌一致：两边地址抽出「路/街/巷… + 门牌号」相同（如都是「虎坊路3号」），算地址相近。
- 同省市区：城市、区县都一致；区县判断不出来时，同城且坐标距离 ≤ 3km 也算。
- 地址相近：地址去掉省市前缀和标点后，字符二元组 Jaccard ≥ 0.4
  （与面板 panel.js 的 addrSim 同一算法、同一阈值）。
"""
import re

from workbench.core.geo import distance_m  # 坐标工具在基础设施层

SIMILAR = 0.4
_SUFFIXES = sorted(["国家级旅游度假区", "国家旅游度假区", "旅游度假区", "风景名胜区", "旅游风景区", "自然风景区",
                    "生态旅游区", "文化旅游区", "旅游景区", "风景区", "旅游区", "景区", "度假区", "景点"], key=len, reverse=True)


def norm_addr(a):
    a = re.sub(r"[（(][^)）]*[)）]", "", str(a or ""))
    a = re.sub(r"^中国", "", a)
    a = re.sub(r"^[^省]{2,8}省", "", a)
    a = re.sub(r"^(北京|上海|天津|重庆)市", "", a)
    a = re.sub(r"^[^市]{2,8}市", "", a)
    return re.sub(r"[\s,，。·\-—]", "", a)


def addr_sim(a, b):
    a, b = norm_addr(a), norm_addr(b)
    if len(a) < 2 or len(b) < 2:
        return None
    A = {a[i:i + 2] for i in range(len(a) - 1)}
    B = {b[i:i + 2] for i in range(len(b) - 1)}
    inter = len(A & B)
    return inter / (len(A) + len(B) - inter or 1)


_CUT = ("街道", "区", "县", "市", "镇", "乡")


def door(a):
    """地址里的「路/街/巷/胡同 + 门牌号」，如「陶然亭街道虎坊路3号(虎坊桥路口西南)」→「虎坊路3号」。没有门牌返回 None。"""
    a = re.sub(r"[（(][^)）]*[)）]", "", str(a or ""))
    a = re.sub(r"\s", "", a)
    m = re.search(r"(\d+)(?:-\d+)?号", a)
    if not m:
        return None
    pre = a[:m.start()]
    cut = max((pre.rfind(c) + len(c) for c in _CUT if c in pre), default=0)
    road = pre[cut:][-8:]
    if len(road) < 2 or not re.search(r"(路|街|道|巷|胡同|弄|里|坊|桥|村|园)$", road):
        return None
    return f"{road}{m.group(1)}号"


NEAR_M = 3000  # 区县判断不出来时，名称一致 + 同城 + 3km 内也算同一片区


def _prefixes(scenic):
    out = {"中国"}
    for k in ("province", "city", "district"):
        v = (scenic.get(k) or "").strip()
        if v:
            out.add(v)
            short = re.sub(r"(省|市|区|县|自治州|自治县|特别行政区)$", "", v)
            if len(short) >= 2:
                out.add(short)
    return sorted(out, key=len, reverse=True)


def norm_name(name, prefixes, strip_paren=True):
    """携程名里的括号多是分店/门店（「xx(某某店)」），所以携程名不去括号，只有客户景区名去。"""
    n = str(name or "")
    if strip_paren:
        n = re.sub(r"[（(【\[].*?[）)】\]]", "", n)
    n = re.sub(r"[\s·•]", "", n)
    for _ in range(3):  # 「上海市崇明区xx」这种多层前缀
        for p in prefixes:
            if n.startswith(p) and len(n) - len(p) >= 2:
                n = n[len(p):]
                break
        else:
            break
    for suf in _SUFFIXES:
        if n.endswith(suf) and len(n) - len(suf) >= 2:
            n = n[:-len(suf)]
            break
    return n


def scenic_names(scenic):
    names = [scenic.get("name") or ""] + re.split(r"[,，、;；/]", scenic.get("alias") or "")
    pre = _prefixes(scenic)
    return {x for x in (norm_name(n, pre) for n in names if n and n.strip()) if len(x) >= 2}


# 各地都有、拿去搜没有区分度的核心景点名
GENERIC_SPOTS = {"大雄宝殿", "天王殿", "观音殿", "藏经阁", "钟楼", "鼓楼", "山门", "牌坊", "停车场", "游客中心", "游客服务中心",
                 "售票处", "广场", "观景台", "观景平台", "步道", "栈道", "码头", "索道", "厕所", "餐厅", "商业街", "入口", "出口"}


def core_spots(scenic):
    """客户表的核心景点（去重、去掉通用名和与景区名/别名重复的）。"""
    names = {scenic.get("name") or ""} | {x.strip() for x in re.split(r"[,，、;；/]", scenic.get("alias") or "")}
    out = []
    for x in re.split(r"[,，、;；/]", scenic.get("core_spots") or ""):
        x = re.sub(r"[（(].*?[）)]", "", x).strip()
        if len(x) >= 2 and x not in GENERIC_SPOTS and x not in names and x not in out:
            out.append(x)
    return out


def _short(v):
    return re.sub(r"(省|市|区|县|自治州|自治县|特别行政区)$", "", (v or "").strip())


def _strip_upper(d):
    """「浙江省西湖区」「北京市海淀区」→「西湖区」「海淀区」。"""
    return re.sub(r"^([^省]{2,7}省)?([^市]{2,7}市)?", "", (d or "").strip()) or (d or "").strip()


def same_area(it, scenic, near=False):
    """携程结果是否和景区同省、同市、同区县。
    市：看结果的 city 字段，没有就看地址；区县：看结果的区县（携程主档）或地址里是否含景区的区县名。判断不了算不同。"""
    city, dist = _short(scenic.get("city")), _short(scenic.get("district"))
    a = it.get("address") or ""
    c = _short(it.get("city"))
    d = _short(_strip_upper(it.get("district")))
    if c and city:
        city_ok = city in c or c in city
    else:
        city_ok = bool(a) and (city in a or (len(dist) >= 2 and dist in a))
    if near and not city_ok and not c:  # 结果既没城市字段、地址又没写城市，但就在旁边
        city_ok = True
    if not dist:  # 客户表没填区县，只比到市
        return city_ok
    dist_ok = (len(d) >= 2 and (dist in d or d in dist)) or (len(dist) >= 2 and dist in a) or near
    return city_ok and dist_ok


PROVINCES = ["内蒙古", "黑龙江", "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "江苏", "浙江", "安徽", "福建", "江西", "山东",
             "河南", "湖北", "湖南", "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾", "广西", "西藏", "宁夏", "新疆", "香港", "澳门"]
NEAR_KEEP_M = 30000   # 30km 内的结果不管写的哪个市都算本地（跨市边界的景点）
FAR_M = 80000         # 80km 外、又对不上省市的算异地


def _province_of(addr):
    a = re.sub(r"\s+", "", addr or "")
    for p in PROVINCES:
        if a.startswith(p):
            return p
    return None


def out_of_area(it, scenic):
    """携程结果和客户景区不在同一省 / 市（如景区在云南保山，结果在湖北襄阳）→ True：不展示、不参与自动判断、不发给 AI。
    依据：坐标距离、地址开头的省份、结果的城市 / 区县字段和地址里是否出现景区的市或区县名。信息不够判断时算本地（照常展示）。"""
    dm = distance_m(it.get("lat"), it.get("lng"), scenic.get("lat"), scenic.get("lng"))
    if dm is not None and dm <= NEAR_KEEP_M:
        return False
    a = re.sub(r"\s+", "", it.get("address") or "")
    sp = _short(scenic.get("province"))
    ap = _province_of(a)
    if ap and sp and not (ap in sp or sp in ap):
        return True  # 地址写的是别的省
    city, dist = _short(scenic.get("city")), _short(scenic.get("district"))
    areas = [_short(x) for x in (it.get("cityName"), it.get("city"), it.get("districtName"), _strip_upper(it.get("district") or "")) if x]
    hay = areas + ([a] if a else [])
    def hit(name):
        return len(name) >= 2 and any(name[:2] in h or (len(h) >= 2 and h[:2] in name) for h in hay)
    if (city and hit(city)) or (dist and hit(dist)):
        return False
    if dm is not None and dm > FAR_M:
        return True
    return bool(areas or ap)  # 有城市 / 省份信息却对不上 → 异地；完全没信息 → 算本地


SAME_PLACE_M = 2000  # 多个同名 POI 之间相距 2km 内视为同一处


def _same_place(a, b):
    """两条携程结果是不是同一处：地址相近、门牌相同，或坐标 2km 内。"""
    da, db = door(a.get("address")), door(b.get("address"))
    if da and da == db:
        return True
    s = addr_sim(a.get("address"), b.get("address"))
    if s is not None and s >= SIMILAR:
        return True
    dm = distance_m(a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng"))
    return dm is not None and dm <= SAME_PLACE_M


def judge(scenic, items):
    """items: [{key, name, address, poiId, city, district, lat, lng}]。
    返回 {approve, reason, similar, name_match, sub_match, spot_match, name_keep, door_match, ambiguous, hit}：
    - name_match：名称一致
    - sub_match：子景点——「景区名-xx / 景区名·xx」，或名字里直接带景区名/别名（如「颐和园博物馆」）
    - door_match：路名+门牌号一致（算作地址相近）
    - name_keep：名称一致或子景点，且同省市区 → 自动保留
    - ambiguous：名称一致的有多个、彼此不在一处，又没有能定下来的强证据 → 拿不准，不自动保留、不自动通过，留给人
    - elsewhere：已有门牌一致/地址相近的那一个，其余只是同区的同名 POI → 不保留，仅提示
    - approve：有名称一致且（地址相近/门牌一致 或 同省市区）的，且不存在 ambiguous"""
    pre = _prefixes(scenic)
    targets = scenic_names(scenic)
    spots = {norm_name(x, pre) for x in core_spots(scenic)} - targets
    similar, name_match, sub_match, spot_match, name_keep, door_match = [], [], [], [], [], []
    qualified = []  # 名称一致且（地址相近/门牌一致/同省市区）的
    sdoor = door(scenic.get("address"))
    for it in items:
        key = it.get("key")
        if not key or not it.get("poiId"):
            continue
        s = addr_sim(it.get("address"), scenic.get("address"))
        is_door = bool(sdoor) and door(it.get("address")) == sdoor
        is_sim = (s is not None and s >= SIMILAR) or is_door  # 门牌一致也算地址相近
        if is_door and key not in door_match:
            door_match.append(key)
        dm = distance_m(it.get("lat"), it.get("lng"), scenic.get("lat"), scenic.get("lng"))
        name = str(it.get("name") or "")
        nn = norm_name(name, pre, strip_paren=False)
        is_name = nn in targets
        parts = re.split(r"\s*[-·•—–]\s*", name, maxsplit=1)
        is_sub = not is_name and (
            (len(parts) == 2 and len(parts[1]) >= 1 and norm_name(parts[0], pre) in targets)
            or any(len(t) >= 2 and t in nn for t in targets))
        area = is_door or same_area(it, scenic, near=dm is not None and dm <= NEAR_M)  # 门牌一致自然同一处
        if nn in spots and key not in spot_match:
            spot_match.append(key)
        if is_sim and key not in similar:
            similar.append(key)
        if is_name and key not in name_match:
            name_match.append(key)
        if is_sub and key not in sub_match:
            sub_match.append(key)
        if (is_name or is_sub) and area and key not in name_keep:  # 同一景区（本身或子景点）且同省市区 → 保留
            name_keep.append(key)
        if is_name and (is_sim or area) and all(q[0].get("key") != key for q in qualified):
            qualified.append((it, "门牌一致" if is_door else "地址相近" if is_sim else "同省市区"))
    # 多个同名的：
    #  - 有「门牌一致/地址相近」的强证据、且这些强证据彼此在一处 → 以它们为准；只是同区的其他同名 POI 不保留，标 elsewhere
    #  - 强证据彼此不在一处，或者只有「同省市区」的弱证据又不在一处 → 拿不准（ambiguous），不自动保留、不自动通过，交给人
    ambiguous, elsewhere = [], []
    strong = [q for q in qualified if q[1] != "同省市区"]
    base = strong or qualified
    if len({str(q[0].get("poiId")) for q in base}) >= 2 and not all(_same_place(base[0][0], q[0]) for q in base[1:]):
        ambiguous = [q[0]["key"] for q in qualified]
    elif strong:
        elsewhere = [q[0]["key"] for q in qualified if q[1] == "同省市区" and not _same_place(strong[0][0], q[0])]
    drop = set(ambiguous) | set(elsewhere)
    name_keep = [k for k in name_keep if k not in drop]
    hit, hit_how = None, ""
    if qualified and not ambiguous:
        order = {"门牌一致": 0, "地址相近": 1, "同省市区": 2}
        hit, hit_how = min(qualified, key=lambda q: order[q[1]])
    approve = hit is not None
    if approve:
        reason = (f"自动审核：名称「{hit.get('name')}」与景区名一致，{hit_how}"
                  f"（{hit.get('address') or hit.get('district') or hit.get('city') or ''}）")
    elif ambiguous:
        reason = f"有 {len(ambiguous)} 个同名 POI 且不在一处，拿不准，请人工选择"
    elif name_match:
        reason = "名称一致但不在同一区县、地址也不相近"
    elif similar:
        reason = "地址相近但名称不一致"
    else:
        reason = "没有名称一致的结果"
    return dict(approve=approve, reason=reason, similar=similar, name_match=name_match, sub_match=sub_match,
                spot_match=spot_match, name_keep=name_keep, door_match=door_match, ambiguous=ambiguous, elsewhere=elsewhere,
                hit=hit.get("key") if hit else None)
