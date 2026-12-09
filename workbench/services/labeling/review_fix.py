"""历史需复核的自检修复：库里以前生成、标了需复核的数据，按现在的自检自修流程再修一遍。
服务启动后自动建「自检修复需复核」任务排队跑（设置 lt_auto_fix 关掉）；也可以在「AI 标注」里手动建。

- CS 样本：需复核、还没自修过的会话 → 自检自修（services/synth/self_fix.py：设定改成实际 → 模型自查自修 → 复检 → 核对改动）
  → 覆盖写回会话两张表、水印的需复核标记；会话改过的思维链跟着按新会话重写。
- CS / GE / NAR 思维链：需复核的 → 按当前口径重写（程序改对轮次、槽位类型 → 带着校验问题让模型自修），写回思维链表。
每条只自动修一次：样本看 source.self_fix；思维链在水印表记 review_fix（VERSION 变了——修复规则改了——会再修一次）。
"""
import json

from workbench.repositories import watermark
from workbench.services.labeling import cot_gen

VERSION = "v1"  # 修复规则改了就加一：已修过仍需复核的思维链会再修一次
WM = "review_fix"
KIND = {"cs": "cs", "ge": "eval", "nar": "narr"}
COT_DS = {"cs": "cs_label", "ge": "ge_label", "nar": "nar_label"}
SESSION_FLAG = ("消息条数", "游客消息里没有说出订单号", "设定有语音", "会话设定", "设定要", "疑似复读")


def _key(ds, rid):
    return f"{COT_DS[ds]}|{rid}|{VERSION}"


# ---------------------------------------------------------------- 要修多少（服务启动时判断要不要建任务，只数不读内容）
def pending(ds):
    """{samples: CS 需复核且没自修过的会话数, cot: 需复核且这一版规则没修过的思维链数}。"""
    from workbench.core import db
    from workbench.repositories import cot_store
    out = dict(samples=0, cot=0)
    if ds == "cs":
        from workbench.services.synth import cs_synth
        try:
            out["samples"] = cs_synth.export_count(dict(review="review", self_fix="none"))["sessions"]
        except Exception:  # noqa: BLE001  表还没建
            pass
    with db.cursor() as cur:
        if not db.table_exists(cur, cot_store.TABLE):
            return out
        watermark.ensure(cur)
        cur.execute(f"""SELECT COUNT(*) n FROM {cot_store.TABLE} c WHERE c.dataset = %s AND c.status = 'review'
                        AND NOT EXISTS (SELECT 1 FROM {watermark.TABLE} w WHERE w.dataset = %s AND w.gen_key = CONCAT(c.dataset, '|', c.record_id, '|', %s))""",
                    (COT_DS[ds], WM, VERSION))
        out["cot"] = int(cur.fetchone()["n"] or 0)
    return out


# ---------------------------------------------------------------- CS 样本
class Sources:
    """改写样本的原始对话（复检「原文没有的金额 / 时间」要用）：客服对话包按需读一次，景区问答按景区读、缓存。"""

    def __init__(self, log=print):
        self.log, self.pkg, self.qa = log, None, {}

    def get(self, rec):
        g = rec.get("source") or {}
        did = g.get("dialogue_id")
        if not did:
            return None
        if str(did).startswith("ctrip_qa_") or g.get("source_dataset") == "景区问答":
            sid = str(g.get("scenic_id") or rec.get("scenic_id") or "")
            if sid not in self.qa:
                from workbench.services.synth import scenic_qa
                try:
                    self.qa[sid] = {t["id"]: t for t in scenic_qa.load(lambda *a: None, ids=[sid]).get(sid, [])}
                except Exception:  # noqa: BLE001
                    self.qa[sid] = {}
            return self.qa[sid].get(did)
        if self.pkg is None:
            from workbench.services.synth import cs_synth
            try:
                self.pkg = {s["id"]: s for s in cs_synth.load_source(cs_synth.DATA_DIR, log=lambda *a: None)}
            except Exception as e:  # noqa: BLE001
                self.log(f"  读不到客服对话包（{type(e).__name__}），改写样本只复检会话设定")
                self.pkg = {}
        return self.pkg.get(did)


