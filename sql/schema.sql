-- 工作台用到的表（config.yaml tables 段，共 26 张）的建表语句，表 / 字段注释取 workbench/repositories/table_docs.py。
-- 由 python run.py schema-sql 生成，别手改；参考资料表见 schema_ref.sql。表名是默认名，config.yaml 改了表名以配置为准。

-- ================================================================ 客户的表：客户提供的表：客户库里以客户的表为准；新环境 / 新库没有时数据地图「补齐缺的表」按这里建
CREATE TABLE IF NOT EXISTS pft_ai_dim_prd_scenic_base_yr_f (
  scenic_id VARCHAR(64) NOT NULL COMMENT '景区ID，主键，如 PFTSCA01000001',
  scenic_name VARCHAR(255) NULL COMMENT '景区名称',
  scenic_alias VARCHAR(500) NULL COMMENT '景区别名，多值用逗号分隔',
  scenic_name_en VARCHAR(255) NULL COMMENT '景区英文名称',
  scenic_appid VARCHAR(64) NULL COMMENT '景区在客户平台的应用ID',
  country_name VARCHAR(32) NULL COMMENT '国家',
  province_name VARCHAR(64) NULL COMMENT '省份',
  city_name VARCHAR(64) NULL COMMENT '城市',
  district_name VARCHAR(64) NULL COMMENT '区县',
  scenic_address VARCHAR(500) NULL COMMENT '景区地址',
  scenic_lng VARCHAR(32) NULL COMMENT '景区经度（GCJ02）',
  scenic_lat VARCHAR(32) NULL COMMENT '景区纬度（GCJ02）',
  scenic_area_mu VARCHAR(32) NULL COMMENT '景区面积（亩）',
  scenic_mountain_river VARCHAR(255) NULL COMMENT '所属山系 / 水系',
  scenic_grade_level VARCHAR(8) NULL COMMENT '景区等级：5A / 4A / 3A / 2A / 1A，空 = 无等级',
  scenic_grade_announce_no VARCHAR(255) NULL COMMENT '等级评定公告文号',
  scenic_grade_first_time VARCHAR(32) NULL COMMENT '首次评定等级时间',
  scenic_grade_review_time VARCHAR(32) NULL COMMENT '最近一次等级复核时间',
  scenic_heritage_cert VARCHAR(500) NULL COMMENT '文保 / 遗产认定，多值用逗号分隔',
  scenic_national_title VARCHAR(500) NULL COMMENT '国家级称号，多值用逗号分隔',
  scenic_operator_name VARCHAR(255) NULL COMMENT '运营单位',
  scenic_superior_dept VARCHAR(255) NULL COMMENT '上级主管部门',
  scenic_tel_consult VARCHAR(255) NULL COMMENT '咨询电话',
  scenic_tel_complaint VARCHAR(255) NULL COMMENT '投诉电话',
  scenic_tel_emergency VARCHAR(255) NULL COMMENT '紧急救援电话',
  scenic_website_url VARCHAR(1000) NULL COMMENT '官网链接（JSON：link / 名称）',
  scenic_official_appid VARCHAR(255) NULL COMMENT '官方公众号 / 小程序名称',
  is_free_flag VARCHAR(8) NULL COMMENT '是否免费开放：0-否 1-是',
  ticket_adult_weekday_amt VARCHAR(32) NULL COMMENT '成人票平日价（元）',
  ticket_adult_peak_amt VARCHAR(32) NULL COMMENT '成人票旺季价（元）',
  ticket_adult_low_amt VARCHAR(32) NULL COMMENT '成人票淡季价（元）',
  ticket_preferential_amt VARCHAR(32) NULL COMMENT '优惠票价（元）',
  ticket_transit_amt VARCHAR(32) NULL COMMENT '景区交通票价（元，如观光车 / 索道）',
  ticket_combo_amt VARCHAR(32) NULL COMMENT '联票价（元）',
  ticket_advance_days_qty VARCHAR(16) NULL COMMENT '最多提前几天预约购票',
  has_online_ticket_flag VARCHAR(8) NULL COMMENT '是否支持线上购票：0-否 1-是',
  open_status_type VARCHAR(32) NULL COMMENT '开放状态：all-全年开放 等',
  open_time_peak VARCHAR(32) NULL COMMENT '旺季开门时间',
  close_time_peak VARCHAR(32) NULL COMMENT '旺季关门时间',
  open_time_low VARCHAR(32) NULL COMMENT '淡季开门时间',
  close_time_low VARCHAR(32) NULL COMMENT '淡季关门时间',
  last_entry_time VARCHAR(64) NULL COMMENT '最晚入园时间',
  special_open_rule_desc TEXT NULL COMMENT '特殊开放规则说明',
  suggest_duration_desc VARCHAR(255) NULL COMMENT '建议游玩时长',
  best_season_desc VARCHAR(500) NULL COMMENT '最佳游览季节',
  scenic_main_type VARCHAR(64) NULL COMMENT '景区主类型（如 城市休闲、自然景观）',
  scenic_sub_type VARCHAR(64) NULL COMMENT '景区子类型（如 超高层观光厅型）',
  scenic_feature_tags VARCHAR(500) NULL COMMENT '景区特色标签，多值用逗号分隔',
  scenic_desc TEXT NULL COMMENT '景区简介',
  scenic_core_spots VARCHAR(1000) NULL COMMENT '核心景点，多值用逗号分隔',
  daily_capacity_max_qty VARCHAR(32) NULL COMMENT '日最大承载量（人次）',
  instant_capacity_max_qty VARCHAR(32) NULL COMMENT '瞬时最大承载量（人）',
  last_year_visitor_qty VARCHAR(32) NULL COMMENT '上年接待游客量（万人次）',
  has_parking_flag VARCHAR(8) NULL COMMENT '是否有停车场：0-否 1-是',
  parking_space_qty VARCHAR(32) NULL COMMENT '停车位数',
  has_guide_flag VARCHAR(8) NULL COMMENT '是否提供讲解服务：0-否 1-是',
  guide_language_type VARCHAR(255) NULL COMMENT '讲解语种，多值用逗号分隔',
  create_time VARCHAR(32) NULL COMMENT '客户平台创建时间',
  update_time VARCHAR(32) NULL COMMENT '客户平台更新时间',
  travel_date VARCHAR(16) NULL COMMENT '分区字段：数据日期，格式 YYYYMMDD',
  ctrip_poi_info LONGTEXT NULL COMMENT '核对结果（工作台写）：保留的携程 POI 列表 JSON [{poiId, poiName, poiUri, addr, lat, lon}]（GCJ02）；空 = 未核对，[] = 核对过无匹配',
  approval TINYINT NOT NULL DEFAULT 0 COMMENT '审核状态（工作台写）：1-已审核 0-未审核',
  PRIMARY KEY (scenic_id),
  KEY idx_city (city_name)
) DEFAULT CHARSET=utf8mb4 COMMENT='客户景区主数据（一行一个景区，客户提供；工作台只读，核对结果写 ctrip_poi_info / approval 两列）';

