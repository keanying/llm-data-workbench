"""生成「七个数据集 · 标注样例说明」HTML：每个数据集按 要求 → 输入（原始数据 + 字段解释）→ 思维链（逐步怎么写）→ 输出（结果字段 + 取值）讲清楚。

    python docs/样例/build_dataset_guide.py      →  docs/样例/七个数据集_标注样例说明.html（单文件，离线可开）

- IMG / CS / GE / NAR：取 标准JSON_五个数据集.json 里已校验的样例；
- SEN / REC / PRI：用《数据集列表和参考》给的数据样例原样作输入，标注结果在本文件里按规则写出，并做基本校验
  （SEN 按 Schema 的 out_sen 校验、quote 必须是原文、观点 10~30 字；REC 话术里的规则必须能在产品描述里找到；PRI 的数值由代码算）。
"""
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from workbench.services.labeling import standard as S  # noqa: E402

OUT = HERE / "七个数据集_标注样例说明.html"
STD = {x["sample_id"]: x for x in json.loads((HERE / "标准JSON_五个数据集.json").read_text(encoding="utf-8"))}
SCHEMA = json.loads((ROOT / "docs" / "schema" / "ai_label.schema.json").read_text(encoding="utf-8"))


# ================================================================ 小工具
def get(obj, path):
    """raw 路径取值：a.b、a[0].b。"""
    cur = obj
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            cur = cur[int(part[1:-1])] if isinstance(cur, list) and len(cur) > int(part[1:-1]) else None
        else:
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur is None:
            return None
    return cur


def short(v, n=70):
    if v is None:
        return '<span class="null">null</span>'
    if isinstance(v, (dict, list, bool)):
        s = json.dumps(v, ensure_ascii=False)
    else:
        s = str(v)
    s = s if len(s) <= n else s[:n] + "…"
    return html.escape(s)


def esc(s):
    return html.escape(str(s))


def jblock(obj, title, open_=False):
    s = json.dumps(obj, ensure_ascii=False, indent=2)
    return f'<details class="json"{" open" if open_ else ""}><summary>{esc(title)}</summary><pre>{esc(s)}</pre></details>'


def in_table(raw, rows):
    """输入字段表：(路径, 含义, 标注时怎么用)。值从 raw 里取。"""
    body = "".join(f"<tr><td><code>{esc(p)}</code></td><td>{m}</td><td class='v'>{short(get(raw, p))}</td><td>{u}</td></tr>" for p, m, u in rows)
    return f'<div class="tw"><table><thead><tr><th>字段</th><th>含义</th><th>本例取值</th><th>标注时怎么用</th></tr></thead><tbody>{body}</tbody></table></div>'


def out_table(out, rows):
    """输出字段表：(路径, 含义, 取值范围 / 码表)。值从 output 里取。"""
    body = "".join(f"<tr><td><code>{esc(p)}</code></td><td>{m}</td><td>{r}</td><td class='v'>{short(get(out, p), 90)}</td></tr>" for p, m, r in rows)
    return f'<div class="tw"><table><thead><tr><th>字段</th><th>含义</th><th>取值范围 / 码表</th><th>本例结果</th></tr></thead><tbody>{body}</tbody></table></div>'


def steps_html(steps):
    """思维链：(步骤名, 这一步要做什么（通用规则）, 本例写的内容)。"""
    items = "".join(f'<li><div class="sh"><b>{esc(n)}</b><span>{esc(r)}</span></div><p>{esc(c)}</p></li>' for n, r, c in steps)
    return f'<ol class="steps">{items}</ol>'


def kv(rows):
    return "".join(f"<tr><th>{esc(k)}</th><td>{v}</td></tr>" for k, v in rows)


def req(data, rule, tool=None):
    rows = [("数据要求", esc(data)), ("标注规则", esc(rule))] + ([("工具规划", esc(tool))] if tool else [])
    return f'<table class="req">{kv(rows)}</table>'


def issues(lst):
    return '<ul class="issues">' + "".join(f"<li>{x}</li>" for x in lst) + "</ul>"


def callout(text, kind="note"):
    return f'<div class="callout {kind}">{text}</div>'


def std_steps(x, rules):
    return [(f"{s['no']} {s['stage']} · {s['title']}", rules[i], s["content"]) for i, s in enumerate(x["reasoning"]["steps"])]


# ================================================================ 1 IMG
def sec_img():
    x = STD["imgl_PFTSCE01001756_2565650886173364356_v1"]
    y = STD["imgl_PFTSCE01001756_5360155062386798170_v1"]
    raw, out = x["raw"], x["output"]
    rules = ["说主体是什么、光线和遮挡怎么样，判断这张图能不能用",
             "列出至少 2 个图里直接看得到的特征（层数、颜色、顶部造型、材质、参照物、匾额文字……），每个带 bbox",
             "拿特征逐个对照 3 个候选的资料（类型、核心景点）",
             "两个干扰项逐个点名排除，各给一条图中依据；记录边界情况（局部特写 / 同框多主体 / 夜景逆光）",
             "结论 = 来源景区；写出景区名"]
    cand_rows = "".join(f"<tr><td>{c['no']}</td><td>{esc(c['name'])}</td><td>{esc(c['region'])}</td><td>{esc(c['sub_type'])}</td><td>{short(c['core'])}</td>"
                        f"<td>{'<b class=ok>来源（答案）</b>' if c['scenic_id'] == raw['scenic_id'] else '干扰项'}</td></tr>" for c in x["prelabel"]["candidates"])
    perc_rows = "".join(f"<tr><td>{p['id']}</td><td>{esc(p['aspect'])}</td><td>{esc(p['desc'])}</td><td class='v'>{esc(p['region'].get('bbox') or '整图')}</td><td>{esc(p['clarity'])}</td></tr>"
                        for p in x["perception"])
    y_cands = "".join(f"<tr><td>{c['no']}</td><td>{esc(next(k['name'] for k in y['prelabel']['candidates'] if k['no'] == c['no']))}</td><td><b>{esc(c['decision'])}</b></td><td>{esc(c['reason'])}</td></tr>"
                      for c in y["output"]["candidates"])
    return f"""
<p class="lead">输入一张游客点评图 + 3 个候选景区，输出「图里是哪个景区」以及看图得出结论的依据。<b>结果一定是来源景区</b>，另外两个是排除项。</p>
{req("原始图片数据及候选集列表", "目标景区 + 视觉推理（主体 - 材质 - 环境 + 逐一排除）", "AI 预标生成候选集")}
{callout("<b>引导标注（img_label_v3）</b>：标注时告诉模型哪个候选是来源景区，结果必须选它，另两个必须排除；模型只负责写依据。"
         "局部特写、夜景这类画面照样选来源，把情况记在 <code>boundary</code>、置信度调低。不再出现「无法判断」「错配」。"
         "导出的训练样本里<b>不带</b>「哪个是来源」，模型学的是从图推到答案。")}

<h3>① 输入：原始数据</h3>
<p>一行图片交付数据（<code>ods_prd_poi_image_di</code>）+ 平台生成的 3 个候选（<code>prelabel</code>）。带 🔒 的字段会泄漏答案，训练样本里不给模型看。</p>
{in_table(raw, [
    ("image_url", "图片链接", "<b>唯一要看的媒体</b>，所有特征都从这张图里找"),
    ("width", "图片宽（像素）", "bbox 换算像素坐标时用"),
    ("height", "图片高（像素）", "同上"),
    ("image_id", "图片 ID", "和 scenic_id 拼成标注任务 ID"),
    ("scenic_id", "🔒 来源景区 ID", "就是答案，用来确定候选里哪个是来源"),
    ("scenic_name", "🔒 来源景区名称", "就是答案；推理里不能直接引用这个字段"),
    ("poi_name", "🔒 携程 POI 名称", "同上，不给模型"),
    ("province", "🔒 省", "会暴露地域，不给模型"),
    ("review_id", "🔒 点评 ID", "溯源用"),
    ("data_source", "数据来源", "只记录，不参与判断"),
])}
<p><b>3 个候选</b>（顺序打乱；干扰项按「同子类型 → 同主类型 → 名称同类」从像到不像挑、不同城市）：</p>
<div class="tw"><table><thead><tr><th>字母</th><th>候选景区</th><th>地区</th><th>子类型</th><th>核心景点（给模型看）</th><th>身份</th></tr></thead><tbody>{cand_rows}</tbody></table></div>

<h3>② 先看图：感知（每个特征带位置）</h3>
<p>只写看到的，不写景区名（匾额上读出的字除外）。<code>bbox = [x1, y1, x2, y2]</code>，按图片宽高归一化到 0~1000，左上角为原点。</p>
<div class="tw"><table><thead><tr><th>编号</th><th>维度</th><th>看到了什么</th><th>bbox</th><th>清晰度</th></tr></thead><tbody>{perc_rows}</tbody></table></div>

<h3>③ 思维链：5 步推理</h3>
{steps_html(std_steps(x, rules))}
<p class="sum"><b>推理描述（80~200 字，把 5 步连成一段）：</b>{esc(x["reasoning"]["summary"])}</p>

<h3>④ 输出：标注结果</h3>
{out_table(out, [
    ("result_type", "结果类型", "match = 选中候选；invalid = 预检无效（链接失效 / 纯色图 / 过小，不调模型）"),
    ("result", "标注结果", "选中的景区名称（= 来源景区）"),
    ("candidate_no", "选中的字母", "A / B / C"),
    ("candidates[0].decision", "候选 A 的判定", "选中 / 排除"),
    ("candidates[0].reason", "候选 A 的理由", "拿图中特征对比这个候选，不能一句「不像」"),
    ("candidates[1].decision", "候选 B 的判定", "选中 / 排除"),
    ("candidates[1].reason", "候选 B 的理由", "同上"),
    ("candidates[2].decision", "候选 C 的判定", "选中 / 排除"),
    ("candidates[2].reason", "候选 C 的理由", "同上"),
    ("boundary", "边界情况", "无 / 局部特写或遮挡 / 同框多主体 / 夜景雾天逆光"),
])}
{jblock(out, "output 完整 JSON", True)}

<h3>第二个例子：只拍到局部，照样选中来源</h3>
<p>图里只有八角亭内部、井口和一段红墙，看不到主殿。按引导标注照样选来源，用看得到的构件作依据，<code>boundary</code> 记「局部特写或遮挡」，置信度 {y["meta"]["confidence"]}。</p>
<div class="tw"><table><thead><tr><th>字母</th><th>候选</th><th>判定</th><th>理由</th></tr></thead><tbody>{y_cands}</tbody></table></div>
<p class="sum"><b>推理描述：</b>{esc(y["reasoning"]["summary"])}</p>

<h3>质检（程序自动查，没过的让模型重写一次，仍没过标「需复核」）</h3>
<ul class="dots"><li>结果必须是来源景区那个字母</li><li>推理描述 80~200 字，结论写出景区名</li><li>至少 2 个可验证特征，带有效 bbox</li>
<li>两个排除项都点名，各有具体理由</li><li>不能用图外知识（年代、高度、「地标」「著名」）和无依据断言（「显然」「一看就是」）</li>
<li>不能写「已知答案」「来源景区」「正确答案」这类透露答案的话</li></ul>
"""


