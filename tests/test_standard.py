"""AI 标注输出标准（ai-label/1.0）：五个数据集的样例都要通过 Schema 和通用规则；思维链结构、微调样本结构五个任务完全一样。

    python -m pytest -q tests
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.services.labeling import standard  # noqa: E402

EXAMPLES = json.loads((ROOT / "docs" / "样例" / "标准JSON_五个数据集.json").read_text(encoding="utf-8"))


def test_examples_cover_all_tasks_and_validate():
    assert sorted(x["task"] for x in EXAMPLES) == sorted(standard.TASK_NAME)
    for x in EXAMPLES:
        assert standard.validate(x) == [], (x["task"], standard.validate(x))


def test_same_reasoning_shape_for_every_task():
    for x in EXAMPLES:
        steps = x["reasoning"]["steps"]
        assert [s["stage"] for s in steps] == standard.STAGES
        assert all(set(s) == {"no", "stage", "title", "content", "evidence"} for s in steps)
        assert set(x) == {"schema", "sample_id", "task", "task_name", "input", "reasoning", "output", "quality", "meta"}


def test_sft_same_structure_for_every_task():
    for x in EXAMPLES:
        sft = standard.to_sft(x)
        assert [m["role"] for m in sft["messages"]] == ["system", "user", "assistant"]
        ans = json.loads(sft["messages"][2]["content"])
        assert set(ans) == {"reasoning", "output"} and ans["reasoning"]["steps"][4]["stage"] == "结论"
        assert "quality" not in ans and "meta" not in ans


def test_validate_catches_broken_chain():
    x = json.loads(json.dumps(EXAMPLES[0]))
    x["reasoning"]["steps"] = x["reasoning"]["steps"][:4]
    x["reasoning"]["summary"] = "太短"
    p = standard.validate(x)
    assert any("阶段" in s for s in p) and any("80~200" in s for s in p)
