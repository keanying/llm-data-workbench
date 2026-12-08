"""训练数据一键清理（工作台「训练数据 → 清理数据」）：按数据集删 MySQL 里生成的样本，并同步清水印和本机进度文件，清掉的下次会重新生成。

数据集：cs_rewrite 客服对话（改写）、cs_expand 客服对话（扩展）、eval 讲解内容评价、narr 个性化讲解
范围：all 全部；review 只清「需复核」的（样本本身需复核，或它的多模态思维链需复核；清掉后下次连同思维链重新生成）
只删本工具生成的数据（客服两张表里 source.generate_method 为 llm_rewrite / llm_expand 的会话），不碰别的。
"""
import json
import shutil

from workbench.services.synth import cs_synth
from workbench.repositories import cot_store, watermark
from workbench.core import db
from workbench.services.synth import guide_synth

DATASETS = {
    "cs_rewrite": dict(name="客服对话（改写）", kind="cs", method="llm_rewrite", prefix="cs_synth_"),
    "cs_expand": dict(name="客服对话（扩展）", kind="cs", method="llm_expand", prefix="cs_expand_"),
    "eval": dict(name="讲解内容评价", kind="gd", task="eval", prefix="guide_eval_"),
    "narr": dict(name="个性化讲解", kind="gd", task="narr", prefix="guide_narr_"),
}
REVIEW_LIKE = '%"needs_review": true%'


COT_DS = {"cs": "cs_label", "eval": "ge_label", "narr": "nar_label"}


def _cot_review(ds, cur=None, table=None, column=None):
    """思维链需复核的记录 ID（子查询）。给了 cur 就把 record_id 转成目标列的排序规则（客户表和工作台表的排序规则可能不同，直接比会报 1267）。"""
    col = db.same_as(cur, "record_id", table, column) if cur is not None else "record_id"
    return f"SELECT {col} FROM {cot_store.TABLE} WHERE dataset = %s AND needs_review = 1", [COT_DS[ds.get("task") or "cs"]]


def _cs_where(ds, scope, cur=None):
    where, params = ["t.source LIKE %s"], [f'%"generate_method": "{ds["method"]}"%']
    if scope == "review":
        sub, sp = _cot_review(ds, cur, cs_synth.SESSION_TABLE, "session_id")
        where.append(f"(t.source LIKE %s OR s.session_id IN ({sub}))")
        params += [REVIEW_LIKE, *sp]
    st, tt = db.ident(cs_synth.SESSION_TABLE), db.ident(cs_synth.TURN_TABLE)
    return (f"FROM {st} s JOIN {tt} t ON t.session_id = s.session_id AND t.travel_date = s.travel_date AND t.turn_no = 1 WHERE "
            + " AND ".join(where)), params


WM = {"cs_rewrite": "cs_rewrite", "cs_expand": "cs_expand", "eval": "guide_eval", "narr": "guide_narr"}  # 清理的数据集 → 水印数据集


def _key(ds_id, src):
    """样本的 source → 生成单元 key（和水印表、进度文件里的一样；清掉后要去掉，下次才会重新生成）。"""
    return watermark.key_from_source(WM[ds_id], src) or ""


def _gd_where(ds, scope, cur=None):
    if scope != "review":
        return "", []
    idc = "eval_task_id" if ds["task"] == "eval" else "request_id"
    sub, sp = _cot_review(ds, cur, guide_synth.table(ds["task"]), idc)
    return f" WHERE (needs_review = 1 OR {idc} IN ({sub}))", sp


def count(datasets, scope="all"):
    out = {}
    with db.cursor() as cur:
        cot_store.ensure(cur)
        for ds_id in datasets:
            ds = DATASETS[ds_id]
            try:
                if ds["kind"] == "cs":
                    if not db.table_exists(cur, db.ident(cs_synth.SESSION_TABLE)):
                        out[ds_id] = 0
                        continue
                    sql, params = _cs_where(ds, scope, cur)
                    cur.execute(f"SELECT COUNT(*) n {sql}", params)
                else:
                    cur.execute(guide_synth.ddl(ds["task"]))
                    w, wp = _gd_where(ds, scope, cur)
                    cur.execute(f"SELECT COUNT(*) n FROM {guide_synth.table(ds['task'])}{w}", wp)
                out[ds_id] = int(cur.fetchone()["n"] or 0)
            except Exception as e:  # noqa: BLE001
                out[ds_id] = f"{type(e).__name__}: {e}"
    return out


