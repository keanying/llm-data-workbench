"""业务层 · AI 标注任务：工作台「AI 标注」页上每个数据集「新建标注任务」后在后台跑的一整套流程。

数据集和流程：
- CS 智能客服 / GE 讲解内容评价 / NAR 个性化讲解：没有现成语料，从生成训练数据开始。只需给「生成条数」，
  取几通 / 每份资料几版按可用资料量和已生成量自动配置（同原「生成训练数据」页的数量），达到条数就停——
    ① 生成训练数据 + 思维链：按真实数据用大模型生成样本（CS 改写真实对话 / 按景区数据扩展，GE、NAR 按知识库），
       每条生成后接着写多模态思维链（ai-label/2.0：感知 + 五步推理 + 结果），程序校验，写 MySQL；
    ② 补写思维链：生成时思维链调用失败的，再补写一次；
  另有「补写 / 复查思维链」任务：给库里已有、还没有思维链的样本补写；勾「按当前口径复查」时，已有但不符合当前标注口径的也重写。
- IMG 景点图像识别：图片已经在库里，直接标注（候选 + 图特征 + 推理链，四张表）。
- SEN 评价情感：直接读客户评论表（src_opinion_social_work_comment_di），看图 + 文字标注、写思维链，结果写回评论表的 AI 结果列
  （services/labeling/sen_label.py）；按景区 / 渠道 / 发布日期 / 范围（未标注、AI 需复核、AI 已标）选行，人工复核过的不动。

排队：可以一次建好几个任务（不同数据集也行），按创建顺序依次跑，同时只跑一个。
断点：生成和标注都有水印（gen_watermark），停掉再「继续」接着跑，不重复调用模型。
任务记录（参数、状态、进度、统计、日志）存 MySQL（repositories/label_runs.py），服务重启后还在。
"""
import copy
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from workbench.config import settings
from workbench.services.labeling import cot_gen

# 数据集：kind = gen（先生成再写思维链）/ img（已有图片直接标注）/ corpus（客户表里已有语料，直接标注写思维链：SEN）
DATASETS = {
    "img": dict(name="IMG 景点图像识别", kind="img", ready=True, flow="已有图片 → 直接标注（候选 + 图特征 + 推理链）"),
    "cs": dict(name="CS 智能客服", kind="gen", ready=True, cot="cs", flow="生成客服会话 → 写思维链 → 补写失败的"),
    "ge": dict(name="GE 讲解内容评价", kind="gen", ready=True, cot="eval", mode="guide_eval", flow="生成讲解文字 + 标准答案 → 写思维链 → 补写失败的"),
    "nar": dict(name="NAR 个性化讲解", kind="gen", ready=True, cot="narr", mode="guide_narr", flow="生成游客画像 + 讲解词 → 写思维链 → 补写失败的"),
    "sen": dict(name="SEN 评价情感", kind="corpus", ready=True, flow="客户评论表 → 看图 + 文字标注、写思维链 → 写回评论表 AI 结果列"),
}
CS_MODES = {"rewrite": "改写真实对话", "expand": "按景区数据扩展"}
ACTIONS = {"generate": "生成 + 思维链", "fill": "补写 / 复查思维链", "label": "直接标注", "fix": "自检修复历史需复核"}
STAGES = {
    "generate": [("gen", "生成训练数据 + 思维链"), ("repair", "补写失败的思维链")],
    "fill": [("fill", "补写 / 复查思维链")],
    "fix": [("fix_samples", "自检修复需复核的样本"), ("fix_cot", "自检修复需复核的思维链")],
    "label": [("label", "标注（候选 + 图特征 + 推理链）")],
}
DS_STAGES = {"sen": [("sen", "标注评论（看图 + 文字）→ 写回评论表")]}  # 和动作的默认阶段不同的数据集
# 清理：数据集 → 训练数据清理（services/fix/data_clean.py）里的数据集
CLEAN_SETS = {"cs": {"rewrite": "cs_rewrite", "expand": "cs_expand"}, "ge": {"": "eval"}, "nar": {"": "narr"}}
COT_DATASET = {"cs": "cs_label", "ge": "ge_label", "nar": "nar_label", "sen": "sen_label"}
WM_DATASET = {"img": ["img_label"], "cs": ["cs_rewrite", "cs_expand"], "ge": ["guide_eval"], "nar": ["guide_narr"]}

# 生成参数（和原「生成训练数据」页一样；工作台只写 MySQL，固定附带思维链）
GEN_DEFAULTS = dict(mode="rewrite", count=20, data_dir="", data_type="真实", split="train", city="", intent="", scenic="", scenic_city="", limit=20, variants=1,
                    workers=3, allow_unmapped=False, no_db=False, mysql=True, out="", seed=7, topics="", grade="", only_approved=False, kb="",
                    ai_model="", ai_web_search=None, cot=True, files=False)
FILL_DEFAULTS = dict(method="", limit=0, workers=4, recheck=False, ai_model="")
FIX_DEFAULTS = dict(limit=0, workers=4, ai_model="", auto=False)  # auto：服务启动时自动建的
IMG_DEFAULTS = dict(file="", city="", scenic="", per_poi=5, variants=1, limit=20, workers=3, retry=1, seed=7, ai_model="")


def stages_of(ds, action):
    return DS_STAGES.get(ds) or STAGES.get(action, [])


def stage_names():
    return dict(sum(STAGES.values(), []) + sum(DS_STAGES.values(), []))


def gen_mode(ds, p):
    return DATASETS[ds].get("mode") or ((p or {}).get("mode") if (p or {}).get("mode") in CS_MODES else "rewrite")


def gen_module(mode):
    from workbench.services.synth import cs_expand, cs_synth, guide_synth
    return guide_synth if mode in ("guide_eval", "guide_narr") else cs_expand if mode == "expand" else cs_synth


def _listish(v):
    return ",".join(str(x) for x in v if x) if isinstance(v, (list, tuple)) else (v or "")


