# llm-data-workbench

文旅大模型训练数据工作台：景区 ↔ 携程 POI 核对、点评图片采集、训练数据生成（智能客服对话、讲解内容评价、个性化讲解）、
AI 标注（带推理链的微调数据）、已交付数据修正。一个网页工作台 + 一组命令行，数据存 MySQL，大模型用火山方舟。

由 `hq_data/tools/ctrip_poi_review` 重构而来：按「配置 → 基础设施 → 数据访问 → 业务 → 接口 / 命令行」分层，
配置集中到 `config.yaml`，`python run.py` 一键启动。

## 快速开始

需要 Python 3.9+ 和 MySQL 8.0（或 MariaDB 10.6+）。

```bash
git clone https://github.com/keanying/llm-data-workbench.git
```

```bash
cd llm-data-workbench
```

1. 改 `config.yaml` 的 `mysql` 段（库要先建好：`CREATE DATABASE hq CHARACTER SET utf8mb4`）。密码、API Key 写进同目录新建的 `config.local.yaml`（不进 git）：

   ```yaml
   mysql:
     password: 你的密码
   llm:
     api_key: 你的方舟 API Key
   ```

2. 把数据放进 `data/`（见 [data/README.md](data/README.md)；只用核对 / 标注可以先不放）。
3. 启动：

   ```bash
   python run.py
   ```

   Windows 双击 `start.bat`，macOS / Linux 也可以 `./start.sh`。

`run.py` 依次做：检查 Python → 自动 `pip install` 缺的依赖 → 读配置 → 检查数据目录、模型 Key、MySQL 连接 →
新库没有客户景区表时从 `data/scenic/` 自动建表导入 → 没有浏览器时自动装 Playwright Chromium → 启动工作台并打开浏览器（默认 http://127.0.0.1:8800）。

## run.py

| 命令 | 作用 |
|---|---|
| `python run.py` | 一键启动工作台（= `serve`）；可直接跟服务参数，如 `python run.py --port 9000 --headless` |
| `python run.py check` | 只检查环境，不启动 |
| `python run.py config` | 打印生效的配置（密码、Key 打码）和每一层的来源 |
| `python run.py review run\|prefetch\|auto\|images\|export` | 景区 ↔ 携程 POI 核对、预搜索、自动审核、采集点评图片、导出 |
| `python run.py label img\|export` | AI 标注 · 景点图像识别；导出完整结构 / 微调样本 / 四张表 CSV |
| `python run.py cot check\|render\|clean\|new` | CoT 标注协议 v1.2（REC）：三层质检 / 渲染训练样本（inline / field）/ 输入清洗 / 空白骨架 |
| `python run.py cs-rewrite` / `cs-expand` / `guide` | 训练数据：客服对话改写 / 按景区数据扩展 / 讲解评价与个性化讲解（默认每条附带多模态思维链，`--no-cot` 关掉） |
| `python run.py cot-fill --ds cs\|eval\|narr` | 已生成、还没有思维链的客服 / 讲解数据补写多模态思维链（存思维链表 `dwd_ai_cot_label_di`） |
| `python run.py fix` | 已交付数据修正（客服会话 / 个性化讲解） |
| `python run.py import-scenic` / `import-master` / `import-candidates` / `import-ref` / `import-ticket-price` / `import-scenic-qa` | 导入客户景区表 / 携程主档 / 离线候选 / 参考资料 / 景区携程票价与主页详情（`data/ticket/`，客服扩写和 GE / NAR 用）/ 景区用户问答明细（`data/qa/`） |
| `python run.py import-delivery` | 前身项目的交付数据（`data/delivery/` 的客服会话 / 个性化讲解 / 讲解内容评价 / 游客反馈情感 / 景区景点图片）入库，「原始语料」里可翻看 |
| `python run.py ensure-tables` | 补齐工作台的表：缺的按项目建表语句建（表 / 字段注释齐全），空表从 `data/` 补数据；`--comments` 把已有表的注释同步成项目的 |
| `python run.py schema-sql` | 重新生成 `sql/schema.sql`、`sql/schema_ref.sql`（39 张表的建表语句，注释统一取 `workbench/repositories/table_docs.py`；`--check` 只检查） |
| `python run.py field-guide` | 字段手册导出成单个 HTML（`docs/字段手册.html`，离线双击可看；工作台「字段手册」页右上角也能下载） |
| `python run.py migrate --to mysql://用户@主机:端口/库名` | 数据库迁移：把现有库的表和数据迁到另一个 MySQL 实例 / 库（自动建库建表、分批推数、核对行数、可断点续推；先加 `--dry-run` 看看）；工作台「数据地图」页可选数据源点着迁） |
| `python run.py dump-page` / `cs-sources` | 抓携程页面结构 / 提取 WOZ 景点对话 |

