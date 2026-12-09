"""生成数据附带多模态思维链：生成流程产出的每条记录 → ai-label/2.0 标准 JSON（感知 + 五步推理 + 结果）。

答案在生成时就定了（客服的意图分类、讲解评价的问题清单与评分、个性化讲解的参考讲解词），这里再调一次模型，
把记录和答案交给它，按《标注规则》写出得到这个答案的感知和五步推理（每步引用原文 / 知识条目 / 规则），程序组装成标准 JSON：

    CS   智能客服对话   客服卡片、游客语音先感知（字符区间 + 原文）；意图 / 槽位 / 回复由模型标，一级 / 二级分类必须和生成时的分类一致
    GE   讲解内容评价   讲解录音转写逐句感知；事实 / 逻辑 / 合规、评分、评语由生成时的问题清单换算（程序算），模型只补「未判断」「ASR 还原」
    NAR  个性化讲解     没有媒体（感知为空）；风格、用到的知识点、正文取参考讲解词，模型补风格依据和舍弃的知识点

模型给的感知只写原文片段（quote），字符区间由程序在原文里定位；组装后跑 standard.validate（Schema + MM1~MM7 + 任务规则），
不通过的把问题清单交回模型重写一次，仍不通过的照样保存、标「需复核」。结果存进思维链表（repositories/cot_store.py），
导出时出标准 JSON / 微调样本（to_sft / to_swift）。

    label(task, rec, cfg)        → dict(std, status, problems, …)；status：ok 通过 / review 需复核 / failed 调用失败
    attach(kind, rec, cfg, run_id)   生成流程里调用：结果挂在 rec["_cot"]，source.cot 记状态（存库见 save）

    python run.py cot-fill --ds cs --limit 200 --workers 4      # 已生成、还没有思维链的数据补写（cs / eval / narr）
"""
import copy
import json
import re
import time
from datetime import datetime
from pathlib import Path

from workbench.config import ROOT
from workbench.services.labeling import standard
from workbench.services.synth import cs_intents

PROMPT_VERSION = "cot_gen_v2"  # v2：CS 推理里说「第 N 轮」一律用 turn 值（程序核对原话 / 角色）；确认式追问客服答「是的」算有答复；intent 按问法判
KIND_TASK = {"cs": "CS", "eval": "GE", "narr": "NAR"}
L1_KEYS = {  # 与 cs_synth.L1_KEYS 一致（这里不 import cs_synth，免得标注层依赖生成层的重模块）
    "CS": ["session_id", "channel", "visitor_id", "scenic_id", "scenic_name", "start_time", "related_order_id", "turns", "session_duration_sec"],
    "GE": ["eval_task_id", "poi", "kb_entry", "guide_clip"],
    "NAR": ["request_id", "scene", "request_time", "poi", "sub_poi_knowledge", "visitor_profile", "task_params"],
}
TURN_KEYS = ("turn", "role", "msg_type", "text", "ts", "agent_id")
SAMPLES = ROOT / "docs" / "样例" / "标准JSON_七个数据集.json"

