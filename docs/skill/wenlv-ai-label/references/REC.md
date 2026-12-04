# REC 票务组合推荐（rec_label）

购票后的二次推荐：读用户画像，逐个遍历可售产品，一票否决不合适的，四维评分选出**唯一**推荐品（或不推），写推荐话术。推理按客户确认的《文旅 CoT 数据标注协议 v1.2（修订 1.2.1）》（全文：`references/rec_protocol.md`），这是七个数据集里唯一已和客户逐项对齐的口径。样例：`examples/REC.json`（真实语料：3 个客群不符一票否决；产品文档示例：已购去重、售罄归因、95.5 分推 P102；产品示例改 1 个库存：全部否决 → 没有推荐）。

## 输入

- **raw**：`request_id, request_time, trigger_event, scenic{…}, user_profile{…}, available_products[{product_id, product_name, product_desc, ticket_id, ticket_name, ticket_price, ticket_stock, applicable_tourist_group_name}]`；可选 `purchased_orders[]`。主键 `request_id`。没有媒体。
- 产品用筛选路径引用：`available_products[ticket_id=1405830].applicable_tourist_group_name`；没有票 ID 的产品按 `product_id` 认。
- 输入只做格式清洗（HTML 实体、空白、重复标签），不改字词、不补标点；被截断的说明、缺失字段在 `meta.data_flags` 上报。

## 五步（stage 仍是 观察 → 提取 → 对照 → 排除 → 结论）

| 阶段 | 协议步骤 | 写什么 |
|---|---|---|
| 观察 | ① 分析用户画像 | 同行结构、痛点、价格敏感度，证据引用画像字段 |
| 提取 | ② 遍历可用库存 | `items`：**每个产品一项**，`{target_id, target_name, facts, verdict: 推 / 不推, reason_code, reason, evidence}` |
| 对照 | ③ 排除项归因 | 一票否决：重复消费、已含权益、客群不符、售罄、年龄不符，命中一条就不推；和第 ② 步一致 |
| 排除 | ④ 确定推荐项 | `calc`：四维评分 客群 40 + 痛点 30 + 库存 15 + 价格 15，每项 = 权重 × 系数，总分 = 求和；写次优和分差 |
| 结论 | ⑤ 构思话术 | 话术要点：价格锚点、权益来源、行动召唤 |

## 推荐规则（产品文档 REC 规则页）

| 规则 | 怎么落实 |
|---|---|
| 唯一推荐 | 每条样本有且仅有 1 个「推」，禁止「都可以」「建议都看看」 |
| 只能在列表内选 | 推荐品必须是 `available_products` 里库存 > 0 的产品；列表外的推荐作废 |
| 无推荐也是答案 | 全售罄或全不匹配 → `decision` = 没有推荐，`recommend`、`runner_up` 为 null，第 ④ 步不打分（不写 `calc`），话术不报价、引导买基础票或下次再来 |
| 不重复推荐 | 已购产品不再推（重复消费）；已购套票不再推含相同权益的（已含权益） |
| 一票否决 | 重复消费、已含权益、客群不符、售罄（库存 = 0）、年龄不符，占一条就不推 |
| 遍历留痕 | 每个产品一行结论（推 / 不推 + 一句归因），至少排除 2 个 |
| 归因到字段 | 客群不符 / 价格过高 / 已含权益 / 售罄 / 年龄不符，引用对应字段；「价格过高」不否决，只在价格维度扣分 |

## output（即协议的 content）

| 字段 | 取值 |
|---|---|
| `decision` | 推荐 / 没有推荐 |
| `recommend` | `{product_id, ticket_id, product_name, ticket_name, price_anchor, score}`，score = 第 ④ 步总分；没有推荐时为 null，话术引导买基础票或下次再来 |
| `runner_up` | 次优 `{ticket_id, score, gap}`（没有票 ID 写 product_id），与第 ④ 步 `compare` 一致；只在未被否决的产品里取（已定稿：否决项不能卖给这位游客，不参与比较）；没有为 null；分差 <10 记「接近」（暂定） |
| `pitch` | 话术 80~150 字：价格与列表价一致，权益只取产品说明，不用绝对化用语（「最晚入园」这类事实不算），不虚构稀缺，不暴露画像字段，最后一句是行动召唤 |

## 质检

`validate.py` 会把 REC 样本转成协议标注样本，跑协议三层质检（问题前缀 `REC`）：库存 0 和已购必须「不推」并带归因码、逐项覆盖每个产品、唯一推荐、价格锚点与列表一致、系数按分档回查、总分 = 求和 = recommend.score、次优不能是否决项、话术规则；没有推荐时第 2 步不能有「推」、`recommend` / `runner_up` 为 null、话术要引导买基础票或下次再来（含「基础票 / 门票 / 下次 / 再来 / 改天 / 下回」之一）。协议格式的文件用 `scripts/rec_protocol.py`：

```bash
python scripts/rec_protocol.py from-standard REC样本.json -o 协议标注样本.json
python scripts/rec_protocol.py check 协议标注样本.json
```

## 待客户确认（交付时提醒）

见 `rec_protocol.md` 第 8 节：四维系数分档（目前为反推的暂定值）、「接近」的分差阈值、完整归因规则编号表、没有已购订单的样本是否纳入、库存少于 3 个时「至少排除 2 个」怎么执行、缺「费用包含」字段。

## 常见退回

- 漏遍历产品，或否决项没有 `reason_code`。
- 推了 2 个，或推荐品不在第 ② 步的「推」里。
- 系数不在分档里，或总分 ≠ 各项之和。
- 话术用了「最划算」「仅剩」「限时」，或价格和列表价不一致，或最后一句不是行动召唤。
- 全部否决了还硬凑一个推荐；或没有推荐时话术还在报价、没有引导买基础票或下次再来。
