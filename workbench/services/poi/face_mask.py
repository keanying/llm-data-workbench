"""人脸打码：给图片库里的点评图片检测人脸、记下打码区（mask_regions）。

- 后台一个线程：手动「检测人脸」任务（按城市 / 景区 / POI，或全部还没检测的）；开了「自动」时，采到的新图每分钟扫一次自动检测。
- 每张图下载一次（和 AI 标注一样直连携程 CDN），本地模型检测，不调 AI。同一张图在几个景区下共用一份打码区。
- 人工改过的打码区（mask_source = manual）自动检测不覆盖。
"""
import collections
import threading
import time

from workbench.core import face
from workbench.repositories import image as image_repo

AUTO_EVERY = 60  # 自动检测：每隔多少秒扫一次新图
BATCH = 100


def fetch(url):
    from workbench.services.labeling.img_label import fetch_image
    return fetch_image(url, timeout=20, tries=2)[0]


def detect_one(image_id, url, log=None, info=None):
    """下载 → 检测（只留真人的脸）→ 写库。返回 ('face'|'none'|'bad'|'fail', 打码区)；info 填上没打码的非真人脸（skipped）。"""
    from workbench.services.labeling.img_label import DeadImage
    try:
        data = fetch(url)
    except DeadImage as e:
        image_repo.mask_set(image_id, None, qty=-1)
        return "bad", str(e)
    except Exception as e:  # noqa: BLE001  网络问题：这张不记，下次再试
        return "fail", f"下载失败：{type(e).__name__}: {e}"
    try:
        regions = face.detect(data, info=info)
    except Exception as e:  # noqa: BLE001  图片打不开等
        if not face.available()[0]:
            raise
        image_repo.mask_set(image_id, None, qty=-1)
        return "bad", f"图片打不开：{type(e).__name__}"
    image_repo.mask_set(image_id, regions)
    return ("face" if regions else "none"), regions


class Runner:
    """一次只跑一个检测任务；空闲且开了自动时，定时检测新图。"""

    def __init__(self, prefs=None):
        self.prefs = prefs
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop_flag = False
        self.job = None  # 手动任务的参数
        self.state = dict(status="idle", kind="", scope="", done=0, total=0, face=0, none=0, bad=0, fail=0, statue=0,
                          started=None, finished=None, message="")
        self.log = collections.deque(maxlen=200)
        self.thread = None

    def auto_on(self):
        return bool(self.prefs and self.prefs.get("face_auto", True) is not False)

    def say(self, msg):
        self.log.append(f"{time.strftime('%H:%M:%S')} {msg}")

    def ensure_thread(self):
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._loop, name="face-mask", daemon=True)
            self.thread.start()

    def start(self, f=None, redo=False, scope=""):
        ok, why = face.available()
        if not ok:
            raise RuntimeError(why)
        with self.lock:
            if self.state["status"] == "running" and self.state["kind"] == "manual":
                raise RuntimeError("已有检测在跑，等它跑完或先停止")
            self.job = dict(f=f or {}, redo=bool(redo), scope=scope or "全部")  # 自动检测在跑：跑完这一批让给手动的
            if self.state["status"] != "running":
                self.state.update(status="running", kind="manual", scope=self.job["scope"], done=0, total=0, face=0, none=0, bad=0, fail=0, statue=0,
                                  started=time.strftime("%Y-%m-%d %H:%M:%S"), finished=None, message="准备中")
        self.ensure_thread()
        self.wake.set()
        return self.public()

    def stop(self):
        self.stop_flag = True
        return self.public()

    def public(self):
        from workbench.core import face_real
        ok, why = face_real.available()
        return dict(self.state, log=list(self.log)[-60:], auto=self.auto_on(), available=face.available()[0],
                    unavailable_reason=face.available()[1], real_check=ok, real_reason=why)

    def _loop(self):
        last_auto = 0.0
        while True:
            self.wake.wait(timeout=AUTO_EVERY)
            self.wake.clear()
            job, self.job = self.job, None
            try:
                if job:
                    self._run(job["f"], job["redo"], "manual", job["scope"])
                elif self.auto_on() and time.time() - last_auto >= AUTO_EVERY - 1 and face.available()[0]:
                    last_auto = time.time()
                    if image_repo.mask_count({}) > 0:
                        self._run({}, False, "auto", "新采到的图")
                    self._recheck_real()
            except Exception as e:  # noqa: BLE001  数据库断了等：记下来，下一轮再试
                self.state.update(status="error", message=f"{type(e).__name__}: {e}", finished=time.strftime("%Y-%m-%d %H:%M:%S"))
                self.say(f"出错：{type(e).__name__}: {e}")

    def _recheck_real(self):
        """真人判断（或它的口径）是新上的：之前自动打码过的图（有打码区、不是人工改的）按新口径重新检测一次，佛像 / 雕像的码去掉。"""
        from workbench.core import face_real
        if not self.prefs or self.prefs.get("face_real_ver") == face_real.VERSION or self.stop_flag:
            return
        if not face_real.ensure(log=self.say):
            return
        if image_repo.mask_count(dict(mask="face"), True) > 0:
            self._run(dict(mask="face"), True, "auto", "按真人判断重新检测已打码的图")
            if self.state["status"] != "done":  # 停了 / 被手动任务打断：下次接着来
                return
        self.prefs["face_real_ver"] = face_real.VERSION
        try:
            self.prefs.save()
        except Exception:  # noqa: BLE001
            pass

    def _run(self, f, redo, kind, scope):
        total = image_repo.mask_count(f, redo)
        st = self.state
        st.update(status="running", kind=kind, scope=scope, done=0, total=total, face=0, none=0, bad=0, fail=0, statue=0,
                  started=time.strftime("%Y-%m-%d %H:%M:%S"), finished=None, message="")
        from workbench.core import face_real
        real = face_real.ensure(log=self.say)
        self.say(f"开始检测人脸：{scope}，{total:,} 张图{'（重新检测，人工改过的不动）' if redo else ''}"
                 + ("；只给真人的脸打码（佛像、雕像、蜡像不打）" if real else f"；真人判断用不了（{face_real.available()[1]}），检测到的脸都打码"))
        after = 0
        while not self.stop_flag:
            rows = image_repo.mask_pending(f, BATCH, redo, after)
            if not rows:
                break
            for r in rows:
                if self.stop_flag:
                    break
                after = r["image_id"]
                extra = {}
                res, info = detect_one(r["image_id"], r["image_url"], info=extra)
                st[res] += 1
                st["done"] += 1
                sk = extra.get("skipped") or []
                st["statue"] += len(sk)
                if sk:
                    self.say(f"{len(sk)} 处不是真人的脸（{'、'.join(dict.fromkeys(x['kind'] for x in sk))}），不打码 · {r['image_url']}")
                if res == "face":
                    self.say(f"{len(info)} 处打码 · {r['image_url']}")
                elif res in ("bad", "fail"):
                    self.say(f"{'打不开' if res == 'bad' else '没下载到'}：{info} · {r['image_url']}")
            if kind == "auto" and self.job:  # 自动检测中来了手动任务：让手动的先跑
                break
        stopped = self.stop_flag
        self.stop_flag = False
        st.update(status="stopped" if stopped else "done", finished=time.strftime("%Y-%m-%d %H:%M:%S"),
                  message=f"检测 {st['done']:,} 张：{st['face']:,} 张有人脸，{st['none']:,} 张没有"
                          + (f"，{st['statue']:,} 处佛像 / 雕像等不是真人、没打码" if st["statue"] else "")
                          + (f"，{st['bad']:,} 张打不开" if st["bad"] else "") + (f"，{st['fail']:,} 张没下载到（下次再试）" if st["fail"] else ""))
        self.say(("已停止。" if stopped else "完成。") + st["message"])
        if self.job:
            self.wake.set()


