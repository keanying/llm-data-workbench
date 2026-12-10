"""AI 标注任务：按目标条数自动配置、生成到条数就停、补写失败的思维链、排队依次跑、继续、清理。"""
import itertools
import time
import types
from types import SimpleNamespace

import pytest

from workbench.repositories import label_runs
from workbench.services.labeling import cot_gen, label_tasks as lt


@pytest.fixture(autouse=True)
def _no_history(monkeypatch):
    """默认没有工作台历史思维链（单测不连库）；测历史跳过的用例自己再改。"""
    from workbench.services.labeling import sen_label as _sl
    monkeypatch.setattr(_sl, "count_labeled", lambda a, cur=None: 0)
    monkeypatch.setattr(_sl, "history_ids", lambda cur, uks: set())


# ---------------------------------------------------------------- 自动配置几通 / 几版
def test_auto_plan_rewrite_and_growth():
    p = lt.auto_plan("rewrite", units=500, done=0, need=120)
    assert p == dict(limit=120, variants=1)
    p = lt.auto_plan("rewrite", units=500, done=900, need=300)  # 已生成 900，还要 300 → 3 版，取 100 通 × 3 版 = 目标 300 条（不够的生成时补）
    assert p == dict(limit=100, variants=3)
    assert lt.auto_plan("rewrite", units=50, done=0, need=10_000)["variants"] == 10  # 上限 10 版
    assert lt.auto_plan("rewrite", 500, 0, 50, prev=dict(limit=50, variants=1)) == dict(limit=25, variants=2)  # 上一轮一条没出：加版数
    assert lt.auto_plan("rewrite", 500, 0, 50, prev=dict(limit=500, variants=10)) is None  # 都到顶：用完了
    assert lt.auto_plan("rewrite", 0, 0, 50) is None


def test_auto_plan_expand_guide():
    assert lt.auto_plan("expand", units=1000, done=1500, need=600) == dict(limit=600, variants=3)
    assert lt.auto_plan("guide_eval", units=10, done=0, need=10_000)["variants"] == 50
    assert lt.auto_plan("guide_narr", 10, 0, 5, prev=dict(limit=5, variants=2))["variants"] == 3
    assert lt.auto_plan("guide_narr", 10, 0, 5, prev=dict(limit=5, variants=50)) is None


# ---------------------------------------------------------------- 生成到条数就停 + 补写
class FakeGen:
    """假的生成器：每个单元出一条；fail 里的序号不合格；cot_fail 里的序号思维链失败。should_stop 为真时不再开新单元。"""

    def __init__(self, units=100, fail=(), cot_fail=(), dry_after=None):
        self.units, self.fail, self.cot_fail, self.dry_after = units, set(fail), set(cot_fail), dry_after
        self.calls, self.n = [], 0
        self.table = set()  # 假的样本表：本任务生成、还在库里的

    def preview(self, a, log):
        return dict(usable=self.units, pairs=self.units, units=self.units)

    def run(self, a, cfg, log, should_stop, progress, on_item):
        self.calls.append(dict(limit=a.limit, variants=a.variants))
        if self.dry_after is not None and len(self.calls) > self.dry_after:
            return dict(ok=0)
        for _ in range(a.limit):
            if should_stop():
                break
            i = self.n
            self.n += 1
            if i in self.fail:
                on_item(dict(kind="rejected", error="不合格", source={}))
                continue
            rec = dict(session_id=f"cs_{i}", source=dict(needs_review=False, watermark=dict(run_id=f"run{len(self.calls)}"),
                                                      cot=dict(status="failed" if i in self.cot_fail else "ok")))
            self.table.add(rec["session_id"])
            on_item(dict(kind="ok", record=rec, source={}))
        return dict(ok=1)


@pytest.fixture
def fake_gen(monkeypatch):
    g = FakeGen()
    monkeypatch.setattr(lt, "gen_module", lambda mode: g)
    monkeypatch.setattr(lt, "wm_done", lambda mode: 0)
    monkeypatch.setattr(lt, "gen_args", lambda p, d="": SimpleNamespace(**dict(lt.GEN_DEFAULTS, **p, workers=2)))
    monkeypatch.setattr(lt, "table_counter", lambda ds, stats: lambda: len(g.table))  # 条数从（假的）样本表数
    saved = []
    monkeypatch.setattr(lt, "store_cot", lambda res, run_id: saved.append((res["std"]["id"], run_id)))
    monkeypatch.setattr(cot_gen, "label", lambda task, rec, cfg, run_id: dict(std=dict(id=rec["session_id"]), status="ok", problems=[]))
    g.saved = saved
    return g


def run_gen(count, ctx=None, ds="cs", mode="expand"):
    ctx = ctx or lt.Ctx(log=lambda m: None)
    st = lt.execute(ds, "generate", dict(count=count, mode=mode), {"ai_model": "m"}, ctx)
    return st, ctx


