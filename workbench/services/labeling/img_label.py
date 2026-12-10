"""AI 标注：按《文旅标注核心任务与 AI 模型标注用例 v2.0》和《标注规则 T1-T4》让大模型代替标注员打标签，
输出带推理链的训练（微调）数据，结果分四张表存 MySQL，工作台「AI 标注」页按任务查看、导出。

目前接入 T1 景点图像识别（IMG）；客服对话（CS）、讲解内容评价（GE）、评价情感（SEN）、个性化讲解（NAR）按同样的结构后续接入。

T1 景点图像识别（IMG）一条标注 = 一张点评图片 + 3 个候选景区：
  ① 候选：图片来源景区（正确答案）+ 2 个外观相近的干扰项（同子类型 / 同主类型 / 名称同类，优先 4A/5A、不同城市），顺序打乱；
  ② 引导标注（img_label_v4）：提示词里告诉模型哪个候选是图片来源景区，看得出来就选它，另外两个「排除」。
     模型的活是写依据：先描述图中可验证的视觉特征（带 bbox），再按「主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论」推理，
     说明图中哪些特征指向来源景区、逐个点名排除另外两个并给理由。
     T1 边界照规则标，不硬给答案：局部特写 / 遮挡 >60%、同框多个同类主体面积差 <20% → 「无法判断」（推理写明「信息不足」）；
     图中主体和 3 个候选都对不上（串图）→ 「错配」；纯色图、纯文字截图 → 「无效」。「无法判断」一般占 3%~8%（统计页提示）；
     v3 结果一律选来源，带「局部特写或遮挡」「同框多主体」边界的旧数据用「清理需按 T1 边界重标的」清掉重标；
  ③ 程序按规则检查（选中的必须是来源、边界和结果对得上、推理 80~200 字、至少 2 个可验证特征、干扰项逐个点名、
     禁止图外知识 / 无依据断言、不能在推理里透露「已告知答案」），不合格的带着问题让模型重写一次，仍不合格标「需复核」；
  ④ 预检不调模型：链接失效（403/404/410）、纯色图、过小的图直接标「无效」。
  训练样本里没有「哪个是来源」：导出时只给图 + 3 个候选，模型要学的是从图推到答案。

四张表（表名在 config.yaml 的 tables 段）：
  dwd_img_label_task_di         一张图一次标注一行：图片、来源景区、标注结果、推理描述、质检、模型
  dwd_img_label_candidate_di    每次标注 3 行：候选景区、是来源还是干扰项、怎么挑的、模型的判定（选中 / 排除）和理由
  dwd_img_label_feature_di      图特征：类型（主体形态 / 层数 / 顶部造型 / 颜色 / 材质结构 / 参照物 / 倒影 / 文字标识 / 环境光线）+ 描述
  dwd_img_label_reason_step_di  推理链：主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论，每步一行
四张表用 label_task_id 关联；页面上看到的完整结构、导出的完整 JSON 和微调样本都是从这四张表拼出来的。

    python run.py label img --limit 20                                # 从 MySQL 交付图片里取 20 张标注
    python run.py label img --file ../q_data/景区景点图片.zip --limit 50   # 从交付文件读图片
    python run.py label img --limit 5 --dry-run                       # 不写库，结果写到 out/ai_label_img_<日期>/dry_run.jsonl
    python run.py label export --fmt sft_jsonl --out sft.jsonl       # 导出微调样本（只出调过模型且质检通过的）
"""
import argparse
import base64
import csv
import http.client
import io
import json
import random
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from workbench.core import llm
from workbench.repositories import watermark
from workbench.services.labeling import standard
from workbench.config import settings

OUT_ROOT = settings.path("out_dir")
SCENIC_CSV = settings.path("data_dir") / "scenic" / "pft_ai_dim_prd_scenic_base_yr_f.csv"
PROMPT_VERSION = "img_label_v4"  # v4：告诉模型来源景区，看得出就选，T1 边界照规则标无法判断 / 错配（v3：一律选来源；v2：盲标，图特征带 bbox）

TASK_TABLE = settings.tables.img_label_task  # config.yaml tables 段
CAND_TABLE = settings.tables.img_label_candidate
FEATURE_TABLE = settings.tables.img_label_feature
STEP_TABLE = settings.tables.img_label_step

# 标注结果：选中时 label_result 写景区名称；其余三种写下面的名字（《T1》界面字段：具体景区名称 / 无法判断 / 错误 / 无效，
# 规则正文里「串图」叫「错配」，这里用「错配」；产品定了别的叫法改这里即可）
RESULT_NAME = {"match": "景区名称", "unsure": "无法判断", "mismatch": "错配", "invalid": "无效"}
RESULT_TYPE = {v: k for k, v in RESULT_NAME.items() if k != "match"}
STEPS = ["主体形态", "材质结构", "环境光线", "逐一排除", "结论"]
FEATURE_TYPES = ["主体形态", "层数", "顶部造型", "颜色", "材质结构", "参照物", "倒影", "文字标识", "环境光线", "人流", "画面质量"]
VERIFIABLE = set(FEATURE_TYPES) - {"环境光线", "人流", "画面质量"}  # 「可验证视觉特征」：光线、人流、画面质量不算
BBOX_COLS = ("bbox_x1", "bbox_y1", "bbox_x2", "bbox_y2")
DECISIONS = ["选中", "排除", "无法区分", "不符"]
BOUNDARIES = list(standard.IMG_BOUNDARY_RESULT)
BOUNDARY_RESULT = standard.IMG_BOUNDARY_RESULT  # 边界 → 允许的结果（T1 边界与丢弃）
UNSURE_RANGE = (3.0, 8.0)  # T1 自检口径：无法判断一般占 3%~8%，过低是在硬猜，过高是数据有问题
REASON_MIN, REASON_MAX = 80, 200
LETTERS = "ABC"


# ---------------------------------------------------------------- 景区池与候选
# 名称里能看出外观大类的字（塔 / 寺 / 古镇 / 湖 / 峡谷……），用来挑「长得像」的干扰项
NAME_KW = ["故宫", "宫", "殿", "坛", "塔", "寺", "庙", "庵", "观", "祠", "楼", "阁", "城墙", "古城", "古镇", "古村", "老街", "街区", "牌坊", "陵", "墓", "遗址", "故居",
           "纪念馆", "博物馆", "美术馆", "科技馆", "展览馆", "书院", "园林", "园", "桥", "山", "峰", "岭", "湖", "海", "江", "河", "溪", "瀑布", "峡谷", "峡",
           "谷", "洞", "岛", "滩", "湿地", "森林", "草原", "沙漠", "石林", "冰川", "雪山", "温泉", "花海", "茶园", "梯田", "水库", "大坝", "乐园", "动物园",
           "植物园", "海洋馆", "影视城", "小镇", "广场", "公园"]
_SUFFIX = re.compile(r"(国家)?(AAAAA|AAAA|AAA|5A|4A|3A)?(级)?(旅游)?(风景名胜区|风景区|旅游区|旅游景区|景区|度假区|景点|游览区)$")
GRADE_W = {"5A": 4.0, "4A": 3.0, "3A": 1.5}


def norm_name(n):
    return _SUFFIX.sub("", re.sub(r"[\s·・()（）\-—]", "", str(n or "")))


SUB_KW = ["山岳", "湖泊", "峡谷", "古镇", "古村", "村寨", "博物馆", "纪念馆", "寺", "庙", "祠", "宗教", "祭祀", "宫殿", "皇家", "建筑", "园林", "公园",
          "湿地", "森林", "温泉", "滨海", "海洋", "海岛", "草原", "溶洞", "洞穴", "红色", "故居", "遗址", "古迹", "街区", "乐园", "动物", "植物", "田园",
          "乡村", "农业", "工业", "水利", "瀑布", "沙漠", "冰雪", "滑雪", "地质", "花卉", "茶"]  # 子类型里的外观大类：古代祭祀建筑群 ≈ 古建筑庙宇 ≈ 古建筑群


def place_free(name, *places):
    """名称去掉省 / 市 / 区县名（「佛山市文创古镇」→「文创古镇」），免得地名里的「山」「湖」「海」被当成外观关键词。"""
    n = str(name or "")
    for p in sorted({x for p in places if p for x in (p, re.sub(r"(省|市|自治区|自治州|特别行政区|地区|盟|县|区|旗)$", "", p)) if len(x) >= 2},
                    key=len, reverse=True):
        n = n.replace(p, "")
    return n


def sub_tokens(sub):
    return {k for k in SUB_KW if k in str(sub or "")}


def name_kw(n):
    n = str(n or "")
    out = set()
    for k in NAME_KW:  # 长词先占：「古镇」命中后不再算「镇」之类的短词（列表里长词在前）
        if k in n and not any(k in x for x in out):
            out.add(k)
    return out


def _scenic_item(r):
    g = lambda k: (str(r.get(k)).strip() if r.get(k) not in (None, "") else "")  # noqa: E731
    return dict(id=g("scenic_id"), name=g("scenic_name"), province=g("province_name"), city=g("city_name"), district=g("district_name"),
                main=g("scenic_main_type"), sub=g("scenic_sub_type"), grade=g("scenic_grade_level"), core=g("scenic_core_spots"),
                desc=g("scenic_desc"), alias=g("scenic_alias"))


