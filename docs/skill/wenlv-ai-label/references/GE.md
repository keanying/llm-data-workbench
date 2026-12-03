# GE 讲解内容评价（ge_label）

一段讲解员口述（录音转写）+ 一条知识库条目，从事实准确性、逻辑连贯性、服务合规性三个维度评价，给 1~5 分和三段评语。样例：`examples/GE.json`（逐句定位事实陈述，面积偏差超容差判高级错误、2 分）。

## 输入

- **raw**：`eval_task_id`；`poi{poi_id, poi_name, scenic_id, province, city, district}`；`kb_entry{kb_id, kb_version, source, facts[{attr, value}], coverage, gaps[]}`；`guide_clip{clip_id, source, guide_id, duration_sec, asr_confidence, media_url, asr_text, collect_time}`。主键 `eval_task_id`。
- **media**：`aud1`，url_path `guide_clip.media_url`（没有真实音频时为 null）、text_path `guide_clip.asr_text`，带 `duration_sec`。
- **知识证据**：`{"type": "knowledge", "ref": "kb_entry.facts[4].value", "quote": "155 亩"}`；知识库没覆盖的话题在 `kb_entry.gaps`。

## 感知

逐句写转写里的**事实陈述**（数字、年代、名称、位置）和**评价性说法**，每条写 `quote` 后用 `fill_char.py` 补字符区间；再写一条「识别质量」（看 `asr_confidence`、听不清的地方）。疑似 ASR 错字记 aspect「疑似错字」。

## 五步

| 阶段 | 写什么 |
|---|---|
| 观察 | 转写置信度、口播噪声、知识库版本与覆盖范围 |
| 提取 | 逐句列出事实陈述（引用感知） |
| 对照 | 每条事实对照知识库同一属性：一致 / 偏差多少（数值容差 ±2%，写出算式） |
| 排除 | 先按读音还原 ASR 错字再判；讲解没提到的不算错；知识库没有的属性不下结论（记 not_judged）；口播重复、口头禅不算逻辑问题 |
| 结论 | 三维度结论、评分、三段评语 |

## output

| 字段 | 取值 |
|---|---|
| `fact_accuracy` | `value`：正确 / 错误 / 无法判断；`errors[{point 问题类型, said 讲解原话, correct 知识库正确说法, kb_ref 如 kb_entry.facts[4], severity 高 / 中 / 低}]`；`asr_restored[]`（如「万利 → 万历」）；`not_judged[]`（知识库没收录、不下结论的说法） |
| `logic` | `value`：连贯 / 不连贯 / 无法判断；`conflicts[]` 写出具体冲突点（哪两句） |
| `compliance` | `value`：合规 / 有风险 / 违规 / 无法判断；`violations[]` |
| `score` | 1~5，按下表；拒答为 null |
| `comment` | 固定三段：「①事实：…。②逻辑：…。③合规：…。」没问题的写「无」/「合规」，错的写出正确信息 |
| `refused` | 识别质量太差、多处听不清时整体拒答：true，三个维度「无法判断」，score null |

**严重度**：高 = 数值偏差超 ±2%、年代 / 朝代错、结构 / 材质 / 形制错；中 = 把知识库里没有的具体细节（数字、年代、名称）当事实讲；低 = 表述不严谨但不改变事实。合规里硬推销、低俗调侃、缺安全提示记「违规」，绝对化用语记「有风险」；逻辑上时间线倒置、前后矛盾记「不连贯」。泛泛的评价性说法（「特别受小朋友欢迎」）库里没有时写进 not_judged，不算错。

**评分**（validate 强制）：

| 分 | 条件 |
|---|---|
| 5 | 三个维度都没有问题 |
| 4 | 只有低级问题 |
| 3 | 有中级问题（含逻辑不连贯、合规有风险），没有高级 |
| 2 | 有 1 处高级问题 |
| 1 | 有 ≥2 处高级问题，或合规「违规」 |
| null | 拒答 |

## 规则

条款以客户《标注规则 T3》原文为准（事实准确性、逻辑、合规、拒答、严重度、评分、评语）。推理里引用规则时 `ref` 写条款编号（如 `T3-事实准确性(3)`），`quote` 写要点。

## 常见退回

- 评分和严重度对不上（validate 会报「GE 评分应为 N」）。
- 拿常识判错：知识库没有的属性下了「错误」结论，应进 not_judged。
- ASR 同音错字直接判错，没有先还原。
- 偏差没写算式（如 120 vs 155，差 22.6%）。
- 评语不是三段，或错的地方没写正确信息。
