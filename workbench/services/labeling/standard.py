"""AI 标注输出标准（ai-label/1.0）：五个数据集共用一个结构、同一套 5 步思维链。

    {
      "schema": "ai-label/1.0", "sample_id": "...", "task": "IMG|CS|GE|SEN|NAR", "task_name": "...",
      "input":     { 交给模型的输入（各任务不同） },
      "reasoning": { "steps": [ 5 步，每步 {no, stage, title, content, evidence[]} ], "summary": "推理描述 80~200 字" },
      "output":    { 标注结果（各任务不同，对应标注界面字段） },
      "quality":   { "needs_review": bool, "checks": [{rule, pass, note}], "flags": [] },
      "meta":      { dataset, model, prompt_version, labeled_at, confidence, watermark{dataset,key,run_id}, source_record_id }
    }

5 步思维链的阶段固定：观察 → 提取 → 对照 → 排除 → 结论（stage 字段），title 写这一步在本任务里的叫法：

    阶段  IMG 景点图像识别     CS 智能客服            GE 讲解内容评价            SEN 评价情感             NAR 个性化讲解
    观察  主体形态与环境光线   逐轮读对话、找诉求句   读转写、找事实陈述         读评论原文和元数据       读画像（谁在听）和知识
    提取  可验证视觉特征       意图候选与槽位         待核对的事实点、疑似错字   评价维度与对应片段       可用的知识点
    对照  逐个对照 3 个候选    对照意图定义与拆分口径 逐点对照知识库（±2%）      对照实体码表、判极性     对照画像定风格与篇幅
    排除  排除干扰项、看边界   不拆的、缺失槽位不补   ASR 还原、未提及、盲区     剔除规则、疑问 / 反讽    舍弃的知识点、库外内容
    结论  标注结果             意图 / 槽位 / 回复     三维度 + 评分 + 评语       每条情感反馈             风格 + 讲解正文

证据 evidence 统一写法：{type: input|knowledge|candidate|rule, ref: 定位, quote: 原文或要点}。
完整定义（可机器校验）：docs/schema/ai_label.schema.json；样例：docs/样例/标准JSON_五个数据集.json。
"""
import json
import re

from workbench.config import ROOT

SCHEMA_VERSION = "ai-label/1.0"
SCHEMA_FILE = ROOT / "docs" / "schema" / "ai_label.schema.json"
STAGES = ["观察", "提取", "对照", "排除", "结论"]
TASK_NAME = {"IMG": "景点图像识别", "CS": "智能客服对话", "GE": "讲解内容评价", "SEN": "游客反馈情感分析", "NAR": "智能叙事与个性化讲解"}
DATASET = {"IMG": "img_label", "CS": "cs_label", "GE": "ge_label", "SEN": "sen_label", "NAR": "nar_label"}

# 微调样本的系统提示：五个任务同一个开头（输出结构一样），后面接各自的任务规则要点
SFT_SYSTEM_HEAD = ("你是文旅数据标注助手。按「观察 → 提取 → 对照 → 排除 → 结论」五步推理，每一步写清依据（引用输入原文、知识条目或规则）；"
                   "不使用输入以外的知识，不做无依据断言，信息不足时如实说明。只输出 JSON：{\"reasoning\": {\"steps\": [...], \"summary\": \"...\"}, \"output\": {...}}。")
SFT_SYSTEM_TASK = {
    "IMG": "任务：景点图像识别。从 3 个候选景区中判断图中景点；至少引用 2 个可验证视觉特征，逐个点名排除干扰项；信息不足答「无法判断」，与候选都不符答「错配」，纯色或文字截图答「无效」。",
    "CS": "任务：智能客服对话标注。识别游客诉求的意图（政策 / 状态 / 收费 / 导览 / 办理 / 未覆盖），同一对象同一诉求不拆，最多 3 个；槽位用英文 key，取不到就不写；回复只用对话里有依据的内容。",
    "GE": "任务：讲解内容评价。按事实准确性 → 逻辑连贯性 → 服务合规性评价；只比知识库已有属性，数值容差 ±2%，ASR 同音错字先还原，未提及不算错，盲区不下结论；给 1~5 分和三段评语。",
    "SEN": "任务：游客反馈情感分析。一个评价维度一条，褒贬分开，最多 5 条；极性只用正面 / 中性 / 负面，评分不作依据；核心观点 10~30 字，含对象和评价点。",
    "NAR": "任务：个性化讲解。风格由画像推出（出游客群优先），只用知识库里的内容，宁可讲得薄、不可讲得假；不超过字数上限。",
}


def schema():
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def _chars(s):
    return len(re.sub(r"\s", "", str(s or "")))


def validate(std):
    """校验一条标准 JSON：结构（JSON Schema）+ 几条通用规则。返回问题列表，空 = 通过。"""
    problems = []
    try:
        import jsonschema
        v = jsonschema.Draft202012Validator(schema())
        for e in sorted(v.iter_errors(std), key=lambda e: list(e.absolute_path)):
            problems.append(f"{'/'.join(str(p) for p in e.absolute_path) or '(根)'}：{e.message}")
    except ImportError:
        problems += [f"缺少字段 {k}" for k in ("schema", "sample_id", "task", "input", "reasoning", "output", "quality", "meta") if k not in std]
    steps = (std.get("reasoning") or {}).get("steps") or []
    if [s.get("stage") for s in steps] != STAGES:
        problems.append(f"思维链阶段必须是 {' → '.join(STAGES)}")
    n = _chars((std.get("reasoning") or {}).get("summary"))
    if not 80 <= n <= 200:
        problems.append(f"推理描述 {n} 字，要求 80~200 字")
    for s in steps[1:4]:
        if not s.get("evidence"):
            problems.append(f"第 {s.get('no')} 步（{s.get('stage')}）没有写证据")
    return problems