class Pool:
    """客户景区表全部景区，按子类型 / 主类型 / 名称关键词建索引。"""

    def __init__(self, rows):
        self.rows = [x for x in (_scenic_item(r) for r in rows) if x["id"] and x["name"]]
        self.by_id = {x["id"]: x for x in self.rows}
        self.by_sub, self.by_main, self.by_kw = {}, {}, {}
        for x in self.rows:
            x["kw"] = name_kw(place_free(x["name"], x["province"], x["city"], x["district"]))
            x["subk"] = sub_tokens(x["sub"])
            x["norm"] = norm_name(x["name"])
            if x["sub"]:
                self.by_sub.setdefault(x["sub"], []).append(x)
            if x["main"]:
                self.by_main.setdefault(x["main"], []).append(x)
            for k in x["kw"]:
                self.by_kw.setdefault(k, []).append(x)

    def truth(self, img):
        sid = str(img.get("scenic_id") or "")
        if sid in self.by_id:
            return self.by_id[sid]
        x = dict(id=sid, name=img.get("scenic_name") or img.get("poi_name") or "", province=img.get("province") or "", city=img.get("city") or "",
                 district=img.get("district") or "", main="", sub="", grade="", core="", desc="", alias="")
        x["kw"], x["norm"], x["subk"] = name_kw(place_free(x["name"], x["province"], x["city"], x["district"])), norm_name(x["name"]), set()
        return x

    def _tiers(self, t):
        kw_rows = [x for k in t["kw"] for x in self.by_kw.get(k, [])]
        sub, main = self.by_sub.get(t["sub"], []) if t["sub"] else [], self.by_main.get(t["main"], []) if t["main"] else []
        near = [x for x in main if x["subk"] & t["subk"] and x["sub"] != t["sub"]] if t["subk"] else []
        return [("同子类型·名称同类", [x for x in sub if x["kw"] & t["kw"]]), ("同子类型", sub), ("子类型相近", near),
                ("同主类型·名称同类", [x for x in main if x["kw"] & t["kw"]]), ("同主类型", main),
                ("名称同类", kw_rows), ("随机", self.rows)]

    def pick(self, t, rnd, n=2):
        """挑 n 个干扰项：按层级从像到不像，层内按等级加权随机；排除同一景区、同城、名字互相包含的（可能就是同一个地方）。"""
        picked, cities = [], {t["city"]}

        def ok(x):
            if x["id"] == t["id"] or x["city"] in cities or not x["norm"] or not t["norm"]:
                return False
            if x["norm"] in t["norm"] or t["norm"] in x["norm"]:
                return False
            return all(x["id"] != p["id"] and x["norm"] not in p["norm"] and p["norm"] not in x["norm"] for p, _ in picked)
        for rule, lst in self._tiers(t):
            while len(picked) < n:
                pool = [x for x in (lst if rule != "随机" else rnd.sample(lst, min(len(lst), 400))) if ok(x)]
                if not pool:
                    break
                x = rnd.choices(pool, weights=[GRADE_W.get(p["grade"], 1.0) for p in pool])[0]
                picked.append((x, rule))
                cities.add(x["city"])
            if len(picked) >= n:
                break
        return picked


def load_pool(log=print):
    """景区池：优先 MySQL 客户景区表，连不上时读仓库里的 data/scenic CSV。"""
    try:
        from workbench.core import db
        from workbench.repositories import schema
        with db.cursor() as cur:
            cur.execute(f"SELECT * FROM {schema.SCENIC_TABLE}")
            rows = cur.fetchall()
        cmap = {v: k for k, v in schema.COLS.items()}  # 客户表字段名不同（SCENIC_COLS）时换回标准名
        std = {"id": "scenic_id", "name": "scenic_name", "alias": "scenic_alias", "province": "province_name", "city": "city_name",
               "district": "district_name", "grade": "scenic_grade_level", "core_spots": "scenic_core_spots"}
        rows = [{std.get(cmap.get(k), k): v for k, v in r.items()} for r in rows]
        src = f"MySQL {schema.SCENIC_TABLE.strip('`')}"
    except Exception as e:  # noqa: BLE001
        csv.field_size_limit(1 << 30)
        with SCENIC_CSV.open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        src = f"{SCENIC_CSV}（MySQL 不可用：{type(e).__name__}）"
    pool = Pool(rows)
    log(f"候选景区池：{src}，{len(pool.rows)} 个景区")
    return pool


def make_candidates(img, pool, seed, variant):
    """3 个候选：来源景区 + 2 个干扰项，按 label_task_id 固定随机（同一张图同一版每次一样），字母顺序打乱。"""
    t = pool.truth(img)
    rnd = random.Random(f"{seed}|{img['record_id']}|{variant}")
    items = [dict(_cand(t), role="来源", pick_rule="图片来源景区")]
    for x, rule in pool.pick(t, rnd):
        items.append(dict(_cand(x), role="干扰项", pick_rule=rule))
    rnd.shuffle(items)
    for i, c in enumerate(items):
        c["no"] = LETTERS[i]
    return items


def _cand(x):
    return dict(scenic_id=x["id"], scenic_name=x["name"], province=x["province"], city=x["city"], main_type=x["main"], sub_type=x["sub"],
                grade=x["grade"], core=x["core"], desc=x["desc"])


# ---------------------------------------------------------------- 图片
def load_images(args, log=print):
    """要标注的图片（交付图片的字段）。--file：交付的 CSV 或含 CSV 的 zip；否则从 MySQL 交付图片读（已审核景区当前保留 POI 的图片）。"""
    f = dict(city=getattr(args, "city", "") or "", scenic=getattr(args, "scenic", "") or "")
    rows = []
    if getattr(args, "file", ""):
        p = Path(args.file)
        if not p.exists() and not p.is_absolute() and (settings.path("delivery_dir") / p).exists():
            p = settings.path("delivery_dir") / p  # 只给文件名：到交付数据目录（config.yaml paths.delivery_dir）里找
        csv.field_size_limit(1 << 30)
        if p.suffix.lower() == ".zip":
            z = zipfile.ZipFile(p)
            name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            fh = io.TextIOWrapper(z.open(name), encoding="utf-8-sig")
        else:
            fh = p.open(encoding="utf-8-sig")
        with fh:
            rows = list(csv.DictReader(fh))
        src = str(p.name)
    else:
        from workbench.repositories import image as image_repo
        for g in image_repo.images_delivery({}, per_poi_min=1):
            rows.extend(g)
        src = "MySQL 交付图片"
    names = [x.strip() for x in re.split(r"[,，]", f["scenic"]) if x.strip()]
    if f["city"]:
        rows = [r for r in rows if r.get("city") == f["city"]]
    if names:
        rows = [r for r in rows if r.get("scenic_id") in names or any(n in (r.get("scenic_name") or "") for n in names)]
    for r in rows:
        for k in ("poi_id", "image_id", "review_id", "width", "height"):
            r[k] = str(r.get(k) or "")
    log(f"图片：{src}，按条件 {len(rows)} 张（{len({r['poi_id'] for r in rows})} 个 POI）")
    return rows


def label_task_id(img, variant):
    return f"imgl_{img['scenic_id']}_{img['image_id']}_v{variant}"


def plan(rows, per_poi, variants, seed):
    """每个 POI 最多取 per_poi 张（固定随机），轮流排：先每个 POI 各 1 张，再各第 2 张……；再按版数展开。"""
    by_poi = {}
    for r in rows:
        by_poi.setdefault((r["scenic_id"], r["poi_id"]), []).append(r)
    rnd = random.Random(f"{seed}|plan")
    keys = sorted(by_poi)
    rnd.shuffle(keys)
    for k in keys:
        lst = sorted(by_poi[k], key=lambda r: r["image_id"])
        random.Random(f"{seed}|{k}").shuffle(lst)
        by_poi[k] = lst[:per_poi] if per_poi else lst
    width = max((len(v) for v in by_poi.values()), default=0)
    return [(by_poi[k][i], v) for v in range(1, variants + 1) for i in range(width) for k in keys if i < len(by_poi[k])]


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
DEAD_HTTP = (400, 403, 404, 410, 451)


def fetch_image(url, timeout=20, tries=3):
    """下载图片：返回 (bytes, content_type)；链接失效（403/404/410…）抛 DeadImage；网络问题重试后抛原错误（这条算失败，下次重跑）。"""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})  # 不带 Referer：携程 CDN 不认外站 Referer
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), r.headers.get("Content-Type") or ""
        except urllib.error.HTTPError as e:
            if e.code in DEAD_HTTP:
                raise DeadImage(f"链接失效 HTTP {e.code}") from e
            last = e
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, http.client.HTTPException) as e:  # 含 WinError 10054、读到一半断
            last = e
        time.sleep(1.5 * (i + 1))
    raise last


class DeadImage(Exception):
    pass


def inspect_image(data):
    """预检：返回 (问题, 宽, 高)。问题为 None 表示可以交给模型；纯色 / 过小 / 打不开直接判无效。没装 Pillow 时只看能不能识别格式。"""
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return (None if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[8:12] == b"WEBP" else "不是图片"), None, None
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:  # noqa: BLE001
        return "图片打不开", None, None
    w, h = im.size
    if w < 64 or h < 64:
        return f"图片过小（{w}×{h}）", w, h
    st = ImageStat.Stat(im.convert("RGB").resize((64, 64)))
    if max(st.stddev) < 6:
        return "纯色图", w, h
    return None, w, h


def privacy_mask(data, cfg=None, image_id=None, log=None):
    """送模型前给人脸打码（设置「AI 标注前给人脸打码」，默认开）：返回 (图片 bytes, 打码区)。
    图片库里检测 / 人工改过的打码区优先用库里的；库里还没检测的顺手写回。没装 opencv 时原样返回。"""
    if (cfg or {}).get("face_mask", True) is False:
        return data, []
    from workbench.core import face
    if not face.available()[0]:
        return data, []
    regions, known = None, False
    if image_id and str(image_id).isdigit():
        try:
            from workbench.repositories import image as image_repo
            cur = image_repo.mask_get(int(image_id))
            if cur and cur["mask_qty"] is not None and cur["mask_qty"] >= 0:
                regions, known = cur["mask_regions"] or [], True
        except Exception:  # noqa: BLE001  图片不在库里 / 连不上：现场检测
            pass
    try:
        if regions is None:
            regions = face.detect(data)
            if image_id and str(image_id).isdigit() and not known:
                try:
                    from workbench.repositories import image as image_repo
                    image_repo.mask_set(int(image_id), regions)
                except Exception:  # noqa: BLE001
                    pass
        return (face.mosaic(data, regions) if regions else data), regions
    except Exception as e:  # noqa: BLE001  打码出错不挡标注：原图送（记日志）
        if log:
            log(f"人脸打码失败（原图送模型）：{type(e).__name__}: {e}")
        return data, []