def gen_args(p, data_dir_default=""):
    """生成参数 → 生成器要的 args。数据目录没填用设置里记住的 / 仓库自带的。"""
    a = dict(GEN_DEFAULTS)
    a.update({k: v for k, v in (p or {}).items() if k in GEN_DEFAULTS and v is not None})
    for k in ("intent", "topics", "grade", "kb"):
        a[k] = _listish(a[k])
    if not a["data_dir"]:
        from workbench.services.synth import cs_synth
        a["data_dir"] = data_dir_default or (str(cs_synth.DATA_DIR) if cs_synth.DATA_DIR.exists() else "")
    if not a["data_dir"]:
        raise ValueError("先填原始数据目录（解压后包含 dwd.dwd_cus_service_dialogue_df.csv 的目录）")
    for k in ("count", "limit", "variants", "workers", "seed"):
        a[k] = int(a[k] or 0)
    a["workers"] = max(1, min(a["workers"], 128))
    a["count"] = max(0, a["count"])
    a["variants"] = max(1, a["variants"])
    a.update(mysql=True, files=False, cot=True)  # 工作台：只写 MySQL，固定附带思维链
    return SimpleNamespace(**a)


def img_args(p):
    a = dict(IMG_DEFAULTS)
    a.update({k: v for k, v in (p or {}).items() if k in IMG_DEFAULTS and v is not None})
    for k in ("per_poi", "variants", "limit", "workers", "retry", "seed"):
        a[k] = int(a[k] or 0)
    a["workers"], a["variants"], a["retry"] = max(1, min(a["workers"], 64)), max(1, min(a["variants"], 10)), max(0, min(a["retry"], 3))
    if a["file"]:
        q = settings.path("delivery_dir")
        f = Path(a["file"])
        f = f if f.is_absolute() else (q / f if (q / f).exists() else settings.rel(f))
        if not f.exists():
            raise ValueError(f"找不到图片文件 {a['file']}")
        a["file"] = str(f)
    return SimpleNamespace(**a, dry_run=False, task="img")


def fill_args(p):
    a = dict(FILL_DEFAULTS)
    a.update({k: v for k, v in (p or {}).items() if k in FILL_DEFAULTS and v is not None})
    a["limit"], a["workers"] = max(0, int(a["limit"] or 0)), max(1, min(int(a["workers"] or 1), 64))
    a["recheck"] = bool(a["recheck"])
    a["method"] = a["method"] if a["method"] in CS_MODES else ""
    return SimpleNamespace(**a)


def fix_args(p):
    a = dict(FIX_DEFAULTS)
    a.update({k: v for k, v in (p or {}).items() if k in FIX_DEFAULTS and v is not None})
    a["limit"], a["workers"], a["auto"] = max(0, int(a["limit"] or 0)), max(1, min(int(a["workers"] or 1), 64)), bool(a["auto"])
    return SimpleNamespace(**a)


def normalize(ds, action, p, data_dir_default=""):
    """新建任务时校验参数，返回要存的参数（JSON）。不合法抛 ValueError。"""
    if ds not in DATASETS:
        raise ValueError(f"没有这个数据集：{ds}")
    d = DATASETS[ds]
    if not d["ready"]:
        raise ValueError(d.get("reason") or f"{d['name']} 还没接入")
    p = dict(p or {})
    if d["kind"] == "img":
        return "label", {k: v for k, v in vars(img_args(p)).items() if k in IMG_DEFAULTS} | {"file": p.get("file") or ""}
    if ds == "sen":
        from workbench.services.labeling import sen_label
        a = sen_label.args(p)
        if a.date_from and a.date_to and a.date_from > a.date_to:
            raise ValueError("发布日期的开始晚于结束")
        return "label", {k: v for k, v in vars(a).items() if k in sen_label.DEFAULTS}
    if action == "fill":
        return "fill", vars(fill_args(p))
    if action == "fix":
        return "fix", vars(fix_args(p))
    a = gen_args(dict(p, mode=gen_mode(ds, p)), data_dir_default)
    if a.count < 1:
        raise ValueError("生成条数至少 1 条")
    keep = {k: getattr(a, k) for k in GEN_DEFAULTS if k not in ("no_db", "mysql", "out", "files", "cot", "limit", "variants")}
    return "generate", keep


def default_name(ds, action, p):
    d = DATASETS[ds]
    short = d["name"].split()[0]
    if ds == "sen":
        from workbench.services.labeling import sen_label
        from workbench.services.labeling import sen_codes
        what = f"{sen_label.SCOPES.get(p.get('scope'), '')} · {p.get('limit') or '全部'} 条" + (f" · {p['scenic']}" if p.get("scenic") else "") + (
            f" · {sen_codes.channel_text(p['channel'])}" if p.get("channel") else "")
    elif action == "label":
        what = f"标注 {p.get('limit') or '全部'} 条" + (f" · {p['city']}" if p.get("city") else "")
    elif action == "fix":  # 自检修复：统一「自修复_」开头，一眼认出来
        return f"自修复_{short}_{'启动时自动' if p.get('auto') else (str(p.get('limit')) + ' 条' if p.get('limit') else '全部')}_{time.strftime('%m%d-%H%M')}"
    elif action == "fill":
        what = ("按当前口径复查" if p.get("recheck") else "补写思维链") + (f" · {CS_MODES[p['method']]}" if p.get("method") in CS_MODES else "")
        what += f" · {p.get('limit') or '全部'} 条"
    else:
        mode = p.get("mode")
        what = (CS_MODES.get(mode, "") + " · " if ds == "cs" else "") + f"{p.get('count') or 0} 条"
        what += f" · {p['scenic_city'] or p['city']}" if p.get("scenic_city") or p.get("city") else ""
    return f"{short} · {what} · {time.strftime('%m-%d %H:%M')}"