每个命令 `-h` 看参数。全局选项放在命令前面：`--config 别的配置.yaml`、`--no-install`（缺依赖只提示不安装）、`--no-browser`（不自动打开浏览器）。
各功能的详细用法见 [docs/功能手册.md](docs/功能手册.md)。

## 配置

全部配置项在 [`config.yaml`](config.yaml)（有注释），按段分：

| 段 | 内容 |
|---|---|
| `server` | 监听地址、端口、启动后是否打开浏览器 |
| `mysql` | 数据库连接 |
| `llm` | 大模型：接口地址、API Key、默认模型、**看图模型 `vision_model`**、超时、深度思考、联网搜索 |
| `poi_review` | 核对：AI 辅助开关 / 模式 / 置信度、只核对哪些城市 |
| `browser` | 服务端浏览器：本机 Chrome / Edge、无界面、浏览器目录、搜索间隔 |
| `paths` | 参考资料、交付数据、输出、日志、调试目录（相对路径按 config.yaml 所在目录） |
| `tables` / `scenic_table` | 所有表名（含思维链表 `tables.cot_label`）；客户景区表的结果字段、审核字段、字段名映射 |
| `ods` / `synth` / `data_fix` | 交付表坐标与分区、生成参数、数据修正的联网开关 |

**优先级**（后面覆盖前面）：代码里的默认值 → `config.yaml` → `config.local.yaml` → 环境变量（`MYSQL_PASSWORD`、`ARK_API_KEY` 等，
旧版的环境变量名都还能用，对照见 `workbench/config.py` 的 `ENV_MAP`）。

工作台「设置 → AI 判断」页面上改过的项存在数据库（`hq_app_settings`），优先于 `config.yaml`；**没在页面改过的项跟着 `config.yaml` 走**
（和默认值一样的不存库）。看图标注用的模型：页面上单独填的 > `llm.vision_model` > 设置页的模型。

## 断点续跑（生成水印）

客服对话（改写 / 扩展）、讲解内容评价、个性化讲解、AI 标注都按「生成单元」产出样本（同一份资料的第几版）。每条样本写进 MySQL 后，
紧接着在水印表 `gen_watermark` 记一行「这个单元已完成」，样本的 `source.watermark` 里也带着同一个标记（数据集、单元 key、任务 run_id）。

- **中途停掉再开始**：以水印表为准跳过已完成的单元，接着跑，不会重复调用模型；换电脑、换目录、清了 `out/` 也一样（以前的进度只记在本机 `out/` 下的文件里）。
- **样本 ID 由单元算出**：同一单元万一重跑也是覆盖，库里不会多出一条。
- **第一次用 / 换了库**：会按库里已有的样本和本机进度文件自动补水印。
- **清理数据**会同步去掉水印，被清掉的单元下次会重新生成。
- 页面上「AI 标注」任务详情显示每个数据集已完成多少；接口 `GET /api/watermark`。

| 数据集 | 生成单元 key |
|---|---|
| cs_rewrite 客服对话（改写） | 原始对话ID\|版本 |
| cs_expand 客服对话（扩展） | 景区ID\|主题\|版本 |
| guide_eval / guide_narr 讲解评价 / 个性化讲解 | 知识单元ID\|版本 |
| img_label AI 标注 · 景点图像识别 | label_task_id |

