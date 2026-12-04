"""数据地图：表清单（37 张，覆盖 config tables 段 + import-ref 参考资料表）、打码、数据源密码不回显、迁移参数校验。"""
import json
from pathlib import Path

import pytest

from workbench.config import settings
from workbench.services.importers import import_ref_data as ref
from workbench.services.ops import datamap as dmap


class FakePrefs(dict):
    saved = 0

    def save(self):
        self.saved += 1


def test_catalog_is_all_project_tables():
    cat = dmap.catalog()
    names = [t["name"] for t in cat]
    assert len(names) == len(set(names)) == 37
    keys = {t["key"] for t in cat}
    assert len(list(settings.tables.keys())) == 25
    for k in settings.tables.keys():  # config.yaml tables 段每张都在地图上
        assert k in keys and getattr(settings.tables, k).split(".")[-1] in names, k
    refs = set(ref.CS_PK) | {dmap.GUIDE.format(e) for e in ref.GUIDE_COMMENT} | {
        "dwd_ref_red_attraction_qa_df", "dwd_ref_woz_dialogue_df", "dwd_ref_woz_dialogue_turn_df"}
    assert refs <= set(names)
    assert {t["group"] for t in cat} == {g for g, _, _ in dmap.GROUPS}


def test_find_rejects_other_tables():
    with pytest.raises(ValueError):
        dmap.find("mysql.user")
    with pytest.raises(ValueError):
        dmap.find("information_schema")


def test_settings_table_blocked():
    t = dmap.find(settings.tables.settings)
    assert t["blocked"]
    with pytest.raises(PermissionError):
        dmap.preview({"host": "x", "port": 1, "user": "u", "database": "d"}, settings.tables.settings)


def test_masking():
    sen = dmap.find(settings.tables.sen_comment)
    assert dmap._masked(sen, "commenter_id") and dmap._masked(sen, "commenter_name")
    assert not dmap._masked(sen, "content")
    other = dmap.find(settings.tables.image)
    assert not dmap._masked(other, "commenter_name")
    for col in ("password", "db_passwd", "api_key", "ai_api_key", "access_token", "client_secret"):
        assert dmap._masked(other, col), col
    ex = json.loads(dmap._clean_extra(json.dumps({"score": 5, "user_avatar": "a.jpg", "detail_url": "http://x"})))
    assert ex == {"score": 5}


def test_cell_format():
    from datetime import datetime
    from decimal import Decimal
    assert dmap.cell(b"\x00\x01") == "<二进制 2 字节>"
    assert dmap.cell(Decimal("1.50")) == 1.5
    assert dmap.cell(datetime(2026, 1, 2, 3, 4, 5)) == "2026-01-02 03:04:05"
    assert dmap.cell("x" * (dmap.CELL_MAX + 5)).endswith(f"（共 {dmap.CELL_MAX + 5:,} 字）")


def test_data_source_password_never_returned():
    p = FakePrefs()
    r = dmap.save(p, {"name": "测试", "host": "10.0.0.1", "port": 3307, "user": "u", "password": "secret1", "database": "db1"})
    assert "password" not in r and r["has_password"] and not r["builtin"]
    sid = r["id"]
    assert all("password" not in dmap.public(s) for s in dmap.sources(p))
    dmap.save(p, {"id": sid, "name": "测试", "host": "10.0.0.2", "port": 3307, "user": "u", "password": "", "database": "db1"})
    assert dmap.get(p, sid)["password"] == "secret1" and dmap.get(p, sid)["host"] == "10.0.0.2"  # 留空不改
    dmap.save(p, {"id": sid, "name": "测试", "host": "10.0.0.2", "user": "u", "password": "****", "database": "db1"})
    assert dmap.get(p, sid)["password"] == "secret1"
    dmap.save(p, {"id": sid, "name": "测试", "host": "10.0.0.2", "user": "u", "password": "__clear__", "database": "db1"})
    assert dmap.get(p, sid)["password"] == ""
    with pytest.raises(ValueError):
        dmap.save(p, {"name": "测试", "host": "h", "user": "u", "database": "d"})  # 重名
    with pytest.raises(ValueError):
        dmap.save(p, {"id": "default", "name": "x", "host": "h", "user": "u", "database": "d"})
    with pytest.raises(ValueError):
        dmap.save(p, {"name": "y", "host": "h", "user": "u", "database": "bad name;"})
    with pytest.raises(ValueError):
        dmap.delete(p, "default")
    dmap.delete(p, sid)
    assert [s["id"] for s in dmap.sources(p)] == ["default"]


def test_settings_api_hides_data_sources():
    from workbench.services.poi import review
    p = FakePrefs(data_sources=[{"id": "ds_1", "password": "x"}], ai_api_key="")
    assert "data_sources" not in review.public_prefs(p)


def test_migration_validation():
    p = FakePrefs()
    a = dmap.save(p, {"name": "目标", "host": "10.9.9.9", "user": "u", "password": "pw", "database": "t1"})["id"]
    with pytest.raises(ValueError, match="同一个"):
        dmap.start(p, {"from": "default", "to": "default", "tables": [settings.tables.image]})
    with pytest.raises(ValueError, match="没选表"):
        dmap.start(p, {"from": "default", "to": a, "tables": []})
    with pytest.raises(ValueError, match="不是工作台的表"):
        dmap.start(p, {"from": "default", "to": a, "tables": ["mysql_user"]})
    with pytest.raises(ValueError, match="输入目标库名 t1"):
        dmap.start(p, {"from": "default", "to": a, "tables": [settings.tables.image], "if_exists": "drop"})
    with pytest.raises(ValueError, match="AI Key"):
        dmap.start(p, {"from": "default", "to": a, "tables": [settings.tables.settings]})
    with pytest.raises(ValueError):
        dmap.options({"mode": "upsert"})
    o = dmap.options({"workers": 99, "schema_only": 1})
    assert o.workers == 8 and o.schema_only and o.if_exists == "keep" and o.mode == "ignore" and o.verify


def test_routes_registered():
    from workbench.api import routes
    from workbench.api.routes import datamap as r
    assert r.register and routes
    src = Path(r.__file__).read_text(encoding="utf-8")
    for path in ("/api/datasources", "/api/dm/tables", "/api/dm/table", "/api/dm/preview", "/api/dm/migrate", "/api/dm/migrations/{jid}/stop"):
        assert f'"{path}"' in src


def test_ensure_validation(monkeypatch):
    p = FakePrefs()
    a = dmap.save(p, {"name": "新库", "host": "10.9.9.9", "user": "u", "password": "pw", "database": "t1"})["id"]
    with pytest.raises(ValueError, match="不是工作台的表"):
        dmap.start_ensure(p, {"ds": a, "tables": ["mysql_user"]})
    with pytest.raises(ValueError, match="同一个库"):
        dmap.start_ensure(p, {"ds": a, "copy_from": a, "tables": [settings.tables.image]})
    with pytest.raises(ValueError, match="AI Key"):
        dmap.start_ensure(p, {"ds": a, "copy_from": "default", "tables": [settings.tables.settings]})
    monkeypatch.setattr(dmap, "_have", lambda src: {t["name"] for t in dmap.catalog()})
    with pytest.raises(ValueError, match="没有缺的"):
        dmap.start_ensure(p, {"ds": a})
    monkeypatch.setattr(dmap, "_have", lambda src: set())
    pl = dmap.plan({"database": "t1"})
    assert pl["present"] == 0 and len(pl["missing"]) == 37 and all(m["how"] for m in pl["missing"])
    assert dmap.options({}).comments and not dmap.options({"comments": False}).comments
