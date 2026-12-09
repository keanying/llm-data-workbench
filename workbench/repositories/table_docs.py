"""数据访问层 · 表和字段注释：工作台用到的全部 39 张表的表注释、字段注释（唯一口径），以及 6 张客户表的建表语句。

    commented(ddl)   给一条 CREATE TABLE 套上这里的注释（已有注释的字段以这里为准，这里没写的保留原注释），一列一行输出
    columns(ddl)     从 CREATE TABLE 里拆出 [(列名, 列定义)]、表注释
    CUSTOMER_DDL     客户的表（景区、交付图片、评论、客服会话两张）+ 老版核对结果表：项目里原来没有建表语句，新库补表时用

各模块的建表语句（repositories/schema.py、cot_store、label_runs、watermark、importers、img_label、guide_synth、import_ref_data）
都经过 commented()，新建的表注释完整；已有的库用数据地图「同步注释」把注释对齐（只改注释，不动类型和数据）。
加新表 / 新字段时把注释写在这里，tests/test_table_docs.py 会检查每张表每个字段都有注释。
"""
import re

from workbench.config import settings

T = settings.tables

# 公共字段说明
_D = "数据日期，格式 YYYYMMDD"
_SID = "客户景区ID（对应客户景区表 scenic_id）"
_SNAME = "客户景区名称"

