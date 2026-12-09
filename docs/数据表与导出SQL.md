# 数据表与导出 SQL

工作台用到的全部 MySQL 表、它们之间怎么关联、每种导出实际执行的 SQL。
表名都是默认名，都可以在 `config.yaml` 的 `tables` 段改。可直接执行的 SQL 在 [`export_queries.sql`](../sql/export_queries.sql)，参考资料表的建表语句在 [`schema_ref.sql`](../sql/schema_ref.sql)。

**建表语句和注释**：全部 39 张表的建表语句在 [`schema.sql`](../sql/schema.sql)（工作台用到的 27 张，含客户的 6 张）和 [`schema_ref.sql`](../sql/schema_ref.sql)（参考资料 12 张），
由 `python run.py schema-sql` 从代码生成。表 / 字段注释统一维护在 `workbench/repositories/table_docs.py`；库里缺表时数据地图「补齐缺的表」（或 `python run.py ensure-tables`）按这些语句建表并补数据，
已有表的注释和项目不一致时「同步注释」只改注释（列定义不变）。

## 一、表清单

### 1. 客户的表（工具只读，或只更新约定的字段）

| 表 | 主键 | 内容 | 工具怎么用 |
|---|---|---|---|
| `pft_ai_dim_prd_scenic_base_yr_f` | `scenic_id` | 客户景区表，一行一个景区（约 1.7 万） | 读景区信息；**写两列**：`ctrip_poi_info`（`POI_INFO_COL`，核对后保留的携程 POI，JSON 数组 `[{"poiId","poiName","poiUri"}]`）、`approval`（`APPROVAL_COL`，1-已审核 0-未审核）。新环境没有这张表时 `python run.py import-scenic` 从 `data/scenic/` 建表导入 |
| `ods_prd_poi_image_di` | `record_id` + `travel_date`（按天分区） | 景点图片交付表（客户建好） | 采到图片同步写入（坐标换成 WGS84，当天没分区自动加）；人工删除图片时同步删；**图片交付导出从这里读** |
| `dwd_cus_cs_session_di` | `session_id` + `travel_date` | 智能客服对话：一行一通会话 | 生成时写入（同主键更新）；导出 / 「标注结果」读 |
| `dwd_cus_cs_session_turn_di` | `session_id` + `turn_no` + `travel_date` | 智能客服对话：一行一句；`source` 列是这通会话的生成信息 JSON（每轮存同一份） | 同上；按生成方式 / 质检 / 生成日期筛选都看第 1 轮的 `source` |

### 2. 景区核对（工具自建，启动时自动建表）

| 表 | 主键 | 内容 |
|---|---|---|
| `scenic_ctrip_review_status` | `scenic_id` | 核对进度：`done` 已核对 / `skip` 跳过，备注、核对人 |
| `scenic_ctrip_search_cache` | `keyword` | 携程搜索结果缓存 |
| `ctrip_poi_address_cache` | `ctrip_key`（`poi:<poiId>` / `biz:<businessId>`） | 携程详情页地址缓存 |
| `ctrip_attraction_master` | `ctrip_poi_id` | 携程景区主档精简版（`python run.py import-master` 从数据包导入，补地址用） |
| `scenic_ctrip_candidate` | `scenic_id` + `ctrip_poi_id` | 规则匹配的离线候选（`python run.py import-candidates` 导入，整表覆盖） |
| `scenic_ai_judge` | `scenic_id` + `sig` | AI 辅助核对结果缓存（`sig` = 模型 + 候选集合签名） |
| `scenic_ctrip_poi_review` | — | 旧版明细表，只在启动时一次性迁移到 `ctrip_poi_info`，之后不再使用 |

### 3. 景点图片（工具自建）

| 表 | 主键 | 内容 |
|---|---|---|
| `scenic_poi_image` | `id` 自增；唯一键 `scenic_id + poi_id + image_id` | 工具自己的图片表，比交付表多存缩略图、点评内容 / 评分 / 发布时间、携程 imageId 等；交付表不存在时导出读这里 |
| `scenic_poi_image_crawl` | `scenic_id` + `poi_id` | 采集进度（断点续采）：状态、翻到第几页、读了多少点评、**那次新增了多少张**（历史记录，删图后不回减） |
| `scenic_poi_image_deleted` | `record_id` | 人工删除的图片；删除时同时从图片表和交付表删掉，再采集时跳过这些 `record_id` |

### 4. 生成的训练数据（工具自建；客服对话两张表见上面客户的表）

| 表 | 主键 | 内容 |
|---|---|---|
| `dwd_guide_eval_sample_di` | `eval_task_id` | 讲解内容评价样本：`record_json` 是完整样本（poi + kb_entry + guide_clip + eval_result + source），其余列为筛选冗余（城市、结论、总分、是否需复核…） |
| `dwd_guide_narration_sample_di` | `request_id` | 个性化讲解样本：`record_json` 是完整样本（请求 + reference_narration + source） |

### 4b. AI 标注（工具自建，`services/labeling/img_label.py`；四张表用 `label_task_id` 关联）