def cs_checks(rec, sources):
    """历史样本的复检（和生成时同一套）+ 参考资料。→ (checks, ref_text)"""
    from workbench.services.fix import data_fix
    from workbench.services.synth import cs_synth, self_fix
    g = rec["source"]
    if g.get("generate_method") == "llm_expand":
        return data_fix.cs_flags, self_fix.ref_from_facts(g.get("facts"))
    s = sources.get(rec)
    sp = g.get("session_plan") or {}
    if s:
        return (lambda r: cs_synth.quality_flags(s, r) + self_fix.session_flags(r) + [f for f in [cs_synth.deflect_flag(r, sp)] if f]), \
            self_fix.ref_from_dialog(s)
    keep = [f for f in g.get("check_flags") or [] if not f.startswith(SESSION_FLAG) and "指代" not in f]  # 原文找不到：这些复检不了，照旧留着
    return (lambda r: self_fix.session_flags(r) + keep), ""


def fix_samples(cfg, limit=0, workers=4, log=print, should_stop=lambda: False, progress=lambda d, t: None, on_item=lambda it: None, run_id=""):
    """CS 需复核、没自修过的会话 → 自检自修 → 写回；改过的重写思维链。返回统计。"""
    from concurrent.futures import ThreadPoolExecutor
    from workbench.core import db
    from workbench.repositories import cot_store
    from workbench.services.synth import cs_synth, self_fix
    recs = []
    for chunk in cs_synth.export_iter(dict(review="review", self_fix="none", limit=limit or None), "jsonl"):
        recs += [json.loads(x) for x in chunk.splitlines() if x.strip()]
    recs = [r for r in recs if (r.get("source") or {}).get("needs_review") and not (r.get("source") or {}).get("self_fix")]
    recs = recs[:limit] if limit else recs
    st = dict(samples=len(recs), self_fixed=0, still_review=0)
    if not recs:
        log("CS 样本：没有要自检修复的（需复核的都已自修过）")
        return st
    log(f"CS 样本：需复核、还没自修过的 {len(recs)} 条，开始自检修复，并发 {workers}")
    sources = Sources(log)
    progress(0, len(recs))

    def one(rec):
        if should_stop():
            return None
        try:
            checks, ref = cs_checks(rec, sources)
            before = json.dumps(rec["turns"], ensure_ascii=False)
            res = self_fix.run(rec, ref, checks, cfg)
            cot = cot_gen.label("CS", rec, cfg, run_id) if json.dumps(rec["turns"], ensure_ascii=False) != before or res["status"] == "fixed" else None
            return rec, res, cot, None
        except Exception as e:  # noqa: BLE001
            return rec, None, None, f"{type(e).__name__}: {e}"
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex, db.cursor() as cur:
        for n, out in enumerate(ex.map(one, recs), 1):
            progress(n, len(recs))
            if out is None:
                continue
            rec, res, cot, err = out
            g = rec["source"]
            if err:
                log(f"  {rec['session_id']} 自检修复失败：{err[:160]}")
                on_item(dict(kind="failed", record=None, error=err))
                continue
            if cot and cot.get("std"):
                g["cot"] = dict(status=cot["status"], dataset="cs_label", prompt_version=cot_gen.PROMPT_VERSION, problems=len(cot["problems"]),
                                fixed=cot.get("fixed") or None, attempts=cot.get("attempts"))
            cs_synth.mysql_write(cur, rec)  # 同一会话覆盖写
            wm = g.get("watermark") or {}
            if wm.get("dataset") and wm.get("key"):
                watermark.mark(cur, wm["dataset"], wm["key"], rec["session_id"], wm.get("run_id"), model=g.get("model"), needs_review=g.get("needs_review"))
            if cot and cot.get("std"):
                cot_store.save(cur, cot["std"], cot["status"], cot["problems"], run_id)
                watermark.mark(cur, WM, _key("cs", rec["session_id"]), rec["session_id"], run_id, needs_review=cot["status"] == "review")  # 思维链这一轮也修过了
            k = "self_fixed" if res["status"] == "fixed" else "still_review"
            st[k] += 1
            cot_gen.count(st, cot)
            if res["status"] != "fixed":
                log(f"  {rec['session_id']} 自修后仍需复核：{'；'.join(g['check_flags'])[:160]}")
            on_item(dict(kind="ok", record=rec, exchange=dict(cot=dict(status=(cot or {}).get("status"), problems=(cot or {}).get("problems") or [],
                                                                        fixed=(cot or {}).get("fixed") or [], attempts=(cot or {}).get("attempts")))))
            if n % 20 == 0 or n == len(recs):
                log(f"  样本进度 {n}/{len(recs)}：修好 {st['self_fixed']}，仍需复核 {st['still_review']}")
    return st