DOCS = {
    # ---------------------------------------------------------------- 客户的表
    "scenic": ("客户景区主数据（一行一个景区，客户提供；工作台只读，核对结果写 ctrip_poi_info / approval 两列）", {
        "scenic_id": "景区ID，主键，如 PFTSCA01000001", "scenic_name": "景区名称", "scenic_alias": "景区别名，多值用逗号分隔",
        "scenic_name_en": "景区英文名称", "scenic_appid": "景区在客户平台的应用ID", "country_name": "国家", "province_name": "省份",
        "city_name": "城市", "district_name": "区县", "scenic_address": "景区地址", "scenic_lng": "景区经度（GCJ02）",
        "scenic_lat": "景区纬度（GCJ02）", "scenic_area_mu": "景区面积（亩）", "scenic_mountain_river": "所属山系 / 水系",
        "scenic_grade_level": "景区等级：5A / 4A / 3A / 2A / 1A，空 = 无等级", "scenic_grade_announce_no": "等级评定公告文号",
        "scenic_grade_first_time": "首次评定等级时间", "scenic_grade_review_time": "最近一次等级复核时间",
        "scenic_heritage_cert": "文保 / 遗产认定，多值用逗号分隔", "scenic_national_title": "国家级称号，多值用逗号分隔",
        "scenic_operator_name": "运营单位", "scenic_superior_dept": "上级主管部门", "scenic_tel_consult": "咨询电话",
        "scenic_tel_complaint": "投诉电话", "scenic_tel_emergency": "紧急救援电话", "scenic_website_url": "官网链接（JSON：link / 名称）",
        "scenic_official_appid": "官方公众号 / 小程序名称", "is_free_flag": "是否免费开放：0-否 1-是",
        "ticket_adult_weekday_amt": "成人票平日价（元）", "ticket_adult_peak_amt": "成人票旺季价（元）", "ticket_adult_low_amt": "成人票淡季价（元）",
        "ticket_preferential_amt": "优惠票价（元）", "ticket_transit_amt": "景区交通票价（元，如观光车 / 索道）", "ticket_combo_amt": "联票价（元）",
        "ticket_advance_days_qty": "最多提前几天预约购票", "has_online_ticket_flag": "是否支持线上购票：0-否 1-是",
        "open_status_type": "开放状态：all-全年开放 等", "open_time_peak": "旺季开门时间", "close_time_peak": "旺季关门时间",
        "open_time_low": "淡季开门时间", "close_time_low": "淡季关门时间", "last_entry_time": "最晚入园时间",
        "special_open_rule_desc": "特殊开放规则说明", "suggest_duration_desc": "建议游玩时长", "best_season_desc": "最佳游览季节",
        "scenic_main_type": "景区主类型（如 城市休闲、自然景观）", "scenic_sub_type": "景区子类型（如 超高层观光厅型）",
        "scenic_feature_tags": "景区特色标签，多值用逗号分隔", "scenic_desc": "景区简介", "scenic_core_spots": "核心景点，多值用逗号分隔",
        "daily_capacity_max_qty": "日最大承载量（人次）", "instant_capacity_max_qty": "瞬时最大承载量（人）",
        "last_year_visitor_qty": "上年接待游客量（万人次）", "has_parking_flag": "是否有停车场：0-否 1-是", "parking_space_qty": "停车位数",
        "has_guide_flag": "是否提供讲解服务：0-否 1-是", "guide_language_type": "讲解语种，多值用逗号分隔",
        "create_time": "客户平台创建时间", "update_time": "客户平台更新时间", "travel_date": "分区字段：" + _D,
        "ctrip_poi_info": "核对结果（工作台写）：保留的携程 POI 列表 JSON [{poiId, poiName, poiUri, addr, lat, lon}]（GCJ02）；空 = 未核对，[] = 核对过无匹配",
        "approval": "审核状态（工作台写）：1-已审核 0-未审核",
    }),
    "ods_image": ("景点图片交付表（客户的按天分区表）：工作台采到的携程点评图片同步写入，图片交付导出从这里读", {
        "record_id": "记录ID：img_<景区ID>_<image_id>，同一景区同一张图永远相同", "poi_id": "携程 poiId", "poi_name": "携程 POI 名称",
        "scenic_id": _SID, "scenic_name": _SNAME, "image_url": "点评图片链接（W_640）", "lon": "景区经度（WGS84，由客户景区表 GCJ02 换算）",
        "lat": "景区纬度（WGS84）", "province": "省份", "city": "城市", "district": "区县", "total_count": "该 POI 图片总数",
        "review_id": "携程点评ID（commentId）", "image_id": "图片ID：图片链接文件名的 sha1 前 16 位转十进制（取 63 位）",
        "width": "图片宽（像素）", "height": "图片高（像素）", "collect_time": "采集时间", "data_source": "数据来源：OTA-图片爬取",
        "is_modified": "是否人工修改过：0-否 1-是", "travel_date": "分区字段：采集日期，格式 YYYYMMDD",
    }),
    "sen_comment": ("客户社交媒体评论表（一行一条评论，客户采集）：SEN 情感标注直接读，结果写回 AI 结果列和 label_review_flag", {
        "id": "自增主键", "scenic_id": _SID, "scenic_name": _SNAME, "channel": "渠道：ctrip-携程 meituan-美团 douyin-抖音 等",
        "work_id": "作品 / 帖子ID", "comment_level": "评论层级：level_1-一级评论 level_2-回复", "comment_parent_id": "上级评论ID（一级评论为空）",
        "comment_id": "评论ID（渠道内唯一）", "root_comment_id": "所属一级评论ID", "commenter_id": "评论人ID（隐私：工作台不展示、不给模型）",
        "commenter_name": "评论人昵称（隐私：工作台不展示、不给模型）", "image_list": "评论图片链接（JSON 数组）", "video_list": "评论视频链接（JSON 数组）",
        "location": "评论人 IP 属地", "content": "评论正文", "likes": "点赞数", "sub_comment_count": "回复数",
        "extra_content": "渠道附加信息（JSON；头像、详情链接为隐私，工作台不展示）", "publish_time": "评论发布时间", "crawl_time": "采集时间",
        "source_box": "采集盒子编号", "mark_word_tags": "客户已打的标记词（JSON 数组）",
        "comment_uk": "评论唯一键（生成列）：md5(scenic_id␟channel␟work_id␟comment_id)，SEN 样本的 record_id",
        "sentiment_label": "AI 结果 · 整体情感：正向 / 中性 / 负向 / 无效（剔除的评论）", "sentiment_score": "AI 结果 · 情感分：1 正向 / 0 中性 / -1 负向，无效为空",
        "dimension_tags": "AI 结果 · 评价维度 JSON [{dim1, dim2, dim3, sentiment}]", "entity_tags": "AI 结果 · 实体 JSON [{type, value, subtype}]",
        "keyword_tags": "AI 结果 · 评价关键词 JSON 数组（逐字出自原文）", "aggregation_keyword_tags": "AI 结果 · 归一化关键词 JSON 数组（去重）",
        "attribution_details": "AI 结果 · 关键词归因 JSON [{word, reason}]，与 keyword_tags 一一对应",
        "label_review_flag": "标注状态：0-未标注 4-AI 标注成功 6-AI 标注需人工复核；1/2/3/5-人工处理过（AI 不改）",
    }),
    "cs_session": ("智能客服对话（生成样本）：一行一通会话，CS 生成时写入，同一会话重跑覆盖", {
        "session_id": "会话ID，如 cs_20260815_000231", "channel": "咨询渠道，如 小程序-在线客服", "visitor_id": "游客ID（合成）",
        "scenic_id": _SID, "scenic_name": _SNAME, "start_time": "会话开始时间", "related_order_id": "关联订单号，没有为空",
        "end_type": "结束方式：用户主动结束 / 客服结束 / 超时自动结束 / 静默离开 / 转人工后结束 / 用户不满中断",
        "satisfaction_score": "满意度 1~5 分，空 = 未评价", "session_duration_sec": "会话时长（秒）", "turn_cnt": "轮次数（消息条数）",
        "travel_date": "分区字段：会话日期（start_time 的日期），格式 YYYYMMDD",
    }),
    "cs_turn": ("智能客服对话（生成样本）：一行一条消息；source 是这通会话的生成信息（每轮存同一份）", {
        "session_id": "会话ID，对应 dwd_cus_cs_session_di.session_id", "source": "溯源 JSON：原始对话ID、景区、意图、生成方式 / 模型 / 版本、质检结果（needs_review、check_flags）",
        "turn_no": "消息序号（从 1 开始）", "role": "角色：user-游客 agent-客服", "msg_type": "消息类型：text-文字 image-图片（内容是链接）voice-语音（内容是转写）card-卡片",
        "msg_text": "消息内容", "agent_id": "客服工号（游客消息为空）", "msg_ts": "消息时间（跨零点顺延到次日）", "travel_date": "分区字段：会话日期，格式 YYYYMMDD",
    }),
    "review_legacy": ("老版核对结果（一行一个景区-POI 判定）：只读兼容，启动时把 keep 的结果搬到客户景区表 ctrip_poi_info", {
        "id": "自增主键", "scenic_id": _SID, "ctrip_poi_id": "携程 poiId", "ctrip_poi_name": "携程 POI 名称", "ctrip_url": "携程 POI 页面链接",
        "decision": "判定：keep-保留 drop-排除", "reviewer": "核对人", "created_at": "核对时间",
    }),
    # ---------------------------------------------------------------- 景区核对
    "status": ("景区核对进度（一景区一行）", {
        "scenic_id": _SID, "status": "核对状态：done-已核对 skip-跳过", "note": "核对备注（AI 审核的以「AI审核：」开头）",
        "reviewer": "核对人", "updated_at": "最后更新时间",
    }),
    "search_cache": ("携程搜索结果缓存（一个关键词一行；预搜索和核对时实时搜索都会写）", {
        "keyword": "搜索关键词（景区名 / 别名 / 核心景点）", "item_qty": "结果条数", "capture": "结果从哪读的：network-页面自身请求的返回 dom-下拉框 DOM",
        "result_json": "解析后的结果列表（JSON 数组）", "searched_at": "搜索时间",
    }),
    "address_cache": ("携程 POI 地址缓存（打开携程详情页读到的地址）", {
        "ctrip_key": "缓存键：poi:<poiId> 或 biz:<businessId>", "ctrip_poi_id": "携程 poiId", "ctrip_business_id": "携程景点 businessId",
        "ctrip_poi_name": "携程 POI 名称", "address": "携程详情页上的地址", "page_url": "读地址的携程详情页链接", "fetched_at": "读取时间",
    }),
    "ctrip_master": ("携程景区主档（从交付数据 dim.dim_prd_attraction_df 导入，用于给搜索结果补地址 / 等级）", {
        "ctrip_poi_id": "携程 poiId", "ctrip_business_id": "携程景点 businessId", "attraction_name": "景区名称", "city_name": "城市",
        "district_name": "区县", "business_area_name": "商圈 / 片区", "attraction_address": "景区地址",
        "poi_type": "POI 类型：景点 / 玩乐 / 娱乐 / 购物 / 校园 / 美食街区", "attraction_level": "景区等级：5A / 4A / 空-无等级",
        "gcj02_lng": "经度（GCJ02）", "gcj02_lat": "纬度（GCJ02）", "ctrip_url": "携程景区页链接",
    }),
    "scenic_qa": ("景区用户问答明细表（ODS层）：携程等渠道景区页的用户问答，一行一条提问或回答，按 travel_date（qa_time 的日期）增量；"
                  "python run.py import-scenic-qa 导入。按 scenic_id + qa_id 取一个问题和它的全部回答，问 / 答用 qa_type 区分", {
        "scenic_id": "景区ID（关联 dim_prd_scenic_base_yr_f.scenic_id）", "scenic_name": "景区名称",
        "channel": "渠道。枚举：weibo-微博,douyin-抖音,kuaishou-快手,xiaohongshu-小红书,ctrip-携程,tongcheng-同程",
        "ask_url": "问答源链接（如 https://you.ctrip.com/asks/detail?askId=19177188；回答行也填所属提问的链接）",
        "qa_id": "问题ID（提问行与回答行均填所属问题的 askId，可直接按 scenic_id + qa_id 关联问题与全部回答）",
        "an_id": "回答ID（qa_type=question 时为空字符串；qa_type=answer 时为携程回答 replyId）",
        "qa_type": "问答类型。枚举：question-提问,answer-回答",
        "qa_content": "问答内容（清洗后的纯文本提问标题/正文或用户回答正文）",
        "qa_time": "问答时间（提问或回答的实际发布时间，UTC+8）",
        "create_time": "创建时间", "update_time": "更新时间",
        "travel_date": "分区日期（取 qa_time 对应的 YYYY-MM-DD）",
    }),
    "ticket_price": ("全国景区基础信息与携程实时门票价格及主页详情表（一景区一行，非分区全量；python run.py import-ticket-price 导入。"
                     "客服「按景区数据扩展」用票价 / 优待政策 / 开放时间 / 官方电话 / 服务设施 / 景区介绍，GE / NAR 用景区介绍和开放时间）", {
        # 1. 源表基础标识与地理分类信息（源自客户景区表）
        "scenic_id": "景区唯一主键ID（关联客户景区表 scenic_id）", "scenic_name": "景区标准名称", "scenic_alias": "景区别名 / 曾用名",
        "province_name": "所属省份名称", "city_name": "所属城市名称", "district_name": "所属区县名称",
        "scenic_grade_level": "景区 A 级评定等级。枚举：5A,4A,3A,2A,1A,0-未定级",
        "scenic_main_type": "景区主分类（如 自然风光、历史文化、主题乐园等）", "scenic_sub_type": "景区子分类",
        "open_status_type": "源表记录的景区开放状态。枚举：all-全年开放,seasonal-季节性开放,closed-当前关闭 / 停业",
        "is_free_flag": "源表是否免费标识。枚举：1-免费,0-收费,NULL-未知",
        # 2. 源表历史参考票价（元）
        "ticket_adult_weekday_amt": "源表成人平日门票参考价（元）", "ticket_adult_peak_amt": "源表成人旺季门票参考价（元）",
        "ticket_adult_low_amt": "源表成人淡季门票参考价（元）", "ticket_preferential_amt": "源表优待票参考价（元）",
        "ticket_transit_amt": "源表景交车 / 区间车参考价（元）", "ticket_combo_amt": "源表套票 / 联票参考价（元）",
        # 3. 携程 POI 匹配与实时门票价格信息
        "ctrip_match_status": "携程匹配状态。枚举：poi_id_exact-按 POI_ID 精确匹配,name_geo_match-按名称+经纬度匹配,name_exact_match-按名称精确匹配,"
                              "name_city_match-按名称+城市匹配,unmatched-未匹配",
        "ctrip_poi_id": "携程景点 POI ID（携程景点详情页核心主键）", "ctrip_business_id": "携程景点业务 ID（携程内部景点 / 商品关联标识，最长 16 位整数）",
        "ctrip_poi_name": "携程展示的景点名称", "ctrip_district_name": "携程归属目的地 / 行政区名称", "ctrip_grade": "携程标注的景区等级（如 5A、4A 等）",
        "ctrip_is_free": "携程是否免费入园标识。枚举：1-免费,0-收费,NULL-未标注或未匹配",
        "ctrip_price_type_desc": "携程价格展示类型说明。枚举：门票-线上起售价,门市价-参考门市价,免费-免费开放,免费预约-免费但需预约,限时免费-限时免费；空-无报价",
        "ctrip_price": "携程实时起售价 / 在线售价（元）；类型为门市价时是门市价", "ctrip_market_price": "携程展示的门市价 / 原价（元）",
        "ctrip_discount_amt": "携程立减 / 优惠金额（元）",
        # 4. 携程口碑、热度与履约信息
        "ctrip_comment_score": "携程用户综合评分（满分 5.0）", "ctrip_comment_count": "携程累计点评总数（条）", "ctrip_heat_score": "携程景区热度分（满分 10.0）",
        "ctrip_booking_tags": "携程购票 / 入园服务标签（多个标签以英文逗号或竖线 | 分隔，如 随买随用,可订今日,随时退）",
        "ctrip_distance_km": "携程 POI 与源表经纬度校验距离（公里）", "ctrip_detail_url": "携程景点详情页 URL 链接",
        "ctrip_fetch_time": "携程实时票价采集时间（UTC+8）",
        # 5. 携程景区主页补充详情信息
        "ctrip_intro": "携程景区介绍（已去除 HTML 标签的纯文本简介，段落以换行分隔）",
        "ctrip_open_time": "携程开放时间（包含全年 / 淡旺季常规开放规则、节假日安排及停止入园 / 售票补充说明，多项以中文分号分隔）",
        "ctrip_preferential_policy": "携程优待政策（按儿童、老人、学生、军人、残疾人等人群列出适用条件与免费 / 半价 / 优惠力度及补充说明，多项以中文分号分隔）",
        "ctrip_official_phone": "携程官方电话（含咨询用途与电话号码，如 票务咨询：4009501925，多项以中文分号分隔）",
        "ctrip_service_facilities": "携程服务设施（涵盖停车场、行李寄存、景区讲解、卫生间、餐饮等设施名称、参考价格、地址与备注，不同设施以竖线 | 分隔）",
    }),
    "candidate": ("景区-携程 POI 离线候选（规则匹配产出，核对面板展示；导入时整表覆盖）", {
        "scenic_id": _SID, "scenic_name": _SNAME, "city_name": "城市", "relation_type": "关系：同一景区 / 子景点 / 同名不同地 等",
        "confidence": "匹配把握：高 / 中 / 低", "match_evidence": "匹配依据（名称、地址、距离…）", "triage_result": "初筛结论：保留 / 待定 / 排除",
        "ctrip_poi_id": "携程 poiId", "ctrip_business_id": "携程景点 businessId", "ctrip_poi_name": "携程 POI 名称",
        "ctrip_district_name": "携程 POI 所在区县", "dist_to_anchor_m": "与景区坐标的距离（米）", "image_qty": "携程 POI 图片数",
        "ctrip_url": "携程 POI 页面链接", "also_in_scenic_ids": "同一 POI 也是这些景区的候选（景区ID，逗号分隔）",
    }),
    "ai_judge_cache": ("AI 辅助核对结果缓存（同一景区同一组候选同一模型只调一次）", {
        "scenic_id": _SID, "sig": "缓存签名：模型 + 候选集合的 sha1", "model": "模型名称",
        "result": "AI 判断结果 JSON：每个 POI 保留与否、置信度、理由", "created_at": "判断时间",
    }),
    # ---------------------------------------------------------------- 景点图片
    "image": ("携程点评图片（工作台采集的明细；交付表 ods_prd_poi_image_di 从这里同步）", {
        "id": "自增主键", "record_id": "记录ID：img_<景区ID>_<image_id>，同一景区同一张图永远相同", "poi_id": "携程 poiId", "poi_name": "携程 POI 名称",
        "scenic_id": _SID, "scenic_name": _SNAME, "image_url": "点评图片链接（imageSrcUrl，W_640）", "image_thumb_url": "缩略图链接（imageThumbUrl）",
        "lon": "景区经度（GCJ02，取客户景区表）", "lat": "景区纬度（GCJ02，取客户景区表）", "province": "省份", "city": "城市", "district": "区县",
        "total_count": "该 POI 图片总数（不小于已采张数）", "comment_total": "该 POI 点评总数", "review_id": "携程点评ID（commentId）",
        "image_id": "图片ID：图片链接文件名的 sha1 前 16 位转十进制（取 63 位）", "ctrip_image_id": "携程接口里的 imageId",
        "old_record_id": "旧版 record_id（img_<采集日期>_<序号>），升级时保留", "width": "图片宽（像素）", "height": "图片高（像素）",
        "review_score": "点评评分（满分 5）", "review_publish_time": "点评发布时间", "review_content": "点评内容", "review_url": "点评详情页链接",
        "tourist_type": "出游类型（家庭亲子 / 情侣 / 朋友 等）", "collect_time": "采集时间", "data_source": "数据来源：OTA-图片爬取",
        "is_modified": "是否人工修改过：0-否 1-是",
        "mask_qty": "打码区个数：NULL-还没检测人脸 0-没有 -1-图片打不开；同一张图（image_id 相同）在各景区下一致",
        "mask_regions": "打码区 JSON 数组：[{bbox:[x1,y1,x2,y2], type:人脸/人像/车牌/其他, src:auto/manual, score}]，bbox 按图片宽高归一化到 0~1000、左上角为原点",
        "mask_source": "打码区来源：auto-自动检测 manual-人工改过（人工改过的，再自动检测不覆盖）", "mask_at": "打码区更新时间",
    }),
    "image_crawl": ("点评图片采集进度（一个景区的一个 POI 一行，断点续采）", {
        "scenic_id": _SID, "poi_id": "携程 poiId", "poi_name": "携程 POI 名称", "poi_uri": "携程 POI 主页链接",
        "status": "采集状态：running-采集中 done-完成 empty-无图 limited-疑似限流待重采 interrupted-被打断待重采 partial-部分 failed-失败",
        "pages_done": "已翻到第几页", "total_count": "点评总数", "review_qty": "已读点评数", "image_qty": "已入库图片数",
        "message": "最近一次的说明 / 出错原因", "updated_at": "最后更新时间",
    }),
    "image_deleted": ("人工删除的点评图片（再采集时跳过，不进交付表）", {
        "record_id": "被删除图片的 record_id", "scenic_id": _SID, "poi_id": "携程 poiId", "image_url": "图片链接",
        "deleted_by": "删除人", "deleted_at": "删除时间",
    }),
    # ---------------------------------------------------------------- 训练数据生成
    "guide_eval": ("GE 讲解内容评价样本（一行一个样本：输入 + 标准答案）", {
        "eval_task_id": "样本ID：ge_<日期>_<序号>", "scenic_id": _SID, "scenic_name": _SNAME, "poi_name": "被讲解的景点名称", "city_name": "城市",
        "kb_id": "知识条目ID", "kb_kind": "知识来源：guide-讲解包 redqa-RedAttractionQA scenic-客户景区表", "issue_cnt": "讲解里故意放进的问题数",
        "verdict": "评价结论：合格 / 需改进 / 不合格", "total_score": "总分", "needs_review": "是否需复核：0-否 1-是",
        "record_json": "完整样本 JSON：poi + kb_entry + guide_clip + eval_result + source", "travel_date": "生成日期，格式 YYYYMMDD", "created_at": "入库时间",
    }),
    "guide_narr": ("NAR 子景点个性化讲解样本（一行一个样本：请求 + 参考讲解词）", {
        "request_id": "样本ID：nar_<日期>_<序号>", "scenic_id": _SID, "scenic_name": _SNAME, "sub_poi_name": "子景点名称", "city_name": "城市",
        "kb_id": "知识条目ID", "kb_kind": "知识来源：guide-讲解包 redqa-RedAttractionQA scenic-客户景区表", "visitor_group": "游客客群（如 亲子家庭、银发游客）",
        "char_limit": "讲解字数上限", "char_count": "参考讲解实际字数", "needs_review": "是否需复核：0-否 1-是",
        "record_json": "完整样本 JSON：请求 + reference_narration + source", "travel_date": "生成日期，格式 YYYYMMDD", "created_at": "入库时间",
    }),
    "watermark": ("训练数据生成水印（一个生成单元一行）：已完成的不再调模型，断点续跑", {
        "dataset": "数据集：cs_rewrite / cs_expand / guide_eval / guide_narr / img_label / review_fix（历史需复核的思维链自检修复过）", "gen_key": "生成单元：哪份资料的第几版（review_fix：思维链数据集|记录ID|修复规则版本）",
        "status": "状态：done-已生成入库 skipped-模型判定不生成（不再调用）", "record_id": "产出的样本ID（session_id / eval_task_id / request_id / label_task_id）",
        "run_id": "产出它的任务（开始时间 + 随机串）；backfill = 从已有数据补的", "model": "生成用的模型", "needs_review": "产出时是否需复核：0-否 1-是",
        "note": "备注（跳过原因等）", "created_at": "首次写入时间", "updated_at": "最后更新时间",
    }),
    # ---------------------------------------------------------------- AI 标注
    "cot_label": ("AI 标注结果：生成数据的多模态思维链（ai-label/2.0 标准 JSON，一条样本一行）", {
        "dataset": "数据集：cs_label / ge_label / nar_label / sen_label / rec_label", "record_id": "样本ID（session_id / eval_task_id / request_id / comment_uk）",
        "status": "校验状态：ok-通过 review-需复核", "needs_review": "是否需复核：0-否 1-是", "model": "标注用的模型", "prompt_version": "提示词版本",
        "run_id": "产出它的标注任务", "problems": "校验问题（JSON 数组）", "std_json": "标准 JSON：感知 + 五步推理 + 结果",
        "src_snapshot": "第一次写回前源表这一行的原值（SEN：AI 结果列 + label_review_flag），清理 / 删除时原样还原；只在第一次写入时存",
        "created_at": "首次写入时间", "updated_at": "最后更新时间",
    }),
    "label_run": ("AI 标注任务（一个任务一行：参数、状态、进度、统计、日志）", {
        "id": "任务ID（自增）", "dataset": "数据集：img / cs / ge / nar / sen", "action": "做什么：generate-生成 + 思维链 fill-给已有数据补思维链 label-已有语料直接标注 fix-自检修复历史需复核",
        "name": "任务名称", "params": "任务参数（JSON）", "status": "状态：created-未开始 queued-排队 running-运行中 done-完成 failed-失败 cancelled-已取消 interrupted-被中断",
        "stage": "当前阶段", "done": "已完成条数", "total": "计划条数", "stats": "统计（JSON：成功 / 需复核 / 失败…）", "log": "最近的日志（JSON 数组）",
        "error": "失败原因", "created_by": "创建人", "created_at": "创建时间", "started_at": "开始时间", "finished_at": "结束时间", "updated_at": "最后更新时间",
    }),
    "img_label_task": ("IMG 景点图像识别：标注任务与结果（一张图一次标注一行）", {
        "label_task_id": "标注任务ID：imgl_<景区ID>_<图片ID>_v<版本>", "task_type": "标注任务：IMG-景点图像识别", "record_id": "交付图片记录ID",
        "image_id": "图片ID", "image_url": "图片链接", "image_width": "图片宽（像素）", "image_height": "图片高（像素）", "review_id": "携程点评ID",
        "poi_id": "携程 poiId", "poi_name": "携程 POI 名称", "scenic_id": "图片来源景区ID（正确答案）", "scenic_name": "图片来源景区名称",
        "province": "省份", "city": "城市", "district": "区县", "source_candidate_no": "来源景区在候选里的字母",
        "label_result": "标注结果：选中的景区名称 / 无法判断 / 错配 / 无效", "label_result_type": "结果类型：match-选中候选 unsure-无法判断 mismatch-错配 invalid-无效",
        "label_candidate_no": "选中的候选字母", "label_scenic_id": "选中的景区ID", "is_consistent": "选中的是否就是来源景区：1-是 0-否（没选中候选时为空）",
        "boundary_type": "边界情况：无 / 局部特写或遮挡 / 同框多主体 / 夜景雾天逆光 / 主体与候选不符 / 纯色或文字截图",
        "reasoning_text": "推理描述（80~200 字）", "reasoning_char_qty": "推理描述字数", "confidence": "模型自评置信度（0~1）",
        "precheck_status": "预检：通过 / 链接失效 HTTP xxx / 纯色图 / 图片过小…（不通过的不调模型，直接无效）", "model_called": "是否调用了模型：0-否 1-是",
        "needs_review": "是否需复核：规则检查没过或与来源不一致", "check_flags": "质检问题（JSON 数组）", "retry_qty": "按质检问题让模型重写的次数",
        "model_name": "标注用的模型", "prompt_version": "提示词版本", "variant_no": "第几版（同一张图换一组干扰项）", "elapsed_s": "模型调用耗时（秒）",
        "request_id": "模型接口返回的请求ID（排查用）", "model_raw": "模型最后一次原始输出", "labeled_at": "标注时间", "travel_date": "标注日期，格式 YYYYMMDD",
    }),
    "img_label_candidate": ("IMG 景点图像识别：每张图的 3 个候选景区及模型判定理由", {
        "label_task_id": "标注任务ID，对应 dwd_img_label_task_di", "candidate_no": "候选字母 A/B/C（顺序已打乱）", "scenic_id": "候选景区ID",
        "scenic_name": "候选景区名称", "province": "省份", "city": "城市", "scenic_main_type": "景区主类型", "scenic_sub_type": "景区子类型",
        "scenic_grade_level": "景区等级", "candidate_role": "候选角色：来源 / 干扰项（不给模型看）",
        "pick_rule": "干扰项怎么挑的：同子类型·名称同类 / 同子类型 / 子类型相近 / 同主类型·名称同类 / 同主类型 / 名称同类 / 随机",
        "shown_core": "提示词里给模型看的核心景点（截断后）", "shown_desc": "提示词里给模型看的简介（截断后）",
        "ai_decision": "模型判定：选中 / 排除 / 无法区分 / 不符", "decision_reason": "选中或排除的理由", "travel_date": "标注日期，格式 YYYYMMDD",
    }),
    "img_label_feature": ("IMG 景点图像识别：图中看得到的特征（一条特征一行）", {
        "label_task_id": "标注任务ID，对应 dwd_img_label_task_di", "feature_seq": "特征序号（从 1 开始）",
        "feature_type": "特征类型：主体形态 / 层数 / 顶部造型 / 颜色 / 材质结构 / 参照物 / 倒影 / 文字标识 / 环境光线", "feature_desc": "特征描述",
        "bbox_x1": "特征区域左上角 x（按图片宽归一化到 0~1000）；四个 bbox 列都空 = 整图属性 / 旧数据",
        "bbox_y1": "特征区域左上角 y（按图片高归一化到 0~1000）", "bbox_x2": "特征区域右下角 x（0~1000）", "bbox_y2": "特征区域右下角 y（0~1000）",
        "travel_date": "标注日期，格式 YYYYMMDD",
    }),
    "img_label_step": ("IMG 景点图像识别：推理链（每步一行，共 5 步）", {
        "label_task_id": "标注任务ID，对应 dwd_img_label_task_di", "step_no": "步骤序号 1~5",
        "step_type": "步骤：主体形态 / 材质结构 / 环境光线 / 逐一排除 / 结论", "step_text": "这一步的推理内容", "travel_date": "标注日期，格式 YYYYMMDD",
    }),
    # ---------------------------------------------------------------- 系统
    "settings": ("工作台设置（AI 判断、核对、图片采集、浏览器、数据源；含 AI Key 和数据源密码，数据地图不给阅览）", {
        "scope": "哪套设置：service-工作台 migrations-一次性升级记录", "name": "设置项名称", "value": "设置值（JSON）", "updated_at": "最后更新时间",
    }),
    # ---------------------------------------------------------------- 参考资料（import-ref）：已有清楚注释的列保留原注释，这里补没有的
    "dwd_prd_scenic_guide_source_di": ("景区讲解包 · 来源页面（一行一个来源网页）", {
        "scenic_name": _SNAME, "source_url": "来源网页链接", "source_title_name": "来源网页标题", "source_publisher_name": "发布方",
        "source_publish_date": "发布日期", "source_access_type": "获取方式（取值 1~4，见讲解包说明）", "source_evidence_flag": "是否作为事实依据：0-否 1-是",
    }),
    "dwd_prd_scenic_guide_content_di": ("景区讲解包 · 讲解正文（一行一条讲解）", {
        "scenic_name": _SNAME, "province_name": "省份", "city_name": "城市", "district_name": "区县", "attraction_name": "讲解的景点 / 展品名称",
        "attraction_relation_type": "景点与景区的关系（取值 1~3，见讲解包说明）", "poi_id": "关联的 POI 编码，没有为空", "poi_name": "关联的 POI 名称",
        "poi_namespace_type": "POI 编码体系：0-无 POI，1~3 为不同编码来源", "poi_match_status": "POI 匹配状态：0-无 POI，1~2 为匹配程度",
        "guide_topic_name": "讲解主题", "guide_title_name": "讲解标题", "original_excerpt_text": "原文短摘录（没有摘录为空）",
        "excerpt_source_id": "摘录出自哪个来源（source_id）", "guide_fact_qty": "这条讲解拆出的事实数", "scope_desc": "讲解覆盖范围说明",
        "note_desc": "备注", "copyright_auth_status": "转载授权状态：0-未确认完整转载授权（取值 0~3）", "copyright_auth_desc": "授权说明",
    }),
    "dwd_prd_scenic_guide_content_source_rel_di": ("景区讲解包 · 讲解正文与来源的关联", {
        "excerpt_source_flag": "是否是原文摘录的出处：0-否 1-是",
    }),
    "dwd_prd_scenic_guide_fact_di": ("景区讲解包 · 讲解事实（一条讲解拆出的属性-值）", {
        "scenic_name": _SNAME, "attraction_name": "讲解的景点 / 展品名称",
    }),
    "dwd_prd_scenic_guide_collect_task_di": ("景区讲解包 · 采集任务（一个景区一个批次一行）", {
        "scenic_name": _SNAME, "province_name": "省份", "city_name": "城市", "district_name": "区县",
        "collect_status": "采集状态：0-正文采集成功，1~4 为没采到正文的情况", "guide_content_qty": "产出讲解条数", "source_page_qty": "来源页面数",
        "guide_fact_qty": "产出事实数", "note_desc": "备注",
    }),
}

