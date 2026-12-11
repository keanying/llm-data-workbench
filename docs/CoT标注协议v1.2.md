# 文旅 CoT 数据标注协议 v1.2（修订 1.2.1）

> 适用范围：文旅 7 类模型（IMG 图像识别、CS 客服、GE 讲解评价、NAR 个性化讲解、SEN 情感分析、REC 票务组合推荐、PRI 动态定价）的思维链（CoT）微调数据。
> 依据：客户《文旅标注核心任务与 AI 模型标注用例》PPT，以及《T1~T4 标注规则》文档。
> 本版状态：REC 已与客户规范逐项对齐，可以开标；其余 6 类只有步骤模板（draft），需客户确认后开标。

## 0. 版本变更

| 版本 | 变更 |
| --- | --- |
| v1.0 | 初稿：`<think>` + `<answer>`，0~3 个产品的组合推荐 |
| v1.1 | 按客户 REC 规范修正：唯一推荐品、五步思考链、四维评分、80~150 字话术 |
| v1.2 | ① `reasoning_content` 从纯文本改为**通用结构化模型**，7 类任务共用；② 定义两个数据模型：**标注样本**（Annotation Sample）和**训练样本**（Train Sample），后者只能由脚本从前者渲染生成；③ 新增任务模板注册表；④ REC 的 `<answer>` 去掉 `traverse`（遍历信息只留在思维链里，避免重复）；⑤ 字段引用由质检脚本回查输入，值对不上直接退回 |
| v1.2.1 | 数据模型不变（样本仍为 `REC/1.2`），修订模板与脚本：① 没有票 ID 的产品按 `product_id` 认（模板 `item_id`）；② field 模式用 `system_prompt_field`，不再要求输出标签；③ 话术「最」只拦绝对化搭配，行动召唤看最后一句；④ 四维系数按分档回查；⑤ 模板加 `input_schema`，新增 `clean_input.py`，说明只做格式清洗；⑥ 样例改正：产品说明还原为客户原文（原样例补过标点、把编号「4、」改成「7、」），话术去掉输入里没有依据的「趁秋天」 |
| v1.2.2 | 数据模型不变，按客户真实语料（核销事件）补规则：① `trigger_product` 就是本次已购的票，按「重复消费」排除；② 核销 / 已购 / 预定后，同行里有的那类人的同园普通入园票按「已含权益」排除（按整笔订单算，不比票面人数；附加项目和套票、联票等升级票不算同一权益）；③ 票名算票面人数（「1大1小」按数字），同行结构取画像和票面的较大值；儿童人数多于登记的年龄、票面人数多于画像时要上报「数据矛盾」；④ 话术不写同行人数（票名原文除外）；⑤ `avg_ticket_price` 等上游画像字段混入了未支付订单，只作参考、不参与评分 |
| v1.2.2（2026-12 补） | 数据模型不变，新增可选输入 `scenic_tickets`（携程票种，不在原始流水 raw 里）：和可售列表一起遍历、打分、可推荐（5.1.1）；模板 `items_cover` 改为路径列表；答案 `ticket_id` 允许字符串（携程票 ID）；没有推荐时话术里的金额也回查 |
| v1.2.2（2026-12 补二） | 数据模型不变：含本景区门票的多景区联票（「A景区门票+本景区门票」）在已购本景区入园后按「已含权益」排除，同园全景联票 / 通票和套票照常打分；分差「接近」没有固定优先规则，看情况推荐并送人工复核 |
| v1.2.2（2026-12 补三） | 数据模型不变：一定要给一个推荐，只有候选全被一票否决才能「没有推荐」（价格过高、评分较低不能作为不推荐的理由）；分差接近 / 同分时按画像推相对最合适的一个，不再挡导出 |

## 1. 数据流

```
原始数据 ──清洗──▶ input
                   │
标注员 ──按任务模板填写──▶ 标注样本 Annotation Sample（input + reasoning_content + content + meta）
                   │
            validate.py 三层质检 ──不通过──▶ 退回标注员
                   │通过，且 review_status=approved
            render.py 渲染（inline / field）
                   ▼
            训练样本 Train Sample（messages）──▶ SFT / RL
```

原则：**训练样本不手写**。标注员只维护标注样本，训练格式统一由脚本生成。以后换基座、换模板，只需重新渲染。

## 2. 模型一：标注样本（Annotation Sample）

Schema 文件：`schemas/annotation_sample.schema.json`

### 2.1 顶层字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `sample_id` | string | 唯一编号，如 `REC_000001` |
| `task_type` | enum | `IMG` / `CS` / `GE` / `NAR` / `SEN` / `REC` / `PRI` |
| `protocol_version` | string | `任务/版本`，如 `REC/1.2` |
| `input` | object | 清洗后的模型输入，原样进入训练样本的 user 消息 |
| `reasoning_content` | object | **结构化思维链**，见 2.2 |
| `content` | object | 最终答案，结构由任务模板的 `answer_schema` 约束 |
| `meta` | object | 标注员、审核员、审核状态、数据问题上报 |

