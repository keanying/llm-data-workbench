"""配置层：全项目只从这里取配置。

读取顺序（后面的覆盖前面的）：
  1. 本文件里的 DEFAULTS（所有配置项和默认值的完整清单）
  2. 项目根目录 config.yaml（可用环境变量 WORKBENCH_CONFIG 或 run.py --config 指定别的文件）
  3. 同目录 config.local.yaml（可选，不进 git：放数据库密码、API Key 等本机私密配置）
  4. 环境变量（见 ENV_MAP，兼容旧版的 MYSQL_HOST / ARK_API_KEY / SCENIC_TABLE 等）

用法：
    from workbench.config import settings
    settings.mysql.host            # 属性访问
    settings.get("llm.model")      # 点号路径
    settings.path("out_dir")       # paths 段里的路径，相对路径按 config.yaml 所在目录解析
"""
import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # 项目根目录（run.py、config.yaml 所在）
PACKAGE = Path(__file__).resolve().parent   # workbench/
WEB_DIR = PACKAGE / "web"                    # 前端静态文件

DEFAULTS = {
    "server": {"host": "127.0.0.1", "port": 8800, "open_browser": True},
    "mysql": {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "", "database": "hq", "charset": "utf8mb4"},
    "llm": {
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "api_key": "",
        "model": "glm-5-3-flash-260828",
        "vision_model": "",
        "timeout_s": 60,
        "thinking": False,
        "web_search": False,
        "max_keyword": 3,
    },
    "poi_review": {"ai_enabled": False, "ai_mode": "all", "ai_min_confidence": 0.8, "ai_auto_approve": True, "cities": []},
    "browser": {
        "channel": "", "executable_path": "", "headless": False, "start_url": "https://you.ctrip.com/", "throttle_ms": 0,
        "profile_dir": ".pw-profile-service", "review_profile_dir": ".pw-profile",
    },
    "paths": {"data_dir": "data", "delivery_dir": "data/delivery", "out_dir": "out", "log_dir": "logs", "debug_dir": "debug"},
    "tables": {
        "scenic": "pft_ai_dim_prd_scenic_base_yr_f",
        "candidate": "scenic_ctrip_candidate",
        "review_legacy": "scenic_ctrip_poi_review",
        "status": "scenic_ctrip_review_status",
        "search_cache": "scenic_ctrip_search_cache",
        "ctrip_master": "ctrip_attraction_master",
        "address_cache": "ctrip_poi_address_cache",
        "image": "scenic_poi_image",
        "image_crawl": "scenic_poi_image_crawl",
        "image_deleted": "scenic_poi_image_deleted",
        "ai_judge_cache": "scenic_ai_judge",
        "settings": "hq_app_settings",
        "ods_image": "ods_prd_poi_image_di",
        "cs_session": "dwd_cus_cs_session_di",
        "cs_turn": "dwd_cus_cs_session_turn_di",
        "guide_eval": "dwd_guide_eval_sample_di",
        "guide_narr": "dwd_guide_narration_sample_di",
        "img_label_task": "dwd_img_label_task_di",
        "img_label_candidate": "dwd_img_label_candidate_di",
        "img_label_feature": "dwd_img_label_feature_di",
        "img_label_step": "dwd_img_label_reason_step_di",
        "watermark": "gen_watermark",
        "cot_label": "dwd_ai_cot_label_di",
        "sen_comment": "src_opinion_social_work_comment_di",  # 客户社交媒体评论表：SEN 直接读，AI 标注结果写回同一行
        "label_run": "dwd_ai_label_run",
        "ticket_price": "dim_prd_scenic_ctrip_ticket_price_f",  # 景区携程门票价格维表：客服扩写报价、推荐票型用
        "scenic_qa": "ods_opr_scenic_qa_detail_di",  # 景区用户问答明细（携程问答：一行一条提问或回答）
    },
    "scenic_table": {"poi_info_column": "ctrip_poi_info", "approval_column": "approval", "columns": {}},
    "ods": {"coord": "wgs84", "auto_partition": True},
    "synth": {"cs_date_end": "", "guide_clip_source_recorder": "录音笔"},
    "data_fix": {"web_search": "", "enrich_web_search": ""},
}

