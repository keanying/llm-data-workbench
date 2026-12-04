"""标准 JSON → 微调样本（对话格式）。只渲染质检通过的；训练样本不手写，换平台只要重新渲染。

    python scripts/render.py 审核通过.jsonl -o train.jsonl                    # 默认 think：<think>感知 + 五步推理</think><answer>结果</answer>
    python scripts/render.py 审核通过.jsonl -o train.jsonl --style split      # 方舟 / DeepSeek：reasoning_content 单独一个字段
    python scripts/render.py 审核通过.jsonl -o train.jsonl --format swift     # ms-swift / LLaMA-Factory：<image> 占位 + images 列表
    python scripts/render.py 审核通过.jsonl -o train.jsonl --format sharegpt  # ShareGPT：{system, conversations[{from, value}], images}
    python scripts/render.py 审核通过.jsonl -o train.jsonl --format alpaca    # Alpaca：{system, instruction, input, output, images}
    python scripts/render.py 审核通过.jsonl -o train.jsonl --bbox abs         # Qwen2.5-VL 等像素坐标模型：bbox 换算成像素

跳过：校验不通过的、quality.needs_review = true 的、meta.review_status 为 rejected 的（--include-review 连需复核的一起出，只用于试训）。
REC 的 think / split 按《CoT 标注协议 v1.2》的 inline / field 渲染。
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 从任何目录运行都能找到 _common / ailabel

from _common import read_samples, standard


def main(argv=None):
    ap = argparse.ArgumentParser(description="标准 JSON → 微调样本")
    ap.add_argument("files", nargs="+", help=".json / .jsonl")
    ap.add_argument("-o", "--out", required=True, help="输出 .jsonl")
    ap.add_argument("--style", choices=["think", "split", "json"], default="think",
                    help="think（默认，LLaMA-Factory / ms-swift / 百炼）、split（方舟 / DeepSeek）、json（评测、程序解析，不用于训练）")
    ap.add_argument("--format", choices=["messages", "swift", "sharegpt", "alpaca"], default="messages",
                    help="messages：OpenAI / 方舟 content parts；swift：ms-swift / LLaMA-Factory；sharegpt / alpaca：LLaMA-Factory 的两种数据格式（都用 think）")
    ap.add_argument("--bbox", choices=["norm", "abs"], default="norm", help="norm：0~1000（Qwen3-VL、豆包）；abs：像素坐标（要 media.width / height）")
    ap.add_argument("--no-audio", action="store_true", help="不附音频文件，只用转写（目标模型不能听音频时）")
    ap.add_argument("--include-review", action="store_true", help="需复核的也渲染（只用于试训）")
    a = ap.parse_args(argv)
    if a.format != "messages" and a.style != "think":
        ap.error(f"{a.format} 格式只支持 think（思维链写在 assistant 回复里）")

    rows, skipped = [], []
    for f in a.files:
        for x in read_samples(f):
            sid = x.get("sample_id")
            probs = standard.validate(x) if x.get("schema") == standard.SCHEMA_VERSION else [f"schema 不是 {standard.SCHEMA_VERSION}"]
            if probs:
                skipped.append(f"{sid}：校验不通过（{probs[0]}…）")
                continue
            if (x.get("quality") or {}).get("needs_review") and not a.include_review:
                skipped.append(f"{sid}：需复核")
                continue
            if (x.get("meta") or {}).get("review_status") == "rejected":
                skipped.append(f"{sid}：审核退回")
                continue
            if a.format == "sharegpt":
                row = standard.to_sharegpt(x, audio=not a.no_audio, bbox=a.bbox)
            elif a.format == "alpaca":
                row = standard.to_alpaca(x, audio=not a.no_audio, bbox=a.bbox)
            elif a.format == "swift":
                row = standard.to_swift(x, a.style, audio=not a.no_audio, bbox=a.bbox)
            else:
                row = standard.to_sft(x, a.style, audio=not a.no_audio, bbox=a.bbox)
            rows.append(json.dumps(row, ensure_ascii=False) + "\n")
    Path(a.out).write_text("".join(rows), encoding="utf-8")
    print(f"完成：写出 {len(rows)} 条 → {a.out}" + (f"；跳过 {len(skipped)} 条" if skipped else ""))
    for s in skipped:
        print("   -", s)
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