### 2.2 通用思维链模型 `reasoning_content`

```
reasoning_content
├── cot_version      固定 "1.0"
├── template_id      任务模板编号，如 REC-5step-v1
└── steps[]          步骤数组，个数、顺序、key、name 必须与模板完全一致
    ├── no           序号，从 1 开始
    ├── key          英文键，如 profile / traverse / score
    ├── name         中文步骤名，与客户规范逐字一致
    ├── evidence[]   字段引用：{ref, value, note?}
    ├── items[]      逐项判定：{target_id, target_name?, facts?, verdict, reason_code?, reason, evidence[]?}
    ├── calc         计算与自检：{target_id?, expr?, terms[], result, unit?, checks[]?, compare?} 或 null
    └── conclusion   本步小结（必填）
```

每一步都由 4 个构件按需组合。不用的构件填空数组或 `null`，不能省略 key：

| 构件 | 解决什么问题 | 对应客户要求 | 典型用法 |
| --- | --- | --- | --- |
| `evidence` | 判断有据可查 | 「归因到字段」「禁止图外知识」「事实以对话内容为准」 | REC 画像分析、PRI 读取特征 |
| `items` | 候选逐个表态 | 「遍历要留痕」「干扰项逐个点名排除」 | REC 遍历库存、IMG 逐一排除、NAR 知识点取舍、CS 意图拆分 |
| `calc` | 计算可复核 | 「四维评分」「合规自检要写数值」 | REC 评分、PRI 建议价与 C1~C4 自检 |
| `conclusion` | 本步说了什么 | 全部任务 | 每一步都要写 |

**字段引用路径语法**（`ref` 相对 `input`）：

| 写法 | 含义 | 示例 |
| --- | --- | --- |
| `a.b` | 对象取字段 | `user_profile.price_sensitivity` |
| `a[0]` | 数组取下标 | `user_profile.interest_tags_top3[0]` |
| `a[key=value].b` | 数组按键筛选 | `available_products[ticket_id=1137004].ticket_stock` |
| `a[*].b` | 取全部（仅模板 `items_cover` 用） | `available_products[*].ticket_id` |

`value` 必须与 `input` 中的实际值完全一致，质检会逐条回查。这条规则从机制上杜绝「凭印象写画像」。

**items 示例**（REC 第 ② 步的一行）：

```json
{
  "target_id": "1405830",
  "target_name": "坡峰岭景区门票·团队成人票",
  "facts": "¥20 / 余1500",
  "verdict": "不推",
  "reason_code": "客群不符",
  "reason": "适配客群「朋友结伴」，本次独自旅行",
  "evidence": [
    {"ref": "available_products[ticket_id=1405830].applicable_tourist_group_name", "value": "朋友结伴"}
  ]
}
```

**calc 示例**（REC 第 ④ 步）：

```json
{
  "target_id": "1137004",
  "terms": [
    {"name": "客群", "weight": 40, "coef": 1.0, "value": 40,   "basis": "适配客群「成人」与同行结构完全一致"},
    {"name": "痛点", "weight": 30, "coef": 1.0, "value": 30,   "basis": "同时命中「花费可控看山水」与兴趣标签「山水风光」"},
    {"name": "库存", "weight": 15, "coef": 1.0, "value": 15,   "basis": "余3200，≥500"},
    {"name": "价格", "weight": 15, "coef": 0.7, "value": 10.5, "basis": "价格敏感度高；¥40 不是在售最低价，但不高于中位价"}
  ],
  "result": 95.5,
  "compare": {"runner_up_id": null, "runner_up_score": null, "gap": null, "status": "无次优"}
}
```

PRI 的合规自检写在 `calc.checks`，如 `{"id": "C1", "expr": "168 ≤ 200", "pass": true}`。

### 2.3 `meta`

| 字段 | 说明 |
| --- | --- |
| `annotator_id` / `reviewer_id` | 标注员 / 审核员 |
| `review_status` | `draft` → `submitted` → `approved` / `rejected`；只有 `approved` 会被渲染 |
| `data_flags[]` | 数据问题上报：`{code, target_id, note}`，`code` 取 `数据矛盾` / `说明截断` / `字段缺失` / `串图错配` / `资源失效` / `其他` |
| `reject_reasons[]` | 退回原因（审核员填写） |

## 3. 模型二：训练样本（Train Sample）

Schema 文件：`schemas/train_sample.schema.json`；生成命令：`python scripts/render.py`

```json
{
  "sample_id": "REC_000001",
  "task_type": "REC",
  "protocol_version": "REC/1.2",
  "render_mode": "inline",
  "messages": [
    {"role": "system", "content": "<任务模板的 system_prompt>"},
    {"role": "user", "content": "<input 的紧凑 JSON 字符串>"},
    {"role": "assistant", "content": "<think>\n…\n</think>\n<answer>\n…\n</answer>"}
  ]
}
```

两种渲染模式：