## 标注输出标准（多模态思维链）

七个数据集（景点图像识别、智能客服、讲解内容评价、个性化讲解、评价情感、票务组合推荐、票务动态定价）用同一套结构 `ai-label/2.0`：

- `raw` 原样放 L1 原始记录（字段与交付表 / 原始数据字典一致，Schema 按数据集锁定，不改名不压平）；`prelabel` 是平台注入的候选 / 预标；
- `media` 用路径指向 raw 里的图片、语音、录音转写、客服卡片（`image_url`、`turns[2].text`、`guide_clip.asr_text`）；
- `perception` 感知层：逐个媒体写看到 / 听到的，图片带 bbox（0~1000），转写 / 卡片带字符区间；
- `reasoning` 固定 5 步（观察 → 提取 → 对照 → 排除 → 结论），证据引用感知编号或 raw 路径 + 原文；`output` 英文 key；
- 整条样本是纯对象，导出微调样本时才序列化（think / reasoning_content / ms-swift 三种）；推理渲染成 `【① 步骤名】` + `依据：` 行，结果包在 `<answer>` 里。
- 票务组合推荐（REC）按客户确认的 [文旅 CoT 数据标注协议 v1.2](docs/CoT标注协议v1.2.md)：逐项判定 `items`、四维评分 `calc`，三层质检、inline / field 渲染（`python run.py cot check|render|clean|new`），样本在 `docs/样例/cot/`。标注团队用的 skill（协议 + 独立脚本，修订 1.2.1）在 `docs/skill/`，和工作台同一套规则。

### 给客户同事用的标注 skill（七个数据集）

`docs/skill/wenlv-ai-label/`（打包好的 `docs/skill/wenlv-ai-label.skill`）：按上面的 ai-label/2.0 标准标注七个数据集，不装工作台，只要 Python + `jsonschema`。

- `SKILL.md` 流程与必守规则；`references/` 通用说明、七个数据集各一份（输入、五步写什么、output、常见退回）、码表、REC 协议全文；`examples/` 15 条样例和渲染好的微调样本。规则条款以客户《标注规则》原文为准，skill 里只写操作口径和条款编号。
- `scripts/`：`new_sample.py` 生成骨架、`fill_char.py` 按原文补字符区间、`validate.py` 质检、`render.py` 导出微调样本、`rec_protocol.py` REC 协议格式工具。
- 校验和渲染代码不另写：`python docs/skill/build_wenlv_skill.py` 从工作台复制 `standard.py` / `cot.py` / `cs_intents.py`（只改导入和路径）、Schema、样例，生成码表，并重新打包两个 `.skill`。**改了规则、Schema、样例后跑一次**；`tests/test_skill.py` 会检查是否同步，也会在隔离环境里跑一遍所有脚本。
- `docs/skill/cot-annotation-protocol/` 只管 REC 的协议格式（标注样本 / 训练样本），其余六类的 draft 模板不用于开标。

### 生成数据附带多模态思维链

客服对话（改写 / 扩展）、讲解内容评价、个性化讲解生成时，默认每条再调一次模型，按标注规则写「感知 + 五步推理」，组装成上面的 ai-label/2.0 标准 JSON
（`workbench/services/labeling/cot_gen.py`）。答案在生成时已经定了（客服的一级 / 二级意图、评价的问题清单与评分、参考讲解词），模型只负责写出得到这个答案的推理：

