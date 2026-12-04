# NAR 智能叙事与个性化讲解（nar_label）

按游客画像和子景点知识库写一段个性化讲解。纯文本任务：没有媒体，感知为空，证据全部引用 raw / knowledge / rule。样例：`examples/NAR.json`（亲子家庭 → 亲子趣味型，234 字 / 上限 300）。

## 输入

- **raw**：`request_id, scene, request_time`；`poi{poi_id, poi_name, scenic_id, sub_poi_id, sub_poi_name, province, city, district}`；`sub_poi_knowledge{kb_id, kb_version, facts[{attr, value}], taboos, visit_rules}`；`visitor_profile`、`task_params`。主键 `request_id`。
- `visitor_profile`、`task_params` 是**客户字典原样的中文 key**，不改名：如 `visitor_profile.出游客群名称`、`visitor_profile.同行儿童数`、`visitor_profile.兴趣标签`、`task_params.字数上限`、`task_params.讲解风格`、`task_params.禁止事项`、`task_params.当前所处位置`。
- 知识证据：`{"type": "knowledge", "ref": "sub_poi_knowledge.facts[0].value", "quote": "…"}`。

## 五步

| 阶段 | 写什么 |
|---|---|
| 观察 | 读画像（出游客群、同行结构、兴趣）、知识库、禁忌、当前位置 |
| 提取 | 推出讲解风格：指定了风格按指定；没指定时出游客群优先于兴趣标签 |
| 对照 | 逐个知识点判断用不用：和当前游客、当前位置相关的用 |
| 排除 | 舍弃无关 / 太抽象的知识点并写原因；排除知识库外的内容和禁忌内容 |
| 结论 | 成稿、字数核对（不超过上限） |

## output

| 字段 | 取值 |
|---|---|
| `style` | 讲解风格，如 亲子趣味型 / 舒缓细致型 / 知识讲解型 |
| `style_basis` | 风格依据：画像哪个字段推出（如「P1：出游客群 = 亲子家庭，优先于兴趣标签」） |
| `used_facts[]` | 用到的知识点名（`facts[].attr`） |
| `dropped_facts[]` | 没用上的知识点 `{attr, why}`；`used_facts` 以外的知识点都要列，attr 必须是知识库里的 |
| `text` | 讲解正文 |
| `char_count` | 正文字数（不算空白） |
| `char_limit` | = `task_params.字数上限` |

风格对应（出游客群优先）：亲子家庭 → 亲子趣味型；银发出游 → 舒缓细致型；研学学生 → 知识讲解型；`task_params.讲解风格` 有值时按指定风格。

## 规则

讲解规则以客户文档为准。推理里引用时 `ref` 用 `NAR-风格(P1)`、`NAR-知识`、`NAR-篇幅` 这类编号（见样例）。操作上：知识只能来自知识库，宁可讲得薄、不可讲得假，不编数字、不讲野史；遵守 `taboos` 和 `task_params.禁止事项`；`visit_rules` 里的参观提醒可以讲；篇幅是硬约束。

## 常见退回

- 正文出现知识库里没有的数字、年代、传说。
- 超字数，或 `char_count` 和正文实际字数对不上（validate 会查，篇幅是硬约束）。
- `style_basis` 没写，或拿兴趣标签压过了出游客群。
- `dropped_facts` 漏列，或写了知识库里不存在的知识点。
- 有推销、绝对化表述（「最」「第一」）。