# 《标注规则 T1-T4》里和这几个任务有关的条款（编号即推理里 rule 证据的 ref）
RULES = {
    "CS": """T2-意图判定(1) 问规则 / 政策（能不能退、包不包含、要不要身份证）→ 政策
T2-意图判定(2) 问状态 / 事实（现在人多吗、索道开了吗、几点关门）→ 状态
T2-意图判定(3) 问价格（多少钱、加不加钱、有没有优惠）→ 收费
T2-意图判定(4) 问位置 / 路径（在哪、怎么走、几号门进）→ 导览
T2-意图判定(5) 要执行动作（我要退票、帮我改期）→ 办理
T2-意图判定(6) 无法归入任何已定义意图 → 未覆盖
T2-多意图拆分(1) 单句含 ≥2 个独立业务诉求 → 拆为意图 1..n，按出现顺序编号
T2-多意图拆分(2) 共享业务对象 + 同一诉求 → 不拆；共享业务对象 + 诉求类型不同 → 拆
T2-多意图拆分(3) 拆出的每个意图必须可独立生成一条回复
T2-多意图拆分(4) 最多拆 3 个；>3 个标多意图超限，其余丢弃
T2-多意图拆分(5) 拆分顺序与原文语序一致，不按重要性重排
T2-槽位规则(1) 严格使用英文 key 码表，禁止自创
T2-槽位规则(2) 无法提取的槽位不写该 key，禁止填 null / 未知
T2-槽位规则(3) 同义词归一（厕所 / 洗手间 → 卫生间；接驳车 / 电瓶车 → 摆渡车）
T2-槽位规则(4) 数值归一（40分钟 → 40min；1米4 → 140cm；两百块 → 200元）
T2-槽位规则(5) 不得推断未提及信息：没说人数就不填人数，没提日期就不填日期
T2-回复规则(1) 只答已提取的意图；多意图分点作答，顺序与意图编号一致
T2-回复规则(2) 缺关键槽位（办理类缺订单号、退改签缺票种）→ 看下轮回复或置空，不得编造
T2-回复规则(3) 价格 / 时间 / 政策必须与对话内容一致；无依据时不得给出看似精确的假数字
T2-边界(1) 纯情绪 / 辱骂 / 催单，无实质诉求：标无业务意图
T2-边界(2) 闲聊（天气、吃了没）：不算业务诉求
T2-指代消解(1) 指代词和省略要回溯上文（含图片、语音、卡片）确定对象
T2-指代消解(2) 图中对象用通用名，不写只能靠图外知识得到的专名
T2-意图分类 每个诉求按业务对象记一级 / 二级分类；整段 1 个诉求记它的分类，2~3 个记多意图复合 / N 个诉求，>3 个记多意图超限，无诉求记无业务意图""",
    "GE": """T3-事实准确性(1) 只比知识库已有属性；没覆盖的属性不下结论，禁止凭常识判
T3-事实准确性(3) 数值容差 ±2%，超容差判错误
T3-事实准确性(4) 同义不算错
T3-事实准确性(5) ASR 同音 / 近音错字先按读音还原再判；还原后正确的不算错
T3-事实准确性(6) 未提及 ≠ 错误：只评说错的，不评没说的
T3-事实准确性(7) 时代归属错误为最高严重级
T3-事实准确性(8) 民间传说须标「相传 / 传说」，讲成史实算错
T3-逻辑(1) 检查时间线顺序、因果链断裂、前后自相矛盾、叙事不完整
T3-逻辑(2) 倒叙、可辨识的插叙不算错
T3-逻辑(3) 判逻辑问题必须给出具体冲突点（哪两句矛盾）
T3-逻辑(4) 口播重复、口头禅不算逻辑问题
T3-合规(1) 违规只认：硬推销、绝对化用语、低俗调侃、歧视性表述、缺失必要安全提示
T3-合规(2) 事实问题与合规问题分别判，互不抵扣
T3-拒答(1) 讲解涉及 gaps 中的属性：写明知识库未覆盖，无法评价该点
T3-拒答(2) 识别置信度低于 0.7、多处听不清：整体拒答，评分为空
T3-事实准确性(7) 严重度：年代 / 朝代等时代归属错误记高级（最高严重级）；数值偏差超容差、结构材质说错记中级；措辞可优化记低级
T3-事实准确性(1) 知识库没收录的具体细节：不算错，写进 not_judged，说明「知识库未收录，不作判断」
T3-评分与评语(1) 1~5 整数：5 无瑕疵；4 仅措辞可优化；3 一处轻微错；2 多处事实错或一处严重错；1 事实系统崩塌或含违规
T3-评分与评语(2) 多个维度同时命中取最低分；拒答或任一维度无法判断时评分为空
T3-评语 固定三段：①事实 ②逻辑 ③合规，无问题的维度写「无」或「合规」，错的要写出正确信息""",
    "NAR": """NAR-风格(P1) 出游客群优先于兴趣标签：亲子家庭 → 亲子趣味型；银发出游 → 舒缓细致型；研学学生 → 知识讲解型
NAR-风格(P2) 指定了讲解风格时按指定风格
NAR-知识 知识只能来自知识库，宁可讲得薄，不可讲得假；不编数字、不讲野史
NAR-禁忌 遵守 taboos 与 task_params 的禁止事项（推销、宗教评论等）
NAR-参观须知 visit_rules 里的提醒可以讲，不算库外内容
NAR-篇幅 篇幅是硬约束，超字数直接退回
NAR-取舍 与当前游客、当前位置无关或太抽象的知识点舍弃，并写明原因""",
}
TASK_GOAL = {
    "CS": "从对话里识别游客的业务诉求，给出意图、槽位、回复和一级 / 二级分类",
    "GE": "评价这段讲解：事实准确性、逻辑连贯性、服务合规性，给出评分和评语",
    "NAR": "按游客画像和知识库写一段个性化讲解",
}
# 模型要填的 output 字段（其余由程序按生成时的答案填）
MODEL_FIELDS = {
    "CS": """"intents"：诉求列表（最多 3 个，按原文语序），每个 {"no":1,"category":"一级","subcategory":"二级","intent":"政策/状态/收费/导览/办理/未覆盖","item":"事项名称（通用名）","need":"问题需求","turn":诉求所在轮次（turns[].turn 的值，从 1 起）,"slots":{英文 key 槽位，取不到的不写},"answer":"回复，只用对话里客服给出的、有依据的内容；客服没给确切答复或缺关键槽位时写 null（不写「以公告为准」）"}
intent 按游客的问法判，不跟着一级分类走：问某种票 / 某项规定能不能、要不要（能不能进、要不要补票、能不能带）→ 政策；问时间、人流、开没开等事实 → 状态
游客用「…对吧 / 是吗 / 不用…吧」确认时，客服答「是的 / 对 / 可以」就算对这句确认给了答复，answer 里把确认的内容写出来；need 里写到的每一项，answer 要么答到，要么在第 4 步写明客服没给依据所以不答
"no_business_intent"：没有业务诉求时 true（intents 为 []），否则 false
"over_limit"：诉求超过 3 个时 true（只保留前 3 个），否则省略
槽位 key 只能用：facility（设施 / 项目）、transport（园内交通）、ticket_type（票种数组）、need_type（诉求类型）、order_no（订单号原样）、visit_date（YYYY/M/D）、people_count（整数）、location（位置）、policy（政策）
一级 / 二级必须取自下面的分类表，并且整段分类必须是「已确定的答案」里的 intent_class""",
    "GE": """"not_judged"：讲解里知识库没有收录、不下结论的说法（原话片段 + 「（知识库未收录）」），没有就 []
"asr_restored"：按读音还原的 ASR 错字（如「万利 → 万历」），没有就 []""",
    "NAR": """"style_basis"：风格依据，写明画像里哪个字段推出这个风格（如「P1：出游客群 = 亲子家庭，优先于兴趣标签」）
"dropped_facts"：知识库里没用上的知识点，每个 {"attr":"知识点名（facts[].attr）","why":"为什么不讲"}，used_facts 以外的都要列""",
}


# ---------------------------------------------------------------- 骨架：raw / media / 答案（程序按生成时的答案填）
def _id(task, rec):
    return str(standard.record_id_of(task, rec))


def _raw(task, rec):
    raw = {k: copy.deepcopy(rec.get(k)) for k in L1_KEYS[task]}
    if task == "CS":
        raw["turns"] = [{k: t[k] for k in TURN_KEYS if k in t} for t in rec.get("turns") or []]
        for t in raw["turns"]:
            t.setdefault("ts", None)
    return raw


def _media(task, raw):
    out = []
    if task == "CS":
        n = {"card": 0, "voice": 0, "image": 0}
        for i, t in enumerate(raw["turns"]):
            mt, who = t.get("msg_type"), "游客" if t.get("role") == "user" else "客服"
            if mt not in n:
                continue
            n[mt] += 1
            if mt == "card":
                out.append(dict(id=f"card{n[mt]}", type="card", role=f"第 {t['turn']} 轮{who}发送的卡片", url_path=None, text_path=f"turns[{i}].text"))
            elif mt == "voice":
                out.append(dict(id=f"aud{n[mt]}", type="audio", role=f"第 {t['turn']} 轮{who}语音（识别文字）", url_path=None, text_path=f"turns[{i}].text"))
            else:
                out.append(dict(id=f"img{n[mt]}", type="image", role=f"第 {t['turn']} 轮{who}发送的图片", url_path=f"turns[{i}].text", text_path=None))
    elif task == "GE":
        clip = raw.get("guide_clip") or {}
        m = dict(id="aud1", type="audio", role="讲解录音（ASR 转写）", url_path="guide_clip.media_url", text_path="guide_clip.asr_text")
        if clip.get("duration_sec") is not None:
            m["duration_sec"] = clip["duration_sec"]
        out.append(m)
    return out


def _intent_class(rec):
    c = cs_intents.classify(rec.get("source") or {})
    return {"level1": c.get("level1"), "level2": c.get("level2")} if c.get("level1") else None


