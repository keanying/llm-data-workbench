"""接口层 · 任务中心：提交 / 列表 / 详情 / 取消。"""
from fastapi import Body, HTTPException

from workbench.api.service import JOB_TYPES, Job


def register(app, svc):
    @app.post("/api/jobs")
    async def submit(payload: dict = Body(...)):
        t = payload.get("type")
        if t not in JOB_TYPES:
            raise HTTPException(400, f"type 只能是 {list(JOB_TYPES)}")
        job = Job(t, payload.get("params") or {})
        svc.jobs[job.id] = job
        job.write(f"已加入队列：{JOB_TYPES[t]} {job.params}")
        await svc.queue.put(job)
        return job.brief()

    @app.get("/api/jobs")
    def jobs():
        return [j.brief() for j in sorted(svc.jobs.values(), key=lambda j: -j.id)]

    @app.get("/api/jobs/{job_id}")
    def job(job_id: int, tail: int = 300):
        j = svc.jobs.get(job_id)
        if not j:
            raise HTTPException(404, "任务不存在")
        return dict(j.brief(), log=list(j.log)[-tail:])

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: int):
        j = svc.jobs.get(job_id)
        if not j:
            raise HTTPException(404, "任务不存在")
        j.cancel = True
        if j.status == "queued":
            j.status = "cancelled"
        j.write("已请求取消（当前景区/POI 处理完后停止）")
        return j.brief()
