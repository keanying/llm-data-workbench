# REC 票务组合推荐（rec_label）

购票后的二次推荐：读用户画像，逐个遍历可售产品，一票否决不合适的，四维评分选出**唯一**推荐品（或不推），写推荐话术。推理按客户确认的《文旅 CoT 数据标注协议 v1.2（修订 1.2.1）》（全文：`references/rec_protocol.md`），这是七个数据集里唯一已和客户逐项对齐的口径。样例：`examples/REC.json`（真实语料：3 个客群不符一票否决；产品文档示例：已购去重、售罄归因、95.5 分推 P102；产品示例改 1 个库存：全部否决 → 没有推荐）。

## 输入

- **raw**：`request_id, request_time, trigger_event, scenic{…}, user_profile{…}, available_products[{product_id, product_name, product_desc, ticket_id, ticket_name, ticket_price, ticket_stock, applicable_tourist_group_name}]`；可选 `trigger_product{product_id, ticket_id}`、`user_profile.avg_ticket_price`、`available_products[].scenic_type / interest_tags`（上游 final_json 原样）、`purchased_orders[]`。主键 `request_id`。没有媒体。
- 产品用筛选路径引用：`available_products[ticket_id=1405830].applicable_tourist_group_name`；没有票 ID 的产品按 `product_id` 认。
- 输入只做格式清洗（HTML 实体、空白、重复标签），不改字词、不补标点；被截断的说明、缺失字段在 `meta.data_flags` 上报。

## 携程票种（knowledge.scenic_tickets，2026-12 接入）

REC 是基于历史（raw：原始流水里的请求、画像、已购）推荐新票。**raw 原样不改**；本景区携程在售的票种当作可推荐的新票，放在样本顶层的 `knowledge.scenic_tickets`。拿到票种表导出（`ods_prd_scenic_tickets_d_f` 的 CSV / JSON）后：

```bash
python scripts/new_sample.py REC --raw 推荐请求.jsonl --tickets 票种.csv -o REC_待标.jsonl
```

- 只按 `scenic.scenic_id` 找，放到 `knowledge.scenic_tickets`；票种表里没有这个 ID 的不放（名字相近也可能不是同一个景区）。
- 第 ② 步要把 `available_products` 和 `scenic_tickets` **全部**逐项写结论；引用票种的证据 `type` 写 `knowledge`，`ref` 写 `scenic_tickets[ticket_id=88119870].people_type`（不带 knowledge 前缀）。
- 推荐携程票种：`recommend.product_id` = 票种 `product_id`，`product_name` = `ticket_group_name`（没有取景区名），`ticket_id`（字符串）/ `ticket_name` 原样，`price_anchor` = `ticket_price_num`。权益只取 `ticket_desc`、`included_elements`。
- 票面人数按 `people_type` + 票名（「亲子票1大1小」= 1 成人 1 儿童，「老人票」= 1 长者）。已含权益同上：同行已有的那类人的门票、精选票是已含；体验、联票、年卡、套票、夜游、讲解、交通、VIP 照常打分。**例外**：写明「16:00后入园」的夜场票（如「冰雪季夜场票(16:00后入园)」）只是晚入园的门票，全天入园票的订单已含，按已含权益排除；没写入园时间的夜场（活动场次）照常打分。
- 库存：`stock_status` 为 1 在售（系数 1.0），为空按在售（系数 0.85），其他值按售罄否决。
- 没有推荐时话术可以引导买某张票（如「下次带老人来，老人票 100 元」），金额必须是候选里的票价或说明里的金额。

## 核销 / 已购后的推荐（协议修订 1.2.2，按客户真实语料补）

客户语料的 `trigger_event` 多是「核销」（游客已经入园），`trigger_product` 是本次核销的票，`available_products` 是同一供应商的全部产品（每个产品只展示一张票：触发产品展示游客买的那张，其余展示销量最高的）。所以：