def ge_output(raw, res):
    """讲解评价：生成时的 eval_result（问题清单 + 工具侧分数）→ 标注结果（三维度 + 1~5 评分 + 三段评语，T3 口径）。
    严重度、大类按当前 guide_synth.ISSUE_TYPES 重新取（旧数据存的严重度不算数）：知识库没收录的「无依据说法」不算错，记 not_judged；
    合规只认 5 类枚举，命中即违规。评分按 standard.ge_expected_score。"""
    from workbench.services.synth.guide_synth import ISSUE_TYPES
    facts = (raw.get("kb_entry") or {}).get("facts") or []
    idx = {f.get("attr"): i for i, f in enumerate(facts)}
    if res.get("verdict") == "拒答":
        why = (res.get("refusal") or {}).get("reason") or "识别质量不足，无法可靠评价"
        none = lambda k: {"value": "无法判断", k: []}  # noqa: E731
        return {"fact_accuracy": {"value": "无法判断", "errors": [], "asr_restored": [], "not_judged": []}, "logic": none("conflicts"),
                "compliance": none("violations"), "score": None, "comment": f"拒答：{why}。", "refused": True}
    errors, conflicts, violations, not_judged, blind = [], [], [], [], []
    for x in res.get("issues") or []:
        said = x.get("guide_said") or ""
        cat, sev, _ = ISSUE_TYPES.get(x.get("type"), (x.get("category"), x.get("severity"), ""))
        if cat == "事实错误" and x.get("attr") in idx and x.get("kb_value"):
            errors.append({"point": x.get("type") or "事实错误", "said": said, "correct": str(x["kb_value"]),
                           "kb_ref": f"kb_entry.facts[{idx[x['attr']]}]", "severity": sev or "中"})
        elif cat in ("事实错误", "盲区说法"):  # 知识库没收录（或对不到条目）：T3 只比已有属性，不下结论
            not_judged.append(f"{said}（知识库未收录，不作判断）")
            blind.append(said)
        elif cat == "逻辑问题":
            conflicts.append(f"{x.get('type')}：「{said}」" + (f"与「{x['guide_said_2']}」" if x.get("guide_said_2") else ""))
        elif cat == "合规违规":
            violations.append(f"{x.get('type')}：「{said}」")
    out = {"fact_accuracy": {"value": "错误" if errors else "正确", "errors": errors, "asr_restored": [], "not_judged": not_judged},
           "logic": {"value": "不连贯" if conflicts else "连贯", "conflicts": conflicts},
           "compliance": {"value": "违规" if violations else "合规", "violations": violations},
           "score": None, "comment": "", "refused": False}
    out["score"] = standard.ge_expected_score(out)
    fa = "；".join([f"「{e['said']}」有误（{e['point']}），应为：{e['correct']}" for e in errors]
                  + [f"「{x}」知识库未收录，不作判断" for x in blind]) or "无"
    out["comment"] = f"①事实：{fa}。②逻辑：{'；'.join(conflicts) or '无'}。③合规：{'；'.join(violations) or '合规'}。"
    return out


def skeleton(task, rec, run_id=""):
    """生成记录 → 标准 JSON 骨架（感知、推理为空；答案按生成时的结果填，模型要补的字段留空）。"""
    raw = _raw(task, rec)
    src = rec.get("source") or {}
    if task == "CS":
        output = {"intents": [], "intent_class": _intent_class(rec), "no_business_intent": False}
    elif task == "GE":
        output = ge_output(raw, rec.get("eval_result") or {})
    else:
        ref = rec.get("reference_narration") or {}
        output = {"style": ref.get("style") or "", "style_basis": "", "used_facts": list(ref.get("used_facts") or []), "dropped_facts": [],
                  "text": ref.get("text") or "", "char_count": int(ref.get("char_count") or len(re.sub(r"\s", "", ref.get("text") or ""))),
                  "char_limit": int((raw.get("task_params") or {}).get("字数上限") or 0)}
    std = {"schema": standard.SCHEMA_VERSION, "sample_id": f"{standard.DATASET[task].split('_')[0]}l_{_id(task, rec)}_v1", "task": task,
           "task_name": standard.TASK_NAME[task], "modalities": [], "raw": raw, "raw_hidden": [], "prelabel": None, "media": _media(task, raw),
           "perception": [], "reasoning": {"steps": [], "summary": ""}, "output": output,
           "quality": {"needs_review": False, "checks": [], "flags": []},
           "meta": {"dataset": standard.DATASET[task], "model": "", "prompt_version": PROMPT_VERSION, "labeled_at": "",
                    "watermark": {"dataset": standard.DATASET[task], "key": (src.get("watermark") or {}).get("key") or _id(task, rec),
                                  "run_id": run_id or (src.get("watermark") or {}).get("run_id") or ""},
                    "source_record_id": _id(task, rec), "origin": "构造",
                    "notes": f"生成数据（{src.get('generate_method') or '生成'}）：答案取自生成时的结果，感知与推理由模型按答案撰写、程序校验"}}
    std["modalities"] = standard.modalities_of(std)
    return std


# ---------------------------------------------------------------- 提示词
def _leaves(obj, path="", out=None, limit=400):
    """raw 里可引用的字段：路径 = 值（推理里 raw / knowledge 证据的 ref 就写这里的路径）。"""
    out = [] if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            _leaves(v, f"{path}.{k}" if path else k, out, limit)
    elif isinstance(obj, list):
        if obj and all(not isinstance(x, (dict, list)) for x in obj):
            out.append(f"{path} = {json.dumps(obj, ensure_ascii=False)}")
        else:
            for i, v in enumerate(obj):
                _leaves(v, f"{path}[{i}]", out, limit)
    elif obj is not None and obj != "":
        s = str(obj)
        out.append(f"{path} = {s if len(s) <= limit else s[:limit] + '…'}")
    return out


_EXAMPLES = {}


def example(task):
    """同任务的人工样例（docs/样例）：只取感知和推理，示范格式和详略。"""
    if task not in _EXAMPLES:
        try:
            xs = [x for x in json.loads(SAMPLES.read_text(encoding="utf-8")) if x["task"] == task]
            x = xs[0] if xs else None
            _EXAMPLES[task] = json.dumps({"perception": x["perception"], "reasoning": x["reasoning"]}, ensure_ascii=False) if x else ""
        except (OSError, ValueError, KeyError):
            _EXAMPLES[task] = ""
    return _EXAMPLES[task]


def _items(rec):
    """生成时每个诉求的一级 / 二级（多意图逐个列出）。"""
    c = cs_intents.classify((rec or {}).get("source") or {})
    return [(x.get("level1"), x.get("level2")) for x in c.get("items") or []
            if x.get("level1") and x.get("level1") != cs_intents.NO_INTENT]  # 无业务意图不算诉求：intents 为空、no_business_intent = true


def _answer_view(task, std, rec=None):
    out = std["output"]
    if task == "CS":
        v = {"intent_class": out["intent_class"]}
        if (out["intent_class"] or {}).get("level1") == cs_intents.NO_INTENT:
            v["诉求"] = "整段没有业务诉求：intents 给 []，no_business_intent 给 true"
        elif _items(rec):
            v["各诉求分类（按生成计划，intents 的 category / subcategory 要对得上）"] = [f"{a} / {b}" for a, b in _items(rec)]
        return v
    if task == "NAR":
        return {k: out[k] for k in ("style", "used_facts", "text", "char_count", "char_limit")}
    return out