| 表 | 主键 | 内容 |
|---|---|---|
| `dwd_img_label_task_di` | `label_task_id` | 景点图像识别：一张图一次标注一行（图片、来源景区、标注结果、与来源是否一致、推理描述、预检、质检、模型、原始输出） |
| `dwd_img_label_candidate_di` | `label_task_id` + `candidate_no` | 3 个候选：来源 / 干扰项、怎么挑的、给模型看的核心景点 / 简介（shown_core / shown_desc）、模型判定（选中 / 排除 / 无法区分 / 不符）和理由 |
| `dwd_img_label_feature_di` | `label_task_id` + `feature_seq` | 图特征（类型 + 描述 + bbox_x1 / y1 / x2 / y2，0~1000 归一化） |
| `dwd_img_label_reason_step_di` | `label_task_id` + `step_no` | 推理链：主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论 |

- `dwd_img_label_task_di.record_id` = 交付图片的 `record_id`（`ods_prd_poi_image_di` / `scenic_poi_image`）；`scenic_id` 是图片来源景区，候选表的 `scenic_id` 对客户景区表。
- 导出（`GET /api/label/export?fmt=…`，筛选同「AI 标注」页）：`std_jsonl` 标准 JSON（ai-label/2.0）；`sft_jsonl` / `sft_split_jsonl` / `sft_swift_jsonl` / `sft_sharegpt_jsonl` / `sft_alpaca_jsonl` 微调样本（只出 `model_called = 1 AND needs_review = 0`，且标准校验通过）；`full_jsonl` / `full_json` 四张表拼好的完整结构；
  `csv_task` / `csv_candidate` / `csv_feature` / `csv_step` 各表原样（明细表按任务表的筛选条件 JOIN）。

### 4c. 生成水印（断点续跑）

| 表 | 主键 | 内容 |
|---|---|---|
| `gen_watermark` | `dataset` + `gen_key` | 已完成的生成单元：状态（done / skipped）、产出的样本 ID、任务 run_id、模型、是否需复核。生成任务开始时以它为准跳过已完成的；清理数据时同步删 |

### 4d. 景区携程资料

| 表 | 主键 | 内容 |
|---|---|---|
| `dim_prd_scenic_ctrip_ticket_price_f` | `scenic_id` | 全国景区基础信息与携程实时门票价格及主页详情表，一景区一行、非分区全量：景区表基础信息和参考票价、携程匹配方式、价格类型、起售价 / 门市原价、购票标签、评分热度、采集时间，以及携程主页详情（景区介绍、开放时间、优待政策、官方电话、服务设施）。`python run.py import-ticket-price` 从 `data/ticket/` 导入。客服「按景区数据扩展」用票价 / 优待政策 / 开放时间 / 电话 / 设施 / 介绍，GE / NAR 用景区介绍（知识来源「携程景区介绍」）和开放时间；都是先查这张表，没有再读本地 CSV |

### 4e. 景区用户问答

| 表 | 主键 | 内容 |
|---|---|---|
| `ods_opr_scenic_qa_detail_di` | `scenic_id` + `channel` + `qa_id` + `qa_type` + `an_id` | 景区用户问答明细表（ODS 层，按 `travel_date` = `qa_time` 的日期增量）：一行一条提问或回答。`qa_id` 是问题ID（提问行、回答行都填所属问题的 askId），`an_id` 是回答ID（提问行为空串，回答行为 replyId），问 / 答用 `qa_type` 区分。`python run.py import-scenic-qa` 从 `data/qa/` 的 ZIP / CSV 导入（按主键覆盖，重复导入不多行）。`scenic_id` 关联客户景区表 |

关联：`ods_opr_scenic_qa_detail_di.scenic_id` = 客户景区表 `scenic_id`；同一个 `scenic_id + qa_id` 下 `qa_type=question` 的一行是提问，`qa_type=answer` 的是它的全部回答（`an_id` 区分各条回答）。
谁用：客服改写当原始对话、客服扩写当补充资料（整理规则见功能手册第 10、11 节）；不给 GE / NAR 用。

### 5. 设置

| 表 | 主键 | 内容 |
|---|---|---|
| `hq_app_settings` | `scope` + `name` | 工作台设置（AI 判断、核对、采集、浏览器、训练数据各模式参数）；`scope=migrations` 记录一次性数据修正做过没有 |

### 6. 参考资料（新增，`python run.py import-ref` 建表入库）

生成训练数据用的参考资料原来只在数据目录 `data/` 的文件里，现在可以入库。建表语句见 `schema_ref.sql`。

