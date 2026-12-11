# REC 票务组合推荐：上游取数改动说明（给数仓）

> 对象：`ads_hqd_ord_traveler_booking_json_di`（final_json）、`dws_hqd_ord_traveler_booking_fin_wide_di`、`dws_hqd_usr_visitor_profile_wide_df`、`dim_hqd_ticket_info_f`。
> 依据：客户《文旅标注核心任务与 AI 模型标注用例 v2.0》第 24~27 页（REC）；标注协议 `docs/CoT标注协议v1.2.md`（修订 1.2.2）；2026-11-15 长沙世界之窗 10 条样本的重标结果。
> 字段名沿用现有 DDL 的写法（数量用 `_qty`）；新增字段都要带注释，状态类字段注释写全每个取值；分区字段仍叫 `travel_date`，注释写清实际含义。

## 1. 为什么要改

客户对 REC 的定义是「**用户购基础票后，基于剩余库存推荐关联产品，促成二次消费**」，原始数据是「用户画像 + 已购订单 + 实时库存快照」。客户示例：订单已支付、游玩日期在下单之后（还没去），库存是成人大门票、亲子研学套票、全景联票、长者票、夜场灯光秀、讲解器租赁这类**关联产品**，最后推了「含门票 + 儿童讲解 + 手工」的亲子研学套票。

现在的取数和这个场景对不上：

| 现状 | 结果 |
|---|---|
| 事件取自核销流水，`trigger_event` 固定「核销」，游客已经入园 | 再推同一个园的入园票没有意义，只能推附加项目 |
| `available_products` 每个产品只展示销量最高的一张票 | 长沙世界之窗 6 个产品全是同一张入园票的不同渠道版本（美团 / 抖音 / 同程 / 携程 / 小程序），套票、夜场这类票种被藏掉 |
| 只给 `trigger_product`（订单里 idx 最小那位的一张票），没有已购订单明细 | 不知道订单里其他人买了什么、买了几张 |
| 同行人数按实名游客行汇总 | 一张「1大1小」票带进来的孩子没有实名行时，人数偏少、儿童没有年龄 |
| 画像按全部订单算，含未支付 | 平均票价、价格敏感度、会员等级、偏好标签都偏 |

10 条样本按客户规则重标：9 条亲子家庭全部「没有推荐」（候选都是已含权益的同园入园票），只有 1 条独自出行的推了单人夜场。数据不改，REC 的训练样本会几乎全是「没有推荐」。

## 2. 改动总览

| 优先级 | 改动 | 涉及的表 |
|---|---|---|
| P0 | 2.1 事件改为「已支付、还没游玩」的订单 | ads json、宽表 |
| P0 | 2.2 补已购订单明细 `purchased_products` | ads json |
| P0 | 2.3 可售产品给全：全部在售产品 × 全部票种，含附加项目 | ads json、`dim_hqd_ticket_info_f` |
| P0 | 2.4 画像只算有效订单 | 画像表 |
| P1 | 2.5 票面人数 + 同行人数修正 | `dim_hqd_ticket_info_f`、宽表 |
| P1 | 2.6 库存改成游玩日的剩余库存 | `dim_hqd_ticket_info_f` |
| P2 | 2.7 去重与核对 | ads json |

### 2.1 事件改为「已支付、还没游玩」（P0）

- **来源**：订单表里**已支付**、**游玩日期 ≥ 支付日期**的订单，一笔订单一条；不再用核销流水。核销事件如果还要，单独标 `trigger_event = 核销`，不要混在一起。
- `trigger_event`：`已购`（已支付未游玩）。注释写全取值：`已购` = 已支付、游玩日期未到；`核销` = 已入园（保留时）。
- `request_time`：支付时间（`yyyy-MM-dd HH:mm:ss`，至少到天）。
- json 新增 `travel_date`：订单的游玩日期（`yyyy-MM-dd`）。话术里「这周末」「趁秋天」这类说法只能根据它来写。
- `request_id`：`MD5(order_id + trigger_event + 事件日期)`，同一笔订单同一事件只出一条。
- 分区 `travel_date`：按规范仍叫这个名字，注释写「事件日期（支付日期）yyyyMMdd」。

