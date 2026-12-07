# ai-label/2.0 标准：结构、感知、推理、质检、导出

七个数据集用同一套多模态思维链：先**感知**（逐个媒体写看到 / 听到的，并标出位置），再**推理**（固定 5 步，每步引用感知编号或原始记录里的原文），最后给**结果**。各数据集只在 `raw` 和 `output` 上不同。

## 1. 外层结构

```text
样本
├── schema       固定 "ai-label/2.0"
├── sample_id    <数据集前缀>l_<raw 主键>_v<版本>，如 csl_cs_20260815_000231_v1
├── task / task_name   IMG / CS / GE / SEN / NAR / REC / PRI 及中文名
├── modalities   由 media 推出：媒体类型（image / video / audio / card，按这个顺序）+ text
├── raw          L1 原始记录（真实结构，原样）
├── raw_hidden   不给模型看的 raw 顶层字段（IMG：来源景区、省市区、POI…；SEN：表里已有的标注列；其余 []）
├── prelabel     平台给的候选 / 预标（IMG：3 个候选；其余 null）
├── media        多模态索引：id、类型、在 raw 里的路径
├── perception   感知层：p1、p2…，每条带 bbox / 字符区间
├── reasoning    steps（5 步）+ summary（80~200 字）
├── output       L3 标注结果（英文 key）
├── quality      needs_review、checks（含 MM1~MM7 逐条）、flags
└── meta         dataset、model、prompt_version、labeled_at、watermark、source_record_id（= raw 主键）、origin（真实 / 构造）
                 可选：confidence、difficulty、tags、notes、annotator_id、reviewer_id、review_status、data_flags
```

设计原则：

| 原则 | 做法 |
|---|---|
| 原始数据保持真实结构 | raw 字段名、层级、取值和交付表 / 原始数据字典一致，不改名、不压平、不翻译。Schema 锁定了每个数据集 raw 的字段 |
| 多模态是索引，不是搬运 | media 只记「第几个媒体是什么、在 raw 的哪个字段」，推理里用 img1、aud1 引用 |
| 先看再想，可定位 | 感知每条带位置；推理第 1、2 步必须引用感知 |
| 每个依据可回查 | 证据写 raw 路径 + 原文，质检到 raw 里取值比对 |
| 纯对象 | 整条样本是 JSON 对象，不在字符串里套 JSON；导出训练样本时才序列化 |

人工标注时 meta 这样填：`model: "人工标注"`、`prompt_version: "manual"`、`labeled_at` 写完成时间、`watermark: {dataset, key: sample_id, run_id: ""}`、`annotator_id` 写标注员。

## 2. raw 路径语法

`a.b`、`a[0]`、`turns[2].text`、`kb_entry.facts[4].value`，数组下标从 0 开始（`turns[0]` 是第 1 轮）。REC 的产品可以用筛选写法：`available_products[ticket_id=1405830].ticket_price`。

## 3. media 与 perception

**media**：`{id, type, role, url_path, text_path, width?, height?, duration_sec?}`。`url_path` 指图片 / 音频链接，`text_path` 指文字（转写、语音识别文字、卡片文字），至少有一个，且在 raw 里取得到。

| 数据集 | 媒体 |
|---|---|
| IMG | `img1`：`image_url` |
| CS | `msg_type` 为 image 的轮次 → `img1…`（url_path = `turns[i].text`）；voice → `aud1…`（text_path）；card → `card1…`（text_path） |
| GE | `aud1`：url_path `guide_clip.media_url`、text_path `guide_clip.asr_text` |
| SEN | `images[i]` → `img1…` |
| NAR / REC / PRI | 没有媒体：perception 为 []，证据全部引用 raw / knowledge / rule |

**perception**：`{id, media, aspect, desc, region, quote?, clarity}`

