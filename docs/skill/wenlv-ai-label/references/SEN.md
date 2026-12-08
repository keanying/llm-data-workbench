# SEN 游客反馈情感（sen_label）

客户评论表 `src_opinion_social_work_comment_di` 的一行（可能带配图），识别实体、拆出评价点（维度 + 极性 + 关键词 + 归因），给出整体情感。标注结果写回同一行的 AI 结果列。样例：`examples/SEN.json`（7 条：客户表真实行 2 条、无图多维、图文互证、配图失效、高分差评、疑似串景区转复核）。

## 输入

- **raw**：评论表一行里**只留评论本身的 20 个字段**（客户 2026-12-07 定），字段名和表一致、按这个顺序：`scenic_id, scenic_name, channel, work_id, comment_level, comment_parent_id, comment_id, root_comment_id, image_list[], video_list[], location, content, likes, sub_comment_count, sentiment_label, sentiment_score, dimension_tags[], entity_tags[], keyword_tags[], publish_time`。表里其余的列（`id`、`comment_uk`、`commenter_id`、`commenter_name`、`extra_content`、`crawl_time`、`source_box`、`mark_word_tags`）都不进 raw。
- **主键**：`comment_uk` 不进 raw，按 md5(scenic_id␟channel␟work_id␟comment_id) 算（和表里的生成列一致），写在 `meta.source_record_id`；`new_sample.py` 自动算。
- 表里导出的 JSON 文本列（`image_list`、`video_list` 和已有标注列）先解析成数组，**表里没值（NULL）的一律为 `[]`**；`scripts/new_sample.py SEN --raw 导出.jsonl` 会自动处理（整行导出也行，多的列自动丢掉）。
- **文本已有的 AI 标注**：`sentiment_label, sentiment_score, dimension_tags[], entity_tags[], keyword_tags[]`——评论文本的情感（正 / 负 / 中）、维度、实体、关键词已由 AI 标注提取（`sentiment_label` 正向 / 中性 / 负向、`sentiment_score` 1 / 0 / -1 是**单值**，不是数组，表里没值为 null；`dimension_tags`、`entity_tags`、`keyword_tags` 是数组，JSON 文本解析，表里没值为 `[]`）。
- **怎么用已有标注（T4-已有标注）**：SEN 针对这条评论（有配图连图一起），以已有标注为起点逐条核对——符合原文和 T4 规则的沿用，错的、漏的、违反规则的改正（码表外实体、跨维度合并、用评分定情感、关键词不是原文、漏了评价点…）；有配图的补感知、判断图证。推理第 3 步「对照」逐项核对（证据可引用 `dimension_tags[0].dim3`、`keyword_tags[1]` 等），第 4 步写明改了哪些、为什么。output 写核对后的完整结果；已有标注为空（null / `[]`）时按原文从头标注。标完程序把已有标注和本次结果逐项对比（一致几条、去掉的、新增的），写进 `quality.checks`「与表里原标注对比」；本次结果由 output 写回同名列。**原值不丢**：写回会覆盖同名列，原值留在思维链 raw 里——重标（AI 已标 4、6）时已有标注取这份原值，不拿上次 AI 的结果当起点；删掉 / 清理 AI 标注时把原值（连同 flag）写回表，不置空。客户自己的 AI 已经标过的行就是 flag 4 / 6：要以它们为起点重标，选「AI 已标的全部重标（flag 4、6）」；清理只动工作台标过的行，客户的标注不会被清掉。
- **raw_hidden**：`[]`——raw 里没有隐私 / 运维字段，全部给模型看（评论人、头像等根本不进 raw）。
- **media**：`image_list[i]` → `img1…`。视频只留在 raw，不进媒体。没有配图时没有媒体。
- 情感以 `content` 为准（评分不在 raw 里，也不作依据）。回复类评论（`comment_level` = level_2…）的上级评论不在 raw 里：工作台标注时放进提示词作背景，只用来理解指代，不标注、不作证据引用。

## 感知（有配图时）

每张图至少 1 条。能和文字对上的区域写 bbox（如「台阶上全是人」↔ 图中人群区域）；链接失效、看不到画面也写一条「画面质量」。

## 五步

| 阶段 | 写什么 |
|---|---|
| 观察 | 正文整体内容、配图情况（引用感知）；回复类评论看上级评论理解指代 |
| 提取 | 实体、评价点和原文关键词；有图时把文字片段和图中区域对齐 |
| 对照 | 实体按实体标签表归到大类 / 子类；评价点按评价维度表归到一级 / 二级 / 三级；逐条判极性 |
| 排除 | 合并同一评价点的相近说法、拆开褒贬；只出现没评价的实体只进 entities；不单凭图新增情感；判断是否剔除 |
| 结论 | 整体情感、每条评价点、关键词与归因、图证作用 |

## output

