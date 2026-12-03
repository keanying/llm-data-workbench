"""质检 ai-label/2.0 标准 JSON：Schema（含各数据集 raw 的真实字段）+ 通用规则 + 多模态规则 MM1~MM7 + 任务规则。

    python scripts/validate.py 样本.json                      # 单条或数组
    python scripts/validate.py 一批.jsonl 另一批.jsonl         # 多个文件一起查（sample_id 跨文件不能重复）
    python scripts/validate.py 一批.jsonl --write 一批.checked.jsonl   # 另存一份：quality 按质检结果填好

有 FAIL 时退出码为 1，可以直接接进流水线。REC 自动跑《CoT 标注协议 v1.2》的三层质检（问题前缀 REC）。
"""
import argparse
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 从任何目录运行都能找到 _common / ailabel

from _common import read_samples, standard, write_samples

# 脚本查不了、要人看的（审核时逐条过）
MANUAL = {
    "IMG": "视觉特征是否真在 bbox 框住的位置；排除理由是否只用图中能看到的东西",
    "CS": "意图拆分 / 不拆是否符合 T2-多意图拆分(2)；回复里的价格、时间、政策是否都能在对话里找到",
    "GE": "错误点的严重度是否选对；not_judged 是否真的是知识库没有的说法",
    "SEN": "实体是否归到对的子类；极性是否只看文字、没被评分带偏",
    "NAR": "风格是否由画像推出（出游客群优先）；正文有没有知识库外的说法",
    "REC": "痛点提炼是否合理；客群、痛点系数是否选对；话术里的权益、事实是否超出输入",
    "PRI": "命中的规则分支是否正确；停标上报时缺失口径是否列全",
}


def fill_quality(std, problems):
    """按质检结果填 quality：checks = MM1~MM7 逐条 + 总体；needs_review = 有问题；flags = 问题清单（最多 30 条）。"""
    std["quality"] = {"needs_review": bool(problems),
                      "checks": [{"rule": "标准 JSON 校验（Schema + 通用规则 + MM1~MM7 + 任务规则）", "pass": not problems}] + standard.mm_checks(std),
                      "flags": problems[:30]}
    return std


def main(argv=None):
    ap = argparse.ArgumentParser(description="质检 ai-label/2.0 标准 JSON（七个数据集）")
    ap.add_argument("files", nargs="+", help=".json（单条或数组）/ .jsonl")
    ap.add_argument("--write", metavar="OUT", help="把所有样本另存到 OUT（.json / .jsonl），quality 按质检结果填好")
    ap.add_argument("-q", "--quiet", action="store_true", help="只打印 FAIL 的样本")
    a = ap.parse_args(argv)

    samples, seen, dup = [], Counter(), []
    for f in a.files:
        for x in read_samples(f):
            sid = x.get("sample_id") if isinstance(x, dict) else None
            seen[sid] += 1
            if seen[sid] == 2:
                dup.append(sid)
            samples.append(x)
    stat = Counter()
    for x in samples:
        if not isinstance(x, dict):
            print("[FAIL] （不是 JSON 对象）")
            stat["FAIL"] += 1
            continue
        if x.get("schema") != standard.SCHEMA_VERSION:
            probs = [f"schema 应为「{standard.SCHEMA_VERSION}」，现在是「{x.get('schema')}」（协议 v1.2 格式的 REC 标注样本用 scripts/rec_protocol.py check）"]
        else:
            try:
                probs = standard.validate(x)
            except Exception as e:  # noqa: BLE001  结构坏到校验跑不下去
                probs = [f"结构错误，校验无法继续：{type(e).__name__}: {e}"]
        if x.get("sample_id") in dup:
            probs.append(f"sample_id「{x.get('sample_id')}」重复")
        ok = not probs
        stat["PASS" if ok else "FAIL"] += 1
        stat[(x.get("task"), ok)] += 1
        if not ok or not a.quiet:
            print(f"[{'PASS' if ok else 'FAIL'}] {x.get('task')} {x.get('sample_id')}")
            for p in probs:
                print("   ✗", p)
        if a.write and x.get("schema") == standard.SCHEMA_VERSION:
            try:
                fill_quality(x, probs)
            except Exception:  # noqa: BLE001
                pass
    tasks = sorted({t for t, _ in (k for k in stat if isinstance(k, tuple))}, key=lambda t: (t not in standard.TASK_NAME, str(t)))
    print(f"\n共 {len(samples)} 条：通过 {stat['PASS']}，不通过 {stat['FAIL']}"
          + ("（" + "；".join(f"{t} {stat[(t, True)]}/{stat[(t, True)] + stat[(t, False)]}" for t in tasks) + "）" if tasks else ""))
    for t in tasks:
        if t in MANUAL:
            print(f"  {t} 脚本查不了、审核时要人看：{MANUAL[t]}")
    if a.write:
        write_samples(a.write, samples)
        print(f"已另存 → {a.write}")
    return 1 if stat["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