| 组 | 表 | 主键 | 行数 | 内容 / 用途 |
|---|---|---|---|---|
| cs | `dim_prd_attraction_df` | `ctrip_poi_id` + `travel_date` | 7,888 | 七城携程景点主档（34 列：等级、票价、开放时间、简介、坐标、poiId / businessId…）。客服对话包里景点ID → poiId 的对应关系 |
| cs | `dwd_cus_service_dialogue_df` | `dialogue_id` + `travel_date` | 11,468 | 文旅客服对话，一行一通（真实 5,668 / 合成 4,784 / 改写 1,016）。改写模式的原始对话；扩展模式的问法参考（只用 真实 + train） |
| cs | `dwd_cus_service_dialogue_turn_df` | `dialogue_id` + `turn_seq` + `travel_date` | 47,618 | 上表的逐轮发言 |
| guide | `dwd_prd_scenic_guide_source_di` | `collect_batch_id` + `source_id` + `travel_date` | 3,135 | 讲解来源网页（网址、发布者、来源类型） |
| guide | `dwd_prd_scenic_guide_content_di` | `collect_batch_id` + `content_id` + `travel_date` | 3,165 | 讲解正文（215 个景区） |
| guide | `dwd_prd_scenic_guide_fact_di` | `collect_batch_id` + `content_id` + `fact_seq_no` + `travel_date` | 19,712 | 讲解拆出的事实（属性 - 值），扩展模式「景点讲解」主题和讲解评价 / 个性化讲解的知识 |
| guide | `dwd_prd_scenic_guide_content_source_rel_di` | 四列主键 | 5,920 | 正文 - 来源关联 |
| guide | `dwd_prd_scenic_guide_fact_source_rel_di` | 五列主键 | 21,646 | 事实 - 来源关联 |
| guide | `dwd_prd_scenic_guide_collect_task_di` | `collect_batch_id` + `scenic_id` + `travel_date` | 235 | 采集任务（每个景区每批次） |
| redqa | `dwd_ref_red_attraction_qa_df` | `qa_id` | 15,262 | RedAttractionQA（train 8,981 / validation 3,205 / test 3,076）。`qa_id` 格式 `RedAttractionQA:train:<序号>`，和生成数据 `source` 里的引用一致；生成只用 train |
| woz | `dwd_ref_woz_dialogue_df` | `dialogue_id` | 6,154 | RiSAWOZ（苏州 2,000）/ CrossWOZ（北京 4,154）train 的景点领域对话，一行一通；`dialogue_id` 和扩展客服对话 `source.style_refs` 里的一致 |
| woz | `dwd_ref_woz_dialogue_turn_df` | `dialogue_id` + `turn_seq` | 36,008 | 上表的逐轮发言 |

- 讲解包六表的结构和讲解包自带的 `data_2_database.py` 要求的完全一致（字段、类型、可空、主键、CHECK、`ingest_time DATETIME(3)`），库里已经用它导过的话，这里只做同主键更新，不改表结构。
- 客服对话包三张表的字段和注释照包里的 `03_建表DDL.sql`（Hive）转换：分区字段 `travel_date` 变成普通列并进主键；Hive 里的空串存 `NULL`；原本是字符串的数值（评分、票价、点评数）保持字符串，不做转换。
- 每张参考资料表都有 `ingest_time`（入库时间）。

### 4d. 生成数据的多模态思维链（工具自建，`repositories/cot_store.py`，写入时自动建）

| 表 | 主键 | 内容 |
|---|---|---|
| `src_opinion_social_work_comment_di` | `comment_uk` | 客户社交媒体评论表（客户建，工作台不建表）。SEN 标注直接读，结果写回 AI 结果列和 `label_review_flag`（4 AI 成功 / 6 需复核；1 / 2 / 3 / 5 人工复核过的不动）。表名在 `tables.sen_comment`（默认值在代码里，环境变量 `SEN_COMMENT_TABLE`） |
| `dwd_ai_cot_label_di` | `dataset` + `record_id` | 生成记录的 ai-label/2.0 标准 JSON（感知 + 五步推理 + 结果）；SEN 的 record_id 是评论的 comment_uk。生成时附带（默认开）或 `python run.py cot-fill` 补写；同一条再写覆盖。表名在 `config.yaml` 的 `tables.cot_label` |

| 列 | 说明 |
|---|---|
| `dataset` | `cs_label` 智能客服对话 / `ge_label` 讲解内容评价 / `nar_label` 个性化讲解（`rec_label` 预留，REC 还没有生成流程） |
| `record_id` | 生成记录的 ID：`session_id` / `eval_task_id` / `request_id`（= 标准 JSON 的 `meta.source_record_id`） |
| `status` / `needs_review` | `ok` 校验通过（0）/ `review` 需复核（1）；调用失败的不入表 |
| `model` / `prompt_version` / `run_id` | 写思维链的模型、提示词版本（`cot_gen_v1`）、生成或补写任务的 run_id |
| `problems` | 校验问题（JSON 数组），通过的是 `[]` |
| `std_json` | 完整标准 JSON：`raw media perception reasoning output quality meta`（结构见 [标注输出标准](标注输出标准.md)） |
| `created_at` / `updated_at` | 第一次写入 / 最后覆盖的时间 |

- 生成记录本身的表不动（客服会话的 `source` 每轮都存一份，把思维链塞进去太占空间），导出时按记录 ID 来这张表取；生成记录的 `source.cot` 记状态。
- 清理标注结果（「AI 标注」页右上角「清理」）删样本时同步删这张表的对应行。

### 4e. AI 标注任务记录（工具自建，`repositories/label_runs.py`，第一次用时自动建）

| 表 | 主键 | 内容 |
|---|---|---|
| `dwd_ai_label_run` | `id`（自增） | 「AI 标注」页每个标注任务一行：数据集、任务类型、参数、状态、阶段、进度、统计、最近 300 行日志。服务重启后还在。表名默认 `dwd_ai_label_run`，要改在 `config.yaml` 的 `tables.label_run` 加一行（或环境变量 `LABEL_RUN_TABLE`） |

