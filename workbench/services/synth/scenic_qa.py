"""景区用户问答（表 ods_opr_scenic_qa_detail_di，python run.py import-scenic-qa 导入）：读取、整理成「游客问一句、客服答一句」，给客服生成用。

谁用：
    扩写（按景区数据扩展）  资料单薄时当【补充资料】（cs_expand.load_context 合进同景区的真实问答，pick_supp 按意图挑）
    改写                     当原始对话：格式和客服对话包里的携程问答一样（dialogue_id = ctrip_qa_<askId>，包里已有的同一问答不重复用），
                             直接按表里的 scenic_id 对到客户景区，不需要携程 POI 对应关系
不给 GE / NAR 用：网友回答没法核实出处，不能当讲解知识。

整理规则：
    - 一个提问挑一条回答：回答 4～150 字、不是「不知道 / 没去过」这类空话，取最新的一条
    - 意图按提问关键词归到客服对话包的意图（门票 / 预约 / 退改 / 开放时间 / 交通 / 住宿 / 餐饮 / 游玩建议 / 其他）
    - 门票、预约、退改、开放时间这几类会过时：只用 FRESH_FROM 之后的回答；别的类别里，老回答提到价格 / 钟点的也不用
    - 反问回去的（以问号结尾）不算回答
    - 划分：包里有的沿用包里的；新的按 askId 哈希 80% train / 10% dev / 10% test（dev / test 不进训练数据，和包的口径一样）
先查库，库连不上 / 没表 / 空表时读 data/qa/ 的 ZIP / CSV。
"""
import hashlib
import re

INTENTS = [  # 按顺序匹配，先中先得
    ("退改", r"退票|退款|退钱|改签|改期|退订|取消订单|能退|可以退|怎么退"),
    ("预约", r"预约|预定|预订|提前订|实名"),
    ("门票", r"门票|票价|多少钱|收费|免费|买票|购票|优惠|半价|学生证|老人票|儿童票|身高|年票|套票|联票|几块钱"),
    ("开放时间", r"几点|开放时间|开门|关门|营业|闭园|入园时间|清场|夜场|最晚|最早|开放吗|开着吗|开放了吗"),
    ("交通", r"怎么去|怎么走|坐车|公交|地铁|自驾|停车|打车|高铁站|火车站|机场|多远|车程|班车|坐船|路程|怎么到"),
    ("住宿", r"住宿|酒店|民宿|住哪|住一晚|过夜|宾馆"),
    ("餐饮", r"吃饭|餐厅|美食|吃的|小吃|饭店|带吃的|带食物|带水"),
    ("游玩建议", r"好玩|值得|攻略|路线|安排|多久|几个小时|一天|半天|推荐|必去|季节|什么时候去|最佳|人多|排队|适合|拍照"),
]
# 「其他」里关于现场规则 / 服务的（扩写的服务设施、联系咨询等主题可以拿来当补充资料；行程规划类不要）
RULES = re.compile(r"带狗|宠物|狗狗|帐篷|行李|寄存|轮椅|婴儿车|推车|充电|厕所|卫生间|吸烟|无人机|自拍杆|身份证|再入园|出园|二次入园|讲解|导游|"
                   r"可以带|能带|让带|允许带|能进|可以进|游泳|烧烤|露营|洗澡|淋浴|储物|租")
TIME_SENSITIVE = {"门票", "预约", "退改", "开放时间"}
FRESH_FROM = "2023-01-01"
SCENE = {"门票": "预订购票", "预约": "预订购票", "退改": "订单售后"}
VAGUE = re.compile(r"不知道|不清楚|没去过|不太了解|不记得|自己查|同问|请问")
STALE = re.compile(r"\d+(?:\.\d+)?\s*(?:元|块|rmb|RMB)|门票|票价|\d{1,2}\s*[:：点]\s*\d{0,2}")  # 老回答里的价格 / 钟点多半过时
DATASET = "景区问答"
COLS = "scenic_id, scenic_name, channel, ask_url, qa_id, qa_type, qa_content, qa_time"


def intent_of(q):
    for name, rx in INTENTS:
        if re.search(rx, q or ""):
            return name
    return "其他"


def _clean(t):
    return re.sub(r"\s+", " ", str(t or "")).strip()


def useful_answer(text, question=""):
    t = _clean(text)
    return 4 <= len(t) <= 150 and not VAGUE.search(t) and t != _clean(question) and not re.search(r"[?？]$", t)  # 反问回去的不算回答


def split_of(ask_id):
    h = int(hashlib.sha1(f"scenic_qa|{ask_id}".encode()).hexdigest()[:8], 16) % 100
    return "train" if h < 80 else "dev" if h < 90 else "test"


def _ask_id(q):
    m = re.search(r"askId=(\d+)", q.get("ask_url") or "")
    return m.group(1) if m else str(q["qa_id"])