def make_cfg(ds, action, p, base):
    """本次任务用的模型配置：页面上填的模型 / 联网只对这次任务生效。图像要用支持看图的模型。"""
    from workbench.core import llm
    cfg = copy.deepcopy(base)
    if ds in ("img", "sen"):  # SEN 评论带配图：也用看图模型
        cfg["ai_model"] = (p.get("ai_model") or "").strip() or llm.vision_model(cfg)
    elif (p.get("ai_model") or "").strip():
        cfg["ai_model"] = p["ai_model"].strip()
    if action == "generate":
        cfg["ai_web_search"] = bool(p.get("ai_web_search"))  # 生成一般不需要联网：事实来自景区表 / 讲解资料
    return cfg


# ---------------------------------------------------------------- 逐条统计（任务列表上的数字）
def count_item(ds, stats, it):
    k = it.get("kind") or "failed"
    stats[k] = stats.get(k, 0) + 1
    rec = it.get("record") or {}
    if ds == "sen":
        std = (it.get("result") or {}).get("std") or {}
        out = std.get("output") or {}
        if (std.get("quality") or {}).get("needs_review"):
            stats["review_flag"] = stats.get("review_flag", 0) + 1
        key = out.get("sentiment") or ("剔除" if out.get("discard") not in (None, "正常标注") else None)
        if key:
            stats["s_" + key] = stats.get("s_" + key, 0) + 1
        return
    if ds == "img":
        lb = rec.get("label") or {}
        if (rec.get("quality") or {}).get("needs_review"):
            stats["review"] = stats.get("review", 0) + 1
        if lb.get("result_type"):
            stats[lb["result_type"]] = stats.get(lb["result_type"], 0) + 1
        if lb.get("is_consistent") is not None:
            c = "consistent" if lb["is_consistent"] else "inconsistent"
            stats[c] = stats.get(c, 0) + 1
        return
    src = rec.get("source") or {}
    if k == "ok" and src.get("needs_review"):
        stats["review"] = stats.get("review", 0) + 1
    if k == "ok" and (src.get("self_fix") or {}).get("status") == "fixed":
        stats["self_fixed"] = stats.get("self_fixed", 0) + 1
    if k == "ok" and (src.get("cot") or {}).get("fixed"):
        stats["cot_fixed"] = stats.get("cot_fixed", 0) + 1
    cs = (src.get("cot") or {}).get("status")
    if k == "ok" and cs:
        stats["cot_" + cs] = stats.get("cot_" + cs, 0) + 1


def gen_light(it):
    """生成任务处理记录的一行。"""
    rec, src = it.get("record") or {}, it.get("source") or {}
    er, rn = rec.get("eval_result"), rec.get("reference_narration")
    summary = (f"{er['verdict']}" + (f" · {er['scores']['总分']} 分" if er.get("scores") else "") if er
               else f"{rec['visitor_profile']['出游客群名称']} · {rn['char_count']} 字" if rn and rec.get("visitor_profile") else None)
    cot = (rec.get("source") or {}).get("cot") or {}
    cx = (it.get("exchange") or {}).get("cot") or {}
    cot_problems = cx.get("problems") if isinstance(cx.get("problems"), list) else []  # 处理记录里有原文；只剩条数时给空表
    return dict(n=it["n"], time=it["time"], kind=it["kind"], variant=it.get("variant"), error=it.get("error"),
                session_id=rec.get("session_id") or rec.get("eval_task_id") or rec.get("request_id"),
                scenic_id=rec.get("scenic_id") or src.get("scenic_id"), scenic_name=rec.get("scenic_name") or src.get("scenic_name") or src.get("attraction_name"),
                source_id=src.get("dialogue_id"), summary=summary, attraction_name=src.get("attraction_name"), intent=src.get("intent"),
                turns=len(rec.get("turns") or []), needs_review=bool((rec.get("source") or {}).get("needs_review")),
                flags=(rec.get("source") or {}).get("check_flags") or [], elapsed=(it.get("exchange") or {}).get("elapsed"),
                cot=cot.get("status"), cot_problems=cot_problems, cot_n=cot.get("problems") if isinstance(cot.get("problems"), int) else len(cot_problems),
                cot_fixed=cx.get("fixed") or cot.get("fixed") or [], cot_attempts=cx.get("attempts") or cot.get("attempts"),
                self_fix=(rec.get("source") or {}).get("self_fix"))


def img_light(it):
    """图像标注任务处理记录的一行。"""
    rec, img = it.get("record") or {}, it.get("img") or {}
    lb, q = rec.get("label") or {}, rec.get("quality") or {}
    return dict(n=it["n"], time=it["time"], kind=it["kind"], id=rec.get("label_task_id"), scenic_name=img.get("scenic_name"), poi_name=img.get("poi_name"),
                image_url=img.get("image_url"), result=lb.get("result"), result_type=lb.get("result_type"), consistent=lb.get("is_consistent"),
                needs_review=bool(q.get("needs_review")), flags=q.get("check_flags") or [], error=it.get("error"),
                elapsed=(rec.get("source") or {}).get("elapsed_s"), calls=len((it.get("exchange") or {}).get("calls") or []),
                mask_regions=(it.get("exchange") or {}).get("masks") or [])


# ---------------------------------------------------------------- 执行
class Ctx:
    """任务执行时的回调：日志、停止、进度、逐条记录、阶段；stats 是任务列表上的统计（执行过程中直接改）。"""

    def __init__(self, log=print, should_stop=lambda: False, progress=lambda d, t: None, on_item=lambda it: None, stage=lambda key: None):
        self.log, self.should_stop, self.progress, self.on_item, self.stage = log, should_stop, progress, on_item, stage
        self.stats = {}


def store_cot(res, run_id):
    """补写的思维链存库（单独开连接；补写的条数不多）。"""
    from workbench.core import db
    from workbench.repositories import cot_store
    with db.cursor() as cur:
        cot_store.save(cur, res["std"], res["status"], res["problems"], run_id)