REF_TABLES = ["dim_prd_attraction_df", "dwd_cus_service_dialogue_df", "dwd_cus_service_dialogue_turn_df",
              "dwd_prd_scenic_guide_source_di", "dwd_prd_scenic_guide_content_di", "dwd_prd_scenic_guide_fact_di",
              "dwd_prd_scenic_guide_content_source_rel_di", "dwd_prd_scenic_guide_fact_source_rel_di", "dwd_prd_scenic_guide_collect_task_di",
              "dwd_ref_red_attraction_qa_df", "dwd_ref_woz_dialogue_df", "dwd_ref_woz_dialogue_turn_df"]


def _q(name):
    return "`" + name.split(".")[-1].replace("`", "``") + "`"


def plain(name):
    return str(name).replace("`", "").split(".")[-1]


def key_of(name):
    """表名 → DOCS 的键（config tables 段的键；参考资料表就是表名）。"""
    n = plain(name)
    for k in T.keys():
        if plain(getattr(T, k)) == n:
            return k
    return n


def docs(name):
    """(表注释, {列: 注释})；没登记的表返回 (None, {})。"""
    return DOCS.get(key_of(name), (None, {}))


# ---------------------------------------------------------------- 客户的表：项目里原来没有建表语句（新库补表用；客户库里的表以客户为准）
CUSTOMER_DDL = {
    "scenic": f"""CREATE TABLE IF NOT EXISTS {_q(T.scenic)} (
  scenic_id VARCHAR(64) NOT NULL, scenic_name VARCHAR(255) NULL, scenic_alias VARCHAR(500) NULL, scenic_name_en VARCHAR(255) NULL,
  scenic_appid VARCHAR(64) NULL, country_name VARCHAR(32) NULL, province_name VARCHAR(64) NULL, city_name VARCHAR(64) NULL,
  district_name VARCHAR(64) NULL, scenic_address VARCHAR(500) NULL, scenic_lng VARCHAR(32) NULL, scenic_lat VARCHAR(32) NULL,
  scenic_area_mu VARCHAR(32) NULL, scenic_mountain_river VARCHAR(255) NULL, scenic_grade_level VARCHAR(8) NULL,
  scenic_grade_announce_no VARCHAR(255) NULL, scenic_grade_first_time VARCHAR(32) NULL, scenic_grade_review_time VARCHAR(32) NULL,
  scenic_heritage_cert VARCHAR(500) NULL, scenic_national_title VARCHAR(500) NULL, scenic_operator_name VARCHAR(255) NULL,
  scenic_superior_dept VARCHAR(255) NULL, scenic_tel_consult VARCHAR(255) NULL, scenic_tel_complaint VARCHAR(255) NULL,
  scenic_tel_emergency VARCHAR(255) NULL, scenic_website_url VARCHAR(1000) NULL, scenic_official_appid VARCHAR(255) NULL,
  is_free_flag VARCHAR(8) NULL, ticket_adult_weekday_amt VARCHAR(32) NULL, ticket_adult_peak_amt VARCHAR(32) NULL,
  ticket_adult_low_amt VARCHAR(32) NULL, ticket_preferential_amt VARCHAR(32) NULL, ticket_transit_amt VARCHAR(32) NULL,
  ticket_combo_amt VARCHAR(32) NULL, ticket_advance_days_qty VARCHAR(16) NULL, has_online_ticket_flag VARCHAR(8) NULL,
  open_status_type VARCHAR(32) NULL, open_time_peak VARCHAR(32) NULL, close_time_peak VARCHAR(32) NULL, open_time_low VARCHAR(32) NULL,
  close_time_low VARCHAR(32) NULL, last_entry_time VARCHAR(64) NULL, special_open_rule_desc TEXT NULL, suggest_duration_desc VARCHAR(255) NULL,
  best_season_desc VARCHAR(500) NULL, scenic_main_type VARCHAR(64) NULL, scenic_sub_type VARCHAR(64) NULL, scenic_feature_tags VARCHAR(500) NULL,
  scenic_desc TEXT NULL, scenic_core_spots VARCHAR(1000) NULL, daily_capacity_max_qty VARCHAR(32) NULL, instant_capacity_max_qty VARCHAR(32) NULL,
  last_year_visitor_qty VARCHAR(32) NULL, has_parking_flag VARCHAR(8) NULL, parking_space_qty VARCHAR(32) NULL, has_guide_flag VARCHAR(8) NULL,
  guide_language_type VARCHAR(255) NULL, create_time VARCHAR(32) NULL, update_time VARCHAR(32) NULL, travel_date VARCHAR(16) NULL,
  ctrip_poi_info LONGTEXT NULL, approval TINYINT NOT NULL DEFAULT 0,
  PRIMARY KEY (scenic_id), KEY idx_city (city_name)
) DEFAULT CHARSET=utf8mb4""",
    "ods_image": f"""CREATE TABLE IF NOT EXISTS {_q(T.ods_image)} (
  record_id VARCHAR(64) NOT NULL, poi_id BIGINT NULL, poi_name VARCHAR(255) NULL, scenic_id VARCHAR(64) NOT NULL, scenic_name VARCHAR(255) NULL,
  image_url VARCHAR(512) NOT NULL, lon DOUBLE NULL, lat DOUBLE NULL, province VARCHAR(64) NULL, city VARCHAR(64) NULL, district VARCHAR(64) NULL,
  total_count BIGINT NULL, review_id BIGINT NULL, image_id BIGINT NULL, width INT NULL, height INT NULL, collect_time DATETIME NULL,
  data_source VARCHAR(32) NULL, is_modified TINYINT NOT NULL DEFAULT 0, travel_date INT NOT NULL,
  PRIMARY KEY (record_id, travel_date), KEY idx_scenic (scenic_id), KEY idx_poi (poi_id)
) DEFAULT CHARSET=utf8mb4""",
    "sen_comment": f"""CREATE TABLE IF NOT EXISTS {_q(T.sen_comment)} (
  id BIGINT NOT NULL AUTO_INCREMENT, scenic_id VARCHAR(64) NULL, scenic_name VARCHAR(255) NULL, channel VARCHAR(32) NULL, work_id VARCHAR(64) NULL,
  comment_level VARCHAR(16) NULL, comment_parent_id VARCHAR(64) NULL, comment_id VARCHAR(64) NULL, root_comment_id VARCHAR(64) NULL,
  commenter_id VARCHAR(64) NULL, commenter_name VARCHAR(128) NULL, image_list TEXT NULL, video_list TEXT NULL, location VARCHAR(64) NULL,
  content TEXT NULL, likes INT NULL, sub_comment_count INT NULL, extra_content TEXT NULL, publish_time DATETIME NULL, crawl_time DATETIME NULL,
  source_box VARCHAR(32) NULL, mark_word_tags TEXT NULL,
  comment_uk CHAR(32) GENERATED ALWAYS AS (md5(concat_ws(char(31), scenic_id, channel, work_id, comment_id))) STORED,
  sentiment_label VARCHAR(8) NULL, sentiment_score INT NULL, dimension_tags TEXT NULL, entity_tags TEXT NULL, keyword_tags TEXT NULL,
  aggregation_keyword_tags TEXT NULL, attribution_details TEXT NULL, label_review_flag TINYINT NOT NULL DEFAULT 0,
  PRIMARY KEY (id), UNIQUE KEY uk_comment (comment_uk), KEY idx_scenic (scenic_id), KEY idx_flag (label_review_flag)
) DEFAULT CHARSET=utf8mb4""",
    "cs_session": f"""CREATE TABLE IF NOT EXISTS {_q(T.cs_session)} (
  session_id VARCHAR(64) NOT NULL, channel VARCHAR(64) NULL, visitor_id VARCHAR(64) NULL, scenic_id VARCHAR(64) NULL, scenic_name VARCHAR(255) NULL,
  start_time DATETIME NULL, related_order_id VARCHAR(64) NULL, end_type VARCHAR(32) NULL, satisfaction_score TINYINT NULL,
  session_duration_sec INT NULL, turn_cnt INT NULL, travel_date INT NOT NULL,
  PRIMARY KEY (session_id, travel_date), KEY idx_scenic (scenic_id), KEY idx_date (travel_date)
) DEFAULT CHARSET=utf8mb4""",
    "cs_turn": f"""CREATE TABLE IF NOT EXISTS {_q(T.cs_turn)} (
  session_id VARCHAR(64) NOT NULL, source MEDIUMTEXT NULL, turn_no INT NOT NULL, role VARCHAR(16) NULL, msg_type VARCHAR(16) NULL,
  msg_text TEXT NULL, agent_id VARCHAR(64) NULL, msg_ts DATETIME NULL, travel_date INT NOT NULL,
  PRIMARY KEY (session_id, turn_no, travel_date)
) DEFAULT CHARSET=utf8mb4""",
    "review_legacy": f"""CREATE TABLE IF NOT EXISTS {_q(T.review_legacy)} (
  id BIGINT NOT NULL AUTO_INCREMENT, scenic_id VARCHAR(64) NOT NULL, ctrip_poi_id VARCHAR(32) NULL, ctrip_poi_name VARCHAR(255) NULL,
  ctrip_url VARCHAR(512) NULL, decision VARCHAR(8) NULL, reviewer VARCHAR(64) NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id), KEY idx_scenic (scenic_id)
) DEFAULT CHARSET=utf8mb4""",
}