CREATE TABLE IF NOT EXISTS ods_prd_poi_image_di (
  record_id VARCHAR(64) NOT NULL COMMENT '记录ID：img_<景区ID>_<image_id>，同一景区同一张图永远相同',
  poi_id BIGINT NULL COMMENT '携程 poiId',
  poi_name VARCHAR(255) NULL COMMENT '携程 POI 名称',
  scenic_id VARCHAR(64) NOT NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  scenic_name VARCHAR(255) NULL COMMENT '客户景区名称',
  image_url VARCHAR(512) NOT NULL COMMENT '点评图片链接（W_640）',
  lon DOUBLE NULL COMMENT '景区经度（WGS84，由客户景区表 GCJ02 换算）',
  lat DOUBLE NULL COMMENT '景区纬度（WGS84）',
  province VARCHAR(64) NULL COMMENT '省份',
  city VARCHAR(64) NULL COMMENT '城市',
  district VARCHAR(64) NULL COMMENT '区县',
  total_count BIGINT NULL COMMENT '该 POI 图片总数',
  review_id BIGINT NULL COMMENT '携程点评ID（commentId）',
  image_id BIGINT NULL COMMENT '图片ID：图片链接文件名的 sha1 前 16 位转十进制（取 63 位）',
  width INT NULL COMMENT '图片宽（像素）',
  height INT NULL COMMENT '图片高（像素）',
  collect_time DATETIME NULL COMMENT '采集时间',
  data_source VARCHAR(32) NULL COMMENT '数据来源：OTA-图片爬取',
  is_modified TINYINT NOT NULL DEFAULT 0 COMMENT '是否人工修改过：0-否 1-是',
  travel_date INT NOT NULL COMMENT '分区字段：采集日期，格式 YYYYMMDD',
  PRIMARY KEY (record_id, travel_date),
  KEY idx_scenic (scenic_id),
  KEY idx_poi (poi_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='景点图片交付表（客户的按天分区表）：工作台采到的携程点评图片同步写入，图片交付导出从这里读';

CREATE TABLE IF NOT EXISTS src_opinion_social_work_comment_di (
  id BIGINT NOT NULL AUTO_INCREMENT COMMENT '自增主键',
  scenic_id VARCHAR(64) NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  scenic_name VARCHAR(255) NULL COMMENT '客户景区名称',
  channel VARCHAR(32) NULL COMMENT '渠道：ctrip-携程 meituan-美团 douyin-抖音 等',
  work_id VARCHAR(64) NULL COMMENT '作品 / 帖子ID',
  comment_level VARCHAR(16) NULL COMMENT '评论层级：level_1-一级评论 level_2-回复',
  comment_parent_id VARCHAR(64) NULL COMMENT '上级评论ID（一级评论为空）',
  comment_id VARCHAR(64) NULL COMMENT '评论ID（渠道内唯一）',
  root_comment_id VARCHAR(64) NULL COMMENT '所属一级评论ID',
  commenter_id VARCHAR(64) NULL COMMENT '评论人ID（隐私：工作台不展示、不给模型）',
  commenter_name VARCHAR(128) NULL COMMENT '评论人昵称（隐私：工作台不展示、不给模型）',
  image_list TEXT NULL COMMENT '评论图片链接（JSON 数组）',
  video_list TEXT NULL COMMENT '评论视频链接（JSON 数组）',
  location VARCHAR(64) NULL COMMENT '评论人 IP 属地',
  content TEXT NULL COMMENT '评论正文',
  likes INT NULL COMMENT '点赞数',
  sub_comment_count INT NULL COMMENT '回复数',
  extra_content TEXT NULL COMMENT '渠道附加信息（JSON；头像、详情链接为隐私，工作台不展示）',
  publish_time DATETIME NULL COMMENT '评论发布时间',
  crawl_time DATETIME NULL COMMENT '采集时间',
  source_box VARCHAR(32) NULL COMMENT '采集盒子编号',
  mark_word_tags TEXT NULL COMMENT '客户已打的标记词（JSON 数组）',
  comment_uk CHAR(32) GENERATED ALWAYS AS (md5(concat_ws(char(31), scenic_id, channel, work_id, comment_id))) STORED COMMENT '评论唯一键（生成列）：md5(scenic_id␟channel␟work_id␟comment_id)，SEN 样本的 record_id',
  sentiment_label VARCHAR(8) NULL COMMENT 'AI 结果 · 整体情感：正向 / 中性 / 负向 / 无效（剔除的评论）',
  sentiment_score INT NULL COMMENT 'AI 结果 · 情感分：1 正向 / 0 中性 / -1 负向，无效为空',
  dimension_tags TEXT NULL COMMENT 'AI 结果 · 评价维度 JSON [{dim1, dim2, dim3, sentiment}]',
  entity_tags TEXT NULL COMMENT 'AI 结果 · 实体 JSON [{type, value, subtype}]',
  keyword_tags TEXT NULL COMMENT 'AI 结果 · 评价关键词 JSON 数组（逐字出自原文）',
  aggregation_keyword_tags TEXT NULL COMMENT 'AI 结果 · 归一化关键词 JSON 数组（去重）',
  attribution_details TEXT NULL COMMENT 'AI 结果 · 关键词归因 JSON [{word, reason}]，与 keyword_tags 一一对应',
  label_review_flag TINYINT NOT NULL DEFAULT 0 COMMENT '标注状态：0-未标注 4-AI 标注成功 6-AI 标注需人工复核；1/2/3/5-人工处理过（AI 不改）',
  PRIMARY KEY (id),
  UNIQUE KEY uk_comment (comment_uk),
  KEY idx_scenic (scenic_id),
  KEY idx_flag (label_review_flag)
) DEFAULT CHARSET=utf8mb4 COMMENT='客户社交媒体评论表（一行一条评论，客户采集）：SEN 情感标注直接读，结果写回 AI 结果列和 label_review_flag';

CREATE TABLE IF NOT EXISTS ods_opr_scenic_qa_detail_di (
  scenic_id VARCHAR(32) NOT NULL COMMENT '景区ID（关联 dim_prd_scenic_base_yr_f.scenic_id）',
  scenic_name VARCHAR(255) DEFAULT NULL COMMENT '景区名称',
  channel VARCHAR(20) NOT NULL COMMENT '渠道。枚举：weibo-微博,douyin-抖音,kuaishou-快手,xiaohongshu-小红书,ctrip-携程,tongcheng-同程',
  ask_url VARCHAR(255) DEFAULT NULL COMMENT '问答源链接（如 https://you.ctrip.com/asks/detail?askId=19177188；回答行也填所属提问的链接）',
  qa_id VARCHAR(64) NOT NULL COMMENT '问题ID（提问行与回答行均填所属问题的 askId，可直接按 scenic_id + qa_id 关联问题与全部回答）',
  an_id VARCHAR(64) NOT NULL DEFAULT '' COMMENT '回答ID（qa_type=question 时为空字符串；qa_type=answer 时为携程回答 replyId）',
  qa_type VARCHAR(16) NOT NULL COMMENT '问答类型。枚举：question-提问,answer-回答',
  qa_content TEXT DEFAULT NULL COMMENT '问答内容（清洗后的纯文本提问标题/正文或用户回答正文）',
  qa_time DATETIME DEFAULT NULL COMMENT '问答时间（提问或回答的实际发布时间，UTC+8）',
  create_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  update_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  travel_date DATE NOT NULL COMMENT '分区日期（取 qa_time 对应的 YYYY-MM-DD）',
  PRIMARY KEY (scenic_id, channel, qa_id, qa_type, an_id),
  KEY idx_qa_id (qa_id),
  KEY idx_scenic_qa (scenic_id, qa_id),
  KEY idx_travel_date (travel_date),
  KEY idx_scenic_date (scenic_id, travel_date),
  KEY idx_qa_time (qa_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='景区用户问答明细表（ODS层）：携程等渠道景区页的用户问答，一行一条提问或回答，按 travel_date（qa_time 的日期）增量；python run.py import-scenic-qa 导入。按 scenic_id + qa_id 取一个问题和它的全部回答，问 / 答用 qa_type 区分';

CREATE TABLE IF NOT EXISTS dwd_cus_cs_session_di (
  session_id VARCHAR(64) NOT NULL COMMENT '会话ID，如 cs_20260815_000231',
  channel VARCHAR(64) NULL COMMENT '咨询渠道，如 小程序-在线客服',
  visitor_id VARCHAR(64) NULL COMMENT '游客ID（合成）',
  scenic_id VARCHAR(64) NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  scenic_name VARCHAR(255) NULL COMMENT '客户景区名称',
  start_time DATETIME NULL COMMENT '会话开始时间',
  related_order_id VARCHAR(64) NULL COMMENT '关联订单号，没有为空',
  end_type VARCHAR(32) NULL COMMENT '结束方式：用户主动结束 / 客服结束 / 超时自动结束 / 静默离开 / 转人工后结束 / 用户不满中断',
  satisfaction_score TINYINT NULL COMMENT '满意度 1~5 分，空 = 未评价',
  session_duration_sec INT NULL COMMENT '会话时长（秒）',
  turn_cnt INT NULL COMMENT '轮次数（消息条数）',
  travel_date INT NOT NULL COMMENT '分区字段：会话日期（start_time 的日期），格式 YYYYMMDD',
  PRIMARY KEY (session_id, travel_date),
  KEY idx_scenic (scenic_id),
  KEY idx_date (travel_date)
) DEFAULT CHARSET=utf8mb4 COMMENT='智能客服对话（生成样本）：一行一通会话，CS 生成时写入，同一会话重跑覆盖';

CREATE TABLE IF NOT EXISTS dwd_cus_cs_session_turn_di (
  session_id VARCHAR(64) NOT NULL COMMENT '会话ID，对应 dwd_cus_cs_session_di.session_id',
  source MEDIUMTEXT NULL COMMENT '溯源 JSON：原始对话ID、景区、意图、生成方式 / 模型 / 版本、质检结果（needs_review、check_flags）',
  turn_no INT NOT NULL COMMENT '消息序号（从 1 开始）',
  role VARCHAR(16) NULL COMMENT '角色：user-游客 agent-客服',
  msg_type VARCHAR(16) NULL COMMENT '消息类型：text-文字 image-图片（内容是链接）voice-语音（内容是转写）card-卡片',
  msg_text TEXT NULL COMMENT '消息内容',
  agent_id VARCHAR(64) NULL COMMENT '客服工号（游客消息为空）',
  msg_ts DATETIME NULL COMMENT '消息时间（跨零点顺延到次日）',
  travel_date INT NOT NULL COMMENT '分区字段：会话日期，格式 YYYYMMDD',
  PRIMARY KEY (session_id, turn_no, travel_date)
) DEFAULT CHARSET=utf8mb4 COMMENT='智能客服对话（生成样本）：一行一条消息；source 是这通会话的生成信息（每轮存同一份）';


-- ================================================================ 景区核对：工作台自建：启动时自动建表，并把排序规则对齐客户景区表
CREATE TABLE IF NOT EXISTS scenic_ctrip_review_status (
  scenic_id VARCHAR(64) PRIMARY KEY COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  status VARCHAR(8) NOT NULL COMMENT '核对状态：done-已核对 skip-跳过',
  note VARCHAR(500) NULL COMMENT '核对备注（AI 审核的以「AI审核：」开头）',
  reviewer VARCHAR(64) NULL COMMENT '核对人',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间'
) DEFAULT CHARSET=utf8mb4 COMMENT='景区核对进度（一景区一行）';

CREATE TABLE IF NOT EXISTS scenic_ctrip_search_cache (
  keyword VARCHAR(255) PRIMARY KEY COMMENT '搜索关键词（景区名 / 别名 / 核心景点）',
  item_qty INT NULL COMMENT '结果条数',
  capture VARCHAR(16) NULL COMMENT '结果从哪读的：network-页面自身请求的返回 dom-下拉框 DOM',
  result_json MEDIUMTEXT NULL COMMENT '解析后的结果列表（JSON 数组）',
  searched_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '搜索时间'
) DEFAULT CHARSET=utf8mb4 COMMENT='携程搜索结果缓存（一个关键词一行；预搜索和核对时实时搜索都会写）';

CREATE TABLE IF NOT EXISTS ctrip_poi_address_cache (
  ctrip_key VARCHAR(128) PRIMARY KEY COMMENT '缓存键：poi:<poiId> 或 biz:<businessId>',
  ctrip_poi_id VARCHAR(32) NULL COMMENT '携程 poiId',
  ctrip_business_id VARCHAR(32) NULL COMMENT '携程景点 businessId',
  ctrip_poi_name VARCHAR(255) NULL COMMENT '携程 POI 名称',
  address VARCHAR(500) NULL COMMENT '携程详情页上的地址',
  page_url VARCHAR(512) NULL COMMENT '读地址的携程详情页链接',
  fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '读取时间',
  KEY idx_poi (ctrip_poi_id),
  KEY idx_biz (ctrip_business_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='携程 POI 地址缓存（打开携程详情页读到的地址）';

CREATE TABLE IF NOT EXISTS ctrip_attraction_master (
  ctrip_poi_id VARCHAR(32) PRIMARY KEY COMMENT '携程 poiId',
  ctrip_business_id VARCHAR(32) NULL COMMENT '携程景点 businessId',
  attraction_name VARCHAR(255) NULL COMMENT '景区名称',
  city_name VARCHAR(64) NULL COMMENT '城市',
  district_name VARCHAR(64) NULL COMMENT '区县',
  business_area_name VARCHAR(255) NULL COMMENT '商圈 / 片区',
  attraction_address VARCHAR(500) NULL COMMENT '景区地址',
  poi_type VARCHAR(64) NULL COMMENT 'POI 类型：景点 / 玩乐 / 娱乐 / 购物 / 校园 / 美食街区',
  attraction_level VARCHAR(8) NULL COMMENT '景区等级：5A / 4A / 空-无等级',
  gcj02_lng DOUBLE NULL COMMENT '经度（GCJ02）',
  gcj02_lat DOUBLE NULL COMMENT '纬度（GCJ02）',
  ctrip_url VARCHAR(512) NULL COMMENT '携程景区页链接',
  KEY idx_biz (ctrip_business_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='携程景区主档（从交付数据 dim.dim_prd_attraction_df 导入，用于给搜索结果补地址 / 等级）';

CREATE TABLE IF NOT EXISTS scenic_ctrip_candidate (
  scenic_id VARCHAR(64) NOT NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  scenic_name VARCHAR(255) COMMENT '客户景区名称',
  city_name VARCHAR(64) COMMENT '城市',
  relation_type VARCHAR(64) COMMENT '关系：同一景区 / 子景点 / 同名不同地 等',
  confidence VARCHAR(8) COMMENT '匹配把握：高 / 中 / 低',
  match_evidence VARCHAR(255) COMMENT '匹配依据（名称、地址、距离…）',
  triage_result VARCHAR(16) COMMENT '初筛结论：保留 / 待定 / 排除',
  ctrip_poi_id VARCHAR(32) NOT NULL COMMENT '携程 poiId',
  ctrip_business_id VARCHAR(32) COMMENT '携程景点 businessId',
  ctrip_poi_name VARCHAR(255) COMMENT '携程 POI 名称',
  ctrip_district_name VARCHAR(64) COMMENT '携程 POI 所在区县',
  dist_to_anchor_m INT COMMENT '与景区坐标的距离（米）',
  image_qty INT COMMENT '携程 POI 图片数',
  ctrip_url VARCHAR(512) COMMENT '携程 POI 页面链接',
  also_in_scenic_ids VARCHAR(500) COMMENT '同一 POI 也是这些景区的候选（景区ID，逗号分隔）',
  PRIMARY KEY (scenic_id, ctrip_poi_id),
  KEY idx_poi (ctrip_poi_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='景区-携程 POI 离线候选（规则匹配产出，核对面板展示；导入时整表覆盖）';

CREATE TABLE IF NOT EXISTS scenic_ai_judge (
  scenic_id VARCHAR(64) NOT NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  sig CHAR(40) NOT NULL COMMENT '缓存签名：模型 + 候选集合的 sha1',
  model VARCHAR(128) NULL COMMENT '模型名称',
  result JSON NULL COMMENT 'AI 判断结果 JSON：每个 POI 保留与否、置信度、理由',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '判断时间',
  PRIMARY KEY (scenic_id, sig)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 辅助核对结果缓存（同一景区同一组候选同一模型只调一次）';

CREATE TABLE IF NOT EXISTS scenic_ctrip_poi_review (
  id BIGINT NOT NULL AUTO_INCREMENT COMMENT '自增主键',
  scenic_id VARCHAR(64) NOT NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  ctrip_poi_id VARCHAR(32) NULL COMMENT '携程 poiId',
  ctrip_poi_name VARCHAR(255) NULL COMMENT '携程 POI 名称',
  ctrip_url VARCHAR(512) NULL COMMENT '携程 POI 页面链接',
  decision VARCHAR(8) NULL COMMENT '判定：keep-保留 drop-排除',
  reviewer VARCHAR(64) NULL COMMENT '核对人',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '核对时间',
  PRIMARY KEY (id),
  KEY idx_scenic (scenic_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='老版核对结果（一行一个景区-POI 判定）：只读兼容，启动时把 keep 的结果搬到客户景区表 ctrip_poi_info';


-- ================================================================ 景点图片：工作台自建：record_id = img_<景区ID>_<image_id>；image_id = 图片链接文件名（去尺寸后缀）SHA1 前 16 位十六进制转十进制，取 63 位
CREATE TABLE IF NOT EXISTS scenic_poi_image (
  id BIGINT AUTO_INCREMENT PRIMARY KEY COMMENT '自增主键',
  record_id VARCHAR(64) NULL COMMENT '记录ID：img_<景区ID>_<image_id>，同一景区同一张图永远相同',
  poi_id BIGINT NOT NULL COMMENT '携程 poiId',
  poi_name VARCHAR(255) NULL COMMENT '携程 POI 名称',
  scenic_id VARCHAR(64) NOT NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  scenic_name VARCHAR(255) NULL COMMENT '客户景区名称',
  image_url VARCHAR(512) NOT NULL COMMENT '点评图片链接（imageSrcUrl，W_640）',
  image_thumb_url VARCHAR(512) NULL COMMENT '缩略图链接（imageThumbUrl）',
  lon DOUBLE NULL COMMENT '景区经度（GCJ02，取客户景区表）',
  lat DOUBLE NULL COMMENT '景区纬度（GCJ02，取客户景区表）',
  province VARCHAR(64) NULL COMMENT '省份',
  city VARCHAR(64) NULL COMMENT '城市',
  district VARCHAR(64) NULL COMMENT '区县',
  total_count BIGINT NULL COMMENT '该 POI 图片总数（不小于已采张数）',
  comment_total INT NULL COMMENT '该 POI 点评总数',
  review_id BIGINT NULL COMMENT '携程点评ID（commentId）',
  image_id BIGINT NOT NULL COMMENT '图片ID：图片链接文件名的 sha1 前 16 位转十进制（取 63 位）',
  ctrip_image_id BIGINT NULL COMMENT '携程接口里的 imageId',
  old_record_id VARCHAR(64) NULL COMMENT '旧版 record_id（img_<采集日期>_<序号>），升级时保留',
  width INT NULL COMMENT '图片宽（像素）',
  height INT NULL COMMENT '图片高（像素）',
  review_score DOUBLE NULL COMMENT '点评评分（满分 5）',
  review_publish_time DATETIME NULL COMMENT '点评发布时间',
  review_content TEXT NULL COMMENT '点评内容',
  review_url VARCHAR(512) NULL COMMENT '点评详情页链接',
  tourist_type VARCHAR(32) NULL COMMENT '出游类型（家庭亲子 / 情侣 / 朋友 等）',
  collect_time DATETIME NOT NULL COMMENT '采集时间',
  data_source VARCHAR(32) NOT NULL DEFAULT 'OTA-图片爬取' COMMENT '数据来源：OTA-图片爬取',
  is_modified TINYINT NOT NULL DEFAULT 0 COMMENT '是否人工修改过：0-否 1-是',
  mask_qty SMALLINT NULL COMMENT '打码区个数：NULL-还没检测人脸 0-没有 -1-图片打不开；同一张图（image_id 相同）在各景区下一致',
  mask_regions JSON NULL COMMENT '打码区 JSON 数组：[{bbox:[x1,y1,x2,y2], type:人脸/人像/车牌/其他, src:auto/manual, score}]，bbox 按图片宽高归一化到 0~1000、左上角为原点',
  mask_source VARCHAR(16) NULL COMMENT '打码区来源：auto-自动检测 manual-人工改过（人工改过的，再自动检测不覆盖）',
  mask_at DATETIME NULL COMMENT '打码区更新时间',
  UNIQUE KEY uk_scenic_poi_image (scenic_id, poi_id, image_id),
  KEY idx_poi (poi_id),
  KEY idx_record (record_id),
  KEY idx_review (review_id),
  KEY idx_image (image_id),
  KEY idx_mask (mask_qty)
) DEFAULT CHARSET=utf8mb4 COMMENT='携程点评图片（工作台采集的明细；交付表 ods_prd_poi_image_di 从这里同步）';

CREATE TABLE IF NOT EXISTS scenic_poi_image_crawl (
  scenic_id VARCHAR(64) NOT NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  poi_id BIGINT NOT NULL COMMENT '携程 poiId',
  poi_name VARCHAR(255) NULL COMMENT '携程 POI 名称',
  poi_uri VARCHAR(512) NULL COMMENT '携程 POI 主页链接',
  status VARCHAR(16) NULL COMMENT '采集状态：running-采集中 done-完成 empty-无图 limited-疑似限流待重采 interrupted-被打断待重采 partial-部分 failed-失败',
  pages_done INT NOT NULL DEFAULT 0 COMMENT '已翻到第几页',
  total_count INT NULL COMMENT '点评总数',
  review_qty INT NOT NULL DEFAULT 0 COMMENT '已读点评数',
  image_qty INT NOT NULL DEFAULT 0 COMMENT '已入库图片数',
  message VARCHAR(500) NULL COMMENT '最近一次的说明 / 出错原因',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
  PRIMARY KEY (scenic_id, poi_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='点评图片采集进度（一个景区的一个 POI 一行，断点续采）';

CREATE TABLE IF NOT EXISTS scenic_poi_image_deleted (
  record_id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '被删除图片的 record_id',
  scenic_id VARCHAR(64) NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  poi_id BIGINT NULL COMMENT '携程 poiId',
  image_url VARCHAR(512) NULL COMMENT '图片链接',
  deleted_by VARCHAR(64) NULL COMMENT '删除人',
  deleted_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '删除时间'
) DEFAULT CHARSET=utf8mb4 COMMENT='人工删除的点评图片（再采集时跳过，不进交付表）';


-- ================================================================ 训练数据生成：工作台自建：生成时自动建表
CREATE TABLE IF NOT EXISTS dwd_guide_eval_sample_di (
  eval_task_id VARCHAR(64) NOT NULL COMMENT '样本ID：ge_<日期>_<序号>',
  scenic_id VARCHAR(64) NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  scenic_name VARCHAR(255) NULL COMMENT '客户景区名称',
  poi_name VARCHAR(255) NULL COMMENT '被讲解的景点名称',
  city_name VARCHAR(64) NULL COMMENT '城市',
  kb_id VARCHAR(128) NULL COMMENT '知识条目ID',
  kb_kind VARCHAR(16) NULL COMMENT '知识来源：guide-讲解包 redqa-RedAttractionQA scenic-客户景区表',
  issue_cnt INT NULL COMMENT '讲解里故意放进的问题数',
  verdict VARCHAR(16) NULL COMMENT '评价结论：合格 / 需改进 / 不合格',
  total_score DECIMAL(5,1) NULL COMMENT '总分',
  needs_review TINYINT NULL COMMENT '是否需复核：0-否 1-是',
  record_json LONGTEXT NOT NULL COMMENT '完整样本 JSON：poi + kb_entry + guide_clip + eval_result + source',
  travel_date INT NOT NULL COMMENT '生成日期，格式 YYYYMMDD',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '入库时间',
  PRIMARY KEY (eval_task_id),
  KEY idx_scenic (scenic_id),
  KEY idx_date (travel_date)
) DEFAULT CHARSET=utf8mb4 COMMENT='GE 讲解内容评价样本（一行一个样本：输入 + 标准答案）';

CREATE TABLE IF NOT EXISTS dwd_guide_narration_sample_di (
  request_id VARCHAR(64) NOT NULL COMMENT '样本ID：nar_<日期>_<序号>',
  scenic_id VARCHAR(64) NULL COMMENT '客户景区ID（对应客户景区表 scenic_id）',
  scenic_name VARCHAR(255) NULL COMMENT '客户景区名称',
  sub_poi_name VARCHAR(255) NULL COMMENT '子景点名称',
  city_name VARCHAR(64) NULL COMMENT '城市',
  kb_id VARCHAR(128) NULL COMMENT '知识条目ID',
  kb_kind VARCHAR(16) NULL COMMENT '知识来源：guide-讲解包 redqa-RedAttractionQA scenic-客户景区表',
  visitor_group VARCHAR(32) NULL COMMENT '游客客群（如 亲子家庭、银发游客）',
  char_limit INT NULL COMMENT '讲解字数上限',
  char_count INT NULL COMMENT '参考讲解实际字数',
  needs_review TINYINT NULL COMMENT '是否需复核：0-否 1-是',
  record_json LONGTEXT NOT NULL COMMENT '完整样本 JSON：请求 + reference_narration + source',
  travel_date INT NOT NULL COMMENT '生成日期，格式 YYYYMMDD',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '入库时间',
  PRIMARY KEY (request_id),
  KEY idx_scenic (scenic_id),
  KEY idx_date (travel_date)
) DEFAULT CHARSET=utf8mb4 COMMENT='NAR 子景点个性化讲解样本（一行一个样本：请求 + 参考讲解词）';

CREATE TABLE IF NOT EXISTS gen_watermark (
  dataset VARCHAR(32) NOT NULL COMMENT '数据集：cs_rewrite / cs_expand / guide_eval / guide_narr / img_label / review_fix（历史需复核的思维链自检修复过）',
  gen_key VARCHAR(255) NOT NULL COMMENT '生成单元：哪份资料的第几版（review_fix：思维链数据集|记录ID|修复规则版本）',
  status VARCHAR(16) NOT NULL DEFAULT 'done' COMMENT '状态：done-已生成入库 skipped-模型判定不生成（不再调用）',
  record_id VARCHAR(96) NULL COMMENT '产出的样本ID（session_id / eval_task_id / request_id / label_task_id）',
  run_id VARCHAR(40) NULL COMMENT '产出它的任务（开始时间 + 随机串）；backfill = 从已有数据补的',
  model VARCHAR(128) NULL COMMENT '生成用的模型',
  needs_review TINYINT NULL COMMENT '产出时是否需复核：0-否 1-是',
  note VARCHAR(255) NULL COMMENT '备注（跳过原因等）',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '首次写入时间',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
  PRIMARY KEY (dataset, gen_key),
  KEY idx_record (dataset, record_id),
  KEY idx_updated (dataset, updated_at),
  KEY idx_run (run_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='训练数据生成水印（一个生成单元一行）：已完成的不再调模型，断点续跑';

CREATE TABLE IF NOT EXISTS dim_prd_scenic_ctrip_ticket_price_f (
  scenic_id VARCHAR(32) NOT NULL COMMENT '景区唯一主键ID（关联客户景区表 scenic_id）',
  scenic_name VARCHAR(255) DEFAULT NULL COMMENT '景区标准名称',
  scenic_alias VARCHAR(512) DEFAULT NULL COMMENT '景区别名 / 曾用名',
  province_name VARCHAR(64) DEFAULT NULL COMMENT '所属省份名称',
  city_name VARCHAR(64) DEFAULT NULL COMMENT '所属城市名称',
  district_name VARCHAR(64) DEFAULT NULL COMMENT '所属区县名称',
  scenic_grade_level VARCHAR(16) DEFAULT NULL COMMENT '景区 A 级评定等级。枚举：5A,4A,3A,2A,1A,0-未定级',
  scenic_main_type VARCHAR(64) DEFAULT NULL COMMENT '景区主分类（如 自然风光、历史文化、主题乐园等）',
  scenic_sub_type VARCHAR(64) DEFAULT NULL COMMENT '景区子分类',
  open_status_type VARCHAR(32) DEFAULT NULL COMMENT '源表记录的景区开放状态。枚举：all-全年开放,seasonal-季节性开放,closed-当前关闭 / 停业',
  is_free_flag TINYINT(1) DEFAULT NULL COMMENT '源表是否免费标识。枚举：1-免费,0-收费,NULL-未知',
  ticket_adult_weekday_amt DECIMAL(18,6) DEFAULT NULL COMMENT '源表成人平日门票参考价（元）',
  ticket_adult_peak_amt DECIMAL(18,6) DEFAULT NULL COMMENT '源表成人旺季门票参考价（元）',
  ticket_adult_low_amt DECIMAL(18,6) DEFAULT NULL COMMENT '源表成人淡季门票参考价（元）',
  ticket_preferential_amt DECIMAL(18,6) DEFAULT NULL COMMENT '源表优待票参考价（元）',
  ticket_transit_amt DECIMAL(18,6) DEFAULT NULL COMMENT '源表景交车 / 区间车参考价（元）',
  ticket_combo_amt DECIMAL(18,6) DEFAULT NULL COMMENT '源表套票 / 联票参考价（元）',
  ctrip_match_status VARCHAR(32) DEFAULT NULL COMMENT '携程匹配状态。枚举：poi_id_exact-按 POI_ID 精确匹配,name_geo_match-按名称+经纬度匹配,name_exact_match-按名称精确匹配,name_city_match-按名称+城市匹配,unmatched-未匹配',
  ctrip_poi_id BIGINT(20) DEFAULT NULL COMMENT '携程景点 POI ID（携程景点详情页核心主键）',
  ctrip_business_id BIGINT(20) DEFAULT NULL COMMENT '携程景点业务 ID（携程内部景点 / 商品关联标识，最长 16 位整数）',
  ctrip_poi_name VARCHAR(255) DEFAULT NULL COMMENT '携程展示的景点名称',
  ctrip_district_name VARCHAR(64) DEFAULT NULL COMMENT '携程归属目的地 / 行政区名称',
  ctrip_grade VARCHAR(16) DEFAULT NULL COMMENT '携程标注的景区等级（如 5A、4A 等）',
  ctrip_is_free TINYINT(1) DEFAULT NULL COMMENT '携程是否免费入园标识。枚举：1-免费,0-收费,NULL-未标注或未匹配',
  ctrip_price_type_desc VARCHAR(32) DEFAULT NULL COMMENT '携程价格展示类型说明。枚举：门票-线上起售价,门市价-参考门市价,免费-免费开放,免费预约-免费但需预约,限时免费-限时免费；空-无报价',
  ctrip_price DECIMAL(10,2) DEFAULT NULL COMMENT '携程实时起售价 / 在线售价（元）；类型为门市价时是门市价',
  ctrip_market_price DECIMAL(10,2) DEFAULT NULL COMMENT '携程展示的门市价 / 原价（元）',
  ctrip_discount_amt DECIMAL(10,2) DEFAULT NULL COMMENT '携程立减 / 优惠金额（元）',
  ctrip_comment_score DECIMAL(3,1) DEFAULT NULL COMMENT '携程用户综合评分（满分 5.0）',
  ctrip_comment_count INT(11) DEFAULT NULL COMMENT '携程累计点评总数（条）',
  ctrip_heat_score DECIMAL(4,1) DEFAULT NULL COMMENT '携程景区热度分（满分 10.0）',
  ctrip_booking_tags VARCHAR(128) DEFAULT NULL COMMENT '携程购票 / 入园服务标签（多个标签以英文逗号或竖线 | 分隔，如 随买随用,可订今日,随时退）',
  ctrip_distance_km DECIMAL(10,2) DEFAULT NULL COMMENT '携程 POI 与源表经纬度校验距离（公里）',
  ctrip_detail_url VARCHAR(512) DEFAULT NULL COMMENT '携程景点详情页 URL 链接',
  ctrip_fetch_time DATETIME DEFAULT NULL COMMENT '携程实时票价采集时间（UTC+8）',
  ctrip_intro MEDIUMTEXT DEFAULT NULL COMMENT '携程景区介绍（已去除 HTML 标签的纯文本简介，段落以换行分隔）',
  ctrip_open_time TEXT DEFAULT NULL COMMENT '携程开放时间（包含全年 / 淡旺季常规开放规则、节假日安排及停止入园 / 售票补充说明，多项以中文分号分隔）',
  ctrip_preferential_policy TEXT DEFAULT NULL COMMENT '携程优待政策（按儿童、老人、学生、军人、残疾人等人群列出适用条件与免费 / 半价 / 优惠力度及补充说明，多项以中文分号分隔）',
  ctrip_official_phone VARCHAR(255) DEFAULT NULL COMMENT '携程官方电话（含咨询用途与电话号码，如 票务咨询：4009501925，多项以中文分号分隔）',
  ctrip_service_facilities TEXT DEFAULT NULL COMMENT '携程服务设施（涵盖停车场、行李寄存、景区讲解、卫生间、餐饮等设施名称、参考价格、地址与备注，不同设施以竖线 | 分隔）',
  PRIMARY KEY (scenic_id),
  KEY idx_ctrip_poi_id (ctrip_poi_id),
  KEY idx_province_city_grade (province_name, city_name, scenic_grade_level),
  KEY idx_match_status_price (ctrip_match_status, ctrip_is_free, ctrip_price)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国景区基础信息与携程实时门票价格及主页详情表（一景区一行，非分区全量；python run.py import-ticket-price 导入。客服「按景区数据扩展」用票价 / 优待政策 / 开放时间 / 官方电话 / 服务设施 / 景区介绍，GE / NAR 用景区介绍和开放时间）';


-- ================================================================ AI 标注：工作台自建：第一次用时自动建表
CREATE TABLE IF NOT EXISTS dwd_ai_cot_label_di (
  dataset VARCHAR(32) NOT NULL COMMENT '数据集：cs_label / ge_label / nar_label / sen_label / rec_label',
  record_id VARCHAR(96) NOT NULL COMMENT '样本ID（session_id / eval_task_id / request_id / comment_uk）',
  status VARCHAR(16) NOT NULL COMMENT '校验状态：ok-通过 review-需复核',
  needs_review TINYINT NOT NULL DEFAULT 0 COMMENT '是否需复核：0-否 1-是',
  model VARCHAR(128) NULL COMMENT '标注用的模型',
  prompt_version VARCHAR(32) NULL COMMENT '提示词版本',
  run_id VARCHAR(40) NULL COMMENT '产出它的标注任务',
  problems TEXT NULL COMMENT '校验问题（JSON 数组）',
  std_json LONGTEXT NOT NULL COMMENT '标准 JSON：感知 + 五步推理 + 结果',
  src_snapshot LONGTEXT NULL COMMENT '第一次写回前源表这一行的原值（SEN：AI 结果列 + label_review_flag），清理 / 删除时原样还原；只在第一次写入时存',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '首次写入时间',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
  PRIMARY KEY (dataset, record_id),
  KEY idx_status (dataset, status),
  KEY idx_updated (dataset, updated_at),
  KEY idx_run (dataset, run_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 标注结果：生成数据的多模态思维链（ai-label/2.0 标准 JSON，一条样本一行）';

CREATE TABLE IF NOT EXISTS dwd_ai_label_run (
  id BIGINT NOT NULL AUTO_INCREMENT COMMENT '任务ID（自增）',
  dataset VARCHAR(16) NOT NULL COMMENT '数据集：img / cs / ge / nar / sen',
  action VARCHAR(16) NOT NULL COMMENT '做什么：generate-生成 + 思维链 fill-给已有数据补思维链 label-已有语料直接标注 fix-自检修复历史需复核',
  name VARCHAR(200) NULL COMMENT '任务名称',
  params TEXT NULL COMMENT '任务参数（JSON）',
  status VARCHAR(16) NOT NULL DEFAULT 'created' COMMENT '状态：created-未开始 queued-排队 running-运行中 done-完成 failed-失败 cancelled-已取消 interrupted-被中断',
  stage VARCHAR(32) NULL COMMENT '当前阶段',
  done INT NOT NULL DEFAULT 0 COMMENT '已完成条数',
  total INT NOT NULL DEFAULT 0 COMMENT '计划条数',
  stats TEXT NULL COMMENT '统计（JSON：成功 / 需复核 / 失败…）',
  log MEDIUMTEXT NULL COMMENT '最近的日志（JSON 数组）',
  error TEXT NULL COMMENT '失败原因',
  created_by VARCHAR(64) NULL COMMENT '创建人',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  started_at DATETIME NULL COMMENT '开始时间',
  finished_at DATETIME NULL COMMENT '结束时间',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
  PRIMARY KEY (id),
  KEY idx_ds (dataset, id),
  KEY idx_status (status)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 标注任务（一个任务一行：参数、状态、进度、统计、日志）';

CREATE TABLE IF NOT EXISTS dwd_img_label_task_di (
  label_task_id VARCHAR(96) NOT NULL COMMENT '标注任务ID：imgl_<景区ID>_<图片ID>_v<版本>',
  task_type VARCHAR(8) NOT NULL DEFAULT 'IMG' COMMENT '标注任务：IMG-景点图像识别',
  record_id VARCHAR(64) NOT NULL COMMENT '交付图片记录ID',
  image_id VARCHAR(32) NOT NULL COMMENT '图片ID',
  image_url VARCHAR(512) NOT NULL COMMENT '图片链接',
  image_width INT NULL COMMENT '图片宽（像素）',
  image_height INT NULL COMMENT '图片高（像素）',
  review_id VARCHAR(32) NULL COMMENT '携程点评ID',
  poi_id VARCHAR(32) NULL COMMENT '携程 poiId',
  poi_name VARCHAR(255) NULL COMMENT '携程 POI 名称',
  scenic_id VARCHAR(64) NOT NULL COMMENT '图片来源景区ID（正确答案）',
  scenic_name VARCHAR(255) NULL COMMENT '图片来源景区名称',
  province VARCHAR(64) NULL COMMENT '省份',
  city VARCHAR(64) NULL COMMENT '城市',
  district VARCHAR(64) NULL COMMENT '区县',
  source_candidate_no CHAR(1) NULL COMMENT '来源景区在候选里的字母',
  label_result VARCHAR(255) NOT NULL COMMENT '标注结果：选中的景区名称 / 无法判断 / 错配 / 无效',
  label_result_type VARCHAR(16) NOT NULL COMMENT '结果类型：match-选中候选 unsure-无法判断 mismatch-错配 invalid-无效',
  label_candidate_no CHAR(1) NULL COMMENT '选中的候选字母',
  label_scenic_id VARCHAR(64) NULL COMMENT '选中的景区ID',
  is_consistent TINYINT NULL COMMENT '选中的是否就是来源景区：1-是 0-否（没选中候选时为空）',
  boundary_type VARCHAR(32) NULL COMMENT '边界情况：无 / 局部特写或遮挡 / 同框多主体 / 夜景雾天逆光 / 主体与候选不符 / 纯色或文字截图',
  reasoning_text TEXT NULL COMMENT '推理描述（80~200 字）',
  reasoning_char_qty INT NULL COMMENT '推理描述字数',
  confidence DECIMAL(4,3) NULL COMMENT '模型自评置信度（0~1）',
  precheck_status VARCHAR(64) NOT NULL DEFAULT '通过' COMMENT '预检：通过 / 链接失效 HTTP xxx / 纯色图 / 图片过小…（不通过的不调模型，直接无效）',
  model_called TINYINT NOT NULL DEFAULT 1 COMMENT '是否调用了模型：0-否 1-是',
  needs_review TINYINT NOT NULL DEFAULT 0 COMMENT '是否需复核：规则检查没过或与来源不一致',
  check_flags TEXT NULL COMMENT '质检问题（JSON 数组）',
  retry_qty INT NOT NULL DEFAULT 0 COMMENT '按质检问题让模型重写的次数',
  model_name VARCHAR(128) NULL COMMENT '标注用的模型',
  prompt_version VARCHAR(32) NULL COMMENT '提示词版本',
  variant_no INT NOT NULL DEFAULT 1 COMMENT '第几版（同一张图换一组干扰项）',
  elapsed_s DECIMAL(8,1) NULL COMMENT '模型调用耗时（秒）',
  request_id VARCHAR(128) NULL COMMENT '模型接口返回的请求ID（排查用）',
  model_raw LONGTEXT NULL COMMENT '模型最后一次原始输出',
  labeled_at DATETIME NOT NULL COMMENT '标注时间',
  travel_date INT NOT NULL COMMENT '标注日期，格式 YYYYMMDD',
  PRIMARY KEY (label_task_id),
  KEY idx_scenic (scenic_id),
  KEY idx_record (record_id),
  KEY idx_result (label_result_type),
  KEY idx_date (travel_date)
) DEFAULT CHARSET=utf8mb4 COMMENT='IMG 景点图像识别：标注任务与结果（一张图一次标注一行）';

CREATE TABLE IF NOT EXISTS dwd_img_label_candidate_di (
  label_task_id VARCHAR(96) NOT NULL COMMENT '标注任务ID，对应 dwd_img_label_task_di',
  candidate_no CHAR(1) NOT NULL COMMENT '候选字母 A/B/C（顺序已打乱）',
  scenic_id VARCHAR(64) NOT NULL COMMENT '候选景区ID',
  scenic_name VARCHAR(255) NULL COMMENT '候选景区名称',
  province VARCHAR(64) NULL COMMENT '省份',
  city VARCHAR(64) NULL COMMENT '城市',
  scenic_main_type VARCHAR(64) NULL COMMENT '景区主类型',
  scenic_sub_type VARCHAR(64) NULL COMMENT '景区子类型',
  scenic_grade_level VARCHAR(8) NULL COMMENT '景区等级',
  candidate_role VARCHAR(8) NOT NULL COMMENT '候选角色：来源 / 干扰项（不给模型看）',
  pick_rule VARCHAR(32) NULL COMMENT '干扰项怎么挑的：同子类型·名称同类 / 同子类型 / 子类型相近 / 同主类型·名称同类 / 同主类型 / 名称同类 / 随机',
  shown_core VARCHAR(255) NULL COMMENT '提示词里给模型看的核心景点（截断后）',
  shown_desc TEXT NULL COMMENT '提示词里给模型看的简介（截断后）',
  ai_decision VARCHAR(8) NULL COMMENT '模型判定：选中 / 排除 / 无法区分 / 不符',
  decision_reason TEXT NULL COMMENT '选中或排除的理由',
  travel_date INT NOT NULL COMMENT '标注日期，格式 YYYYMMDD',
  PRIMARY KEY (label_task_id, candidate_no),
  KEY idx_scenic (scenic_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='IMG 景点图像识别：每张图的 3 个候选景区及模型判定理由';

CREATE TABLE IF NOT EXISTS dwd_img_label_feature_di (
  label_task_id VARCHAR(96) NOT NULL COMMENT '标注任务ID，对应 dwd_img_label_task_di',
  feature_seq INT NOT NULL COMMENT '特征序号（从 1 开始）',
  feature_type VARCHAR(16) NOT NULL COMMENT '特征类型：主体形态 / 层数 / 顶部造型 / 颜色 / 材质结构 / 参照物 / 倒影 / 文字标识 / 环境光线',
  feature_desc TEXT NOT NULL COMMENT '特征描述',
  bbox_x1 SMALLINT NULL COMMENT '特征区域左上角 x（按图片宽归一化到 0~1000）；四个 bbox 列都空 = 整图属性 / 旧数据',
  bbox_y1 SMALLINT NULL COMMENT '特征区域左上角 y（按图片高归一化到 0~1000）',
  bbox_x2 SMALLINT NULL COMMENT '特征区域右下角 x（0~1000）',
  bbox_y2 SMALLINT NULL COMMENT '特征区域右下角 y（0~1000）',
  travel_date INT NOT NULL COMMENT '标注日期，格式 YYYYMMDD',
  PRIMARY KEY (label_task_id, feature_seq)
) DEFAULT CHARSET=utf8mb4 COMMENT='IMG 景点图像识别：图中看得到的特征（一条特征一行）';

CREATE TABLE IF NOT EXISTS dwd_img_label_reason_step_di (
  label_task_id VARCHAR(96) NOT NULL COMMENT '标注任务ID，对应 dwd_img_label_task_di',
  step_no INT NOT NULL COMMENT '步骤序号 1~5',
  step_type VARCHAR(16) NOT NULL COMMENT '步骤：主体形态 / 材质结构 / 环境光线 / 逐一排除 / 结论',
  step_text TEXT NOT NULL COMMENT '这一步的推理内容',
  travel_date INT NOT NULL COMMENT '标注日期，格式 YYYYMMDD',
  PRIMARY KEY (label_task_id, step_no)
) DEFAULT CHARSET=utf8mb4 COMMENT='IMG 景点图像识别：推理链（每步一行，共 5 步）';


-- ================================================================ 系统：工作台设置：含 AI Key 和数据源密码
CREATE TABLE IF NOT EXISTS hq_app_settings (
  scope VARCHAR(32) NOT NULL COMMENT '哪套设置：service-工作台 migrations-一次性升级记录',
  name VARCHAR(64) NOT NULL COMMENT '设置项名称',
  value TEXT NULL COMMENT '设置值（JSON）',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
  PRIMARY KEY (scope, name)
) DEFAULT CHARSET=utf8mb4 COMMENT='工作台设置（AI 判断、核对、图片采集、浏览器、数据源；含 AI Key 和数据源密码，数据地图不给阅览）';