| 媒体 | region | aspect（观察维度） |
|---|---|---|
| 图片 | `{"bbox": [x1, y1, x2, y2]}` 整数，按宽高归一化到 0~1000，左上角为原点；整图属性写 `{"whole": true}` | 主体形态、层数、顶部造型、颜色、材质结构、参照物、倒影、文字标识、环境光线、人流、设施状况、画面质量 |
| 音频转写 / 语音 | `{"char": [开始, 结束]}`（Python 切片，左闭右开），`quote` 与原文逐字一致；有真实音频可加 `"time": [开始秒, 结束秒]` | 事实陈述、评价性说法、诉求、指代、识别质量、疑似错字 |
| 卡片 | `{"char": [...]}` + `quote` | 卡片内容 |

字符区间不用手数：写好 `quote`，跑 `scripts/fill_char.py`。

感知的规矩：

- **只写看到 / 听到的**：不认名字（不写候选景区名；匾额上读出的字可以，aspect 用「文字标识」），不下结论，不写「显然」「一看就是」「毫无疑问」「众所周知」「肯定是」。
- **每个媒体都要有感知**：图片和评论无关、链接失效，也写一条「画面质量」。
- **看不清就如实写**：`clarity` 取 清晰 / 模糊 / 推测；模糊、推测的不能单独作为结论依据。
- **「没有」也是感知**：如「卡片只有票价，没有优惠票适用条件」「画面里没有检票口」，用来支撑「不补数字」「图证无关」。

## 4. reasoning：5 步推理

每步 `{no, stage, title, content, evidence[]}`，REC 另有 `items`（逐项判定）和 `calc`（四维评分）。`stage` 固定依次为 **观察、提取、对照、排除、结论**；`title` 写本数据集这一步做什么（见 `codebook.md`）。

| 阶段 | 通用要求 | IMG | CS | GE | SEN | NAR | REC | PRI |
|---|---|---|---|---|---|---|---|---|
| ① 观察 | 引用感知：媒体整体情况与质量 | 主体形态、光线、遮挡 | 逐轮读对话，图片 / 语音 / 卡片先感知 | 转写置信度、口播噪声、知识库版本 | 正文 + 配图整体 | 画像与知识、禁忌 | 分析用户画像 | 读取外部时空特征 |
| ② 提取 | 引用感知：挑出关键证据，跨模态对齐 | 可验证视觉特征（带 bbox） | 指代消解：「这个」↔ 图片；卡片 ↔ 文字报价 | 逐句事实陈述 | 文字评价片段 ↔ 图中区域 | 可用知识点 | 遍历可用库存（逐个留痕） | 预订数据与预测客流，一致性 ≤5% |
| ③ 对照 | 证据对候选 / 知识库 / 规则 | 逐个对照候选资料 | 对照意图定义与拆分口径 | 逐点对照知识库（±2%） | 对照码表、判极性 | 对照画像定风格 | 排除项归因（一票否决） | 决策树自上而下，命中即停 |
| ④ 排除 | 反证、冲突、看不清的 | 排除干扰项、边界情况 | 缺失槽位不补，图外名称不写 | ASR 还原、未提及、盲区 | 不单凭图新增情感 | 舍弃知识、库外内容 | 四维评分定唯一推荐 | 套公式：取整 → 夹紧 → 限幅；口径缺失停标 |
| ⑤ 结论 | 与 output 一致 | 选中来源景区 | 意图 / 槽位 / 回复 | 三维度 + 评分 + 评语 | 每条情感 + 图证作用 | 风格 + 讲解正文 | 话术，价格锚点一致，行动召唤 | C1~C4 写数值，建议价 / 停标 |

**证据** `{type, ref, quote?}`：

| type | ref | quote |
|---|---|---|
| perception | 感知编号 `p3` | 不写 |
| raw | raw 路径：`turns[2].text`、`content`、`visitor_profile.出游客群名称` | 该路径取值里的原文片段；数字字段写数字本身（如 `"155"`）；字符串数组可写其中一项 |
| knowledge | raw 里知识条目的路径：`kb_entry.facts[4].value`、`sub_poi_knowledge.facts[0].value` | 同上 |
| prelabel | 候选路径：`candidates[1].core` | 同上 |
| rule | 规则编号：`T2-多意图拆分(2)`、`T3-事实准确性(3)`、`NAR-风格(P1)`、`PRI-决策树` | 条款要点 |