| 列 | 说明 |
|---|---|
| `dataset` | `img` / `cs` / `ge` / `nar`（`sen` 等原始语料表接入） |
| `action` | `generate` 生成 + 思维链（CS / GE / NAR）/ `fill` 给已有数据补写 / 复查思维链 / `label` 直接标注（IMG） |
| `params` | 任务参数（JSON）。生成任务的 `count` 是目标条数，几通 / 几版运行时自动配置，记在 `stats.plan` |
| `status` | `created` 未开始 / `queued` 排队 / `running` / `done` / `failed` / `cancelled` 已停止 / `interrupted` 服务重启时没跑完 |
| `stage` / `done` / `total` | 当前阶段（`gen` 生成 + 思维链、`repair` 补写失败的思维链、`fill`、`label`）和进度 |
| `stats` | 统计（JSON）：成功 / 需复核 / 不合格 / 调用失败、思维链通过 / 需复核 / 失败、`run_id`（这次任务的生成批次，逗号分隔）、`plan`（自动配置）、`repair`（补写结果） |
| `log` / `error` | 最近 300 行日志、失败原因 |

- 逐条的处理明细（提示词、模型返回）只在服务内存里（最近 1000 条），不入表。
- 「清理 → 清理运行记录」删这个数据集所有不在跑、不在排队的行；标注结果不动。

## 二、表之间怎么关联

```
客户景区表 pft_ai_dim_prd_scenic_base_yr_f
  scenic_id ──┬── scenic_ctrip_review_status.scenic_id / scenic_ctrip_candidate.scenic_id / scenic_ai_judge.scenic_id
              ├── ctrip_poi_info[*].poiId ── 携程 poiId ── ctrip_attraction_master.ctrip_poi_id / dim_prd_attraction_df.ctrip_poi_id
              ├── scenic_poi_image.scenic_id + poi_id ── ods_prd_poi_image_di（record_id 相同）
              │       record_id = img_<景区ID>_<image_id>，image_id 由图片链接算出；删除的进 scenic_poi_image_deleted
              ├── dwd_cus_cs_session_di.scenic_id ── dwd_cus_cs_session_turn_di（session_id + travel_date）
              └── dwd_guide_eval_sample_di.scenic_id / dwd_guide_narration_sample_di.scenic_id

生成样本 → 多模态思维链（dwd_ai_cot_label_di，dataset + record_id）
  dwd_cus_cs_session_di.session_id          ── dataset = 'cs_label'  AND record_id = session_id
  dwd_guide_eval_sample_di.eval_task_id     ── dataset = 'ge_label'  AND record_id = eval_task_id
  dwd_guide_narration_sample_di.request_id  ── dataset = 'nar_label' AND record_id = request_id

生成样本 → 参考资料（都记在样本的 source JSON 里）
  改写客服对话  source.dialogue_id            → dwd_cus_service_dialogue_df.dialogue_id
  扩展客服对话  source.style_refs[*].dialogue_id → dwd_ref_woz_dialogue_df / dwd_cus_service_dialogue_df
               source.knowledge.unit_id      → 讲解包 content_id 或 RedAttractionQA qa_id
  讲解评价 / 个性化讲解  source.unit_id / fact_sources → 讲解包 content / source
```

> 景区表和工具自建表的排序规则可能不同，跨表比较 `scenic_id` 报 `1267 Illegal mix of collations` 时，给一边加 `COLLATE`。
> 工具自己建表时会跟景区表对齐排序规则（参考资料表也是：景区表是 utf8mb4 时用它的排序规则）。

## 三、导出：入口、SQL、字段

可执行的完整 SQL 在 `export_queries.sql`，下面说明每种导出读哪些表、按什么条件、文件里是什么。
**所有导出都是导出那一刻从表里查的**，没有预先算好的统计；人工删除的图片、清理掉的样本都不会出现。

### 1. 景点图片交付（图片库 → 交付导出；`GET /api/images/delivery`）

- 读 `ods_prd_poi_image_di`（不存在时读 `scenic_poi_image`），按 `scenic_id, poi_id, review_id, image_id` 排序。
- 只要「景区 `approval=1` 且 POI 仍在这个景区的 `ctrip_poi_info` 里」的图片——景区没审核、POI 被取消的都排除（`dropped_unconfirmed`）。
- 每个 POI 至少 `per_poi_min` 张，不够的整个 POI 不出（`dropped_small`）；`per_poi_max` 每个 POI 最多几张（0 不限）。
- 字段：`record_id poi_id poi_name scenic_id scenic_name image_url lon lat province city district total_count review_id image_id width height collect_time data_source is_modified`（不含 `travel_date`）。
- `total_count` 是携程页面上这个 POI 的图片总数（手册口径），不是我们采到 / 交付的张数，删图后不变；只保证不小于已采张数。
- 导出前的量级：`GET /api/images/delivery/stats`（SQL 见 1b）。
- 代码里「已审核 POI」是 Python 解析 `ctrip_poi_info` 得到的，SQL 里用 `JSON_TABLE` 展开，结果相同（需要 MySQL 8.0）。

