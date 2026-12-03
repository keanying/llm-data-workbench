"""命令行脚本共用：找到 ailabel 包、读写样本文件（.json 单条 / 数组，.jsonl 一行一条）。"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
for _s in (sys.stdout, sys.stderr):  # Windows 控制台默认 GBK，中文和 ✗ 会报错
    try:
        _s.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

from ailabel import standard  # noqa: E402

TASKS = list(standard.TASK_NAME)


def read_samples(path):
    """读样本：.jsonl 一行一条；.json 可以是单条对象或数组。返回 list。"""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix == ".jsonl":
        out = []
        for i, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError as e:
                    raise SystemExit(f"{p.name} 第 {i} 行不是合法 JSON：{e}") from None
        return out
    try:
        data = json.loads(text)
    except ValueError as e:
        raise SystemExit(f"{p.name} 不是合法 JSON：{e}") from None
    return data if isinstance(data, list) else [data]


def write_samples(path, samples):
    """写样本：.jsonl 一行一条；.json 单条写对象、多条写数组（缩进 2）。"""
    p = Path(path)
    if p.suffix == ".jsonl":
        text = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in samples)
    else:
        text = json.dumps(samples[0] if len(samples) == 1 else samples, ensure_ascii=False, indent=2) + "\n"
    p.write_text(text, encoding="utf-8")


def emit(obj, out=None):
    """单个对象：写文件或打印。"""
    text = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"已写出 → {out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
