"""从代码生成《客服意图分类》：docs/客服意图分类.md（一直生成）和 docs/客服意图分类.xlsx（装了 openpyxl 才生成）。

分类表在 workbench/services/synth/cs_intents.py，「对应主题」取自 cs_expand.TOPICS 的情境。改了分类或主题后重跑：

    python docs/build_cs_intents.py            # 重新生成
    python docs/build_cs_intents.py --check    # 只检查 .md 和代码是否一致（测试里也会查）
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MD = ROOT / "docs" / "客服意图分类.md"
XLSX = ROOT / "docs" / "客服意图分类.xlsx"
HEAD = ["一级", "二级", "三级", "对应主题"]


def rows():
    """[(一级, 二级, 三级, 对应主题)]，按码表顺序。"""
    from workbench.services.synth import cs_expand as E, cs_intents as I
    gen = {}
    for t in E.TOPICS.values():
        for s in t["situations"]:
            gen.setdefault((s["l1"], s["l2"]), []).append(t["name"].split("（")[0])
    gen.setdefault(("游玩咨询", "景点讲解"), []).append("景点讲解")
    for l2 in I.LEVEL2[I.MULTI]:
        gen.setdefault((I.MULTI, l2), []).append("多意图超限" if l2 == "多意图超限" else "多意图复合")
    return [(l1, l2, "、".join(l3), "、".join(dict.fromkeys(gen.get((l1, l2), []))))
            for l1, xs in I.TAXONOMY.items() for l2, l3, _ in xs]


def markdown():
    rs = rows()
    out = ["# 客服意图分类", "",
           "> 由 `python docs/build_cs_intents.py` 从代码生成（`workbench/services/synth/cs_intents.py`），不要手改。",
           f"> 共 {len({r[0] for r in rs})} 个一级、{len(rs)} 个二级。「对应主题」是「按景区数据扩展」下拉框里会生成这个分类的主题。", "",
           "| " + " | ".join(HEAD) + " |", "|" + "---|" * len(HEAD)]
    last = None
    for l1, l2, l3, topic in rs:
        out.append(f"| {l1 if l1 != last else ''} | {l2} | {l3} | {topic} |")
        last = l1
    return "\n".join(out) + "\n"


def xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    ws = wb.active
    ws.title = "意图分类"
    ws.append(HEAD)
    start, last = 2, None
    rs = rows()
    for i, r in enumerate(rs):
        ws.append(list(r))
        if i + 1 == len(rs) or rs[i + 1][0] != r[0]:  # 一级合并单元格
            if ws.max_row > start:
                ws.merge_cells(start_row=start, end_row=ws.max_row, start_column=1, end_column=1)
            start = ws.max_row + 1
    thin = Side(style="thin", color="D9DCE3")
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="EEF0F5")
    for row in ws.iter_rows():
        for c in row:
            c.border, c.alignment = Border(top=thin, bottom=thin, left=thin, right=thin), Alignment(vertical="center", wrap_text=True)
    for col, w in zip("ABCD", (14, 16, 60, 22)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    wb.save(XLSX)


def check():
    return MD.exists() and MD.read_text(encoding="utf-8") == markdown()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="只检查 .md 和代码是否一致；不一致时退出码 1")
    a = ap.parse_args(argv)
    if a.check:
        ok = check()
        print("一致" if ok else f"{MD.name} 和代码不一致，运行 python docs/build_cs_intents.py 重新生成")
        return 0 if ok else 1
    MD.write_text(markdown(), encoding="utf-8")
    print(f"已生成 {MD.relative_to(ROOT)}")
    try:
        xlsx()
        print(f"已生成 {XLSX.relative_to(ROOT)}")
    except ImportError:
        print("没装 openpyxl，跳过 .xlsx（pip install openpyxl）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