# ================================================================ 2 CS
def sec_cs():
    x = STD["csl_cs_20260701_3056388360_v1"]
    y = STD["csl_cs_20260815_000231_v1"]
    raw, out = x["raw"], x["output"]
    rules = ["逐轮读对话，找出游客的诉求句；客服发的卡片、游客发的图片 / 语音先看懂",
             "每个诉求拆出：意图候选、意图主体（问的是什么）、槽位（票种、设施、日期、人数……）",
             "对照意图码表和拆分口径：同一主体同一诉求类型合并，不同的拆开，最多 3 个",
             "寒暄、告知不另立意图；对话里没有的槽位不补，客服没答的不编",
             "按出现顺序输出：意图 → 意图主体 → 问题 → 答案"]
    turns = "".join(f"<tr><td>{t['turn']}</td><td>{'游客' if t['role'] == 'user' else '客服'}</td><td>{esc(t['msg_type'])}</td><td>{esc(t['text'])}</td></tr>" for t in raw["turns"])
    intents = "".join(f"<tr><td>{i['no']}</td><td><b>{esc(i['intent'])}</b></td><td>{esc(i['item'])}</td><td>{esc(i['need'])}</td><td>{i['turn']}</td>"
                      f"<td class='v'>{short(i['slots'], 80)}</td><td>{esc(i['answer'])}</td></tr>" for i in out["intents"])
    y_int = "".join(f"<tr><td>{i['no']}</td><td><b>{esc(i['intent'])}</b></td><td>{esc(i['item'])}</td><td>{esc(i['need'])}</td><td>{i['turn']}</td>"
                    f"<td class='v'>{short(i['slots'], 80)}</td><td>{esc(i['answer'])}</td></tr>" for i in y["output"]["intents"])
    head = "<thead><tr><th>#</th><th>用户意图 intent</th><th>意图主体 item</th><th>问题 need</th><th>轮次</th><th>槽位 slots</th><th>答案 answer</th></tr></thead>"
    return f"""
<p class="lead">输入一通客服会话，<b>按顺序</b>提取「用户意图 → 意图主体 → 问题 → 答案」，用于训练客服模型。</p>
{req("原始数据（可拓展景区 POI 及知识库）；主题需归一为码表", "需按顺序提取用户意图、意图主体、问题及对应答案用于模型训练",
     "搭建意图识别、实体提取的工具链，为标注人员提供预设可选选项，降低标注工作量")}
{callout("<b>需求里的四个词 ↔ 输出字段</b>：用户意图 = <code>intent</code>（码表 6 选 1）；意图主体 = <code>item</code>（问的是什么：门票、停车场、大殿）；"
         "问题 = <code>need</code>（具体问什么）；答案 = <code>answer</code>（取自客服原话或知识库）。<code>slots</code> 是给工具链做下拉选项的结构化槽位。")}

<h3>① 输入：原始数据（会话）</h3>
{in_table(raw, [
    ("session_id", "会话 ID", "样本主键"),
    ("channel", "渠道", "只记录"),
    ("scenic_name", "景区名称", "确定问的是哪个景区"),
    ("start_time", "会话开始时间", "「明天」「周六」按它换算成日期"),
    ("turns[0].role", "说话方", "user 游客 / agent 客服；意图只从游客的话里提"),
    ("turns[0].msg_type", "消息类型", "text / image / voice / card；图片、语音、卡片也要看"),
    ("turns[4].text", "第 5 轮内容（卡片）", "卡片的文字和客服报价互相印证"),
])}
<div class="tw"><table><thead><tr><th>轮</th><th>谁</th><th>类型</th><th>内容</th></tr></thead><tbody>{turns}</tbody></table></div>

<h3>② 思维链：5 步推理</h3>
{steps_html(std_steps(x, rules))}

<h3>③ 输出：意图列表（按顺序）</h3>
<div class="tw"><table>{head}<tbody>{intents}</tbody></table></div>
{out_table(out, [
    ("intents[0].intent", "用户意图（码表）", "政策 / 状态 / 收费 / 导览 / 办理 / 未覆盖"),
    ("intents[0].item", "意图主体", "同义归一的通用名：门票、停车场、卫生间、观光车……"),
    ("intents[0].need", "问题", "一句话写清问什么"),
    ("intents[0].turn", "出自第几轮", "游客说这句话的轮次"),
    ("intents[0].slots.ticket_type", "槽位 · 票种", "成人票 / 儿童票 / 学生票 / 老人票 / 联票 / 套票 / 年卡……"),
    ("intents[0].slots.need_type", "槽位 · 诉求类型", "收费：票价 / 是否收费 / 优惠条件；状态：是否提供 / 是否开放 / 开放时间 / 排队时长；导览：位置 / 路线；办理：办理方式 / 进度查询"),
    ("intents[0].answer", "答案", "取自客服原话 / 卡片；没答的照原话写「以公告为准」，不编"),
    ("no_business_intent", "整通会话没有业务诉求", "true / false（纯寒暄、骚扰时为 true）"),
])}
{jblock(out, "output 完整 JSON")}

<h3>码表（主题归一，工具链里做成下拉选项）</h3>
<div class="tw"><table><thead><tr><th>intent</th><th>什么时候用</th><th>常见 need_type / policy</th></tr></thead><tbody>
<tr><td>收费</td><td>问钱：票价、是否收费、优惠</td><td>票价 / 是否收费 / 优惠条件</td></tr>
<tr><td>状态</td><td>问有没有、开没开、几点开、排多久</td><td>是否提供 / 是否开放 / 开放时间 / 排队时长</td></tr>
<tr><td>导览</td><td>问在哪、怎么走</td><td>位置 / 路线</td></tr>
<tr><td>政策</td><td>问规定</td><td>policy：门票包含范围 / 优惠政策 / 退改规则 / 预约规则 / 入园规则 / 携带规定</td></tr>
<tr><td>办理</td><td>要办事：退票、改签、开发票、查进度</td><td>办理方式 / 进度查询</td></tr>
<tr><td>未覆盖</td><td>和景区业务有关但不属于以上</td><td>其他</td></tr>
</tbody></table></div>

<h3>第二个例子：图片 + 语音，「这个大殿」靠照片确定</h3>
<p>第 3 轮游客发照片，第 4 轮语音问「这个大殿能进去吗、门票含不含」，第 6 轮问厕所。同一主体（大殿）问了两种不同的事，拆成 2 个意图。</p>
<div class="tw"><table>{head}<tbody>{y_int}</tbody></table></div>
"""


# ================================================================ 3 GE
def sec_ge():
    x = STD["gel_ge_20260630_00373484_v1"]
    raw, out = x["raw"], x["output"]
    rules = ["读转写；置信度 ≥ 0.7 才评；知识库版本不能晚于讲解日期",
             "逐句拎出事实陈述（位置、数字、年代、景点名……），评价性说法单独记",
             "每个事实点对照知识库：数值偏差超 ±2% 算错，年代 / 材质 / 形制错也算错",
             "知识库没收录的不下结论（放 not_judged）；排查推销、绝对化、低俗、缺安全提示",
             "三个维度的结论 + 1~5 分 + 评语（错误要给出按知识库修正后的说法）"]
    errs = "".join(f"<tr><td>{esc(e['point'])}</td><td>{esc(e['said'])}</td><td>{esc(e['correct'])}</td><td><code>{esc(e['kb_ref'])}</code></td><td><b>{esc(e['severity'])}</b></td></tr>"
                   for e in out["fact_accuracy"]["errors"])
    return f"""
<p class="lead">输入一段讲解词（录音转写）+ 景区知识库，输出事实准确性、连贯性、服务合规性三个维度的评价，错误按知识库给出修正，并写评语。</p>
{req("讲解词 + 景区 POI + 景区知识库；枚举值需归一",
     "明确标注维度包含事实准确性（正确 / 错误 / 无法确认，错误需按知识库修正）、连贯性（连贯 / 不连贯 / 无法考证）、服务合规性（排查推销、绝对化等问题）及评语")}

<h3>① 输入：原始数据</h3>
{in_table(raw, [
    ("guide_clip.asr_text", "讲解录音转写", "<b>被评价的对象</b>，逐句拎事实点"),
    ("guide_clip.asr_confidence", "转写置信度", "低于 0.7 不评（拒答）"),
    ("guide_clip.source", "录音来源", "录音笔 / 讲解器……，口播语气词不算逻辑问题"),
    ("guide_clip.duration_sec", "时长（秒）", "只记录"),
    ("kb_entry.kb_version", "知识库版本日期", "不能晚于讲解日期"),
    ("kb_entry.facts[4].attr", "知识条目名", "本例第 5 条 = 面积"),
    ("kb_entry.facts[4].value", "知识条目值", "<b>判对错的唯一依据</b>"),
    ("kb_entry.gaps", "知识库盲区", "讲到这些内容时不判对错"),
    ("poi.poi_name", "景区名称", "只记录"),
])}

<h3>② 思维链：5 步推理</h3>
{steps_html(std_steps(x, rules))}

<h3>③ 输出：三维度评价</h3>
<p><b>事实错误明细</b>（错误要按知识库修正）：</p>
<div class="tw"><table><thead><tr><th>错误点</th><th>讲解原话</th><th>按知识库修正</th><th>知识库出处</th><th>严重度</th></tr></thead><tbody>{errs}</tbody></table></div>
{out_table(out, [
    ("fact_accuracy.value", "事实准确性", "正确 / 错误 / 无法判断（需求文档叫「无法确认」）"),
    ("fact_accuracy.errors", "错误明细", "每处：错误点、原话、修正、出处、严重度（高 / 中 / 低）"),
    ("fact_accuracy.not_judged", "不下结论的说法", "知识库没收录的评价性说法"),
    ("logic.value", "连贯性", "连贯 / 不连贯 / 无法判断（需求文档叫「无法考证」）"),
    ("compliance.value", "服务合规性", "合规 / 有风险（绝对化用语）/ 违规（硬推销、低俗、缺安全提示）/ 无法判断"),
    ("score", "综合评分", "5 无问题；4 只有低级；3 有中级；2 有 1 处高级；1 有 ≥2 处高级或违规"),
    ("comment", "评语", "按 ①事实 ②逻辑 ③合规 分条写"),
    ("refused", "拒答", "转写置信度不够等无法评价时为 true"),
])}
{jblock(out, "output 完整 JSON")}

<h3>枚举归一</h3>
<div class="tw"><table><thead><tr><th>维度</th><th>需求文档写法</th><th>存储值（统一）</th></tr></thead><tbody>
<tr><td>事实准确性</td><td>正确 / 错误 / 无法确认</td><td>正确 / 错误 / 无法判断</td></tr>
<tr><td>连贯性</td><td>连贯 / 不连贯 / 无法考证</td><td>连贯 / 不连贯 / 无法判断</td></tr>
<tr><td>服务合规性</td><td>排查推销、绝对化等</td><td>合规 / 有风险 / 违规 / 无法判断</td></tr>
<tr><td>严重度</td><td>—</td><td>高（数值超 ±2%、年代 / 材质 / 形制错）/ 中（编了库里没有的细节）/ 低（表述不严谨）</td></tr>
</tbody></table></div>
{callout("「无法确认」「无法考证」统一存成「无法判断」，页面展示时可以换回需求文档的叫法。是否改成需求文档原词，请确认。", "warn")}
"""


