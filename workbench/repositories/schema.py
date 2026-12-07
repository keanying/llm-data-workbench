"""数据访问层 · 表结构：工作台用到的全部表名（config.yaml 的 tables 段）、客户景区表字段映射、建表语句、排序规则对齐。"""
import re
from workbench.config import settings
from workbench.core.db import DB, ident, table_exists
from workbench.repositories.table_docs import commented

T = settings.tables  # 表名都在 config.yaml 的 tables 段


SCENIC_TABLE = ident(T.scenic)
CANDIDATE_TABLE = ident(T.candidate)
REVIEW_TABLE = ident(T.review_legacy)  # 旧版明细表，仅用于一次性迁移
POI_INFO_NAME = settings.scenic_table.poi_info_column
POI_INFO = ident(POI_INFO_NAME)  # 客户景区表上存结果的字段：[{"poiId":..,"poiName":..,"poiUri":..}]
APPROVAL_NAME = settings.scenic_table.approval_column
APPROVAL = ident(APPROVAL_NAME)  # 客户景区表上的审核状态：1-已审核 0-未审核
APPROVED = f"COALESCE(s.{APPROVAL}, 0) = 1"
STATUS_TABLE = ident(T.status)
CACHE_TABLE = ident(T.search_cache)
MASTER_TABLE = ident(T.ctrip_master)
ADDR_TABLE = ident(T.address_cache)
IMAGE_TABLE = ident(T.image)
CRAWL_TABLE = ident(T.image_crawl)
AI_TABLE = ident(T.ai_judge_cache)
DELETED_TABLE = ident(T.image_deleted)
SETTINGS_TABLE = ident(T.settings)
SETTINGS_DDL = commented(f"""CREATE TABLE IF NOT EXISTS {SETTINGS_TABLE} (
  scope VARCHAR(32) NOT NULL COMMENT '哪套设置：service = 工作台', name VARCHAR(64) NOT NULL, value TEXT NULL COMMENT 'JSON',
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (scope, name)
) DEFAULT CHARSET=utf8mb4 COMMENT='工作台设置（AI 判断、核对、图片采集、浏览器）'""")
# 交付表（你建好的分区天表）。不存在时只写工具自己的 scenic_poi_image
ODS_TABLE = ident(T.ods_image)
ODS_COORD = str(settings.ods.coord or "wgs84").lower()          # wgs84：客户景区坐标(GCJ02)换算成 WGS84 再写；gcj02：原样写
ODS_AUTO_PARTITION = bool(settings.ods.auto_partition)  # 当天没有分区时自动 ADD PARTITION
COLS = {
    "id": "scenic_id", "name": "scenic_name", "alias": "scenic_alias",
    "province": "province_name", "city": "city_name", "district": "district_name",
    "address": "scenic_address", "lng": "scenic_lng", "lat": "scenic_lat",
    "grade": "scenic_grade_level", "core_spots": "scenic_core_spots",
}
COLS.update(settings.scenic_table.columns or {})  # config.yaml scenic_table.columns：字段名不同时映射
C = {k: ident(v) for k, v in COLS.items()}
# 默认全国；config.yaml poi_review.cities 或 --cities 只看这些城市（按给定顺序依次跑）。运行中只原地修改这个列表
DEFAULT_CITIES = list(settings.poi_review.cities or [])
GRADE_ORDER = f"FIELD(s.{C['grade']},'5A','4A','3A','2A','1A')"