### 2. 智能客服对话（AI 标注 → 标注结果 → 导出 · 生成样本；`GET /api/cs/export`）

- 会话表 JOIN 第 1 轮（`turn_no = 1`）拿 `source`，按条件筛选会话，再按会话取全部轮次。
- 条件：生成方式（`source` 里 `"generate_method": "llm_rewrite" / "llm_expand"`）、质检（`"needs_review": true / false`）、城市（先查景区表这个城市的 `scenic_id`）、景区 ID / 名称、会话日期 `travel_date`、生成日期（`source.generated_at` 那天）、会话 ID。
- 格式：

| 格式 | 内容 |
|---|---|
| 标注交付 L1 JSONL | `session_id channel visitor_id scenic_id scenic_name start_time related_order_id turns session_duration_sec`（不含答案 / 标签，给标注员） |
| 溯源 sidecar JSONL | `session_id end_type satisfaction_score source`（和 L1 用 `session_id` 关联） |
| 完整 JSONL / JSON | L1 + `end_type satisfaction_score source` |
| 会话表 CSV | 会话表各列 + `generate_method intent_type topic_name intent_level1 intent_level2 intent_items needs_review check_flags source` |
| 轮次表 CSV | `session_id turn_no role msg_type msg_text agent_id msg_ts travel_date source` |
| 标准 JSON（`std_jsonl`） | 思维链表 `cs_label` 的 `std_json` 原样，需复核的也出；没有思维链的会话跳过 |
| 微调样本（`sft_jsonl` / `swift_jsonl`） | 由 `std_json` 渲染：`<think>`感知 + 五步推理`</think><answer>`结果`</answer>` / ms-swift 格式；只出 `needs_review = 0` 的 |

带思维链的三种格式先按上面的条件筛出会话，再按 `session_id` 去 `dwd_ai_cot_label_di` 取（SQL 见 `export_queries.sql` 的 6），所以条数 ≤ 「查数量」的条数。

#### 客服对话按主题 / 意图统计

样本里的「方式 / 主题」是**生成主题**：`source.topic_name`，没有时用 `source.intent_type`；「意图分类」那一列是**一级 / 二级意图**：`source.intent_class`（见下面的意图分类表）。两者都不是 T2 标注意图。L1 会话按规则不带标签，T2 意图（政策 / 状态 / 收费 / 导览 / 办理 / 未覆盖）要等 CS 标注时才产出。下面的 SQL 需要 MySQL 8（用到窗口函数和 JSON 函数）。`source` 每轮都带，统计会话只取第 1 轮。

① 按生成主题统计：

```sql
SELECT COALESCE(JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.generate_method')), '') AS 方式,
       COALESCE(JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.topic')),
                JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.intent_type')))      AS 主题,
       COUNT(*)                                                          AS 会话数,
       SUM(t.source LIKE '%"needs_review": true%')                       AS 需复核,
       ROUND(COUNT(*) * 100 / SUM(COUNT(*)) OVER (), 2)                  AS 占比
FROM dwd_cus_cs_session_di s
JOIN dwd_cus_cs_session_turn_di t
  ON t.session_id = s.session_id AND t.travel_date = s.travel_date AND t.turn_no = 1
GROUP BY 1, 2
ORDER BY 会话数 DESC;
```

② 主题 × 原始意图细分。政策类、办理类会按情境细到具体意图，如退改规则、实名制、门票包含范围、退票办理、订单查询：

```sql
SELECT JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.topic'))       AS 主题,
       JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.intent_type')) AS 原始意图,
       JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.scene_type'))  AS 场景,
       COUNT(*)                                              AS 会话数
FROM dwd_cus_cs_session_di s
JOIN dwd_cus_cs_session_turn_di t
  ON t.session_id = s.session_id AND t.travel_date = s.travel_date AND t.turn_no = 1
GROUP BY 1, 2, 3
ORDER BY 1, 会话数 DESC;
```

③ 多意图复合 / 超限由哪些主题组合而成：

```sql
SELECT JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.topic_name')) AS 组合, COUNT(*) AS 会话数
FROM dwd_cus_cs_session_di s
JOIN dwd_cus_cs_session_turn_di t
  ON t.session_id = s.session_id AND t.travel_date = s.travel_date AND t.turn_no = 1
WHERE JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.topic')) IN ('mixed', 'mixed_over')
GROUP BY 1
ORDER BY 会话数 DESC;
```

④ 按生成计划预估的 T2 意图族分布。这只是标注前的预估，以 CS 标注结果为准：