# ================================================================ 4 NAR
def sec_nar():
    x = STD["narl_nar_20260630_05058812_v1"]
    raw, out = x["raw"], x["output"]
    rules = ["读画像（谁在听）、目标景点的知识和禁忌",
             "从知识库挑可用的知识点",
             "按画像定风格和篇幅：出游客群优先于兴趣标签；有孩子要让孩子听得懂",
             "写清舍弃了哪些知识、为什么；不加知识库以外的内容",
             "输出风格 + 讲解正文（不超字数上限）"]
    dropped = "".join(f"<tr><td>{esc(d['attr'])}</td><td>{esc(d['why'])}</td></tr>" for d in out["dropped_facts"])
    return f"""
<p class="lead">输入景区知识 + 目标景点 + 游客画像，<b>先按步骤写思考过程，再生成讲解正文</b>。</p>
{req("景区 POI 及知识 + 目标景点 + 画像信息；画像标签需归一", "采用思维链标注形式，要求标注人员按步骤输出思考过程后生成讲解正文")}

<h3>① 输入：原始数据</h3>
<p><code>visitor_profile</code>、<code>task_params</code> 用中文 key，是客户数据字典原样的结构，不改名。</p>
{in_table(raw, [
    ("poi.sub_poi_name", "目标景点", "讲解对象"),
    ("sub_poi_knowledge.facts[0].value", "知识：景区简介", "<b>讲解内容只能来自 facts</b>"),
    ("sub_poi_knowledge.taboos", "禁忌", "不编数字、不渲染野史、不评论宗教"),
    ("visitor_profile.出游客群名称", "出游客群（归一标签）", "定风格的第一依据"),
    ("visitor_profile.同行结构描述", "同行结构", "有孩子 → 讲得让孩子听懂"),
    ("visitor_profile.儿童年龄", "儿童年龄", "决定用词深浅"),
    ("visitor_profile.兴趣标签", "兴趣标签（归一标签）", "选讲哪些知识点"),
    ("task_params.字数上限", "字数上限", "硬约束，超了直接退回"),
    ("task_params.讲解风格", "指定风格", "null = 按画像自己定"),
    ("task_params.禁止事项", "禁止事项", "编造、绝对化、推销"),
    ("task_params.当前所处位置", "游客位置", "开场从哪里讲起"),
])}

<h3>② 思维链：5 步思考过程</h3>
{steps_html(std_steps(x, rules))}

<h3>③ 输出：风格 + 讲解正文</h3>
{out_table(out, [
    ("style", "讲解风格", "亲子趣味型 / 严谨学术型 / 幽默风趣型 / 文艺抒情型 / 简洁导览型（建议码表，待确认）"),
    ("style_basis", "定风格的依据", "写明按画像哪一条定的"),
    ("used_facts", "用到的知识条目", "知识库 attr 名"),
    ("char_count", "正文字数", "不含空白"),
    ("char_limit", "字数上限", "= task_params.字数上限"),
])}
<p><b>舍弃的知识点</b>：</p>
<div class="tw"><table><thead><tr><th>知识条目</th><th>为什么不讲</th></tr></thead><tbody>{dropped}</tbody></table></div>
<p class="sum"><b>讲解正文（{out["char_count"]} 字 / 上限 {out["char_limit"]}）：</b>{esc(out["text"])}</p>
{jblock(out, "output 完整 JSON")}

<h3>画像标签归一</h3>
<div class="tw"><table><thead><tr><th>标签</th><th>归一后的取值</th><th>原始数据里见过的写法</th></tr></thead><tbody>
<tr><td>出游客群</td><td>亲子家庭 / 情侣·夫妻 / 朋友结伴 / 独自旅行 / 老年游客 / 商务游客</td><td>「情侣夫妻」→ 情侣·夫妻；「亲子游」→ 亲子家庭</td></tr>
<tr><td>年龄段</td><td>18 以下 / 18-25 / 26-35 / 36-45 / 46-60 / 60 以上</td><td>由年龄换算，原值保留</td></tr>
<tr><td>兴趣标签 / 偏好景区类别</td><td>按客户标签字典原值，不另造</td><td>Top3 不足 3 个时按实际个数</td></tr>
</tbody></table></div>
"""


# ================================================================ 5 SEN（用户给的 3 条评论）
SEN_RAW = [
    {"review_id": 684169641, "poi_id": 75595, "poi_name": "故宫博物院", "user_id": "U70213984", "user_level": "V3", "rating": 2,
     "publish_time": "2026-08-09 18:42:07", "content": "这景区的演出太敷衍了，音响还差，而且门票卖这么贵，简直是坑人！不过厕所倒是挺干净的。",
     "content_len": 48, "images": ["https://dimg04.c-ctrip.com/images/r/20260809/a1.jpg"], "useful_count": 12, "source": "OTA评论",
     "travel_type": None, "reply": None, "is_deleted": 0},
    {"review_id": 684169702, "poi_id": 75595, "poi_name": "故宫博物院", "user_id": "U70220118", "user_level": "V1", "rating": 5,
     "publish_time": "2026-08-09 20:11:36", "content": "带娃来的，检票员小姐姐超有耐心，帮我们推车过了闸机😭 但是！！中间那个休息区连个遮阳的都没有，娃差点中暑。观光车等了40分钟…算了不说了",
     "content_len": 76, "images": [], "useful_count": 3, "source": "OTA评论", "travel_type": "亲子游", "reply": "感谢您的建议，我们已增设备用遮阳棚。", "is_deleted": 0},
    {"review_id": 684169815, "poi_id": 75595, "poi_name": "故宫博物院", "user_id": "U70224466", "user_level": "V2", "rating": 3,
     "publish_time": "2026-08-10 08:03:55", "content": "早上八点来的，人还不多，走完中轴线大概两个半小时。指示牌有点少，绕了两圈才找到出口。索道没坐，价格劝退。",
     "content_len": 52, "images": [], "useful_count": 8, "source": "小程序点评", "travel_type": None, "reply": None, "is_deleted": 0},
]


def fb(l1, l2, entity, pol, opinion, quote, img):
    return {"level1": l1, "level2": l2, "entity": entity, "polarity": pol, "opinion": opinion, "quote": quote, "image_support": img}


SEN_OUT = [
    {"discard": "正常标注", "feedbacks": [
        fb("景点项目", "演艺表演", "演出", "负面", "景区演出表演敷衍，不够用心", "这景区的演出太敷衍了", "无关"),
        fb("设施设备", "游玩设施", "演出音响", "负面", "演出音响效果差，听感不好", "音响还差", "无关"),
        fb("票务类型", "门票", "门票", "负面", "门票价格偏高，游客认为不值", "而且门票卖这么贵，简直是坑人", "无关"),
        fb("设施设备", "基础设施", "卫生间", "正面", "卫生间干净整洁，卫生状况好", "不过厕所倒是挺干净的", "无关")]},
    {"discard": "正常标注", "feedbacks": [
        fb("工作人员", "岗位", "检票员", "正面", "检票员很有耐心，帮推车过闸机", "检票员小姐姐超有耐心，帮我们推车过了闸机", "无图"),
        fb("设施设备", "基础设施", "休息区", "负面", "休息区缺少遮阳设施，孩子险中暑", "中间那个休息区连个遮阳的都没有，娃差点中暑", "无图"),
        fb("设施设备", "基础设施", "观光车", "负面", "观光车候车时间长，等了40分钟", "观光车等了40分钟", "无图")]},
    {"discard": "正常标注", "feedbacks": [
        fb("时间事件", "时间段", "早上八点", "正面", "早上八点入园人少，游览不拥挤", "早上八点来的，人还不多", "无图"),
        fb("地理位置", "区域", "中轴线", "中性", "中轴线游览全程约需两个半小时", "走完中轴线大概两个半小时", "无图"),
        fb("设施设备", "标识系统", "指示牌", "负面", "指示牌偏少，找出口要绕路", "指示牌有点少，绕了两圈才找到出口", "无图"),
        fb("票务类型", "其他", "索道票", "负面", "索道票价偏高，劝退未乘坐", "索道没坐，价格劝退", "无图")]},
]

