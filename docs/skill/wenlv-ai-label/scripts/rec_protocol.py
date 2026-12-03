"""REC 票务组合推荐：《文旅 CoT 数据标注协议 v1.2（修订 1.2.1）》格式的工具（协议标注样本 / 训练样本，不是 ai-label/2.0 标准 JSON）。

    python scripts/rec_protocol.py check 协议标注样本.jsonl          # 三层质检（--train 质检训练样本）
    python scripts/rec_protocol.py render 审核通过.jsonl -o train.jsonl --mode inline|field
    python scripts/rec_protocol.py clean 原始请求.json --truncated 1137004 -o input.json
    python scripts/rec_protocol.py new REC --input input.json --id REC_000123 -o sample.json
    python scripts/rec_protocol.py from-standard REC标准JSON.json -o 协议标注样本.json   # ai-label/2.0 → 协议格式

协议全文见 references/rec_protocol.md。ai-label/2.0 的 REC 样本直接用 scripts/validate.py，会自动跑这里的三层质检。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 从任何目录运行都能找到 _common / ailabel

from _common import emit, read_samples
from ailabel import cot


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["from-standard"]:
        ap = argparse.ArgumentParser(prog="rec_protocol.py from-standard", description="ai-label/2.0 的 REC 标准 JSON → 协议 v1.2 标注样本")
        ap.add_argument("src")
        ap.add_argument("-o", "--out")
        a = ap.parse_args(argv[1:])
        xs = [cot.from_standard(x) for x in read_samples(a.src) if x.get("task") == "REC"]
        if not xs:
            raise SystemExit("文件里没有 REC 的标准 JSON")
        emit(xs[0] if len(xs) == 1 else xs, a.out)
        return 0
    return cot.main(argv)


if __name__ == "__main__":
    sys.exit(main())