def main(argv=None):
    """python run.py faces [--city 北京市] [--scenic <景区ID>] [--redo] [--file 图片 --out 打码后.jpg]"""
    import argparse
    ap = argparse.ArgumentParser(description="人脸打码：检测图片库里点评图片的人脸，记下打码区（本地模型，不调 AI）")
    ap.add_argument("--city", default="")
    ap.add_argument("--scenic", default="", help="景区ID")
    ap.add_argument("--poi", default="", help="携程 poiId")
    ap.add_argument("--redo", action="store_true", help="已检测过的也重新检测（人工改过的不动）")
    ap.add_argument("--limit", type=int, default=0, help="最多检测几张，0 = 不限")
    ap.add_argument("--file", default="", help="只检测这一个本地图片文件，不写库")
    ap.add_argument("--out", default="", help="和 --file 一起用：打码后的图存到这里")
    ap.add_argument("--get-model", action="store_true", help="只下载真人判断模型（约 88 MB，放到 workbench/models/）")
    a = ap.parse_args(argv)
    from workbench.core import face_real
    if a.get_model:
        raise SystemExit(0 if face_real.download(force=False) else "下载失败：可以手动下载后放到 " + str(face_real.MODEL)
                         + f"（地址 https://huggingface.co/{face_real.PATH}，sha256 {face_real.SHA256}）")
    ok, why = face.available()
    if not ok:
        raise SystemExit(why)
    if not face_real.ensure():
        print(f"真人判断用不了：{face_real.available()[1]}；检测到的脸都打码（佛像、雕像也会打）", flush=True)
    if a.file:
        from pathlib import Path
        data = Path(a.file).read_bytes()
        info = {}
        regions = face.detect(data, info=info)
        print(f"{len(regions)} 处打码区：" + "；".join(f"{r['type']} {r['bbox']} 置信度 {r['score']} 真人概率 {r.get('real', '—')}" for r in regions)
              if regions else "没有要打码的真人脸")
        for x in info.get("skipped") or []:
            print(f"  不是真人的脸、不打码：{x['kind']} {x['bbox']} " + (f"复检得分 {x['recheck']}" if x.get("recheck") is not None else f"真人概率 {x['real']}"))
        if a.out:
            Path(a.out).write_bytes(face.mosaic(data, regions))
            print(f"打码后的图：{a.out}")
        return
    f = dict(city=a.city, scenic_id=a.scenic, poi_id=a.poi)
    total = image_repo.mask_count(f, a.redo)
    print(f"要检测 {total:,} 张图{'（重新检测）' if a.redo else ''}", flush=True)
    cnt = collections.Counter()
    after = 0
    while not a.limit or sum(cnt.values()) < a.limit:
        rows = image_repo.mask_pending(f, BATCH, a.redo, after)
        if not rows:
            break
        for r in rows:
            if a.limit and sum(cnt.values()) >= a.limit:
                break
            after = r["image_id"]
            res, info = detect_one(r["image_id"], r["image_url"])
            cnt[res] += 1
            if res != "none":
                print(f"[{sum(cnt.values())}/{total}] {res} {r['image_url']} {info if res != 'face' else len(info)}", flush=True)
    print(f"完成：{cnt['face']:,} 张有人脸，{cnt['none']:,} 张没有，{cnt['bad']:,} 张打不开，{cnt['fail']:,} 张没下载到")