```sql
SELECT CASE JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.topic'))
         WHEN 'ticket'   THEN '收费'
         WHEN 'booking'  THEN '政策'
         WHEN 'policy'   THEN '政策'
         WHEN 'hours'    THEN '状态'
         WHEN 'contact'  THEN '状态'
         WHEN 'guide'    THEN '状态'
         WHEN 'intro'    THEN '状态'
         WHEN 'traffic'  THEN '导览'
         WHEN 'transact' THEN IF(JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.intent_type')) = '订单查询', '状态', '办理')
         WHEN 'plan'     THEN '未覆盖'
         WHEN 'culture'  THEN '未覆盖'
         WHEN 'mixed'    THEN '多意图（2~3 个，见 ③）'
         WHEN 'mixed_over' THEN '多意图（超限，丢弃第 4 个）'
         ELSE CONCAT('改写：', COALESCE(JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.intent_type')), '未知'))
       END                                              AS 预估意图族,
       COUNT(*)                                         AS 会话数,
       ROUND(COUNT(*) * 100 / SUM(COUNT(*)) OVER (), 2) AS 占比
FROM dwd_cus_cs_session_di s
JOIN dwd_cus_cs_session_turn_di t
  ON t.session_id = s.session_id AND t.travel_date = s.travel_date AND t.turn_no = 1
GROUP BY 1
ORDER BY 会话数 DESC;
```

主题对照（`services/synth/cs_expand.py` 的 `TOPICS`）。带 * 的主题景区表里没有对应资料，生成的是**引导型**对话：资料写明「未收录」，客服只引导到现场公告 / 导览图或转人工，不编时间、价格、位置；客户给了园内数据再接进来：

| topic | 页面显示 | 一级 / 二级（按情境） | 预估 T2 意图族 |
|---|---|---|---|
| ticket | 门票价格 | 票务政策 / 门票包含范围、价格咨询 / 门票价格、价格咨询 / 优惠价格、价格咨询 / 联票套票 | 收费 |
| booking | 预约购票 | 票务政策 / 预约规则 | 政策（要不要约、提前几天） |
| hours | 开放时间 | 设施状态 / 景区开放时间、设施状态 / 临时调整 | 状态 |
| traffic | 交通停车 | 导览路径 / 到达景区、服务设施 / 停车 | 导览（在哪、怎么走）；问能否停车为状态 |
| plan | 游玩建议 | 游玩咨询 / 游玩建议 | 未覆盖 |
| contact | 咨询投诉电话 | 服务设施 / 咨询电话 | 状态 |
| guide | 讲解服务 | 服务设施 / 讲解服务 | 状态；问讲解价格为收费 |
| intro | 景区介绍 | 游玩咨询 / 景区介绍 | 状态 |
| policy | 票务政策（退改 / 实名 / 包含范围 / 优惠证件 / 入园规则） | 票务政策 / 退改签规则、票务政策 / 实名制、票务政策 / 门票包含范围、票务政策 / 优惠凭证、票务政策 / 入园规则 | 政策 |
| transact | 订单办理（退票 / 改期 / 查订单 / 开发票） | 票务办理 / 退票、票务办理 / 改期、票务办理 / 改签、票务办理 / 开发票、票务办理 / 订单查询、票务办理 / 订单异常 | 办理；订单查询为状态 |
| inpark_transport | 园内交通（摆渡车 / 观光车 / 索道 / 游船）* | 园内交通 / 摆渡车、园内交通 / 观光车、园内交通 / 索道、园内交通 / 游船 | 收费 / 状态 / 导览 |
| facility_item | 设施项目（介绍 / 收费 / 身高年龄限制 / 适合人群）* | 设施项目 / 项目介绍、设施项目 / 是否收费、设施项目 / 身高年龄限制、设施项目 / 适合人群 | 状态 / 收费 / 政策 |
| facility_status | 设施状态（是否开放 / 排队 / 维修）* | 设施状态 / 是否开放、设施状态 / 排队时长、设施状态 / 维修停运 | 状态 |
| inpark_guide | 园内导览（位置 / 路线 / 出入口）* | 导览路径 / 位置、导览路径 / 路线、导览路径 / 出入口 | 导览 |
| service | 服务设施（厕所 / 寄存 / 母婴室 / 餐厅）* | 服务设施 / 厕所、服务设施 / 寄存、服务设施 / 母婴室、服务设施 / 餐厅 | 状态 / 导览 |
| complaint | 投诉建议 | 投诉建议 / 投诉、投诉建议 / 建议 | 未覆盖（投诉建议） |
| no_intent | 无业务意图（纯情绪 / 催单 / 辱骂 / 闲聊） | 无业务意图 / 纯情绪、无业务意图 / 催单、无业务意图 / 辱骂、无业务意图 / 闲聊 | 无业务意图（纯情绪 / 催单 / 辱骂不进意图训练集；闲聊进训练集） |
| mixed | 多意图复合（所含主题） | 多意图复合 / 2 个诉求、3 个诉求（items 逐个列出） | 多意图 |
| mixed_over | 多意图超限（一句问 4 件事） | 多意图复合 / 多意图超限（items 只留前 3 个） | 多意图，超限丢弃第 4 个 |
| culture | 景点讲解（讲解资料标题） | 游玩咨询 / 景点讲解 | 未覆盖 |

#### 客服对话意图分类（一级 / 二级 / 三级）

码表在 `services/synth/cs_intents.py`（`TAXONOMY`），生成数据（`source.intent_class`）、导出 CSV（`intent_level1 / intent_level2 / intent_items`）和 CS 标注（`output.intents[].category / subcategory`、`output.intent_class`）共用这一张表。新生成的会话在 `source.intent_class` 里直接带分类；之前生成的老数据没有这个字段，导出时按主题 / 情境 / 原始意图现推（改写模式认不出的原始意图留空，交给标注）。