写法要求：`content` 点名具体对象和数值，不写空话；不用输入以外的知识；有计算的写出算式。`summary` 把 5 步连成 80~200 字（不算空白字符）。

## 5. 质检规则（validate.py）

Schema（含各数据集 raw 的真实字段、output 枚举值）+ 通用规则 + 多模态规则 + 任务规则：

| 编号 | 规则 | 不通过的例子 |
|---|---|---|
| 通用 | 阶段 = 观察 → 提取 → 对照 → 排除 → 结论；summary 80~200 字；第 2~4 步有证据；`meta.source_record_id` = raw 主键 | 第 3 步没写证据 |
| MM1 | 模态声明与媒体索引：modalities 由 media 推出；media id 不重复；路径在 raw 里取得到 | 声明了 audio 却没有音频媒体 |
| MM2 | 媒体全覆盖：每个媒体至少 1 条感知 | 评论 2 张图只描述了 1 张 |
| MM3 | 定位合法：bbox 在 0~1000、x1<x2、y1<y2；字符区间在文本内且 quote 逐字一致；时间不超时长 | quote 写「面积155亩」，原文是「120亩左右」 |
| MM4 | 证据可追溯：引用的感知存在、每条感知都被用到；raw / knowledge / prelabel 路径取得到且 quote 是原文 | 回复里写「成人票100元」，对话里没有 |
| MM5 | 推理落地：有媒体的样本，第 1、2 步都要引用感知 | 跳过感知直接下结论 |
| MM6 | 感知中立：不写候选名（文字标识除外）、不写断言词 | 感知写「天坛公园的祈年殿」 |
| MM7 | 任务约束与答案隔离：IMG 选中至少 2 条带 bbox 的可验证特征、结论写出所选景区；不能引用 raw_hidden；SEN 图证与配图情况一致 | 推理引用 `scenic_name`（来源景区） |
| 任务 | CS 二级属于一级、整段分类与诉求个数一致；GE 评分按严重度口径；SEN 子类属于大类、quote 是原文；REC 协议三层质检；PRI 建议价整数、在保底 ~ 封顶之间、不超限幅、action 与涨跌一致、C1~C4 写数值 | 见各数据集文档 |

脚本查不了的（风格是否推对、严重度是否选对、bbox 是否真框住了特征……）在 `validate.py` 输出最后列出，审核时逐条看。

## 6. 导出微调样本（render.py）

标准 JSON 是唯一的源数据，导出时才把模型输入、模型输出各序列化一次：

- **user**：每个媒体一行 `[img1] 第 3 轮游客发送的现场照片` 接媒体本身；然后 `原始记录：{raw 去掉 raw_hidden}`、`候选 / 预标：{prelabel}`。转写、语音、卡片文字已经在原始记录里，不另抄。
- **assistant**：

| --style | assistant | 用于 |
|---|---|---|
| `think`（默认） | `<think>【感知】…【① 观察】依据：…【⑤ 结论】…【小结】…</think><answer>结果 JSON</answer>` | LLaMA-Factory、ms-swift（加 `--format swift`）、阿里云百炼 |
| `split` | `reasoning_content` 放感知 + 推理，`content` 只放结果 JSON | 火山方舟、DeepSeek 风格平台 |
| `json` | `{perception, reasoning, output}` | 评测、程序解析中间过程；不用于训练对话模型 |

- `--bbox abs`：换算成像素坐标（Qwen2.5-VL 等），需要 `media.width / height` 等于实际送进模型的那张图的尺寸。默认 0~1000（Qwen3-VL、豆包）。
- `--no-audio`：不附音频文件，只用转写。
- REC 的 think / split 就是协议 v1.2 的 inline / field 渲染。
- `quality`、`meta` 不进样本。整个数据集每条都带思维链，不混入无思维链样本。