| 模式 | assistant 消息 | 适用 |
| --- | --- | --- |
| `inline`（默认） | `content` = `<think>思维链</think><answer>答案 JSON</answer>` | DeepSeek-R1 蒸馏格式；通用 chat 模板；RL 阶段用正则解析 `<answer>` 做规则奖励 |
| `field` | `reasoning_content` = 思维链文本，`content` = 答案 JSON | DeepSeek API 格式；Qwen3 等带原生思考模板的基座 |

field 模式没有 `<think>` / `<answer>` 标签，system 消息用模板的 `system_prompt_field`（不要求输出标签）；模板没写时退回 `system_prompt`。

**渲染规则**（结构化 → 文本，由 `scripts/cotlib.py` 实现）：

| 构件 | 渲染为 |
| --- | --- |
| 步骤头 | `【① 步骤名】` |
| `evidence` | `依据：字段=值；字段=值`（`user_profile.` 前缀省略） |
| `items` | `- 编号 名称（事实）：结论——理由（归因码）` |
| `calc`（带权重） | `编号 = 客群 40×1.0（40） + … = 95.5`，下一行 `次优：…` |
| `calc.checks` | `- C1：168 ≤ 200 ✓` |
| `conclusion` | 原文一行 |

渲染结果示例（REC，节选）：

```
<think>
【① 分析用户画像】
依据：visitor_group_name=独自旅行；companion_adult_num=1；companion_child_num=0；…；price_sensitivity=高
本次是一位 44 岁北京男性成人单独出行，对价格敏感。……痛点：一个人出行，不想为团队票、亲子套票多付钱……
【② 遍历可用库存】
- 1405830 坡峰岭景区门票·团队成人票（¥20 / 余1500）：不推——适配客群「朋友结伴」，本次独自旅行（客群不符）
- 1137004 坡峰岭红叶节·直通车成人票（¥40 / 余3200）：推——适配客群「成人」与 1 名成人一致；……
……
【④ 确定推荐项（四维评分）】
1137004 = 客群 40×1.0（40） + 痛点 30×1.0（30） + 库存 15×1.0（15） + 价格 15×0.7（10.5） = 95.5
次优：无
……
</think>
<answer>
{"decision": "推荐", "recommend": {…, "score": 95.5}, "runner_up": null, "pitch": "……现在就把红叶节加入行程吧。"}
</answer>
```

## 4. 任务模板注册表

文件：`templates/task_templates.json`。新增任务或改步骤，只改这个文件，Schema 与脚本都不用动。

| 任务 | 模板 | 状态 | 步骤 | 来源 |
| --- | --- | --- | --- | --- |
| REC 票务组合推荐 | REC-5step-v1 | ✅ confirmed | ① 分析用户画像 ② 遍历可用库存 ③ 排除项归因 ④ 确定推荐项（四维评分）⑤ 构思话术 | PPT 第 24~27 页 |
| IMG 景点图像识别 | IMG-5step-v1 | draft | ① 主体形态 ② 材质结构 ③ 环境光线 ④ 逐一排除 ⑤ 结论 | T1「推理描述固定顺序」 |
| GE 讲解内容评价 | GE-4step-v1 | draft | ① 事实准确性 ② 逻辑连贯性 ③ 服务合规性 ④ 综合评分 | T3「三维度固定顺序」 |
| NAR 个性化讲解 | NAR-3step-v1 | draft | ① 画像分析 ② 知识点筛选 ③ 风格与字数规划 | PPT 第 17 页示例 |
| PRI 动态定价 | PRI-6step-v1 | draft | ① 读取外部时空特征 ② 评估预订数据与预测客流 ③ 命中定价规则* ④ 计算建议价* ⑤ 合规性自检 ⑥ 确定最终建议 | PPT 第 29 页（*③④ 名称材料中缺失，暂定） |
| CS 智能客服 | CS-3step-v1 | draft | ① 意图拆分 ② 槽位提取 ③ 回复生成 | 客户未规定步骤，建议稿 |
| SEN 情感分析 | SEN-4step-v1 | draft | ① 剔除判断 ② 实体识别 ③ 情感判定 ④ 核心观点 | 客户未规定步骤，建议稿 |

每个步骤可声明的约束：`require`（必须非空的构件）、`min_evidence`、`verdicts`（items 允许的结论）、`negative_verdict`、`item_evidence_required`、`items_cover`（必须逐项覆盖的输入路径）、`item_id`（逐项覆盖时按哪几个键认编号，依次取第一个非空值；REC 为 `["ticket_id", "product_id"]`）、`calc_terms`（固定维度与权重）。

模板级还可声明：`input_schema`（清洗后 input 的字段校验，REC 已声明）、`system_prompt_field`（field 模式的 system 消息）。

## 5. REC 任务细则（客户规范）

**场景**：用户购买基础票后，从剩余库存推荐关联产品，促成二次消费。
**原始数据**：用户画像 + 已购订单 + 实时库存快照。
**输出**：唯一推荐品 + 五步思考链 + 80~150 字话术。一定要给一个推荐：只要还有没被一票否决的候选就必须推一个；只有候选全被一票否决才「没有推荐」。

### 5.1 输入补充与清洗