def repair(kind, recs, cfg, run_id, workers, ctx):
    """生成时思维链调用失败的样本再补写一次。返回 {total, ok, review, failed}。"""
    st = dict(total=len(recs), ok=0, review=0, failed=0)
    if not recs:
        ctx.log("思维链都已随生成写好，没有要补写的")
        return st
    task = cot_gen.KIND_TASK[kind]
    ctx.log(f"补写思维链：生成时失败 {len(recs)} 条，并发 {workers}")
    ctx.progress(0, len(recs))

    def one(rec):
        if ctx.should_stop():
            return None
        try:
            return cot_gen.label(task, rec, cfg, run_id)
        except Exception as e:  # noqa: BLE001
            return dict(std=None, status="failed", problems=[f"{type(e).__name__}: {e}"])
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
        for n, res in enumerate(ex.map(one, recs), 1):
            ctx.progress(n, len(recs))
            if res is None:
                continue
            if res.get("std"):
                try:
                    store_cot(res, run_id)
                except Exception as e:  # noqa: BLE001
                    res = dict(res, status="failed", problems=[f"写库失败 {type(e).__name__}: {e}"])
            st[res["status"]] = st.get(res["status"], 0) + 1
            if res["status"] != "ok":
                ctx.log(f"  {cot_gen._id(task, recs[n - 1])} {'需复核' if res['status'] == 'review' else '仍失败'}：{'；'.join(res['problems'][:2])[:200]}")
    ctx.log(f"补写完成：通过 {st['ok']}，需复核 {st['review']}，仍失败 {st['failed']}")
    return st


CAP = {"rewrite": 10, "expand": 20, "guide_eval": 50, "guide_narr": 50}  # 每份资料最多几版（同原「生成训练数据」页）
WM_OF = {"rewrite": "cs_rewrite", "expand": "cs_expand", "guide_eval": "guide_eval", "guide_narr": "guide_narr"}
MAX_PASSES = 6


def units_of(mode, pv):
    """预估结果里「一版有多少个生成单元」：改写 = 能对到景区的原始对话通数；扩展 = 有资料的（景区, 主题）；讲解 = 知识单元。"""
    return int((pv.get("usable") if mode == "rewrite" else pv.get("pairs") if mode == "expand" else pv.get("units")) or 0)


def auto_plan(mode, units, done, need, prev=None):
    """按目标条数配置数量：返回 {limit, variants}（改写的 limit 是取几通、目标 = 通数 × 版数，其他是本次目标几条）；没得可加返回 None。
    版数 = (已生成 + 还要的) / 每版单元数 向上取整（不超过上限）；生成按「先各出第 1 版、再第 2 版」排，所以版数给够、
    条数到了就停，不会一份资料出很多版。生成时不合格 / 跳过的会自动用后面的资料补（refill），所以只有「一条都没出」
    （这些版数内的资料都用完了）才往大放：prev 是上一轮的配置，版数 +1。"""
    cap = CAP[mode]
    if units <= 0:
        return None
    want = done + need
    v = min(cap, max(1, math.ceil(want / units)))
    if prev:
        if prev["variants"] >= cap:
            return None
        v = max(v, prev["variants"] + 1)
    return dict(limit=max(1, math.ceil(need / v)) if mode == "rewrite" else need, variants=v)


def wm_done(mode):
    from workbench.repositories import watermark
    x = watermark.summary().get(WM_OF[mode]) or {}
    return int(x.get("done") or 0) + int(x.get("skipped") or 0)


# ---------------------------------------------------------------- 任务的条数：一律从标注表里数
# 边标边审、边删：任务「已标注」= 标注表里现在还在的、本任务（stats.run_id 里的批次）产出的条数；「待标注」= 目标 - 已标注。
# 跑的时候也按这个数决定还要不要接着标（删了就补，补满就停），不靠内存里的计数。
def run_list(stats):
    return [x for x in str((stats or {}).get("run_id") or "").split(",") if x]


def target_of(ds, action, params):
    """目标条数：IMG / SEN 是「本次最多」，生成是「生成条数」；补写任务、不限条数的没有目标（None）。"""
    p = params or {}
    if action == "fill":
        return None
    n = int((p.get("count") if action == "generate" else p.get("limit")) or 0)
    return n or None


def _in(vals):
    return ",".join(["%s"] * len(vals))


def _img_counts(cur, runs):
    from workbench.core import db
    from workbench.repositories import watermark
    from workbench.services.labeling import img_label
    t = img_label._t(img_label.TASK_TABLE)
    cur.execute(f"""SELECT w.run_id, COUNT(*) labeled, SUM(t.needs_review = 1) review, SUM(t.label_result_type = 'match') `match`,
                    SUM(t.label_result_type = 'unsure') unsure, SUM(t.label_result_type = 'mismatch') mismatch, SUM(t.label_result_type = 'invalid') invalid,
                    SUM(t.is_consistent = 1) consistent, SUM(t.is_consistent = 0) inconsistent
                    FROM {watermark.TABLE} w JOIN {t} t ON t.label_task_id = {db.same_as(cur, 'w.gen_key', t, 'label_task_id')}
                    WHERE w.dataset = 'img_label' AND w.run_id IN ({_in(runs)}) GROUP BY w.run_id""", runs)
    return cur.fetchall()


def _sen_counts(cur, runs, detail):
    from workbench.repositories import cot_store
    extra = (""", SUM(JSON_UNQUOTE(JSON_EXTRACT(std_json, '$.output.sentiment')) = '正面') s_正面,
                SUM(JSON_UNQUOTE(JSON_EXTRACT(std_json, '$.output.sentiment')) = '中性') s_中性,
                SUM(JSON_UNQUOTE(JSON_EXTRACT(std_json, '$.output.sentiment')) = '负面') s_负面,
                SUM(COALESCE(JSON_UNQUOTE(JSON_EXTRACT(std_json, '$.output.discard')), '正常标注') NOT IN ('正常标注', 'null')
                    AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(std_json, '$.output.sentiment')), 'null') = 'null') s_剔除""" if detail else "")
    cur.execute(f"""SELECT run_id, COUNT(*) labeled, SUM(status = 'ok') ok, SUM(status = 'review') review{extra}
                    FROM {cot_store.TABLE} WHERE dataset = %s AND run_id IN ({_in(runs)}) GROUP BY run_id""", [COT_DATASET["sen"], *runs])
    return cur.fetchall()