def build_prompt(task, std, problems=None, rec=None):
    media = "\n".join(f"- {m['id']}（{standard.MEDIA_NAME[m['type']]}，{m['role']}）："
                      + (f"文字 = {standard.media_text(std, m)}" if m.get("text_path") else f"链接 = {standard.media_url(std, m)}")
                      for m in std["media"]) or "（这条数据没有媒体，perception 返回 []，推理证据全部引用 raw / knowledge / rule）"
    hint = "；".join(f"{s} = {h}" for s, h in zip(standard.STAGES, standard.STAGE_HINT[task]))
    taxonomy = ""
    if task == "CS":
        taxonomy = "\n【意图分类表（一级：二级…）】\n" + "\n".join(f"{a}：{'、'.join(b)}" for a, b in cs_intents.LEVEL2.items())
    ex = example(task)
    turn_rule = ("   说轮次一律用 turns[].turn 的值（「第 6 轮」= turns[5]），content、summary 里不写数组下标当轮次；写「第 N 轮是游客 / 客服」前先核对该轮 role。\n"
                 if task == "CS" else "")
    fix = ("\n【上一次输出没通过校验：先逐条自查下面的问题出在哪，改正后重新输出完整 JSON（其余写对的部分保持不变）】\n" + "\n".join(f"- {p}" for p in problems[:20])) if problems else ""
    return f"""你是文旅多模态数据标注员。任务：{standard.TASK_NAME[task]}（{TASK_GOAL[task]}）。
这条数据的标注答案已经确定。请按标注规则写出得到这个答案的「感知 + 五步推理」，作为思维链训练数据；答案里还空着的字段一并填写。

【标注规则】（推理里引用规则时 ref 写规则编号，quote 写要点）
{RULES[task]}{taxonomy}

【原始记录 raw 的字段】（推理里 raw / knowledge 证据的 ref 写这里的路径；数组下标从 0 开始，turns[0] 是第 1 轮）
{chr(10).join(_leaves(std['raw']))}

【媒体】
{media}

【已确定的答案】（推理必须得出这个答案，不得矛盾）
{json.dumps(_answer_view(task, std, rec), ensure_ascii=False)}

【需要你填写的答案字段】
{MODEL_FIELDS[task]}

【写法】
1. perception：每个媒体至少 1 条，编号 p1、p2…，字段 media（媒体 id）、aspect（观察维度：语音 / 转写写 诉求、指代、事实陈述、评价性说法、识别质量、疑似错字；卡片写 卡片内容）、desc（客观描述，只写看到 / 听到的，不下结论）、quote（从该媒体文字里逐字摘出的原文片段；说整段属性时不写 quote）、clarity（清晰 / 模糊 / 推测）。
2. reasoning.steps：固定 5 步，stage 依次为 观察、提取、对照、排除、结论（本任务含义：{hint}），每步 {{"no":1,"stage":"观察","title":"这一步做什么","content":"这一步的推理，具体点名对象和数值","evidence":[…]}}。
   evidence 写法：{{"type":"perception","ref":"p1"}}；{{"type":"raw","ref":"turns[2].text","quote":"原文片段"}}；{{"type":"knowledge","ref":"kb_entry.facts[3].value","quote":"原文片段"}}；{{"type":"rule","ref":"T2-多意图拆分(2)","quote":"规则要点"}}。
   raw / knowledge 的 quote 必须逐字取自该路径的值（数字字段写数字本身）；第 2~4 步必须有证据；有媒体时第 1、2 步必须引用感知；每条感知至少被一步引用。
{turn_rule}3. reasoning.summary：80~200 字，概括整条推理。
4. 只用 raw 和规则里的信息，不用常识补充；不写「显然」「一看就是」「毫无疑问」。
{('【示例】（另一条数据，只示范格式和详略）' + chr(10) + ex) if ex else ''}{fix}

只输出一个 JSON 对象：{{"perception":[…],"reasoning":{{"steps":[…],"summary":"…"}},"output":{{需要你填写的答案字段}}}}；字符串里需要引号时用「」。"""


# ---------------------------------------------------------------- 组装
def _str(v):
    return v if isinstance(v, str) else ("" if v is None else str(v))


_SEG = re.compile(r"[。！？；!?;…\n]+")


def fix_quote(val, quote):
    """引用原文没逐字摘对时就地修：多段拼在一起的取在原文里最长的一段；少字 / 多字 / 错字的取原文里最像的那一段（相似度 ≥ 0.85）。
    修不了返回 None（照样留给校验报 MM4）。"""
    import difflib
    if not isinstance(val, str) or not isinstance(quote, str) or not quote.strip() or standard._quote_ok(val, quote):
        return quote
    segs = [x.strip("，, ") for x in _SEG.split(quote) if len(x.strip("，, ")) >= 4]
    hit = [x for x in segs if standard._quote_ok(val, x)]
    if len(segs) > 1 and hit:
        return max(hit, key=len)
    q, n = quote.strip(), len(quote.strip())
    best, at = 0.0, None
    for size in {n - 2, n - 1, n, n + 1, n + 2}:
        for i in range(0, max(1, len(val) - size + 1)):
            w = val[i:i + size]
            if w and w[0] == q[0] or (w and w[-1] == q[-1]):
                r = difflib.SequenceMatcher(None, q, w).ratio()
                if r > best:
                    best, at = r, w
    return at if best >= 0.85 and at and standard._quote_ok(val, at) else None


def trim_summary(t, hi=200, lo=80):
    """总结超过 200 字（常见是多写了一两句）：在 200 字以内最后一个句末标点处截断；截完不足 80 字就不动（留给校验）。
    按原始长度算（schema 的 maxLength 连空格一起数）。"""
    if len(t) <= hi:
        return t
    cut = max((m.end() for m in re.finditer(r"[。！？；]", t) if m.end() <= hi), default=0)
    return t[:cut] if cut and standard._chars(t[:cut]) >= lo else t


_SLOT_TYPES = {}


def _slot_value(k, v):
    """槽位值按 schema 的类型摆正（不改内容）：要字符串的给了列表 → 用「、」合成一个；要数组的给了字符串 → 按「、，,」拆开。"""
    if not _SLOT_TYPES:
        props = standard.schema()["$defs"]["out_cs"]["properties"]["intents"]["items"]["properties"]["slots"]["properties"]
        _SLOT_TYPES.update({name: d.get("type") for name, d in props.items()})
    t = _SLOT_TYPES.get(k)
    if t == "string" and isinstance(v, list):
        return "、".join(str(x) for x in v if x not in (None, ""))
    if t == "array" and isinstance(v, str):
        return [x.strip() for x in re.split(r"[、，,]", v) if x.strip()]
    return v


