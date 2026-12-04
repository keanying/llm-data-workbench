"""前身项目（hq_data/tools/q_data）的交付数据入库：五个数据集的原始交付文件 → 对应的 MySQL 表，入库后在「原始语料」里能翻看。

    python run.py import-delivery                   # 五个都导（空表才导；表没有先按项目建表语句建）
    python run.py import-delivery --only cs,sen     # 只导这几个：cs 客服会话 / narr 个性化讲解 / eval 讲解内容评价 / sen 游客反馈情感 / img 景区景点图片
    python run.py import-delivery --append          # 表里已有数据也导（主键 / 唯一键重复的跳过，不覆盖）

文件放交付数据目录（config.yaml paths.delivery_dir，默认 data/delivery）：<名称>.json / .jsonl / .csv，或者原样的 <名称>.zip
（不用解压，压缩包里的中文文件名乱码也没关系）。从 hq_data 拷：tools/q_data/* → data/delivery/。

    客服会话.zip        → 客服会话表 + 逐轮表（一通一行 / 一句一行；source 溯源 JSON 存在每一轮上）
    个性化讲解.zip      → NAR 个性化讲解样本表（完整样本 JSON 在 record_json）
    讲解内容评价.zip    → GE 讲解内容评价样本表（完整样本 JSON 在 record_json）
    游客反馈情感.zip    → 客户评论表（携程点评：评论 ID → comment_id，景区 → scenic_id，评分等放 extra_content；用户 ID 按评论人隐私列存，不展示）
    景区景点图片.zip    → 景点图片交付表（列名一致，travel_date 取采集日期）
"""
import argparse
import csv
import io
import json
import zipfile
from pathlib import Path

from workbench.config import settings
from workbench.repositories import table_docs

T = settings.tables
# 键: (文件名, [写哪些表（config 键）], 说明)
DATASETS = {
    "cs": ("客服会话", ["cs_session", "cs_turn"], "智能客服对话"),
    "narr": ("个性化讲解", ["guide_narr"], "子景点个性化讲解"),
    "eval": ("讲解内容评价", ["guide_eval"], "讲解内容评价"),
    "sen": ("游客反馈情感", ["sen_comment"], "游客反馈情感"),
    "img": ("景区景点图片", ["ods_image"], "景区景点图片"),
}
BATCH = 500


def delivery_dir():
    return settings.path("delivery_dir")


def locate(key):
    """交付文件在哪：<名称>.json / .jsonl / .csv（解压出来的优先）→ <名称>.zip；都没有返回 None。"""
    name = DATASETS[key][0]
    d = delivery_dir()
    for ext in (".json", ".jsonl", ".csv", ".zip"):
        if (d / f"{name}{ext}").is_file():
            return d / f"{name}{ext}"
    return None


def dataset_of(table):
    """表名（不带库名）→ 由哪个交付数据集写入（没有返回 None）。"""
    n = table_docs.plain(table)
    for k, (_, keys, _) in DATASETS.items():
        if any(n == table_docs.plain(getattr(T, x)) for x in keys):
            return k
    return None


def _open(path):
    """打开交付文件，返回 (文本流, 格式 json / csv)。zip 取里面第一个 json / jsonl / csv。"""
    path = Path(path)
    if path.suffix.lower() == ".zip":
        z = zipfile.ZipFile(path)
        inner = [n for n in z.namelist() if n.lower().endswith((".json", ".jsonl", ".csv"))]
        if not inner:
            raise ValueError(f"{path.name} 里没有 json / csv 文件")
        fmt = "csv" if inner[0].lower().endswith(".csv") else "json"
        return io.TextIOWrapper(z.open(inner[0]), encoding="utf-8-sig", newline="" if fmt == "csv" else None), fmt
    fmt = "csv" if path.suffix.lower() == ".csv" else "json"
    return path.open(encoding="utf-8-sig", newline="" if fmt == "csv" else None), fmt