def _gen_counts(cur, ds, runs):
    from workbench.core import db
    from workbench.repositories import cot_store, watermark
    from workbench.services.synth import cs_synth, guide_synth
    if ds == "cs":
        st = db.ident(cs_synth.SESSION_TABLE)
        if not db.table_exists(cur, st):
            return []
        exists = f"EXISTS (SELECT 1 FROM {st} s WHERE s.session_id = {db.same_as(cur, 'w.record_id', st, 'session_id')})"
    else:
        task = "eval" if ds == "ge" else "narr"
        cur.execute(guide_synth.ddl(task))
        gt, gk = guide_synth.table(task), 'eval_task_id' if task == 'eval' else 'request_id'
        exists = f"EXISTS (SELECT 1 FROM {gt} s WHERE s.{gk} = {db.same_as(cur, 'w.record_id', gt, gk)})"
    sets = WM_DATASET[ds]
    cur.execute(f"""SELECT w.run_id, COUNT(*) labeled, SUM(w.needs_review = 1) review, SUM(c.status = 'ok') cot_ok, SUM(c.status = 'review') cot_review,
                    SUM(c.record_id IS NULL) no_cot
                    FROM {watermark.TABLE} w LEFT JOIN {cot_store.TABLE} c ON c.dataset = %s AND c.record_id = {db.same_as(cur, 'w.record_id', cot_store.TABLE, 'record_id')}
                    WHERE w.dataset IN ({_in(sets)}) AND w.status = 'done' AND w.record_id IS NOT NULL AND w.run_id IN ({_in(runs)}) AND {exists}
                    GROUP BY w.run_id""", [COT_DATASET[ds], *sets, *runs])
    return cur.fetchall()


def task_counts(tasks, detail=False):
    """一批任务的条数（从标注表数）：{任务 id: {labeled, target, pending, review, …}}。补写任务、没跑过的不算。
    IMG：标注表 ⨝ 水印（按批次）；SEN：思维链表（按批次；detail 时再分正面 / 中性 / 负面 / 剔除）；生成：水印里本任务产出、样本表里还在的。"""
    from workbench.core import db
    want = {}
    for t in tasks or []:
        if t.get("action") in ("fill", "fix") or t.get("dataset") not in DATASETS:
            continue
        want[t["id"]] = (t["dataset"], run_list(t.get("stats")), target_of(t["dataset"], t.get("action"), t.get("params")))
    by_ds = {}
    for ds, runs, _ in want.values():
        by_ds.setdefault(ds, set()).update(runs)
    per_run = {}
    if any(by_ds.values()):
        with db.cursor() as cur:
            for ds, runs in by_ds.items():
                runs = sorted(runs)
                if not runs:
                    continue
                rows = (_img_counts(cur, runs) if ds == "img" else _sen_counts(cur, runs, detail) if ds == "sen" else _gen_counts(cur, ds, runs))
                for r in rows:
                    per_run[(ds, r["run_id"])] = {k: int(v or 0) for k, v in r.items() if k != "run_id"}
    out = {}
    for tid, (ds, runs, target) in want.items():
        c = {"labeled": 0}
        for r in runs:
            for k, v in (per_run.get((ds, r)) or {}).items():
                c[k] = c.get(k, 0) + v
        c["target"] = target
        c["pending"] = max(0, target - c["labeled"]) if target else None
        out[tid] = c
    return out


# ---------------------------------------------------------------- 老结果归到任务名下
# 任务从「标注结果多选删除」那一版才开始记自己的批次（stats.run_id）。之前跑出来的结果（以及更早、水印是 backfill / 没有水印的 IMG 结果）
# 不在任何任务的批次里，按批次数就数不到，任务会以为还没标够、重新补标。这里按时间把它们归到任务名下：
# 一个批次（或一条没批次的结果）开始的时间之前最近建的那个同数据集任务；比所有任务都早的归到最早的那个任务（它是接着这些结果建的）。
def _ts(v):
    return str(v or "")[:19]


def _wm_sets(ds, params):
    if ds == "cs":
        return ["cs_expand" if (params or {}).get("mode") == "expand" else "cs_rewrite"]
    return WM_DATASET.get(ds, [])


def _unclaimed(cur, ds, claimed, sets):
    """没归到任何任务的结果：[(批次, 开始时间, 条数, 没批次的结果键列表 或 None)]"""
    from workbench.core import db
    from workbench.repositories import cot_store, watermark
    from workbench.services.labeling import img_label
    skip = sorted(claimed) or ["-"]
    out = []
    if ds == "img":
        t = img_label._t(img_label.TASK_TABLE)
        if not db.table_exists(cur, t):
            return out
        cur.execute(f"""SELECT w.run_id, MIN(t.labeled_at) start, COUNT(*) n FROM {t} t
                        JOIN {watermark.TABLE} w ON w.dataset = 'img_label' AND t.label_task_id = {db.same_as(cur, 'w.gen_key', t, 'label_task_id')}
                        WHERE w.run_id IS NOT NULL AND w.run_id NOT IN ('backfill', {_in(skip)}) GROUP BY w.run_id""", skip)
        out += [(r["run_id"], _ts(r["start"]), int(r["n"]), None) for r in cur.fetchall()]
        cur.execute(f"""SELECT t.label_task_id k, t.labeled_at start FROM {t} t
                        LEFT JOIN {watermark.TABLE} w ON w.dataset = 'img_label' AND t.label_task_id = {db.same_as(cur, 'w.gen_key', t, 'label_task_id')}
                        WHERE w.gen_key IS NULL OR w.run_id IS NULL OR w.run_id = 'backfill'""")
        out += [(None, _ts(r["start"]), 1, r["k"]) for r in cur.fetchall()]
    elif ds == "sen":
        cur.execute(f"""SELECT run_id, MIN(created_at) start, COUNT(*) n FROM {cot_store.TABLE}
                        WHERE dataset = %s AND run_id IS NOT NULL AND run_id NOT IN ({_in(skip)}) GROUP BY run_id""", [COT_DATASET["sen"], *skip])
        out += [(r["run_id"], _ts(r["start"]), int(r["n"]), None) for r in cur.fetchall()]
        cur.execute(f"SELECT record_id k, created_at start FROM {cot_store.TABLE} WHERE dataset = %s AND run_id IS NULL", [COT_DATASET["sen"]])
        out += [(None, _ts(r["start"]), 1, r["k"]) for r in cur.fetchall()]
    else:  # 生成：水印里有批次的（backfill 是用水印之前的老数据，时间不准，不归）
        cur.execute(f"""SELECT dataset, run_id, MIN(created_at) start, COUNT(*) n FROM {watermark.TABLE}
                        WHERE dataset IN ({_in(sets)}) AND status = 'done' AND record_id IS NOT NULL AND run_id IS NOT NULL
                        AND run_id NOT IN ('backfill', {_in(skip)}) GROUP BY dataset, run_id""", [*sets, *skip])
        out += [(r["run_id"], _ts(r["start"]), int(r["n"]), r["dataset"]) for r in cur.fetchall()]
    return out