SEN_STEPS = [
    [("① 读正文、配图和元数据", "评分 2 星，1 张配图。正文先批评演出敷衍、音响差、门票贵，最后夸厕所干净。生成本文档时没取到这张图，感知写「画面质量：图片无法加载」。"),
     ("② 拆评价片段（实体 + 评价点）", "拆出 4 个评价点：演出（敷衍）、音响（差）、门票（贵、坑人）、厕所（干净）。"),
     ("③ 对照三级码表、判极性", "演出 → 景点项目·演艺表演·演出；音响 → 设施设备·游玩设施·演出音响；门票 → 票务类型·门票·门票；厕所 → 设施设备·基础设施·卫生间（同义归一）。前三条负面，厕所正面。"),
     ("④ 合并、拆分与剔除", "演出「敷衍」和音响「差」是两个不同评价点，分开写；「简直是坑人」是对门票价格的情绪强化，并入门票一条。配图取不到，不能佐证任何一条，image_support 记「无关」。"),
     ("⑤ 输出反馈条目", "正常标注，4 条：演出负面、演出音响负面、门票负面、卫生间正面。")],
    [("① 读正文、配图和元数据", "评分 5 星但正文有 2 条负面，<b>情感以文字为准</b>，评分只作参考；没有配图；商家回复（reply）不是游客的评价，不参与标注。"),
     ("② 拆评价片段（实体 + 评价点）", "检票员（有耐心、帮推车）、休息区（没有遮阳，娃差点中暑）、观光车（等了 40 分钟）。「带娃来的」是背景，和 travel_type「亲子游」一致，本身没有评价。"),
     ("③ 对照三级码表、判极性", "检票员 → 工作人员·岗位；休息区 → 设施设备·基础设施；观光车 → 设施设备·基础设施。检票员正面，休息区、观光车负面。"),
     ("④ 合并、拆分与剔除", "「带娃来的」没有评价点，不出条目；😭 表情在这里是感动，不改变检票员一条的极性；「算了不说了」是情绪收尾，并入观光车一条。没有配图，全部「无图」。"),
     ("⑤ 输出反馈条目", "正常标注，3 条：检票员正面、休息区负面、观光车负面。")],
    [("① 读正文、配图和元数据", "评分 3 星，没有配图。正文讲了入园时间、游览时长、指示牌、索道。"),
     ("② 拆评价片段（实体 + 评价点）", "早上八点（人不多）、中轴线（约两个半小时，陈述）、指示牌（少，绕路找出口）、索道（价格劝退）。"),
     ("③ 对照三级码表、判极性", "早上八点 → 时间事件·时间段，正面；中轴线 → 地理位置·区域，只是陈述时长，中性；指示牌 → 设施设备·标识系统，负面；索道 → 票务类型·其他·索道票，负面。"),
     ("④ 合并、拆分与剔除", "「绕了两圈才找到出口」是指示牌少的后果，和指示牌同一评价点，合并 1 条，不另立「出口」。<b>故宫博物院没有索道</b>，这句疑似串了别的景区的内容，照原文标注，同时标「需复核」。"),
     ("⑤ 输出反馈条目", "正常标注，4 条：早上八点正面、中轴线中性、指示牌负面、索道票负面（需复核）。")],
]


def check_sen():
    from jsonschema import Draft202012Validator
    v = Draft202012Validator({"$ref": "#/$defs/out_sen", "$defs": SCHEMA["$defs"]})
    l2_of = {"游客类型": "亲子家庭 情侣·夫妻 朋友结伴 独自旅行 老年游客 商务游客", "景点项目": "自然景点 人文景观 游乐项目 演艺表演 网红打卡点",
             "设施设备": "基础设施 游玩设施 智慧设施 标识系统", "工作人员": "岗位 具体人员", "餐饮商品": "餐饮品类 具体商品 餐厅名称",
             "时间事件": "节假日 特殊事件 时间段", "地理位置": "出入口 区域 路段", "票务类型": "门票 套票 其他"}
    for raw, out in zip(SEN_RAW, SEN_OUT):
        errs = [e.message for e in v.iter_errors(out)]
        assert not errs, (raw["review_id"], errs)
        for f in out["feedbacks"]:
            assert f["quote"] in raw["content"], f["quote"]
            assert 10 <= len(f["opinion"]) <= 30, (f["opinion"], len(f["opinion"]))
            assert f["level2"] in l2_of[f["level1"]].split(), f
            assert (f["image_support"] == "无图") == (not raw["images"]), f
    return l2_of


def sec_sen():
    l2_of = check_sen()
    blocks = []
    for raw, out, steps in zip(SEN_RAW, SEN_OUT, SEN_STEPS):
        rows = "".join(f"<tr><td>{esc(f['level1'])}</td><td>{esc(f['level2'])}</td><td><b>{esc(f['entity'])}</b></td>"
                       f"<td><span class='pol {'pos' if f['polarity'] == '正面' else 'neg' if f['polarity'] == '负面' else 'neu'}'>{esc(f['polarity'])}</span></td>"
                       f"<td>{esc(f['opinion'])}</td><td>「{esc(f['quote'])}」</td><td>{esc(f['image_support'])}</td></tr>" for f in out["feedbacks"])
        st = "".join(f'<li><div class="sh"><b>{n}</b></div><p>{c}</p></li>' for n, c in steps)
        blocks.append(f"""
<div class="case"><div class="case-h">评论 {raw['review_id']} · {raw['rating']} 星 · {'有配图' if raw['images'] else '无配图'}</div>
<blockquote>{esc(raw['content'])}</blockquote>
<ol class="steps plain">{st}</ol>
<div class="tw"><table><thead><tr><th>一级</th><th>二级</th><th>三级（实体）</th><th>情感</th><th>观点（10~30 字）</th><th>原文片段</th><th>配图作用</th></tr></thead><tbody>{rows}</tbody></table></div>
{jblock(out, "output 完整 JSON")}
</div>""")
    code = "".join(f"<tr><td>{k}</td><td>{'、'.join(v.split())}</td></tr>" for k, v in l2_of.items())
    return f"""
<p class="lead">输入一条游客评价，标出<b>评价了什么（三级码表）</b>和<b>是什么情感</b>。一条评论通常拆成多条反馈，每条 = 一个实体的一个评价点。</p>
{req("景区 POI + 评价正文", "标注主体及评价情感（码表：三级）")}
{callout("<b>三级码表</b> = 一级大类（8 个）→ 二级子类（29 个）→ 三级实体（同义归一后的具体对象，如 厕所 → 卫生间、区间车 → 观光车）。"
         "情感三选一：正面 / 中性 / 负面。")}

<h3>① 输入：原始数据（评论明细）</h3>
{in_table(SEN_RAW[0], [
    ("review_id", "评论 ID", "样本主键"),
    ("poi_name", "景区", "判断评论内容是否属于这个景区"),
    ("content", "评论正文", "<b>情感的唯一依据</b>，quote 必须是它的原文片段"),
    ("rating", "评分 1~5", "只作参考，和正文矛盾时以正文为准"),
    ("images", "配图链接", "有图要看；图只能佐证文字，不能单凭图新增情感"),
    ("travel_type", "出游类型", "背景信息"),
    ("reply", "商家回复", "不是游客评价，不参与标注"),
    ("is_deleted", "是否已删除", "1 → 丢弃（评论已删除）"),
    ("useful_count", "有用数", "只记录"),
])}

<h3>② 三条评论逐条标注</h3>
{''.join(blocks)}

<h3>③ 输出字段</h3>
{out_table(SEN_OUT[0], [
    ("discard", "整条是否丢弃", "正常标注 / 广告/竞品引流 / 与景区无关 / 纯情绪无实体 / 评论已删除 / 只有评分无文字 / 多景区串味 / 外语评论"),
    ("feedbacks[0].level1", "一级：实体大类", "8 类，见下表"),
    ("feedbacks[0].level2", "二级：实体子类", "29 个，必须属于一级那一类"),
    ("feedbacks[0].entity", "三级：具体实体", "同义归一后的名称"),
    ("feedbacks[0].polarity", "情感", "正面 / 中性 / 负面"),
    ("feedbacks[0].opinion", "观点", "10~30 字，概括这一条评价"),
    ("feedbacks[0].quote", "原文片段", "必须逐字出自 content"),
    ("feedbacks[0].image_support", "配图作用", "无图（没有配图）/ 佐证 / 无关 / 矛盾（以文字为准）"),
])}
<h3>码表（一级 → 二级）</h3>
<div class="tw"><table><thead><tr><th>一级大类</th><th>二级子类</th></tr></thead><tbody>{code}</tbody></table></div>

<h3>这三条样例里发现的问题</h3>
{issues([
    "评论 684169815 提到「索道」，<b>故宫博物院没有索道</b>，疑似串了别的景区。照原文标注，标需复核；如果整条都是别的景区，应改为丢弃「多景区串味」。",
    "评论 684169641 的配图链接生成本文档时没取到。现有码表里「图片打不开」只能记「无关」，建议增加「图片失效」，和「无关」分开统计。",
    "评论 684169702 评分 5 星、正文 2 负 1 正，评分和正文不一致；按规则以正文为准。",
    "content_len 和实际字数对不上（例如 684169641 标 48，正文实际 " + str(len(SEN_RAW[0]["content"])) + " 字），只记录、不参与标注。",
])}
"""