def records(path):
    """逐条读交付文件（大文件不整读）：JSON 数组一行一条 / JSONL 逐行；不是一行一条的（排版过的 JSON）重新整读。CSV 逐行 dict。"""
    fh, fmt = _open(path)
    done = 0
    with fh:
        if fmt == "csv":
            yield from csv.DictReader(fh)
            return
        for line in fh:
            t = line.strip().rstrip(",")
            if t in ("[", "]", ""):
                continue
            try:
                r = json.loads(t) if t.startswith("{") and t.endswith("}") else None
            except ValueError:
                r = None
            if not isinstance(r, dict):
                break  # 不是一行一条：下面整读
            done += 1
            yield r
        else:
            return
    fh, _ = _open(path)
    with fh:
        data = json.loads(fh.read())
    yield from (data if isinstance(data, list) else [data])[done:]


# ---------------------------------------------------------------- 一条 → 行
def _none(v):
    return None if v is None or (isinstance(v, str) and v.strip() in ("", "null", "NULL", "None")) else v


def _int(v):
    """整数列：图片 ID、点评 ID 是 63 位整数，先按整数解析（转 float 会丢精度），带小数点的（如 5.0）再按 float。"""
    v = _none(v)
    if v is None:
        return None
    try:
        return int(str(v).strip())
    except ValueError:
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None


def _float(v):
    v = _none(v)
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


SEN_COLS = ("scenic_id", "scenic_name", "channel", "work_id", "comment_level", "comment_parent_id", "comment_id", "root_comment_id",
            "commenter_id", "image_list", "content", "likes", "publish_time", "extra_content")


def sen_row(r):
    """游客反馈情感 CSV 一行（携程点评）→ 客户评论表一行。用户 ID 进评论人隐私列（工作台不展示）；评分、出游类型、商家回复等进 extra_content。"""
    imgs = _none(r.get("images"))
    if imgs and not str(imgs).lstrip().startswith("["):
        imgs = json.dumps([u for u in str(imgs).split(",") if u.strip()], ensure_ascii=False)
    extra = {k: _none(r.get(k)) for k in ("rating", "user_level", "travel_type", "reply", "content_len", "is_deleted") if _none(r.get(k)) is not None}
    extra["from"] = "交付数据 · 游客反馈情感"
    cid = _none(r.get("review_id"))
    return (_none(r.get("poi_id")), _none(r.get("poi_name")), _none(r.get("source")) or "ctrip", None, "level_1", None, cid, cid,
            _none(r.get("user_id")), imgs, _none(r.get("content")), _int(r.get("useful_count")), _none(r.get("publish_time")),
            json.dumps(extra, ensure_ascii=False))


IMG_COLS = ("record_id", "poi_id", "poi_name", "scenic_id", "scenic_name", "image_url", "lon", "lat", "province", "city", "district", "total_count",
            "review_id", "image_id", "width", "height", "collect_time", "data_source", "is_modified", "travel_date")


def img_row(r):
    ct = _none(r.get("collect_time"))
    td = _int(r.get("travel_date")) or (int(str(ct)[:10].replace("-", "")) if ct else None)
    if not _none(r.get("record_id")) or not td:
        return None
    return (r["record_id"], _int(r.get("poi_id")), _none(r.get("poi_name")), _none(r.get("scenic_id")), _none(r.get("scenic_name")), _none(r.get("image_url")),
            _float(r.get("lon")), _float(r.get("lat")), _none(r.get("province")), _none(r.get("city")), _none(r.get("district")), _int(r.get("total_count")),
            _int(r.get("review_id")), _int(r.get("image_id")), _int(r.get("width")), _int(r.get("height")), ct, _none(r.get("data_source")),
            _int(r.get("is_modified")) or 0, td)


def rows_for(key, table_key, rec):
    """一条交付记录 → 要写进 table_key 这张表的行（列见 columns_for）。"""
    from workbench.services.synth import cs_synth, guide_synth
    if table_key == "cs_session":
        return [cs_synth.session_row(rec)]
    if table_key == "cs_turn":
        return cs_synth.turn_rows(rec)
    if table_key == "guide_narr":
        return [guide_synth.sample_row("narr", rec)]
    if table_key == "guide_eval":
        return [guide_synth.sample_row("eval", rec)]
    if table_key == "sen_comment":
        return [sen_row(rec)] if _none(rec.get("review_id")) else []
    if table_key == "ods_image":
        r = img_row(rec)
        return [r] if r else []
    raise ValueError(table_key)