| 字段 | 要求 |
| --- | --- |
| `purchased_products` | **必填**。已购订单：订单号、产品、票数、实付金额、游玩日期、订单状态。缺失时填 `[]` 并上报 `字段缺失` |
| `trigger_product` / `travel_date` | 没有就填 `null`。`trigger_product` 是本次核销 / 已购 / 预定的票（`trigger_event` 为取消、过期时不算已购），推荐时按「重复消费」排除（1.2.2） |
| `product_desc` | **只做格式清洗**：去掉 `&nbsp;` 等 HTML 实体、合并空白、去掉中文标点两侧空格、去掉紧挨着的重复标签；**不改字词、不补标点、不改编号**（原文编号错乱照原样保留）。被截断的加 `desc_truncated: true`，截断部分不得推断，并在 `data_flags` 上报 `说明截断` |
| 产品编号 | 有 `ticket_id` 用票 ID；只有产品、没有票的（`ticket_id` 为 `null`），items 的 `target_id`、筛选路径都用 `product_id` |
| `ticket_stock = 0` | 保留在输入中，让模型学会排除 |

清洗命令：`python scripts/clean_input.py raw.json --truncated 1137004 > input.json`（缺失字段会提示上报）。

画像冲突：兴趣标签与本次同行结构冲突时（如兴趣含「亲子研学」但 `companion_child_num=0`），以同行结构为准。这与客户 NAR 规则一致：出游客群优先于兴趣标签。

同行人数（1.2.2）：上游按实名游客汇总同行人数，一张「1大1小」这类多人票带进来的人可能没登记证件和年龄，人数会偏少、儿童没有年龄。按触发票票名算票面人数（「N大M小」按数字；双人 / 情侣 2 个成人；家庭 / 亲子 / 多人没写数字的算未知；儿童票（含大童、中童、小童、童票）1 个儿童；老人票 1 个长者；其余 1 个成人），同行结构取画像和票面的较大值，推理里写「至少」；儿童人数多于登记的年龄个数、或票面人数多于画像时，在 `meta.data_flags` 上报「数据矛盾」（note 写明同行人数怎么存疑），这时年龄限制没法核对。

画像字段（1.2.2）：`avg_ticket_price`、`price_sensitivity`、`member_level`、`prefer_*` 由上游预定画像算出，目前混入了未支付订单（待数仓修正）。价格维度只按 `price_sensitivity` 分档，`avg_ticket_price` 只作参考、不参与评分，推理里不要把它当成游客实付的事实。

### 5.1.1 携程票种（2026-12 接入）

REC 是基于历史推荐新票：原始请求（raw，原始流水）原样不改，本景区携程在售的票种（`ods_prd_scenic_tickets_d_f`）作为可推荐的新票补进来，协议样本里是 `input.scenic_tickets`（可选，没有就没有这个键），工作台标准 JSON 里放在顶层 `knowledge.scenic_tickets`（证据 `type` 写 `knowledge`），不进 `raw`。标注团队拿到票种表导出（CSV / JSON）后，用 skill 生成骨架时一起带上：`python scripts/new_sample.py REC --raw 请求.jsonl --tickets 票种.csv -o 待标.jsonl`。

| 项 | 要求 |
| --- | --- |
| 匹配 | 只按 `scenic.scenic_id`；票种表里没有这个 ID 的不挂（名字相近也可能不是同一个景区） |
| 留的字段 | `ticket_id`（字符串）、`ticket_type`、`ticket_type_name`、`ticket_group_name`、`ticket_name`、`people_type`、`suitable_people_desc`、`ticket_desc`、`ticket_price`、`ticket_price_num`、`market_price_num`、`is_free_flag`、`is_main_ticket_flag`、`stock_status`、`advance_booking_days`、`reservation_tag`、`refund_tag`、`valid_period_tag`、`promotion_tags`、`included_elements`、`product_id`、`yearly_sale_count`、`fetch_time`；同名同人群同价同类只留一个，每个景区最多 30 个，没有价格的不挂 |
| 遍历 | 第 ② 步要逐项覆盖 `available_products` **和** `scenic_tickets`（模板 `items_cover` 是两个路径），引用写 `scenic_tickets[ticket_id=88119870].people_type` |
| 映射 | 推荐携程票种时：`product_id` ← 票种的 `product_id`，`product_name` ← `ticket_group_name`（没有取景区名），`ticket_id` / `ticket_name` 原样，`price_anchor` ← `ticket_price_num`；票面人数按 `people_type` + 票名算；权益只取 `ticket_desc`、`included_elements` |
| 售罄 / 库存 | `stock_status` 为 `1` 在售，库存系数 1.0；为空 = 状态未知，按在售、系数 0.85；其他值按售罄一票否决（码值待数仓确认） |
| 已含权益 | 和上游产品同一规则：门票、精选（`ticket_type` 1、2）按票名判断是不是普通入园票；体验、联票、年卡、套票、夜游、讲解、交通、VIP 是附加项目或升级票，照常打分。例外：写明「16:00后入园」这类入园时间的夜场票只是晚入园的门票，全天入园票的订单已含（`people_type` 为不限人群 / 单人票的，同行有人就算已含）；没写入园时间的夜场（演出、活动场次）照常打分。例外：**含本景区门票的多景区联票**（「长沙海底世界门票+长沙世界之窗门票」）在已购本景区入园票后，联票里本景区这一半重复，按「已含权益」排除（客户口径，程序按名称里「+」两边一边是本景区、另一边是别的景区门票来认）；同园的全景联票 / 通票、「门票+讲解+手工」这类套票不算，照常打分 |
| 价格 | 在售价（价格维度的中位价、最低价）把在售的携程票种一起算 |
| 没有推荐 | 话术引导买基础票时可以写票价，但金额必须是某个候选的票价或说明里写的金额 |
| 预填与修正 | skill 生成骨架时第 ② 步程序能定的一票否决直接写好（本次已购「重复消费」、已含权益、售罄、只给同行里没有的那类人用的入园票「客群不符」），标注员只判留空的项；`validate.py --fix` 只修算术（库存、价格系数和泛化客群的 0.6 按 5.4 规则算，每维得分、总分、分差、次优）和格式（第 ④ 步 calc 换了字段名或多包一层的改回 terms / result / compare，第 ③ 步漏列的不推项按归因码补列，quote 写成原值），并把改动过的预填项恢复，不改推荐结论和话术 |