def data_uri(data, ctype):
    mime = ctype.split(";")[0].strip() if ctype.startswith("image/") else (
        "image/png" if data[:4] == b"\x89PNG" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg")
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


# ---------------------------------------------------------------- 提示词与校验
def shown(c, n=90):
    """候选资料里真正给模型看的那一段（核心景点、简介都截断过）：提示词和入库（L2 预标）用同一份。"""
    core = (c.get("core") or "")[:40] or None
    d = re.sub(r"\s+", "", c.get("desc") or "")
    return core, ((d[:n] + "…" if len(d) > n else d) or None)


def _brief(c, n=90):
    bits = [f"{c['province']}{c['city'] if c['city'] != c['province'] else ''}" or "地区未知"]
    if c["main_type"] or c["sub_type"]:
        bits.append("类型 " + "·".join(x for x in (c["main_type"], c["sub_type"]) if x))
    core, desc = shown(c, n)
    if core:
        bits.append("核心景点 " + core)
    if desc:
        bits.append("简介 " + desc)
    return f"{c['no']}. {c['scenic_name']}｜" + "｜".join(bits)


def build_prompt(cands, fix=None):
    """v4 引导标注：告诉模型来源景区是哪个候选，模型负责写出「为什么是它、为什么不是另外两个」的看图依据；
    T1 边界（遮挡 >60%、同框面积相近、串图、纯色 / 文字截图）照规则标，不硬给答案。"""
    lines = "\n".join(_brief(c) for c in cands)
    ans = next(c for c in cands if c["role"] == "来源")
    others = [c for c in cands if c is not ans]
    redo = ""
    if fix:
        redo = "\n\n你上一次的输出有这些问题，请改正后重新输出完整 JSON：\n" + "\n".join(f"- {x}" for x in fix)
    return f"""你是文旅数据标注员，任务：景点图像识别（IMG）。看上面这张游客点评图片，从 3 个候选景区里判断图中是哪一个。

候选景区（资料只用来了解候选是什么样的景区；推理里不能出现资料中的年代、高度、面积、称号、等级）：
{lines}

已核实的线索：这张图来自 {ans['no']}（{ans['scenic_name']}）的游客点评。图里看得出是它，就选 {ans['no']}，{others[0]['no']}（{others[0]['scenic_name']}）、{others[1]['no']}（{others[1]['scenic_name']}）排除；
不能选另外两个。你的任务是写出看图得出结论的依据，写法要像你自己看图判断出来的：不要写「已知答案」「题目给出」「来源景区」「正确答案」这类话。
但不能硬给答案：图里确实看不出、或者图里根本不是候选里的景区时，按第 6 条标「{RESULT_NAME['unsure']}」或「{RESULT_NAME['mismatch']}」。

标注规则：
1. 推理顺序固定：主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论。
2. 至少引用 2 个图中直接看得到、可验证的视觉特征（层数、颜色、顶部造型、参照物、倒影、材质、匾额 / 招牌上的文字等）。
   每个特征写 bbox = [x1,y1,x2,y2]：这个特征在图中的位置，坐标按图片宽高归一化到 0~1000，左上角为原点；环境光线、画面质量这类整图属性 bbox 写 null。
   features 只写看到的东西，不写景区名（匾额、招牌上能读出的文字除外，type 用「文字标识」）。只写图里真有的，不能为了凑答案编特征。
3. 禁止图外知识：不能写建造年代、高度数字、「地标」「著名」「始建于」之类图上看不出的信息；排除理由可以拿图中特征对比候选景区应有的外观。
4. 禁止无依据断言：不能写「显然」「一看就是」；两个排除项都要点名，并各给一条具体理由，不能一句「其他都不像」。
5. 推理描述 {REASON_MIN}~{REASON_MAX} 字，选中时结论里写出 {ans['scenic_name']}。
6. 边界情况（《标注规则 T1》边界与丢弃），按实际画面标，不硬猜：
   - 夜景、雾天、逆光但轮廓可辨 → 照常选 {ans['no']}，推理里说明光照影响，boundary 写「夜景雾天逆光」；
   - 同框多个主体、一主一次（面积差 >50%）→ 以构图中心 / 面积最大的为准照常选，boundary 写「同框多主体」；
   - 同框多个同类主体、面积差 <20%，分不出标的是哪个 → result 写「{RESULT_NAME['unsure']}」，boundary 写「同框多主体」；
   - 局部特写或遮挡 >60%（只有塔尖、只有檐角、室内一角），剩下的局部区分不了候选 → result 写「{RESULT_NAME['unsure']}」，boundary 写「局部特写或遮挡」；
     局部虽小但有能区分的特征（匾额文字、独有构件）就照常选，boundary 写「无」；
   - 「{RESULT_NAME['unsure']}」时：推理照样按 5 步写，写明「信息不足」和缺了什么（整体轮廓、层数、参照物……），3 个候选 decision 写「无法区分」或「排除」；
   - 图中主体和 3 个候选都对不上（串图：如候选是古建筑，图里是菜品、人像、海滩）→ result 写「{RESULT_NAME['mismatch']}」，boundary 写「主体与候选不符」，3 个候选 decision 都写「不符」；
   - 纯色图、纯文字截图 → result 写「{RESULT_NAME['invalid']}」，boundary 写「纯色或文字截图」，3 个候选 decision 都写「不符」。
   这些情况一般只占 3%~8%：图片能看清主体时不要因为拿不准就标「{RESULT_NAME['unsure']}」。

只输出一个 JSON 对象，不要输出其他文字{llm.QUOTE_NOTE}：
{{"features":[{{"type":"{'|'.join(FEATURE_TYPES)}","desc":"图中看得到的具体特征","bbox":[x1,y1,x2,y2]}}],
 "candidates":[{{"no":"{ans['no']}","decision":"选中","reason":"图中哪些特征和它对得上"}},{{"no":"{others[0]['no']}","decision":"排除","reason":"拿图中特征对比，为什么不是它"}},{{"no":"{others[1]['no']}","decision":"排除","reason":"..."}}],
 "steps":[{{"step":"主体形态","text":"..."}},{{"step":"材质结构","text":"..."}},{{"step":"环境光线","text":"..."}},{{"step":"逐一排除","text":"..."}},{{"step":"结论","text":"..."}}],
 "reasoning":"把 5 步连成一段 {REASON_MIN}~{REASON_MAX} 字的推理描述",
 "result":"{ans['no']}|{RESULT_NAME['unsure']}|{RESULT_NAME['mismatch']}|{RESULT_NAME['invalid']}",
 "boundary":"{'|'.join(BOUNDARIES)}",
 "confidence":0到1的小数，表示图中证据对答案的支撑程度}}{redo}"""


def norm_bbox(b):
    """模型给的 bbox → [x1,y1,x2,y2]（0~1000 整数）；不合法返回 None。"""
    if not (isinstance(b, (list, tuple)) and len(b) == 4):
        return None
    try:
        v = [round(float(x)) for x in b]
    except (TypeError, ValueError):
        return None
    if all(0 <= x <= 1 for x in v) and any(isinstance(x, float) and x < 1 for x in b):  # 给了 0~1 小数
        v = [round(float(x) * 1000) for x in b]
    v = [min(1000, max(0, x)) for x in v]
    return v if v[0] < v[2] and v[1] < v[3] else None


ASSERT_RE = re.compile(r"显然|一看就是|一眼就(能|可)?(看出|认出)|毫无疑问|众所周知|肯定是")
OUTSIDE_RE = re.compile(r"始建|建于|修建于|建成于|落成于|\d{3,4}\s*年|(高|海拔)(约|达)?\s*\d+(\.\d+)?\s*米|地标|著名|闻名|知名|AAAA|[345]A级|世界(文化|自然)?遗产|国家级")
GENERIC_RE = re.compile(r"^(都?不像|不符合?|不是|无关|其他都不像|不一致)[。！]?$")
LEAK_RE = re.compile(r"来源景区|正确答案|标准答案|已知答案|已核实|题目(给出|已知|提示|告知)|(根据|按照?)提示|已告知")  # 引导标注不能把「告诉过答案」写进推理


def check(js, cands):
    """按 T1 规则检查模型输出。返回 (规范化后的结果, 问题列表)。问题列表非空 → 重写一次 / 仍有则需复核。
    v4 引导标注：选中的只能是来源景区那个候选（cands 里 role=来源），选干扰项记问题；
    「无法判断 / 错配 / 无效」可以答，但 boundary 要和结果对得上（BOUNDARY_RESULT）。"""
    flags = []
    src = next((c for c in cands if c.get("role") == "来源"), None)
    by_no = {c["no"]: c for c in cands}
    res = str(js.get("result") or "").strip()
    if res.upper() in by_no:
        res = res.upper()
    if res in by_no:
        rtype = "match"
    elif res in RESULT_TYPE:
        rtype = RESULT_TYPE[res]
    else:
        return None, [f"result 必须是 A/B/C/{RESULT_NAME['unsure']}/{RESULT_NAME['mismatch']}/{RESULT_NAME['invalid']} 之一，现在是「{res or '空'}」"]
    feats = [dict(type=str(f.get("type") or "").strip(), desc=str(f.get("desc") or "").strip(), bbox=norm_bbox(f.get("bbox")))
             for f in js.get("features") or [] if isinstance(f, dict)]
    feats = [f for f in feats if f["desc"]]
    for f in feats:
        if f["type"] not in FEATURE_TYPES:
            f["type"] = next((t for t in FEATURE_TYPES if t in f["type"]), "主体形态")
    dec = {}
    for c in js.get("candidates") or []:
        if isinstance(c, dict) and str(c.get("no") or "").strip().upper() in by_no:
            dec[str(c["no"]).strip().upper()] = dict(decision=str(c.get("decision") or "").strip(), reason=str(c.get("reason") or "").strip())
    steps = {}
    for s in js.get("steps") or []:
        if isinstance(s, dict) and str(s.get("step") or "").strip() in STEPS and str(s.get("text") or "").strip():
            steps[s["step"].strip()] = str(s["text"]).strip()
    text = re.sub(r"\s+", "", str(js.get("reasoning") or ""))
    boundary = str(js.get("boundary") or "无").strip()
    if boundary not in BOUNDARIES:
        boundary = next((b for b in BOUNDARIES if b in boundary), "无")
    try:
        conf = max(0.0, min(1.0, float(js.get("confidence"))))
    except (TypeError, ValueError):
        conf = None

    if src and rtype == "match" and res != src["no"]:
        flags.append(f"选中的只能是 {src['no']}（{src['scenic_name']}），现在是「{res}」：看得出就选它、另外两个排除，看不出按边界标「{RESULT_NAME['unsure']}」")
    allowed = BOUNDARY_RESULT.get(boundary, {"match"})
    if rtype not in allowed:
        want = "、".join(RESULT_NAME[t] if t != "match" else "选中候选" for t in sorted(allowed))
        flags.append(f"boundary「{boundary}」时结果应为 {want}，现在是「{res}」（《T1》边界与丢弃）")
    missing = [n for n in by_no if n not in dec]
    if missing:
        flags.append(f"candidates 缺少 {'、'.join(missing)}：3 个候选都要给出判定和理由")
    if rtype == "match":
        for n, d in dec.items():
            want = "选中" if n == res else "排除"
            if d["decision"] != want:
                flags.append(f"result 是 {res}，候选 {n} 的 decision 应为「{want}」，现在是「{d['decision'] or '空'}」")
            if not d["reason"] or len(d["reason"]) < 8 or GENERIC_RE.match(d["reason"]):
                flags.append(f"候选 {n}（{by_no[n]['scenic_name']}）的理由太笼统，要拿图中特征具体对比")
            if want == "排除" and by_no[n]["scenic_name"] not in text and norm_name(by_no[n]["scenic_name"]) not in text:
                flags.append(f"推理描述里没有点名排除「{by_no[n]['scenic_name']}」")
        if len([f for f in feats if f["type"] in VERIFIABLE]) < 2:
            flags.append("features 至少要有 2 个可验证视觉特征（层数、颜色、顶部造型、参照物、倒影、材质结构、文字标识）")
        elif len([f for f in feats if f["type"] in VERIFIABLE and f["bbox"]]) < 2:
            flags.append("features 至少要有 2 个可验证视觉特征带有效 bbox [x1,y1,x2,y2]（0~1000，x1<x2，y1<y2）")
        if res in by_no and by_no[res]["scenic_name"] not in text and norm_name(by_no[res]["scenic_name"]) not in text:
            flags.append(f"推理描述的结论里没有写出选中的「{by_no[res]['scenic_name']}」")
    elif rtype == "unsure":
        if "信息不足" not in text:
            flags.append(f"结果为「{RESULT_NAME['unsure']}」时推理描述要写明「信息不足」")
        for n, d in dec.items():
            if d["decision"] not in ("无法区分", "排除"):
                flags.append(f"结果为「{RESULT_NAME['unsure']}」时候选 {n} 的 decision 应为「无法区分」或「排除」")
    else:
        for n, d in dec.items():
            if d["decision"] != "不符":
                flags.append(f"结果为「{res}」时候选 {n} 的 decision 应为「不符」")
    if rtype in ("match", "unsure"):
        if not (REASON_MIN <= len(text) <= REASON_MAX):
            flags.append(f"推理描述 {len(text)} 字，要求 {REASON_MIN}~{REASON_MAX} 字")
        lost = [s for s in STEPS if s not in steps]
        if lost:
            flags.append(f"steps 缺少：{'、'.join(lost)}（推理链 5 步都要有）")
    elif not text:
        flags.append("reasoning 不能为空：说明图里是什么、为什么和候选都不符 / 无效")
    for f in feats:
        if f["type"] != "文字标识" and any(c["scenic_name"] in f["desc"] or (len(norm_name(c["scenic_name"])) >= 2 and norm_name(c["scenic_name"]) in f["desc"])
                                          for c in cands):
            flags.append(f"图特征「{f['desc'][:20]}」写了景区名：features 只写看到的，认名字放到推理里")
            break
    all_text = text + "".join(steps.values()) + "".join(d["reason"] for d in dec.values()) + "".join(f["desc"] for f in feats)
    m = ASSERT_RE.search(all_text)
    if m:
        flags.append(f"出现无依据断言「{m.group(0)}」：每个判断都要有图中依据")
    m = OUTSIDE_RE.search(all_text)
    if m:
        flags.append(f"出现图外知识「{m.group(0)}」：只能写图中看得到的特征")
    m = LEAK_RE.search(all_text)
    if m:
        flags.append(f"出现「{m.group(0)}」：推理要写成看图判断，不能提到答案是给定的")
    norm = dict(result=res, result_type=rtype, features=feats, decisions=dec, steps=steps, reasoning=text, boundary=boundary, confidence=conf)
    return norm, flags


# ---------------------------------------------------------------- 组装四张表的行
def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def build_rows(img, variant, cands, norm=None, precheck=None, flags=(), model="", meta=None, raw=None, retry=0):
    """一次标注 → 四张表的行：dict(task=..., candidates=[...], features=[...], steps=[...])。"""
    tid = label_task_id(img, variant)
    day = int(time.strftime("%Y%m%d"))
    src = next((c for c in cands if c["role"] == "来源"), {})
    meta = meta or {}
    if norm is None:  # 预检判无效，没调模型
        rtype, res, picked = "invalid", RESULT_NAME["invalid"], None
    else:
        rtype, res = norm["result_type"], norm["result"]
        picked = next((c for c in cands if c["no"] == res), None) if rtype == "match" else None
    consistent = None if rtype != "match" else int(bool(picked and picked["role"] == "来源"))
    flags = list(flags)
    if rtype == "match" and not consistent:
        flags.append(f"模型选了干扰项「{picked['scenic_name']}」，与图片来源景区「{src.get('scenic_name')}」不一致")
    task = dict(
        label_task_id=tid, task_type="IMG", record_id=img["record_id"], image_id=img["image_id"], image_url=img["image_url"],
        image_width=int(img["width"]) if str(img.get("width") or "").isdigit() else None,
        image_height=int(img["height"]) if str(img.get("height") or "").isdigit() else None,
        poi_id=img.get("poi_id") or None, poi_name=img.get("poi_name"), scenic_id=img["scenic_id"], scenic_name=img.get("scenic_name"),
        province=img.get("province"), city=img.get("city"), district=img.get("district"), review_id=img.get("review_id") or None,
        source_candidate_no=src.get("no"), label_result=picked["scenic_name"] if picked else res, label_result_type=rtype,
        label_candidate_no=picked["no"] if picked else None, label_scenic_id=picked["scenic_id"] if picked else None,
        is_consistent=consistent, boundary_type=(norm or {}).get("boundary") or ("纯色或文字截图" if precheck else "无"),
        reasoning_text=(norm or {}).get("reasoning") or (f"预检：{precheck}，未调用模型" if precheck else ""),
        reasoning_char_qty=len((norm or {}).get("reasoning") or ""), confidence=(norm or {}).get("confidence"),
        precheck_status=precheck or "通过", model_called=int(norm is not None), needs_review=int(bool(flags)),
        check_flags=json.dumps(flags, ensure_ascii=False), retry_qty=retry, model_name=model if norm is not None else None,
        prompt_version=PROMPT_VERSION if norm is not None else None, variant_no=variant, elapsed_s=meta.get("elapsed"),
        request_id=meta.get("request_id"), model_raw=raw, labeled_at=_now(), travel_date=day)
    dec = (norm or {}).get("decisions") or {}
    cand_rows = [dict(label_task_id=tid, candidate_no=c["no"], scenic_id=c["scenic_id"], scenic_name=c["scenic_name"], province=c["province"],
                      city=c["city"], scenic_main_type=c["main_type"], scenic_sub_type=c["sub_type"], scenic_grade_level=c["grade"],
                      candidate_role=c["role"], pick_rule=c["pick_rule"], shown_core=shown(c)[0], shown_desc=shown(c)[1],
                      ai_decision=(dec.get(c["no"]) or {}).get("decision") or ("不符" if norm is None else None),
                      decision_reason=(dec.get(c["no"]) or {}).get("reason") or (f"预检：{precheck}" if norm is None else None), travel_date=day)
                 for c in cands]
    feat_rows = [dict(label_task_id=tid, feature_seq=i, feature_type=f["type"], feature_desc=f["desc"],
                      **dict(zip(BBOX_COLS, f.get("bbox") or (None,) * 4)), travel_date=day)
                 for i, f in enumerate((norm or {}).get("features") or [], 1)]
    steps = (norm or {}).get("steps") or {}
    step_rows = [dict(label_task_id=tid, step_no=i, step_type=s, step_text=steps[s], travel_date=day) for i, s in enumerate(STEPS, 1) if s in steps]
    return dict(task=task, candidates=cand_rows, features=feat_rows, steps=step_rows)


def _js(v):
    if isinstance(v, (list, dict)) or v is None:
        return v if v is not None else []
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return []


def assemble(rows):
    """四张表的行 → 完整结构（页面看的、完整 JSON 导出的都是它）。"""
    t = rows["task"]
    return {
        "label_task_id": t["label_task_id"], "task_type": "IMG", "task_name": "景点图像识别",
        "image": {k: t.get(k) for k in ("record_id", "image_id", "image_url", "image_width", "image_height", "review_id", "poi_id", "poi_name",
                                       "scenic_id", "scenic_name", "province", "city", "district")},
        "candidates": [dict(no=c["candidate_no"], scenic_id=c["scenic_id"], scenic_name=c["scenic_name"], province=c["province"], city=c["city"],
                            main_type=c["scenic_main_type"], sub_type=c["scenic_sub_type"], grade=c["scenic_grade_level"], role=c["candidate_role"],
                            pick_rule=c["pick_rule"], core=c.get("shown_core"), desc=c.get("shown_desc"), decision=c["ai_decision"], reason=c["decision_reason"])
                       for c in sorted(rows["candidates"], key=lambda c: c["candidate_no"])],
        "features": [dict(seq=f["feature_seq"], type=f["feature_type"], desc=f["feature_desc"],
                          bbox=[int(f[k]) for k in BBOX_COLS] if all(f.get(k) is not None for k in BBOX_COLS) else None)
                     for f in sorted(rows["features"], key=lambda f: f["feature_seq"])],
        "reasoning": dict(steps=[dict(no=s["step_no"], step=s["step_type"], text=s["step_text"]) for s in sorted(rows["steps"], key=lambda s: s["step_no"])],
                          text=t["reasoning_text"], char_count=t["reasoning_char_qty"]),
        "label": dict(result=t["label_result"], result_type=t["label_result_type"], candidate_no=t["label_candidate_no"], scenic_id=t["label_scenic_id"],
                      boundary=t["boundary_type"], confidence=_f(t.get("confidence")), is_consistent=t.get("is_consistent"), source_candidate_no=t["source_candidate_no"]),
        "quality": dict(precheck=t["precheck_status"], model_called=bool(t["model_called"]), needs_review=bool(t["needs_review"]),
                        check_flags=_js(t["check_flags"]), retry=t.get("retry_qty") or 0),
        "source": dict(watermark=dict(dataset="img_label", key=t["label_task_id"]), model=t.get("model_name"), prompt_version=t.get("prompt_version"), variant=t.get("variant_no"), labeled_at=str(t.get("labeled_at") or ""),
                       elapsed_s=_f(t.get("elapsed_s")), request_id=t.get("request_id"), travel_date=t.get("travel_date"),
                       tables=dict(task=TASK_TABLE, candidate=CAND_TABLE, feature=FEATURE_TABLE, step=STEP_TABLE)),
    }


def _f(v):
    return None if v is None else float(v)


def sft_sample(rec, style="think"):
    """微调样本：完整结构 → 标准 JSON（ai-label/2.0）→ messages。和七个数据集同一套转换，候选来源 / 干扰项身份不进样本。"""
    std = standard.from_img_record(rec)
    return standard.to_train(std, style)


# ---------------------------------------------------------------- 标注一张
def label_one(img, variant, pool, cfg, seed=7, retry=1):
    """返回 dict(kind=ok|invalid|fail, rows, record, exchange, error)。kind=fail（下载 / 调用失败）不写库，下次重跑。"""
    cands = make_candidates(img, pool, seed, variant)
    ex = dict(candidates=[{k: c[k] for k in ("no", "scenic_name", "role", "pick_rule")} for c in cands], calls=[])
    try:
        data, ctype = fetch_image(img["image_url"])
        problem, w, h = inspect_image(data)
    except DeadImage as e:
        problem, w, h = str(e), None, None
    except Exception as e:  # noqa: BLE001
        return dict(kind="fail", error=f"图片下载失败：{type(e).__name__}: {e}", exchange=ex)
    if w and not str(img.get("width") or "").isdigit():
        img = dict(img, width=str(w), height=str(h))
    if problem:
        rows = build_rows(img, variant, cands, precheck=problem)
        return dict(kind="invalid", rows=rows, record=assemble(rows), exchange=ex)
    data, masks = privacy_mask(data, cfg, img.get("image_id"))
    if masks:
        ctype = "image/jpeg"
        ex["masks"] = masks
    uri = data_uri(data, ctype)
    fix, norm, flags, raw, raw_used, meta = None, None, [], None, None, {}
    for attempt in range(retry + 1):
        prompt = build_prompt(cands, fix)
        try:
            raw, elapsed, info = llm.call(cfg, prompt, images=[uri])
        except llm.AIError as e:
            llm.log_call(dict(ok=False, kind="img_label", scenic_id=img["scenic_id"], scenic_name=img.get("scenic_name"), error=str(e),
                                   request_id=e.request_id, model=cfg.get("ai_model")))
            return dict(kind="fail", error=str(e), exchange=ex)
        meta = dict(elapsed=round(meta.get("elapsed", 0) + elapsed, 1), request_id=info.get("request_id"))
        ex["calls"].append(dict(prompt=prompt, raw=raw, elapsed=elapsed, request_id=info.get("request_id"), usage=info.get("usage")))
        llm.log_call(dict(ok=True, kind="img_label", scenic_id=img["scenic_id"], scenic_name=img.get("scenic_name"), elapsed=elapsed,
                               request_id=info.get("request_id"), model=cfg.get("ai_model")))
        try:
            js = llm.parse(raw)
            n2, f2 = check(js, cands)
        except llm.AIError as e:
            n2, f2 = None, [f"输出不是合法 JSON：{e}"]
        if n2 is not None:  # 解析成功的才采用（重写那次不是合法 JSON 时，保留上一次的结果和原文）
            norm, flags, raw_used = n2, f2, raw
        elif norm is None:
            flags = f2
        if not f2:
            break
        fix = f2
    if norm is None:
        return dict(kind="fail", error="模型输出不合格：" + "；".join(flags), exchange=ex)
    rows = build_rows(img, variant, cands, norm=norm, flags=flags, model=cfg.get("ai_model"), meta=meta, raw=raw_used, retry=len(ex["calls"]) - 1)
    return dict(kind="ok", rows=rows, record=assemble(rows), exchange=ex)


# ---------------------------------------------------------------- MySQL
def _t(name):
    from workbench.core import db
    return db.ident(name)


def _same(cur, expr, name):
    """跨表比较 label_task_id：把 expr 转成表 name 的 label_task_id 的排序规则（两张表规则不同也不报 1267）。"""
    from workbench.core import db
    return db.same_as(cur, expr, _t(name), "label_task_id")


def ddl():
    from workbench.repositories.table_docs import commented
    return [commented(d) for d in [
        f"""CREATE TABLE IF NOT EXISTS {_t(TASK_TABLE)} (
  label_task_id VARCHAR(96) NOT NULL COMMENT '标注任务ID：imgl_<景区ID>_<图片ID>_v<版本>',
  task_type VARCHAR(8) NOT NULL DEFAULT 'IMG' COMMENT '标注任务：IMG 景点图像识别',
  record_id VARCHAR(64) NOT NULL COMMENT '交付图片记录ID', image_id VARCHAR(32) NOT NULL COMMENT '图片ID', image_url VARCHAR(512) NOT NULL,
  image_width INT NULL, image_height INT NULL, review_id VARCHAR(32) NULL COMMENT '点评ID',
  poi_id VARCHAR(32) NULL COMMENT '携程 POI', poi_name VARCHAR(255) NULL,
  scenic_id VARCHAR(64) NOT NULL COMMENT '图片来源景区（正确答案）', scenic_name VARCHAR(255) NULL,
  province VARCHAR(64) NULL, city VARCHAR(64) NULL, district VARCHAR(64) NULL,
  source_candidate_no CHAR(1) NULL COMMENT '来源景区在候选里的字母',
  label_result VARCHAR(255) NOT NULL COMMENT '标注结果：选中的景区名称 / 无法判断 / 错配 / 无效',
  label_result_type VARCHAR(16) NOT NULL COMMENT 'match 选中候选 / unsure 无法判断 / mismatch 错配 / invalid 无效',
  label_candidate_no CHAR(1) NULL COMMENT '选中的候选字母', label_scenic_id VARCHAR(64) NULL COMMENT '选中的景区ID',
  is_consistent TINYINT NULL COMMENT '选中的是否就是来源景区：1-是 0-否（非选中结果为空）',
  boundary_type VARCHAR(32) NULL COMMENT '边界情况：无 / 局部特写或遮挡 / 同框多主体 / 夜景雾天逆光 / 主体与候选不符 / 纯色或文字截图',
  reasoning_text TEXT NULL COMMENT '推理描述（80~200 字）', reasoning_char_qty INT NULL, confidence DECIMAL(4,3) NULL COMMENT '模型自评置信度',
  precheck_status VARCHAR(64) NOT NULL DEFAULT '通过' COMMENT '预检：通过 / 链接失效 HTTP xxx / 纯色图 / 图片过小……（不通过的不调模型，直接无效）',
  model_called TINYINT NOT NULL DEFAULT 1 COMMENT '是否调用了模型',
  needs_review TINYINT NOT NULL DEFAULT 0 COMMENT '需复核：规则检查没过或与来源不一致', check_flags TEXT NULL COMMENT '质检问题（JSON 数组）',
  retry_qty INT NOT NULL DEFAULT 0 COMMENT '按质检问题让模型重写的次数',
  model_name VARCHAR(128) NULL, prompt_version VARCHAR(32) NULL, variant_no INT NOT NULL DEFAULT 1 COMMENT '第几版（同一张图换一组干扰项）',
  elapsed_s DECIMAL(8,1) NULL, request_id VARCHAR(128) NULL, model_raw LONGTEXT NULL COMMENT '模型最后一次原始输出',
  labeled_at DATETIME NOT NULL COMMENT '标注时间', travel_date INT NOT NULL COMMENT '标注日期 YYYYMMDD',
  PRIMARY KEY (label_task_id), KEY idx_scenic (scenic_id), KEY idx_record (record_id), KEY idx_result (label_result_type), KEY idx_date (travel_date)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 标注 · 景点图像识别：标注任务与结果（一张图一次标注一行）'""",
        f"""CREATE TABLE IF NOT EXISTS {_t(CAND_TABLE)} (
  label_task_id VARCHAR(96) NOT NULL, candidate_no CHAR(1) NOT NULL COMMENT '候选字母 A/B/C（顺序已打乱）',
  scenic_id VARCHAR(64) NOT NULL, scenic_name VARCHAR(255) NULL, province VARCHAR(64) NULL, city VARCHAR(64) NULL,
  scenic_main_type VARCHAR(64) NULL, scenic_sub_type VARCHAR(64) NULL, scenic_grade_level VARCHAR(8) NULL,
  candidate_role VARCHAR(8) NOT NULL COMMENT '来源 / 干扰项（不给模型看）',
  pick_rule VARCHAR(32) NULL COMMENT '干扰项怎么挑的：同子类型·名称同类 / 同子类型 / 子类型相近 / 同主类型·名称同类 / 同主类型 / 名称同类 / 随机',
  shown_core VARCHAR(255) NULL COMMENT '提示词里给模型看的核心景点（截断后）', shown_desc TEXT NULL COMMENT '提示词里给模型看的简介（截断后）',
  ai_decision VARCHAR(8) NULL COMMENT '模型判定：选中 / 排除 / 无法区分 / 不符', decision_reason TEXT NULL COMMENT '选中或排除的理由',
  travel_date INT NOT NULL,
  PRIMARY KEY (label_task_id, candidate_no), KEY idx_scenic (scenic_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 标注 · 景点图像识别：3 个候选及判定理由'""",
        f"""CREATE TABLE IF NOT EXISTS {_t(FEATURE_TABLE)} (
  label_task_id VARCHAR(96) NOT NULL, feature_seq INT NOT NULL,
  feature_type VARCHAR(16) NOT NULL COMMENT '主体形态 / 层数 / 顶部造型 / 颜色 / 材质结构 / 参照物 / 倒影 / 文字标识 / 环境光线',
  feature_desc TEXT NOT NULL COMMENT '图中看得到的特征描述',
  bbox_x1 SMALLINT NULL COMMENT '特征位置 bbox：按图片宽高归一化到 0~1000，左上角为原点；四列都空 = 整图属性 / v1 旧数据',
  bbox_y1 SMALLINT NULL, bbox_x2 SMALLINT NULL, bbox_y2 SMALLINT NULL, travel_date INT NOT NULL,
  PRIMARY KEY (label_task_id, feature_seq)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 标注 · 景点图像识别：图特征（描述图）'""",
        f"""CREATE TABLE IF NOT EXISTS {_t(STEP_TABLE)} (
  label_task_id VARCHAR(96) NOT NULL, step_no INT NOT NULL COMMENT '1~5',
  step_type VARCHAR(16) NOT NULL COMMENT '主体形态 / 材质结构 / 环境光线 / 逐一排除 / 结论', step_text TEXT NOT NULL, travel_date INT NOT NULL,
  PRIMARY KEY (label_task_id, step_no)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 标注 · 景点图像识别：推理链（每步一行）'""",
    ]]


NEW_COLUMNS = {  # v2 新增的列：老库建表后补上
    "candidates": [("shown_core", "VARCHAR(255) NULL COMMENT '提示词里给模型看的核心景点（截断后）' AFTER pick_rule"),
                   ("shown_desc", "TEXT NULL COMMENT '提示词里给模型看的简介（截断后）' AFTER shown_core")],
    "features": [("bbox_x1", "SMALLINT NULL COMMENT '特征位置 bbox：0~1000 归一化' AFTER feature_desc"), ("bbox_y1", "SMALLINT NULL COMMENT '特征区域左上角 y（0~1000）' AFTER bbox_x1"),
                 ("bbox_x2", "SMALLINT NULL COMMENT '特征区域右下角 x（0~1000）' AFTER bbox_y1"), ("bbox_y2", "SMALLINT NULL COMMENT '特征区域右下角 y（0~1000）' AFTER bbox_x2")],
}


def ensure_tables(cur):
    for s in ddl():
        cur.execute(s)
    for k, cols in NEW_COLUMNS.items():
        cur.execute(f"SHOW COLUMNS FROM {_t(TABLE_OF[k])}")
        have = {r["Field"] for r in cur.fetchall()}
        for name, spec in cols:
            if name not in have:
                cur.execute(f"ALTER TABLE {_t(TABLE_OF[k])} ADD COLUMN {name} {spec}")


TABLE_OF = {"task": TASK_TABLE, "candidates": CAND_TABLE, "features": FEATURE_TABLE, "steps": STEP_TABLE}


def write(conn, rows, run_id=None):
    """一次标注的四张表 + 水印一起写（同一个事务）：先删这个 label_task_id 的旧行再插入，重跑覆盖。"""
    tid = rows["task"]["label_task_id"]
    with conn.cursor() as cur:
        for k in ("candidates", "features", "steps"):
            cur.execute(f"DELETE FROM {_t(TABLE_OF[k])} WHERE label_task_id = %s", (tid,))
        for k in ("task", "candidates", "features", "steps"):
            lst = [rows[k]] if k == "task" else rows[k]
            if not lst:
                continue
            cols = list(lst[0])
            verb = "REPLACE" if k == "task" else "INSERT"
            cur.executemany(f"{verb} INTO {_t(TABLE_OF[k])} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                            [tuple(r[c] for c in cols) for r in lst])
        t = rows["task"]  # 水印：这个标注单元完成了（和四张表同一个事务，要么都在、要么都不在）
        watermark.mark(cur, "img_label", tid, tid, run_id, model=t.get("model_name"), needs_review=t.get("needs_review"),
                       note=None if t.get("model_called") else f"预检：{t.get('precheck_status')}")
    conn.commit()


def done_ids(log=print):
    """已完成的标注单元：结果表里有的 ∪ 水印表里有的（第一次用水印时会按结果表补）。"""
    from workbench.core import db
    with db.cursor() as cur:
        ensure_tables(cur)
        watermark.ensure(cur)
        cur.execute(f"SELECT label_task_id FROM {_t(TASK_TABLE)}")
        have = {r["label_task_id"] for r in cur.fetchall()}
    return have | watermark.resume_keys("img_label", log=log)


def done_count():
    """已完成的标注单元数（结果表 ∪ 水印表，和断点续跑用的是同一个口径）。"""
    from workbench.core import db
    with db.cursor() as cur:
        ensure_tables(cur)
        watermark.ensure(cur)
        cur.execute(f"""SELECT COUNT(*) n FROM (SELECT label_task_id k FROM {_t(TASK_TABLE)}
                        UNION SELECT {_same(cur, 'gen_key', TASK_TABLE)} FROM {watermark.TABLE} WHERE dataset='img_label' AND status IN ('done','skipped')) u""")
        return int(cur.fetchone()["n"] or 0)


def _where(f):
    w, p = [], []
    if f.get("city"):
        w.append("t.city = %s")
        p.append(f["city"])
    names = [x.strip() for x in re.split(r"[,，]", str(f.get("scenic") or "")) if x.strip()]
    if names:
        w.append("(" + " OR ".join(["t.scenic_id = %s OR t.scenic_name LIKE %s"] * len(names)) + ")")
        for x in names:
            p += [x, f"%{x}%"]
    if f.get("result") in RESULT_NAME:
        w.append("t.label_result_type = %s")
        p.append(f["result"])
    if f.get("consistent") in ("yes", "no"):
        w.append("t.is_consistent = %s")
        p.append(1 if f["consistent"] == "yes" else 0)
    if f.get("review") in ("ok", "review"):
        w.append("t.needs_review = %s")
        p.append(1 if f["review"] == "review" else 0)
    if f.get("called") in ("yes", "no"):
        w.append("t.model_called = %s")
        p.append(1 if f["called"] == "yes" else 0)
    d = re.sub(r"\D", "", str(f.get("gen_date") or ""))[:8]
    if len(d) == 8:
        w.append("t.travel_date = %s")
        p.append(int(d))
    ids = [x.strip() for x in re.split(r"[,，\s]+", str(f.get("sid") or "")) if x.strip()]
    if ids:
        w.append(f"t.label_task_id IN ({','.join(['%s'] * len(ids))})")
        p += ids
    return (" WHERE " + " AND ".join(w) if w else ""), p


LIST_COLS = ("label_task_id, record_id, image_id, image_url, poi_name, scenic_id, scenic_name, city, label_result, label_result_type, label_candidate_no, "
             "source_candidate_no, is_consistent, boundary_type, reasoning_text, reasoning_char_qty, confidence, precheck_status, model_called, "
             "needs_review, check_flags, retry_qty, model_name, variant_no, labeled_at, travel_date")


def list_page(f, offset=0, limit=50):
    from workbench.core import db
    sql, p = _where(f)
    with db.cursor() as cur:
        ensure_tables(cur)
        cur.execute(f"SELECT COUNT(*) n FROM {_t(TASK_TABLE)} t{sql}", p)
        total = int(cur.fetchone()["n"])
        cur.execute(f"SELECT {', '.join('t.' + c.strip() for c in LIST_COLS.split(','))} FROM {_t(TASK_TABLE)} t{sql} "
                    f"ORDER BY t.labeled_at DESC, t.label_task_id LIMIT %s OFFSET %s", p + [int(limit), int(offset)])
        items = cur.fetchall()
        ids = [r["label_task_id"] for r in items]
        cands = {}
        if ids:
            cur.execute(f"SELECT label_task_id, candidate_no, scenic_name, candidate_role, ai_decision FROM {_t(CAND_TABLE)} "
                        f"WHERE label_task_id IN ({','.join(['%s'] * len(ids))}) ORDER BY candidate_no", ids)
            for c in cur.fetchall():
                cands.setdefault(c["label_task_id"], []).append(dict(no=c["candidate_no"], name=c["scenic_name"], role=c["candidate_role"], decision=c["ai_decision"]))
    masks = {}
    try:  # 列表小图也盖上打码区（图片库里记的）
        from workbench.repositories import image as image_repo
        masks = image_repo.mask_many([r.get("image_id") for r in items])
    except Exception:  # noqa: BLE001
        pass
    for r in items:
        r["id"] = r.pop("label_task_id")
        r["mask_regions"] = (masks.get(str(r.get("image_id"))) or {}).get("mask_regions") or []
        r["flags"] = _js(r.pop("check_flags"))
        r["candidates"] = cands.get(r["id"], [])
        r["labeled_at"] = str(r["labeled_at"] or "")
        r["confidence"] = _f(r["confidence"])
    return dict(total=total, items=items)


def fetch_rows(cur, tid):
    cur.execute(f"SELECT * FROM {_t(TASK_TABLE)} WHERE label_task_id = %s", (tid,))
    t = cur.fetchone()
    if not t:
        return None
    rows = dict(task=t)
    for k, order in (("candidates", "candidate_no"), ("features", "feature_seq"), ("steps", "step_no")):
        cur.execute(f"SELECT * FROM {_t(TABLE_OF[k])} WHERE label_task_id = %s ORDER BY {order}", (tid,))
        rows[k] = cur.fetchall()
    return rows


def get_item(tid):
    """一条的完整结构 + 四张表的原始行 + 微调样本（页面详情）。"""
    from workbench.core import db
    with db.cursor() as cur:
        ensure_tables(cur)
        rows = fetch_rows(cur, tid)
    if not rows:
        return None
    rec = assemble(rows)
    raw = rows["task"].pop("model_raw", None)
    tables = {TABLE_OF[k]: [_plain(r) for r in ([rows[k]] if k == "task" else rows[k])] for k in TABLE_OF}
    return dict(record=rec, tables=tables, sft=sft_sample(rec) if rows["task"]["model_called"] else None, model_raw=raw,
                mask_regions=_mask_regions(rec["image"].get("image_id")))


def _mask_regions(image_id):
    """页面上显示图片时盖住的打码区（图片库里记的，和送模型前打的码一致）；查不到返回 []。不进标注记录。"""
    if not str(image_id or "").isdigit():
        return []
    try:
        from workbench.repositories import image as image_repo
        cur = image_repo.mask_get(int(image_id))
        return (cur or {}).get("mask_regions") or []
    except Exception:  # noqa: BLE001
        return []


def _plain(r):
    return {k: (str(v) if hasattr(v, "isoformat") else float(v) if type(v).__name__ == "Decimal" else v) for k, v in r.items()}


def summary():
    from workbench.core import db
    with db.cursor() as cur:
        ensure_tables(cur)
        cur.execute(f"""SELECT COUNT(*) total, SUM(needs_review) review, SUM(label_result_type='match') match_n, SUM(label_result_type='unsure') unsure_n,
                        SUM(label_result_type='mismatch') mismatch_n, SUM(label_result_type='invalid') invalid_n, SUM(is_consistent=1) consistent_n,
                        SUM(is_consistent=0) inconsistent_n, SUM(model_called=0) precheck_n, COUNT(DISTINCT scenic_id) scenics,
                        SUM(model_called=1 AND needs_review=0) sft_n,
                        SUM({LEGACY_SQL}) legacy_n FROM {_t(TASK_TABLE)}""")
        r = {k: int(v or 0) for k, v in cur.fetchone().items()}
    called = r["total"] - r["precheck_n"]
    r["unsure_rate"] = round(r["unsure_n"] / called * 100, 1) if called else None
    r["consistent_rate"] = round(r["consistent_n"] / r["match_n"] * 100, 1) if r["match_n"] else None
    lo, hi = UNSURE_RANGE
    r["unsure_range"] = list(UNSURE_RANGE)
    r["unsure_hint"] = (None if r["unsure_rate"] is None or called < 100 or lo <= r["unsure_rate"] <= hi else
                        f"无法判断占 {r['unsure_rate']}%，T1 自检口径 {lo:g}%~{hi:g}%：" + ("过低，可能在硬猜（v3 旧数据一律选来源，可清理重标）" if r["unsure_rate"] < lo
                                                                                  else "过高，检查图片数据或候选是否有问题"))
    return r


SFT_FMTS = {"sft_jsonl": "think", "sft_split_jsonl": "split", "sft_swift_jsonl": "swift", "sft_sharegpt_jsonl": "sharegpt", "sft_alpaca_jsonl": "alpaca"}  # 微调样本：只出调过模型、质检通过、标准校验通过的
EXPORT_FMTS = {"std_jsonl": "标准 JSON（ai-label/2.0 多模态思维链，原始记录原样）",
               "sft_jsonl": "微调样本 · think（<think>感知 + 五步推理</think><answer>结果</answer>）",
               "sft_split_jsonl": "微调样本 · reasoning_content 与结果分开",
               "sft_swift_jsonl": "微调样本 · ms-swift / LLaMA-Factory（<image> 占位）",
               "sft_sharegpt_jsonl": "微调样本 · ShareGPT（conversations + images）",
               "sft_alpaca_jsonl": "微调样本 · Alpaca（instruction / input / output + images）",
               "full_jsonl": "完整结构 JSONL", "full_json": "完整结构 JSON",
               "csv_task": f"CSV · {TASK_TABLE}", "csv_candidate": f"CSV · {CAND_TABLE}", "csv_feature": f"CSV · {FEATURE_TABLE}", "csv_step": f"CSV · {STEP_TABLE}"}


def export_count(f):
    from workbench.core import db
    sql, p = _where(f)
    with db.cursor() as cur:
        ensure_tables(cur)
        cur.execute(f"SELECT COUNT(*) n, SUM(t.model_called=1 AND t.needs_review=0) sft FROM {_t(TASK_TABLE)} t{sql}", p)
        r = cur.fetchone()
    return dict(rows=int(r["n"] or 0), sft=int(r["sft"] or 0))


def export_iter(f, fmt="full_jsonl"):
    """导出：完整结构（四张表拼好）/ 微调样本（只要调用过模型且质检通过的）/ 单张表 CSV。逐条生成，不占内存。"""
    import pymysql
    from workbench.core import db
    sql, p = _where(f)
    lim = int(f.get("limit") or 0)
    if fmt.startswith("csv_"):
        k = {"csv_task": "task", "csv_candidate": "candidates", "csv_feature": "features", "csv_step": "steps"}[fmt]
        conn = pymysql.connect(**{**db.DB, "cursorclass": pymysql.cursors.SSDictCursor})
        try:
            with conn.cursor() as cur:
                if k == "task":
                    cur.execute(f"SELECT t.* FROM {_t(TASK_TABLE)} t{sql} ORDER BY t.travel_date, t.label_task_id" + (f" LIMIT {lim}" if lim else ""), p)
                else:
                    sub = f"SELECT t.label_task_id FROM {_t(TASK_TABLE)} t{sql}" + (f" ORDER BY t.travel_date, t.label_task_id LIMIT {lim}" if lim else "")
                    order = {"candidates": "candidate_no", "features": "feature_seq", "steps": "step_no"}[k]
                    cur.execute(f"SELECT c.* FROM {_t(TABLE_OF[k])} c JOIN ({sub}) s ON c.label_task_id = {_same(cur, 's.label_task_id', TABLE_OF[k])} "
                                f"ORDER BY c.label_task_id, c.{order}", p)
                buf = io.StringIO()
                w = None
                yield "﻿"
                for r in cur:
                    if w is None:
                        w = csv.writer(buf)
                        w.writerow(list(r))
                    w.writerow(["" if v is None else v for v in r.values()])
                    if buf.tell() > 1 << 16:
                        yield buf.getvalue()
                        buf.seek(0)
                        buf.truncate()
                yield buf.getvalue()
        finally:
            conn.close()
        return
    from workbench.core import db
    conn = pymysql.connect(**{**db.DB, "cursorclass": pymysql.cursors.SSDictCursor})
    ids = []
    try:
        with conn.cursor() as cur:
            extra = " AND t.model_called = 1 AND t.needs_review = 0" if fmt in SFT_FMTS else ""  # 微调样本只要调过模型且质检通过的
            where = sql + (extra if sql else extra.replace(" AND", " WHERE", 1))
            cur.execute(f"SELECT t.label_task_id FROM {_t(TASK_TABLE)} t{where} ORDER BY t.travel_date, t.label_task_id" + (f" LIMIT {lim}" if lim else ""), p)
            ids = [r["label_task_id"] for r in cur]
    finally:
        conn.close()
    if fmt == "full_json":
        yield "[\n"
    with db.cursor() as cur:
        for i, tid in enumerate(ids):
            rows = fetch_rows(cur, tid)
            if not rows:
                continue
            for k in ("task", "candidates", "features", "steps"):
                rows[k] = _plain(rows[k]) if k == "task" else [_plain(x) for x in rows[k]]
            rec = assemble(rows)
            if fmt == "std_jsonl":
                obj = standard.from_img_record(rec)
            elif fmt in SFT_FMTS:
                std = standard.from_img_record(rec)
                if std["quality"]["needs_review"]:  # 标准校验没过（如 v1 旧数据没有 bbox）不进微调样本
                    continue
                obj = standard.to_train(std, SFT_FMTS[fmt])
            else:
                obj = rec
            s = json.dumps(obj, ensure_ascii=False)
            yield (("," if i else "") + s + "\n") if fmt == "full_json" else s + "\n"
    if fmt == "full_json":
        yield "]\n"


# 需按 T1 边界重标的：调过模型、不是当前版本，且选了干扰项、是 v2 盲标的无法判断 / 错配，或 v3 带「局部特写或遮挡」「同框多主体」边界还硬选了来源
LEGACY_SQL = (f"(model_called = 1 AND COALESCE(prompt_version, '') <> '{PROMPT_VERSION}' AND (label_result_type IN ('unsure', 'mismatch') "
              "OR is_consistent = 0 OR boundary_type IN ('局部特写或遮挡', '同框多主体')))")
CLEAR_COND = {"review": " WHERE needs_review = 1", "legacy": f" WHERE {LEGACY_SQL}"}


def clear(scope="all"):
    """清理：all 全部 / review 只清需复核的 / legacy 只清需按 T1 边界重标的（选了干扰项、v2 盲标的无法判断 / 错配、
    v3 遮挡 / 同框多主体却硬选来源的）；清掉的下次重新标。"""
    from workbench.core import db
    with db.cursor() as cur:
        ensure_tables(cur)
        cond = CLEAR_COND.get(scope, "")
        cur.execute(f"SELECT COUNT(*) n FROM {_t(TASK_TABLE)}{cond}")
        n = int(cur.fetchone()["n"])
        for k in ("candidates", "features", "steps"):
            cur.execute(f"DELETE FROM {_t(TABLE_OF[k])} WHERE label_task_id IN (SELECT {_same(cur, 'label_task_id', TABLE_OF[k])} FROM (SELECT label_task_id FROM {_t(TASK_TABLE)}{cond}) x)")
        cur.execute(f"SELECT label_task_id FROM {_t(TASK_TABLE)}{cond}")
        ids = [r["label_task_id"] for r in cur.fetchall()]
        cur.execute(f"DELETE FROM {_t(TASK_TABLE)}{cond}")
    if scope in ("review", "legacy"):  # 清掉的从水印里去掉，下次会重新标
        watermark.unmark("img_label", keys=ids)
    else:
        watermark.unmark("img_label")
    return n


def delete_ids(ids, with_source=False, by=None):
    """删掉选中的标注结果（四张表）并去掉水印，下次会重新标。返回 (删掉的条数, {run_id: 条数}, 源图片删除结果或 None)。
    with_source：连同源图片一起删（图片表 + 交付表，记进已删除表，之后重采也不会写回；用 / 不用这张图的其他版本标注也一起删，不再重标）。"""
    from workbench.core import db
    ids = [str(x) for x in ids or [] if x]
    if not ids:
        return 0, {}, None
    src = []
    if with_source:
        with db.cursor() as cur:
            ensure_tables(cur)
            for i in range(0, len(ids), 1000):
                chunk = ids[i:i + 1000]
                cur.execute(f"SELECT DISTINCT record_id FROM {_t(TASK_TABLE)} WHERE label_task_id IN ({','.join(['%s'] * len(chunk))})", chunk)
                src += [r["record_id"] for r in cur.fetchall() if r["record_id"]]
            for i in range(0, len(src), 1000):  # 同一张图的其他版本（v2、v3…）也一起删
                chunk = src[i:i + 1000]
                cur.execute(f"SELECT label_task_id FROM {_t(TASK_TABLE)} WHERE record_id IN ({','.join(['%s'] * len(chunk))})", chunk)
                ids += [r["label_task_id"] for r in cur.fetchall()]
        ids = list(dict.fromkeys(ids))
    runs = watermark.run_ids("img_label", keys=ids)
    n = 0
    with db.cursor() as cur:
        ensure_tables(cur)
        for i in range(0, len(ids), 1000):
            chunk = ids[i:i + 1000]
            ph = ",".join(["%s"] * len(chunk))
            for k in ("candidates", "features", "steps"):
                cur.execute(f"DELETE FROM {_t(TABLE_OF[k])} WHERE label_task_id IN ({ph})", chunk)
            n += cur.execute(f"DELETE FROM {_t(TASK_TABLE)} WHERE label_task_id IN ({ph})", chunk) or 0
    watermark.unmark("img_label", keys=ids)
    gone = None
    if with_source and src:
        from workbench.repositories import image as image_repo
        gone = image_repo.images_delete(src, by=by)
    return n, runs, gone


# ---------------------------------------------------------------- 批量跑
def preview(args, log=print):
    """不调模型：按条件有多少张图、计划标注多少条、已标多少。"""
    rows = load_images(args, log)
    todo = plan(rows, int(args.per_poi or 0), max(1, int(args.variants or 1)), args.seed)
    try:
        done = done_ids() if not getattr(args, "dry_run", False) else set()
    except Exception as e:  # noqa: BLE001
        done = set()
        log(f"读 MySQL 已标注记录失败：{type(e).__name__}: {e}")
    left = sum(1 for img, v in todo if label_task_id(img, v) not in done)
    return dict(images=len(rows), pois=len({r["poi_id"] for r in rows}), scenics=len({r["scenic_id"] for r in rows}),
                planned=len(todo), done=len(todo) - left, left=left)


def run(args, cfg, log=print, should_stop=lambda: False, progress=lambda done, total: None, on_item=lambda item: None,
        run_id=None, count=None):
    """count()：标注表里本任务现在有几条（标注任务传进来）。传了就按它标到「本次最多」：边标边审、删掉的会接着补，
    已经够了就不再发新的；不传就是老规矩，本次最多处理 limit 条。"""
    cfg = dict(cfg, ai_web_search=False)  # 看图标注不联网：只凭图片和候选资料
    pool = load_pool(log)
    rows = load_images(args, log)
    variants = max(1, int(args.variants or 1))
    todo_all = plan(rows, int(args.per_poi or 0), variants, args.seed)
    dry = getattr(args, "dry_run", False)
    done = set() if dry else done_ids(log)
    run_id = run_id or watermark.new_run_id()
    if not dry:
        log(f"断点续跑：已完成 {len(done)} 个标注单元（结果表 + 水印表），本次任务 {run_id}")
    todo = [(img, v) for img, v in todo_all if label_task_id(img, v) not in done]
    left = len(todo)
    lim = int(args.limit or 0)

    def quota():  # 本次要处理几条（日志里的分母）：按标注表算时 = 还差几条，不超过还没标的
        if lim and count:
            return min(left, max(0, lim - int(count() or 0)))
        return min(left, lim) if lim else left

    def more(sent, running):  # 还要不要再发一条
        if not lim:
            return True
        if count:  # 标注表里已有的 + 正在标的 够了就不发；失败太多（超过目标条数）也停，免得把还没标的全试一遍
            return int(count() or 0) + running < lim and st["fail"] < max(lim, 10)
        return sent < lim
    log(f"景点图像识别：计划 {len(todo_all)} 条（每个 POI 最多 {args.per_poi or '不限'} 张 × {variants} 版），已标 {len(todo_all) - left}，"
        f"本次 {quota()} 条，并发 {args.workers}，模型 {cfg.get('ai_model')}{'（试跑，不写库）' if dry else ''}")
    out = OUT_ROOT / f"ai_label_img_{time.strftime('%Y%m%d')}"
    out.mkdir(parents=True, exist_ok=True)
    f_dry = (out / "dry_run.jsonl").open("a", encoding="utf-8") if dry else None
    f_fail = out / "failed.jsonl"
    lock = threading.Lock()
    conn = None
    st = dict(ok=0, review=0, invalid=0, fail=0, match=0, unsure=0, mismatch=0, consistent=0, inconsistent=0)

    def save(rows):
        nonlocal conn
        import pymysql
        from workbench.core import db
        with lock:
            if dry:
                f_dry.write(json.dumps(assemble(rows), ensure_ascii=False) + "\n")
                f_dry.flush()
                return
            for attempt in (1, 2):
                try:
                    if conn is None:
                        conn = pymysql.connect(**{**db.DB, "autocommit": False})
                    write(conn, rows, run_id)
                    return
                except pymysql.err.OperationalError:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                    conn = None
                    if attempt == 2:
                        raise

    def one(img, v):
        r = label_one(img, v, pool, cfg, seed=args.seed, retry=int(getattr(args, "retry", 1)))
        if r["kind"] != "fail":
            try:
                save(r["rows"])
            except Exception as e:  # noqa: BLE001
                r = dict(kind="fail", error=f"写 MySQL 失败：{type(e).__name__}: {e}", exchange=r.get("exchange"))
        return r

    n = sent = 0
    if not dry:
        from workbench.core import db
        with db.cursor() as cur:
            ensure_tables(cur)
    with ThreadPoolExecutor(max(1, int(args.workers or 1))) as ex:
        it = iter(todo)
        running = {}
        while True:
            while len(running) < max(1, int(args.workers or 1)) and more(sent, len(running)) and not should_stop():
                nxt = next(it, None)
                if nxt is None:
                    break
                running[ex.submit(one, *nxt)] = nxt
                sent += 1
            if not running:
                break
            fin, _ = wait(running, return_when=FIRST_COMPLETED)
            for fu in fin:
                img, v = running.pop(fu)
                try:
                    r = fu.result()
                except Exception as e:  # noqa: BLE001
                    r = dict(kind="fail", error=f"{type(e).__name__}: {e}")
                n += 1
                kind = r["kind"]
                st["fail" if kind == "fail" else "invalid" if kind == "invalid" else "ok"] += 1
                rec = r.get("record")
                if rec:
                    lb, q = rec["label"], rec["quality"]
                    st["review"] += int(q["needs_review"])
                    if lb["result_type"] in ("match", "unsure", "mismatch"):
                        st[lb["result_type"]] += 1
                    if lb["is_consistent"] == 1:
                        st["consistent"] += 1
                    elif lb["is_consistent"] == 0:
                        st["inconsistent"] += 1
                    log(f"[{n}] {img.get('scenic_name')} · {img['image_id']} → {lb['result']}"
                        + (f"（{'与来源一致' if lb['is_consistent'] else '与来源不一致'}）" if lb["is_consistent"] is not None else "")
                        + (f" · 需复核：{'；'.join(q['check_flags'])[:120]}" if q["needs_review"] else ""))
                else:
                    log(f"[{n}] {img.get('scenic_name')} · {img['image_id']} 失败：{r.get('error')}")
                    with lock, f_fail.open("a", encoding="utf-8") as ff:
                        ff.write(json.dumps(dict(label_task_id=label_task_id(img, v), image_url=img["image_url"], error=r.get("error"), time=_now()),
                                            ensure_ascii=False) + "\n")
                on_item(dict(kind=kind, img=img, variant=v, record=rec, error=r.get("error"), exchange=r.get("exchange")))
                progress(n, n + quota() if not count else lim)
    if f_dry:
        f_dry.close()
    if conn is not None:
        conn.close()
    stopped = should_stop()
    log(("已停止" if stopped else "完成") + f"：处理 {n} 条，标注 {st['ok']}（选中 {st['match']} / 无法判断 {st['unsure']} / 错配 {st['mismatch']}）、"
        f"预检无效 {st['invalid']}、失败 {st['fail']}；与来源一致 {st['consistent']}、不一致 {st['inconsistent']}；需复核 {st['review']}"
        + (f"；试跑结果 {out / 'dry_run.jsonl'}" if dry else ""))
    return dict(st, processed=n, out=str(out), cancelled=int(stopped))


# ---------------------------------------------------------------- 命令行
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("img", help="景点图像识别：AI 标注")
    a.add_argument("--file", default="", help="交付图片 CSV 或含 CSV 的 zip（只写文件名就到 paths.delivery_dir 里找）；不填从 MySQL 交付图片读")
    a.add_argument("--city", default="")
    a.add_argument("--scenic", default="", help="景区 ID 或名称，逗号分隔")
    a.add_argument("--per-poi", dest="per_poi", type=int, default=5, help="每个 POI 最多标几张（0 不限），默认 5")
    a.add_argument("--variants", type=int, default=1, help="同一张图出几版（每版一组不同的干扰项）")
    a.add_argument("--limit", type=int, default=20, help="本次最多几条（0 = 全部）")
    a.add_argument("--workers", type=int, default=3)
    a.add_argument("--retry", type=int, default=1, help="质检没过时让模型按问题重写几次")
    a.add_argument("--seed", type=int, default=7)
    a.add_argument("--model", default="", help="模型 ID（需支持图片输入）；不填用 config.yaml llm.vision_model，再没有用设置页的")
    a.add_argument("--preview", action="store_true", help="只看数量，不调模型")
    a.add_argument("--dry-run", dest="dry_run", action="store_true", help="不写 MySQL，结果写 out/ai_label_img_<日期>/dry_run.jsonl")
    e = sub.add_parser("export", help="从 MySQL 导出")
    e.add_argument("--fmt", default="full_jsonl", choices=list(EXPORT_FMTS))
    e.add_argument("--out", required=True)
    for k in ("city", "scenic", "result", "consistent", "review", "gen_date", "sid"):
        e.add_argument(f"--{k}", default="")
    e.add_argument("--limit", type=int, default=0)
    args = ap.parse_args(argv)
    if args.cmd == "export":
        f = {k: getattr(args, k) for k in ("city", "scenic", "result", "consistent", "review", "gen_date", "sid", "limit")}
        with open(args.out, "w", encoding="utf-8", newline="") as fh:
            for chunk in export_iter(f, args.fmt):
                fh.write(chunk)
        print(f"已导出到 {args.out}")
        return
    if args.preview:
        print(json.dumps(preview(args), ensure_ascii=False, indent=1))
        return
    prefs = {}
    try:
        from workbench.repositories import settings as settings_repo
        prefs = settings_repo.settings_load("service")
    except Exception as ex:  # noqa: BLE001
        print(f"读工作台设置失败（{type(ex).__name__}），只用环境变量 ARK_API_KEY")
    cfg = llm.config(prefs)
    cfg["ai_model"] = args.model or llm.vision_model(cfg)
    if not cfg.get("ai_api_key"):
        raise SystemExit("没有方舟 API Key：在工作台「设置 → AI 判断」里填，或 export ARK_API_KEY=…")
    run(args, cfg, log=lambda m: print(m, flush=True))


if __name__ == "__main__":
    main()