def adopt_runs(ds, tasks, add, log=None):
    """把没归到任何任务的老结果按时间归到 ds 的任务名下。tasks：这个数据集的全部任务记录；add(任务 id, 批次)：把批次记到任务上
    （在跑的任务要记到内存里）。没批次的老结果（IMG 水印 backfill / 没水印，SEN 思维链没 run_id）补一个批次 adopt<任务id> 写回水印 / 思维链表。
    返回 {任务 id: 归进来的条数}。"""
    from workbench.core import db
    from workbench.repositories import cot_store, watermark
    owners = sorted((t for t in tasks if t.get("dataset") == ds and target_of(ds, t.get("action"), t.get("params"))),
                    key=lambda t: (_ts(t.get("created_at")), t["id"]))
    if not owners:
        return {}
    claimed = {r for t in tasks for r in run_list(t.get("stats"))}
    got = {}
    with db.cursor() as cur:
        if ds in ("cs", "ge", "nar"):
            sets = sorted({x for t in owners for x in _wm_sets(ds, t.get("params"))})
        else:
            sets = []
        loose = {}
        for rid, start, n, extra in _unclaimed(cur, ds, claimed, sets):
            cands = [t for t in owners if ds not in ("cs", "ge", "nar") or extra in _wm_sets(ds, t.get("params"))]
            if not cands:
                continue
            before = [t for t in cands if _ts(t.get("created_at")) <= start]
            owner = before[-1] if before else cands[0]
            if rid:
                add(owner["id"], rid)
            else:
                loose.setdefault(owner["id"], []).append(extra)
            got[owner["id"]] = got.get(owner["id"], 0) + n
        for tid, keys in loose.items():
            rid = f"adopt{tid}"
            for i in range(0, len(keys), 1000):
                chunk = keys[i:i + 1000]
                if ds == "img":
                    cur.executemany(f"""INSERT INTO {watermark.TABLE} (dataset, gen_key, status, record_id, run_id, note) VALUES ('img_label', %s, 'done', %s, %s, %s)
                                        ON DUPLICATE KEY UPDATE run_id = IF(run_id IS NULL OR run_id = 'backfill', VALUES(run_id), run_id), note = VALUES(note)""",
                                    [(k, k, rid, f"归到标注任务 #{tid}") for k in chunk])
                else:
                    cur.execute(f"UPDATE {cot_store.TABLE} SET run_id = %s WHERE dataset = %s AND run_id IS NULL AND record_id IN ({_in(chunk)})",
                                [rid, COT_DATASET["sen"], *chunk])
            add(tid, rid)
    if got and log:
        for tid, n in got.items():
            log(tid, n)
    return got


def table_counter(ds, stats):
    """跑的时候用：返回一个函数，调用时数一下本任务现在在标注表里有几条（批次跟着 stats.run_id 走，续跑新加的批次也算）。"""
    def count():
        return task_counts([dict(id=0, dataset=ds, action="label", stats=stats)]).get(0, {}).get("labeled", 0)
    return count


def add_run_id(stats, rid):
    """任务的批次（逗号分隔）：标注结果按它筛；删结果时按它判断是不是这个任务的、要不要补标。续跑时接着加。"""
    have = [x for x in str(stats.get("run_id") or "").split(",") if x]
    if rid and rid not in have:
        stats["run_id"] = ",".join(have + [rid])