- 感知的字符区间由程序按模型摘的原文在转写 / 卡片里定位；组装后跑 `standard.validate` + 与生成答案的一致性检查，不通过的带着问题清单重写一次，仍不通过的照样保存、标「需复核」。
- 结果存思维链表 `dwd_ai_cot_label_di`（`dataset + record_id` 一行，`std_json` 是完整标准 JSON；表名在 `config.yaml` 的 `tables.cot_label`，自动建）；命令行不写库时写批次目录的 `cot_std.jsonl`，「写入 MySQL」时一起补写。生成记录本身的表不动。
- 导出（AI 标注 → 标注结果）多五种格式：`std_jsonl` 标准 JSON、`sft_jsonl` 微调样本（`<think>` + `<answer>`）、`swift_jsonl` ms-swift / LLaMA-Factory、`sharegpt_jsonl` ShareGPT、`alpaca_jsonl` Alpaca（后两种 LLaMA-Factory 直接读）。没有思维链的记录不出；需复核的只进标准 JSON，不进微调样本。
- 工作台的标注任务固定附带；命令行加 `--no-cot` 可关掉。工作台上「AI 标注 → 新建标注任务 → 给已有数据补写 / 复查思维链」等同下面的 `cot-fill`。之前生成的数据用 `python run.py cot-fill --ds cs|eval|narr --limit 200 --workers 4` 补写（`--redo` 连已有的一起重写，`--scenic` / `--sid` 只补一部分）；按客户《标注规则 T1-T4》适配口径后，用 `--recheck` 只重写不符合当前口径的（`--dry-run` 先看条数），适配内容和待客户确认项见 [docs/客户口径待确认.md](docs/客户口径待确认.md)。
- 清理数据时同步删对应的思维链。票务组合推荐（REC）还没有生成流程，不在补写范围。