# ================================================================ 6 REC（用户给的样例）
REC_RAW = {
    "request_id": "5a97da24f924f00a642e32fb0b5e3c4e", "request_time": "2026-11-01 13:06:45", "trigger_event": "预定",
    "scenic": {"scenic_id": "PFTSCA01001610", "scenic_name": "坡峰岭风景区", "scenic_province": "北京市", "scenic_city": "北京市"},
    "user_profile": {"visitor_id": "0064b982cc976146241c6d69d4126fdc", "visitor_sex": "男", "visitor_age": 44, "visitor_age_group": "36-45",
                     "visitor_province": "北京市", "visitor_city": "北京市", "visitor_city_tier": "一线", "visitor_group_code": "G05",
                     "visitor_group_name": "独自旅行", "companion_desc": "1人", "companion_adult_num": 1, "companion_child_num": 0,
                     "companion_elder_num": 0, "companion_child_age": [], "price_sensitivity": "高", "member_level": "V2",
                     "prefer_sales_channel": "OTA", "prefer_pre_booking_habit": "提前1-3天", "prefer_scenic_type_top3": ["主题乐园", "乐游山水"],
                     "interest_tags_top3": ["主题游乐", "亲子研学", "山水风光"]},
    "available_products": [
        {"product_id": 218719, "product_name": "坡峰岭景区门票",
         "product_desc": "【开放时间】   周一至周五：8:00～17:00&nbsp;；周六，日及法定节假日：7:30～17:30   每天最晚入园时间为16：30   【售票时间】8:00～16:30&nbsp;   【入园凭证】无需换票，凭购票二维码及本人身份证（外籍游客持护照），扫码入园。   【退改规则】未消费随时可退，下单后不支持改期   【其他说明】&nbsp;免票政策：残疾人持证者、离休人员持证者免票&nbsp;优惠政策&nbsp;老年人（60岁以上，包括60岁，凭老年证或身份证）、学生（凭学生证，不含成人教育）、现役军人（凭军人证）半价15元/人；儿童：1.2米以下儿童免票（随监护人参观）&nbsp;   【温馨提示】禁止携带宠物入园&nbsp;&nbsp;",
         "ticket_id": 1405830, "ticket_name": "团队成人票", "ticket_price": 20.00, "ticket_stock": 1500, "applicable_tourist_group_name": "朋友结伴"},
        {"product_id": 266357, "product_name": "童话森林景区",
         "product_desc": "【开放时间】8:30～17:30  【售票时间】8:30～17:30&nbsp;  【入园凭证】无需换票，凭购票二维码及本人身份证（外籍游客持护照），扫码入园。  【订购须知】1、身高80厘米以下儿童免票，身高80厘米以上人群，大小同价  2、同一订单内所有出行人须同时入园，不可分开出游，如不同时间   入园，请提供不同证件号分批下单。  3、多人订单在验票时，任意一人验票成功后，订单内所有观众均视为已验票（已验票则无法申请退款），但其他人仍须出示证件进行二次验票。",
         "ticket_id": 988595, "ticket_name": "团体票", "ticket_price": 40.00, "ticket_stock": 400, "applicable_tourist_group_name": "朋友结伴"},
        {"product_id": 289464, "product_name": "坡峰岭红叶节",
         "product_desc": "【开放时间】【开放时间】8:00～17:00&nbsp;  【售票时间】8:00～16:00  【购票须知】  1、无需换票，凭购票二维码及本人身份证（外籍游客持护照），扫码入园。  2、同一订单内所有出行人须同时入园，不可分开出游，如不同时间  入园，请提供不同证件号分批下单。    3、多人订单在验票时，任意一人验票成功后，订单内所有观众均视为已验票（已验票则无法申请退款），但其他人仍须出示证件进行二次验票。  【退改规则】未消费随时可退，下单后不支持改期  【其他说明】  1、免票政策：残疾人持证者、离休人员持证者、1.",
         "ticket_id": 1137004, "ticket_name": "直通车成人票", "ticket_price": 40.00, "ticket_stock": 3200, "applicable_tourist_group_name": "成人"},
        {"product_id": 366389, "product_name": "玩儿转幽岚山",
         "product_desc": "票务说明：（特别说明：卡丁车体验票需与童话森林景区门票同天使用）  1、套票包含：童话森林门票2张（限一大一小亲子使用），双座卡丁车&nbsp;&nbsp;1节（7分钟）  2、童话森林门票不含园区内自费项目，身高80厘米以下儿童免费；  3、仅限双座卡丁车使用，驾驶时间7分钟/节，车型270CC，单圈赛道长度500米；  4、此套票下单后一小时后方可使用，不分工作日、节假日，全时段均可使用；  5、未使用可随时退，不支持部分退款；  6、卡丁车俱乐部免费提供头盔、护颈、护肋等安全护具，免费提供储物柜；  4、提供赛车服租赁，30元/次。  7、卡丁车如因包场活动、天气等不可抗力因素影响使用，可免费改期；  8、无需预约，如遇消费高峰时段您可能需要排队等候；",
         "ticket_id": 4257008, "ticket_name": "红叶节双人门票", "ticket_price": 78.00, "ticket_stock": 2800, "applicable_tourist_group_name": "情侣夫妻"},
    ],
}

REC_PITCH = ("您好，看您这次是一个人出行，给您推荐「坡峰岭红叶节 · 直通车成人票」，40元/张，成人可购，和您关注的山水风光比较对口。"
             "入园无需换票，凭购票二维码和本人身份证扫码即可；售票时间8:00～16:00，开放时间8:00～17:00。"
             "这张票未消费随时可退，但下单后不支持改期，请先确认好出行日期再下单。")
REC_FACTS = ["无需换票，凭购票二维码及本人身份证", "【售票时间】8:00～16:00", "8:00～17:00", "未消费随时可退，下单后不支持改期"]  # 话术里的规则在产品描述里的原文

REC_OUT = {
    "scene": {"trigger_event": "预定", "party": "成人 1 人，无儿童、无长者", "price_signal": "价格敏感度高", "interest_hit": ["山水风光"],
              "profile_note": "兴趣标签有「亲子研学」，但本单同行无儿童，以同行结构为准"},
    "product_check": [
        {"product_id": 218719, "ticket_id": 1405830, "title": "坡峰岭景区门票 · 团队成人票", "price": 20.0, "stock": 1500, "fit": "不适用",
         "reason": "团队票，适用客群为朋友结伴；本单 1 人独自出行，不满足团队条件"},
        {"product_id": 266357, "ticket_id": 988595, "title": "童话森林景区 · 团体票", "price": 40.0, "stock": 400, "fit": "不适用",
         "reason": "团体票，适用客群为朋友结伴；1 人出行不适用"},
        {"product_id": 289464, "ticket_id": 1137004, "title": "坡峰岭红叶节 · 直通车成人票", "price": 40.0, "stock": 3200, "fit": "适用",
         "reason": "适用人群为成人，44 岁单人可买；红叶节和兴趣标签「山水风光」一致；库存 3200 充足"},
        {"product_id": 366389, "ticket_id": 4257008, "title": "玩儿转幽岚山 · 红叶节双人门票", "price": 78.0, "stock": 2800, "fit": "不适用",
         "reason": "描述为童话森林门票 2 张（限一大一小亲子）+ 双座卡丁车，适用客群情侣夫妻；成人 1 人出行用不上；产品名、票名、描述三者不一致"}],
    "recommend": [{"rank": 1, "product_id": 289464, "ticket_id": 1137004, "ticket_name": "直通车成人票", "qty": 1, "unit_price": 40.0, "subtotal": 40.0}],
    "is_combo": False,
    "combo_note": "适用的只有 1 款，不凑组合；团队票、亲子套票对 1 人出行不可用",
    "total_price": 40.0,
    "pitch": REC_PITCH,
    "pitch_char_count": len(re.sub(r"\s", "", REC_PITCH)),
    "compliance": {"facts_from_desc": True, "no_absolute_words": True, "no_promise_beyond_desc": ["「直通车」描述里没写含交通，话术不承诺接驳"],
                   "rules_disclosed": ["无需换票，凭二维码 + 身份证入园", "未消费随时可退", "下单后不支持改期"]},
    "needs_review": False,
}

REC_STEPS = [
    ("① 读场景与画像", "看触发事件、谁出行、几个人、对价格敏不敏感、兴趣是什么",
     "触发事件「预定」，2026-11-01（周日）13:06。男，44 岁，北京本地，出游客群 G05 独自旅行，同行 1 人、无儿童无长者。价格敏感度高，会员 V2，习惯 OTA、提前 1-3 天订。偏好主题乐园、乐游山水，兴趣主题游乐、亲子研学、山水风光。「亲子研学」和本单没有孩子矛盾，以同行结构为准。"),
    ("② 逐个产品判适用", "每个产品看：适用客群、票种（团队 / 套票 / 单人）、使用条件、库存",
     "团队成人票 20 元：朋友结伴的团队票，1 人不适用。童话森林团体票 40 元：朋友结伴，不适用。红叶节直通车成人票 40 元：适用人群成人，适用，库存 3200。玩儿转幽岚山 78 元：描述是童话森林 2 张（一大一小）+ 卡丁车的亲子套票，标的客群却是情侣夫妻，对 1 人出行都不适用。"),
    ("③ 对照画像排序", "价格敏感先看价格；兴趣标签决定主推；同行结构决定数量",
     "适用的只有红叶节直通车成人票。40 元对价格敏感用户在可接受范围；红叶节和「山水风光」对口；1 人 → 买 1 张。"),
    ("④ 排除与风险", "不适用的写清原因；话术里只说产品描述里有的规则，不编、不夸大",
     "排除其余 3 款（见上）。描述没写「直通车」含交通，话术不承诺接驳；请求里没有游玩日期，不承诺某天可用，而是提醒「下单后不支持改期」。描述在「1.」处被截断，截断后的免票政策不引用。"),
    ("⑤ 组合与话术", "给出推荐清单、总价和推荐话术；话术里要说清入园方式和退改规则",
     "推荐 1 款 × 1 张，合计 40 元，不凑组合。话术说明价格、为什么适合、入园方式、售票和开放时间、退改规则。"),
]


def check_rec():
    desc = REC_RAW["available_products"][2]["product_desc"]
    for f in REC_FACTS:
        assert f in desc, f
    assert not re.search(r"最|第一|绝对|保证|100%", REC_PITCH), "话术有绝对化用语"
    assert REC_OUT["total_price"] == sum(r["subtotal"] for r in REC_OUT["recommend"])