def _drop_progress(ds_id, keys=None):
    """清进度：keys=None 删掉这个数据集的所有批次目录（out/<前缀>*）；否则只从各批次的 done_keys.txt 里去掉这些 key。"""
    pre = DATASETS[ds_id]["prefix"]
    dirs = [d for d in cs_synth.OUT_ROOT.glob(pre + "*") if d.is_dir()]
    if keys is None:
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)
        return len(dirs)
    keys = set(keys)
    for d in dirs:
        f = d / "done_keys.txt"
        if not f.exists() and ds_id == "cs_rewrite" and (d / "dialogs.jsonl").exists():  # 旧批次没有进度文件：从 dialogs 建一个
            ks = []
            for line in (d / "dialogs.jsonl").open(encoding="utf-8"):
                try:
                    ks.append(_key(ds_id, json.loads(line)["source"]))
                except (ValueError, KeyError):
                    pass
            f.write_text("\n".join(ks) + ("\n" if ks else ""), encoding="utf-8")
        if f.exists():
            left = [k for k in f.read_text(encoding="utf-8").split() if k not in keys]
            f.write_text("\n".join(left) + ("\n" if left else ""), encoding="utf-8")
    return len(dirs)


def clear(datasets, scope="all", log=print, batch=2000):
    """删除并清进度。返回 {数据集: 删掉的条数}。"""
    done = {}
    for ds_id in datasets:
        ds = DATASETS[ds_id]
        n, keys, rids = 0, [], []
        with db.cursor() as cur:
            cot_store.ensure(cur)
            if ds["kind"] == "cs":
                if not db.table_exists(cur, db.ident(cs_synth.SESSION_TABLE)):
                    done[ds_id] = 0
                    continue
                sql, params = _cs_where(ds, scope, cur)
                st, tt = db.ident(cs_synth.SESSION_TABLE), db.ident(cs_synth.TURN_TABLE)
                while True:
                    cur.execute(f"SELECT s.session_id, s.travel_date, t.source {sql} LIMIT {batch}", params)
                    rows = cur.fetchall()
                    if not rows:
                        break
                    for r in rows:
                        try:
                            keys.append(_key(ds_id, json.loads(r["source"] or "{}")))
                        except ValueError:
                            pass
                    rids += [r["session_id"] for r in rows]
                    pairs = [(r["session_id"], r["travel_date"]) for r in rows]
                    ph = ",".join(["(%s,%s)"] * len(pairs))
                    flat = [x for p in pairs for x in p]
                    cur.execute(f"DELETE FROM {tt} WHERE (session_id, travel_date) IN ({ph})", flat)
                    cur.execute(f"DELETE FROM {st} WHERE (session_id, travel_date) IN ({ph})", flat)
                    n += len(rows)
                    log(f"{ds['name']}：已删 {n} 个会话")
            else:
                t = guide_synth.table(ds["task"])
                idc = "eval_task_id" if ds["task"] == "eval" else "request_id"
                cur.execute(guide_synth.ddl(ds["task"]))
                while True:
                    w, wp = _gd_where(ds, scope, cur)
                    cur.execute(f"SELECT {idc} id, record_json FROM {t}{w} LIMIT {batch}", wp)
                    rows = cur.fetchall()
                    if not rows:
                        break
                    for r in rows:
                        try:
                            keys.append(_key(ds_id, json.loads(r["record_json"]).get("source")))
                        except ValueError:
                            pass
                    rids += [r["id"] for r in rows]
                    cur.execute(f"DELETE FROM {t} WHERE {idc} IN ({','.join(['%s'] * len(rows))})", [r["id"] for r in rows])
                    n += len(rows)
                    log(f"{ds['name']}：已删 {n} 条")
        if rids:  # 这些记录的多模态思维链一起删
            try:
                c = cot_store.delete({"cs": "cs_label", "eval": "ge_label", "narr": "nar_label"}[ds.get("task") or "cs"], rids)
                log(f"{ds['name']}：思维链删了 {c} 条")
            except Exception as e:  # noqa: BLE001
                log(f"{ds['name']}：删思维链失败 {type(e).__name__}: {e}")
        dirs = _drop_progress(ds_id, None if scope == "all" else keys)
        wm = watermark.unmark(WM[ds_id], None if scope == "all" else [k for k in keys if k])
        log(f"{ds['name']}：共删 {n} 条；" + (f"水印已清空（{wm} 条），本机批次目录删了 {dirs} 个" if scope == "all"
                                            else f"已从水印 / 进度里去掉 {wm} 条，下次会重新生成"))
        done[ds_id] = n
    return done