# ---------------------------------------------------------------- 解析 / 改写 CREATE TABLE
_CONSTRAINT = {"PRIMARY", "KEY", "INDEX", "UNIQUE", "CONSTRAINT", "FULLTEXT", "SPATIAL", "FOREIGN", "CHECK"}
_COMMENT = re.compile(r"\s+COMMENT\s+'(?:[^'\\]|\\.|'')*'", re.IGNORECASE)
_TCOMMENT = re.compile(r"\s*COMMENT\s*=?\s*'(?:[^'\\]|\\.|'')*'", re.IGNORECASE)
_HEAD = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?((?:`[^`]+`|\w+)(?:\.(?:`[^`]+`|\w+))?)\s*\(", re.IGNORECASE)


def _split(body):
    """按顶层逗号切开（括号、引号、反引号里的逗号不算）。"""
    out, buf, depth, quote = [], [], 0, None
    i = 0
    while i < len(body):
        ch = body[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == "'" and i + 1 < len(body):
                buf.append(body[i + 1])
                i += 1
            elif ch == quote:
                if quote == "'" and i + 1 < len(body) and body[i + 1] == "'":
                    buf.append("'")
                    i += 1
                else:
                    quote = None
        elif ch in "'`\"":
            quote = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    if "".join(buf).strip():
        out.append("".join(buf).strip())
    return out


def parse(ddl):
    """CREATE TABLE → (头部 'CREATE TABLE ... (', [定义项], 尾部 ') ...', 表名)。"""
    m = _HEAD.search(ddl)
    if not m:
        raise ValueError("不是 CREATE TABLE 语句")
    start = m.end()
    depth, quote, end = 1, None, None
    for i in range(start, len(ddl)):
        ch = ddl[i]
        if quote:
            if ch == quote and ddl[i - 1] != "\\":
                quote = None
            continue
        if ch in "'`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end is None:
        raise ValueError("CREATE TABLE 括号不配对")
    return ddl[:start], _split(ddl[start:end]), ddl[end:], plain(m.group(1))


def col_name(item):
    first = item.split(None, 1)[0]
    if first.upper() in _CONSTRAINT:
        return None
    return first.strip("`")


def _esc(s):
    return s.replace("\\", "\\\\").replace("'", "''")


def comment_of(item):
    m = _COMMENT.search(item)
    if not m:
        return ""
    raw = m.group(0).split("'", 1)[1][:-1]
    return raw.replace("''", "'").replace("\\'", "'").replace("\\\\", "\\")


def columns(ddl):
    """[(列名, 列定义, 注释)]、表注释。"""
    _, items, tail, _ = parse(ddl)
    cols = [(col_name(it), it, comment_of(it)) for it in items if col_name(it)]
    m = _TCOMMENT.search(tail)
    tc = m.group(0).split("'", 1)[1][:-1].replace("''", "'") if m else ""
    return cols, tc


def commented(ddl, name=None):
    """套上 DOCS 里的表 / 字段注释；DOCS 没写的列保留原注释。一列一行输出。"""
    head, items, tail, tname = parse(ddl)
    tcom, cdocs = docs(name or tname)
    lines = []
    for it in items:
        c = col_name(it)
        if c and cdocs.get(c):
            it = _COMMENT.sub("", it) + f" COMMENT '{_esc(cdocs[c])}'"
        lines.append(it)
    if tcom:
        tail = _TCOMMENT.sub("", tail).rstrip() + f" COMMENT='{_esc(tcom)}'"
    return head.rstrip() + "\n  " + ",\n  ".join(lines) + "\n" + tail.lstrip()


def customer_ddl(key):
    return commented(CUSTOMER_DDL[key], getattr(T, key))