### 5.2 五步要求

| 步骤 | 构件 | 必须写出 |
| --- | --- | --- |
| ① 分析用户画像 | evidence（≥3 条）+ conclusion | 同行结构、价格敏感度、兴趣标签；提炼 1~2 个痛点 |
| ② 遍历可用库存 | items（覆盖全部 `available_products`，挂了携程票种的连 `scenic_tickets` 一起） | 每个产品「推 / 不推」+ 一句理由；否定结论必须带 `reason_code` 和字段引用；至少排除 2 个 |
| ③ 排除项归因 | conclusion | 按归因分组列出被排除的产品，与第 ② 步一致 |
| ④ 确定推荐项（四维评分） | calc | 4 个维度的权重、系数、得分、总分；次优与分差 |
| ⑤ 构思话术 | conclusion | 价格锚点、权益来源、痛点切入、行动召唤 |

### 5.3 一票否决与归因

| 归因码 | 类型 | 判定依据 |
| --- | --- | --- |
| 重复消费 | 否决 | 已购订单中已有同一产品 |
| 已含权益 | 否决 | 已购套票已包含该产品的权益。核销 / 已购 / 预定后：同行里有的那类人（成人 / 儿童 / 长者），同园的普通入园票一律算已含（如核销了「1大1小」亲子票，再推儿童票、成人票、全价票都是已含权益）。不按触发票的票面人数比：同行按整笔订单统计，触发票只是订单里一张，其他人的票输入里看不到。不算同一权益、照常打分的：夜场、演出、讲解、餐饮、索道、观光车等附加项目；套票、联票、通票和费用包含里有附加项目的升级票（客户示例已买成人大门票，仍推含门票 + 儿童讲解 + 手工的亲子研学套票）；只买了夜场、游船等附加项目的，白天入园票不算已含，但名称里含同一个附加项目的产品（已核销游船票，再推「游船票+景区交通」）算已含，套票、联票照常打分（1.2.2）。例外：**含本景区门票的多景区联票**（「长沙海底世界门票+长沙世界之窗门票」）在已购本景区入园票后，联票里本景区这一半重复，按「已含权益」排除（客户口径，程序按名称里「+」两边一边是本景区、另一边是别的景区门票来认）；同园的全景联票 / 通票、「门票+讲解+手工」这类套票不算，照常打分（1.2.2 补） |
| 客群不符 | 否决 | `applicable_tourist_group_name` 与本次同行结构不一致 |
| 售罄 | 否决 | `ticket_stock = 0`；携程票种 `stock_status` 不是 1 也不为空 |
| 年龄不符 | 否决 | 说明中的年龄或身高限制与同行人不符 |
| 价格过高 | 非否决 | 只在价格维度扣分，不能作为「没有推荐」的理由（2026-12 客户口径：一定要给一个推荐） |
| 评分较低 | 非否决 | 未被否决，但分数低于推荐品 |

字段互相矛盾的产品照常归因，同时在 `meta.data_flags` 上报 `数据矛盾`，参照客户 T1「串图剔除上报」。

### 5.4 四维评分

总分 = 客群 40×系数 + 痛点 30×系数 + 库存 15×系数 + 价格 15×系数。权重来自客户规范；系数分档按客户示例反推，**待客户确认**：

| 维度 | 权重 | 系数分档 |
| --- | --- | --- |
| 客群 | 40 | 1.0：与同行结构完全一致；0.6：「全客群」等泛化客群 |
| 痛点 | 30 | 1.0：同时命中核心痛点与兴趣标签；0.5：命中其一；0：都不命中 |
| 库存 | 15 | 1.0：余量 ≥ 500；0.85：100~499；0.7：1~99。携程票种：在售 1.0，状态未知 0.85 |
| 价格 | 15 | 敏感度低：1.0。敏感度中：不高于在售中位价 1.0，否则 0.7。敏感度高：在售最低价 1.0，不高于中位价 0.7，否则 0.4 |

