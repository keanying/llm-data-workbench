"""按 quote 自动补字符区间：音频转写 / 语音 / 卡片的感知只要写 quote（逐字摘抄原文），region.char 由脚本在原文里定位。

    python scripts/fill_char.py 样本.json                 # 直接改写原文件
    python scripts/fill_char.py 一批.jsonl -o 补好.jsonl

规则：感知有 quote、媒体有 text_path，就把 region 改成 {"char": [开始, 结束]}（原有的 time 保留）；
同一媒体里同一句话出现多次时，按感知顺序往后找。找不到的打印出来（quote 要和原文逐字一致，标点、空格也算）。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # 从任何目录运行都能找到 _common / ailabel

from _common import read_samples, standard, write_samples


def fill(std):
    """返回 (改了几条, 找不到的说明列表)。"""
    media = {m.get("id"): m for m in std.get("media") or []}
    cursor, changed, missing = {}, 0, []
    for p in std.get("perception") or []:
        m, q = media.get(p.get("media")), p.get("quote")
        if not (m and m.get("text_path") and q):
            continue
        text = standard.media_text(std, m)
        start = cursor.get(m["id"], 0)
        try:
            c = standard.locate(text, q, start)
        except ValueError:
            try:
                c = standard.locate(text, q)
            except ValueError:
                missing.append(f"{std.get('sample_id')} 感知 {p.get('id')}：「{q}」在 {m['text_path']} 里找不到")
                continue
        cursor[m["id"]] = c[1]
        region = {k: v for k, v in (p.get("region") or {}).items() if k == "time"}
        region["char"] = c
        if p.get("region") != region:
            p["region"] = region
            changed += 1
    return changed, missing


def main(argv=None):
    ap = argparse.ArgumentParser(description="按 quote 自动补感知的字符区间")
    ap.add_argument("file", help=".json / .jsonl")
    ap.add_argument("-o", "--out", help="输出文件；不给就改写原文件")
    a = ap.parse_args(argv)
    samples = read_samples(a.file)
    total, miss = 0, []
    for s in samples:
        n, m = fill(s)
        total += n
        miss += m
    write_samples(a.out or a.file, samples)
    print(f"补了 {total} 条字符区间 → {a.out or a.file}")
    for m in miss:
        print("   ✗", m)
    return 1 if miss else 0


if __name__ == "__main__":
    sys.exit(main())