def _generate(ds, p, cfg, ctx):
    mode = gen_mode(ds, p)
    base = gen_args(dict(p, mode=mode))
    target = base.count
    kind = DATASETS[ds]["cot"]
    mod = gen_module(mode)
    failed = []
    got = [int(ctx.stats.get("ok") or 0), 0]  # 本任务累计成功条数（「继续」时含之前跑的）、本轮成功条数
    run_ids = [x for x in str(ctx.stats.get("run_id") or "").split(",") if x]

    in_table = table_counter(ds, ctx.stats)
    memo = [0.0, 0]

    def kept():  # 样本表里现在还在的本任务产出（标注结果里删了就少了，接着生成补满）；1 秒内复用，不每次都查库
        now = time.time()
        if now - memo[0] > 1:
            memo[0], memo[1] = now, in_table()
        return memo[1]

    def reached():
        return kept() >= target

    def on_item(it):
        rec = it.get("record")
        if it.get("kind") == "cancelled":
            return
        if rec:
            src = rec.get("source") or {}
            rid = (src.get("watermark") or {}).get("run_id")
            if rid and rid not in run_ids:
                run_ids.append(rid)
                add_run_id(ctx.stats, rid)
            if (src.get("cot") or {}).get("status") == "failed":
                failed.append(rec)
        if it.get("kind") == "ok":
            got[0] += 1
            got[1] += 1
            memo[0] = 0  # 新写了一条：下次重新数
        count_item(ds, ctx.stats, it)
        ctx.on_item(it)
        ctx.progress(max(0, min(kept(), target)), target)
    ctx.stage("gen")
    ctx.progress(0, target)
    pv = mod.preview(SimpleNamespace(**dict(vars(base), variants=1, limit=0)), lambda *_: None)
    units, done = units_of(mode, pv), wm_done(mode)
    name = DATASETS[ds]["name"] + (" · " + CS_MODES[mode] if mode in CS_MODES else "")
    ctx.log(f"① 生成训练数据 + 思维链（{name}）：目标 {target} 条{f'（之前已生成 {kept()} 条）' if kept() else ''}；模型 {cfg.get('ai_model')}，联网{'开' if cfg.get('ai_web_search') else '关'}，并发 {base.workers}")
    plan = auto_plan(mode, units, done, max(1, target - kept()))
    ctx.stats["plan"] = dict(units=units, done_before=done, passes=list((ctx.stats.get("plan") or {}).get("passes") or []))
    if not plan:
        ctx.log("按当前范围没有可用的资料（0 个生成单元），换个范围再试")
    for k in range(MAX_PASSES):
        if not plan or reached() or ctx.should_stop():
            break
        need = target - kept()
        plan["limit"] = max(1, math.ceil(need / plan["variants"])) if mode == "rewrite" else need
        ctx.stats["plan"]["passes"].append(dict(plan))
        unit = "通" if mode == "rewrite" else "条"
        ctx.log(f"自动配置（第 {k + 1} 轮）：每版 {units} 个生成单元，已生成 {done}，还差 {need} 条 → "
                + (f"取 {plan['limit']} 通 × 每通 {plan['variants']} 版" if mode == "rewrite" else f"每份资料最多 {plan['variants']} 版，本轮目标 {plan['limit']} {unit}")
                + "；不合格的自动换别的资料补，到条数就停")
        got[1] = 0
        a = SimpleNamespace(**dict(vars(base), **plan))
        mod.run(a, cfg, log=ctx.log, should_stop=lambda: ctx.should_stop() or reached(), progress=lambda d, t: None, on_item=on_item)
        if reached() or ctx.should_stop():
            break
        plan = auto_plan(mode, units, done, target - kept(), prev=plan) if got[1] == 0 else plan  # 一条没出：资料用完了就放大范围；出了但不够（有失败）：同样配置再来一轮，失败的会重试
        if not plan:
            ctx.log(f"可生成的已经用完（每份资料已到 {CAP[mode]} 版上限，或范围内没有更多资料），共生成 {kept()} 条")
    ctx.stats["count"] = kept()
    if kept() < target and not ctx.should_stop() and plan:
        ctx.log(f"跑了 {MAX_PASSES} 轮仍差 {target - kept()} 条（多是调用失败 / 不合格），看日志里的失败原因")
    run_id = run_ids[-1] if run_ids else ""
    if ctx.should_stop():
        ctx.stats["cancelled"] = 1
        ctx.log(f"已停止（生成 {kept()} / {target} 条）：生成时思维链失败的 {len(failed)} 条没有补写；「继续」会接着生成到目标条数")
        return ctx.stats
    ctx.log(f"生成完成：样本表里本任务 {kept()} / {target} 条")
    ctx.stage("repair")
    ctx.log("② 补写失败的思维链")
    rep = repair(kind, failed, cfg, run_id or "repair", base.workers, ctx)
    ctx.stats["repair"] = rep
    ctx.stats["cot_failed"] = max(0, ctx.stats.get("cot_failed", 0) - rep["ok"] - rep["review"])
    ctx.stats["cot_ok"] = ctx.stats.get("cot_ok", 0) + rep["ok"]
    ctx.stats["cot_review"] = ctx.stats.get("cot_review", 0) + rep["review"]
    return ctx.stats


def _fill(ds, p, cfg, ctx):
    a = fill_args(p)
    kind = DATASETS[ds]["cot"]
    ctx.stage("fill")
    f = {"method": {"rewrite": "llm_rewrite", "expand": "llm_expand"}[a.method]} if ds == "cs" and a.method else {}
    st = cot_gen.backfill(kind, cfg, limit=a.limit, workers=a.workers, filters=f, log=ctx.log, should_stop=ctx.should_stop,
                          recheck=a.recheck, progress=ctx.progress)
    ctx.stats.update({k: v for k, v in st.items() if isinstance(v, (int, float))})
    return ctx.stats


def _fix(ds, p, cfg, ctx):
    from workbench.services.labeling import review_fix
    a = fix_args(p)

    def on_item(it):
        count_item(ds, ctx.stats, it)
        ctx.on_item(it)
    st = review_fix.run(ds, cfg, limit=a.limit, workers=a.workers, log=ctx.log, should_stop=ctx.should_stop, progress=ctx.progress,
                        on_item=on_item, stage=ctx.stage)
    add_run_id(ctx.stats, st.pop("run_id", ""))
    for k, v in st.items():
        if isinstance(v, (int, float)) and k not in ("ok", "review"):
            ctx.stats[k] = v
    return ctx.stats


def _img(p, cfg, ctx):
    from workbench.services.labeling import img_label
    a = img_args(p)

    def on_item(it):
        count_item("img", ctx.stats, it)
        ctx.on_item(it)
    ctx.stage("label")
    ctx.log(f"AI 标注 · 景点图像识别：模型 {cfg['ai_model']}（需支持图片输入；非流式，不联网），并发 {a.workers}")
    from workbench.repositories import watermark
    run_id = watermark.new_run_id()
    add_run_id(ctx.stats, run_id)
    lim = int(a.limit or 0)
    if lim:  # 有目标条数：按标注表里本任务现有的条数标到目标（删了就补）
        cnt = table_counter("img", ctx.stats)
        have = cnt()
        ctx.log(f"目标 {lim} 条，标注表里本任务已有 {have} 条，待标注 {max(0, lim - have)} 条")
        img_label.run(a, cfg, log=ctx.log, should_stop=ctx.should_stop, on_item=on_item, run_id=run_id, count=cnt,
                      progress=lambda d, t: ctx.progress(min(cnt(), lim), lim))
    else:
        img_label.run(a, cfg, log=ctx.log, should_stop=ctx.should_stop, progress=ctx.progress, on_item=on_item, run_id=run_id)
    return ctx.stats


