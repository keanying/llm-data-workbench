"""按任务模板生成空白标注骨架。

用法: python new_sample.py REC [--id REC_000123] [--input input.json] > sample.json
"""
import argparse
import json

from cotlib import load_json, load_templates


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--id", default=None)
    ap.add_argument("--input", default=None, help="清洗后的 input JSON 文件")
    a = ap.parse_args()
    tpl = load_templates()[a.task]
    ver = load_json(__import__("cotlib").ROOT / "templates" / "task_templates.json")["registry_version"]
    sample = {
        "sample_id": a.id or f"{a.task}_000000",
        "task_type": a.task,
        "protocol_version": f"{a.task}/{ver}",
        "input": load_json(a.input) if a.input else {},
        "reasoning_content": {
            "cot_version": "1.0",
            "template_id": tpl["template_id"],
            "steps": [
                {"no": s["no"], "key": s["key"], "name": s["name"],
                 "evidence": [], "items": [], "calc": None, "conclusion": ""}
                for s in tpl["steps"]
            ],
        },
        "content": {k: None for k in tpl["answer_schema"].get("required", [])},
        "meta": {"annotator_id": "", "reviewer_id": None, "review_status": "draft", "data_flags": []},
    }
    print(json.dumps(sample, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
