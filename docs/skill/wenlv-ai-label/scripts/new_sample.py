"""按数据集生成空白标注样本（ai-label/2.0 骨架）：raw 原样放入，媒体索引、5 步阶段、output 字段、meta 自动填好，其余留空给标注员写。

    python scripts/new_sample.py CS --raw 会话.json -o CS_样本.json
    python scripts/new_sample.py IMG --raw 图片行.json --prelabel 候选.json --annotator A01 -o IMG_样本.json
    python scripts/new_sample.py SEN --raw 评论.jsonl -o SEN_待标.jsonl      # 一个文件多条原始记录：一条出一个骨架
    python scripts/new_sample.py REC --raw 推荐请求.jsonl --tickets 票种.csv -o REC_待标.jsonl   # 挂上携程票种（ods_prd_scenic_tickets_d_f 导出）

REC：第 ② 步按候选（可售列表 + 携程票种）逐项生成，程序能定的一票否决直接写好（本次已购「重复消费」、同行已含的入园票「已含权益」、
售罄、同行没有的那类人的入园票「客群不符」），标注员只判 verdict 为空的项；预填项不要改（validate.py --fix 会按程序判定恢复）。
raw 文件就是交付数据 / 客户语料的原始记录（字段名、层级不改）；.jsonl 一行一条，.json 单条或数组。
PRI 例外：客户导出里和字段手册（对接版）不同名的字段自动换成手册名（channel_price → supply.channel_prices，
pricing_rules.prev_change_date → pricing_rules.last_adjust_time），取值不改，换了什么写进 meta.notes。
REC 给了 --tickets（票种表导出的 .csv / .json / .jsonl）时，按景区 ID 给每条请求找携程票种，放在样本的 knowledge.scenic_tickets
（raw 是原始流水，原样不动）；景区 ID 在票种表里找不到的不放（可能不是同一个景区）。
骨架本身校验不过（感知、推理、结果都是空的），写完再跑 scripts/validate.py。
"""
import argparse
import copy
import csv
import functools
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 从任何目录运行都能找到 _common / ailabel

from _common import SKILL, TASKS, read_samples, standard, write_samples
from ailabel import cot  # noqa: E402

_EXAMPLES = {}


def example(task):
    if task not in _EXAMPLES:
        _EXAMPLES[task] = json.loads((SKILL / "examples" / f"{task}.json").read_text(encoding="utf-8"))
    return _EXAMPLES[task]


def blank(v):
    """样例的值 → 空白：字符串 ""、数字 / 布尔 null、对象逐个字段置空、对象数组留 1 个空白元素示范结构。"""
    if isinstance(v, dict):
        return {k: blank(x) for k, x in v.items()}
    if isinstance(v, list):
        return [blank(v[0])] if v and isinstance(v[0], dict) else []
    return "" if isinstance(v, str) else None


def merge(a, b):
    """两个空白模板合并：对象取字段并集（保持先后顺序），其余取第一个。"""
    if isinstance(a, dict) and isinstance(b, dict):
        out = dict(a)
        for k, v in b.items():
            out[k] = merge(a[k], v) if k in a else v
        return out
    if isinstance(a, list) and isinstance(b, list) and a and b:
        return [merge(a[0], b[0])]
    return a if a not in ([], None) else b


def media_of(task, raw):
    """按数据集从 raw 里找出媒体，生成 media 索引（路径指向 raw，不搬运数据）。"""
    out = []
    if task == "IMG":
        m = dict(id="img1", type="image", role="待识别图片（游客点评图）", url_path="image_url", text_path=None)
        if raw.get("width") and raw.get("height"):
            m.update(width=raw["width"], height=raw["height"])
        out.append(m)
    elif task == "CS":
        n = {"image": 0, "voice": 0, "card": 0}
        for i, t in enumerate(raw.get("turns") or []):
            mt = t.get("msg_type")
            if mt not in n:
                continue
            n[mt] += 1
            who = "游客" if t.get("role") == "user" else "客服"
            if mt == "image":
                out.append(dict(id=f"img{n[mt]}", type="image", role=f"第 {t.get('turn')} 轮{who}发送的图片", url_path=f"turns[{i}].text", text_path=None))
            elif mt == "voice":
                out.append(dict(id=f"aud{n[mt]}", type="audio", role=f"第 {t.get('turn')} 轮{who}语音（识别文字）", url_path=None, text_path=f"turns[{i}].text"))
            else:
                out.append(dict(id=f"card{n[mt]}", type="card", role=f"第 {t.get('turn')} 轮{who}发送的卡片", url_path=None, text_path=f"turns[{i}].text"))
    elif task == "GE":
        clip = raw.get("guide_clip") or {}
        m = dict(id="aud1", type="audio", role="讲解录音（ASR 转写）", url_path="guide_clip.media_url", text_path="guide_clip.asr_text")
        if clip.get("duration_sec") is not None:
            m["duration_sec"] = clip["duration_sec"]
        out.append(m)
    elif task == "SEN":
        for i, _ in enumerate(raw.get("image_list") or []):  # 视频只留在 raw，不进媒体
            out.append(dict(id=f"img{i + 1}", type="image", role=f"评论配图第 {i + 1} 张", url_path=f"image_list[{i}]", text_path=None))
    return out  # NAR / REC / PRI：纯文本 / 结构化，没有媒体


