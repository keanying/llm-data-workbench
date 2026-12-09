"""生成循环共用：按目标条数补着跑。

候选按优先顺序排好（已生成的先去掉），一次只放「还差几条」这么多进线程池；有一条不合格 / 跳过 / 调用失败，就从后面的候选里再取一条补上，
候选都试过了还不够，就把不合格 / 调用失败的再改写一次（每个最多再试 RETRIES 次；模型判定「不相关」跳过的不再试），
直到成功条数够了、都试完了或被停止。两道保险：
  - 连续 FAIL_STREAK 次调用失败（接口 / 网络 / 额度出问题）就停，别把候选全耗在报错上；
  - 最多尝试 目标 × TRY_FACTOR + TRY_EXTRA 次（不合格太多多半是提示词或资料有问题，停下来看日志）。
target=0 表示不限条数：候选全跑一遍（不补，也不设尝试上限，只保留连续失败的保险）。
"""
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

RETRIES = 2
RETRY_KINDS = ("rejected", "failed")
FAIL_STREAK = 10
TRY_FACTOR = 5
TRY_EXTRA = 20


def max_tries(target):
    return target * TRY_FACTOR + TRY_EXTRA if target else 0


def until(jobs, one, handle, target=0, workers=1, should_stop=lambda: False, log=print):
    """jobs：候选（元组，按优先顺序）；one(*job) 在线程里跑，返回结果；handle(n, 结果) 在本线程里依次处理（写文件 / 写库 / 统计），
    返回这一条的 kind（"ok" 才算成功，"failed" 是调用失败，其余如 rejected / skipped / cancelled）。
    返回 dict(n=处理了几条, ok=成功几条, tried=提交了几次（含重试）, retried=其中重试几次, left=没用上的候选, why=没到目标就停的原因，到了 / 没目标为 None)。"""
    target = max(0, int(target or 0))
    workers = max(1, int(workers or 1))
    cap = max_tries(target)
    st = dict(n=0, ok=0, tried=0, retried=0, streak=0, why=None)
    it = enumerate(jobs)
    again, used = deque(), {}  # 不合格 / 失败的候选（候选都试过后再试）；每个候选试了几次
    total = len(jobs) if hasattr(jobs, "__len__") else None
    with ThreadPoolExecutor(max_workers=workers) as ex:
        pending = {}

        def fill():
            while len(pending) < workers and not st["why"] and not should_stop():
                if target and st["ok"] + len(pending) >= target:
                    return
                if cap and st["tried"] >= cap:
                    st["why"] = f"已尝试 {st['tried']} 条（目标 {target} 条的 {TRY_FACTOR} 倍多），不合格 / 失败太多，先停下，看日志里的原因"
                    return
                k, j = next(it, (None, None))
                if k is None:
                    if not target or not again:  # 不限条数时不重试（全跑一遍就完）
                        return
                    k, j = again.popleft()
                    st["retried"] += 1
                st["tried"] += 1
                used[k] = used.get(k, 0) + 1
                pending[ex.submit(one, *j)] = (k, j)

        fill()
        while pending:
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for fut in finished:
                k, j = pending.pop(fut)
                st["n"] += 1
                kind = handle(st["n"], fut.result())
                if kind in RETRY_KINDS and used[k] <= RETRIES:
                    again.append((k, j))
                if kind == "ok":
                    st["ok"] += 1
                    st["streak"] = 0
                elif kind == "failed":
                    st["streak"] += 1
                    if st["streak"] >= FAIL_STREAK and not st["why"]:
                        st["why"] = f"连续 {FAIL_STREAK} 次调用失败，先停下（检查模型接口 / 网络 / 额度）"
                elif kind != "cancelled":
                    st["streak"] = 0
            fill()
    if target and st["ok"] < target and not st["why"] and not should_stop():
        st["why"] = ("范围内没有可生成的（都生成过了，或筛选条件下没有资料）" if not st["tried"]
                     else f"候选用完了（范围内能生成的都生成过了，不合格的也各重试了 {RETRIES} 次）")
    if st["why"] and target and st["ok"] < target and not should_stop():
        log(f"  只生成了 {st['ok']} / {target} 条：{st['why']}")
    return dict(n=st["n"], ok=st["ok"], tried=st["tried"], retried=st["retried"], left=(total - st["tried"] + st["retried"]) if total is not None else None,
                why=st["why"])