次优只在未被否决的产品中选；分差 < 10 标「接近」：分数相同或相近、摸不清时按画像（客群、兴趣标签、年龄、出行方式、消费习惯）推相对最合适的一个，第 ④ 步写一句为什么选它，不留空，照常导出（可抽查）也一样，由标注员看情况选一个），≥ 10 标「正常」；没有次优标「无次优」。

### 5.5 `content`（答案）

```json
{
  "decision": "推荐 | 没有推荐",
  "recommend": {"product_id": 289464, "ticket_id": 1137004, "product_name": "坡峰岭红叶节", "ticket_name": "直通车成人票", "price_anchor": 40.0, "score": 95.5},
  "runner_up": null,
  "pitch": "80~150 字推荐话术"
}
```

- `没有推荐` 时 `recommend` 为 `null`，话术引导用户买基础票或下次再来。
- `runner_up` 有次优时为 `{ticket_id, score, gap}`（没有票 ID 的产品写 `product_id`），与第 ④ 步 `compare` 一致。

### 5.6 话术红线

1. 80~150 字，**最后一句**（以句号 / 感叹号 / 问号分句）是行动召唤，如「现在就把红叶节加入行程吧。」
2. 价格锚点与列表价完全一致（客户退回原因 Top4）。
3. 权益只能来自说明或费用包含，写「送讲解器」这类即违规（Top5）。
4. 禁止绝对化用语（最便宜、最低价、最美、最划算、第一、唯一、顶级），禁止虚构稀缺（限时、仅剩、最后 N 张、名额有限）。「最晚入园 16:30」是事实、「最怕排队」是叙述，不算绝对化。
5. 不暴露画像字段原文，如「您价格敏感度高」「您是 V2 会员」。
6. 话术里的事实（季节、天气、人流等）同样只能来自输入：没有 `travel_date` 就不写「趁秋天」。
7. 不写同行人数（「带1名儿童」「1大1小出行」「独自一人」）：上游同行人数可能按票数推算、不准，写出来也是暴露画像；引用票名原文（如「1大1小亲子票」）不算（1.2.2）。

### 5.7 正误对照

| ❌ 错误 | ✅ 正确 |
| --- | --- |
| 第 ② 步只写「其余产品都不适合」 | 每个产品一行，带归因码和字段引用 |
| 画像写「用户价格敏感度低」，输入实际是「高」 | `evidence` 的 `value` 必须与输入一致，否则质检退回 |
| 第 ④ 步只写「综合评分 95.5」 | 写出 4 个维度的权重×系数和总分 |
| 「坡峰岭红叶节是北京最美的赏红叶地，名额有限，赶紧下单」 | 「红叶节直通车成人票40元一张，凭购票二维码和身份证扫码入园……现在就把红叶节加入行程吧。」 |
| 推荐了 2 个产品，「都可以看看」 | 有且仅有 1 个推荐品 |

## 6. 质检

命令：`python scripts/validate.py 标注文件.jsonl`（训练样本加 `--train`）。有 FAIL 时退出码为 1，可直接接进流水线。

| 层 | 检查内容 |
| --- | --- |
| 1 通用结构 | 符合 `annotation_sample.schema.json`：字段齐全、类型正确、没有多余字段 |
| 2 通用模板 | `template_id` 与 `protocol_version` 匹配任务；步骤个数、顺序、key、name 与模板一致；`require` 构件非空；`min_evidence`；items 结论在 `verdicts` 内、否定结论有合法归因码和字段引用；`items_cover` 逐项覆盖；**所有 `evidence` 回查输入、值必须一致**；`input` 符合模板 `input_schema`；`content` 符合任务 `answer_schema` |
| 3 任务规则（REC） | 库存 0、已购产品和触发票必须「不推」；同行已含的同园普通入园票必须「不推」（1.2.2）；同行人数存疑（儿童多于登记的年龄、票面多于画像）没在 `data_flags` 上报「数据矛盾」退回（1.2.2）；话术写同行人数退回（1.2.2）；第 4 步用平均票价打分时提醒（1.2.2）；（已购订单有票 ID 按票比，没有按产品比）；至少排除 2 个；第 ③ 步与第 ② 步一致；唯一推荐，与 `content.recommend` 一致，在库存内且库存 > 0；名称和价格锚点与列表一致；四维权重固定、每项 = 权重×系数、总分 = 求和 = `recommend.score`；**系数分档回查**（客群只能 1.0 / 0.6，痛点只能 1.0 / 0.5 / 0，库存、价格系数由输入按 5.4 算出后比对）；次优不能是被否决的产品，分差与「接近 / 正常」一致；话术禁用词、画像泄露、最后一句行动召唤、金额只能来自列表价或说明；`desc_truncated` 的产品没上报 `说明截断` 时提醒 |

脚本覆盖不到、需要人工复核的：痛点提炼是否合理、客群和痛点系数是否选对、话术中的权益和事实文字是否超出输入。

