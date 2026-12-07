"""数据访问层 · 工作台设置：hq_app_settings 表读写，以及 Prefs / DbPrefs（设置存 MySQL，文件做备份）。"""
import json
from workbench.core import llm
from workbench.repositories import schema
from workbench.core.db import cursor
from workbench.repositories.schema import SETTINGS_DDL, SETTINGS_TABLE


def settings_load(scope="service"):
    """读工作台设置（{名称: 值}）；表不存在时先建。"""
    with cursor() as cur:
        cur.execute(SETTINGS_DDL)
        cur.execute(f"SELECT name, value FROM {SETTINGS_TABLE} WHERE scope=%s", (scope,))
        out = {}
        for r in cur.fetchall():
            try:
                out[r["name"]] = json.loads(r["value"]) if r["value"] is not None else None
            except ValueError:
                out[r["name"]] = r["value"]
    return out


def settings_save(scope, values, drop=()):
    """设置写进数据库（有就更新）；drop 里的项从数据库删掉（恢复成跟 config.yaml 走）。"""
    with cursor() as cur:
        cur.execute(SETTINGS_DDL)
        if drop:
            cur.execute(f"DELETE FROM {SETTINGS_TABLE} WHERE scope=%s AND name IN ({','.join(['%s'] * len(drop))})", (scope, *drop))
        if values:
            cur.executemany(f"""INSERT INTO {SETTINGS_TABLE} (scope, name, value) VALUES (%s, %s, %s)
                            ON DUPLICATE KEY UPDATE value=VALUES(value)""",
                            [(scope, k, json.dumps(v, ensure_ascii=False)) for k, v in values.items()])


class Prefs(dict):
    """工作台设置（核对、采集、浏览器、AI 判断）。AI 相关项的默认值来自 config.yaml（llm.DEFAULTS），
    和默认值相同的不保存——这样改 config.yaml 能生效，页面上改过的才固定下来。"""

    def __init__(self, path):
        super().__init__(reviewer="", throttle_ms=2500, sight_only=False, auto_search=True, input_selector="",
                         panel_width=560, push_page=False, auto_address=False, auto_keep_similar=True, auto_approve=True, auto_approve_delay_ms=2000, auto_collect=True, collect_max_pages=20, collect_max_images=300, collect_empty_pages=10, collect_limit_streak=3, collect_cooldown_min=30, collect_daily_poi_cap=0, browser_restart_min=20, face_auto=True, face_label=True, search_more=True, search_core_spots=False, max_extra=8, idle_skip=True, idle_skip_sec=10,
                         filters=dict(city="", grade="", status="todo", q=""), **llm.DEFAULTS)
        self.path = path
        if path.exists():
            self.update(json.loads(path.read_text(encoding="utf-8")))

    def persisted(self):
        """要保存的项，以及要从存储里去掉的项（AI 相关、和 config.yaml 默认值一样的）。"""
        keep, drop = {}, []
        for k, v in self.items():
            if k in llm.DEFAULTS and v == llm.DEFAULTS[k]:
                drop.append(k)
            else:
                keep[k] = v
        return keep, drop

    def save(self):
        self.path.write_text(json.dumps(self.persisted()[0], ensure_ascii=False, indent=2), encoding="utf-8")


class DbPrefs(Prefs):
    """工作台设置存在 MySQL（表 hq_app_settings），不怕删浏览器目录；同时写一份文件当备份。
    第一次用时把原来浏览器目录里 hq_prefs.json 的设置迁进数据库。数据库连不上时退回只用文件。"""
    def __init__(self, path, scope="service", readonly=False):
        super().__init__(path)
        self.scope, self.readonly, self.storage = scope, readonly, "文件"
        try:
            stored = settings_load(scope)
            if stored:
                self.update(stored)
            elif not readonly:
                settings_save(scope, *self.persisted())
                print(f"已把设置（{path}）迁进数据库表 {schema.SETTINGS_TABLE}", flush=True)
            self.storage = f"MySQL 表 {schema.SETTINGS_TABLE.strip('`')}"
        except Exception as e:  # noqa: BLE001
            print(f"读数据库里的设置失败，先用文件 {path}：{type(e).__name__}: {e}", flush=True)

    def save(self):
        if self.readonly:
            return
        try:
            settings_save(self.scope, *self.persisted())
            self.storage = f"MySQL 表 {schema.SETTINGS_TABLE.strip('`')}"
        except Exception as e:  # noqa: BLE001
            print(f"设置写数据库失败（已写文件）：{type(e).__name__}: {e}", flush=True)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            super().save()  # 文件备份
        except OSError:
            pass