def test_generate_stops_at_target_and_repairs(fake_gen):
    fake_gen.cot_fail = {1, 3}
    stages, prog = [], []
    ctx = lt.Ctx(log=lambda m: None, stage=stages.append, progress=lambda d, t: prog.append((d, t)))
    st, _ = run_gen(10, ctx)
    assert st["ok"] == 10 and st["count"] == 10 and fake_gen.n == 10  # 到 10 条就停
    assert fake_gen.calls == [dict(limit=10, variants=1)]
    assert stages == ["gen", "repair"]
    assert st["repair"] == dict(total=2, ok=2, review=0, failed=0) and st["cot_failed"] == 0 and st["cot_ok"] == 10
    assert sorted(x[0] for x in fake_gen.saved) == ["cs_1", "cs_3"]
    assert (10, 10) in prog and st["run_id"] == "run1"


def test_generate_second_pass_when_short(fake_gen):
    fake_gen.fail = {0, 4}  # 两条不合格：第一轮只出 8 条，第二轮补 2 条
    st, _ = run_gen(10)
    assert st["ok"] == 10 and st["rejected"] == 2
    assert [c["limit"] for c in fake_gen.calls] == [10, 2]
    assert st["run_id"] == "run1,run2" and len(st["plan"]["passes"]) == 2


def test_generate_stops_when_exhausted(fake_gen):
    fake_gen.dry_after = 1  # 第一轮之后再也出不来（资料用完）
    fake_gen.fail = set(range(5, 100))
    logs = []
    st, _ = run_gen(10, lt.Ctx(log=logs.append), mode="guide_eval", ds="ge")
    assert st["ok"] == 5 and len(fake_gen.calls) == lt.MAX_PASSES
    assert [c["variants"] for c in fake_gen.calls][:3] == [1, 1, 2]  # 一轮没出：每份资料多给一版再试
    assert any("仍差 5 条" in x for x in logs)


def test_generate_resume_counts_previous(fake_gen):
    ctx = lt.Ctx(log=lambda m: None)
    ctx.stats = dict(ok=7, cot_ok=7)  # 之前已生成 7 条（样本表里还在）
    fake_gen.table = {f"old{i}" for i in range(7)}
    st, _ = run_gen(10, ctx)
    assert st["ok"] == 10 and fake_gen.n == 3


def test_generate_user_stop_skips_repair(fake_gen):
    fake_gen.cot_fail = {0}
    stop = []
    ctx = lt.Ctx(log=lambda m: None, should_stop=lambda: bool(stop), on_item=lambda it: stop.append(1) if len(stop) < 1 and it["kind"] == "ok" else None)
    st, _ = run_gen(10, ctx)
    assert st["ok"] == 1 and st.get("cancelled") == 1 and "repair" not in st and fake_gen.saved == []


# ---------------------------------------------------------------- 参数
def test_normalize(monkeypatch):
    assert lt.normalize("sen", "label", dict(scope="redo", scenic=" 天山天池 ", limit="30", workers=99)) == ("label", dict(
        scenic="天山天池", channel="", date_from="", date_to="", scope="redo", limit=30, workers=32, retry=1, ai_model="", relabel=False))
    with pytest.raises(ValueError, match="开始晚于结束"):
        lt.normalize("sen", "label", dict(date_from="2026-09-01", date_to="2026-08-01"))
    assert "全部重标：AI 标过的（flag 4、6） · 30 条 · 天山天池" in lt.default_name("sen", "label", lt.normalize("sen", "label", dict(scope="redo", scenic="天山天池", limit=30))[1])
    with pytest.raises(ValueError):
        lt.normalize("xx", "generate", {})
    monkeypatch.setattr(lt, "gen_args", lambda p, d="": SimpleNamespace(**dict(lt.GEN_DEFAULTS, **p)))
    with pytest.raises(ValueError, match="至少"):
        lt.normalize("ge", "generate", dict(count=0))
    action, p = lt.normalize("ge", "generate", dict(count=30, mode="expand"))
    assert action == "generate" and p["mode"] == "guide_eval" and p["count"] == 30 and "limit" not in p and "variants" not in p
    action, p = lt.normalize("cs", "fill", dict(method="bad", limit="5", recheck=1))
    assert action == "fill" and p == dict(method="", limit=5, workers=4, recheck=True, ai_model="")
    action, p = lt.normalize("img", "generate", dict(limit=3, workers=999))
    assert action == "label" and p["workers"] == 64 and p["limit"] == 3
    assert lt.default_name("cs", "generate", dict(mode="rewrite", count=50)).startswith("CS · 改写真实对话 · 50 条")


def test_sen_execute(monkeypatch):
    from workbench.services.labeling import sen_label
    seen = {}

    def fake_run(a, cfg, run_id="", log=print, should_stop=None, progress=None, on_item=None, label=None, labeled=None, done_ids=None):
        seen.update(a=a, cfg=cfg)
        for out, review in ((dict(discard="正常标注", sentiment="负面"), False), (dict(discard="广告/竞品引流", sentiment=None), True)):
            on_item(dict(kind="review" if review else "ok", result=dict(std=dict(output=out, quality=dict(needs_review=review)))))
        return dict(total=2, ok=1, review=1, failed=0, written=2)
    monkeypatch.setattr(sen_label, "run", fake_run)
    stages = []
    ctx = lt.Ctx(log=lambda m: None, stage=stages.append)
    monkeypatch.setattr(lt, "table_counter", lambda ds, stats: lambda: 0)
    st = lt.execute("sen", "label", dict(scope="todo", limit=2), {"ai_model": "v"}, ctx)
    assert stages == ["sen"] and seen["a"].limit == 2
    assert (st["ok"], st["review"], st["written"], st["s_负面"], st["s_剔除"], st["review_flag"]) == (1, 1, 2, 1, 1, 1)
    assert lt.stages_of("sen", "label") == lt.DS_STAGES["sen"] and lt.stage_names()["sen"]
    assert lt.result_summary("sen", dict(output=dict(discard="正常标注", sentiment="正面", feedbacks=[dict(dim2="景色观赏", dim3="自然风光", polarity="正面")]))) \
        == "正面 · 景色观赏/自然风光 正面"