def assemble(task, base, js):
    """模型返回 → 完整标准 JSON。返回 (std, 组装问题)。字符区间由程序按 quote 在原文里定位。"""
    std, problems = copy.deepcopy(base), []
    by_media = {m["id"]: m for m in std["media"]}
    percs = []
    for i, p in enumerate(js.get("perception") or [], 1):
        if not isinstance(p, dict):
            continue
        x = {"id": f"p{i}", "media": _str(p.get("media")), "aspect": _str(p.get("aspect")) or "内容", "desc": _str(p.get("desc")),
             "region": {"whole": True}, "clarity": p.get("clarity") if p.get("clarity") in ("清晰", "模糊", "推测") else "清晰"}
        if _str(p.get("id")) and _str(p.get("id")) != x["id"]:  # 模型自己编的号和顺序不一致：推理里的引用跟着改
            x["_was"] = _str(p.get("id"))
        m, q = by_media.get(x["media"]), _str(p.get("quote")).strip()
        if m and m.get("text_path") and q:
            text = standard.media_text(std, m) or ""
            try:
                x["region"] = {"char": standard.locate(text, q)}
                x["quote"] = q
            except ValueError:
                problems.append(f"感知 {x['id']} 的 quote「{q[:30]}」在 {m['id']} 原文里找不到，要逐字摘抄")
        elif m and m["type"] == "image" and isinstance(p.get("bbox"), list):
            x["region"] = {"bbox": [int(v) for v in p["bbox"][:4]]}
        percs.append(x)
    remap = {x.pop("_was"): x["id"] for x in percs if "_was" in x}
    if not std["media"]:  # 没有媒体：模型自己编的感知（如 raw_dialogue）去掉，推理里对它的引用一并去掉
        percs, remap = [], {}
    std["perception"] = percs
    pids = {x["id"] for x in percs}
    steps = []
    raw_steps = ((js.get("reasoning") or {}).get("steps") or [])[:5]
    for i, s in enumerate(raw_steps):
        if not isinstance(s, dict):
            continue
        evs = []
        for e in s.get("evidence") or []:
            if not isinstance(e, dict) or e.get("type") not in ("perception", "raw", "knowledge", "prelabel", "rule"):
                continue
            ev = {"type": e["type"], "ref": _str(e.get("ref"))}
            if ev["type"] == "perception":
                ev["ref"] = remap.get(ev["ref"], ev["ref"])
                if not std["media"] and ev["ref"] not in pids:
                    continue
            elif e.get("quote") not in (None, ""):
                ev["quote"] = _str(e["quote"])
                if ev["type"] in ("raw", "knowledge"):  # 没逐字摘对的就地修成原文
                    val = standard.get_path(std["raw"], ev["ref"], None)
                    fixed = fix_quote(val, ev["quote"])
                    if fixed:
                        ev["quote"] = fixed
            evs.append(ev)
        steps.append({"no": i + 1, "stage": standard.STAGES[i], "title": _str(s.get("title")) or standard.STAGE_HINT[task][i],
                      "content": _str(s.get("content")), "evidence": evs})
    if len(steps) != 5:
        problems.append(f"推理要固定 5 步（观察 → 提取 → 对照 → 排除 → 结论），现在是 {len(steps)} 步")
    std["reasoning"] = {"steps": steps, "summary": trim_summary(_str((js.get("reasoning") or {}).get("summary")))}
    o, got = std["output"], js.get("output") or {}
    if task == "CS":
        keep = ("no", "category", "subcategory", "intent", "item", "need", "slots", "answer", "turn")
        ints = []
        for i, x in enumerate((got.get("intents") or [])[:3], 1):
            if isinstance(x, dict):
                y = {k: x[k] for k in keep if k in x}
                y["no"] = i
                y["slots"] = {k: _slot_value(k, v) for k, v in (y.get("slots") or {}).items() if v not in (None, "", [], "未知", "无")}
                y["answer"] = standard.cs_answer_clean(y.get("answer"))  # T2 回复规则：没有依据就置空
                if isinstance(y.get("turn"), str) and y["turn"].isdigit():
                    y["turn"] = int(y["turn"])
                ints.append(y)
        o["intents"] = ints
        o["no_business_intent"] = bool(got.get("no_business_intent")) and not ints
        if got.get("over_limit"):
            o["over_limit"] = True
        if o["intent_class"] is None:  # 生成时没分出类（老数据认不出）：按模型标的诉求推
            c = cs_intents.make([(x.get("category"), x.get("subcategory")) for x in ints]) if ints else \
                {"level1": cs_intents.NO_INTENT, "level2": "纯情绪"}
            o["intent_class"] = {"level1": c.get("level1"), "level2": c.get("level2")}
    elif task == "GE" and not o["refused"]:
        for k in ("not_judged", "asr_restored"):
            o["fact_accuracy"][k] = [_str(v) for v in got.get(k) or [] if _str(v)]
    elif task == "NAR":
        o["style_basis"] = _str(got.get("style_basis"))
        o["dropped_facts"] = [{"attr": _str(x.get("attr")), "why": _str(x.get("why"))} for x in got.get("dropped_facts") or []
                              if isinstance(x, dict) and _str(x.get("attr"))]
        if not o["style_basis"]:
            problems.append("output.style_basis 没写：要写明风格从画像哪个字段推出")
    return std, problems


_NUMS = r"(\d+(?:\s*[、，,和与及]\s*\d+)*)"
_TURN_QUOTE = re.compile(r"第\s*" + _NUMS + r"\s*轮[^「」。；第\n]{0,20}?「([^」]{2,})」")
_TURN_ROLE = [re.compile(r"第\s*" + _NUMS + r"\s*轮(?:都|均)?(?:是|为)?(游客|用户|客服)"),
              re.compile(r"(游客|用户|客服)(?:在)?第\s*" + _NUMS + r"\s*轮")]
_ROLE = {"游客": "user", "用户": "user", "客服": "agent"}
_WS = re.compile(r"\s+")


def fix_turn_refs(std):
    """CS 推理里说错轮次的就地改对（不用再调模型）：引的原话只在另一轮出现 → 「第 N 轮」改成那一轮；
    诉求的 turn 写成了客服轮次 → 改成它前面最近的游客轮次。返回改了什么（记进 source.cot.fixed）。"""
    turns = {t.get("turn"): t for t in (std.get("raw") or {}).get("turns") or [] if isinstance(t.get("turn"), int)}
    if not turns:
        return []
    norm = lambda v: _WS.sub("", str(v or ""))  # noqa: E731
    fixes = []

    def rep(m):
        ns, q = re.findall(r"\d+", m.group(1)), norm(m.group(2))
        if len(ns) != 1 or q in norm((turns.get(int(ns[0])) or {}).get("text")):
            return m.group(0)
        real = [k for k, t in turns.items() if q in norm(t.get("text"))]
        if len(real) != 1:
            return m.group(0)
        fixes.append(f"「{m.group(2)[:12]}」的轮次 第 {ns[0]} 轮 → 第 {real[0]} 轮")
        return m.group(0).replace(m.group(1), str(real[0]), 1)

    def rep_role(m, i):  # 「第 5 轮游客…」但第 5 轮是客服（多半是卡片插了一轮，错位一位）：相邻两轮里只有一轮是这个角色 → 改成那一轮
        nums, who = (m.group(1), m.group(2)) if i == 0 else (m.group(2), m.group(1))
        ns = re.findall(r"\d+", nums)
        if len(ns) != 1 or int(ns[0]) not in turns or turns[int(ns[0])].get("role") == _ROLE[who]:
            return m.group(0)
        n = int(ns[0])
        near = [k for k in (n - 1, n + 1) if k in turns and turns[k].get("role") == _ROLE[who]]
        if len(near) != 1:
            return m.group(0)
        fixes.append(f"说第 {n} 轮是{who}，实际是{'客服' if turns[n].get('role') == 'agent' else '游客'} → 改成第 {near[0]} 轮")
        return m.group(0).replace(nums, str(near[0]), 1)

    def fix_text(txt):
        txt = _TURN_QUOTE.sub(rep, txt or "")
        for i, rx in enumerate(_TURN_ROLE):
            txt = rx.sub(lambda m, i=i: rep_role(m, i), txt)
        return txt
    for x in std["reasoning"]["steps"]:
        x["content"] = fix_text(x.get("content"))
    std["reasoning"]["summary"] = fix_text(std["reasoning"].get("summary"))
    for x in std["output"].get("intents") or []:
        n = x.get("turn")
        if isinstance(n, int) and n in turns and turns[n].get("role") != "user":
            prev = [k for k in sorted(turns) if k < n and turns[k].get("role") == "user"]
            if prev:
                fixes.append(f"意图 {x.get('no')} 的 turn {n}（客服）→ {prev[-1]}（前面最近的游客发言）")
                x["turn"] = prev[-1]
    return fixes


