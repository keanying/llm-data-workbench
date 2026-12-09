"""生成不合格时自动补到目标条数（refill.until + 改写主流程）。"""
import json
import threading
from types import SimpleNamespace

from workbench.core import llm
from workbench.services.synth import cs_synth, refill


def _run(jobs, bad=(), fail=(), target=0, workers=3, stop=lambda: False):
    seen = []

    def one(i):
        return "failed" if i in fail else "rejected" if i in bad else "ok", i

    def handle(n, res):
        seen.append(res)
        return res[0]

    r = refill.until([(i,) for i in jobs], one, handle, target=target, workers=workers, should_stop=stop, log=lambda *a: None)
    return r, seen


def test_refill_until_target():
    r, seen = _run(list(range(1, 51)), bad={1, 2, 3, 7, 9}, target=10)  # 前面有 5 条不合格：往后补，正好 10 条成功
    assert r["ok"] == 10 and r["tried"] == 15 and r["why"] is None and r["left"] == 35
    assert sum(k == "ok" for k, _ in seen) == 10


def test_refill_runs_out_and_no_target():
    r, _ = _run(list(range(1, 8)), bad={2, 4}, target=10)  # 候选不够：全试完、不合格的各再试 2 次，说明原因
    assert r["ok"] == 5 and r["tried"] == 7 + 2 * refill.RETRIES and r["retried"] == 4 and "候选用完" in r["why"]
    r, _ = _run(list(range(1, 8)), bad={2, 4})  # 不限条数：全跑一遍
    assert r["ok"] == 5 and r["tried"] == 7 and r["why"] is None


def test_refill_safety_stops():
    r, _ = _run(list(range(1, 200)), fail=set(range(1, 200)), target=5, workers=1)  # 一直调用失败：连续 10 次就停
    assert r["tried"] == refill.FAIL_STREAK and "连续" in r["why"]
    r, _ = _run(list(range(1, 500)), bad=set(range(1, 500)), target=4, workers=2)  # 一直不合格：尝试 目标×5+20 次就停
    assert r["tried"] == refill.max_tries(4) == 40 and r["ok"] == 0 and "不合格" in r["why"]
    r, _ = _run(list(range(1, 50)), target=10, stop=lambda: True)  # 停止：不再开新的
    assert r["tried"] == 0


def test_refill_retries_rejected_when_pool_is_short():
    """候选正好等于目标条数（如 2 个景区 × 5 个主题 = 10，要 10 条）：不合格的再改写一次，第二次过了就够数。"""
    tries = {}
    lock = threading.Lock()

    def one(i):
        with lock:
            tries[i] = tries.get(i, 0) + 1
            return "rejected" if i in (3, 6) and tries[i] == 1 else "ok"

    r = refill.until([(i,) for i in range(10)], one, lambda n, k: k, target=10, workers=4, log=lambda *a: None)
    assert r["ok"] == 10 and r["retried"] == 2 and tries[3] == tries[6] == 2 and r["why"] is None


def test_refill_never_overshoots():
    """并发里只放还差的条数：全合格时不会多调用。"""
    calls = []
    lock = threading.Lock()

    def one(i):
        with lock:
            calls.append(i)
        return "ok"

    r = refill.until([(i,) for i in range(100)], one, lambda n, k: k, target=7, workers=8, log=lambda *a: None)
    assert r["ok"] == 7 and len(calls) == 7


def test_cs_rewrite_refills_rejected(tmp_path, monkeypatch):
    """改写：limit 10 通 × 1 版，前 3 通模型返回修不好的 JSON（不合格）、1 通判定不是这个景区（跳过）→ 换后面的对话补，最后成功 10 条。"""
    srcs = [dict(id=f"D{i:02d}", attraction_id=f"ctrip_{i}", attraction_name=f"景点{i}", scene="景点咨询", action="none", intent="开放时间",
                 data_type="dialog", split="train", city="某市", url="", turns=[], full="", row={}) for i in range(30)]
    picked = [(s, dict(scenic_id=f"S{i}", scenic_name=f"景区{i}"), [dict(scenic_id=f"S{i}")]) for i, s in enumerate(srcs)]
    monkeypatch.setattr(cs_synth, "select", lambda args, log: (srcs, picked[:]))
    monkeypatch.setattr(cs_synth, "OUT_ROOT", tmp_path)
    monkeypatch.setattr(cs_synth, "source_cap", lambda s: 4)
    monkeypatch.setattr(cs_synth, "plan_session", lambda *a, **k: {})
    monkeypatch.setattr(cs_synth, "build_prompt", lambda s, *a, **k: s["id"])
    monkeypatch.setattr(cs_synth, "deflect_flag", lambda rec, plan: None)
    monkeypatch.setattr(cs_synth.cot_gen, "safe_attach", lambda *a, **k: None)
    order = []

    def call_json(cfg, prompt):
        order.append(prompt)
        if len(order) <= 3:
            raise llm.JSONParseError("JSON 修不好", raw="{")
        return "{}", 0.1, {}, {"skip": len(order) == 5}

    def assemble(s, sc, v, js, cfg, rnd, plan):
        if js["skip"]:
            raise cs_synth.NotRelevant("不是在问这个景区")
        src = dict(dialogue_id=s["id"], variant=v, needs_review=False, check_flags=[], model="m", generated_at="t")
        return dict(session_id="cs_" + s["id"], visitor_id="v", scenic_id=sc["scenic_id"], scenic_name=sc["scenic_name"], start_time="t",
                    related_order_id=None, turns=[{}], end_type="正常", satisfaction_score=5, session_duration_sec=60, source=src)

    monkeypatch.setattr(cs_synth.llm, "call_json", call_json)
    monkeypatch.setattr(cs_synth, "assemble", assemble)
    monkeypatch.setattr(cs_synth, "_ic_cols", lambda g: ["", "", ""])
    prog = []
    a = SimpleNamespace(limit=10, variants=1, workers=1, seed=1, mysql=False, out=str(tmp_path / "o"), cot=False)
    st = cs_synth.run(a, {}, log=lambda *x: None, progress=lambda d, t: prog.append((d, t)))
    assert st["ok"] == 10 and st["rejected"] == 3 and st["skipped"] == 1 and st["tried"] == 14
    assert prog[-1] == (10, 10)
    got = [json.loads(x)["source"]["dialogue_id"] for x in (tmp_path / "o" / "dialogs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(got) == 10 and len(set(got)) == 10
    # 再跑一次：成功的（和跳过的，文件里记了）不再调用，不合格的会重试；还是生成 10 条新的
    order.clear()
    st = cs_synth.run(a, {}, log=lambda *x: None)
    assert st["ok"] == 10 and len(set(order) & set(got)) == 0