### 2.2 补已购订单明细 `purchased_products`（P0）

json 新增数组 `purchased_products`：本次订单的**全部**门票（不只 idx 最小那位），每个票种一行。只放已支付、没有全额退款的。

| json 字段 | 类型 | 含义 |
|---|---|---|
| `order_id` | string | 订单号 |
| `product_id` | int | 产品 ID |
| `ticket_id` | int | 门票 ID |
| `product_name` | string | 产品名称 |
| `ticket_name` | string | 门票名称 |
| `ticket_qty` | int | 张数 |
| `paid_amount` | decimal | 该票种实付金额合计（元） |
| `visit_date` | string | 游玩日期 `yyyy-MM-dd` |
| `order_status` | string | 订单状态，只会是「已支付」（注释写明其余状态不进） |

`trigger_product` 保留，取订单里实付金额最高的票种（或主游客的票），并保证它也出现在 `purchased_products` 里。

### 2.3 可售产品给全（P0）

- `available_products` = 景区（`sup_id` 下同一景区）**全部在售产品的全部票种**，一张票一行；不要只取 `is_best_ticket = 1`。
- 必须包含附加项目和升级票：夜场、演出、讲解 / 讲解器、餐饮、索道、观光车、游船、套票、联票、通票等。只有入园票的景区，REC 基本只能输出「没有推荐」。
- 下架、过期、游玩日不可用的票不进。
- 票太多时按销量取前 N（建议 N = 20，可配置），但**每个产品至少保留 1 张**，附加项目优先保留。
- 建议新增 `fee_include`（费用包含，如「门票+儿童讲解+手工材料」）。客户规则：话术里的权益只能来自说明或费用包含，没有这个字段，套票含什么只能从说明里找。

### 2.4 画像只算有效订单（P0）

`dws_hqd_usr_visitor_profile_wide_df` 的所有统计只用有效订单：

```sql
-- 有效订单（字段名、枚举按源表替换）
WHERE o.pay_status = 1                                   -- 已支付
  AND o.order_status NOT IN (<已取消>, <已关闭>)
  AND COALESCE(o.refund_amount, 0) < o.pay_amount        -- 没有全额退款
```

| 字段 | 改法 |
|---|---|
| `avg_ticket_price` | 实付金额合计 ÷ 张数，只算有效订单（注释已写「实付」，口径要和注释一致） |
| `ticket_cnt`、`order_cnt`、`nonzero_order_cnt` | 只算有效订单 |
| `total_pay_amount` | 改用实付金额，不用 `original_order_amount`（原价）；注释同步改 |
| `member_level` | 门槛用上面的实付金额和有效订单数 |
| `price_sensitivity`、`avg_discount_rate` | 只用有效订单的折扣率 |
| `prefer_order_channel`、`prefer_scenic_type_top3`、`interest_tags_top3` | 只用有效订单；偏好类建议只用已核销（真去过）的订单 |

修好之前，标注端的处理：`avg_ticket_price` 不参与评分，价格维度只看 `price_sensitivity`。

### 2.5 票面人数 + 同行人数修正（P1）

**`dim_hqd_ticket_info_f` 新增**（按票名解析，可人工覆盖）：

| 字段 | 类型 | 注释 |
|---|---|---|
| `ticket_adult_qty` | INT | 每张票可入园成人数 |
| `ticket_child_qty` | INT | 每张票可入园儿童数 |
| `ticket_elder_qty` | INT | 每张票可入园长者数 |
| `ticket_person_qty` | INT | 每张票可入园总人数；未知为 NULL |
| `person_qty_source` | STRING | 人数来源：票名解析 = 按票名规则算出；人工配置 = 运营手工维护；默认 = 没有命中规则，按 1 个成人；未知 = 家庭票 / 亲子票等没写人数 |

票名解析规则（和标注端一致）：

