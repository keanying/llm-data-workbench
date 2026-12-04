"""docs/skill/wenlv-ai-label：给客户同事用的七个数据集标注 skill。

- 和工作台一致：复制进 skill 的代码、Schema、样例、码表和工作台同步，两个 .skill 包和目录一致（build_wenlv_skill.py --check）；
- 独立可用：脚本在无关目录、隔离模式（python -I，不带工作台路径）下运行，不加载工作台模块；
- 脚本行为：样例全部通过、改坏的拦住、骨架结构正确、字符区间按原文补回、渲染结果和工作台一致、REC 协议转换通过。

    python -m pytest -q tests
"""
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "docs" / "skill"
SKILL = SKILL_DIR / "wenlv-ai-label"
SCRIPTS = SKILL / "scripts"
TASKS = ["IMG", "CS", "GE", "SEN", "NAR", "REC", "PRI"]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SKILL_DIR))


def run(script, *args, cwd):
    """隔离模式运行 skill 脚本（不带工作台路径、不读用户 site-packages 以外的东西），返回 (退出码, 输出)。"""
    p = subprocess.run([sys.executable, "-I", str(SCRIPTS / script), *map(str, args)], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, p.stdout + p.stderr


def examples(task):
    return json.loads((SKILL / "examples" / f"{task}.json").read_text(encoding="utf-8"))


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def test_in_sync_with_workbench():
    import build_wenlv_skill
    assert build_wenlv_skill.check() == []


def test_no_workbench_import(tmp_path):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from ailabel import standard, cot, cs_intents; "
            "print([m for m in sys.modules if m.split('.')[0] == 'workbench'])")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(SCRIPTS)], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0 and out.stdout.strip() == "[]", out.stdout + out.stderr


def test_skill_md_and_references():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
    assert m and m.group(1) == "wenlv-ai-label" and all(t in m.group(2) for t in TASKS)
    for t in TASKS:
        assert (SKILL / "references" / f"{t}.md").exists() and examples(t)
    for rel in re.findall(r"`((?:references|scripts|schemas|examples)/[^`<>*…]+?)`", text):
        assert (SKILL / rel.split()[0]).exists(), rel
    old = (SKILL_DIR / "cot-annotation-protocol" / "SKILL.md").read_text(encoding="utf-8")
    assert "wenlv-ai-label" in re.search(r"description: (.+)", old).group(1)  # 旧 skill 只管 REC 协议格式，指向新 skill


def test_validate_examples_and_broken(tmp_path):
    files = [SKILL / "examples" / f"{t}.json" for t in TASKS]
    code, out = run("validate.py", *files, "-q", cwd=tmp_path)
    assert code == 0, out
    assert "共 19 条：通过 19，不通过 0" in out
    bad = examples("CS")[1]
    bad["perception"][2]["quote"] = "原文里没有这句"
    bad["reasoning"]["steps"][0]["evidence"] = []
    code, out = run("validate.py", write_json(tmp_path / "bad.json", bad), "--write", tmp_path / "bad.checked.json", cwd=tmp_path)
    assert code == 1 and "MM3 感知 p3" in out and "MM5 第 1 步" in out
    q = json.loads((tmp_path / "bad.checked.json").read_text(encoding="utf-8"))["quality"]
    assert q["needs_review"] and q["checks"][0]["pass"] is False and any(f.startswith("MM5") for f in q["flags"])
    code, out = run("validate.py", files[0], files[0], cwd=tmp_path)  # 同一批文件读两遍：sample_id 重复
    assert code == 1 and "重复" in out