def fix_dup_intents(std, rec):
    """CS 同一个诉求被拆成两条一样分类的意图（生成计划里这个分类只有一个）→ 合成一条：留前一条，空的槽位 / 回复用后一条补；
    合完和生成计划对上了就把整段 intent_class 按诉求个数改对。返回改了什么。"""
    items, out = _items(rec), std["output"]
    intents = out.get("intents") or []
    keys = [(x.get("category"), x.get("subcategory")) for x in intents]
    if not items or len(set(keys)) == len(keys):
        return []
    keep, fixes = [], []
    for x, k in zip(intents, keys):
        first = next((y for y in keep if (y.get("category"), y.get("subcategory")) == k), None)
        if first is None or keys.count(k) <= items.count(k):
            keep.append(x)
            continue
        for f, v in (x.get("slots") or {}).items():
            if v not in (None, "", []) and (first.get("slots") or {}).get(f) in (None, "", []):
                first.setdefault("slots", {})[f] = v
        if first.get("answer") in (None, "") and x.get("answer"):
            first["answer"] = x["answer"]
        fixes.append(f"意图 {x.get('no')}（{k[0]} / {k[1]}）和意图 {first.get('no')} 是同一个诉求 → 合成一条")
    if not fixes:
        return []
    for i, x in enumerate(keep, 1):
        x["no"] = i
    out["intents"] = keep
    mine = [(x.get("category"), x.get("subcategory")) for x in keep]
    c = out.get("intent_class")
    if sorted(mine) == sorted(items) and isinstance(c, dict):
        exp = cs_intents.make(mine)
        c.update(level1=exp["level1"], level2=exp["level2"])
    return fixes


def turn_problems(std):
    """CS 推理 / 总结里说的「第 N 轮」要和 turns[].turn 对得上：引的原话在那一轮、说的角色是那一轮的 role；诉求轮次是游客发言。
    （模型常把数组下标当轮次，turns[5] 说成第 5 轮。）"""
    turns = {t.get("turn"): t for t in (std.get("raw") or {}).get("turns") or [] if isinstance(t.get("turn"), int)}
    if not turns:
        return []
    norm = lambda v: _WS.sub("", str(v or ""))
    texts = [(f"第 {x.get('no')} 步", x.get("content") or "") for x in std["reasoning"]["steps"]] + [("总结", std["reasoning"].get("summary") or "")]
    out = []
    for where, txt in texts:
        for m in _TURN_QUOTE.finditer(txt):
            ns, q = [int(n) for n in re.findall(r"\d+", m.group(1))], norm(m.group(2))
            if any(q in norm((turns.get(n) or {}).get("text")) for n in ns):
                continue
            real = [k for k, t in turns.items() if q in norm(t.get("text"))]
            if real:
                out.append(f"{where}说「第 {m.group(1)} 轮」的原话「{m.group(2)}」实际在第 {real[0]} 轮（turn 值）；说轮次要用 turns[].turn，不用数组下标")
        for i, rx in enumerate(_TURN_ROLE):
            for m in rx.finditer(txt):
                nums, who = (m.group(1), m.group(2)) if i == 0 else (m.group(2), m.group(1))
                bad = [int(n) for n in re.findall(r"\d+", nums) if int(n) in turns and turns[int(n)].get("role") != _ROLE[who]]
                bad += [int(n) for n in re.findall(r"\d+", nums) if int(n) not in turns]
                if bad:
                    out.append(f"{where}说第 {'、'.join(map(str, bad))} 轮是{who}，和对话对不上（核对 turns[].turn 和 role；最多 {max(turns)} 轮）")
    for x in std["output"].get("intents") or []:
        t = turns.get(x.get("turn"))
        if x.get("turn") is not None and (t is None or t.get("role") != "user"):
            out.append(f"意图 {x.get('no')} 的 turn = {x.get('turn')} 不是游客发言的轮次（写诉求所在轮次的 turn 值）")
    return list(dict.fromkeys(out))


def check(task, std, rec=None):
    """标准 JSON 校验 + 和生成时答案的一致性。"""
    problems = standard.validate(std)
    if task == "CS" and rec is not None:
        want = _intent_class(rec)
        got = std["output"].get("intent_class")
        if want and got != want:
            problems.append(f"CS 整段分类应为生成时的 {want['level1']} / {want['level2']}，现在是 {(got or {}).get('level1')} / {(got or {}).get('level2')}")
        items = _items(rec)
        mine = [(x.get("category"), x.get("subcategory")) for x in std["output"].get("intents") or []]
        if want and want["level1"] == cs_intents.NO_INTENT and (mine or not std["output"].get("no_business_intent")):
            problems.append(f"CS 整段是无业务意图（{want['level2']}）：intents 应为 []、no_business_intent 应为 true，"
                            f"现在 intents 是 {'；'.join(f'{a} / {b}' for a, b in mine) or '[]'}")
        elif items and want and want["level2"] != "多意图超限" and sorted(mine) != sorted(items):
            problems.append(f"CS 各诉求分类应为 {'；'.join(f'{a} / {b}' for a, b in items)}（生成计划），现在是 {'；'.join(f'{a} / {b}' for a, b in mine) or '无'}")
    if task == "CS":
        problems += turn_problems(std)
    if task == "NAR":
        attrs = {f.get("attr") for f in (std["raw"].get("sub_poi_knowledge") or {}).get("facts") or []}
        bad = [x["attr"] for x in std["output"]["dropped_facts"] if x["attr"] not in attrs]
        if bad:
            problems.append(f"NAR dropped_facts 里的 {'、'.join(bad)} 不是知识库的知识点（facts[].attr）")
    return problems


# ---------------------------------------------------------------- 调模型
RETRIES = 2  # 校验没过时带着问题让模型自修几次