| 字段 | 取值 | 写回评论表 |
|---|---|---|
| `discard` | 正常标注 / 广告/竞品引流 / 与景区无关 / 纯情绪无实体 / 评论已删除 / 只有评分无文字 / 多景区串味 / 外语评论 | 剔除的 `sentiment_label` 写「无效」（与景区无关除外：不移除，写回 中性 / 0），其余列留空 |
| `sentiment` | 整体情感 正面 / 中性 / 负面；剔除为 null（纯情绪无实体可保留）；**与景区无关不移除，默认「中性」** | `sentiment_label` 正向 / 中性 / 负向，`sentiment_score` 1 / 0 / -1 |
| `entities[≤10]` | `type` 大类、`subtype` 子类（实体标签表；`景区地名` 没有子类，写 null）、`value` 归一后的实体名、`quote` 原文出处 | `entity_tags` `[{"type","value","subtype"}]` |
| `feedbacks[≤5]` | `dim1 / dim2 / dim3`（评价维度表；排队时长没有三级，写空串）、`polarity`、`entity`（= 某个 entities[].value，没有具体对象为 null）、`keyword` 原文逐字关键词、`keyword_norm` 归集关键字（≤12 字）、`reason` 归因、`opinion` 核心观点（对象 + 评价点，10~30 字）、`quote` 原文片段、`image_support` | `dimension_tags` `[{"dim1","dim2","dim3","sentiment"}]`（去重）、`keyword_tags`、`aggregation_keyword_tags`（去重）、`attribution_details` `[{"word","reason"}]`（与 keyword_tags 一一对应） |
| `image_support` | `raw.image_list` 为空：全部写「无图」；有配图：只能写 佐证 / 无关 / 矛盾 | — |
| `quality.needs_review` | 疑似串景区、拿不准的 | `label_review_flag` 6（需人工复核），否则 4（AI 标注成功） |

一条评价点 = 一个对象的一个维度：同一对象的不同维度分开写，同一维度的多种说法合并成 1 条；纯事实陈述（如游览时长）记中性。码表全文见 `references/codebook.md`（实体标签表 + 评价维度表，由工作台 `sen_codes.py` 生成）。

## 规则

条款以客户《标注规则 T4》原文为准（剔除、实体识别、情感判定、抽取粒度、核心观点、多模态）。推理里引用规则时 `ref` 写条款编号（如 `T4-情感判定(4)`），`quote` 写要点。

**与景区无关（`T4-剔除(1)`，客户 2026-12-07 定）**：评的是酒店、外地餐馆、别的城市等，没有这个景区的景点、设施、服务——**不移除**，`discard` 写「与景区无关」，`sentiment` 默认「中性」（写回 `sentiment_label` 中性、`sentiment_score` 0），不出实体和评价点（对象不在码表、也不是景区）。评论里的好评 / 差评是对别的对象的，不算景区的情感，推理里写明评的是什么。只要评了景区里的任何一项，就按「正常标注」只标景区那部分。和景区不相干的内容里，**只有广告、纯链接、推销拉客才剔除**（「广告/竞品引流」，写回「无效」），其余都不移除。validate：与景区无关的 sentiment 不是「中性」、或出了实体 / 评价点，退回。

剔除口径补充（`T4-剔除(2)~(4)`）：

- **广告/竞品引流**：推销商品或服务、代购代订、刷单返现、「加微信 / 私信领优惠」、给别的景区或商家拉客。有对景区的真实体验、顺带留了联系方式的不算。
- **纯表情 / 符号 → 「纯情绪无实体」**：只有表情、颜文字、`[微笑]` 这类表情代码、标点或重复符号，没有文字内容；配图只是表情包、贴纸的也算。
- **只有链接 / 联系方式 → 「广告/竞品引流」**：正文主要是网址、二维码、口令，或电话 / 微信 / QQ 号，没有对景区的评价。有评价、只是附了一个链接的照常标注。剔除取值只用字段手册里的 8 种，不新增。

## 待客户确认（交付时提醒）

- 期望式表达的极性（见常见退回）。

## 常见退回

- 实体子类不属于大类、用了「本期暂不涉及」的子类（具体人员、餐厅名称），或给景区地名写了子类。
- 维度组合不在评价维度表里（自拟维度、一级二级三级对不上）。
- `keyword` 不是原文逐字片段；关键词重复；`reason` 没说明为什么提这个关键词。
- `feedbacks[].entity` 不在 `entities` 里。
- 评价点全是负面，整体情感却给正面（或反过来）。
- 剔除的评论还出了实体 / 评价点或整体情感。
- 与景区无关的评论当剔除处理（sentiment 写 null、写回「无效」），应为「中性」不移除。
- 跟着评分判极性（5 分但文字是差评）。
- 图里看得到、文字没评价的内容出了条目。
- 有配图却写「无图」，或没配图写了「无关」（MM7）。
- 推理引用了 raw 里没有的字段（`commenter_name`、`extra_content.score` 等），或把评论人、评分写进 raw。
- `quote` 不是原文片段；`opinion` 少于 10 字或超过 30 字。
- `opinion` 照抄原文：和原文重合超过 70%（validate 按连续 ≥2 字的相同片段计算），要概括成「对象 + 评价点」；结尾加了句号。
- 疑问句（「厕所干净吗？」）出了情感：疑问句不算评价。
- 期望式表达（「希望多设几个厕所」）：《标注规则 T4》判负面（期望型负面），产品文档说「是建议不是差评」，两份文档不一致，待客户确认（`references/client_pending.md`）。