def skeleton(task, raw, sample_id=None, prelabel=None, annotator=None, origin="真实", tickets=None):
    exs = example(task)
    ex = exs[0]
    if task == "SEN":  # 评论表导出的一行也能直接用：只留评论本身 20 个字段（其余列丢掉），JSON 文本列解析；文本已有的 AI 标注列没值为 []
        uk = standard.sen_row_uk(raw)  # 主键取导出行里的 comment_uk；没有就按生成列算（NULL 不参与拼接，所以要在规整前算）
        raw = standard.sen_raw(raw)
    notes = []
    if task == "PRI":  # 客户导出的字段名换成字段手册（对接版）名：channel_price → supply.channel_prices，prev_change_date → last_adjust_time；必填缺的补 null
        raw, notes = standard.pri_raw(raw)
    rid = uk if task == "SEN" else standard.record_id_of(task, raw)  # SEN 的 raw 不带 comment_uk
    if rid is None:
        raise SystemExit(f"raw 里没有主键 {standard.RAW_ID[task]}：确认数据集选对了（{task} {standard.TASK_NAME[task]}）")
    if sample_id:
        sid = sample_id
    elif task == "SEN" and raw.get("channel") and raw.get("comment_id"):  # 主键 comment_uk 是 md5，样本 ID 用渠道 + 评论 ID
        sid = f"senl_{raw['channel']}_{raw['comment_id']}_v1"
    elif task == "IMG" and str(rid).startswith("img_"):  # 图片 record_id = img_<景区>_<图片>，样本 ID 和工作台的 label_task_id 一致
        sid = f"imgl_{str(rid)[4:]}_v1"
    else:
        sid = f"{standard.DATASET[task].split('_')[0]}l_{rid}_v1"
    media = media_of(task, raw)
    if task == "IMG" and prelabel is None:
        prelabel = {"candidates": [dict(blank(ex["prelabel"]["candidates"][0]), no=n) for n in "ABC"]}
    steps = []
    for s, hint in zip(ex["reasoning"]["steps"], standard.STAGE_HINT[task]):
        st = {"no": s["no"], "stage": s["stage"], "title": s["title"] if task == "REC" else hint, "content": "", "evidence": []}
        if "items" in s:
            st["items"] = []
        if "calc" in s:
            st["calc"] = blank(s["calc"])
        steps.append(st)
    meta = {"dataset": standard.DATASET[task], "model": "人工标注", "prompt_version": "manual", "labeled_at": "",
            "watermark": {"dataset": standard.DATASET[task], "key": sid, "run_id": ""}, "source_record_id": str(rid), "origin": origin}
    if notes:
        meta["notes"] = "；".join(notes)
    if task == "REC":  # 协议 1.2.2：同行人数存疑的预先上报；同行已含的同园入园票提示按「已含权益」排除
        inp = cot.clean_rec_input(raw if tickets is None else dict(raw, scenic_tickets=tickets))
        _, probs = cot.rec_companion(inp)
        if probs:
            meta["data_flags"] = [{"code": "数据矛盾", "target_id": None, "note": "同行人数存疑：" + x} for x in probs]
        items, fixed = cot.rec_prefill(inp)  # 程序能定的一票否决（重复消费、已含权益、售罄、同行没有的那类人的入园票）预填好，其余留空
        steps[1]["items"] = items
        left = [x["target_id"] for x in items if not x["verdict"]]
        print(f"{sid}：第 ② 步 {len(items)} 个候选，程序已判 {len(fixed)} 个（不推），待判 {len(left)} 个：{'、'.join(left) or '无'}", file=sys.stderr)
    if annotator:
        meta.update(annotator_id=annotator, review_status="submitted")
    std = {"schema": standard.SCHEMA_VERSION, "sample_id": sid, "task": task, "task_name": standard.TASK_NAME[task], "modalities": [],
           "raw": copy.deepcopy(raw), **({"knowledge": {"scenic_tickets": tickets}} if tickets is not None else {}), "raw_hidden": list({"IMG": standard.IMG_HIDDEN, "SEN": standard.SEN_HIDDEN}.get(task, [])),
           "prelabel": prelabel if task == "IMG" else None, "media": media,
           "perception": [{"id": f"p{i}", "media": m["id"], "aspect": "", "desc": "", "region": {"whole": True}, "clarity": "清晰"}
                          for i, m in enumerate(media, 1)],
           "reasoning": {"steps": steps, "summary": ""},
           "output": functools.reduce(merge, [blank(x["output"]) for x in exs]),  # 同数据集所有样例的字段并集（如 PRI 停标的 missing）
           "quality": {"needs_review": True, "checks": [], "flags": ["未质检"]}, "meta": meta}
    std["modalities"] = standard.modalities_of(std)
    return std