| 规则 | 怎么做 |
|---|---|
| 触发票 = 已购 | `trigger_product` 对应的产品按「重复消费」不推，证据引用 `trigger_product.ticket_id`。`trigger_event` 为取消、过期时不算已购 |
| 已含权益 | 同行里有的那类人（成人 / 儿童 / 长者），**同园的普通入园票**一律按「已含权益」不推：核销了「1大1小」亲子票，再推儿童票、成人票、全价票都是已含权益；独自出行核销了学生票，再推成人票、全价票也是。**不按触发票的票面人数比**：同行按整笔订单统计，触发票只是订单里 idx 最小那位的票，订单里其他人的票 raw 里看不到。照常打分的：夜场、演出、讲解、餐饮、索道、观光车等**附加项目**；套票、联票、通票和费用包含里有附加项目的**升级票**（客户 PPT 示例：已买成人大门票，仍推含门票 + 儿童讲解 + 手工的亲子研学套票）。只买了夜场、游船这类附加项目的，白天入园票不算已含，但名称里含同一个附加项目的产品（已核销「游船票」，再推「游船票+景区交通」）算已含权益（PPT「已购产品不再推」），套票、联票照常打分。**例外**：含本景区门票的多景区联票（「长沙海底世界门票+长沙世界之窗门票」），已购本景区入园票后联票里本景区这一半重复，按「已含权益」排除（程序预填）；同园的全景联票 / 通票、「门票+讲解+手工」套票不算 |
| 票面人数 | 按票名算：「N大M小」按数字；双人 / 情侣 2 个成人；家庭 / 亲子 / 多人没写数字的算未知；儿童票（含大童、中童、小童、童票）1 个儿童；老人票 1 个长者；其余（成人、全价、学生、单人）1 个成人 |
| 同行人数存疑 | 上游按实名游客汇总，一张多人票带进来的人可能没登记（人数偏少、儿童没有年龄）。同行结构取画像和票面的较大值，推理里写「至少」；**儿童人数多于登记的年龄个数，或票面人数多于画像**时，`meta.data_flags` 上报 `{"code": "数据矛盾", "target_id": null, "note": "同行人数存疑：……"}`（`new_sample.py` 骨架会自动填好），这时「年龄不符」没法核对，不要编年龄 |
| 画像字段 | `avg_ticket_price`、`price_sensitivity`、`member_level`、`prefer_*` 目前混入了未支付订单（待数仓修正）：价格维度只按 `price_sensitivity` 分档，`avg_ticket_price` 不参与评分，推理里不要当成「游客实付」的事实 |
| 话术 | 不写同行人数（「带1名儿童」「1大1小出行」「独自一人」），引用票名原文不算；全部是已含权益时就是「没有推荐」：话术说清已买的票够这次游玩，引导下次再来时提前预订 |
| 重复请求 | 同一游客、同一天、同一张核销票出现两个 `request_id` 的，两条都在 `data_flags` 上报「其他：疑似重复请求」 |

`new_sample.py` 生成 REC 骨架时，第 ② 步按候选逐项生成，**程序能定的一票否决直接写好**（触发票「重复消费」、已含权益、售罄、只给同行里没有的那类人用的入园票「客群不符」），只留要判断的项给你写，预填项不要改；写完用 `validate.py --fix --write` 让程序按规则定库存 / 价格 / 泛化客群系数，重算每维得分、总分、分差和次优，把 calc 改回协议结构、第 ③ 步补列漏掉的不推项、修正 quote 格式（判断和话术不动），再看剩下的问题。`validate.py` 对这几条都会拦（漏排除已含权益、同行人数存疑没上报、话术写同行人数）。

**整批流程**（输入：原始流水 `raw.jsonl` 一行一条 + 携程票种表 `ods_prd_scenic_tickets_d_f` 导出的 CSV，UTF-8 / GBK 都行；不依赖工作台）：

```bash
python scripts/new_sample.py REC --raw raw.jsonl --tickets 票种.csv -o 待标.jsonl     # 骨架 + 预填，打印每条已判 / 待判
python scripts/validate.py 已标.jsonl --fix --write 已标_修正.jsonl                    # 程序修算术和格式，再质检
python scripts/render.py 已标_修正.jsonl -o 训练.jsonl                                 # 只导出通过的
```

用模型批量标时第一、二步合成一条（Key 只放环境变量；方舟的深度思考模型加 `--extra '{"thinking": {"type": "disabled"}}'`，否则很慢）：

```bash
LLM_API_KEY=… python scripts/label_rec.py --raw raw.jsonl --tickets 票种.csv -o 已标.jsonl --base-url https://ark.cn-beijing.volces.com/api/v3 --model <模型或接入点 ID>
```

脚本只把每条第 ② 步的待判项、其余步骤和 output 交给模型，程序并回预填项、按 `--fix` 修算术和格式再质检，没过把问题交回重写（默认最多 4 版，8 路并发）；只剩字数超长时让模型只压缩那一段。中断后重跑同一命令接着标，加 `--redo-failed` 把没通过的重标，`--only` 只标指定样本。没通过的 `quality.needs_review = true`，问题在 `quality.flags`。