def test_count_item_and_summary():
    st = {}
    lt.count_item("cs", st, dict(kind="ok", record=dict(source=dict(needs_review=True, cot=dict(status="review")))))
    lt.count_item("cs", st, dict(kind="failed"))
    assert st == dict(ok=1, review=1, cot_review=1, failed=1)
    st = {}
    lt.count_item("img", st, dict(kind="ok", record=dict(label=dict(result_type="match", is_consistent=False), quality=dict(needs_review=True))))
    assert st == dict(ok=1, review=1, match=1, inconsistent=1)
    assert lt.result_summary("ge", dict(output=dict(score=3, fact_accuracy=dict(value="错误"), compliance=dict(value="合规")))) == "评分 3 · 事实错误 · 合规合规"
    assert "回复置空" in lt.result_summary("cs", dict(output=dict(intents=[dict(category="票务政策", subcategory="退改", answer=None)])))
    assert lt.clean_sets("cs", ["expand"]) == ["cs_expand"] and lt.clean_sets("nar") == ["narr"]


def test_clean_review_includes_cot_review():
    from workbench.services.fix import data_clean
    sql, params = data_clean._cs_where(data_clean.DATASETS["cs_rewrite"], "review")
    assert "needs_review = 1" in sql and "cs_label" in params
    w, wp = data_clean._gd_where(data_clean.DATASETS["eval"], "review")
    assert "eval_task_id IN" in w and wp == ["ge_label"]
    assert data_clean._gd_where(data_clean.DATASETS["narr"], "all") == ("", [])


# ---------------------------------------------------------------- 接口：排队依次跑、停止、继续、清理运行记录
@pytest.fixture
def client(monkeypatch, request):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from workbench.api.routes import label_tasks as routes
    from workbench.api.service import Service

    class Prefs(dict):
        def save(self):
            pass
    svc = types.SimpleNamespace(jobs={}, prefs=Prefs(ai_api_key="k"))
    svc.launch = types.MethodType(Service.launch, svc)
    order = []

    table = {}  # 假的标注表：批次 → 条数

    def labeled(stats):
        return sum(table.get(r, 0) for r in lt.run_list(stats))

    def fake_counts(tasks, detail=False):
        out = {}
        for t in tasks:
            if t.get("action") == "fill":
                continue
            target, n = lt.target_of(t["dataset"], t.get("action"), t.get("params")), labeled(t.get("stats"))
            out[t["id"]] = dict(labeled=n, target=target, pending=max(0, target - n) if target else None)
        return out
    monkeypatch.setattr(lt, "task_counts", fake_counts)
    monkeypatch.setattr(lt, "adopt_runs", lambda ds, tasks, add, log=None: {})  # 归老结果要连库，这里不归
    from workbench.services.labeling import review_fix
    monkeypatch.setattr(review_fix, "pending", lambda ds: dict(samples=0, cot=0))  # 启动时查历史需复核要连库：默认没有

    rids = itertools.count(1)  # 并行跑时批次号也不重复

    def fake_execute(ds, action, p, cfg, ctx):
        order.append(ds)
        ctx.stage("gen" if action == "generate" else "label")
        rid = f"r{next(rids)}"
        lt.add_run_id(ctx.stats, rid)
        n = int(p.get("count") or p.get("limit") or 3)  # 生成按 count；标注按「本次最多」limit，标到标注表里够数
        i = 0
        while (i < n if action == "generate" else labeled(ctx.stats) < n) and not ctx.should_stop():
            time.sleep(0.05)
            i += 1
            table[rid] = table.get(rid, 0) + 1
            ctx.stats["ok"] = ctx.stats.get("ok", 0) + 1
            ctx.progress(i if action == "generate" else labeled(ctx.stats), n)
        return ctx.stats
    monkeypatch.setattr(lt, "execute", fake_execute)
    monkeypatch.setattr(lt, "gen_args", lambda p, d="": SimpleNamespace(**dict(lt.GEN_DEFAULTS, **p)))
    app = FastAPI()
    store = label_runs.MemStore()
    for row in getattr(request, "param", []):  # 预置的任务记录（模拟服务重启前的状态）
        store.rows[store.create(**row)].update(row)
    routes.register(app, svc, store=store)
    with TestClient(app) as c:
        c.order, c.store, c.svc, c.table = order, store, svc, table
        yield c