def sec_rec():
    check_rec()
    raw, out = REC_RAW, REC_OUT
    prows = "".join(f"<tr><td>{p['product_id']}</td><td>{esc(p['title'])}</td><td>{p['price']:.0f}</td><td>{p['stock']}</td>"
                    f"<td><b class='{'ok' if p['fit'] == '适用' else 'bad'}'>{esc(p['fit'])}</b></td><td>{esc(p['reason'])}</td></tr>" for p in out["product_check"])
    return f"""
<p class="lead">输入景区、游客画像、可售产品（含库存）和已购信息，<b>先按步骤写思考过程，再给推荐清单和推荐话术</b>。</p>
{req("景区 POI + 票务库存 + 画像信息 + 已购产品", "采用思维链标注形式，要求标注人员按步骤输出思考过程后生成推荐话术")}

<h3>① 输入：原始数据</h3>
{in_table(raw, [
    ("trigger_event", "触发事件", "预定 / 浏览 / 已购后加购……决定推荐时机"),
    ("request_time", "请求时间", "判断季节、节假日"),
    ("scenic.scenic_name", "景区", "推荐范围"),
    ("user_profile.visitor_group_name", "出游客群（归一标签，G05）", "<b>判适用性的第一依据</b>，和产品的适用客群比"),
    ("user_profile.companion_adult_num", "同行成人数", "决定买几张成人票"),
    ("user_profile.companion_child_num", "同行儿童数", "0 → 亲子套票不适用"),
    ("user_profile.price_sensitivity", "价格敏感度", "高 → 优先便宜、不硬推贵的"),
    ("user_profile.interest_tags_top3", "兴趣标签 Top3", "决定主推哪个"),
    ("user_profile.prefer_pre_booking_habit", "提前预订习惯", "话术里提醒改期规则"),
    ("available_products[2].ticket_name", "票名", "推荐的最小单位是票（ticket_id）"),
    ("available_products[2].ticket_price", "票价", "算总价"),
    ("available_products[2].ticket_stock", "库存", "0 或不够 → 不推"),
    ("available_products[2].applicable_tourist_group_name", "适用客群", "和画像的出游客群比"),
    ("available_products[2].product_desc", "产品描述", "<b>话术里的规则只能从这里取</b>"),
])}
<p class="muted">样例里没有「已购产品」字段，本例按「无已购」处理；有已购时第 ③ 步要去掉已买的、优先推能和它搭配的。</p>

<h3>② 思维链：5 步思考过程</h3>
{steps_html(REC_STEPS)}

<h3>③ 输出：推荐结果</h3>
<p><b>逐个产品判适用：</b></p>
<div class="tw"><table><thead><tr><th>产品 ID</th><th>产品 · 票</th><th>价格</th><th>库存</th><th>适用</th><th>理由</th></tr></thead><tbody>{prows}</tbody></table></div>
{out_table(out, [
    ("scene.party", "出行结构", "从 companion_* 汇总"),
    ("product_check", "逐个产品的判定", "每个产品：适用 / 不适用 + 理由"),
    ("recommend[0].ticket_name", "推荐的票", "按 rank 排序，可多张组成组合"),
    ("recommend[0].qty", "张数", "按同行人数算"),
    ("is_combo", "是否组合推荐", "true / false；适用的不足 2 款时不凑组合"),
    ("total_price", "合计", "= Σ 小计"),
    ("pitch_char_count", "话术字数", "建议 ≤ 150 字"),
    ("compliance.rules_disclosed", "话术里交代的规则", "入园方式、退改等，必须来自产品描述"),
    ("needs_review", "需复核", "数据矛盾到没法推荐时为 true"),
])}
<p class="sum"><b>推荐话术（{out["pitch_char_count"]} 字）：</b>{esc(out["pitch"])}</p>
{jblock(out, "output 完整 JSON")}
{jblock(raw, "input 原始数据完整 JSON")}

<h3>这条样例里发现的数据问题</h3>
{issues([
    "产品 366389：产品名「玩儿转幽岚山」、票名「红叶节双人门票」、描述「童话森林门票 2 张（一大一小亲子）+ 卡丁车」，三者对不上；适用客群标「情侣夫妻」和描述的亲子也矛盾。",
    "产品 289464 的描述在「1.」处被截断，免票政策不完整；还有重复的「【开放时间】【开放时间】」。",
    "描述里有 HTML 实体 <code>&amp;nbsp;</code> 和大段空格，入库前要清洗。",
    "适用客群取值不统一：「朋友结伴」「情侣夫妻」是客群，「成人」是人群。建议客群按画像码表归一（「情侣夫妻」→「情侣·夫妻」），「成人」改放票种字段，适用客群记「不限」。",
    "「预定」场景没有游玩日期，没法判断当天是否可用、是否节假日价；建议补 <code>visit_date</code>。",
    "需求里的「已购产品」在样例里没有对应字段，建议补 <code>purchased_products[]</code>。",
])}
"""


# ================================================================ 7 PRI（用户给的样例）
PRI_RAW = {
    "pricing_task_id": "dp_2026-10-05_433572_5027984",
    "product": {"ticket_id": 5027984, "ticket_name": "【直播】双人票", "scenic_id": "PFTSCD01020009", "scenic_name": "锦州世博园", "province": "辽宁省", "city": "锦州市"},
    "target_date": "2026-10-05", "weekday": "周一",
    "booking_data": {"last_day_count": 10, "total_stock_qty": 25, "last_stock_qty": 9, "last_3_day_count": 52.67, "last_7_day_count": 40.0,
                     "yoy_last_3_day_count": 0.0, "last_7_day_refund_count": 0},
    "current_day_booking_count": 0,
    "region_feature": {"is_holiday": "是", "holiday_name": "国庆节", "business_season": "十一黄金周", "cold_or_summer_vacation": "无", "tmp_info": "阴",
                       "min_tmp": 19, "max_tmp": 6, "actity_name": ""},
    "pricing_rules": {"cur_price": 0.0, "max_guaranteed_price": 0.0},
}

# 定价决策树（建议口径，阈值待业务确认）
TREE = [
    ("R0", "前置校验", "cur_price ≤ 0，或 max_guaranteed_price < cur_price", "不调价，转人工补价格", None),
    ("R1", "售罄率 ≥ 80% 或 剩余库存 ≤ 10%", "供给紧张", "上调", 0.15),
    ("R2", "售罄率 60%~80%，且（节假日 或 近3日/近7日热度 ≥ 1.2）", "需求偏热", "上调", 0.10),
    ("R3", "售罄率 30%~60%", "正常", "维持", 0.0),
    ("R4", "售罄率 < 30%，且非节假日", "需求偏冷", "下调", -0.10),
    ("R5", "天气为雨 / 雪 / 大风（叠加）", "天气不利", "在上面结果上再降", -0.05),
    ("R6", "近7日退款 ≥ 5（叠加）", "退款偏多", "取消上调", None),
]
BAD_WEATHER = ("雨", "雪", "大风")


def price(raw):
    """按决策树算一遍，返回 (output, 计算明细)。"""
    b, r, rf = raw["booking_data"], raw["pricing_rules"], raw["region_feature"]
    sold = b["total_stock_qty"] - b["last_stock_qty"]
    sell = round(sold / b["total_stock_qty"], 2) if b["total_stock_qty"] else None
    heat = round(b["last_3_day_count"] / b["last_7_day_count"], 2) if b["last_7_day_count"] else None
    hi, lo = max(rf["min_tmp"], rf["max_tmp"]), min(rf["min_tmp"], rf["max_tmp"])
    holiday = rf["is_holiday"] == "是"
    path, pct, rule = [], None, None
    cur, cap = r["cur_price"], r["max_guaranteed_price"]
    if cur <= 0 or cap < cur:
        path.append(f"R0 前置校验：cur_price = {cur}、max_guaranteed_price = {cap}，没有有效基准价 → 不调价")
        rule = "R0"
    pre = None  # 不看 R0 时决策树会走到哪（给人工参考）
    if sell is not None:
        if sell >= 0.8 or b["last_stock_qty"] <= 0.1 * b["total_stock_qty"]:
            pre = ("R1", 0.15)
        elif sell >= 0.6 and (holiday or (heat or 0) >= 1.2):
            pre = ("R2", 0.10)
        elif sell >= 0.3:
            pre = ("R3", 0.0)
        elif not holiday:
            pre = ("R4", -0.10)
        else:
            pre = ("R3", 0.0)
    if rule is None and pre:
        rule, pct = pre
        if any(w in rf["tmp_info"] for w in BAD_WEATHER):
            pct += -0.05
            path.append("R5 天气不利：再降 5%")
        if b["last_7_day_refund_count"] >= 5 and pct > 0:
            pct = 0.0
            path.append("R6 退款偏多：取消上调")
    calc = dict(sold_qty=sold, sell_through=sell, heat_3d_vs_7d=heat, temp_high=hi, temp_low=lo, holiday=holiday, tree_would_hit=pre)
    return rule, pct, path, calc


