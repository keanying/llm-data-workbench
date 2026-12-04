"""接口层 · 数据地图：工作台全部表（按用途分组）、DDL / 字段 / 索引、阅览数据、精确行数；数据源维护；表迁移任务；补齐缺的表、同步注释。
数据源密码只进不出；设置表不给阅览；评论人隐私列和密钥列打码（见 services/ops/datamap.py）。"""
import asyncio

import pymysql
from fastapi import Body, HTTPException

from workbench.services.ops import datamap as dmap


def _http(e):
    if isinstance(e, PermissionError):
        return HTTPException(403, str(e))
    if isinstance(e, ValueError):
        return HTTPException(400, str(e))
    if isinstance(e, pymysql.MySQLError):
        return HTTPException(502, dmap._err(e))
    return HTTPException(500, f"{type(e).__name__}: {e}")


def register(app, svc):
    async def call(fn, *a):
        try:
            return await asyncio.to_thread(fn, *a)
        except Exception as e:  # noqa: BLE001
            raise _http(e) from None

    def src(sid):
        try:
            return dmap.get(svc.prefs, sid)
        except ValueError as e:
            raise HTTPException(404, str(e)) from None

    # ---------------- 数据源
    @app.get("/api/datasources")
    def ds_list():
        return {"items": [dmap.public(s) for s in dmap.sources(svc.prefs)]}

    @app.post("/api/datasources")
    def ds_save(payload: dict = Body(default={})):
        try:
            return dmap.save(svc.prefs, payload)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/datasources/delete")
    def ds_delete(payload: dict = Body(default={})):
        try:
            dmap.delete(svc.prefs, payload.get("id"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return ds_list()

    @app.post("/api/datasources/test")
    async def ds_test(payload: dict = Body(default={})):
        """测已保存的（传 id），或表单里还没保存的（传连接参数；密码留空 / 打码 = 用已保存的）。"""
        if payload.get("host"):
            base = src(payload["id"]) if payload.get("id") else {}
            pw = payload.get("password")
            p = {"host": str(payload["host"]).strip(), "port": int(payload.get("port") or 3306), "user": str(payload.get("user") or "").strip(),
                 "password": pw if isinstance(pw, str) and pw and "****" not in pw and pw != "__clear__" else ("" if pw == "__clear__" else base.get("password", "")),
                 "database": str(payload.get("database") or "").strip()}
        else:
            p = src(payload.get("id"))
        return await asyncio.to_thread(dmap.test, p)

    # ---------------- 地图
    @app.get("/api/dm/tables")
    async def dm_tables(ds: str = "default"):
        return await call(dmap.tables, src(ds))

    @app.get("/api/dm/table")
    async def dm_table(name: str, ds: str = "default"):
        return await call(dmap.detail, src(ds), name)

    @app.get("/api/dm/preview")
    async def dm_preview(name: str, ds: str = "default", offset: int = 0, limit: int = 50):
        return await call(dmap.preview, src(ds), name, offset, limit)

    @app.get("/api/dm/count")
    async def dm_count(name: str, ds: str = "default"):
        return await call(dmap.count, src(ds), name)

    # ---------------- 补表、注释
    @app.get("/api/dm/plan")
    async def dm_plan(ds: str = "default"):
        """这个数据源缺哪些表、补的时候数据从哪来。"""
        return await call(dmap.plan, src(ds))

    @app.post("/api/dm/ensure")
    def dm_ensure(payload: dict = Body(default={})):
        """补齐缺的表：{ds, tables（默认全部缺的）, fill, copy_from}；后台任务，进度同迁移任务。"""
        try:
            return dmap.start_ensure(svc.prefs, payload)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/dm/comments")
    async def dm_comments(ds: str = "default"):
        """库里表 / 字段注释和项目不一致的地方。"""
        return await call(dmap.comment_diff, src(ds))

    @app.post("/api/dm/comments/apply")
    async def dm_comments_apply(payload: dict = Body(default={})):
        """把注释同步成项目的（只改注释，沿用库里原来的列定义；生成列不改）。"""
        return await call(dmap.comment_apply, src(payload.get("ds") or "default"), payload.get("tables") or None)

    # ---------------- 迁移
    @app.post("/api/dm/migrate")
    def dm_migrate(payload: dict = Body(default={})):
        try:
            return dmap.start(svc.prefs, payload)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/dm/migrations")
    def dm_migrations():
        return {"items": dmap.jobs()}

    @app.get("/api/dm/migrations/{jid}")
    def dm_migration(jid: str, since: int = 0):
        try:
            return dmap.job(jid, since)
        except ValueError as e:
            raise HTTPException(404, str(e)) from None

    @app.post("/api/dm/migrations/{jid}/stop")
    def dm_migration_stop(jid: str):
        try:
            return dmap.stop(jid)
        except ValueError as e:
            raise HTTPException(404, str(e)) from None