def _sen(p, cfg, ctx):
    from workbench.services.labeling import sen_label
    a = sen_label.args(p)

    def on_item(it):
        count_item("sen", ctx.stats, it)
        ctx.on_item(it)
    ctx.stage("sen")
    ctx.log(f"AI 标注 · 评价情感：模型 {cfg['ai_model']}（评论带图时送图，需支持图片输入），重写 {a.retry} 次")
    run_id = f"lt{int(time.time())}"
    add_run_id(ctx.stats, run_id)
    kw = {}
    if int(a.limit or 0):  # 有目标条数：按标注表（思维链表）里本任务现有的条数标到目标（删了就补）
        cnt = table_counter("sen", ctx.stats)
        have = cnt()
        ctx.log(f"目标 {a.limit} 条，标注表里本任务已有 {have} 条，待标注 {max(0, int(a.limit) - have)} 条")
        kw = dict(labeled=cnt, progress=lambda d, t: ctx.progress(min(cnt(), int(a.limit)), int(a.limit)))
    from workbench.repositories import cot_store

    def done_ids(uks):  # 本任务所有批次已经标过的（续跑、服务重启后跳过，不重复调模型）
        runs = [x for x in str(ctx.stats.get("run_id") or "").split(",") if x]
        return cot_store.ids_in_runs(COT_DATASET["sen"], uks, runs)
    st = sen_label.run(a, cfg, run_id=run_id, log=ctx.log, should_stop=ctx.should_stop, on_item=on_item, done_ids=done_ids,
                       **({"progress": ctx.progress} | kw))
    ctx.stats.update({k: v for k, v in st.items() if k not in ctx.stats or k in ("total", "written")})
    return ctx.stats


_KB_FILLED = []


def _fill_kb_version(log):
    """GE / NAR 跑之前补一次旧样本的 kb_version（RedAttractionQA 来源的没有版本日期，思维链结构校验过不了）。每个进程只补一次。"""
    if _KB_FILLED:
        return
    try:
        from workbench.services.synth import guide_synth
        guide_synth.fill_kb_version(log)
        _KB_FILLED.append(1)
    except Exception as e:  # noqa: BLE001  补不了不挡任务：这些样本的思维链照旧标需复核
        log(f"补 kb_version 失败（不影响本次任务）：{type(e).__name__}: {e}")


def execute(ds, action, p, cfg, ctx):
    """跑一个任务（在工作线程里）。返回统计。"""
    if ds == "img":
        return _img(p, cfg, ctx)
    if ds == "sen":
        return _sen(p, cfg, ctx)
    if DATASETS[ds]["kind"] != "gen":
        raise RuntimeError(DATASETS[ds].get("reason") or "还没接入")
    if ds in ("ge", "nar"):
        _fill_kb_version(ctx.log)
    if action == "fix":
        return _fix(ds, p, cfg, ctx)
    return _fill(ds, p, cfg, ctx) if action == "fill" else _generate(ds, p, cfg, ctx)


# ---------------------------------------------------------------- 标注结果（CS / GE / NAR：思维链表）
def result_summary(ds, std):
    """思维链一条的摘要（结果列表上显示）。"""
    out = (std or {}).get("output") or {}
    if ds == "cs":
        its = out.get("intents") or []
        return "；".join(f"{x.get('category') or ''}/{x.get('subcategory') or ''}" + ("" if x.get("answer") else "（回复置空）") for x in its[:3]) or "无业务意图"
    if ds == "ge":
        if out.get("refused"):
            return "拒答"
        fa = (out.get("fact_accuracy") or {}).get("value")
        return f"评分 {out.get('score') if out.get('score') is not None else '—'} · 事实{fa or '—'} · 合规{(out.get('compliance') or {}).get('value') or '—'}"
    if ds == "nar":
        return f"{out.get('style') or '—'} · {len(out.get('text') or '')} 字"
    if ds == "sen":
        if out.get("discard") not in (None, "正常标注"):
            return f"剔除：{out['discard']}"
        fbs = out.get("feedbacks") or []
        return f"{out.get('sentiment') or '—'} · " + ("；".join(f"{f.get('dim2')}{'/' + f['dim3'] if f.get('dim3') else ''} {f.get('polarity')}" for f in fbs[:3]) or "无评价点")
    return ""


def result_light(ds, r):
    std = r.pop("std", None) or {}
    steps = ((std.get("reasoning") or {}).get("steps")) or []
    extra = {}
    if ds == "sen":  # 列表上直接看出是哪条评论：正文开头 + 景区 · 渠道；情感单独给（页面上着色），维度另起
        raw, out = std.get("raw") or {}, std.get("output") or {}
        from workbench.services.labeling import sen_codes
        disc = out.get("discard") not in (None, "正常标注")
        removed = disc and out.get("sentiment") is None  # 写回「无效」的（新口径只有广告/竞品引流；旧口径剔除的也是 null）
        fbs = out.get("feedbacks") or []
        extra = dict(text=re.sub(r"\s+", " ", raw.get("content") or "")[:120],
                     where=" · ".join(x for x in (raw.get("scenic_name"), sen_codes.channel_text(raw.get("channel"))) if x),
                     lead="剔除" if removed else (out.get("sentiment") or "—"), discard=out.get("discard") if disc else None,
                     dims=out["discard"] if disc else ("；".join(f"{f.get('dim2')}{'/' + f['dim3'] if f.get('dim3') else ''} {f.get('polarity')}" for f in fbs[:4])
                                                      + (f" 等 {len(fbs)} 条" if len(fbs) > 4 else "") or "无评价点"))
    return dict(r, summary=result_summary(ds, std), perception=len(std.get("perception") or []), steps=len(steps),
                conclusion=((std.get("reasoning") or {}).get("summary") or "")[:200], **extra)


def clean_sets(ds, methods=None):
    m = CLEAN_SETS.get(ds) or {}
    if ds == "cs" and methods:
        return [m[x] for x in methods if x in m]
    return list(m.values())