# ---------------------------------------------------------------- 思维链
def fix_cots(ds, cfg, limit=0, workers=4, log=print, should_stop=lambda: False, progress=lambda d, t: None, on_item=lambda it: None, run_id=""):
    """需复核、这一版规则没修过的思维链 → 按当前口径重写（程序改对 + 模型自修），写回；每条记一次水印。"""
    from concurrent.futures import ThreadPoolExecutor
    from workbench.core import db
    from workbench.repositories import cot_store
    kind, cds = KIND[ds], COT_DS[ds]
    task = cot_gen.KIND_TASK[kind]
    with db.cursor() as cur:
        if not db.table_exists(cur, cot_store.TABLE):
            return dict(cot_todo=0)
        watermark.ensure(cur)
        cur.execute(f"""SELECT c.record_id FROM {cot_store.TABLE} c WHERE c.dataset = %s AND c.status = 'review'
                        AND NOT EXISTS (SELECT 1 FROM {watermark.TABLE} w WHERE w.dataset = %s AND w.gen_key = CONCAT(c.dataset, '|', c.record_id, '|', %s))
                        ORDER BY c.updated_at""" + (f" LIMIT {int(limit)}" if limit else ""), (cds, WM, VERSION))
        ids = [r["record_id"] for r in cur.fetchall()]
    st = dict(cot_todo=len(ids))
    if not ids:
        log(f"{cot_gen.standard.TASK_NAME[task]}思维链：没有要自检修复的")
        return st
    want, recs = set(ids), []
    f = {"sid": ",".join(ids)} if ds == "cs" and len(ids) <= 500 else {}
    for rec in cot_gen._records(kind, f):  # 生成记录本身（思维链要对着它重写）
        if str(cot_gen._id(task, rec)) in want:
            recs.append(rec)
            if len(recs) >= len(want):
                break
    missing = want - {str(cot_gen._id(task, r)) for r in recs}
    log(f"{cot_gen.standard.TASK_NAME[task]}思维链：需复核 {len(ids)} 条，按当前口径自检修复（程序改对 + 模型自修），并发 {workers}"
        + (f"；{len(missing)} 条的生成记录已经删了，跳过" if missing else ""))
    progress(0, len(recs))

    def one(rec):
        if should_stop():
            return None
        try:
            return rec, cot_gen.label(task, rec, cfg, run_id)
        except Exception as e:  # noqa: BLE001
            return rec, dict(std=None, status="failed", problems=[f"{type(e).__name__}: {e}"])
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex, db.cursor() as cur:
        for n, out in enumerate(ex.map(one, recs), 1):
            progress(n, len(recs))
            if out is None:
                continue
            rec, res = out
            rid = str(cot_gen._id(task, rec))
            if res.get("std"):
                cot_store.save(cur, res["std"], res["status"], res["problems"], run_id)
            if res["status"] != "failed":  # 调用失败的不记：下次启动再试
                watermark.mark(cur, WM, _key(ds, rid), rid, run_id, status="done", needs_review=res["status"] == "review",
                               note="；".join(res["problems"][:2])[:200] or None)
            cot_gen.count(st, res)
            if res["status"] != "ok":
                log(f"  {rid} {'仍需复核' if res['status'] == 'review' else '失败'}：{'；'.join(res['problems'][:2])[:160]}")
            src = dict(rec.get("source") or {}, cot=dict(status=res["status"], problems=len(res["problems"]), fixed=res.get("fixed") or None,
                                                          attempts=res.get("attempts")))
            on_item(dict(kind="ok", record=dict(rec, source=src), exchange=dict(cot=dict(status=res["status"], problems=res["problems"][:10],
                                                                                         fixed=res.get("fixed") or [], attempts=res.get("attempts")))))
            if n % 20 == 0 or n == len(recs):
                log(f"  思维链进度 {n}/{len(recs)}。{cot_gen.summary(st)}")
    return st


def run(ds, cfg, limit=0, workers=4, log=print, should_stop=lambda: False, progress=lambda d, t: None, on_item=lambda it: None, stage=lambda k: None):
    """一个数据集的历史需复核：CS 先修样本（会话改了思维链跟着重写），再修剩下需复核的思维链。返回统计。"""
    run_id = watermark.new_run_id()
    st = dict(run_id=run_id)
    if ds == "cs":
        stage("fix_samples")
        st.update(fix_samples(cfg, limit, workers, log, should_stop, progress, on_item, run_id))
    if should_stop():
        return st
    stage("fix_cot")
    c = fix_cots(ds, cfg, limit, workers, log, should_stop, progress, on_item, run_id)
    for k, v in c.items():
        st[k] = st.get(k, 0) + v if isinstance(v, int) else v
    log("自检修复完成：" + (f"样本修好 {st.get('self_fixed', 0)}、仍需复核 {st.get('still_review', 0)}；" if ds == "cs" else "")
        + (cot_gen.summary(st) or "思维链没有要修的"))
    return st