def delete_records(kind, ids, log=print):
    """删掉选中的标注结果（工作台「标注结果」多选删除）：kind = cs / eval / narr，ids = 记录 ID（会话 ID / eval_task_id / request_id）。
    生成的样本、它的思维链一起删，并从水印 / 本机进度里去掉，下次会重新生成。返回 (删掉的条数, {run_id: 条数})。"""
    ids = [str(x) for x in ids or [] if x]
    if not ids:
        return 0, {}
    sets = ["cs_rewrite", "cs_expand"] if kind == "cs" else [kind]
    n, runs = 0, {}
    ph = ",".join(["%s"] * len(ids))
    for ds_id in sets:
        ds = DATASETS[ds_id]
        keys, rids = [], []
        with db.cursor() as cur:
            if ds["kind"] == "cs":
                st, tt = db.ident(cs_synth.SESSION_TABLE), db.ident(cs_synth.TURN_TABLE)
                if not db.table_exists(cur, st):
                    continue
                cur.execute(f"SELECT s.session_id, s.travel_date, t.source FROM {st} s JOIN {tt} t ON t.session_id = s.session_id "
                            f"AND t.travel_date = s.travel_date AND t.turn_no = 1 WHERE s.session_id IN ({ph}) AND t.source LIKE %s",
                            [*ids, f'%"generate_method": "{ds["method"]}"%'])
                rows = cur.fetchall()
                if not rows:
                    continue
                for r in rows:
                    try:
                        keys.append(_key(ds_id, json.loads(r["source"] or "{}")))
                    except ValueError:
                        pass
                rids = [r["session_id"] for r in rows]
                pairs = [x for r in rows for x in (r["session_id"], r["travel_date"])]
                pp = ",".join(["(%s,%s)"] * len(rows))
                cur.execute(f"DELETE FROM {tt} WHERE (session_id, travel_date) IN ({pp})", pairs)
                cur.execute(f"DELETE FROM {st} WHERE (session_id, travel_date) IN ({pp})", pairs)
            else:
                t, idc = guide_synth.table(ds["task"]), ("eval_task_id" if ds["task"] == "eval" else "request_id")
                cur.execute(guide_synth.ddl(ds["task"]))
                cur.execute(f"SELECT {idc} id, record_json FROM {t} WHERE {idc} IN ({ph})", ids)
                rows = cur.fetchall()
                if not rows:
                    continue
                for r in rows:
                    try:
                        keys.append(_key(ds_id, json.loads(r["record_json"]).get("source")))
                    except ValueError:
                        pass
                rids = [r["id"] for r in rows]
                cur.execute(f"DELETE FROM {t} WHERE {idc} IN ({','.join(['%s'] * len(rids))})", rids)
        for k, v in watermark.run_ids(WM[ds_id], record_ids=rids).items():
            runs[k] = runs.get(k, 0) + v
        watermark.unmark(WM[ds_id], keys=[k for k in keys if k], record_ids=rids)
        _drop_progress(ds_id, keys)
        n += len(rids)
        log(f"{ds['name']}：删了 {len(rids)} 条，已从水印 / 进度里去掉，下次会重新生成")
    cot_runs = cot_store.run_ids(COT_DS[kind], ids) if not runs else {}  # 老数据没有水印：按思维链表的批次算
    c = cot_store.delete(COT_DS[kind], ids)
    return max(n, c or 0), runs or cot_runs