`intent_class` 的形状：`{"level1": "多意图复合", "level2": "2 个诉求", "items": [{"level1": "价格咨询", "level2": "门票价格"}, {"level1": "服务设施", "level2": "停车"}]}`；单意图时 `level1 / level2` 就是这个诉求的分类，`items` 只有一个。

| 一级分类 | 二级分类 | 三级（问法示例） | 景区表有资料 |
|---|---|---|---|
| 票务政策 | 退改签规则 | 能否退票 / 退票手续费 / 能否改期 / 改期手续费 / 退改时限 | 有 |
| 票务政策 | 实名制 | 是否需要实名 / 需带什么证件 / 代他人购票 | 有 |
| 票务政策 | 门票包含范围 | 是否含园内交通 / 是否含园中园 / 是否含演出、项目 | 有 |
| 票务政策 | 优惠凭证 | 老人凭证 / 学生凭证 / 儿童身高年龄标准 / 军人、残疾人等免票凭证 | 有 |
| 票务政策 | 预约规则 | 是否需要预约 / 可提前几天预约 / 免费景区是否需要预约 / 预约渠道 | 有 |
| 票务政策 | 入园规则 | 携带规定 / 宠物入园 / 再次入园 | 有 |
| 票务办理 | 退票 | 申请退票 / 部分退票 | 有 |
| 票务办理 | 改期 | 修改游玩日期 | 有 |
| 票务办理 | 改签 | 更换票种 / 修改人数 | 有 |
| 票务办理 | 开发票 | 能否开发票 / 开票方式 / 发票抬头修改 | 有 |
| 票务办理 | 订单查询 | 是否出票 / 订单状态 / 退款进度 | 有 |
| 票务办理 | 订单异常 | 核销失败 / 订单无效 / 重复扣款 | 有 |
| 价格咨询 | 门票价格 | 成人票价格 / 旺季淡季价格 / 网上与现场是否同价 | 有 |
| 价格咨询 | 优惠价格 | 有没有优惠 / 学生票价格 / 儿童票价格 / 老人票价格 | 有 |
| 价格咨询 | 联票套票 | 联票价格 / 套票价格 / 年卡价格 | 有 |
| 园内交通 | 摆渡车 | 运营时间 / 票价 / 路线站点 / 上车点 | 无（引导型） |
| 园内交通 | 观光车 | 运营时间 / 票价 / 路线站点 / 上车点 | 无（引导型） |
| 园内交通 | 索道 | 运营时间 / 票价 / 上下站位置 / 单程或往返 | 无（引导型） |
| 园内交通 | 游船 | 运营时间 / 票价 / 航线 / 码头位置 | 无（引导型） |
| 设施项目 | 项目介绍 | 项目内容 / 时长 / 刺激程度 | 无（引导型） |
| 设施项目 | 是否收费 | 是否需另外付费 / 项目价格 | 无（引导型） |
| 设施项目 | 身高年龄限制 | 身高限制 / 年龄限制 / 体重、健康限制 | 无（引导型） |
| 设施项目 | 适合人群 | 儿童能否玩 / 老人能否玩 / 孕妇能否玩 | 无（引导型） |
| 设施状态 | 是否开放 | 项目今日是否开放 / 演出是否开演 | 无（引导型） |
| 设施状态 | 排队时长 | 当前排队多久 / 人多不多 | 无（引导型） |
| 设施状态 | 维修停运 | 是否维修 / 何时恢复 | 无（引导型） |
| 设施状态 | 景区开放时间 | 开门时间 / 关门时间 / 最晚入园时间 | 有 |
| 设施状态 | 临时调整 | 恶劣天气是否开放 / 节假日是否调整时间 | 有 |
| 导览路径 | 位置 | 景点在哪 / 游客中心在哪 | 无（引导型） |
| 导览路径 | 路线 | 从 A 到 B 怎么走 / 推荐游览路线 | 无（引导型） |
| 导览路径 | 出入口 | 几号门进 / 哪个门离停车场近 / 出口在哪 | 无（引导型） |
| 导览路径 | 到达景区 | 景区地址 / 自驾导航 / 打车地址 / 公共交通 | 有 |
| 服务设施 | 厕所 | 有没有 / 在哪 | 无（引导型） |
| 服务设施 | 停车 | 有没有停车场 / 车位数量 / 停车费 | 有 |
| 服务设施 | 寄存 | 有没有寄存 / 在哪 / 是否收费 | 无（引导型） |
| 服务设施 | 母婴室 | 有没有 / 在哪 | 无（引导型） |
| 服务设施 | 餐厅 | 有没有 / 在哪 / 营业时间 | 无（引导型） |
| 服务设施 | 讲解服务 | 有没有人工讲解 / 外语讲解 / 讲解器租赁 | 有 |
| 服务设施 | 咨询电话 | 咨询电话 / 投诉电话 / 运营单位 | 有 |
| 游玩咨询 | 景区介绍 | 景区等级 / 面积 / 特色 / 景区类型 | 有 |
| 游玩咨询 | 游玩建议 | 建议游玩时长 / 必看景点 / 最佳季节 / 带孩子或老人怎么玩 | 有 |
| 游玩咨询 | 景点讲解 | 来历 / 历史故事 / 建筑特点 | 有 |
| 多意图复合 | 2 个诉求 | 横跨上面各类，按原文顺序拆为意图 1、2 | 有 |
| 多意图复合 | 3 个诉求 | 横跨上面各类，按原文顺序拆为意图 1、2、3 | 有 |
| 多意图复合 | 多意图超限 | 超过 3 个诉求，保留前 3 个，其余丢弃 | 有 |
| 投诉建议 | 投诉 | 服务态度 / 设施问题 / 人员问题 / 卫生问题 | 有 |
| 投诉建议 | 建议 | 设施增设 / 服务改进 | 有 |
| 无业务意图 | 纯情绪 | 抱怨、发泄，没有具体诉求 | 有 |
| 无业务意图 | 催单 | 催促回复 | 有 |
| 无业务意图 | 辱骂 | 辱骂客服或景区 | 有 |
| 无业务意图 | 闲聊 | 天气、寒暄、问是不是机器人、夸景区（进训练集：客服自然接话后引回服务） | 有 |