def rec_flag_duplicates(skels):
    """REC 整批：同一游客、同一天、同一张核销票出现多个 request_id 的，每条都在 meta.data_flags 上报「其他：疑似重复请求」（原地改，返回上报条数）。"""
    groups = {}
    for x in skels:
        r = x["raw"]
        key = ((r.get("user_profile") or {}).get("visitor_id"), (r.get("trigger_product") or {}).get("ticket_id"), str(r.get("request_time") or "")[:10])
        if all(key):
            groups.setdefault(key, []).append(x)
    n = 0
    for xs in groups.values():
        if len(xs) < 2:
            continue
        for x in xs:
            others = "、".join(y["sample_id"] for y in xs if y is not x)
            x["meta"].setdefault("data_flags", []).append({"code": "其他", "target_id": None, "note": f"与 {others} 是同一游客、同一天、同一张核销票，request_id 不同，疑似重复请求（也可能是两笔订单，待数仓核对）"})
            n += 1
    return n


def read_tickets(path):
    """票种表导出：.csv 按表头读（UTF-8 可带 BOM；Excel 另存的 GBK 也认）；.json / .jsonl 同 read_samples。"""
    if str(path).lower().endswith(".csv"):
        csv.field_size_limit(2 ** 31 - 1)  # 票种说明可能很长
        for enc in ("utf-8-sig", "gb18030"):
            try:
                with open(path, encoding=enc, newline="") as f:
                    return [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]
            except UnicodeDecodeError:
                continue
        raise SystemExit(f"{path} 不是 UTF-8 / GBK 编码的 CSV")
    return read_samples(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成空白标注样本（ai-label/2.0 骨架）")
    ap.add_argument("task", choices=TASKS, help="数据集代码：" + "、".join(f"{t} {standard.TASK_NAME[t]}" for t in TASKS))
    ap.add_argument("--raw", required=True, help="原始记录（.json 单条 / 数组，.jsonl 一行一条）")
    ap.add_argument("--prelabel", help="IMG：3 个候选（{\"candidates\": [...]}，和平台给标注员看的一致）")
    ap.add_argument("--id", help="sample_id（只有一条原始记录时可指定；默认 <数据集>l_<主键>_v1）")
    ap.add_argument("--annotator", help="标注员 ID（写进 meta.annotator_id）")
    ap.add_argument("--tickets", help="REC：携程票种表导出（.csv / .json / .jsonl），按景区 ID 放到 knowledge.scenic_tickets（raw 不动）")
    ap.add_argument("--origin", default="真实", choices=["真实", "构造"], help="数据来源，默认 真实")
    ap.add_argument("-o", "--out", help="输出文件（.json / .jsonl）；不给就打印")
    a = ap.parse_args(argv)
    raws = read_samples(a.raw)
    pre = read_samples(a.prelabel)[0] if a.prelabel else None
    if a.id and len(raws) > 1:
        raise SystemExit("--id 只能在一条原始记录时用")
    how = [None] * len(raws)
    if a.tickets:
        if a.task != "REC":
            raise SystemExit("--tickets 只用于 REC")
        how = cot.rec_tickets_for(raws, read_tickets(a.tickets))
        n = sum(h is not None for h in how)
        print(f"票种：{n}/{len(raws)} 条请求挂上了携程票种（只按景区 ID 匹配）" + ("" if n == len(raws) else "；票种表里没有的景区（不挂）：" + "、".join(
            sorted({f"{(r.get('scenic') or {}).get('scenic_name')}（{(r.get('scenic') or {}).get('scenic_id')}）" for r, h in zip(raws, how) if h is None}))),
            file=sys.stderr)
    out = [skeleton(a.task, r, a.id, pre, a.annotator, a.origin, tickets) for r, tickets in zip(raws, how)]
    if a.task == "REC" and rec_flag_duplicates(out):
        print("疑似重复请求（同一游客、同一天、同一张核销票）已写进 meta.data_flags", file=sys.stderr)
    if a.out:
        write_samples(a.out, out)
        print(f"已生成 {len(out)} 个骨架 → {a.out}", file=sys.stderr)
    else:
        print(json.dumps(out[0] if len(out) == 1 else out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
