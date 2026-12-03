"""把审核通过的标注样本渲染成训练样本。

用法:
  python render.py annotations.jsonl -o train.jsonl [--mode inline|field] [--include-unapproved]

- 只渲染 review_status=approved 且质检全部通过的样本，其余跳过并说明原因。
- inline：思维链写进 assistant.content 的 <think>…</think>，答案在 <answer>…</answer>。
- field ：思维链放进 assistant.reasoning_content，assistant.content 只放答案 JSON。
- 输出前会用 train_sample.schema.json 再校验一遍。
"""
import argparse
import json
import sys

from cotlib import load_templates, read_samples, render_train
from validate import check_annotation, check_train


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--mode", choices=["inline", "field"], default="inline")
    ap.add_argument("--include-unapproved", action="store_true")
    a = ap.parse_args()

    templates = load_templates()
    ok = skipped = 0
    with open(a.out, "w", encoding="utf-8") as f:
        for s in read_samples(a.src):
            sid = s.get("sample_id")
            errs, _ = check_annotation(s, templates)
            if errs:
                print(f"[跳过] {sid}：质检未通过（{len(errs)} 项），先运行 validate.py 查看")
                skipped += 1
                continue
            if s["meta"]["review_status"] != "approved" and not a.include_unapproved:
                print(f"[跳过] {sid}：review_status={s['meta']['review_status']}")
                skipped += 1
                continue
            t = render_train(s, templates[s["task_type"]], a.mode)
            terrs, _ = check_train(t)
            if terrs:
                print(f"[跳过] {sid}：渲染结果不符合 train_sample.schema：{terrs[0]}")
                skipped += 1
                continue
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
            ok += 1
    print(f"完成：写出 {ok} 条，跳过 {skipped} 条 → {a.out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