# 环境变量 → 配置项（敏感信息建议只放环境变量；旧版的环境变量名继续有效）
ENV_MAP = {
    "WORKBENCH_HOST": "server.host", "WORKBENCH_PORT": "server.port",
    "MYSQL_HOST": "mysql.host", "MYSQL_PORT": "mysql.port", "MYSQL_USER": "mysql.user", "MYSQL_PASSWORD": "mysql.password", "MYSQL_DB": "mysql.database",
    "ARK_API_KEY": "llm.api_key", "ARK_BASE_URL": "llm.base_url", "ARK_MODEL": "llm.model", "ARK_VISION_MODEL": "llm.vision_model",
    "CITIES": "poi_review.cities",
    "SCENIC_TABLE": "tables.scenic", "CANDIDATE_TABLE": "tables.candidate", "REVIEW_TABLE": "tables.review_legacy", "STATUS_TABLE": "tables.status",
    "CACHE_TABLE": "tables.search_cache", "CTRIP_MASTER_TABLE": "tables.ctrip_master", "ADDR_TABLE": "tables.address_cache",
    "IMAGE_TABLE": "tables.image", "CRAWL_TABLE": "tables.image_crawl", "IMAGE_DELETED_TABLE": "tables.image_deleted", "AI_TABLE": "tables.ai_judge_cache",
    "SETTINGS_TABLE": "tables.settings", "ODS_IMAGE_TABLE": "tables.ods_image", "CS_SESSION_TABLE": "tables.cs_session", "CS_TURN_TABLE": "tables.cs_turn",
    "GUIDE_EVAL_TABLE": "tables.guide_eval", "GUIDE_NARR_TABLE": "tables.guide_narr",
    "IMG_LABEL_TASK_TABLE": "tables.img_label_task", "IMG_LABEL_CAND_TABLE": "tables.img_label_candidate",
    "IMG_LABEL_FEATURE_TABLE": "tables.img_label_feature", "IMG_LABEL_STEP_TABLE": "tables.img_label_step", "WATERMARK_TABLE": "tables.watermark", "COT_LABEL_TABLE": "tables.cot_label", "SEN_COMMENT_TABLE": "tables.sen_comment",
    "LABEL_RUN_TABLE": "tables.label_run", "TICKET_PRICE_TABLE": "tables.ticket_price", "SCENIC_QA_TABLE": "tables.scenic_qa",
    "POI_INFO_COL": "scenic_table.poi_info_column", "APPROVAL_COL": "scenic_table.approval_column", "SCENIC_COLS": "scenic_table.columns",
    "ODS_COORD": "ods.coord", "ODS_AUTO_PARTITION": "ods.auto_partition",
    "CS_DATE_END": "synth.cs_date_end", "GUIDE_CLIP_SOURCE_RECORDER": "synth.guide_clip_source_recorder",
    "DATA_FIX_WEB_SEARCH": "data_fix.web_search", "DATA_FIX_ENRICH_WEB_SEARCH": "data_fix.enrich_web_search",
}


class Section(dict):
    """配置段：既能 settings.mysql.host，也能 settings["mysql"]["host"]。"""

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(f"配置里没有 {k}") from None

    def get(self, key, default=None):
        cur = self
        for part in str(key).split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur


class Settings(Section):
    def __init__(self, data, file=None, sources=()):
        super().__init__(_wrap(data))
        self.__dict__["file"] = file
        self.__dict__["sources"] = list(sources)
        self.__dict__["base"] = Path(file).resolve().parent if file else ROOT

    def path(self, name):
        """paths 段里的路径（如 out_dir）→ 绝对路径；也接受任意相对路径。"""
        v = self.paths.get(name, name) if isinstance(self.get("paths"), dict) else name
        p = Path(os.path.expanduser(str(v)))
        return p if p.is_absolute() else (self.base / p).resolve()

    def rel(self, p):
        """相对路径（按 config.yaml 所在目录）→ 绝对路径。"""
        p = Path(os.path.expanduser(str(p)))
        return p if p.is_absolute() else (self.base / p).resolve()


def _wrap(v):
    if isinstance(v, dict):
        return Section({k: _wrap(x) for k, x in v.items()})
    return v


def _merge(dst, src):
    for k, v in (src or {}).items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v
    return dst


def _coerce(old, raw):
    """环境变量是字符串：按默认值的类型转换。"""
    if isinstance(old, bool):
        return str(raw).strip().lower() not in ("0", "false", "no", "off", "")
    if isinstance(old, int):
        return int(raw)
    if isinstance(old, float):
        return float(raw)
    if isinstance(old, list):
        s = str(raw).strip()
        return [] if s.lower() in ("all", "*", "全部", "") else [x.strip() for x in s.split(",") if x.strip()]
    if isinstance(old, dict):
        return json.loads(raw) if str(raw).strip() else {}
    return raw


def _read_yaml(path):
    try:
        import yaml
    except ImportError as e:
        raise SystemExit("缺少 PyYAML：pip install -r requirements.txt（或直接 python run.py，会自动安装）") from e
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise SystemExit(f"{path} 格式不对：顶层应该是「键: 值」")
    return data


def load(path=None):
    data = copy.deepcopy(DEFAULTS)
    file = Path(path or os.environ.get("WORKBENCH_CONFIG") or ROOT / "config.yaml")
    sources = []
    if file.exists():
        _merge(data, _read_yaml(file))
        sources.append(str(file))
        local = file.with_name(file.stem + ".local" + file.suffix)
        if local.exists():
            _merge(data, _read_yaml(local))
            sources.append(str(local))
    elif path or os.environ.get("WORKBENCH_CONFIG"):
        raise SystemExit(f"找不到配置文件 {file}")
    for env, key in ENV_MAP.items():
        raw = os.environ.get(env)
        if raw in (None, ""):
            continue
        sec, name = key.split(".", 1)
        data[sec][name] = _coerce(data[sec].get(name), raw)
        sources.append(f"环境变量 {env}")
    if isinstance(data["poi_review"].get("cities"), str):
        data["poi_review"]["cities"] = _coerce([], data["poi_review"]["cities"])
    return Settings(data, file if file.exists() else None, sources)


settings = load()


def reload(path=None):
    """重新读配置（run.py --config 用）。已经 import 的模块里算好的常量不会跟着变，所以要在 import 业务模块之前调用。"""
    new = load(path)
    settings.clear()
    settings.update(new)
    settings.__dict__.update(new.__dict__)
    return settings


def masked():
    """给人看的配置（密码、Key 打码）。"""
    d = json.loads(json.dumps(settings))
    for sec, k in (("mysql", "password"), ("llm", "api_key")):
        v = d.get(sec, {}).get(k) or ""
        d[sec][k] = (v[:2] + "****" + v[-2:] if len(v) > 6 else "****") if v else ""
    return d