DDL = [
    f"""CREATE TABLE IF NOT EXISTS {STATUS_TABLE} (
  scenic_id VARCHAR(64) PRIMARY KEY,
  status VARCHAR(8) NOT NULL COMMENT 'done=已核对 skip=跳过',
  note VARCHAR(500) NULL,
  reviewer VARCHAR(64) NULL,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) DEFAULT CHARSET=utf8mb4 COMMENT='景区核对进度'""",
    f"""CREATE TABLE IF NOT EXISTS {CACHE_TABLE} (
  keyword VARCHAR(255) PRIMARY KEY COMMENT '搜索关键词',
  item_qty INT NULL,
  capture VARCHAR(16) NULL COMMENT 'network=页面自身请求的返回 dom=下拉DOM',
  result_json MEDIUMTEXT NULL COMMENT '解析后的结果列表',
  searched_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) DEFAULT CHARSET=utf8mb4 COMMENT='携程页面搜索结果缓存（预抓取/实时搜索都会写）'""",
    f"""CREATE TABLE IF NOT EXISTS {ADDR_TABLE} (
  ctrip_key VARCHAR(128) PRIMARY KEY COMMENT 'poi:<poiId> 或 biz:<businessId>',
  ctrip_poi_id VARCHAR(32) NULL, ctrip_business_id VARCHAR(32) NULL,
  ctrip_poi_name VARCHAR(255) NULL,
  address VARCHAR(500) NULL COMMENT '携程详情页上的地址',
  page_url VARCHAR(512) NULL,
  fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  KEY idx_poi (ctrip_poi_id), KEY idx_biz (ctrip_business_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='携程 POI 地址缓存（打开详情页读取）'""",
]
DDL += [
    f"""CREATE TABLE IF NOT EXISTS {DELETED_TABLE} (
  record_id VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '被删除图片的 record_id（再次采集时跳过）',
  scenic_id VARCHAR(64) NULL, poi_id BIGINT NULL, image_url VARCHAR(512) NULL,
  deleted_by VARCHAR(64) NULL, deleted_at DATETIME DEFAULT CURRENT_TIMESTAMP
) DEFAULT CHARSET=utf8mb4 COMMENT='人工删除的点评图片（不再采集、不进交付表）'""",
    f"""CREATE TABLE IF NOT EXISTS {AI_TABLE} (
  scenic_id VARCHAR(64) NOT NULL, sig CHAR(40) NOT NULL COMMENT '模型 + 候选集合的签名',
  model VARCHAR(128) NULL, result JSON NULL COMMENT 'AI 判断结果（每个 POI 保留与否、置信度、理由）',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (scenic_id, sig)
) DEFAULT CHARSET=utf8mb4 COMMENT='AI 辅助核对结果缓存'""",
    f"""CREATE TABLE IF NOT EXISTS {IMAGE_TABLE} (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  record_id VARCHAR(64) NULL COMMENT '记录ID：img_<景区ID>_<image_id>，由图片链接算出，同一景区同一张图永远相同',
  poi_id BIGINT NOT NULL COMMENT '携程 poiId',
  poi_name VARCHAR(255) NULL COMMENT '携程 POI 名称',
  scenic_id VARCHAR(64) NOT NULL COMMENT '客户景区ID',
  scenic_name VARCHAR(255) NULL,
  image_url VARCHAR(512) NOT NULL COMMENT '点评图片（imageSrcUrl，W_640）',
  image_thumb_url VARCHAR(512) NULL COMMENT '缩略图（imageThumbUrl）',
  lon DOUBLE NULL COMMENT '景区经度（客户景区表）', lat DOUBLE NULL COMMENT '景区纬度（客户景区表）',
  province VARCHAR(64) NULL, city VARCHAR(64) NULL, district VARCHAR(64) NULL,
  total_count BIGINT NULL COMMENT '该 POI 图片总数（主页 __NEXT_DATA__ poiDetail.imageInfo.imageCount）',
  comment_total INT NULL COMMENT '该 POI 点评总数（getCommentCollapseList.totalCount）',
  review_id BIGINT NULL COMMENT '点评 commentId',
  image_id BIGINT NOT NULL COMMENT '图片ID：由图片链接的文件名算出（sha1 前 16 位十六进制转十进制，取 63 位）',
  ctrip_image_id BIGINT NULL COMMENT '携程接口里的 imageId',
  old_record_id VARCHAR(64) NULL COMMENT '旧版 record_id（img_<采集日期>_<序号>），迁移时保留',
  width INT NULL, height INT NULL,
  review_score DOUBLE NULL COMMENT '点评评分', review_publish_time DATETIME NULL COMMENT '点评发布时间',
  review_content TEXT NULL COMMENT '点评内容', review_url VARCHAR(512) NULL COMMENT '点评详情页', tourist_type VARCHAR(32) NULL COMMENT '出游类型',
  collect_time DATETIME NOT NULL COMMENT '采集时间',
  data_source VARCHAR(32) NOT NULL DEFAULT 'OTA-图片爬取',
  is_modified TINYINT NOT NULL DEFAULT 0 COMMENT '是否人工修改过：0-否 1-是',
  mask_qty SMALLINT NULL COMMENT '打码区个数：NULL-还没检测 0-没有 -1-图片打不开',
  mask_regions JSON NULL COMMENT '打码区（人脸等），bbox 按宽高归一化到 0~1000',
  mask_source VARCHAR(16) NULL COMMENT 'auto-自动检测 manual-人工改过',
  mask_at DATETIME NULL COMMENT '打码区更新时间',
  UNIQUE KEY uk_scenic_poi_image (scenic_id, poi_id, image_id),
  KEY idx_poi (poi_id), KEY idx_record (record_id), KEY idx_review (review_id), KEY idx_image (image_id), KEY idx_mask (mask_qty)
) DEFAULT CHARSET=utf8mb4 COMMENT='景点图像识别：携程点评图片'""",
    f"""CREATE TABLE IF NOT EXISTS {CRAWL_TABLE} (
  scenic_id VARCHAR(64) NOT NULL, poi_id BIGINT NOT NULL,
  poi_name VARCHAR(255) NULL, poi_uri VARCHAR(512) NULL,
  status VARCHAR(16) NULL COMMENT 'running / done / empty(无图) / limited(疑似限流，待重采) / interrupted(浏览器重建打断，待重采) / partial / failed',
  pages_done INT NOT NULL DEFAULT 0 COMMENT '已翻到第几页',
  total_count INT NULL COMMENT '点评总数', review_qty INT NOT NULL DEFAULT 0 COMMENT '已读点评数',
  image_qty INT NOT NULL DEFAULT 0 COMMENT '已入库图片数',
  message VARCHAR(500) NULL,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (scenic_id, poi_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='点评图片采集进度（断点续采）'""",
]
DDL = [commented(d) for d in DDL]  # 表 / 字段注释统一取 table_docs
MASTER_DDL = commented(f"""CREATE TABLE IF NOT EXISTS {MASTER_TABLE} (
  ctrip_poi_id VARCHAR(32) PRIMARY KEY, ctrip_business_id VARCHAR(32) NULL,
  attraction_name VARCHAR(255) NULL, city_name VARCHAR(64) NULL, district_name VARCHAR(64) NULL,
  business_area_name VARCHAR(255) NULL, attraction_address VARCHAR(500) NULL, poi_type VARCHAR(64) NULL,
  attraction_level VARCHAR(8) NULL, gcj02_lng DOUBLE NULL, gcj02_lat DOUBLE NULL, ctrip_url VARCHAR(512) NULL,
  KEY idx_biz (ctrip_business_id)
) DEFAULT CHARSET=utf8mb4 COMMENT='携程景区主档（来自交付数据 dim.dim_prd_attraction_df，用于补地址）'""")


