"""构建 skill「wenlv-ai-label」（七个数据集的 ai-label/2.0 多模态思维链标注）：从工作台同步代码、Schema、样例，再打包成 .skill（REC 协议 skill cot-annotation-protocol 一起打包）。

skill 给客户同事独立使用：不装工作台，只要 Python 3.9+ 和 jsonschema。校验、渲染不另写一套，直接用工作台的
standard.py / cot.py / sen_codes.py / cs_intents.py，只改导入和文件路径（生成到 scripts/ailabel/，文件头标明「不要手改」）。

    python docs/skill/build_wenlv_skill.py            # 同步 + 打包（改了工作台的规则、Schema、样例后跑一次）
    python docs/skill/build_wenlv_skill.py --check    # 只检查 skill 是否和工作台一致（测试里也会查）

手写、不由本脚本生成的：SKILL.md、references/ 下除 codebook.md 和 rec_protocol.md 以外的文件、scripts/ 下的命令行脚本。
"""
import argparse
import functools
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = "wenlv-ai-label"
SKILL = HERE / NAME
sys.path.insert(0, str(ROOT))

GEN_HEAD = "# 由 docs/skill/build_wenlv_skill.py 从工作台 {src} 生成，不要手改：改工作台的原文件后重新构建。\n"
# 工作台模块 → skill 里的模块：(源文件, [(原文, 替换[, 次数]) …])；每处替换必须命中规定的次数（默认 1），源码改了对不上就构建失败
LIB = {
    "standard.py": ("workbench/services/labeling/standard.py", [
        ("from workbench.config import ROOT\nfrom workbench.services.labeling import sen_codes\nfrom workbench.services.synth import cs_intents\n",
         "from ._root import ROOT\nfrom . import sen_codes\nfrom . import cs_intents\n"),
        ('SCHEMA_FILE = ROOT / "docs" / "schema" / "ai_label.schema.json"', 'SCHEMA_FILE = ROOT / "schemas" / "ai_label.schema.json"'),
        ("from workbench.services.labeling import cot\n", "from . import cot\n", 4),  # 函数里的晚导入
    ]),
    "cot.py": ("workbench/services/labeling/cot.py", [
        ("from workbench.config import ROOT\n", "from ._root import ROOT\n"),
        ('COT_DIR = ROOT / "docs" / "schema" / "cot"', 'COT_DIR = ROOT / "schemas" / "cot"'),
    ]),
    "sen_codes.py": ("workbench/services/labeling/sen_codes.py", []),
    "cs_intents.py": ("workbench/services/synth/cs_intents.py", [
        ("        from workbench.services.synth import cs_expand  # 晚导入：cs_expand 依赖 cs_synth，cs_synth 依赖这里\n"
         "        return cs_expand.classify_plan(g.get(\"topic\"), g.get(\"situation\"), g.get(\"topic_name\"))\n",
         "        raise NotImplementedError(\"按生成计划推分类要在工作台里做（skill 不含生成层）\")\n"),
    ]),
}
COPIES = {  # skill 里的路径 ← 工作台的路径（原样复制）
    "schemas/ai_label.schema.json": "docs/schema/ai_label.schema.json",
    "schemas/cot/annotation_sample.schema.json": "docs/schema/cot/annotation_sample.schema.json",
    "schemas/cot/train_sample.schema.json": "docs/schema/cot/train_sample.schema.json",
    "schemas/cot/task_templates.json": "docs/schema/cot/task_templates.json",
    "references/rec_protocol.md": "docs/skill/cot-annotation-protocol/references/protocol.md",
    "references/client_pending.md": "docs/客户口径待确认.md",
}
TASKS = ["IMG", "CS", "GE", "SEN", "NAR", "REC", "PRI"]
SAMPLES = ROOT / "docs" / "样例" / "标准JSON_七个数据集.json"


