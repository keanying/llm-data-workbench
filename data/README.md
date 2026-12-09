# data/：参考资料与交付数据（随仓库提交）

这里的数据都是公开渠道获取的，**随仓库提交**：克隆下来就能用，不用再从 `hq_data` 拷。目录位置在 `config.yaml` 的 `paths` 段可改：
`paths.data_dir`（默认 `data/`）放参考资料，`paths.delivery_dir`（默认 `data/delivery/`）放客户交付数据。

来源是原仓库 `hq_data`：`tools/ctrip_poi_review/data/*` → `data/`，`tools/q_data/*` → `data/delivery/`（压缩包原样放，不用解压）。
新环境 `python run.py ensure-tables` 一次把缺的表建好、数据写进去（参考资料、客户景区表、携程主档、交付数据），或者在工作台「数据地图」点「补齐缺的表」。

```
data/
├── scenic/pft_ai_dim_prd_scenic_base_yr_f.csv   客户景区表（17,167 个景区）。新库启动时 run.py 会自动建表导入；也可 python run.py import-scenic
├── cs_package/                                  文旅客服对话包：对话（一通一行 / 逐轮）、七城携程景点主档、说明 / 字段对照 / DDL
├── guide/景区讲解内容_合并_3165条/                景区讲解包：六表（data_all/）+ 合并宽表 + 采集说明
├── redqa/                                       RedAttractionQA train / validation / test
├── woz/                                         RiSAWOZ / CrossWOZ train 里提取的景点对话（python run.py cs-sources export-refs 重新提取）
├── ticket/dim_prd_scenic_ctrip_ticket_price_f_*.csv  全国景区基础信息与携程实时门票价格及主页详情（17,168 个景区）。python run.py import-ticket-price 入库；客服扩写、GE / NAR 用
├── qa/ods_opr_scenic_qa_detail_di_*.zip          景区用户问答明细（携程问答，5,894 个景区、19.6 万提问 / 44.6 万回答；zip 里一个 CSV）。python run.py import-scenic-qa 入库
└── delivery/                                    客户交付数据：客服会话 / 个性化讲解 / 讲解内容评价 / 游客反馈情感 / 景区景点图片（zip、json、csv）
```

| 谁用 | 读哪里 |
|---|---|
| 训练数据生成（客服对话改写 / 扩展、讲解评价 / 个性化讲解） | `cs_package/`、`scenic/`、`guide/`、`redqa/`、`woz/`；工作台「训练数据」页的资料目录留空就用 `paths.data_dir` |
| AI 标注 · 景点图像识别 | MySQL 交付图片，或 `delivery/景区景点图片.zip`；候选景区池读 MySQL 客户景区表，连不上时读 `scenic/` 的 CSV |
| 已交付数据修正（`python run.py fix`） | `delivery/客服会话.*`、`delivery/个性化讲解.*`（优先用解压出来的 json / csv，没有就读 zip） |
| 参考资料入库（`python run.py import-ref`） | `cs_package/`、`guide/`、`redqa/`、`woz/` |
| 交付数据入库（`python run.py import-delivery`，「原始语料」里看） | `delivery/` 的五个压缩包 → 客服会话 / 逐轮、GE / NAR 样本、客户评论表、景点图片交付表 |
| 补表补数据（`python run.py ensure-tables`、数据地图「补齐缺的表」、迁移时源库没有的表） | 以上全部 |

**许可**：RiSAWOZ、CrossWOZ、RedAttractionQA 是公开研究数据集；讲解包依据公开资料整理（未确认完整转载授权）。用于商用训练数据前请确认各自的许可。
