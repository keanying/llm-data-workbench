---
name: wenlv-ai-label
description: 文旅七个数据集（IMG 景点图像识别、CS 智能客服对话、GE 讲解内容评价、SEN 游客反馈情感、NAR 个性化讲解、REC 票务组合推荐、PRI 票务动态定价）按 ai-label/2.0 标准标注多模态思维链（感知 + 五步推理 + 结果），并质检、导出成微调样本。用于写标注样本、审核或退回样本、解释标注规则与码表、检查一批数据能否交付、把标准 JSON 转成 LLaMA-Factory / ms-swift / 方舟 / 百炼的训练数据。
---

# 文旅多模态思维链标注（ai-label/2.0）

七个数据集共用一个结构：**raw 原样放原始记录 → 感知（逐个媒体写看到 / 听到的，带位置）→ 五步推理（观察 → 提取 → 对照 → 排除 → 结论，每步引用证据）→ output 结果**。标注员只维护这份标准 JSON；训练样本一律由 `scripts/render.py` 生成，不手写。

## 先读哪些

| 要做的事 | 读 |
|---|---|
| 第一次用、讲结构 | `references/standard.md`（外层结构、感知、证据、MM1~MM7、导出） |
| 标某个数据集 | `references/<代码>.md`：IMG / CS / GE / SEN / NAR / REC / PRI（raw 字段、五步写什么、output、规则条款、常见退回） |
| 查码表、output 模板 | `references/codebook.md`（CS 意图分类表、SEN 实体标签表与评价维度表、五步含义、各数据集 output 空白模板；自动生成） |
| REC 的协议原文 | `references/rec_protocol.md`（《文旅 CoT 数据标注协议 v1.2，修订 1.2.1》） |
| 哪些口径已按客户文档适配、哪些待客户确认 | `references/client_pending.md`（客户《标注规则 T1-T4》《AI 模型标注用例 v2.0》对照：已适配项 + 16 条待确认） |
| 看完整样例 | `examples/<代码>.json`（15 条，七个数据集都有）、`examples/<代码>.think.jsonl`（渲染好的微调样本） |
| Schema | `schemas/ai_label.schema.json`（raw 按数据集锁定字段，多一个、少一个、改名都不过） |

动手前先打开同数据集的样例对照着写，详略、措辞以样例为准。

## 脚本

只需要 Python 3.9+ 和 `pip install jsonschema`。从任何目录运行都可以，路径写 skill 里的 `scripts/…`。

| 命令 | 作用 |
|---|---|
| `python scripts/new_sample.py <代码> --raw 原始记录.json -o 样本.json` | 生成空白骨架：raw 原样放入，媒体索引、五步阶段、output 字段、meta 自动填好（IMG 加 `--prelabel 候选.json`；.jsonl 一行一条可批量） |
| `python scripts/new_sample.py REC --raw 请求.jsonl --tickets 票种.csv -o 待标.jsonl` | REC：按景区 ID 带上携程票种（放在 `knowledge.scenic_tickets`，raw 不动），第 ② 步程序能定的一票否决预填好，只判留空的项 |
| `LLM_API_KEY=… python scripts/label_rec.py --raw raw.jsonl --tickets 票种.csv -o 已标.jsonl --base-url <接口> --model <模型>` | REC 批量调模型标注（OpenAI 兼容接口：方舟 / 百炼 / DeepSeek / vLLM）：自动生成骨架和预填，模型只写待判项，程序 --fix + 质检，没过把问题交回重写；断点续跑；`--dry-run` 只看提示词 |
| `python scripts/validate.py 样本.jsonl --fix --write 修正后.jsonl` | REC：先让程序按规则定库存 / 价格 / 泛化客群系数，重算每维得分、总分、分差、次优，把 calc 改回协议结构、第 ③ 步补列漏掉的不推项、修正 quote 格式，恢复被改动的预填项（不改判断和话术），再质检 |
| `python scripts/fill_char.py 样本.json` | 转写 / 语音 / 卡片的感知只写 `quote`，字符区间由脚本按原文定位 |
| `python scripts/validate.py 样本.json [更多文件…]` | 质检：Schema + 通用规则 + MM1~MM7 + 任务规则；有 FAIL 退出码 1；`--write 输出.jsonl` 把结果写进 quality |
| `python scripts/render.py 通过.jsonl -o train.jsonl` | 导出微调样本：`--style think`（默认）/ `split`（方舟）/ `json`；`--format swift`（ms-swift / LLaMA-Factory）/ `sharegpt` / `alpaca`；`--bbox abs`（像素坐标模型） |
| `python scripts/rec_protocol.py check\|render\|clean\|new\|from-standard …` | REC 协议 v1.2 格式的标注样本 / 训练样本工具 |