def pri_output(raw, origin):
    rule, pct, path, c = price(raw)
    b, r, rf = raw["booking_data"], raw["pricing_rules"], raw["region_feature"]
    pre = c["tree_would_hit"]
    path_main = [f"售罄率 = (总库存 {b['total_stock_qty']} − 剩余 {b['last_stock_qty']}) / {b['total_stock_qty']} = {c['sell_through']:.0%}",
                 f"热度 = 近3日日均 {b['last_3_day_count']} / 近7日日均 {b['last_7_day_count']} = {c['heat_3d_vs_7d']}",
                 f"节假日：{rf['holiday_name']}（{rf['business_season']}）",
                 f"→ 决策树命中 {pre[0]}（{'+' if pre[1] > 0 else ''}{pre[1]:.0%}）"]
    out = {
        "features": {"is_holiday": rf["is_holiday"], "holiday_name": rf["holiday_name"], "business_season": rf["business_season"], "weather": rf["tmp_info"],
                     "temp_high": c["temp_high"], "temp_low": c["temp_low"],
                     "normalize_note": "原始 min_tmp=19、max_tmp=6 与字段名相反，按数值归一为最高 19℃ / 最低 6℃"},
        "demand": {"sold_qty": c["sold_qty"], "sell_through": c["sell_through"], "remaining": b["last_stock_qty"], "heat_3d_vs_7d": c["heat_3d_vs_7d"],
                   "yoy_3d": b["yoy_last_3_day_count"], "refund_7d": b["last_7_day_refund_count"], "forecast_flow": raw["current_day_booking_count"],
                   "signal": "偏热" if pre and pre[1] > 0 else "正常" if pre and pre[1] == 0 else "偏冷"},
        "rule_path": path_main + path,
        "rule_hit": rule,
    }
    if rule == "R0":
        out.update(action="不调价", base_price=r["cur_price"], suggest_price=None, change_pct=None, price_cap=r["max_guaranteed_price"],
                   compliance=[{"check": "基准价有效（cur_price > 0）", "pass": False}, {"check": "最高限价 ≥ 基准价", "pass": False},
                               {"check": "单次调幅 ≤ ±20%", "pass": None, "note": "未出价，不适用"}, {"check": "直播专享票调价前确认渠道约定", "pass": None, "note": "未出价，不适用"}],
                   needs_review=True,
                   reason=(f"国庆黄金周，售罄率 {c['sell_through']:.0%}、近3日预订热度 {c['heat_3d_vs_7d']} 倍，决策树本应上调 10%；"
                           "但当前执行价和最高限价都是 0，没有基准价，不能计算浮动价格。本次不调价，转人工补齐价格后重算。"))
    else:
        raw_price = r["cur_price"] * (1 + pct)
        sp = round(raw_price)
        sp = min(sp, int(r["max_guaranteed_price"]))
        chg = round(sp / r["cur_price"] - 1, 3)
        out.update(action="上调" if chg > 0 else "下调" if chg < 0 else "维持", base_price=r["cur_price"], suggest_price=float(sp), change_pct=chg,
                   price_cap=r["max_guaranteed_price"],
                   calc=f"{r['cur_price']:.0f} × (1 {'+' if pct >= 0 else '−'} {abs(pct):.0%}) = {raw_price:.1f} → 四舍五入 {sp}；≤ 最高限价 {r['max_guaranteed_price']:.0f}",
                   compliance=[{"check": "基准价有效（cur_price > 0）", "pass": True}, {"check": "最高限价 ≥ 建议价", "pass": sp <= r["max_guaranteed_price"]},
                               {"check": "单次调幅 ≤ ±20%", "pass": abs(chg) <= 0.2}, {"check": "直播专享票调价前确认渠道约定", "pass": None, "note": "人工确认"}],
                   needs_review=False,
                   reason=(f"国庆黄金周，双人票 {b['total_stock_qty']} 张已售 {c['sold_qty']} 张（售罄率 {c['sell_through']:.0%}），近3日日均预订是近7日的 {c['heat_3d_vs_7d']} 倍，"
                           f"近7日无退款，天气阴、{c['temp_low']}~{c['temp_high']}℃不影响出行，命中 R2 上调 10%：{r['cur_price']:.0f} 元 → {sp} 元，未超最高限价 {r['max_guaranteed_price']:.0f} 元。"))
    out["origin"] = origin
    return out


PRI_STEPS_RULE = ["读日期、星期、节假日、业务季节、天气、气温、节庆活动；字段名和数值对不上的先归一",
                  "算售罄率、预订热度（近3日 / 近7日）、同比、退款；看预测客流",
                  "按决策树从上到下走，记下命中哪一条",
                  "基准价 × (1 + 调幅)，四舍五入到元，不超过最高限价",
                  "查合规：基准价有效、限价、单次调幅、渠道约定；输出调价理由"]


def sec_pri():
    out = pri_output(PRI_RAW, "真实")
    demo_raw = json.loads(json.dumps(PRI_RAW))
    demo_raw["pricing_rules"] = {"cur_price": 99.0, "max_guaranteed_price": 129.0}
    demo = pri_output(demo_raw, "构造：只把价格补成 99 / 129，其他输入不变")
    assert out["rule_hit"] == "R0" and demo["rule_hit"] == "R2" and demo["suggest_price"] == 109.0
    d = out["demand"]
    steps = [
        ("① 读取外部时空数据", PRI_STEPS_RULE[0],
         f"目标日 2026-10-05 周一，国庆节、十一黄金周，非寒暑假；天气阴。气温字段 min_tmp=19、max_tmp=6，最低比最高还高，按数值归一为 6~19℃。没有节庆活动。"),
        ("② 评估预订与预测客流", PRI_STEPS_RULE[1],
         f"总库存 25、剩余 9，已售 {d['sold_qty']}，售罄率 {d['sell_through']:.0%}；近3日日均 52.67、近7日日均 40，热度 {d['heat_3d_vs_7d']}，近期在升温；同比 0、近7日退款 0。"
         "当日预测客流为 0，黄金周不合常理，按缺失处理、不参与判断。注意：日均预订 52.67 大于总库存 25，两组数可能不是同一口径（见数据问题）。"),
        ("③ 套用定价决策树", PRI_STEPS_RULE[2],
         "先过 R0 前置校验：当前执行价 0、最高限价 0，没有基准价 → 命中 R0。参考：如果价格正常，售罄率 64% + 节假日会命中 R2（上调 10%）。"),
        ("④ 计算浮动价格", PRI_STEPS_RULE[3], "R0 不出价，建议价为空。"),
        ("⑤ 质检合规性", PRI_STEPS_RULE[4],
         "基准价无效、最高限价无效 → 不通过，转人工。直播专享票调价前还要确认直播渠道的价格约定。"),
    ]
    tree = "".join(f"<tr><td>{a}</td><td>{esc(b)}</td><td>{esc(c)}</td><td>{esc(e)}</td><td>{'' if f is None else f'{f:+.0%}'}</td></tr>" for a, b, c, e, f in TREE)
    comp = lambda o: "".join(f"<tr><td>{esc(x['check'])}</td><td>{'通过' if x['pass'] else '不通过' if x['pass'] is False else '—'}</td><td>{esc(x.get('note', ''))}</td></tr>" for x in o["compliance"])  # noqa: E731
    return f"""
<p class="lead">输入景区、门票、预订数据和外部时空信息，按思维链走完「读时空数据 → 评估预订与客流 → 套决策树 → 算价格 → 质检」，输出建议价和调价理由。</p>
{req("景区 POI + 门票信息 + 外部时空信息",
     "明确按思维链结构标注，包含读取外部时空数据、评估预定与预测客流、套用定价决策树、计算浮动价格、质检合规性等环节，最终输出思维链与调价理由")}
{callout("样例给了两种写法：一行里字段名是「中文(英文)」且嵌套对象是 JSON 字符串；另一份是正常的嵌套 JSON。<b>标注统一用嵌套 JSON</b>（英文 key），中文名放字段说明里。")}

<h3>① 输入：原始数据</h3>
{in_table(PRI_RAW, [
    ("pricing_task_id", "定价任务 ID", "dp_目标日_?_票ID；样本主键"),
    ("product.ticket_name", "票名", "【直播】= 直播渠道专享，调价要看渠道约定"),
    ("target_date", "目标日期", "给哪一天定价"),
    ("weekday", "星期", "核对：2026-10-05 确实是周一"),
    ("booking_data.total_stock_qty", "总库存", "算售罄率"),
    ("booking_data.last_stock_qty", "剩余库存", "算售罄率"),
    ("booking_data.last_day_count", "昨日累计预订量", "看最新趋势"),
    ("booking_data.last_3_day_count", "近3日日均预订量", "算热度"),
    ("booking_data.last_7_day_count", "近7日日均预订量", "算热度"),
    ("booking_data.yoy_last_3_day_count", "近3日预订同比", "0 可能是缺失"),
    ("booking_data.last_7_day_refund_count", "近7日退款订单量", "≥ 5 不上调"),
    ("current_day_booking_count", "当日预测客流量", "0 → 按缺失处理"),
    ("region_feature.is_holiday", "是否节假日", "决策树条件"),
    ("region_feature.business_season", "业务季节", "黄金周 / 平季……"),
    ("region_feature.tmp_info", "天气", "雨雪大风 → 降价"),
    ("region_feature.min_tmp", "标为「最高气温」", "<b>字段名与值颠倒</b>，按数值归一"),
    ("region_feature.max_tmp", "标为「最低气温」", "同上"),
    ("pricing_rules.cur_price", "当前执行价", "<b>基准价</b>，0 = 无效"),
    ("pricing_rules.max_guaranteed_price", "最高限价", "建议价不能超过它"),
])}

<h3>② 定价决策树（建议口径，阈值待业务确认）</h3>
<p>从上到下走，命中即停（R5、R6 是叠加项）。售罄率 = (总库存 − 剩余库存) / 总库存；热度 = 近3日日均 / 近7日日均。</p>
<div class="tw"><table><thead><tr><th>规则</th><th>条件</th><th>含义</th><th>动作</th><th>调幅</th></tr></thead><tbody>{tree}</tbody></table></div>
<p class="muted">价格约束：建议价四舍五入到元；不超过最高限价；单次调幅不超过 ±20%；直播 / 渠道专享票调价前确认渠道约定。</p>

<h3>③ 思维链：本条样例逐步写</h3>
{steps_html(steps)}

<h3>④ 输出：本条样例（真实数据）→ 不调价</h3>
{out_table(out, [
    ("features.temp_high", "最高气温（归一后）", "取两个气温字段中大的那个"),
    ("demand.sell_through", "售罄率", "0~1"),
    ("demand.heat_3d_vs_7d", "预订热度", "> 1 升温，< 1 降温"),
    ("demand.signal", "需求信号", "偏热 / 正常 / 偏冷"),
    ("rule_hit", "命中的决策树规则", "R0~R4（R5、R6 叠加写进 rule_path）"),
    ("action", "动作", "上调 / 下调 / 维持 / 不调价（数据不足）"),
    ("suggest_price", "建议价", "不调价时为 null"),
    ("change_pct", "调幅", "建议价 / 基准价 − 1"),
    ("needs_review", "需复核", "R0 或合规没过时为 true"),
    ("reason", "调价理由", "一段话：依据 + 命中规则 + 价格变化"),
])}
<div class="tw"><table><thead><tr><th>合规检查</th><th>结果</th><th>说明</th></tr></thead><tbody>{comp(out)}</tbody></table></div>
<p class="sum"><b>调价理由：</b>{esc(out["reason"])}</p>
{jblock(out, "output 完整 JSON（真实数据）", True)}

<h3>⑤ 对照：价格补齐后的演示（构造）</h3>
<p>只把 <code>cur_price</code> 补成 99、<code>max_guaranteed_price</code> 补成 129，其余输入不变，看决策树正常走完是什么样：</p>
<ul class="dots">{''.join(f'<li>{esc(x)}</li>' for x in demo['rule_path'])}<li>{esc(demo['calc'])}</li></ul>
<div class="tw"><table><thead><tr><th>合规检查</th><th>结果</th><th>说明</th></tr></thead><tbody>{comp(demo)}</tbody></table></div>
<p class="sum"><b>调价理由：</b>{esc(demo["reason"])}</p>
{jblock(demo, "output 完整 JSON（构造演示）")}

<h3>这条样例里发现的数据问题</h3>
{issues([
    "<code>cur_price</code>、<code>max_guaranteed_price</code> 都是 0：没有基准价，无法定价。这类任务应在取数时过滤或补价。",
    "气温字段颠倒：「最高气温(min_tmp)」=19、「最低气温(max_tmp)」=6，字段名和中文名对反了，值也是最低 &gt; 最高。",
    "近3日日均预订 52.67、近7日日均 40，都大于这张票的总库存 25，两组数可能是景区维度、库存是单票维度，口径要统一。",
    "当日预测客流量 0，在国庆黄金周不合常理，像是缺失值填了 0；同比 0.0 也可能是缺失。建议缺失用 null，不用 0。",
    "字段名拼写：<code>actity_name</code>（应为 activity_name）、<code>tmp_info</code> 实际是天气；只记录，不改原始数据。",
    "pricing_task_id 中间一段 433572 含义不明（不是景区 ID），需要字典说明。",
])}
"""


