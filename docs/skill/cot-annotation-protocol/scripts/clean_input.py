"""REC 原始请求 → 清洗后的 input（协议 5.1）。

用法: python clean_input.py raw.json [--truncated 1137004,1405830] > input.json

- 产品说明只做格式清洗：去 HTML 实体、合并空白、去中文标点两侧空格、去重复标签；不改字词、不补标点、不改编号。
- trigger_product / travel_date 没有填 null；已购订单统一为 purchased_products，缺失为 []。
- --truncated：说明被截断的产品编号（ticket_id，没有票 ID 的用 product_id），加 desc_truncated: true。
- 缺失字段会在 stderr 提示，记得写进 meta.data_flags（字段缺失 / 说明截断）。
"""
import argparse
import json
import sys

from cotlib import clean_rec_input, load_json


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw")
    ap.add_argument("--truncated", default="", help="说明被截断的产品编号，逗号分隔")
    a = ap.parse_args()
    raw = load_json(a.raw)
    inp = clean_rec_input(raw, [x for x in a.truncated.split(",") if x.strip()])
    if not (raw.get("purchased_products") or raw.get("purchased_orders")):
        print("! purchased_products 原始数据未提供，已填 []；请在 data_flags 上报「字段缺失」", file=sys.stderr)
    for k in ("trigger_product", "travel_date"):
        if raw.get(k) is None:
            print(f"! {k} 未提供，已填 null；请在 data_flags 上报「字段缺失」", file=sys.stderr)
    print(json.dumps(inp, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