def thread(q, answers):
    """一条提问 + 它的回答 → 原始对话（和 cs_synth.load_source 的格式一样）；没有能用的回答返回 None。"""
    text = _clean(q.get("qa_content"))
    if not 4 <= len(text) <= 200:
        return None
    intent = intent_of(text)
    good = [a for a in answers if useful_answer(a.get("qa_content"), text)]
    old = lambda a: str(a.get("qa_time") or "")[:10] < FRESH_FROM  # noqa: E731
    good = [a for a in good if not (old(a) and (intent in TIME_SENSITIVE or STALE.search(a["qa_content"])))]
    if not good:
        return None
    a = max(good, key=lambda x: str(x.get("qa_time") or ""))
    ans = _clean(a["qa_content"])
    aid, ch = _ask_id(q), q.get("channel") or "ctrip"
    did = f"{ch}_qa_{aid}"
    row = dict(dialogue_id=did, data_type="真实", attraction_name=q.get("scenic_name"), intent_type=intent, source_site_name=ch,
               source_url=q.get("ask_url"), first_question_content=text, first_answer_content=ans, question_time=str(q.get("qa_time") or ""),
               answer_time=str(a.get("qa_time") or ""), source_table="ods_opr_scenic_qa_detail_di", scenic_id=q["scenic_id"],
               question_id=str(q["qa_id"]), answer_id=str(a["qa_id"]))
    return dict(id=did, ask_id=aid, row=row, data_type="真实", split=split_of(aid), city=None, attraction_id=None, attraction_name=q.get("scenic_name"),
                intent=intent, scene=SCENE.get(intent, "游前咨询"), action="none", full=f"游客：{text}\n客服：{ans}", url=q.get("ask_url"),
                turns=[dict(seq=1, role="游客", text=text, tool=None), dict(seq=2, role="客服", text=ans, tool=None)],
                dataset=DATASET, scenic_id=str(q["scenic_id"]), date=str(a.get("qa_time") or "")[:10],
                kind="服务规则" if intent == "其他" and RULES.search(text) else None)


def for_supplement(t):
    """扩写的补充资料用哪些：只用 train（dev / test 的内容不进训练数据）；「其他」类只要现场规则 / 服务的，行程规划类不要。"""
    return t["split"] == "train" and (t["intent"] != "其他" or bool(t.get("kind")))


def group(rows, cap=None):
    """问答明细行 → {scenic_id: [原始对话…]}（新的在前）。cap：每个景区每种意图最多留几条（扩写当补充资料用，不用全留）。"""
    qs, ans = {}, {}
    for r in rows:
        key = (str(r["scenic_id"]), r.get("ask_url") or str(r["qa_id"]))
        if r["qa_type"] == "question":
            qs[key] = r
        elif r["qa_type"] == "answer":
            ans.setdefault(key, []).append(r)
    out = {}
    for key, q in qs.items():
        t = thread(q, ans.get(key, []))
        if t:
            out.setdefault(key[0], []).append(t)
    for sid, ts in out.items():
        ts.sort(key=lambda t: t["date"], reverse=True)
        if cap:
            keep, seen = [], {}
            for t in ts:
                seen[t["intent"]] = seen.get(t["intent"], 0) + 1
                if seen[t["intent"]] <= cap:
                    keep.append(t)
            out[sid] = keep
    return out


def _from_db(ids, log):
    from workbench.config import settings
    from workbench.core import db
    from workbench.services.importers import import_scenic_qa as imp
    with db.cursor() as cur:
        if not db.table_exists(cur, imp.TABLE):
            return None
        if ids is None:
            cur.execute(f"SELECT DISTINCT scenic_id FROM {imp.TABLE}")
            ids = [r["scenic_id"] for r in cur.fetchall()]
        if not ids:
            cur.execute(f"SELECT 1 FROM {imp.TABLE} LIMIT 1")
            return {} if cur.fetchone() else None
        rows = []
        for i in range(0, len(ids), 500):
            part = list(ids[i:i + 500])
            cur.execute(f"SELECT {COLS} FROM {imp.TABLE} WHERE scenic_id IN ({','.join(['%s'] * len(part))})", part)
            rows.extend(cur.fetchall())
    if not rows:
        return None
    log(f"景区用户问答（库表 {settings.tables.scenic_qa}）：读到 {len(rows)} 行")
    return rows


def _from_file(ids, log):
    from workbench.services.importers import import_scenic_qa as imp
    f = imp.default_file()
    if not f:
        return None
    want = set(map(str, ids)) if ids is not None else None
    rows = [r for r in imp.iter_rows(f) if want is None or r["scenic_id"] in want]
    log(f"景区用户问答（文件 {f.name}）：读到 {len(rows)} 行")
    return rows


def load(log=print, use_db=True, ids=None, cap=None):
    """{scenic_id: [原始对话…]}。ids：只要这些景区（None = 全部）；先查库，没有读 data/qa/。"""
    ids = None if ids is None else [str(x) for x in ids]
    rows = None
    if use_db:
        try:
            rows = _from_db(ids, log)
        except Exception as e:  # noqa: BLE001
            log(f"景区用户问答：查库失败（{type(e).__name__}: {e}），改读 data/qa/")
    if rows is None:
        rows = _from_file(ids, log)
    if not rows:
        log("景区用户问答：没有数据（python run.py import-scenic-qa 导入）")
        return {}
    out = group(rows, cap)
    n = sum(len(v) for v in out.values())
    log(f"景区用户问答：整理出能用的一问一答 {n} 条（{len(out)} 个景区；价格、时间类只用 {FRESH_FROM[:4]} 年以后的回答）")
    return out