| 票名 | 每张票人数 |
|---|---|
| 含「N大M小」 | N 个成人、M 个儿童 |
| 双人 / 情侣 / 两人 | 2 个成人 |
| 家庭 / 亲子 / 多人，没写数字 | 未知（NULL，来源记「未知」） |
| 儿童 / 小童 / 学龄前 | 1 个儿童 |
| 老人 / 长者 / 敬老 | 1 个长者 |
| 其余（成人、全价、学生、单人……） | 1 个成人（来源记「默认」） |

**宽表同行人数**（按 order_id）：

- 实名人数：去重后的实名游客，按年龄分成人 / 儿童 / 长者（现有口径）。
- 票面人数：Σ（每张票可入园人数 × 张数），按成人 / 儿童 / 长者分别加。
- `companion_*_qty` 取两者中较大的；`companion_desc`、出游客群 D1~D9 用修正后的人数重新算。
- `companion_child_age_list` 只列有实名年龄的，长度可以小于儿童数。
- 新增 `companion_source`（STRING）：实名 = 人数全部来自实名游客；票面 = 全部来自票面；混合 = 实名不够、用票面补了；未知 = 有票面人数未知的票。
- `data_consistent`：票面人数未知、或用票面补了人数又缺年龄的，置 0。

### 2.6 库存改成游玩日的剩余库存（P1）

`ticket_stock_qty` 现在是「近一年单日最高核销张数向上取整到整百」，不是库存。客户要的是**实时库存快照**，标注规则里库存 = 0 要一票否决（售罄），库存还占 15 分。

- 有库存系统的：取游玩日当天的剩余可售数量，0 就是 0。
- 没有的：保留现有口径，但字段注释写清是估算值，并在 json 里加 `stock_source`（实时 = 库存系统剩余量；估算 = 近一年单日最高核销张数取整）。

### 2.7 去重与核对（P2）

样本里有同一游客、同一天、同一张票的两个 `request_id`（a223be15…、b8f0f2d6…）。请核对：

- 如果是同一笔订单出了两条：按 2.1 的 `request_id` 规则去重。
- 如果是两笔订单：可以保留，但两笔的同行人数要分别统计，不要把一个人的画像重复算两次。

## 3. final_json 结构（改完后）

```json
{
  "request_id": "…",
  "request_time": "2026-11-26 10:21:00",
  "trigger_event": "已购",
  "travel_date": "2026-12-05",
  "scenic": {"scenic_id": "…", "scenic_name": "…", "scenic_province": "…", "scenic_city": "…"},
  "trigger_product": {"product_id": 299226, "ticket_id": 5558761},
  "purchased_products": [{"order_id": "…", "product_id": 299226, "ticket_id": 5558761, "product_name": "…", "ticket_name": "…",
                          "ticket_qty": 1, "paid_amount": 200.0, "visit_date": "2026-12-05", "order_status": "已支付"}],
  "user_profile": {"…": "现有字段不变，数值按 2.4 / 2.5 修正"},
  "available_products": [{"product_id": 0, "product_name": "…", "product_desc": "…", "fee_include": "…", "ticket_id": 0, "ticket_name": "…",
                          "ticket_price": 0.0, "ticket_stock": 0, "applicable_tourist_group_name": "…", "scenic_type": [], "interest_tags": []}]
}
```

新增的 `travel_date`、`purchased_products`、`fee_include`、`stock_source`，标注端的 Schema 会同步加上；现有字段名不变。

## 4. 验收

改完给一批（建议每个景区 20 条以上）样本，标注端用 skill 跑：

- 结构：raw 能过 Schema，`purchased_products` 非空，`travel_date` 不早于 `request_time`。
- 候选：每条至少有 1 个非入园票（附加项目或升级票）的占比；只有入园票的景区单独列出来。
- 人数：`companion_child_qty` 大于儿童年龄个数的占比、`companion_source` 分布。
- 结果：「没有推荐」的占比（目标在 30% 以下，具体和客户定）。
