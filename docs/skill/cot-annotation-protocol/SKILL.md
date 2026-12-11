---
name: cot-annotation-protocol
description: REC 票务组合推荐按《文旅 CoT 标注协议 v1.2（修订 1.2.2）》的协议格式（标注样本 reasoning_content + content / 训练样本 inline、field）标注、质检、清洗输入、渲染训练集，或修订协议本身。七个数据集的 ai-label/2.0 标准 JSON 标注用 wenlv-ai-label skill。
---

# 文旅 CoT 数据标注协议（v1.2，修订 1.2.2）

这个 skill 用来生产「结构化思维链」微调数据。核心是两个数据模型，以及它们之间的单向渲染：

- **标注样本（Annotation Sample）**：人工维护。思维链以结构化 JSON 存放在 `reasoning_content`，答案存放在 `content`。Schema 见 `schemas/annotation_sample.schema.json`。
- **训练样本（Train Sample）**：只能由 `scripts/render.py` 从审核通过的标注样本生成，不手写。Schema 见 `schemas/train_sample.schema.json`。

> 适用范围：协议格式的 REC 数据（客户确认的口径）。七个数据集（IMG / CS / GE / SEN / NAR / REC / PRI）统一的 ai-label/2.0 标准 JSON（感知 + 五步推理 + 结果）用 **wenlv-ai-label** skill，它对 REC 自动跑本协议的三层质检，也能把标准 JSON 转成本协议格式。本协议里其余 6 类的模板仍是 draft，不用于开标。

完整规则见 `references/protocol.md`。动手前先读该文件的第 2 节（通用思维链模型）和对应任务的细则。

## 目录

| 路径 | 内容 |
| --- | --- |
| `references/protocol.md` | 标注协议全文：数据模型、渲染规则、任务模板、REC 细则、质检、待确认项 |
| `schemas/annotation_sample.schema.json` | 模型一：标注样本 |
| `schemas/train_sample.schema.json` | 模型二：训练样本（inline / field 两种模式） |
| `templates/task_templates.json` | 7 类任务的步骤模板、归因码、答案 schema、system prompt |
| `scripts/clean_input.py` | REC 原始请求 → 清洗后的 input（只做格式清洗） |
| `scripts/new_sample.py` | 按模板生成空白骨架 |
| `scripts/validate.py` | 三层质检；有 FAIL 时退出码为 1 |
| `scripts/render.py` | 标注样本 → 训练样本 |
| `examples/` | REC 完整样例（标注样本 + 两种训练样本） |

脚本依赖 `jsonschema`（`pip install jsonschema`），需要在 `scripts/` 目录下运行，或把它加进 `PYTHONPATH`。

## 工作流程

1. **确定任务与模板**：在 `templates/task_templates.json` 中找到 `task_type`。`status` 为 `draft` 的模板还没有经客户确认，要告诉用户：这类数据只适合试标，不要大批量开标。
2. **清洗输入**：REC 用 `python scripts/clean_input.py raw.json --truncated <被截断的产品编号> > input.json`。只做格式清洗（HTML 实体、空白、重复标签），不改字词、不补标点、不改编号；被截断的描述标 `desc_truncated: true`；缺失的字段填 `null` 或 `[]`，并在 `meta.data_flags` 上报。不要编造缺失数据。
3. **生成骨架**：`python scripts/new_sample.py REC --id REC_000123 --input input.json > sample.json`。
4. **逐步填写 `reasoning_content`**：步骤的个数、顺序、key、name 必须与模板一致。每步按需使用四个构件：
   - `evidence`：引用输入字段，写成 `{ref, value}`。`value` 必须与输入中的值完全一致，质检会回查。
   - `items`：逐个候选给出结论。否定结论必须带 `reason_code`；模板要求时，还要带字段引用。
   - `calc`：评分、计算、合规自检。权重×系数 = 分项值，分项求和 = 总分。
   - `conclusion`：每步都必填。
5. **填写 `content`**：按任务的 `answer_schema` 填写，并与思维链保持一致。例如 REC 的推荐品要和第 ② 步的「推」一致，分数要和第 ④ 步的总分一致。
6. **质检**：运行 `python scripts/validate.py sample.json`，修到 FAIL 清零。
7. **渲染**：运行 `python scripts/render.py approved.jsonl -o train.jsonl --mode inline`。如果基座自带思考模板（Qwen3 等），改用 `--mode field`（system 消息自动换成不提标签的 `system_prompt_field`）。只有 `review_status=approved` 且质检通过的样本会被渲染。

## 必须守住的规则

- 思维链里的事实只能来自 `input`。截断、缺失的部分不推断，也不补常识。
- 客户规范优先。协议里标注为「暂定」「待客户确认」的口径，交付时要提醒用户，不要当作定论。
- REC：只推荐 1 个产品，或给出「没有推荐」。命中一票否决（重复消费、已含权益、客群不符、售罄、年龄不符）的产品不推。四维评分固定为客群 40、痛点 30、库存 15、价格 15。话术 80~150 字，最后一句是行动召唤，不用绝对化用语（「最晚入园」这类事实不算），不虚构稀缺，价格锚点与列表价一致，季节、天气等事实也只能来自输入。产品没有票 ID 时按 `product_id` 认。核销 / 已购后：`trigger_product` 按重复消费排除，同行里有的那类人的同园普通入园票按已含权益排除（按整笔订单算；夜场、演出等附加项目和套票、联票等升级票不算）；同行人数按票名票面和画像取大，儿童没登记年龄、票面多于画像要上报「数据矛盾」；话术不写同行人数；`avg_ticket_price` 不参与评分（修订 1.2.2）。
- 遇到数据矛盾，照常判定，同时写入 `meta.data_flags`。不要悄悄选一边。

## 扩展到新任务或修改规则

- 改步骤、归因码或答案结构：只改 `templates/task_templates.json`，并同步更新 `references/protocol.md` 的第 4 节和版本变更表。
- 为任务补专属规则：在 `scripts/validate.py` 里写 `check_<task>(sample, tpl)`，再注册到 `TASK_RULES`，写法参照 `check_rec`。
- 每次改动后，先用 `examples/` 跑一遍 validate 和 render，再故意改坏一份样本，确认新规则能拦住。