def to_sft(std):
    """标准 JSON → 微调样本（messages）。五个任务转换方式一样：user = 输入，assistant = {reasoning, output}。
    IMG 的图片放成 image_url，其余输入原样转成 JSON 文本；quality、meta 不进样本。"""
    task, inp = std["task"], dict(std["input"])
    content = []
    if task == "IMG":
        content.append({"type": "image_url", "image_url": {"url": inp.pop("image_url")}})
    content.append({"type": "text", "text": json.dumps(inp, ensure_ascii=False)})
    answer = {"reasoning": std["reasoning"], "output": std["output"]}
    return {"id": std["sample_id"], "task": task, "messages": [
        {"role": "system", "content": SFT_SYSTEM_HEAD + SFT_SYSTEM_TASK[task]},
        {"role": "user", "content": content},
        {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}]}


# ---------------------------------------------------------------- 景点图像识别：现有结果（四张表拼好的完整结构）→ 标准 JSON
def from_img_record(rec, run_id=None):
    """img_label.assemble() 的结果 → ai-label/1.0。现有推理链是 T1 的 5 步（主体形态 / 材质结构 / 环境光线 / 逐一排除 / 结论），
    按统一阶段归并：观察 = 主体形态 + 环境光线；提取 = 材质结构 + 图特征；对照 = 3 个候选逐个比对；排除 = 逐一排除；结论。"""
    st = {s["step"]: s["text"] for s in rec["reasoning"]["steps"]}
    feats = rec["features"]
    cands = rec["candidates"]
    ev_img = lambda q: {"type": "input", "ref": "image", "quote": q}  # noqa: E731
    steps = [
        dict(no=1, stage="观察", title="主体形态与环境光线", content=" ".join(x for x in (st.get("主体形态"), st.get("环境光线")) if x) or "—",
             evidence=[ev_img(f["desc"]) for f in feats if f["type"] in ("主体形态", "环境光线")]),
        dict(no=2, stage="提取", title="可验证视觉特征", content=st.get("材质结构") or "；".join(f"{f['type']}：{f['desc']}" for f in feats),
             evidence=[ev_img(f"{f['type']}：{f['desc']}") for f in feats if f["type"] not in ("主体形态", "环境光线")]),
        dict(no=3, stage="对照", title="逐个对照 3 个候选", content="；".join(f"{c['no']} {c['scenic_name']}：{c['reason']}" for c in cands),
             evidence=[{"type": "candidate", "ref": f"candidate:{c['no']}", "quote": c["scenic_name"]} for c in cands]),
        dict(no=4, stage="排除", title="排除干扰项、检查边界", content=st.get("逐一排除") or "—",
             evidence=[{"type": "candidate", "ref": f"candidate:{c['no']}", "quote": f"{c['decision']}：{c['reason']}"} for c in cands
                       if c["decision"] in ("排除", "无法区分", "不符")]
             + [{"type": "rule", "ref": "T1-推理描述(4)", "quote": "每条排除都要带理由，逐个点名"}]),
        dict(no=5, stage="结论", title="标注结果", content=st.get("结论") or rec["label"]["result"],
             evidence=[{"type": "rule", "ref": "T1-边界与丢弃", "quote": f"边界情况：{rec['label']['boundary'] or '无'}"}]),
    ]
    lb, q, src = rec["label"], rec["quality"], rec["source"]
    return {
        "schema": SCHEMA_VERSION, "sample_id": rec["label_task_id"], "task": "IMG", "task_name": TASK_NAME["IMG"],
        "input": {"image_url": rec["image"]["image_url"],
                  "candidates": [{"no": c["no"], "name": c["scenic_name"], "region": f"{c['province'] or ''}{c['city'] if c['city'] != c['province'] else ''}"}
                                 for c in cands]},
        "reasoning": {"steps": steps, "summary": rec["reasoning"]["text"]},
        "output": {"result_type": lb["result_type"], "result": lb["result"], "candidate_no": lb["candidate_no"],
                   "candidates": [{"no": c["no"], "name": c["scenic_name"], "decision": c["decision"] or "不符", "reason": c["reason"] or "—"} for c in cands],
                   "features": [{"type": f["type"], "desc": f["desc"]} for f in feats], "boundary": lb["boundary"] or "无"},
        "quality": {"needs_review": bool(q["needs_review"]), "flags": list(q["check_flags"]),
                    "checks": [{"rule": "T1 规则检查（字数、特征、逐个排除、图外知识、无依据断言）", "pass": not q["check_flags"]},
                               {"rule": "选中项与图片来源景区一致", "pass": lb["is_consistent"] in (1, True, None),
                                "note": "非选中结果不比对" if lb["is_consistent"] is None else ""}]},
        "meta": {"dataset": "img_label", "model": src.get("model") or "", "prompt_version": src.get("prompt_version") or "",
                 "labeled_at": src.get("labeled_at") or "",
                 **({"confidence": lb["confidence"]} if lb.get("confidence") is not None else {}),
                 "watermark": {"dataset": "img_label", "key": rec["label_task_id"],
                               "run_id": run_id or ((src.get("watermark") or {}).get("run_id") or "")},
                 "source_record_id": rec["image"]["record_id"]},
    }