def _lib(name):
    src, reps = LIB[name]
    text = (ROOT / src).read_text(encoding="utf-8")
    for a, b, *want in reps:
        n, want = text.count(a), (want or [1])[0]
        if n != want:
            raise SystemExit(f"构建失败：{src} 里「{a.strip()[:60]}」出现 {n} 次（应为 {want} 次），工作台代码改过，更新 LIB 里的替换规则")
        text = text.replace(a, b)
    bad = [ln.strip() for ln in text.splitlines() if "import" in ln and "workbench" in ln]
    if bad:
        raise SystemExit(f"构建失败：{src} 还有对工作台的导入：{bad}")
    return GEN_HEAD.format(src=src) + text


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def _blank(v):
    """样例 output → 空白模板：字符串 ""、数字 / 布尔 null、列表保留 1 个空白元素（说明元素结构）。"""
    if isinstance(v, dict):
        return {k: _blank(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_blank(v[0])] if v and isinstance(v[0], dict) else []
    if isinstance(v, str):
        return ""
    return None


def _merge(a, b):
    """两个空白模板合并：对象取字段并集（保持先后顺序），其余取第一个。"""
    if isinstance(a, dict) and isinstance(b, dict):
        out = dict(a)
        for k, v in b.items():
            out[k] = _merge(a[k], v) if k in a else v
        return out
    if isinstance(a, list) and isinstance(b, list) and a and b:
        return [_merge(a[0], b[0])]
    return a if a not in ([], None) else b


def _codebook(standard, cs_intents, sen_codes, samples):
    """references/codebook.md：码表、五步含义、output 字段，全部从代码 / 样例生成，和校验用的是同一份。"""
    L = ["# 码表与字段速查（自动生成）", "",
         "> 由 `docs/skill/build_wenlv_skill.py` 从工作台代码和样例生成，和 `scripts/validate.py` 用的是同一份规则，不要手改。", "",
         "## 七个数据集", "", "| 代码 | 名称 | 数据集 | raw 主键（= meta.source_record_id） | 样例 |", "|---|---|---|---|---|"]
    for t in TASKS:
        n = sum(1 for x in samples if x["task"] == t)
        L.append(f"| {t} | {standard.TASK_NAME[t]} | `{standard.DATASET[t]}` | " + ("`comment_uk`（raw 不带，按 scenic_id、channel、work_id、comment_id 算 md5）" if t == "SEN" else f"`{standard.RAW_ID[t]}`") + f" | `examples/{t}.json`（{n} 条） |")
    L += ["", "## 五步推理在各数据集的含义", "",
          "阶段固定为 " + " → ".join(standard.STAGES) + "，`stage` 必须逐字写这五个词；`title` 写本步做什么。", "",
          "| 数据集 | " + " | ".join(f"{i}. {s}" for i, s in enumerate(standard.STAGES, 1)) + " |", "|---|" + "---|" * 5]
    for t in TASKS:
        L.append(f"| {t} | " + " | ".join(standard.STAGE_HINT[t]) + " |")
    L += ["", "## 多模态规则 MM1~MM7（validate 报错前缀）", "", "| 编号 | 规则 |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in standard.MM_RULES.items()]
    L += ["", "## 感知", "",
          f"- 图片 bbox：`[x1, y1, x2, y2]` 整数，按宽高归一化到 0~{standard.BBOX_SCALE}，左上角为原点；整图属性写 `{{\"whole\": true}}`。",
          "- 音频转写 / 语音 / 卡片：`{\"char\": [开始, 结束]}`（Python 切片，左闭右开），`quote` 必须和原文逐字一致；整段属性写 `{\"whole\": true}`。",
          "- `clarity`：清晰 / 模糊 / 推测。",
          "- IMG 可验证视觉特征（选中结果至少 2 条带 bbox）：" + "、".join(sorted(standard.IMG_VERIFIABLE)) + "。",
          "- 感知和推理里不能出现的断言词（正则）：`" + standard.ASSERT_RE.pattern + "`。", "",
          "## CS 意图分类表（一级 → 二级：三级）", "",
          "整段 `intent_class`：1 个诉求 = 它的一级 / 二级；2~3 个 = 多意图复合 / N 个诉求；超过 3 个 = 多意图复合 / 多意图超限（只留前 3 个）；"
          "没有诉求 = 无业务意图 / 纯情绪·催单·辱骂·闲聊。每个诉求的 `category` / `subcategory` 只能用下表一级、二级（不能用多意图复合、无业务意图）。", "",
          "| 一级 | 二级 | 三级（问法示例） | 景区资料能答 |", "|---|---|---|---|"]
    for l1, xs in cs_intents.TAXONOMY.items():
        for l2, l3, facts in xs:
            L.append(f"| {l1} | {l2} | {'、'.join(l3)} | {'是' if facts else '否（只能引导到现场 / 转人工）'} |")
    L += ["", "## SEN 码表（客户实体标签表 + 评价维度表）", "",
          "`entities[].type / subtype` 只能取实体标签表（标「本期暂不涉及」的不标），`feedbacks[].dim1 / dim2 / dim3` 只能取评价维度表里的组合；"
          "识别关键词只是提示，不当答案。", ""]
    L += [ln.replace("### ", "#### ") for ln in sen_codes.markdown().splitlines()]
    L += ["", "## output 字段模板（取自样例，空白处按 references/<代码>.md 填）", ""]
    for t in TASKS:
        tpl = functools.reduce(_merge, [_blank(s["output"]) for s in samples if s["task"] == t])
        L += [f"### {t} {standard.TASK_NAME[t]}", "", "```json", json.dumps(tpl, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(L).rstrip() + "\n"


def build_files():
    """skill 里所有生成文件：{相对路径: 内容}。"""
    files = {f"scripts/ailabel/{k}": _lib(k) for k in LIB}
    files["scripts/ailabel/_root.py"] = (GEN_HEAD.format(src="（skill 根目录定位）")
                                         + "from pathlib import Path\n\nROOT = Path(__file__).resolve().parents[2]  # skill 根目录：schemas/ 在这下面\n")
    files["scripts/ailabel/__init__.py"] = GEN_HEAD.format(src="workbench/services/labeling") + '"""ai-label/2.0 校验与渲染（工作台同一套代码）。"""\n'
    for dst, src in COPIES.items():
        files[dst] = (ROOT / src).read_text(encoding="utf-8")

    from workbench.services.labeling import standard
    from workbench.services.labeling import sen_codes
    from workbench.services.synth import cs_intents
    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
    for t in TASKS:
        xs = [x for x in samples if x["task"] == t]
        files[f"examples/{t}.json"] = _dump(xs)
        files[f"examples/{t}.think.jsonl"] = "".join(json.dumps(standard.to_sft(x, "think"), ensure_ascii=False) + "\n" for x in xs)
    files["references/codebook.md"] = _codebook(standard, cs_intents, sen_codes, samples)
    return files


PACKED = [NAME, "cot-annotation-protocol"]  # 一起打包、一起检查的 skill（REC 协议 skill 是手写的，只打包）


def _files(name):
    d = HERE / name
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def _pack(name):
    """打包 docs/skill/<name>.skill（zip，目录名为 skill 名；不含 __pycache__）。时间戳固定，内容不变时包也不变。"""
    files = _files(name)
    with zipfile.ZipFile(HERE / f"{name}.skill", "w", zipfile.ZIP_DEFLATED) as z:
        for k, data in files.items():
            info = zipfile.ZipInfo(f"{name}/{k}", date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return len(files)


def check():
    """不一致的文件：生成文件和工作台不同、.skill 包和目录不同。空 = 一致。"""
    bad = [k for k, v in build_files().items() if not (SKILL / k).exists() or (SKILL / k).read_text(encoding="utf-8") != v]
    for name in PACKED:
        pack = HERE / f"{name}.skill"
        if not pack.exists():
            bad.append(pack.name)
            continue
        with zipfile.ZipFile(pack) as z:
            packed = {n[len(name) + 1:]: z.read(n) for n in z.namelist() if not n.endswith("/")}
        disk = _files(name)
        bad += [f"{pack.name}:{k}" for k in sorted(set(packed) | set(disk)) if packed.get(k) != disk.get(k)]
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="只检查，不写文件；不一致时退出码 1")
    a = ap.parse_args(argv)
    if a.check:
        bad = check()
        print("skill 与工作台一致" if not bad else "不一致（跑 python docs/skill/build_wenlv_skill.py 重新构建）：\n  " + "\n  ".join(bad))
        return 1 if bad else 0
    files = build_files()
    for k, v in files.items():
        p = SKILL / k
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists() or p.read_text(encoding="utf-8") != v:
            p.write_text(v, encoding="utf-8")
            print("写入", k)
    for name in PACKED:
        print(f"已打包 docs/skill/{name}.skill（{_pack(name)} 个文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