def wait(c, cond, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_queue_runs_in_parallel_one_per_dataset(client):
    """最多同时跑「标注任务并行」个；不同数据集并行，同一个数据集一个一个跑；排队的写明在等什么。"""
    st = client.store
    client.svc.prefs["label_parallel"] = 2
    r = client.post("/api/lt/tasks", json=dict(tasks=[dict(ds="cs", params=dict(count=12, mode="rewrite")), dict(ds="ge", params=dict(count=12)),
                                                      dict(ds="nar", params=dict(count=4)), dict(ds="cs", params=dict(count=4, mode="expand"))]))
    assert r.status_code == 200 and r.json()["queued"] == 4
    peak, waits, t0 = 0, {}, time.time()
    while time.time() - t0 < 20 and not all(x["status"] == "done" for x in st.rows.values()):
        run = [x for x in st.rows.values() if x["status"] == "running"]
        peak = max(peak, len(run))
        assert sum(1 for x in run if x["dataset"] == "cs") <= 1  # 同一数据集不同时跑
        if len(run) == 2 and not waits:
            d = client.get("/api/lt/tasks").json()
            assert d["parallel"] == 2
            waits = {x["id"]: x.get("wait") for x in d["items"] if x["status"] == "queued"}
        time.sleep(0.02)
    assert all(x["status"] == "done" for x in st.rows.values())
    assert peak == 2  # 并行跑了，但不超过上限
    assert sorted(client.order[:2]) == ["cs", "ge"] and sorted(client.order) == ["cs", "cs", "ge", "nar"]  # 先按创建顺序开前两个
    assert waits == {3: "slot", 4: "same_ds"}  # nar 等空位；第二个 cs 等第一个 cs 跑完
    assert st.rows[1]["finished_at"] <= st.rows[4]["started_at"]
    assert st.rows[1]["stats"]["ok"] == 12 and st.rows[1]["finished_at"]
    d = client.get("/api/lt/tasks/1").json()
    assert d["task"]["status"] == "done" and d["stages"][0][0] == "gen" and any("开始" in x for x in d["task"]["log"])


def test_queue_default_parallel_three(client):
    """默认同时跑 3 个：建 5 个不同数据集的任务，前 3 个一起开。"""
    st = client.store
    client.post("/api/lt/tasks", json=dict(tasks=[dict(ds=d, params=dict(count=10, **({"mode": "rewrite"} if d == "cs" else {})))
                                                      for d in ("cs", "ge", "nar")] + [dict(ds="sen", params=dict(limit=3)), dict(ds="img", params=dict(limit=3))]))
    peak, t0 = 0, time.time()
    while time.time() - t0 < 20 and not all(x["status"] == "done" for x in st.rows.values()):
        peak = max(peak, sum(1 for x in st.rows.values() if x["status"] == "running"))
        time.sleep(0.02)
    assert all(x["status"] == "done" for x in st.rows.values()) and peak == 3
    assert client.get("/api/lt/tasks").json()["parallel"] == 3


def test_stop_resume_and_clear_runs(client):
    st = client.store
    client.post("/api/lt/tasks", json=dict(ds="cs", params=dict(count=60, mode="rewrite")))
    client.post("/api/lt/tasks", json=dict(ds="cs", params=dict(count=2, mode="expand")))
    assert wait(client, lambda: st.rows[1]["status"] == "running")
    assert client.post("/api/lt/tasks/2/stop").json()["message"] == "已移出队列"  # 排队的：移出队列
    assert client.post("/api/lt/tasks/1/stop").json()["ok"]
    assert wait(client, lambda: st.rows[1]["status"] == "cancelled")
    assert st.rows[2]["status"] == "cancelled" and client.order == ["cs"]
    assert client.delete("/api/lt/tasks/1").status_code == 200
    r = client.post("/api/lt/tasks", json=dict(ds="cs", params=dict(count=2), start=False))
    tid = r.json()["items"][0]["id"]
    assert r.json()["items"][0]["status"] == "created"
    assert client.post(f"/api/lt/tasks/{tid}/start").status_code == 200
    assert wait(client, lambda: st.rows[tid]["status"] == "done")
    assert client.post(f"/api/lt/tasks/{tid}/start").status_code == 200  # 完成的也能再排（页面上不给按钮）
    assert wait(client, lambda: st.rows[tid]["status"] == "done")
    assert client.post("/api/lt/tasks/clear", json=dict(ds="cs")).json()["deleted"] == 2
    assert client.post("/api/lt/tasks", json=dict(ds="sen", params=dict(date_from="2026-09-01", date_to="2026-08-01"))).status_code == 400
    assert client.get("/api/lt/tasks?ds=cs").json()["total"] == 0


@pytest.mark.parametrize("client", [[dict(dataset="cs", action="generate", name="重启前在跑", params=dict(count=5, mode="rewrite"), status="running",
                                         stats=dict(ok=3), log=["10:00:00 开始", "10:01:00 已生成 3 条"]),
                                    dict(dataset="ge", action="generate", name="重启前排队", params=dict(count=2), status="queued")]], indirect=True)
def test_restart_resumes_running_tasks(client):
    """服务重启：上次在跑的自动放回队列、接着跑（已生成的条数接着算，日志接着写），排队的照常跑。"""
    st = client.store
    client.portal.call(client.svc.label_kick)  # 服务启动时 app.py 的 lifespan 会调它
    assert wait(client, lambda: all(x["status"] == "done" for x in st.rows.values()))
    assert sorted(client.order) == ["cs", "ge"]  # 不同数据集：一起接着跑
    t = st.rows[1]
    assert t["stats"]["ok"] == 3 + 5 and "resume_from" not in t["stats"]  # 假执行器在之前的基础上累加
    assert t["log"][0] == "10:00:00 开始" and any("服务重启后自动接着跑" in x and "之前已生成 3 条" in x for x in t["log"])
    assert st.rows[2]["stats"]["ok"] == 2


def test_continue_after_stop_keeps_generated_count(client):
    """停止后点「继续」：生成任务的已生成条数要接着算（之前排队时状态已变成 queued，会丢）。"""
    st = client.store
    client.post("/api/lt/tasks", json=dict(ds="cs", params=dict(count=60, mode="rewrite")))
    assert wait(client, lambda: (st.rows[1]["stats"] or {}).get("ok", 0) >= 2)
    client.post("/api/lt/tasks/1/stop")
    assert wait(client, lambda: st.rows[1]["status"] == "cancelled")
    before = st.rows[1]["stats"]["ok"]
    client.post("/api/lt/tasks/1/start")
    assert wait(client, lambda: st.rows[1]["status"] == "done", timeout=20)
    assert st.rows[1]["stats"]["ok"] == before + 60 and any("继续" in x for x in st.rows[1]["log"])


@pytest.mark.parametrize("client", [[dict(dataset="img", action="label", name="图片标注", params=dict(limit=5, workers=1), status="running",
                                         done=2, total=5, stats=dict(ok=2, match=2, run_id="r0"), log=["10:00:00 开始"])]], indirect=True)
def test_restart_label_task_continues_progress_and_limit(client):
    """标注任务（IMG / SEN）重启续跑：标注表里本任务已有的条数算数，只补到「本次最多」，统计接着累加。"""
    st = client.store
    client.table["r0"] = 2  # 重启前已写进标注表 2 条
    client.portal.call(client.svc.label_kick)
    assert wait(client, lambda: st.rows[1]["status"] == "done")
    t = st.rows[1]
    assert (t["done"], t["total"]) == (5, 5)  # 不是从 0 / 5 重新开始
    assert t["stats"]["ok"] == 5 and t["stats"]["match"] == 2 and t["stats"]["run_id"] == "r0,r1"  # 2（之前）+ 3（剩下的）
    assert any("标注表里本任务已有 2 条，还差 3 条" in x for x in t["log"])


# ---------------------------------------------------------------- 边标边审：条数从标注表数，删了就补满
def test_generate_refills_deleted_results(fake_gen):
    """生成到 3 条时在标注结果里删了本任务的 2 条：样本表里少了，接着多生成 2 条，库里留下的还是目标条数。"""
    ctx = lt.Ctx(log=lambda m: None)

    def on_item(it):
        if ctx.stats.get("ok") == 3 and "cs_0" in fake_gen.table:
            fake_gen.table -= {"cs_0", "cs_1"}
    ctx.on_item = on_item
    st, _ = run_gen(10, ctx)
    assert fake_gen.n == 12 and st["ok"] == 12 and st["count"] == 10 and len(fake_gen.table) == 10
    assert sum(c["limit"] for c in fake_gen.calls) >= 12  # 第一轮到 10 条停下后再补一轮


def img_env(monkeypatch, tmp_path, kind="ok"):
    from workbench.services.labeling import img_label
    imgs = [dict(image_id=f"i{k}", image_url=f"u{k}", scenic_name="s", poi_id=1, scenic_id="1") for k in range(20)]
    monkeypatch.setattr(img_label, "OUT_ROOT", tmp_path)
    monkeypatch.setattr(img_label, "load_pool", lambda log: None)
    monkeypatch.setattr(img_label, "load_images", lambda a, log: imgs)
    monkeypatch.setattr(img_label, "plan", lambda rows, per_poi, variants, seed: [(x, 1) for x in rows])
    table = set()

    def one(img, v, pool, cfg, seed=7, retry=1):
        if kind == "fail":
            return dict(kind="fail", error="x")
        table.add(img["image_id"])
        return dict(kind="invalid", rows={})
    monkeypatch.setattr(img_label, "label_one", one)
    return img_label, table


def test_img_run_counts_from_table(monkeypatch, tmp_path):
    """IMG：「本次最多」5 条，按标注表里的条数标：已有 1 条只标 4 条；跑到第 2 条时审核删了 3 条 → 接着补满到 5 条。"""
    img_label, table = img_env(monkeypatch, tmp_path)
    table.add("old")
    prog = []

    def progress(d, t):
        prog.append((d, t))
        if d == 2 and "old" in table:
            for x in ["old", "i0", "i1"]:
                table.discard(x)
    a = SimpleNamespace(per_poi=0, variants=1, seed=7, limit=5, workers=1, retry=1, dry_run=True)
    st = img_label.run(a, {}, log=lambda m: None, progress=progress, count=lambda: len(table))
    assert len(table) == 5 and st["processed"] == 7 and prog[-1] == (7, 5)
    table.clear()
    a.limit = 30
    assert img_label.run(a, {}, log=lambda m: None, count=lambda: len(table))["processed"] == 20  # 不超过还没标的


def test_img_run_stops_when_all_fail(monkeypatch, tmp_path):
    img_label, table = img_env(monkeypatch, tmp_path, kind="fail")
    a = SimpleNamespace(per_poi=0, variants=1, seed=7, limit=3, workers=1, retry=1, dry_run=True)
    st = img_label.run(a, {}, log=lambda m: None, count=lambda: len(table))
    assert st["fail"] == 10 and st["processed"] == 10  # 一直失败：失败到 max(目标, 10) 条就停，不把 20 张全试一遍
    assert img_label.run(a, {}, log=lambda m: None)["processed"] == 3  # 不传 count：老规矩，最多处理 limit 条


def test_sen_run_counts_from_table(monkeypatch):
    from workbench.services.labeling import sen_label
    rows = [dict(id=k, comment_uk=f"c{k}", channel="x", comment_id=k) for k in range(1, 31)]
    table, asked = set(), []

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(sen_label, "count", lambda a, cur: len(rows))
    monkeypatch.setattr("workbench.core.db.cursor", lambda: Cur())
    monkeypatch.setattr(sen_label, "threads", lambda cur, rs: {})
    monkeypatch.setattr(sen_label, "original_labels", lambda cur, uks: {})

    def fetch(cur, a, after, n):
        asked.append(n)
        return [r for r in rows if r["id"] > after][:n]
    monkeypatch.setattr(sen_label, "fetch", fetch)
    monkeypatch.setattr(sen_label, "save", lambda cur, res, run_id, snap=None: table.add(res["std"]["id"]) or 1)

    def label(r, cfg, run_id, retry, th):
        if r["id"] == 2:
            table.discard("c1")  # 标第 2 条时，审核删了第 1 条
        return dict(std=dict(id=r["comment_uk"]), status="ok", problems=[])
    a = SimpleNamespace(limit=5, workers=1, retry=1, scope="todo", scenic="", channel="", date_from="", date_to="", relabel=True)
    st = sen_label.run(a, {}, log=lambda m: None, label=label, labeled=lambda: len(table))
    assert len(table) == 5 and st["ok"] == 6 and asked == [5, 1]  # 先取 5 条，删了 1 条再取 1 条补满


def test_delete_results_refills_running_task(client, monkeypatch):
    """正在跑的 IMG 任务：标注结果里删了它的 2 条 → 标注表里少了，任务接着标补满（一共标 8 次，表里留下 6 条）。"""
    from workbench.services.labeling import img_label

    def delete_ids(ids, with_source=False, by=None):
        got.append((ids, with_source))
        mine = 2 if client.table.get("r1", 0) >= 2 else 0
        client.table["r1"] = client.table.get("r1", 0) - mine
        return len(ids), ({"r1": mine, "older": 1} if mine else {"older": 1}), (dict(deleted=len(ids), ods_deleted=1) if with_source else None)
    got = []
    monkeypatch.setattr(img_label, "delete_ids", delete_ids)
    st = client.store
    assert client.post("/api/lt/results/delete", json=dict(ds="img", ids=[])).status_code == 400
    client.post("/api/lt/tasks", json=dict(ds="img", params=dict(limit=6, workers=1)))
    assert wait(client, lambda: client.table.get("r1", 0) >= 2)
    r = client.post("/api/lt/results/delete", json=dict(ds="img", ids=["a", "b", "c"])).json()
    assert got == [(["a", "b", "c"], False)] and r["deleted"] == 3 and r["refill"] == [dict(task=1, n=2)]  # 只有本任务批次的 2 条要补
    assert "任务 #1 会接着补标 2 条" in r["message"]
    lst = client.get("/api/lt/tasks?ds=img").json()["items"][0]
    assert lst["table"]["target"] == 6 and lst["done"] == lst["table"]["labeled"] < 6  # 进度是标注表里的条数，删了就退回去
    assert wait(client, lambda: st.rows[1]["status"] == "done")
    t = client.get("/api/lt/tasks/1").json()["task"]
    assert t["stats"]["ok"] == 8 and t["stats"]["run_id"] == "r1" and (t["done"], t["total"]) == (6, 6)
    assert t["table"] == dict(labeled=6, target=6, pending=0)
    assert any("标注表里少了，接着标补满" in x for x in t["log"])
    r = client.post("/api/lt/results/delete", json=dict(ds="img", ids=["d"])).json()  # 没有在跑的任务：只删，不补
    assert r["refill"] == [] and r["deleted"] == 1
    r = client.post("/api/lt/results/delete", json=dict(ds="img", ids=["e"], with_source=True)).json()  # 连同源图片
    assert got[-1] == (["e"], True) and r["source"]["deleted"] == 1 and "源图片删了 1 张" in r["message"]


def test_done_task_refills_after_review(client):
    """跑完后审核删了 2 条：列表里显示 4 / 6、待标注 2；点「开始」是补满这 2 条，不是从头再标一批。"""
    st = client.store
    client.post("/api/lt/tasks", json=dict(ds="img", params=dict(limit=6, workers=1)))
    assert wait(client, lambda: st.rows[1]["status"] == "done")
    client.table["r1"] -= 2
    t = client.get("/api/lt/tasks?ds=img").json()["items"][0]
    assert (t["done"], t["total"], t["table"]["pending"]) == (4, 6, 2)
    client.post("/api/lt/tasks/1/start")
    assert wait(client, lambda: st.rows[1]["status"] == "done" and client.table.get("r2", 0) == 2)
    t = client.get("/api/lt/tasks/1").json()["task"]
    assert t["table"] == dict(labeled=6, target=6, pending=0) and t["stats"]["run_id"] == "r1,r2"
    assert any("补满审核时删掉的" in x for x in t["log"])


def test_adopt_runs_by_time(monkeypatch):
    """没记到任务批次里的老结果按时间归：开始时间之前最近建的任务；比所有任务都早的归最早的任务；没批次的补一个 adopt<任务id> 批次写回水印。"""
    from workbench.core import db
    tasks = [dict(id=1, dataset="img", action="label", params=dict(limit=3000), created_at="2026-12-02 00:00:00", stats=dict(run_id="a1")),
             dict(id=2, dataset="img", action="label", params=dict(limit=5), created_at="2026-12-06 11:00:00", stats=dict(run_id="b1")),
             dict(id=3, dataset="img", action="label", params=dict(limit=0), created_at="2026-12-06 12:00:00", stats={})]  # 不限条数：不归
    seen = {}

    def unclaimed(cur, ds, claimed, sets):
        seen["claimed"] = claimed
        return [("old", "2026-12-05 10:00:00", 4, None), ("late", "2026-12-06 13:00:00", 1, None),
                (None, "2026-12-01 09:00:00", 1, "k_pre"), (None, "2026-12-03 09:00:00", 1, "k_mid")]

    class Cur:
        def __init__(self):
            self.many = []

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def executemany(self, sql, rows):
            self.many += rows
    cur = Cur()
    monkeypatch.setattr(lt, "_unclaimed", unclaimed)
    monkeypatch.setattr(db, "cursor", lambda: cur)
    added, logs = [], []
    got = lt.adopt_runs("img", tasks, lambda tid, rid: added.append((tid, rid)), log=lambda tid, n: logs.append((tid, n)))
    assert seen["claimed"] == {"a1", "b1"}
    assert got == {1: 6, 2: 1} and sorted(logs) == [(1, 6), (2, 1)]
    assert sorted(added) == [(1, "adopt1"), (1, "old"), (2, "late")]
    assert sorted(r[0] for r in cur.many) == ["k_mid", "k_pre"] and all(r[2] == "adopt1" for r in cur.many)
    assert lt.adopt_runs("sen", tasks, lambda *a: None) == {}  # 这个数据集没有任务：不动


def test_edit_task_params_and_name(client):
    """任务能改：没在跑的改名称 / 参数（按 normalize 校验），日志记一笔改了什么；在跑的先停止；CS 改写 / 扩展不能互换。"""
    st = client.store
    tid = client.post("/api/lt/tasks", json=dict(ds="sen", params=dict(limit=10, scope="todo"), start=False)).json()["items"][0]["id"]
    r = client.patch(f"/api/lt/tasks/{tid}", json=dict(name="改过的名字", params=dict(limit="20", scope="redo", channel="ctrip,douyin", relabel=True)))
    assert r.status_code == 200
    p = st.rows[tid]["params"]
    assert st.rows[tid]["name"] == "改过的名字" and p["limit"] == 20 and p["scope"] == "redo" and p["channel"] == "ctrip,douyin" and p["relabel"] is True
    assert any("修改了任务参数" in x and "limit: 10 → 20" in x for x in st.rows[tid]["log"])
    assert st.rows[tid]["status"] == "created"  # 改参数不自动开始
    r = client.patch(f"/api/lt/tasks/{tid}", json=dict(name="", params=dict(date_from="2026-09-01", date_to="2026-08-01")))
    assert r.status_code == 400 and st.rows[tid]["name"] == "改过的名字"  # 校验不过不改
    assert client.patch(f"/api/lt/tasks/{tid}", json=dict(name="")).json()["name"].startswith("SEN")  # 名字清空 = 自动起名
    assert client.patch("/api/lt/tasks/999", json=dict(name="x")).status_code == 404
    cs = client.post("/api/lt/tasks", json=dict(ds="cs", params=dict(count=60, mode="rewrite"))).json()["items"][0]["id"]
    assert wait(client, lambda: st.rows[cs]["status"] == "running")
    assert client.patch(f"/api/lt/tasks/{cs}", json=dict(name="x")).status_code == 409  # 在跑的不能改
    client.post(f"/api/lt/tasks/{cs}/stop")
    assert wait(client, lambda: st.rows[cs]["status"] == "cancelled")
    assert client.patch(f"/api/lt/tasks/{cs}", json=dict(params=dict(count=80, mode="expand"))).status_code == 400
    assert client.patch(f"/api/lt/tasks/{cs}", json=dict(params=dict(count=80, mode="rewrite"))).status_code == 200
    assert st.rows[cs]["params"]["count"] == 80


def test_same_as_aligns_collation():
    """跨表比较把一侧转成另一列的排序规则（客户表 0900_ai_ci、工作台表 general_ci 直接比会报 1267）。"""
    from workbench.core import db

    class Cur:
        def __init__(self, row):
            self.row, self.n = row, 0

        def execute(self, sql, args):
            self.n += 1
            self.args = args

        def fetchone(self):
            return self.row
    db._COLL.clear()
    cur = Cur(dict(cs="utf8mb4", co="utf8mb4_0900_ai_ci"))
    assert db.same_as(cur, "w.record_id", "`crm`.`sess`", "session_id") == "CONVERT(w.record_id USING utf8mb4) COLLATE utf8mb4_0900_ai_ci"
    assert cur.args == ("crm", "sess", "session_id")
    db.same_as(cur, "x", "`crm`.`sess`", "session_id")
    assert cur.n == 1  # 有缓存
    bad = Cur(dict(cs="utf8mb4", co="x; DROP"))
    assert db.same_as(bad, "w.k", "t2", "c") == "w.k"  # 名字不合法 / 查不到就原样
    assert db.same_as(Cur(None), "w.k", "t3", "c") == "w.k"
    db._COLL.clear()
    from workbench.services.fix import data_clean
    sql, _ = data_clean._cs_where(data_clean.DATASETS["cs_rewrite"], "review", cur)
    assert "COLLATE utf8mb4_0900_ai_ci" in sql


def test_gen_light_carries_cot_problem_text():
    """处理记录一行：思维链需复核时带上没过的校验原文（页面上鼠标移到「需复核」显示），只剩条数时给条数。"""
    from workbench.services.labeling import label_tasks as lt
    rec = dict(session_id="cs_1", turns=[{}], source=dict(needs_review=True, check_flags=["消息条数 7 条，和会话设定的 3 条差太多（最多允许差 2 条）"],
                                                          cot=dict(status="review", problems=2)))
    row = lt.gen_light(dict(n=1, time="", kind="ok", record=rec, exchange=dict(cot=dict(status="review", problems=["甲", "乙"]))))
    assert row["cot"] == "review" and row["cot_problems"] == ["甲", "乙"] and row["cot_n"] == 2 and row["flags"][0].startswith("消息条数")
    row = lt.gen_light(dict(n=2, time="", kind="ok", record=rec))
    assert row["cot_problems"] == [] and row["cot_n"] == 2


# ---------------------------------------------------------------- 启动后自动自检修复历史需复核
def test_normalize_fix_action():
    a, p = lt.normalize("cs", "fix", {})
    assert a == "fix" and p["limit"] == 0 and p["workers"] == 4
    assert [k for k, _ in lt.stages_of("cs", "fix")] == ["fix_samples", "fix_cot"]
    assert [k for k, _ in lt.stages_of("ge", "fix")] == ["fix_samples", "fix_cot"]  # GE / NAR 也先修样本
    assert lt.default_name("nar", "fix", dict(auto=True)).startswith("自修复_NAR_启动时自动_")


def test_startup_auto_fix_creates_queued_tasks(client, monkeypatch):
    """服务启动：有历史需复核的数据集自动建「自检修复」任务排队跑；没有的不建；已有排队的不重复建。"""
    from workbench.services.labeling import review_fix
    monkeypatch.setattr(review_fix, "pending", lambda ds: dict(cs=dict(samples=3, cot=2), ge=dict(samples=0, cot=4)).get(ds, dict(samples=0, cot=0)))
    st = client.store
    client.portal.call(client.svc.label_kick)
    assert wait(client, lambda: len(st.rows) == 2 and all(x["status"] == "done" for x in st.rows.values()))
    rows = sorted(st.rows.values(), key=lambda x: x["dataset"])
    assert [(x["dataset"], x["action"], x["created_by"]) for x in rows] == [("cs", "fix", "启动时自动"), ("ge", "fix", "启动时自动")]
    assert rows[0]["params"]["auto"] is True and rows[0]["name"].startswith("自修复_CS_样本3_思维链2_")


def test_startup_auto_fix_continues_existing_task(client, monkeypatch):
    """已有自检修复任务（停了 / 跑完）：在那个任务里接着修剩下的（不限条数），不另建；没有的数据集才新建。"""
    from workbench.services.labeling import review_fix
    monkeypatch.setattr(review_fix, "pending", lambda ds: dict(samples=5, cot=0) if ds in ("ge", "nar") else dict(samples=0, cot=0))
    st = client.store
    a = st.create(dataset="ge", action="fix", name="自修复_GE_10 条_1209-1000", params=dict(limit=10, workers=4, auto=False), status="cancelled",
                  stats=dict(samples=3), log=["之前的日志"], created_by="")
    client.portal.call(client.svc.label_kick)
    assert wait(client, lambda: len(st.rows) == 2 and all(x["status"] == "done" for x in st.rows.values()))
    ge = st.get(a)
    assert ge["params"]["limit"] == 0 and ge["name"] == "自修复_GE_10 条_1209-1000"
    assert "之前的日志" in ge["log"] and any("继续" in x for x in ge["log"])
    nar = [x for x in st.rows.values() if x["dataset"] == "nar"]
    assert len(nar) == 1 and nar[0]["created_by"] == "启动时自动"


def test_startup_auto_fix_off_by_pref(client, monkeypatch):
    from workbench.services.labeling import review_fix
    monkeypatch.setattr(review_fix, "pending", lambda ds: dict(samples=1, cot=1))
    client.svc.prefs["lt_auto_fix"] = False
    client.portal.call(client.svc.label_kick)
    time.sleep(0.3)
    assert not client.store.rows