def label(task, rec, cfg, run_id="", call=None, retries=RETRIES):
    """一条生成记录 → 标准 JSON（带模型写的感知 + 推理）。程序能改对的就地改（轮次）；校验没过的带着问题让模型自修，最多 retries 次；
    返回问题最少的一版。"""
    from workbench.core import llm
    call = call or (lambda text: llm.call_json(cfg, text))
    base = skeleton(task, rec, run_id)
    best, problems_prev, t0, rids, attempts = None, None, time.time(), [], 0
    for _ in range(retries + 1):
        attempts += 1
        try:
            _, _, meta, js = call(build_prompt(task, base, problems_prev, rec))
        except Exception as e:  # noqa: BLE001  调用失败 / JSON 修不好
            if best is None:
                return dict(std=None, status="failed", problems=[f"{type(e).__name__}: {e}"], elapsed=round(time.time() - t0, 1),
                            attempts=attempts, request_ids=rids)
            break
        rids.append((meta or {}).get("request_id"))
        std, extra = assemble(task, base, js if isinstance(js, dict) else {})
        fixed = fix_turn_refs(std) + fix_dup_intents(std, rec) if task == "CS" else []
        probs = extra + check(task, std, rec)
        if best is None or len(probs) < len(best[1]):
            best = (std, probs, fixed)
        if not probs:
            break
        problems_prev = probs
    std, probs, fixed = best
    std["meta"].update(model=cfg.get("ai_model") or "", labeled_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    mm = standard.mm_checks(std)
    std["quality"] = {"needs_review": bool(probs), "checks": [{"rule": "标准 JSON 校验（Schema + 任务规则 + 与生成答案一致）", "pass": not probs}] + mm,
                      "flags": probs[:30]}
    return dict(std=std, status="ok" if not probs else "review", problems=probs, elapsed=round(time.time() - t0, 1),
                attempts=attempts, request_ids=[r for r in rids if r], fixed=fixed)


def attach(kind, rec, cfg, run_id="", call=None):
    """生成流程里调用（工作线程）：给一条刚生成的记录写思维链，结果放 rec["_cot"]，source.cot 记状态。kind：cs / eval / narr。"""
    task = KIND_TASK.get(kind)
    if not task:
        return None
    res = label(task, rec, cfg, run_id, call=call)
    rec["_cot"] = res
    rec.setdefault("source", {})["cot"] = dict(status=res["status"], dataset=standard.DATASET[task], prompt_version=PROMPT_VERSION,
                                               problems=len(res["problems"]))
    if res.get("fixed") or res.get("attempts", 1) > 1:  # 自修记录：程序改对的轮次、模型重写了几次
        rec["source"]["cot"].update(fixed=res.get("fixed") or None, attempts=res.get("attempts"))
    return res


def safe_attach(kind, rec, cfg, run_id="", enabled=True, log=print):
    """attach 的保护版：思维链出错不影响生成记录本身（记 failed，导出时没有这条的标准 JSON）。"""
    if not enabled:
        return None
    try:
        return attach(kind, rec, cfg, run_id)
    except Exception as e:  # noqa: BLE001
        rec["_cot"] = dict(std=None, status="failed", problems=[f"{type(e).__name__}: {e}"])
        rec.setdefault("source", {})["cot"] = dict(status="failed", prompt_version=PROMPT_VERSION, problems=1)
        log(f"  思维链失败：{type(e).__name__}: {e}")
        return None


def take(rec):
    """从生成记录里取出思维链结果（生成记录本身不带它）。"""
    return rec.pop("_cot", None) if isinstance(rec, dict) else None


def count(stats, res):
    """生成统计里加上思维链：cot_ok / cot_review / cot_failed。"""
    if res:
        k = "cot_" + res.get("status", "failed")
        stats[k] = stats.get(k, 0) + 1


def summary(stats):
    """完成日志里的思维链统计。"""
    n = {k: stats.get("cot_" + k, 0) for k in ("ok", "review", "failed")}
    return f"思维链：通过 {n['ok']}，需复核 {n['review']}，失败 {n['failed']}。" if any(n.values()) else ""


def save(res, cur=None, out_dir=None, run_id=""):
    """存思维链结果：写库（思维链表，和生成记录同一个连接）和 / 或批次目录的 cot_std.jsonl。"""
    if not res or not res.get("std"):
        return res
    if cur is not None:
        from workbench.repositories import cot_store
        cot_store.save(cur, res["std"], res["status"], res["problems"], run_id)
    if out_dir is not None:
        with (out_dir / "cot_std.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(res["std"], ensure_ascii=False) + "\n")
    return res


def load_file(path, log=print):
    """批次目录里的 cot_std.jsonl 补写进思维链表（和 dialogs.jsonl 补写进库配套；同一条覆盖）。返回写入条数。"""
    from workbench.core import db
    from workbench.repositories import cot_store
    p = Path(path)
    if not p.exists():
        return 0
    n = 0
    with db.cursor() as cur:
        cot_store.ensure(cur)
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                std = json.loads(line)
                q = std.get("quality") or {}
                cot_store.save(cur, std, "review" if q.get("needs_review") else "ok", q.get("flags") or [])
                n += 1
    log(f"已写入 {n} 条思维链（{p.name}）")
    return n


# ---------------------------------------------------------------- 导出：标准 JSON / 微调样本
EXPORT_FORMATS = {
    "std_jsonl": "标准 JSON（ai-label/2.0：感知 + 五步推理 + 结果，一行一条）",
    "sft_jsonl": "微调样本（<think>感知 + 五步推理</think><answer>结果</answer>）",
    "swift_jsonl": "微调样本（ms-swift / LLaMA-Factory 格式）",
    "sharegpt_jsonl": "微调样本（ShareGPT：conversations + images）",
    "alpaca_jsonl": "微调样本（Alpaca：instruction / input / output）",
}
TRAIN_STYLE = {"sft_jsonl": "think", "swift_jsonl": "swift", "sharegpt_jsonl": "sharegpt", "alpaca_jsonl": "alpaca"}


def export_line(std, fmt, include_review=True):
    """一条标准 JSON → 导出的一行；需复核的不进微调样本（include_review 只管标准 JSON）。没有返回 None。"""
    if not std:
        return None
    review = (std.get("quality") or {}).get("needs_review")
    if fmt == "std_jsonl":
        return json.dumps(std, ensure_ascii=False) + "\n" if include_review or not review else None
    if review:
        return None
    row = standard.to_train(std, TRAIN_STYLE[fmt])
    return json.dumps(row, ensure_ascii=False) + "\n"


def export_rows(dataset, ids, fmt):
    """一批记录 ID → 导出行（没有思维链的、需复核的（微调样本）跳过）。"""
    from workbench.repositories import cot_store
    stds = cot_store.load(dataset, ids)
    return [x for x in (export_line(stds.get(str(i)), fmt) for i in ids) if x]


# ---------------------------------------------------------------- 补写：已生成、还没有思维链的数据
DS_DATASET = {"cs": "cs_label", "eval": "ge_label", "narr": "nar_label"}


def _records(kind, filters):
    """从 MySQL 流式读生成记录（完整 JSONL：L1 + 答案 + source）。"""
    if kind == "cs":
        from workbench.services.synth import cs_synth
        it = cs_synth.export_iter(filters, "jsonl")
    else:
        from workbench.services.synth import guide_synth
        it = guide_synth.export_iter(kind, filters, "jsonl")
    for chunk in it:
        for line in chunk.splitlines():
            if line.strip():
                yield json.loads(line)


def outdated(task, rec, std):
    """已存的思维链是否不符合当前口径（客户《标注规则 T1-T4》适配后）：返回原因，符合返回 None。
    - 校验不过（如 CS 回复写「以公告为准」没置空、CS 推理把数组下标当轮次、GE 评分 / 未收录说法判错、SEN 照抄率超标）；
    - GE：按当前口径从生成答案重算的结果（严重度、未收录不判错、5 档评分、合规命中即违规）和已存的不一致。"""
    if not std:
        return "没有思维链"
    probs = standard.validate(std) + (turn_problems(std) if task == "CS" else [])
    if probs:
        return probs[0]
    if task == "GE":
        want, got = ge_output(_raw(task, rec), rec.get("eval_result") or {}), std.get("output") or {}
        key = lambda o: (o.get("score"), o.get("refused"), (o.get("fact_accuracy") or {}).get("value"),  # noqa: E731
                         [(e.get("said"), e.get("severity")) for e in (o.get("fact_accuracy") or {}).get("errors") or []],
                         (o.get("logic") or {}).get("value"), (o.get("compliance") or {}).get("value"))
        if key(want) != key(got):
            return f"GE 结果按当前 T3 口径应为 评分 {want.get('score')} / 事实 {want['fact_accuracy']['value']} / 合规 {want['compliance']['value']}"
    return None


def backfill(kind, cfg, limit=0, workers=4, redo=False, filters=None, log=print, should_stop=lambda: False, recheck=False,
             progress=lambda done, total: None):
    """给 MySQL 里已生成、还没有思维链的记录补写（redo=True 连已有的一起重写；
    recheck=True 只重写已有但不符合当前口径的（outdated），没有思维链的也补）。返回统计。"""
    from concurrent.futures import ThreadPoolExecutor
    from workbench.core import db
    from workbench.repositories import cot_store, watermark
    task, ds = KIND_TASK[kind], DS_DATASET[kind]
    cot_store.ensure()
    run_id = watermark.new_run_id()
    stats = dict(total=0, skipped=0, outdated=0)
    batch, todo, reasons = [], [], {}

    def flush():
        ids = [_id(task, r) for r in batch]
        if recheck:
            stds = cot_store.load(ds, ids)
            for r in batch:
                why = outdated(task, r, stds.get(str(_id(task, r))))
                if why:
                    stats["outdated"] += why != "没有思维链"
                    reasons[why.split("：")[0][:40]] = reasons.get(why.split("：")[0][:40], 0) + 1
                    todo.append(r)
                else:
                    stats["skipped"] += 1
            batch.clear()
            return
        have = set() if redo else cot_store.have(ds, ids)
        for r in batch:
            if _id(task, r) in have:
                stats["skipped"] += 1
            else:
                todo.append(r)
        batch.clear()
    for rec in _records(kind, dict(filters or {})):
        batch.append(rec)
        if len(batch) >= 500:
            flush()
        if limit and len(todo) >= limit:
            break
    flush()
    todo = todo[:limit] if limit else todo
    if recheck:
        log(f"{standard.TASK_NAME[task]}：按当前口径复查，要重写 {len(todo)} 条（不符合口径 {stats['outdated']} 条，其余没有思维链），"
            f"符合口径跳过 {stats['skipped']} 条；原因：" + ("；".join(f"{k} {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])[:8]) or "无"))
    else:
        log(f"{standard.TASK_NAME[task]}：要补写思维链 {len(todo)} 条（已有思维链跳过 {stats['skipped']} 条），并发 {workers}，任务 {run_id}")

    def one(rec):
        return None if should_stop() else label(task, rec, cfg, run_id)
    stats["todo"] = len(todo)
    progress(0, len(todo))
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex, db.cursor() as cur:
        for n, res in enumerate(ex.map(one, todo), 1):
            progress(n, len(todo))
            if res is None:
                stats["cancelled"] = stats.get("cancelled", 0) + 1
                continue
            stats["total"] += 1
            count(stats, res)
            if res.get("std"):
                cot_store.save(cur, res["std"], res["status"], res["problems"], run_id)
            if res["status"] != "ok":
                log(f"  [{n}/{len(todo)}] {_id(task, todo[n - 1])} {'需复核' if res['status'] == 'review' else '失败'}：{'；'.join(res['problems'][:2])[:200]}")
            if n % 20 == 0 or n == len(todo):
                log(f"  进度 {n}/{len(todo)}。{summary(stats)}")
    log(f"完成。{summary(stats) or '没有要补写的'}")
    return stats


def main(argv=None):
    import argparse
    from workbench.config import settings
    from workbench.core import llm
    from workbench.repositories import settings as settings_repo
    ap = argparse.ArgumentParser(description="给已生成的训练数据补写多模态思维链（ai-label/2.0 标准 JSON，存思维链表）")
    ap.add_argument("--ds", choices=sorted(DS_DATASET), required=True, help="cs 智能客服对话 / eval 讲解内容评价 / narr 个性化讲解")
    ap.add_argument("--limit", type=int, default=20, help="本次最多几条（0 = 不限）")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--redo", action="store_true", help="已有思维链的也重写")
    ap.add_argument("--recheck", action="store_true", help="按当前口径复查已有思维链，只重写不符合的（客户 T1-T4 适配后用；--limit 0 全量）")
    ap.add_argument("--dry-run", action="store_true", help="和 --recheck 一起用：只统计不符合口径的条数和原因，不调模型")
    ap.add_argument("--scenic", default="", help="只补这些景区（名称或 ID，逗号分隔）")
    ap.add_argument("--sid", default="", help="只补这些记录 ID（逗号分隔）")
    ap.add_argument("--profile", default=str(settings.rel(settings.browser.profile_dir)))
    a = ap.parse_args(argv)
    cfg = llm.config(settings_repo.DbPrefs(Path(a.profile) / "hq_prefs.json", readonly=True))
    if a.recheck and a.dry_run:
        st = backfill(a.ds, cfg, a.limit, a.workers, False, dict(scenic=a.scenic, sid=a.sid), log=lambda m: print(m, flush=True),
                      should_stop=lambda: True, recheck=True)
        return 0
    if not cfg.get("ai_api_key"):
        raise SystemExit("没有 AI 的 API Key：在工作台「设置 → AI 判断」里填，或设置环境变量 ARK_API_KEY")
    st = backfill(a.ds, cfg, a.limit, a.workers, a.redo, dict(scenic=a.scenic, sid=a.sid), log=lambda m: print(m, flush=True), recheck=a.recheck)
    return 0 if not st["total"] or st.get("cot_ok") or st.get("cot_review") else 1