# ================================================================ 页面
DATASETS = [
    ("img", "1", "IMG", "景点图像识别", "图片 + 3 个候选", "选中的景区 + 依据", "主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论", sec_img),
    ("cs", "2", "CS", "智能客服对话", "客服会话", "按顺序的 意图 / 主体 / 问题 / 答案", "读对话 → 拆诉求 → 对码表 → 不补不编 → 输出", sec_cs),
    ("ge", "3", "GE", "讲解内容评价", "讲解词 + 知识库", "事实 / 连贯 / 合规 + 评分 + 评语", "读转写 → 拎事实点 → 对知识库 → 盲区与合规 → 结论", sec_ge),
    ("nar", "4", "NAR", "智能叙事与个性化讲解", "知识 + 景点 + 画像", "风格 + 讲解正文", "读画像 → 挑知识 → 定风格 → 舍弃 → 正文", sec_nar),
    ("sen", "5", "SEN", "游客反馈情感分析", "评论正文（+ 配图）", "三级码表实体 + 情感", "读评论 → 拆评价点 → 对码表判极性 → 合并剔除 → 输出", sec_sen),
    ("rec", "6", "REC", "票务产品组合推荐", "画像 + 可售产品 + 库存", "推荐清单 + 推荐话术", "读画像 → 判适用 → 排序 → 排除与风险 → 话术", sec_rec),
    ("pri", "7", "PRI", "票务产品动态定价", "门票 + 预订 + 时空信息", "建议价 + 调价理由", "读时空 → 评预订客流 → 决策树 → 算价 → 质检", sec_pri),
]

CSS = """
:root{--bg:#f7f7f5;--panel:#fff;--ink:#1d1d1b;--muted:#6b6b66;--line:#e4e3de;--accent:#2f5bd3;--accent-bg:#eef2fc;--ok:#1d7a46;--bad:#b3261e;
--warn-bg:#fff6e5;--warn-line:#f0c46c;--code:#f1f0ec;--pos:#1d7a46;--neg:#b3261e;--neu:#6b6b66}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#17171a;--panel:#1f1f23;--ink:#ececea;--muted:#a3a39e;--line:#34343a;
--accent:#8aa8ff;--accent-bg:#232a3d;--ok:#5cc98a;--bad:#ff8a80;--warn-bg:#2e2716;--warn-line:#7a6122;--code:#2a2a2f;--pos:#5cc98a;--neg:#ff8a80;--neu:#a3a39e}}
:root[data-theme="dark"]{--bg:#17171a;--panel:#1f1f23;--ink:#ececea;--muted:#a3a39e;--line:#34343a;--accent:#8aa8ff;--accent-bg:#232a3d;--ok:#5cc98a;
--bad:#ff8a80;--warn-bg:#2e2716;--warn-line:#7a6122;--code:#2a2a2f;--pos:#5cc98a;--neg:#ff8a80;--neu:#a3a39e}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
.wrap{display:grid;grid-template-columns:220px minmax(0,1fr);gap:28px;max-width:1280px;margin:0 auto;padding:24px 16px 80px}
nav{position:sticky;top:16px;align-self:start;font-size:13px}nav a{display:block;padding:5px 10px;border-radius:6px;color:var(--ink);text-decoration:none}
nav a:hover{background:var(--accent-bg)}nav .grp{color:var(--muted);font-size:12px;margin:14px 10px 4px}
main{min-width:0}h1{font-size:24px;margin:0 0 6px}h2{font-size:20px;margin:0 0 4px;display:flex;gap:10px;align-items:baseline}
h2 .no{color:var(--accent);font-variant-numeric:tabular-nums}h2 .code{font-size:12px;color:var(--muted);font-weight:500;border:1px solid var(--line);border-radius:4px;padding:0 6px}
h3{font-size:15px;margin:26px 0 8px}section{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:22px 24px;margin:0 0 22px;scroll-margin-top:12px}
.lead{font-size:15px;margin:6px 0 14px}.muted{color:var(--muted);font-size:13px}code{background:var(--code);padding:1px 5px;border-radius:4px;font-size:12.5px}
.tw{overflow-x:auto;margin:8px 0}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid var(--line);padding:7px 8px;text-align:left;vertical-align:top}
thead th{color:var(--muted);font-weight:600;white-space:nowrap;background:var(--bg)}td.v{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:var(--muted);word-break:break-all}
.null{color:var(--muted);font-style:italic}table.req{margin:4px 0 14px}table.req th{width:90px;color:var(--muted);font-weight:600;white-space:nowrap}
.callout{border-left:3px solid var(--accent);background:var(--accent-bg);padding:10px 14px;border-radius:0 8px 8px 0;margin:12px 0}
.callout.warn{border-color:var(--warn-line);background:var(--warn-bg)}
ol.steps{list-style:none;counter-reset:s;padding:0;margin:8px 0}ol.steps li{border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:8px 0}
.sh{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline}.sh b{font-size:13.5px}.sh span{color:var(--muted);font-size:12.5px}
ol.steps p{margin:6px 0 0}.sum{background:var(--bg);border-radius:8px;padding:10px 14px}
details.json{margin:10px 0}details.json summary{cursor:pointer;color:var(--accent);font-size:13px}
details.json pre{background:var(--code);padding:12px;border-radius:8px;overflow-x:auto;font-size:12px;line-height:1.55;max-height:520px}
ul.issues li,ul.dots li{margin:4px 0}.ok{color:var(--ok)}.bad{color:var(--bad)}
.pol{font-weight:600}.pol.pos{color:var(--pos)}.pol.neg{color:var(--neg)}.pol.neu{color:var(--neu)}
.case{border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:14px 0}.case-h{font-weight:600}
blockquote{margin:8px 0;padding:8px 12px;border-left:3px solid var(--line);color:var(--ink);background:var(--bg);border-radius:0 6px 6px 0}
.flow{display:flex;flex-wrap:wrap;gap:8px;align-items:stretch;margin:12px 0}.flow div{flex:1 1 150px;border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--bg)}
.flow b{display:block;margin-bottom:2px}.flow span{color:var(--muted);font-size:12.5px}
@media (max-width:860px){.wrap{grid-template-columns:1fr}nav{position:static;display:flex;flex-wrap:wrap;gap:4px}nav .grp{display:none}section{padding:16px}}
"""


def page():
    nav = "".join(f'<a href="#{k}">{n}. {esc(name)}</a>' for k, n, code, name, *_ in DATASETS)
    overview = "".join(f'<tr><td>{n}</td><td><a href="#{k}">{esc(name)}</a></td><td><code>{code}</code></td><td>{esc(i)}</td><td>{esc(o)}</td><td>{esc(cot)}</td></tr>'
                       for k, n, code, name, i, o, cot, _ in DATASETS)
    secs = "".join(f'<section id="{k}"><h2><span class="no">{n}</span>{esc(name)}<span class="code">{code}</span></h2>{fn()}</section>'
                   for k, n, code, name, i, o, cot, fn in DATASETS)
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>七个数据集标注样例</title><style>{CSS}</style></head><body><div class="wrap">
<nav><div class="grp">怎么读</div><a href="#read">每个数据集的四部分</a><a href="#overview">七个数据集总览</a><div class="grp">数据集</div>{nav}</nav>
<main>
<section id="read"><h1>七个数据集 · 标注样例说明</h1>
<p class="muted">每个数据集都按同一个顺序讲：<b>要求 → 输入 → 思维链 → 输出</b>。每个字段都给了含义、本例取值和标注时怎么用。完整 JSON 折叠在每节末尾，点开才看。</p>
<div class="flow"><div><b>① 要求</b><span>需求文档里的数据要求、标注规则、工具规划</span></div>
<div><b>② 输入</b><span>原始数据长什么样，每个字段是什么、怎么用</span></div>
<div><b>③ 思维链</b><span>标注员按固定步骤写思考过程：每步做什么 + 本例写了什么</span></div>
<div><b>④ 输出</b><span>标注结果有哪些字段、取值范围（码表）、本例结果</span></div></div>
<p class="muted">和技术标准（<code>ai-label/2.0</code>，见 字段手册.html）的对应：输入 = <code>raw</code>；思维链 = <code>reasoning.steps</code>（有图片、语音时前面还有 <code>perception</code> 感知）；
输出 = <code>output</code>。SEN / REC / PRI 三节用的是《数据集列表和参考》里给的数据样例，标注结果按本说明的规则写出；REC、PRI 的输出结构和决策树是新拟的，待确认。</p>
</section>
<section id="overview"><h2>七个数据集总览</h2>
<div class="tw"><table><thead><tr><th>#</th><th>数据集</th><th>代号</th><th>输入</th><th>输出</th><th>思维链步骤</th></tr></thead><tbody>{overview}</tbody></table></div></section>
{secs}
</main></div></body></html>"""


if __name__ == "__main__":
    OUT.write_text(page(), encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}  {OUT.stat().st_size // 1024} KB · 7 个数据集")