@pytest.mark.parametrize("task", TASKS)
def test_new_sample_skeleton(task, tmp_path):
    xs = examples(task)
    raw = write_json(tmp_path / "raw.json", [x["raw"] for x in xs])
    pre = write_json(tmp_path / "pre.json", xs[0]["prelabel"]) if task == "IMG" else None
    code, out = run("new_sample.py", task, "--raw", raw, *(["--prelabel", pre] if pre else []), "--annotator", "A01", "-o", tmp_path / "new.jsonl", cwd=tmp_path)
    assert code == 0, out
    news = [json.loads(x) for x in (tmp_path / "new.jsonl").read_text(encoding="utf-8").splitlines()]
    sys.path.insert(0, str(SCRIPTS))
    from ailabel import standard
    for x, n in zip(xs, news):
        if "demo" not in x["sample_id"]:  # REC / PRI 的产品文档示例 ID 是手工起的，其余按规则 <前缀>l_<主键>_v1
            assert n["sample_id"] == x["sample_id"]
        assert (n["raw"], n["raw_hidden"], n["modalities"]) == (x["raw"], x["raw_hidden"], x["modalities"])
        assert [(m["id"], m["type"], m["url_path"], m["text_path"]) for m in n["media"]] == \
               [(m["id"], m["type"], m["url_path"], m["text_path"]) for m in x["media"]]
        assert [s["stage"] for s in n["reasoning"]["steps"]] == standard.STAGES
        assert set(x["output"]) <= set(n["output"]) and n["meta"]["annotator_id"] == "A01"
        if task == "IMG":
            assert n["prelabel"] == xs[0]["prelabel"]  # 命令行给的候选
        # 骨架只缺内容：raw / meta / 媒体索引 / 模态都没有问题
        probs = standard.validate(n)
        assert probs and not [p for p in probs if p.startswith(("raw", "meta", "media", "modalities", "MM1", "prelabel"))], probs


def test_fill_char_restores_regions(tmp_path):
    xs = examples("CS") + examples("GE")
    stripped = copy.deepcopy(xs)
    for x in stripped:
        for p in x["perception"]:
            if "char" in p["region"]:
                p["region"] = {"whole": True}
    f = write_json(tmp_path / "s.json", stripped)
    code, out = run("fill_char.py", f, cwd=tmp_path)
    assert code == 0, out
    assert json.loads(f.read_text(encoding="utf-8")) == xs
    stripped[0]["perception"][0]["quote"] = "卡片里没有这段"
    code, out = run("fill_char.py", write_json(tmp_path / "bad.json", stripped[:1]), cwd=tmp_path)
    assert code == 1 and "找不到" in out


def test_render(tmp_path):
    files = [SKILL / "examples" / f"{t}.json" for t in TASKS]
    code, out = run("render.py", *files, "-o", tmp_path / "t.jsonl", cwd=tmp_path)
    assert code == 0 and "跳过 1 条" in out and "需复核" in out, out  # SEN 疑似串景区那条是需复核
    got = [json.loads(x) for x in (tmp_path / "t.jsonl").read_text(encoding="utf-8").splitlines()]
    want = [json.loads(x) for t in TASKS for x in (SKILL / "examples" / f"{t}.think.jsonl").read_text(encoding="utf-8").splitlines()]
    review = {x["sample_id"] for t in TASKS for x in examples(t) if x["quality"]["needs_review"]}
    assert got == [w for w in want if w["id"] not in review]
    from workbench.services.labeling import standard  # 和工作台导出逐字一致
    assert got[0] == json.loads(json.dumps(standard.to_sft(examples("IMG")[0], "think"), ensure_ascii=False))
    code, out = run("render.py", files[1], "-o", tmp_path / "s.jsonl", "--format", "swift", cwd=tmp_path)
    row = json.loads((tmp_path / "s.jsonl").read_text(encoding="utf-8").splitlines()[1])
    assert code == 0 and "<image>" in row["messages"][1]["content"] and row["images"]
    code, out = run("render.py", files[0], "-o", tmp_path / "a.jsonl", "--style", "split", "--bbox", "abs", cwd=tmp_path)
    asst = json.loads((tmp_path / "a.jsonl").read_text(encoding="utf-8").splitlines()[0])["messages"][2]
    assert code == 0 and asst["reasoning_content"].startswith("【感知】") and "<think>" not in asst["content"]
    code, out = run("render.py", files[0], "-o", tmp_path / "x.jsonl", "--format", "swift", "--style", "split", cwd=tmp_path)
    assert code == 2


def test_rec_protocol(tmp_path):
    code, out = run("rec_protocol.py", "from-standard", SKILL / "examples" / "REC.json", "-o", tmp_path / "p.json", cwd=tmp_path)
    assert code == 0, out
    code, out = run("rec_protocol.py", "check", tmp_path / "p.json", cwd=tmp_path)
    assert code == 0 and out.count("[PASS]") == 3, out
