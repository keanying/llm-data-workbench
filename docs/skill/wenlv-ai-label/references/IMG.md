# IMG 景点图像识别（img_label）

一张游客点评图 + 3 个候选景区（A / B / C），判断图中是哪个景区，写出看图依据。依据《标注规则 T1》。样例：`examples/IMG.json`（2 条：一条正常、一条局部特写 + 逆光）。

## 输入

- **raw**：图片交付表 `ods_prd_poi_image_di` 的一行：`record_id, poi_id, poi_name, scenic_id, scenic_name, image_url, lon, lat, province, city, district, total_count, review_id, image_id, width, height, collect_time, data_source, is_modified`。主键 `record_id`。
- **raw_hidden**：`record_id, poi_id, poi_name, scenic_id, scenic_name, lon, lat, province, city, district, total_count, review_id`——这些字段会泄漏答案（图片来源景区），**感知和推理里不能出现、不能引用**。
- **prelabel**：`{"candidates": [{no: A/B/C, scenic_id, name, region, main_type, sub_type, core, desc}]}`，和平台给标注员 / 模型看的候选资料一致，顺序打乱。
- **media**：`img1`，`url_path: image_url`；有宽高时带 `width / height`（`--bbox abs` 导出要用）。

## 当前口径：引导标注（img_label_v3）

图片来源景区是已核实的答案（就是 raw_hidden 里的 `scenic_name`，在 3 个候选中）。标注员要**选中来源景区、逐个排除另外 2 个**，写出看图得出这个答案的依据——写法要像自己看图判断出来的，不写「已知答案」「来源景区」「正确答案」这类话。

## 感知

- 至少 2 条**带 bbox 的可验证视觉特征**，aspect 取：主体形态、层数、顶部造型、颜色、材质结构、参照物、倒影、文字标识。环境光线、人流、画面质量是整图属性，写 `{"whole": true}`，不算可验证特征。
- 只写图里真有的，不为凑答案编特征；不写景区名（匾额、招牌上读出的字除外，aspect 用「文字标识」）。

## 五步

| 阶段 | title 参考 | 写什么 |
|---|---|---|
| 观察 | 主体形态与环境光线 | 拍的是什么、什么角度、光线与遮挡；局部特写要说明 |
| 提取 | 可验证视觉特征 | 逐条点名特征（层数、颜色、顶部造型、参照物、文字…），引用带 bbox 的感知 |
| 对照 | 逐个对照 3 个候选 | A、B、C 各写一句：候选类型 / 核心景点与图中特征是否相符；证据引用 `prelabel` |
| 排除 | 排除干扰项、检查边界 | **两个干扰项都要点名**，各给一条图中依据（T1-推理描述(4)）；写边界情况 |
| 结论 | 标注结果 | 写出所选景区名称和候选编号，置信度说明 |

## output

| 字段 | 取值 |
|---|---|
| `result_type` | `match` 选中；`invalid` 图片无效（纯色、文字截图、失效）。`unsure`（无法判断）/ `mismatch`（错配）是盲标口径，引导标注下不用 |
| `result` | 选中的景区名称；无效写「无效」 |
| `candidate_no` | A / B / C；无效为 null |
| `candidates[3]` | `{no, decision: 选中 / 排除 / 无法区分 / 不符, reason（≥8 字，拿图中特征说话）}` |
| `boundary` | 无 / 局部特写或遮挡 / 同框多主体 / 夜景雾天逆光 / 主体与候选不符 / 纯色或文字截图 |

## 规则

条款以客户《标注规则 T1》原文为准。推理里引用规则时 `ref` 写条款编号（如 `T1-推理描述(4)`），`quote` 写要点。操作上要做到：

- 至少 2 条带 bbox 的可验证视觉特征；只写图里真有的。
- 推理不用图外知识：候选资料里的年代、高度、面积、称号、等级不写进推理；排除理由拿图中特征对比候选应有的外观。
- 两个干扰项都点名排除，各给一条具体理由。
- 画面条件差（局部特写、同框多主体、夜景雾天逆光）照样选来源景区，如实写进推理和 `boundary`，置信度相应降低。

## 常见退回

- MM7：选中结果带 bbox 的可验证特征不足 2 条（例如只写了「环境光线」「画面质量」）。
- MM7：推理引用了 `scenic_name`、`city` 等 raw_hidden 字段。
- MM6：感知里写了候选名（「天坛公园的祈年殿」）。
- 只排除了一个干扰项，或排除理由是「不像」。
- 推理里出现候选资料的年代、面积、等级。