景区 ID 在票种表里找不到的请求不挂票种（只按 ID 匹配，不按名称猜），只在原始可售列表里推。用模型批量标时这几条最容易错：
- 第 ④ 步 `calc` 结构固定：`{"target_id", "terms": [{"name": "客群", "weight": 40, "coef", "value", "basis"}, 痛点 / 库存 / 价格], "result", "compare": {"runner_up_id", "runner_up_score", "gap", "status"}}`，别换字段名（`--fix` 能改回常见别名，但别依赖它）。
- `summary` 120~180 字：游客与已购一句、否决概况一句（不逐个列编号）、推荐理由和总分一句、次优与分差一句。
- 痛点系数和话术只认票种说明原文（`ticket_desc` / `suitable_people_desc` / 标签）：说明没写「坐着玩」「省力」就不能这么写，也不能据此把痛点系数打满（实测出现过，脚本查不出，审核要看）。
- 客群系数：票的适用人群是「不限人群 / 可选人群 / 全客群」这类泛化客群时只能 0.6（`validate.py` 会拦）；只适用成人的票推给带孩子的家庭也不算「完全一致」。
- 核心痛点是第 ① 步从画像提炼的游玩困扰，「想再加一个项目」是推荐本身，不算命中核心痛点，不能据此把痛点系数打满。
- 推荐时话术只写这一张票，不顺带推别的票；时间信息要对应这张票（夜场票不要照抄景区白天的开放时间）。

> 客户 PPT（第 24~27 页）的场景是「购基础票后、游玩前」加购关联产品（示例订单已支付、游玩日期在下单之后），库存是套票、联票、夜场、讲解器这类关联产品。上游现在用核销事件、库存只有同园入园票的各渠道版本，按上面的规则大多是「没有推荐」，这是数据问题，不要硬凑推荐；上游改动见 `docs/REC上游取数改动说明.md`（工作台仓库）。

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
| `runner_up` | 次优 `{ticket_id, score, gap}`（没有票 ID 写 product_id），与第 ④ 步 `compare` 一致；只在未被否决的产品里取（已定稿：否决项不能卖给这位游客，不参与比较）；没有为 null；分差 <10 记「接近」（暂定），接近时没有固定的优先规则，看情况推荐，样本会标「需复核」交人工确认；同分（分差 0）也一样：看游客情况选一个推，另一个写成次优，不用纠结 |
| `pitch` | 话术 80~150 字：价格与列表价一致，权益只取产品说明，不用绝对化用语（「最晚入园」这类事实不算），不虚构稀缺，不暴露画像字段，最后一句是行动召唤 |

## 质检

`validate.py` 会把 REC 样本转成协议标注样本，跑协议三层质检（问题前缀 `REC`）：库存 0 和已购必须「不推」并带归因码、逐项覆盖每个产品、唯一推荐、价格锚点与列表一致、系数按分档回查、总分 = 求和 = recommend.score、次优不能是否决项、话术规则；没有推荐时第 2 步不能有「推」、`recommend` / `runner_up` 为 null、话术要引导买基础票或下次再来（含「基础票 / 门票 / 下次 / 再来 / 改天 / 下回」之一）。协议格式的文件用 `scripts/rec_protocol.py`：

```bash
python scripts/rec_protocol.py from-standard REC样本.json -o 协议标注样本.json
python scripts/rec_protocol.py check 协议标注样本.json
```

## 待客户确认（交付时提醒）

见 `rec_protocol.md` 第 8 节：四维系数分档（目前为反推的暂定值）、「接近」的分差阈值、完整归因规则编号表、没有已购订单的样本是否纳入、库存少于 3 个时「至少排除 2 个」怎么执行、缺「费用包含」字段、携程票种 `stock_status` 码值。

## 常见退回

- 漏遍历产品，或否决项没有 `reason_code`。
- 推了 2 个，或推荐品不在第 ② 步的「推」里。
- 系数不在分档里，或总分 ≠ 各项之和。
- 话术用了「最划算」「仅剩」「限时」，或价格和列表价不一致，或最后一句不是行动召唤。
- 全部否决了还硬凑一个推荐；或没有推荐时话术还在报价、没有引导买基础票或下次再来。
- 核销后又推同园的儿童票 / 成人票 / 全价票（已含权益）；触发票没按重复消费排除。
- 儿童没登记年龄还写成确定人数、话术写「带1名儿童出行」；用 `avg_ticket_price` 算价格系数；评分权重写成客群 50 / 痛点 35 / 价格 15（权重固定 40 / 30 / 15 / 15）。
