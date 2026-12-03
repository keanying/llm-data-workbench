# PRI 票务动态定价（pri_label）

读时空特征、预订数据和定价规则，按决策树给出调价建议（整数元），或在口径缺失时停标上报。结构化任务，没有媒体。样例：`examples/PRI.json`（产品文档示例：命中 T2，120 → 168；真实语料：当前价为 0、库存对不上 → 停标上报）。

## 输入

- **raw**：`pricing_task_id`；`product{ticket_id, ticket_name, scenic_id, scenic_name, province, city, is_indoor}`；`target_date, weekday`；`booking_data{today_count, last_day_count, total_stock_qty, last_stock_qty, last_3_day_count, last_7_day_count, yoy_last_3_day_count, last_7_day_refund_count, online_reserved_t7, online_reserved_t3}`；`current_day_booking_count`；`region_feature{is_holiday, holiday_name, business_season, cold_or_summer_vacation, tmp_info, min_tmp, max_tmp, actity_name}`；`pricing_rules{cur_price, max_guaranteed_price, min_guaranteed_price, premium_coef, discount_coef, max_change_ratio, min_interval_hours, last_adjust_time}`；可选 `snapshot_time`、`forecast{model_name, predict_time, p90_upper}`、`supply{max_capacity, competitor_avg_price, channel_prices}`。主键 `pricing_task_id`。
- 标「可选」的字段和 `pricing_rules` 里除 `cur_price`、`max_guaranteed_price` 外的字段，是产品文档示例里有、客户语料暂无的，英文名暂定。

## 五步

| 阶段 | 写什么 |
|---|---|
| 观察 | 读取外部时空特征：节假日、季节、寒暑假、天气、活动 |
| 提取 | 评估预订数据与预测客流：已售、库存水位；**一致性校验**：总库存 − 已售 = 剩余库存，偏差 ≤5% |
| 对照 | 决策树自上而下比对，命中即停，不叠加；写出每一支为什么命中 / 不命中 |
| 排除 | 套公式：先算价（向下取整）→ 再按保底 / 封顶夹紧 → 最后按幅度上限、最小间隔限幅；口径缺失时不自行补算 |
| 结论 | C1~C4 合规自检写数值，给出建议价或停标上报 |

## output

| 字段 | 取值 |
|---|---|
| `action` | 上调 / 下调 / 维持 / 停标上报；和建议价相对当前价的涨跌一致 |
| `rule_id` | 命中的决策树分支（如 T2）；停标为 null |
| `current_price` | = `raw.pricing_rules.cur_price` |
| `suggest_price` | 整数元，不给区间；在保底 ~ 封顶之间；停标为 null |
| `change_ratio` | (建议价 − 当前价) / 当前价，不超过 `max_change_ratio` |
| `confidence` | 0~1 |
| `calc[]` | 计算留痕，每步写数值（如「计算价 = floor(120 × 1.4) = 168」） |
| `checks[]` | `{id, rule, value, pass}`：D 开头为数据一致性，C1 ≤ 最高限价、C2 ≥ 保底价、C3 调幅 ≤ 上限、C4 距上次调价 ≥ 最小间隔；`value` 必须写数值，只写「已合规」不算 |
| `missing[]` | 停标上报时缺的口径 / 字段 |
| `reason` | 判定理由，引用具体数字 |

## 规则

定价规则以客户《AI 模型标注用例 v2.0》PRI 部分为准。推理里引用时 `ref` 用 `PRI-第一原则`、`PRI-决策树`、`PRI-决策树 T2`、`PRI-计算`、`PRI-输出`（见样例）。操作上：

- **口径先于规则**：当前价、限价、系数、幅度上限、调价间隔缺失或明显不对（如当前价为 0、气温上下限颠倒、一致性偏差 >5%），停标上报，列出缺的口径；不拿展示价、竞品价代替，不自己定系数。
- 决策树自上而下，命中即停。

## 待客户确认（交付时提醒）

- 决策树各分支的完整条件：本 skill 里只有 T2 写全了（库存水位 > 80% 且节假日 → 按溢价系数上调），其余分支的名称和阈值以客户文档为准。
- 步骤 ③④ 的正式名称；可选字段的英文名。

## 常见退回

- 建议价带小数或给了区间；超出保底 / 封顶；调幅超限。
- `action` 和涨跌方向不一致；`change_ratio` 算错。
- C1~C4 缺项，或只写「合规」没有数值。
- 数据对不上还继续算价，应停标上报。
