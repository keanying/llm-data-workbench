# SEN 游客反馈情感（sen_label）

客户评论表 `src_opinion_social_work_comment_di` 的一行（可能带配图），识别实体、拆出评价点（维度 + 极性 + 关键词 + 归因），给出整体情感。标注结果写回同一行的 AI 结果列。样例：`examples/SEN.json`（7 条：客户表真实行 2 条、无图多维、图文互证、配图失效、高分差评、疑似串景区转复核）。

## 输入

- **raw**：评论表一行，字段名和表一致，分两部分：
  - **核心字段**：`scenic_id, scenic_name, channel, work_id, comment_level, comment_parent_id, comment_id, content, image_list[]`，回复类评论另有 `thread`（上级评论）。
  - **表里已有的标注**：`sentiment_label, sentiment_score, dimension_tags[], entity_tags[], keyword_tags[]`（标注前表里的值，客户已标或上一版 AI；表里没值的一律为 `[]`，不是 null）。标注后辅助分析靠它和本次结果对照。
  - 评论人、点赞数、评分、采集时间等其他列不读也不存。
- **raw_hidden**：`sentiment_label, sentiment_score, dimension_tags, entity_tags, keyword_tags`——表里已有的标注就是答案，**不给模型看、推理不能引用**（MM7），按 content 独立标注。标完程序逐项对比（整体情感、维度、实体、关键词：一致几条、表里有本次没有的、本次新增的），写进 `quality.checks`「与表里原标注对比」，只作分析，不影响校验和复核。
- 主键 `comment_uk` = md5(scenic_id␟channel␟work_id␟comment_id)，由核心字段算出，和表里的生成列一致，写在 `meta.source_record_id`。
- 表里的 JSON 文本列（`image_list`、`dimension_tags`、`entity_tags`、`keyword_tags`）进 raw 前解析成数组，`sentiment_score` 转整数，空值写 `[]`；`scripts/new_sample.py SEN --raw 导出.jsonl` 会自动处理。
- 本次结果由 output 写回同名列（覆盖表里原值；原值保留在思维链表这条记录的 raw 里）。
- **media**：`image_list[i]` → `img1…`。视频只留在 raw，不进媒体。没有配图时没有媒体。
- 情感以 `content` 为准；`thread`（上级评论）只作背景，帮助理解回复里的指代，不参与标注。

## 感知（有配图时）

每张图至少 1 条。能和文字对上的区域写 bbox（如「台阶上全是人」↔ 图中人群区域）；链接失效、看不到画面也写一条「画面质量」。

## 五步

| 阶段 | 写什么 |
|---|---|
| 观察 | 正文整体内容、配图情况（引用感知）、评分只作参考；回复类评论看上级评论理解指代 |
| 提取 | 实体、评价点和原文关键词；有图时把文字片段和图中区域对齐 |
| 对照 | 实体按实体标签表归到大类 / 子类；评价点按评价维度表归到一级 / 二级 / 三级；逐条判极性 |
| 排除 | 合并同一评价点的相近说法、拆开褒贬；只出现没评价的实体只进 entities；不单凭图新增情感；判断是否剔除 |
| 结论 | 整体情感、每条评价点、关键词与归因、图证作用 |

## output

| 字段 | 取值 | 写回评论表 |
|---|---|---|
| `discard` | 正常标注 / 广告/竞品引流 / 纯表情/符号 / 链接/联系方式 / 与景区无关 / 纯情绪无实体 / 评论已删除 / 只有评分无文字 / 多景区串味 / 外语评论 | 剔除的 `sentiment_label` 写「无效」，其余列留空 |
| `sentiment` | 整体情感 正面 / 中性 / 负面；剔除为 null（纯情绪无实体可保留） | `sentiment_label` 正向 / 中性 / 负向，`sentiment_score` 1 / 0 / -1 |
| `entities[≤10]` | `type` 大类、`subtype` 子类（实体标签表；`景区地名` 没有子类，写 null）、`value` 归一后的实体名、`quote` 原文出处 | `entity_tags` `[{"type","value","subtype"}]` |
| `feedbacks[≤5]` | `dim1 / dim2 / dim3`（评价维度表；排队时长没有三级，写空串）、`polarity`、`entity`（= 某个 entities[].value，没有具体对象为 null）、`keyword` 原文逐字关键词、`keyword_norm` 归集关键字（≤12 字）、`reason` 归因、`opinion` 核心观点（对象 + 评价点，10~30 字）、`quote` 原文片段、`image_support` | `dimension_tags` `[{"dim1","dim2","dim3","sentiment"}]`（去重）、`keyword_tags`、`aggregation_keyword_tags`（去重）、`attribution_details` `[{"word","reason"}]`（与 keyword_tags 一一对应） |
| `image_support` | `raw.image_list` 为空：全部写「无图」；有配图：只能写 佐证 / 无关 / 矛盾 | — |
| `quality.needs_review` | 疑似串景区、拿不准的 | `label_review_flag` 6（需人工复核），否则 4（AI 标注成功） |

一条评价点 = 一个对象的一个维度：同一对象的不同维度分开写，同一维度的多种说法合并成 1 条；纯事实陈述（如游览时长）记中性。码表全文见 `references/codebook.md`（实体标签表 + 评价维度表，由工作台 `sen_codes.py` 生成）。

## 规则

条款以客户《标注规则 T4》原文为准（剔除、实体识别、情感判定、抽取粒度、核心观点、多模态）。推理里引用规则时 `ref` 写条款编号（如 `T4-情感判定(4)`），`quote` 写要点。

剔除口径补充（`T4-剔除(2)~(4)`）：

- **广告/竞品引流**：推销商品或服务、代购代订、刷单返现、「加微信 / 私信领优惠」、给别的景区或商家拉客。有对景区的真实体验、顺带留了联系方式的不算。
- **纯表情/符号**：只有表情、颜文字、`[微笑]` 这类表情代码、标点或重复符号，没有文字内容；配图只是表情包、贴纸的也算。
- **链接/联系方式**：正文主要是网址、二维码、口令，或电话 / 微信 / QQ 号，没有对景区的评价。有评价、只是附了一个链接的照常标注。

## 待客户确认（交付时提醒）

- 期望式表达的极性（见常见退回）。

## 常见退回

- 实体子类不属于大类、用了「本期暂不涉及」的子类（具体人员、餐厅名称），或给景区地名写了子类。
- 维度组合不在评价维度表里（自拟维度、一级二级三级对不上）。
- `keyword` 不是原文逐字片段；关键词重复；`reason` 没说明为什么提这个关键词。
- `feedbacks[].entity` 不在 `entities` 里。
- 评价点全是负面，整体情感却给正面（或反过来）。
- 剔除的评论还出了实体 / 评价点或整体情感。
- 跟着评分判极性（5 分但文字是差评）。
- 图里看得到、文字没评价的内容出了条目。
- 有配图却写「无图」，或没配图写了「无关」（MM7）。
- 推理引用了 raw 里没有的字段（如评论人、评分）（MM4 取不到）；引用了表里已有的标注 `sentiment_label` 等（MM7）。
- `quote` 不是原文片段；`opinion` 少于 10 字或超过 30 字。
- `opinion` 照抄原文：和原文重合超过 70%（validate 按连续 ≥2 字的相同片段计算），要概括成「对象 + 评价点」；结尾加了句号。
- 疑问句（「厕所干净吗？」）出了情感：疑问句不算评价。
- 期望式表达（「希望多设几个厕所」）：《标注规则 T4》判负面（期望型负面），产品文档说「是建议不是差评」，两份文档不一致，待客户确认（`references/client_pending.md`）。