## 标一条数据的流程

1. **认数据集**：看原始记录的主键——`record_id`+`image_url` 是 IMG，`session_id` 是 CS，`eval_task_id` 是 GE，`comment_id`+`channel`+`content` 是 SEN（客户评论表一行，raw 只留评论本身 20 个字段，主键 comment_uk 由脚本算），`request_id`+`visitor_profile` 是 NAR，`request_id`+`available_products` 是 REC，`pricing_task_id` 是 PRI。
2. **生成骨架**：`new_sample.py`。raw 不改名、不压平、不补值；缺的字段保留为 null，写进 `meta.notes`（REC 写 `meta.data_flags`）。字段名一律以字段手册（对接版，即 `schemas/ai_label.schema.json`）为准；客户导出叫法不同的（如 PRI 的 `channel_price`、`prev_change_date`），骨架脚本按手册换名并记进 `meta.notes`，不要把客户的叫法写进 raw。人工标注的 `meta.model`「人工标注」、`prompt_version`「manual」骨架已填好，不要改。
3. **写感知**（有媒体的 IMG / CS / GE / SEN）：每个媒体至少 1 条，编号 p1、p2…；图片写 bbox（0~1000），转写 / 语音 / 卡片写 `quote` 后跑 `fill_char.py`。只写看到 / 听到的：不认名字、不下结论、不写「显然」；看不清写 `clarity: 模糊`；图片失效也写一条「画面质量」。
4. **写五步推理**：`stage` 固定为 观察、提取、对照、排除、结论；`title` 写本数据集这一步做什么（见 codebook）。每步 `content` 点名具体对象和数值；第 2~4 步必须有证据；有媒体时第 1、2 步必须引用感知；每条感知至少被引用一次。证据写法：
   - `{"type": "perception", "ref": "p3"}`
   - `{"type": "raw", "ref": "turns[2].text", "quote": "原文片段"}`（数组下标从 0 起，quote 逐字取自该路径；数字字段写数字本身）
   - `{"type": "knowledge", "ref": "kb_entry.facts[4].value", "quote": "155 亩"}`
   - `{"type": "prelabel", "ref": "candidates[1].core", "quote": "…"}`（IMG）
   - `{"type": "rule", "ref": "T2-多意图拆分(2)", "quote": "规则要点"}`
5. **写 summary**：把五步连成 80~200 字（不算空白）。
6. **填 output**：按 `references/<代码>.md`，和第 5 步结论一致；英文 key（NAR 画像、REC / PRI 原始字段的中文 key 是客户字典原样，不改）。
7. **质检**：`validate.py`，FAIL 清零。再按脚本最后打印的「要人看」清单自查。
8. **交审核**：`meta.annotator_id`、`review_status: submitted`；审核通过改 `approved`，退回改 `rejected`。
9. **导出**：`render.py`。校验不过、`quality.needs_review = true`、`review_status = rejected` 的不导出。

## 必须守住

- **只用输入里的信息**：推理和结果里的事实都要能在 raw / 知识条目 / 候选 / 规则里找到；不用常识补、不编数字。信息不足就如实写「无法判断 / 未收录 / 停标上报」。
- **raw 是原始数据**：字段名、层级、取值和交付数据一致；REC 的 raw 是原始流水（历史请求、画像、已购），补充的携程票种放在顶层 `knowledge`，不进 raw。发现数据矛盾照常标注，同时写进 `meta.notes`（REC 写 `meta.data_flags`），不要悄悄改数据或选一边。
- **答案隔离**：IMG 的 `raw_hidden`（来源景区、省市区、POI 等）不能在感知和推理里出现或被引用。
- **一个数据集每条都带思维链**，不混入没有思维链的样本；需复核的不进训练集。
- **口径待定的地方要说**：REC 的系数分档、分差阈值，REC / PRI 标「可选」的英文字段名——这些还在等客户确认；REC 次优口径、PRI 决策树 T1~T5、限价与限幅、间隔不足的 C4 已由我们定稿（客户授权按行业常规定，见 REC.md / PRI.md），客户有自己口径时再改（见各数据集文档的「待确认」），交付时提醒，不要当定论。

## 回答问题时

- 解释规则：引用 `references/<代码>.md` 里的条款编号（如 T3-事实准确性(3)），并给样例里的对应写法。
- 审核一条样本：先跑 `validate.py`，逐条解释 FAIL 的含义和改法；再按「要人看」清单给判断，指出具体字段。
- 不确定某个口径是否已定：以 `references/` 为准；`references/client_pending.md` 里列为待确认的，按「我们暂定」一列标并提醒；里面没写的，说明需要和数据侧 / 客户确认，不自己定。