已验证：坡峰岭样例通过；10 类故意改坏的样本（引用值不符、引用字段不存在、漏遍历、步骤名错、总分错、多余字段、两个「推」、缺归因码、话术过短、次优是否决项）均被拦下；v1.2.1 补充的库存 / 价格系数错档、痛点系数不在分档、「最低价」、最后一句不是行动召唤也能拦下，「最晚入园」「最怕」不误报；没有票 ID 的产品示例（P101~P106）按 product_id 通过；未审核通过的样本不会被渲染。

## 7. 标注员操作流程

1. 用 `clean_input.py` 清洗原始数据得到 `input`，确认 `task_type` 和模板（`templates/task_templates.json`）。
2. 复制空白骨架（见附录 A），按模板逐步填写 `reasoning_content`：先填 `evidence` 和 `items`，再写 `conclusion`。
3. 填 `content`，把发现的数据问题写进 `meta.data_flags`，`review_status` 设为 `submitted`。
4. 运行 `validate.py`，FAIL 清零后提交审核。
5. 审核员抽检后改为 `approved` 或 `rejected`（填 `reject_reasons`）。
6. 数据侧批量运行 `render.py` 生成训练集。

## 8. 待客户确认

- [ ] REC 四维评分的系数分档（第 5.4 节为反推的暂定值）。
- [ ] REC 次优是否包含已否决产品：客户示例中 P103 已因客群不符被否决，仍以客群 0.6 计为次优（69 分）；本协议暂定不包含。
- [ ] REC「接近」的分差阈值，本协议暂定 10 分。
- [ ] 归因的完整规则编号表（示例中「重复消费」为 R4）。
- [ ] 预定阶段、没有已购订单的样本是否纳入 REC（客户场景是购基础票后的二次推荐）。
- [ ] 库存少于 3 个产品时「至少排除 2 个」怎么执行。
- [ ] 现有数据缺「费用包含」字段，权益目前只能取自说明。
- [ ] 携程票种 `stock_status` 的码值（目前只见过 1 和空）；状态未知按在售、库存系数 0.85 是暂定。
- [ ] PRI 第 ③④ 步的正式名称；CS、SEN 是否采用本协议建议的步骤；IMG、GE、NAR 的 draft 模板是否确认。

## 附录 A：空白骨架（REC）

```json
{
  "sample_id": "REC_000000",
  "task_type": "REC",
  "protocol_version": "REC/1.2",
  "input": {},
  "reasoning_content": {
    "cot_version": "1.0",
    "template_id": "REC-5step-v1",
    "steps": [
      {"no": 1, "key": "profile",    "name": "分析用户画像",           "evidence": [], "items": [], "calc": null, "conclusion": ""},
      {"no": 2, "key": "traverse",   "name": "遍历可用库存",           "evidence": [], "items": [], "calc": null, "conclusion": ""},
      {"no": 3, "key": "exclusion",  "name": "排除项归因",             "evidence": [], "items": [], "calc": null, "conclusion": ""},
      {"no": 4, "key": "score",      "name": "确定推荐项（四维评分）", "evidence": [], "items": [], "calc": null, "conclusion": ""},
      {"no": 5, "key": "pitch_plan", "name": "构思话术",               "evidence": [], "items": [], "calc": null, "conclusion": ""}
    ]
  },
  "content": {"decision": "推荐", "recommend": null, "runner_up": null, "pitch": ""},
  "meta": {"annotator_id": "", "reviewer_id": null, "review_status": "draft", "data_flags": []}
}
```

完整样例见 `examples/REC_annotation_sample.json`，渲染结果见 `examples/REC_train_sample.inline.jsonl` 与 `examples/REC_train_sample.field.jsonl`。

---

## 附录 B：工作台落地说明

以上为协议正文，与 skill 里的 `references/protocol.md` 相同。工作台的实现见 `workbench/services/labeling/cot.py`，规则、渲染结果都和 skill 附带脚本一致。

### B.1 文件对应

| 协议里的路径 | 工作台 |
| --- | --- |
| `templates/task_templates.json` | `docs/schema/cot/task_templates.json` |
| `schemas/annotation_sample.schema.json`、`train_sample.schema.json` | `docs/schema/cot/`（与 skill 相同） |
| `scripts/validate.py 文件` / `--train` | `python run.py cot check 文件` / `--train` |
| `scripts/render.py` | `python run.py cot render 文件 -o train.jsonl --mode inline\|field` |
| `scripts/clean_input.py raw.json --truncated 1137004` | `python run.py cot clean raw.json --truncated 1137004`（从 ai-label 标准 JSON 转换时自动清洗） |
| `scripts/new_sample.py` | `python run.py cot new REC --input input.json --id REC_000123 -o sample.json` |
| `examples/REC_annotation_sample.json` 等 | `docs/skill/cot-annotation-protocol/examples/`（1.2.1 改正后的样例）；协议原版样例原样存在 `docs/样例/cot/REC_000001_协议原例.*` |

### B.2 和工作台标准 JSON 的关系