def columns_for(table_key):
    from workbench.services.synth import cs_synth, guide_synth
    return {"cs_session": cs_synth.SESSION_COLS, "cs_turn": cs_synth.TURN_COLS, "guide_narr": guide_synth.NARR_COLS,
            "guide_eval": guide_synth.EVAL_COLS, "sen_comment": SEN_COLS, "ods_image": IMG_COLS}[table_key]


# ---------------------------------------------------------------- 写库
def write(conn, key, table_keys=None, log=print, should_stop=lambda: False):
    """把数据集 key 的交付文件写进 conn 所在库的表（INSERT IGNORE：主键 / 唯一键重复的跳过，不覆盖）。
    table_keys = 只写这几张（config 键，默认这个数据集的全部表）。conn 是 autocommit=False 的连接。返回 {表名: 写入行数}；文件不在返回 None。"""
    path = locate(key)
    if not path:
        return None
    keys = table_keys or DATASETS[key][1]
    names = {k: table_docs.plain(getattr(T, k)) for k in keys}
    sql = {k: f"INSERT IGNORE INTO `{names[k]}` ({', '.join(columns_for(k))}) VALUES ({','.join(['%s'] * len(columns_for(k)))})" for k in keys}
    got = {names[k]: 0 for k in keys}
    pend = {k: [] for k in keys}
    bad = seen = 0

    def flush(k):
        if pend[k]:
            with conn.cursor() as cur:
                got[names[k]] += cur.executemany(sql[k], pend[k]) or 0
            pend[k] = []

    log(f"读 {path.name} → {'、'.join(names.values())}")
    try:
        for rec in records(path):
            if should_stop():
                log("已停止")
                break
            seen += 1
            for k in keys:
                try:
                    pend[k] += rows_for(key, k, rec)
                except (KeyError, TypeError, ValueError, IndexError):
                    bad += 1
                    continue
                if len(pend[k]) >= BATCH:
                    flush(k)
            if seen % 20000 == 0:
                conn.commit()
                log(f"  已读 {seen:,} 条")
        for k in keys:
            flush(k)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    log(f"  {DATASETS[key][0]}：读 {seen:,} 条，写入 " + "、".join(f"{n} {c:,} 行" for n, c in got.items())
        + (f"；{bad:,} 条格式不对跳过" if bad else ""))
    return got


def main(argv=None):
    from workbench.services.ops import db_migrate as dm
    from workbench.services.ops import table_sync
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="只导这几个，逗号分隔：" + " / ".join(f"{k} {v[0]}" for k, v in DATASETS.items()))
    ap.add_argument("--append", action="store_true", help="表里已有数据也导（重复的跳过）；默认只往空表里导")
    a = ap.parse_args(argv)
    keys = [x.strip() for x in a.only.split(",") if x.strip()] or list(DATASETS)
    bad = [k for k in keys if k not in DATASETS]
    if bad:
        raise SystemExit(f"不认识：{'、'.join(bad)}；可选 {'、'.join(DATASETS)}")
    p = dm.source_from_settings()
    table_sync.ensure_database(p)
    conn = table_sync.connect(p, autocommit=False)
    try:
        with conn.cursor() as cur:
            have, opts = table_sync.existing(cur), table_sync.table_opts(cur)
        for k in keys:
            if not locate(k):
                print(f"- {DATASETS[k][0]}：{delivery_dir()} 下没有 {DATASETS[k][0]}.zip / .json / .csv，跳过")
                continue
            todo = []
            with conn.cursor() as cur:
                for tk in DATASETS[k][1]:
                    n = table_docs.plain(getattr(T, tk))
                    if n not in have:
                        table_sync.create(cur, n, opts)
                        have.add(n)
                        print(f"  建表 {n}")
                    if a.append or table_sync.is_empty(cur, n):
                        todo.append(tk)
                    else:
                        print(f"- {n} 里已有数据，不导（要追加加 --append）")
            conn.commit()
            if todo:
                write(conn, k, todo)
    finally:
        conn.close()
    return 0