⑤ 按一级 / 二级意图分类统计（只统计 `source` 里带 `intent_class` 的新数据；老数据用导出的会话表 CSV 的 `intent_level1 / intent_level2` 列）：

```sql
SELECT COALESCE(JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.intent_class.level1')), '（老数据，见导出 CSV）') AS 一级分类,
       JSON_UNQUOTE(JSON_EXTRACT(t.source, '$.intent_class.level2'))                            AS 二级分类,
       COUNT(*)                                                                                AS 会话数,
       ROUND(COUNT(*) * 100 / SUM(COUNT(*)) OVER (), 2)                                        AS 占比
FROM dwd_cus_cs_session_di s
JOIN dwd_cus_cs_session_turn_di t
  ON t.session_id = s.session_id AND t.travel_date = s.travel_date AND t.turn_no = 1
GROUP BY 1, 2
ORDER BY 1, 会话数 DESC;
```

### 3. 讲解内容评价 / 个性化讲解（同上入口；`GET /api/gd/export?task=eval|narr`）

- 单表查询，`record_json` 就是完整样本；条件：城市、景区、质检（`needs_review`）、结论（`verdict`，只对评价）、生成日期、样本 ID。
- 格式：

| 格式 | 讲解内容评价 | 个性化讲解 |
|---|---|---|
| 标注交付 L1 JSONL | `eval_task_id poi kb_entry guide_clip` | `request_id scene request_time poi sub_poi_knowledge visitor_profile task_params` |
| 溯源 sidecar JSONL | `eval_task_id eval_result source` | `request_id reference_narration source` |
| 完整 JSONL / JSON / CSV | `record_json` 全部（CSV 是表的各列 + `record_json`） | 同左 |
| 标准 JSON / 微调样本（`std_jsonl` / `sft_jsonl` / `swift_jsonl`） | 思维链表 `ge_label`，按 `eval_task_id` 取 | 思维链表 `nar_label`，按 `request_id` 取 |

口径同客服对话：没有思维链的跳过，微调样本只出 `needs_review = 0` 的。

### 4. 景区核对结果（核对面板「导出」；`GET /api/export.csv`）

- 景区表里写过 `ctrip_poi_info` 的景区，每个一行：`scenic_id scenic_name city_name approval kept_qty ctrip_poi_id_list ctrip_poi_name_list ctrip_poi_info note`（列表用 `|` 分隔）。

### 5. 数据修正（`python run.py fix`）

- 读交付数据目录（`paths.delivery_dir`）下客户交付的文件，结果写到 `out/` 目录的文件里，**不读写数据库**。

## 四、参考资料入库

```bash
cd tools/ctrip_poi_review
python run.py import-ref --dry-run        # 只读文件、校验（主键不重复、必填不为空、不超长）、报条数，不连库
python run.py import-ref                  # 全部：建表（已有不动）+ 写入，同主键的更新，可重复跑
python run.py import-ref --only cs,guide  # 只导这几组：cs guide redqa woz
python run.py import-ref --replace        # 先删掉本次文件涉及的批次再写（文件里删掉的行库里也删），不影响别的批次
python run.py import-ref --print-ddl      # 打印建表语句（= schema_ref.sql）
```

- 连接同工作台（`config.yaml` 的 `mysql` 段）。
- 每张表一个事务；写完按批次（`travel_date` / 采集批次 / split / 数据集）核对库里条数和文件一致，不一致整表回滚。
- 「批次」用来界定 `--replace` 删哪些：客服对话包按 `travel_date`，讲解包按 `collect_batch_id + travel_date`，RedAttractionQA 按 split，WOZ 按数据集。
- 讲解包读的是 `data/guide/*/data_all/`（三个批次合并的全量），用讲解包自带脚本的读取和校验逻辑（类型、枚举、关联完整性）。
- 客户景区表不在这里，用 `python run.py import-scenic`。
- 工作台生成时目前仍读 `data/` 下的文件；入库是为了在库里查询、关联生成样本做溯源。