- 工作台的源数据仍是 ai-label/2.0 标准 JSON（`docs/标注输出标准.md`）。REC 的标准 JSON 已经按本协议改：推理步骤带 `items`（逐项判定）和 `calc`（四维评分），`output` 就是协议的 `content`，`meta` 带 `review_status`、`data_flags`。
- `cot.from_standard(std)` 把 REC 标准 JSON 转成协议标注样本：步骤补 `key` / `name`，证据路径从下标换成筛选路径（`available_products[3]` → `available_products[ticket_id=1405830]`），输入按 5.1 清洗，缺失字段自动写进 `data_flags`。
- 标准 JSON 的质检（`standard.validate`）对 REC 直接跑本协议的三层质检；微调导出（`to_sft` think / split，`to_swift`）对 REC 直接用本协议的渲染。一份标注，字段说明、协议交付、微调样本三处一致。
- `docs/样例/build_standard_samples.py` 同时生成 `docs/样例/cot/REC_标注样本.json`、`REC_训练样本.inline.jsonl`、`REC_训练样本.field.jsonl`。
- 其余 6 类任务的模板在协议里还是 draft，而且协议没有媒体 / 感知层（IMG 图片、CS 图片和语音、GE 录音转写都要），所以继续用 ai-label/2.0。训练样本的渲染风格统一成协议的样子：`【① 步骤名】`、`依据：` 行、`<think>…</think><answer>…</answer>`。

### B.3 修订 1.2.1（已打包进 skill）

协议原版（v1.2）的脚本在对照工作台数据时有几处问题，已改进并同步回 skill：`docs/skill/cot-annotation-protocol/`（源码）、`docs/skill/cot-annotation-protocol.skill`（打包文件）。工作台 `cot.py` 与 skill 脚本的质检结果、渲染结果逐条一致，`tests/test_cot.py` 会比对，只改一边会测试失败。

| 项 | v1.2 | 1.2.1 | 原因 |
| --- | --- | --- | --- |
| 产品标识 | 只认 `ticket_id` | 先认 `ticket_id`，没有再认 `product_id`（模板 `item_id`） | 产品文档示例只有产品、没有票 |
| field 模式系统提示 | 和 inline 同一段，要求输出 `<think>` / `<answer>` | 模板 `system_prompt_field`，不提标签 | field 模式本身没有标签，提示和样本矛盾 |
| 话术禁用词 | 一刀切「最」「最后」「错过」 | 只拦绝对化 / 虚构稀缺搭配（最低价、最划算、最后 3 张、错过再等…），「最晚入园」「最怕」放行 | 前者是事实，后者是叙述 |
| 行动召唤 | 看最后一个逗号分句 | 看最后一句（句号分句） | 「…，点击下单吧。」前面的分句不该影响判断 |
| 四维系数 | 只核算乘法 | 库存、价格系数由输入算出按分档回查；客群只能 1.0 / 0.6，痛点只能 1.0 / 0.5 / 0 | 系数选错是主要错误来源 |
| 输入 | 不校验 | 模板加 `input_schema`，清洗后的 input 逐字段校验 | 保证 5.1 的清洗做到了 |
| 说明清洗 | 无脚本 | `clean_input.py` / `run.py cot clean`：只做格式（HTML 实体、空白、中文标点两侧空格、重复【标签】）；不补标点、不改字、不改编号 | 原文不能被「润色」 |
| 说明截断 | — | `desc_truncated` 的产品没上报「说明截断」时提醒 | 5.1 要求 |
| 样例 | 产品说明补过标点、编号「4、」改成「7、」；话术有「趁秋天」 | 说明还原为客户原文的格式清洗结果；话术去掉「趁秋天」 | 输入要和原始数据一致；话术事实只能来自输入 |

协议原版样例原样保存在 `docs/样例/cot/REC_000001_协议原例.*`，1.2.1 的脚本照样能通过它（「趁秋天」这类事实性问题脚本查不出，要靠人工复核）。

### B.4 对照原例发现的问题

1. **原例 input 被手改过**（1.2.1 样例已改正）：坡峰岭产品说明补了标点、编号「4、提供赛车服租赁」改成了「7、」。工作台从客户语料清洗，只做格式清洗，所以这两处与原例不同（其余字段逐一相同）。
2. **话术「趁秋天」没有依据**（1.2.1 样例已改正，并写进 5.6 第 6 条）：输入里没有季节信息（`travel_date` 为空），按 5.6「金额 / 事实只能来自输入」去掉了。
3. **工作台旧样例的痛点系数 0.7 不在分档内**，已改为 1.0，总分 95.5（与原例一致）。
4. **次优**：客户示例把已否决的 P103 算作次优（69 分），协议暂定不算。工作台按协议，产品示例那条写「无次优」，并在备注说明客户示例的口径。见 §8 待确认。

### B.5 仍待客户确认

§8 的各项都还没定。工作台的取值：系数分档按 5.4、「接近」阈值 10 分、次优不含否决项、没有已购订单的样本照常纳入（`purchased_products: []` 并上报字段缺失）。