详见 [功能手册 §17](docs/功能手册.md#17-生成数据附带多模态思维链客服对话--讲解评价--个性化讲解)、[数据表与导出 SQL](docs/数据表与导出SQL.md)。

`standard.validate()` 校验 Schema 和多模态规则 MM1~MM7（媒体全覆盖、定位合法、证据可回查、先看再想、感知不认名字……）。
说明见 [docs/标注输出标准.md](docs/标注输出标准.md)，Schema 在 `docs/schema/ai_label.schema.json`，样例（15 条，七个数据集，含图片 / 语音 / 录音转写 / 卡片 / 纯文本 / 结构化）在
`docs/样例/标准JSON_七个数据集.json`，用 `python docs/样例/build_standard_samples.py` 重新生成并校验。

**数据地图**在工作台左侧栏「数据地图」页（`#/dmap`）：工作台用到的全部 39 张 MySQL 表（`config.yaml` 的 `tables` 段 27 张 + `import-ref` 建的参考资料 12 张）按用途分组，看每张表在不在、行数、大小，点开看字段、索引、DDL、阅览数据；勾选表迁到别的数据源（源库没有的表在目标库按项目建表语句建、从 `data/` 补数据）；「补齐缺的表」「同步注释」一键建表补数、统一注释。数据源在「设置 → 数据源」维护（可加多个，密码只存不回显）。见功能手册 §19。

**字段手册**在工作台左侧栏「字段手册」页（`#/guide`）：七个数据集逐条样例的完整 JSON，鼠标移到字段上看解释（类型、必填、取值、说明、引用了谁 / 被谁引用），移到左侧连线上看引用含义（媒体索引、感知 → 媒体、字符区间 → 原文、推理证据 → 感知 / raw / 候选、输出 → 输入、隐藏字段）。数据来自 `GET /api/label/field-guide`（`workbench/services/labeling/field_guide.py`）。单页离线版：[`docs/字段手册.html`](docs/字段手册.html)（`python run.py field-guide` 重新生成；样例或字段说明改了要重新生成一次）。

## 项目结构

```
llm-data-workbench/
├── run.py                  一键启动 / 命令入口
├── config.yaml             全局配置（不含密码；本机私密配置放 config.local.yaml）
├── start.bat / start.sh    双击启动
├── requirements.txt
├── workbench/
│   ├── config.py           配置层：读 config.yaml → config.local.yaml → 环境变量，全项目只从这里取配置
│   ├── core/               基础设施层（只依赖 config）
│   │   ├── db.py             MySQL 连接、游标、标识符转义
│   │   ├── llm.py            大模型调用（方舟 Responses API，支持图片）、JSON 修复、调用日志、配置合并
│   │   └── geo.py            坐标距离、GCJ02 → WGS84
│   ├── repositories/       数据访问层（只写 SQL，依赖 core）
│   │   ├── schema.py         表名、字段映射、建表语句
│   │   ├── scenic.py         客户景区表、核对状态、搜索 / 地址 / AI 缓存
│   │   ├── image.py          点评图片、采集进度、交付表同步与导出
│   │   ├── settings.py       工作台设置（hq_app_settings）
│   │   ├── watermark.py      生成水印：已完成的生成单元（断点续跑）
│   │   ├── cot_store.py      思维链表：生成数据的多模态思维链（标准 JSON）
│   │   ├── stats.py          总览统计
│   │   └── migrations.py     启动自检、建表、历史数据升级
│   ├── services/           业务层（依赖 repositories / core）
│   │   ├── poi/              核对：浏览器搜索（review）、规则比对（match）、AI 判断（judge）、点评图片采集（crawler）
│   │   ├── synth/            训练数据生成：客服对话改写 / 扩展、讲解评价 / 个性化讲解、外部资料、样本查询（/api/td）
│   │   ├── labeling/         AI 标注：标注任务流程（label_tasks）、景点图像识别（img_label）、评价情感（sen_label，读客户评论表并写回；码表 sen_codes）、标准 JSON（standard）、生成数据的思维链（cot_gen）、REC 协议（cot）、原始语料阅览（corpus）
│   │   ├── fix/              已交付数据修正、清理
│   │   ├── ops/              运维：数据库迁移（db_migrate）、数据地图与数据源（datamap）、建表语句（table_ddl）、补表补数据 / 同步注释（table_sync）
│   │   └── importers/        导入：景区表、携程主档、离线候选、参考资料
│   ├── api/                接口层（依赖 services）
│   │   ├── app.py            FastAPI 装配、页面与静态文件、启动参数
│   │   ├── service.py        运行时状态：后台任务、浏览器、任务队列、边核对边采集
│   │   └── routes/           review / images / jobs / synth / label / settings / datamap，每个模块一个 register(app, svc)
│   ├── cli.py              命令登记：run.py 的子命令 → 业务模块入口
│   └── web/                前端（React + Semi Design 本地副本，无需构建）与核对面板 panel.js
├── tests/                  规则测试、结构测试（不连库、不调模型）
├── sql/                    建表语句、导出 SQL
├── docs/                   功能手册、数据表与导出 SQL、数据规则、样例（docs/样例）
└── data/                   数据（参考资料、客户景区表、交付数据，随仓库提交，见 data/README.md）
```

**分层规则**：上层可以调用下层，下层不能 import 上层（config ← core ← repositories ← services ← api ← cli）。
`tests/test_structure.py` 会检查所有 import，违反就测试失败。

加新功能放哪：新的 AI 标注任务（客服对话 / 讲解评价 / 情感 / 个性化讲解）→ `services/labeling/` 加一个模块，表名进 `config.yaml` 的 `tables`，
接口进 `api/routes/label.py`，命令进 `cli.py`；新表的 SQL 只写在 repositories 或该业务模块里。

## 开发

```bash
python -m pytest -q tests
```

测试不需要数据库和模型 Key：覆盖配置分层、所有模块能导入、层间依赖方向、命令和接口都挂上、AI 标注的候选 / 规则检查 / 四表组装 / 微调样本、
标准 JSON 校验、REC 协议，以及生成数据的思维链（`tests/test_cot_gen.py`：用 docs/样例 的人工样例当假模型回复，覆盖骨架、提示词、组装与定位、重写 / 需复核 / 失败、
导出格式、思维链表读写、`cot-fill` 补写）。
`tests/test_skill.py` 检查给客户同事的 skill 和工作台同步，并在隔离环境（不带工作台路径）里跑它的全部脚本。

## 安全

- 仓库已设为私有，但 `config.yaml` 里仍不要写密码和 Key，用 `config.local.yaml`（已在 `.gitignore`）或环境变量。
- `out/`、`logs/`、浏览器目录不进仓库；`data/` 的数据是公开渠道获取的，随仓库提交。
- 设置页里填的 API Key 以明文存在数据库表 `hq_app_settings`，数据库账号权限请自己把控。