_NAME = re.compile(r"^[A-Za-z0-9_]+$")


def _scenic_schema_table():
    parts = SCENIC_TABLE.replace("`", "").split(".")
    return (parts[0], parts[1]) if len(parts) == 2 else (DB["database"], parts[0])


def scenic_charset(cur):
    """客户景区表 scenic_id 字段的字符集/排序规则；自建表跟它保持一致，避免关联时报 1267 Illegal mix of collations。"""
    schema, table = _scenic_schema_table()
    cur.execute("""SELECT character_set_name AS cs, collation_name AS co FROM information_schema.columns
                   WHERE table_schema=%s AND table_name=%s AND column_name=%s""", (schema, table, COLS["id"]))
    r = cur.fetchone()
    if r and r["cs"] and r["co"] and _NAME.match(r["cs"]) and _NAME.match(r["co"]):
        return r["cs"], r["co"]
    return "utf8mb4", None


def charset_clause(cur):
    cs, co = scenic_charset(cur)
    return f"DEFAULT CHARSET={cs}" + (f" COLLATE={co}" if co else "")


def align_collation(cur, quoted_table, column="scenic_id"):
    """已存在的自建表排序规则和客户景区表不一致时，整表转换（表都很小）。"""
    cs, co = scenic_charset(cur)
    if not co or not table_exists(cur, quoted_table):
        return False
    name = quoted_table.replace("`", "").split(".")
    schema, table = (name[0], name[1]) if len(name) == 2 else (DB["database"], name[0])
    cur.execute("""SELECT collation_name AS co FROM information_schema.columns
                   WHERE table_schema=%s AND table_name=%s AND column_name=%s""", (schema, table, column))
    r = cur.fetchone()
    if r and r["co"] and r["co"] != co:
        cur.execute(f"ALTER TABLE {quoted_table} CONVERT TO CHARACTER SET {cs} COLLATE {co}")
        print(f"已把 {quoted_table} 的排序规则从 {r['co']} 转为 {co}（与客户景区表一致）", flush=True)
        return True
    return False


OLD_RECORD_RE = r"^img_[0-9]{8}_[0-9]+$"

# 采集失败里不会因重试而好转的（缺页面 ID、没有图片）：不再重采
PERMANENT_FAIL = ("页面上的 poiId", "没读到第一页点评", "该 POI 没有图片数据")
