"""HTTP API + static web UI. Run: python -m dubduo  (then open http://localhost:7860)."""
import json
import os
import re
import shutil
import string
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, checks, cloud, download, errors, eta, exports, fit, history, langs, layout, media, mix, models, paths, pipeline, refresh, settings, songs, subtitles, translate, usage, versions, voicelib
from . import series as series_mod
from .paths import WEB
from .project import Character, PALETTE, Project, Segment, list_projects, new_id, update

app = FastAPI(title="DubDuo", version=__version__)


layout.migrate()  # the work from <program>/workspace into the data folder, once (before anything reads it)


def _busy(pid):
    return bool(pipeline.active_for(pid))


def _downloading():
    return any(t.status == "running" for t in download._tasks.values())


def _sync():
    """Folders follow the data (layout.py): an episode moved to another project, a renamed project."""
    try:
        layout.sync(busy=_busy, downloading=_downloading())
    except OSError as e:
        print("layout sync:", e)


@app.on_event("startup")
def _tidy_storage():
    """Clear what earlier runs left on disk, in the background, after start-up has settled (storage.py)."""
    from . import storage

    def run():
        time.sleep(15)
        _sync()
        storage.tidy_all(active=_busy)
        for d in layout.episode_dirs():  # dub tracks that still hold part of the original voice (separate.scale)
            if not _busy(d.name) and (storage.stale_mix(d) or storage.newer_takes(d)):
                pipeline.submit(d.name, "mix", lambda j, pid=d.name: STAGES["mix"](Project.load(pid), j), plan=_plan(Project.load(d.name), "mix", {})[0])
        for d in layout.episode_dirs():  # videos exported before the export folder existed
            if not _busy(d.name):
                exports.migrate(d)
        exports.tidy()
        download.tidy()
    threading.Thread(target=run, daemon=True, name="dubduo-tidy").start()


@app.on_event("startup")
def _warm():
    """Wake the graphics card's driver in the background (models.wake_gpu): ~2 s on a laptop whose card sleeps.
    The home page's own data is not prepared here any more: the page carries it (index), and a second thread doing
    the same work at the same moment only made both slower (2026-11-10)."""
    models.wake_gpu()


@app.middleware("http")
async def _settle_history(request, call_next):
    """After an edit request on an episode, drop its undo step if nothing actually changed (see history.settle)."""
    try:
        return await call_next(request)
    finally:
        parts = request.url.path.split("/")
        if request.method != "GET" and len(parts) > 3 and parts[1:3] == ["api", "projects"] and parts[3]:
            from urllib.parse import unquote
            history.settle(unquote(parts[3]))


@app.exception_handler(KeyError)
def _missing(request, exc):
    # Project.seg() on a line that was deleted or merged (another window, a running job): say so, not "500"
    return JSONResponse({"detail": "该台词已不存在，可能已被删除或合并。请刷新后重试。"}, status_code=404)


@app.exception_handler(Exception)
def _crash(request, exc):
    # anything unexpected: the user sees what failed instead of a bare "Internal Server Error"; details go to the log
    import traceback
    traceback.print_exception(exc)
    return JSONResponse({"detail": f"操作未完成：{errors.explain(exc)}"}, status_code=500)


if os.environ.get("DUBDUO_CHECK_JOBS"):  # scripts/check.py: progress UI in every state
    pipeline.demo_jobs(os.environ["DUBDUO_CHECK_JOBS"])


def P(pid) -> Project:
    try:
        return Project.load(pid)
    except FileNotFoundError:
        raise HTTPException(404, "该集不存在，可能已被删除。")


def job_json(j):
    return j.to_json()


@contextmanager
def timed(kind, pid=""):
    """Learn how long a single action takes here, for the progress bar the UI shows while it waits; record what it used."""
    t0, meter, status = time.time(), usage.begin(kind, pid), "error"
    try:
        yield
        status = "done"
    finally:
        usage.finish(meter, status)
    eta.learn_action(kind, time.time() - t0)


@app.get("/api/timing")
def timing():
    """Seconds each single action took before on this machine; one never done here is left out, not guessed."""
    return eta.measured()


@app.get("/api/busy")
def busy():
    """What closing the program would cut off."""
    jobs = pipeline.live_jobs()
    name = ""
    if jobs:
        p = Project.load(jobs[0].pid)
        name = f"{p.episode} {series_mod.episode_name(p.name)}".strip()
    return {"jobs": len(jobs), "name": name, "downloads": sum(t.status == "running" for t in download._tasks.values())}


# ------------------------------------------------------------------ system

@app.get("/api/system")
def system(full: bool = False):
    """full: also what is only asked when needed (the video encoder, for 设置 › 关于)."""
    gpu = models.gpu_info_now()
    cfg = settings.load()
    return {"version": __version__, "build": versions.build(), "gpu": gpu, "ffmpeg": media.ffmpeg_ok(), "nvenc": media.nvenc() if full else media._nvenc,
            "recommend": settings.recommend(gpu), "llm_ok": cfg.get("llm_ok"), "llm": cfg["llm"]["provider"], "compute": cfg["compute"]["where"],
            "llm_cloud": cloud.translates(cfg), "cloud_account": bool(cloud._token())}


@app.get("/api/langs")
def get_langs():
    """Languages a video can be in (source) and the voice model can dub into."""
    return langs.public()


@app.get("/api/version")
def version():
    return versions.info()


@app.get("/api/settings")
def get_settings():
    return {"settings": settings.public(settings.load()), "llm_presets": settings.LLM_PRESETS, "tts_models": settings.TTS_MODELS, "llm_models": settings.LLM_MODELS,
            "data_dir": str(paths.data())}


@app.get("/api/cloud")
def cloud_status(fresh: bool = False):
    """The Modal account, what this month has used, whether DubDuo's program is there (cloud.py)."""
    return cloud.status(fresh)


@app.post("/api/cloud/connect")
def cloud_connect():
    return cloud.connect()


@app.delete("/api/cloud/connect")
def cloud_cancel():
    cloud.cancel_connect()
    return {"ok": True}


@app.put("/api/cloud/account")
def cloud_account(data: dict = Body(...)):
    """{name}: one of the accounts on this computer, "" to sign out; {id, secret}: a new one by its token."""
    if cloud.on() and cloud._token() and any(_busy(x["id"]) for x in list_projects()):  # work under way belongs to the account
        raise HTTPException(409, "有集正在处理，处理结束后才能更换账户。")
    try:
        cloud.add_token(data["id"].strip(), data["secret"].strip()) if "secret" in data else cloud.choose(data.get("name", ""))
    except cloud.CloudError as e:
        raise HTTPException(400, str(e))
    if cloud.on():
        cloud.deploy_later()
    return cloud.status()


@app.post("/api/cloud/deploy")
def cloud_deploy():
    cloud.deploy_later()
    return cloud.status()


@app.put("/api/settings")
def put_settings(data: dict = Body(...)):
    key = data.get("llm", {}).get("api_key")
    if key is not None and key.startswith("•"):
        data["llm"].pop("api_key")  # masked value sent back unchanged
    d = (data.pop("data_dir", None) or "").strip()
    if d and Path(d) != paths.data():
        # every project moves along (layout.move_data): nothing may be working on them
        if any(_busy(x["id"]) for x in list_projects()) or _downloading():
            raise HTTPException(409, "有集正在处理或有视频正在下载，完成后才能更改数据文件夹。")
        try:
            layout.move_data(d)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except OSError as e:
            layout.forget()
            raise HTTPException(400, f"无法移动到该文件夹：{e.strerror or e}。已移动的部分在新位置，其余仍在原处，可再次保存以继续移动。")
    from .themes import clean
    data.update(clean(data))
    if data.get("tts", {}).get("model", settings.QWEN) not in settings.TTS_MODELS:
        raise HTTPException(400, "没有此配音模型。")
    if "limit" in data.get("compute", {}):
        data["compute"]["limit"] = max(0, float(data["compute"]["limit"] or 0))
    saved = settings.save(data)
    if cloud.on(saved):
        cloud.deploy_later()
    return {"settings": settings.public(saved), "data_dir": str(paths.data())}


@app.post("/api/settings/test-llm")
def test_llm():
    from . import llm
    try:
        with timed("test_llm"):
                r = llm.chat([{"role": "user", "content": 'Translate to English and reply as JSON {"en": "..."}: 急げ、アルミンを取り戻すぞ'}],
                         timeout=60, retries=0)  # the user is waiting on this answer: report the first failure as it is
        settings.save({"llm_ok": True})
        return {"ok": True, "reply": r}
    except Exception as e:
        settings.save({"llm_ok": False})
        return {"ok": False, "error": errors.explain(e)}


# ------------------------------------------------------------------ file browser (local only)

@app.get("/api/fs")
def fs(path: str = ""):
    if not path:
        drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
        return {"path": "", "dirs": drives, "files": []}
    p = Path(path)
    if not p.is_dir():
        raise HTTPException(400, "该路径不是文件夹。")
    dirs, files = [], []
    try:
        for c in sorted(p.iterdir(), key=lambda c: c.name.lower()):
            if c.name.startswith("."):
                continue
            if c.is_dir():
                dirs.append(c.name)
            elif c.suffix.lower() in (".mkv", ".mp4", ".webm", ".mov", ".avi", ".flv", ".ts", ".m2ts", ".ass", ".ssa", ".srt"):
                files.append({"name": c.name, "size": c.stat().st_size})
    except PermissionError:
        pass
    return {"path": str(p), "parent": str(p.parent) if p.parent != p else "", "dirs": dirs, "files": files}


@app.get("/api/probe")
def probe(path: str):
    p = _source(path)
    try:
        info = media.probe(path)
    except RuntimeError as e:
        raise HTTPException(400, errors.explain(e))
    # subtitle files next to the video, with their language read from the text (file names are not reliable)
    langs = {s["file"]: s["langs"] for s in subtitles.sources(p, info) if s["file"]}
    sidecars = list(langs)
    # which series this file probably belongs to: one whose name or earlier episodes' folder matches
    guess = ""
    for s in series_mod.all_series():
        if s.name and s.name.lower() in str(p).lower():
            guess = s.id
    if not guess:  # another episode from the same folder is already in a series
        guess = next((x["series_id"] for x in list_projects() if x["series_id"] and Path(x["source"]).parent == p.parent), "")
    stem = re.sub(r" \[[\w-]+\]$", "", p.stem) if download.owns(p) else p.stem  # downloads are named "<title> [<site id>]"
    return info | {"sidecars": sidecars, "sidecar_langs": langs, "series_guess": guess, "episode_guess": series_mod.guess_episode(p),
                   "title_guess": series_mod.title_from(stem), "name_guess": series_mod.episode_name(stem)}


# ------------------------------------------------------------------ videos from a link (download.py)

@app.post("/api/download")
def start_download(data: dict = Body(...)):
    try:
        return download.start(data.get("url", ""), data.get("series_id", "")).to_json()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/download/{tid}")
def get_download(tid: str):
    t = download.get(tid)
    if not t:
        raise HTTPException(404, "该下载任务已不存在。")
    return t.to_json()


@app.delete("/api/download/{tid}")
def cancel_download(tid: str):
    t = download.cancel(tid)
    return t.to_json() if t else {"ok": True}


@app.get("/api/estimate")
def estimate(minutes: float):
    """Expected processing time of a new episode of this length on this machine."""
    secs, measured = eta.episode(minutes)
    return {"seconds": round(secs), "measured": measured, "cloud": cloud.on()}


def _source(path):
    p = Path(path)
    if not p.is_file():
        raise HTTPException(404, "找不到该文件，可能已被移动或删除。")
    return p


@app.get("/api/preview/frame")
def preview_frame(path: str, t: float = 0, w: int = 320):
    try:
        return Response(media.frame(_source(path), t, max(80, min(w, 960))), media_type="image/jpeg",
                        headers={"Cache-Control": "max-age=86400"})
    except RuntimeError:
        raise HTTPException(500, "无法读取该时间点的画面。")


@app.get("/api/preview/snippet")
def preview_snippet(path: str, t: float = 0, stream: int = 0, dur: float = 6):
    return Response(media.snippet(_source(path), t, min(dur, 15), stream), media_type="audio/wav")


@app.get("/api/preview/envelope")
def preview_envelope(path: str, stream: int = 0):
    return media.envelope(_source(path), stream)


@app.get("/api/export/{pid}")
def list_export(pid: str):
    """The episode's exported videos ({kind, path, name, size, at, current}), the export folder, and the
    episode's own working folder with the space it takes."""
    from . import storage as st
    p = P(pid)
    return {"dir": str(exports.folder(p)), "files": exports.status(p), "work_dir": str(p.dir), "work_size": st._size(p.dir)}


@app.get("/api/projects/{pid}/exports/{kind}")
def get_export(pid: str, kind: str):
    """An exported video as a download (the web UI without a desktop window: servers, Docker)."""
    f = next((e for e in exports.status(P(pid)) if e["kind"] == kind), None)
    if not f:
        raise HTTPException(404, "尚未导出该格式，或导出的文件已被移动或删除。")
    return FileResponse(f["path"], filename=f["name"])


# ------------------------------------------------------------------ projects

@app.get("/api/projects")
def projects():
    if series_mod.adopt_loose():
        _sync()
    out = list_projects()
    for x in out:
        # episodes added before 2026-10-17 had their name cut at 60 characters: restore it from the file name
        stem = Path(x.get("source") or "").stem
        if len(x["name"]) == 60 and len(stem) > 60 and stem.startswith(x["name"]):
            update(x["id"], lambda p, n=stem: setattr(p, "name", n))
            x["name"] = stem
        j = pipeline.active_for(x["id"])
        x["job"] = j and {k: j.get(k) for k in ("id", "status", "control", "progress", "message", "step", "steps", "elapsed", "eta", "ahead", "wait", "share", "work")}
        try:
            x.update(pipeline.card(x["id"]))
        except Exception:
            traceback.print_exc()  # one unreadable episode must not hide the others
        # marked as running but no job has it: the app was closed while it ran
        x["interrupted"] = bool(x.get("running")) and not j
        for k in ("running", "failed"):
            if x.get(k):
                x[k] = {**x[k], "label": JOB_LABELS.get(x[k].get("kind"), x[k].get("kind"))}
    return out


JOB_LABELS = {**eta.LABELS, "auto": "整集处理", "all": "整集处理", "voice-line": "单句配音", "update": "全部更新"}


@app.get("/api/disk")
def disk():
    """Space left on the data folder's drive: what the home page shows (/api/storage also adds up every file)."""
    root = paths.data()
    du = shutil.disk_usage(root if root.exists() else paths.ROOT)
    return {"free": du.free, "total": du.total}


@app.get("/api/usage")
def usage_rows():
    """Every task with the tokens and the rented graphics card it used (usage.py)."""
    return {"rows": usage.rows(), "tasks": eta.TASKS, "status": eta.STATUS}


@app.get("/api/usage.csv")
def usage_csv():
    return Response(usage.csv().encode("utf-8"), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=dubduo-usage.csv"})


@app.get("/api/storage")
def storage():
    """Space left on the drive, what the episodes take, the downloaded models (storage.py)."""
    from . import storage as st
    return st.usage()


@app.post("/api/storage/tidy")
def storage_tidy():
    from . import storage as st
    return {"freed": st.tidy_all(active=lambda pid: bool(pipeline.active_for(pid)))}


@app.delete("/api/models/{mid:path}")
def delete_model(mid: str):
    from . import storage as st
    try:
        return {"freed": st.delete_model(mid)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects")
def create_project(data: dict = Body(...)):
    """Adds an episode: to the series `series_id`, or to a new series named `new_series`."""
    sid = data.get("series_id") or ""
    new = not series_mod.load(sid)
    if new:  # the project's notes belong to the project, not to its first episode
        sid = series_mod.create(data.get("new_series") or series_mod.title_from(data.get("name") or Path(data["source"]).stem),
                                honorifics=data.get("honorifics", "adapt"), context=data.get("context", "")).id
    skip = [(float(a), float(b)) for a, b in data.get("skip") or [] if float(b) > float(a)]
    p = pipeline.create(data["source"], data.get("name", ""), float(data.get("start") or 0), float(data.get("duration") or 0),
                        int(data.get("audio_stream") or 0), data.get("sub_ja") or "", data.get("sub_ref") or "", data.get("sub_ref_stream"),
                        skip=skip, series_id=sid, episode=data.get("episode", ""), source_url=data.get("source_url", ""),
                        src_lang=data.get("src_lang") or "", tgt_lang=data.get("tgt_lang") or "")
    if "honorifics" in data:
        p.honorifics = data.get("honorifics", "adapt")
    p.purpose = data.get("purpose", "private")
    p.context = "" if new else data.get("context", "")
    p.save()
    job = pipeline.submit(p.id, "auto", lambda j: pipeline.stage_all(Project.load(p.id), j),
                          plan=[(n, e) for n, _, e in pipeline.auto_plan(p)]) if data.get("auto", True) else None
    return {"project": p.to_json(), "job": job.to_json() if job else None}


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    p = P(pid)
    from . import mouth, qc
    mouth.annotate(p)  # cheap; keeps the "自动" off-screen hint current for old projects too
    from . import script
    s = series_mod.of(p)
    bases = script.baselines(p)
    arousal = {x.id: script.line_arousal(x, bases) for x in p.segments if x.prosody}
    return {"project": p.to_json(), "jobs": pipeline.jobs_for(pid), "rate": pipeline.calibrated_rate(p), "merge": pipeline.merge_suggestions(p), "same": pipeline.same_person(p),
            "arousal": {k: v for k, v in arousal.items() if v is not None},
            "report": qc.report(p),
            "history": history.labels(pid),
            "versions": version_report(p),
            "outdated": refresh.report(p),
            "exports": {"dir": str(exports.folder(p)), "files": exports.status(p)},
            "series": s.to_json() if s else None}


def version_report(p):
    """Which versions made this project's current translations and voices, and what changed since."""
    takes = [p.take(s) for s in p.segments if p.take(s) and s.mode != "original"]
    old_voice = [s.id for s in p.segments if p.take(s) and s.mode != "original" and versions.older(p.take(s).ver)]
    old_text = [s.id for s in p.segments if s.tgt and versions.older(s.tgt_ver)]
    used = sorted({versions.base(t.ver) for t in takes} | {versions.base(s.tgt_ver) for s in p.segments if s.tgt}, key=versions.key)
    oldest = used[0] if used else versions.VERSION
    return {"current": versions.VERSION, "build": versions.build(), "created_with": versions.base(p.created_with), "used": used,
            "old_voice": old_voice, "old_text": old_text,
            "changes": [{"version": v, "notes": n} for v, n in versions.changes_since(oldest)],
            "runs": p.runs[-12:]}


@app.get("/api/projects/{pid}/cover")
def cover(pid: str, w: int = 480):
    """A picture of the episode for its project's card: a frame from a third of the way in."""
    p = P(pid)
    f = p.dir / "video.mp4"
    if not f.exists():
        raise HTTPException(404, "暂无画面。")
    try:
        return Response(media.frame(f, max(p.duration, 0) * 0.33, max(80, min(w, 960))), media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})
    except Exception as e:  # noqa: BLE001  (a file without a picture)
        raise HTTPException(404, "暂无画面。") from e


@app.get("/api/projects/{pid}/history")
def get_history(pid: str):
    return history.labels(pid)


@app.post("/api/projects/{pid}/undo")
def undo(pid: str):
    p, label = history.undo(pid)
    if p is None:
        raise HTTPException(400, "无可撤销的操作")
    return {"project": p.to_json(), "label": label, "history": history.labels(pid)}


@app.post("/api/projects/{pid}/redo")
def redo(pid: str):
    p, label = history.redo(pid)
    if p is None:
        raise HTTPException(400, "无可重做的操作")
    return {"project": p.to_json(), "label": label, "history": history.labels(pid)}


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    import shutil
    p = P(pid)
    if pipeline.active_for(pid):
        raise HTTPException(409, "本集正在处理或排队，处理结束后才能删除。")
    shutil.rmtree(p.dir)
    download.forget(p)  # a video downloaded for this episode only
    layout.forget()
    return {"ok": True}


@app.patch("/api/projects/{pid}")
def patch_project(pid: str, data: dict = Body(...)):
    allowed = {"name", "honorifics", "default_mode", "glossary", "context", "src_lang", "tgt_lang", "series_id", "episode"}
    if "src_lang" in data and data["src_lang"] not in langs.LANGS and data["src_lang"] != langs.AUTO:
        raise HTTPException(400, "不支持该原声语言。")
    if "tgt_lang" in data and data["tgt_lang"] not in langs.DUB:
        raise HTTPException(400, "配音模型不支持该语言。")
    history.record(pid, "修改本集设置")
    affected = []

    def fn(p):
        if "glossary" in data:
            affected.extend(checks.affected_by_glossary(p, p.glossary, data["glossary"]))
        for k, v in data.items():
            if k in allowed:
                setattr(p, k, v)
        checks.glossary(p)
        checks.japanese_left(p)
        if "honorifics" in data:  # lines that now break the rule (Kuroi-san after switching to English forms of address)
            affected.extend(s.id for s in p.segments if "ja_left" in s.flags and not s.locked)
    p = update(pid, fn)
    if "series_id" in data:
        series_mod.adopt_loose()  # moved out of every project: it becomes its own
        _sync()  # its folder goes into the new project's
        p = P(pid)
    return {"project": p.to_json(), "affected": affected}


# ------------------------------------------------------------------ series (shown as 项目; an episode is 集)

def _series_json(s):
    eps = [x for x in list_projects() if x["series_id"] == s.id]
    for x in eps:
        try:
            x["size"] = pipeline.card(x["id"])["size"]
        except Exception:
            pass
    voices = [voicelib.public(v) for v in voicelib.library(s.id)]
    f = layout.series_file(s.id)
    return s.to_json() | {"dir": str(f.parent) if f else "", "episodes": sorted(eps, key=lambda x: (x["episode"], x["created"])), "voices": voices}


@app.get("/api/series")
def list_series():
    series_mod.adopt_loose()
    return [_series_json(s) for s in series_mod.all_series()]


@app.post("/api/series")
def create_series(data: dict = Body(...)):
    return _series_json(series_mod.create(data.get("name", ""), context=data.get("context", ""), honorifics=data.get("honorifics", "adapt"),
                                          **{k: data[k] for k in ("src_lang", "tgt_lang") if data.get(k)}))


@app.get("/api/series/{sid}")
def get_series(sid: str):
    s = series_mod.load(sid)
    if not s:
        raise HTTPException(404, "该项目不存在，可能已被删除。")
    return _series_json(s)


@app.patch("/api/series/{sid}")
def patch_series(sid: str, data: dict = Body(...)):
    s = series_mod.load(sid)
    if not s:
        raise HTTPException(404, "该项目不存在，可能已被删除。")
    old = list(s.glossary)
    for k in ("name", "context", "glossary", "cast", "honorifics", "src_lang", "tgt_lang"):
        if k in data:
            setattr(s, k, data[k])
    s.save()
    if "name" in data:
        _sync()  # the project's folder is named after it
    out = {"series": _series_json(s)}
    if "glossary" in data and data.get("pid"):
        # lines of the episode being edited that use a changed term (offered for re-translation)
        p = P(data["pid"])
        out["affected"] = checks.affected_by_glossary(p, old, data["glossary"])
        update(p.id, checks.glossary)
    return out


@app.delete("/api/series/{sid}")
def delete_series(sid: str, episodes: bool = False):
    """Splits the project up: each of its episodes becomes a project of its own and takes the voices it
    contributed to the voice library. Nothing is deleted; an empty project simply disappears.
    episodes: delete the project with its episodes and voice library instead. Exported videos stay."""
    if episodes:
        mine = [x["id"] for x in list_projects() if x["series_id"] == sid]
        if any(pipeline.active_for(x) for x in mine):
            raise HTTPException(409, "项目中有集正在处理或排队，处理结束后才能删除。")
        for x in mine:
            delete_project(x)
        lib = voicelib.folder(sid)
        if lib and lib.is_dir():
            shutil.rmtree(lib)
        series_mod.delete(sid)
        _sync()
        return {"ok": True}
    lib = voicelib.folder(sid)
    for x in list_projects():
        if x["series_id"] == sid:
            update(x["id"], lambda p: setattr(p, "series_id", ""))
    series_mod.delete(sid)
    new = series_mod.adopt_loose()
    if lib:
        voicelib.split(lib, new)
    _sync()
    return {"ok": True}


@app.post("/api/series/{sid}/cast/suggest")
def suggest_cast(sid: str):
    """Ask the LLM for the series' main characters (name, Japanese spelling, how they talk)."""
    import json as _json

    from . import llm
    s = series_mod.load(sid)
    if not s:
        raise HTTPException(404, "该项目不存在，可能已被删除。")
    user = {"task": f"List the main recurring characters of the anime 「{s.name}」. For each: the name as the official English release "
                    "writes it, the Japanese spelling, and one short line in Chinese on how they talk (pronoun, tone, speech habits) "
                    "for a dub translator, in formal written Chinese. Up to 25 characters. If you don't know the series, return an empty list.",
            "series_notes": s.context,
            "reply_format": {"cast": [{"name": "Gojo", "ja": "五条悟", "notes": "自称「僕」，轻佻自信，爱开玩笑"}]}}
    try:
        with timed("cast", pid):
            res = llm.chat([{"role": "user", "content": _json.dumps(user, ensure_ascii=False)}], temperature=0.2)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    cast = res.get("cast", []) if isinstance(res, dict) else res
    have = {c["name"] for c in s.cast}
    return {"cast": [{"name": str(c["name"]), "ja": str(c.get("ja", "")), "notes": str(c.get("notes", ""))}
                     for c in cast if isinstance(c, dict) and c.get("name") and c["name"] not in have]}


@app.post("/api/projects/{pid}/library-sync")
def library_sync(pid: str):
    """Store every named character of this episode in its project's voice library."""
    p = P(pid)
    with timed("library", pid):
        n = pipeline.sync_library(p)
    return {"saved": n, "project": P(pid).to_json()}


@app.post("/api/projects/{pid}/glossary/suggest")
def glossary_suggest(pid: str):
    from .llm import LLMError
    try:
        with timed("glossary", pid):
            terms = translate.suggest_glossary(P(pid))
    except LLMError as e:
        raise HTTPException(502, str(e))
    spent = translate.take_usage()
    update(pid, lambda p: p.add_usage(spent))
    return {"terms": terms}


@app.post("/api/projects/{pid}/vocab")
def make_vocab(pid: str, data: dict = Body(default={})):
    """Learning mode: let the LLM pick expressions worth learning from the English script."""
    from .llm import LLMError
    try:
        with timed("vocab", pid):
            items = translate.vocab(P(pid), data.get("level", "intermediate"))
    except LLMError as e:
        raise HTTPException(502, str(e))
    spent = translate.take_usage()

    def fn(p):
        p.vocab = items
        p.add_usage(spent)
    return {"project": update(pid, fn).to_json()}


@app.get("/api/projects/{pid}/vocab.csv")
def vocab_csv(pid: str):
    """Anki-friendly: front = expression + the line it came from, back = Chinese + note."""
    import csv
    import io
    p = P(pid)
    buf = io.StringIO()
    w = csv.writer(buf)
    for v in p.vocab:
        line = next((s for s in p.segments if s.id == v.get("seg")), None)
        w.writerow([v["en"] + (f"<br><i>{line.tgt}</i>" if line else ""), v["zh"] + (f"<br>{v['note']}" if v.get("note") else "") + (f"<br>{line.src}" if line else "")])
    return Response("\ufeff" + buf.getvalue(),  # BOM so Excel opens it as UTF-8 media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=vocab.csv"})


@app.get("/api/projects/{pid}/media/{name:path}")
def project_media(pid: str, name: str):
    p = P(pid)
    f = (p.dir / name).resolve()
    if not str(f).startswith(str(p.dir.resolve())) or not f.exists():
        raise HTTPException(404)
    return FileResponse(f)


@app.get("/api/projects/{pid}/peaks/{name}")
def peaks(pid: str, name: str, per_sec: int = 50):
    """Downsampled waveform envelope for the timeline."""
    p = P(pid)
    if name not in ("audio", "vocals", "bgm"):
        raise HTTPException(404)
    f = media.stem(p.dir, name) if name != "bgm" else p.dir / "bgm.wav"
    cache = p.dir / f"{name}.peaks{per_sec}.json"
    if not f.exists() and not cache.exists():
        raise HTTPException(404)
    return Response(media.peaks(f, per_sec, cache), media_type="application/json")


# ------------------------------------------------------------------ jobs

STAGES = {
    "prepare": pipeline.stage_prepare,
    "transcribe": pipeline.stage_transcribe,
    "diarize": pipeline.stage_diarize,
    "script": pipeline.stage_script,
    "translate": pipeline.stage_translate,
    "voice": pipeline.voice_and_mix,
    "mix": pipeline.stage_mix,
    "qc": pipeline.qc_and_mix,
    "render": pipeline.stage_render,
    "all": pipeline.stage_all,
    "review": pipeline.stage_review,
    "update": refresh.run,
}


@app.post("/api/projects/{pid}/run/{stage}")
def run_stage(pid: str, stage: str, data: dict = Body(default={})):
    if stage not in STAGES:
        raise HTTPException(400, "未知的处理步骤。")
    p = P(pid)
    fn = STAGES[stage]
    kwargs = {k: v for k, v in data.items() if k in ("only", "regenerate", "kind", "mode", "text", "names", "fix")}
    plan, learn = _plan(p, stage, kwargs)
    job = pipeline.submit(pid, stage, lambda j: fn(Project.load(pid), j, **kwargs), plan=plan, learn=learn)
    return job.to_json()


def _plan(p, stage, kw):
    """Expected time of a stage run (for the remaining-time estimate) and, when it covers the whole
    episode, what to learn from it. Line-based stages scale with the lines they will actually touch."""
    minutes = (p.duration or p.clip_dur) / 60
    if stage == "all":
        return [(n, e) for n, _, e in pipeline.auto_plan(p)], None
    if stage == "update":
        return refresh.plan(p), None
    lines = [s for s in p.segments if s.src]
    only = set(kw.get("only") or [])
    todo = None
    if only:
        todo = [s for s in lines if s.id in only]
    elif stage == "translate":
        todo = [s for s in lines if not s.tgt and not s.locked]
    elif stage == "voice":
        todo = [s for s in lines if not s.locked and s.mode != "original" and (kw.get("regenerate") or not p.take(s))]
    share = len(todo) / len(lines) if todo is not None and lines else 1.0
    if stage == "voice" and todo:
        plan = [("voice", eta.lines("voice", len(todo), eta.expect("voice", minutes, share))[1])]
        if len(only) > 1:  # listened back to afterwards
            plan += [("qc", eta.lines("qc", len(todo), eta.expect("qc", minutes, share))[1]), ("fix", eta.lines("fix", len(todo))[1])]
        plan.append(("mix", eta.expect("mix", minutes)))  # the track the episode plays from
        return plan, None
    if stage == "qc":
        n = sum(1 for s in lines if p.take(s) and p.take(s).wer < 0 and s.mode != "original")
        return [("qc", eta.lines("qc", n, eta.expect("qc", minutes, n / max(len(lines), 1)))[1]), ("fix", eta.lines("fix", n)[1]), ("mix", eta.expect("mix", minutes))], None
    whole = not only and share > 0.9
    return [(stage, eta.expect(stage, minutes, share))], ((stage, minutes) if whole else None)


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    j = pipeline.get_job(jid)
    if not j:
        raise HTTPException(404)
    return j.to_json()


@app.post("/api/jobs/{jid}/{action}")
def control_job(jid: str, action: str):
    """暂停 / 继续 / 终止 a running job (a queued one can only be cancelled). It takes effect at the job's next
    checkpoint: between two batches of lines, or at once while it waits on the language model or ffmpeg."""
    j = pipeline.get_job(jid)
    if not j:
        raise HTTPException(404, "该任务已结束。")
    what = {"pause": "pause", "resume": "run", "stop": "stop"}.get(action)
    if not what:
        raise HTTPException(400, "未知的操作。")
    if not j.ask(what):
        raise HTTPException(409, "该任务已结束，或尚未开始、无法暂停。")
    return j.to_json()


# ------------------------------------------------------------------ segments

SEG_FIELDS = {"start", "end", "speaker", "src", "tgt", "note", "perf_ref", "mode", "offset", "locked", "offscreen", "take_id", "flags", "direction"}


@app.patch("/api/projects/{pid}/segments/{sid}")
def patch_segment(pid: str, sid: str, data: dict = Body(...)):
    moved = []
    history.record(pid, _seg_label(data))

    def fn(p):
        s = p.seg(sid)
        # only what really changes: saving the same text again must not restamp versions or add an undo step
        changed = {k for k, v in data.items() if k in SEG_FIELDS and getattr(s, k) != v}
        heard = s.src
        for k in changed:
            setattr(s, k, data[k])
        if "src" in changed:
            if s.guess:  # the suggestion was taken (or the user wrote their own): keep what was recognised
                s.heard, s.guess = s.heard or heard, ""
            if s.heard and s.src == s.heard and "lyrics_cut" not in s.flags:  # 还原: back to what was heard, no correction left
                s.heard = ""
                s.flags = [f for f in s.flags if f not in ("asr_fixed", "asr_screen")]
            s.flags = [f for f in s.flags if f not in ("asr_low", "asr_guess")]
            s.asr_conf = 1.0
        if "direction" in changed:
            s.direction = dict(data["direction"] or {}, by="user", ver=versions.stamp())
        if "tgt" in changed:
            s.tgt_ver = versions.stamp()
        if "speaker" in changed:
            s.flags = [f for f in s.flags if f != "speaker_guess"]
            s.speaker_confirmed = True
            if data.get("propagate", True):
                moved.extend(pipeline.propagate_speaker(p, sid))
        if "song" in data and data["song"] != songs.is_song(s):
            if data["song"]:
                s.flags = [f for f in s.flags if f != "not_song"]
                songs.mark(p, {sid})
            else:
                # the speaker is whoever sounds closest; unknown (no voiceprints) rather than the not-dubbed 歌曲
                songs.unmark(s, songs.nearest_speaker(p, s, pipeline._embeddings(p)))
                if p.char(s.speaker) and p.char(s.speaker).name_source == "song":
                    s.speaker = ""
        if data.get("confirm_speaker"):
            s.speaker_confirmed = True
            s.flags = [f for f in s.flags if f != "speaker_guess"]
        if "speed" in data:
            s.speed = float(data["speed"])
            s.fit["manual_speed"] = data["speed"] not in (None, 1, 1.0)
        if "tgt" in data or "src" in data:
            checks.glossary(p)
        if "take_id" in data:
            pipeline.mark_misread(p)
            pipeline.mark_voice(p)
        fit.apply(p)
    p = update(pid, fn)
    return {"segment": fn_seg(p.seg(sid)), "moved": [fn_seg(p.seg(i)) for i in moved]}


def _seg_label(data):
    for k, label in (("speaker", "修改说话人"), ("confirm_speaker", "确认说话人"), ("src", "修改原文"), ("tgt", "修改译文"), ("take_id", "切换配音版本"),
                     ("locked", "锁定或解锁"), ("start", "调整起点"), ("end", "调整终点"), ("offset", "调整配音位置"), ("speed", "调整语速"),
                     ("mode", "修改配音方式"), ("offscreen", "修改口型可见性"), ("direction", "修改表演标注"),
                     ("song", "修改歌词标记")):
        if k in data:
            return label
    return "修改台词"


def fn_seg(s):
    from dataclasses import asdict
    return asdict(s)


def fn_update(pid, fn):
    from dataclasses import asdict
    out = update(pid, fn)
    return asdict(out) if not isinstance(out, Project) else out.to_json()


@app.post("/api/projects/{pid}/segments/{sid}/split")
def split_segment(pid: str, sid: str, data: dict = Body(...)):
    try:
        at = float(data["at"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "请输入以秒为单位的拆分位置。")
    history.record(pid, "拆分台词")

    def fn(p):
        s = p.seg(sid)
        if not (s.start + 0.1 < at < s.end - 0.1):
            raise HTTPException(400, "拆分位置不在这句台词的范围内。")
        part = (at - s.start) / s.dur
        (sl, sr), (tl, tr) = checks.cut(s.src, part), checks.cut(s.tgt, part)
        t = Segment(id=new_id("s"), start=at, end=s.end, speaker=s.speaker, src=data.get("src_right", sr), tgt=data.get("tgt_right", tr))
        s.src, s.tgt = sl, tl
        s.end = at
        if "src_left" in data:
            s.src = data["src_left"]
        if "tgt_left" in data:
            s.tgt = data["tgt_left"]
        s.takes, s.take_id = [], ""
        p.segments.insert(p.segments.index(s) + 1, t)
    return {"project": update(pid, fn).to_json()}


@app.post("/api/projects/{pid}/segments/{sid}/merge-next")
def merge_next(pid: str, sid: str):
    history.record(pid, "合并台词")
    def fn(p):
        segs = sorted(p.segments, key=lambda s: s.start)
        i = segs.index(p.seg(sid))
        if i + 1 >= len(segs):
            raise HTTPException(400, "这是最后一句，无法与下一句合并。")
        a, b = segs[i], segs[i + 1]
        a.end = max(a.end, b.end)
        a.src = (a.src + "　" + b.src).strip("　")
        a.tgt = (a.tgt + " " + b.tgt).strip()
        a.takes, a.take_id = [], ""
        p.segments.remove(b)
    return {"project": update(pid, fn).to_json()}


@app.post("/api/projects/{pid}/segments")
def add_segment(pid: str, data: dict = Body(...)):
    history.record(pid, "添加台词")
    def fn(p):
        s = Segment(id=new_id("s"), start=float(data["start"]), end=float(data["end"]), speaker=data.get("speaker", ""), src=data.get("src", ""))
        p.segments.append(s)
        p.segments.sort(key=lambda s: s.start)
    return {"project": update(pid, fn).to_json()}


@app.delete("/api/projects/{pid}/segments/{sid}")
def delete_segment(pid: str, sid: str):
    history.record(pid, "删除台词")
    def fn(p):
        p.segments.remove(p.seg(sid))
    return {"project": update(pid, fn).to_json()}


@app.post("/api/projects/{pid}/segments/{sid}/retranslate")
def retranslate(pid: str, sid: str, data: dict = Body(default={})):
    from .llm import LLMError
    p = P(pid)
    s = p.seg(sid)
    try:
        with timed("retranslate", pid):
            opts = translate.retranslate(p, s, data.get("instruction", ""), n=int(data.get("n", 3)), rate=pipeline.calibrated_rate(p),
                                         target_syllables=data.get("target_syllables"))
    except LLMError as e:
        raise HTTPException(502, str(e))

    spent = translate.take_usage()

    def fn(p):
        seg = p.seg(sid)
        seg.candidates = opts
        p.add_usage(spent)
        return seg
    fn_update(pid, fn)
    return {"options": opts, "budget": translate.budget(s, pipeline.calibrated_rate(p))}


@app.post("/api/projects/{pid}/segments/{sid}/refit")
def refit(pid: str, sid: str):
    """Ask the LLM for a version that fits the timing, based on the measured take length."""
    from .llm import LLMError
    p = P(pid)
    s = p.seg(sid)
    t = p.take(s)
    rate = pipeline.calibrated_rate(p)
    window = s.fit.get("window") or s.dur
    if t and t.duration > 0:
        target = max(1, round(translate.syllables(t.text, p.tgt_lang) * window / (t.duration * 1.05)))
        longer = t.duration < s.dur * fit.SHORT_RATIO
        if longer:
            target = max(target, round(s.dur * rate))
    else:
        target, longer = translate.budget(s, rate), False
    try:
        with timed("refit", pid):
            opts = translate.refit(p, s, target, longer=longer)
    except LLMError as e:
        raise HTTPException(502, str(e))

    spent = translate.take_usage()

    def fn(p):
        seg = p.seg(sid)
        seg.candidates = opts
        p.add_usage(spent)
    update(pid, fn)
    return {"options": opts, "target": target, "longer": longer}


@app.post("/api/projects/{pid}/segments/{sid}/voice")
def voice_line(pid: str, sid: str, data: dict = Body(default={})):
    kwargs = {"only": [sid]}
    if data.get("mode"):
        kwargs["mode"] = data["mode"]
    n = int(data.get("n", 1))
    model_id = settings.load()["tts"]["model"]
    away = cloud.on()
    cold = not away and models.gpu_info().get("loaded") != f"tts:{model_id}"
    plan = ([("voice_load", eta.action("voice_load"))] if cold else []) + [("voice_line", eta.action("voice_line" + ("_cloud" if away else "")) * n)]

    def run(j):
        if cold:
            j.say("正在加载配音模型…", 0.0)
            t0 = time.time()
            from . import tts
            tts.model(model_id)
            eta.learn_action("voice_load", time.time() - t0)
        j.go(len(plan) - 1)
        base = plan[0][1] / sum(e for _, e in plan) if cold else 0.0
        for i in range(n):
            t0 = time.time()
            pipeline.stage_voice(Project.load(pid), pipeline._SubJob(j, base + (1 - base) * i / n, (1 - base) / n), **kwargs)
            eta.learn_action("voice_line" + ("_cloud" if away else ""), time.time() - t0)
    job = pipeline.submit(pid, "voice-line", run, plan=plan)
    return job.to_json()


@app.get("/api/projects/{pid}/segments/{sid}/curve")
def line_curve(pid: str, sid: str):
    """The emotion curve of the original line, for the chart in the line panel (arrays over normalised time).
    The take's curve is not drawn next to it: the English is not meant to follow the Japanese contour."""
    from . import emotion
    p = P(pid)
    s = p.seg(sid)

    def thin(a, n=120):
        a = np.asarray(a, dtype=float)
        if len(a) > n:
            a = a[np.linspace(0, len(a) - 1, n).astype(int)]
        return [None if not np.isfinite(x) else round(float(x), 2) for x in a]
    c = emotion.load_curves(p).get(sid)
    out = {"emotion": s.emotion, "describe": emotion.describe(s.emotion, "zh"), "orig": None}
    if c is not None:
        out["orig"] = {"A": thin(c[0]), "pitch": thin(c[1]), "loud": thin(c[2])}
    return out


@app.get("/api/projects/{pid}/segments/{sid}/preview")
def preview_line(pid: str, sid: str, orig: int = 0):
    p = P(pid)
    vocals, bgm = pipeline.stems(p)
    fit.apply(p)
    s = p.seg(sid)
    if orig:
        s.take_id = ""
    x = mix.line_preview(p, s, vocals, bgm)
    import io
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, x, media.SR, format="WAV")
    return Response(buf.getvalue(), media_type="audio/wav")


# ------------------------------------------------------------------ characters

@app.patch("/api/projects/{pid}/characters/{cid}")
def patch_character(pid: str, cid: str, data: dict = Body(...)):
    if "name" in data and not str(data["name"]).strip():
        raise HTTPException(400, "角色名称不能为空。")
    history.record(pid, "修改角色")
    def fn(p):
        c = p.char(cid)
        if not c:
            raise HTTPException(404, "该角色不存在，可能已被合并或删除。")
        for k in ("name", "color", "dub", "ref_segments"):
            if k in data:
                setattr(c, k, data[k])
        if "name" in data or data.get("confirm_name"):
            c.name_source, c.ai_name = "user", ""  # the user's word is final; script reading won't rename it again
        if data.get("accept_ai_name") and c.ai_name:
            c.name, c.name_source, c.ai_name = c.ai_name.split("（")[0], "user", ""
    return {"project": update(pid, fn).to_json()}


@app.post("/api/projects/{pid}/characters")
def add_character(pid: str, data: dict = Body(...)):
    history.record(pid, "添加角色")
    def fn(p):
        name = data.get("name", "新角色")
        p.characters.append(Character(id=new_id("c"), name=name, color=PALETTE[len(p.characters) % len(PALETTE)],
                                      name_source="" if name == "新角色" else "user"))
    return {"project": update(pid, fn).to_json()}


@app.delete("/api/projects/{pid}/characters/{cid}")
def delete_character(pid: str, cid: str):
    """Only one without lines; one with lines is merged into another instead."""
    history.record(pid, "删除角色")

    def fn(p):
        if any(s.speaker == cid for s in p.segments):
            raise HTTPException(409, "该角色仍有台词，请使用「合并至」将台词归入其他角色。")
        p.characters = [c for c in p.characters if c.id != cid]
    return {"project": update(pid, fn).to_json()}


@app.post("/api/projects/{pid}/characters/{cid}/merge")
def merge_character(pid: str, cid: str, data: dict = Body(...)):
    """Merge this character (or several: `also`) into another."""
    into = data["into"]
    history.record(pid, "合并角色")

    def fn(p):
        if not p.char(into):
            raise HTTPException(404, "该角色不存在，可能已被合并或删除。")
        pipeline.merge_characters(p, [cid, *data.get("also", [])], into)
    return {"project": update(pid, fn).to_json()}


@app.get("/api/projects/{pid}/characters/{cid}/sample")
def character_sample(pid: str, cid: str):
    """A few of the character's clearest lines back to back, so the user can tell who '角色 A' is."""
    import io

    import soundfile as sf
    p = P(pid)
    vocals, _ = pipeline.stems(p)
    own = [s for s in p.segments if s.speaker == cid]
    if not own:
        raise HTTPException(404, "该角色没有台词，无法试听。")
    lines = sorted([s for s in own if 1.0 <= s.dur <= 6.0] or own,
                   key=lambda s: (-s.speaker_confirmed, "speaker_guess" in s.flags, -min(s.dur, 3.5)))[:3]
    gap = np.zeros(int(0.35 * media.SR), dtype=np.float32)
    x = np.concatenate([np.concatenate([vocals[int(s.start * media.SR):int(s.end * media.SR)], gap]) for s in lines])
    buf = io.BytesIO()
    sf.write(buf, x, media.SR, format="WAV")
    return Response(buf.getvalue(), media_type="audio/wav")


@app.post("/api/projects/{pid}/speakers/bulk")
def bulk_speaker(pid: str, data: dict = Body(...)):
    """Set many lines to one speaker at once (multi-select in the list). No propagation."""
    ids, cid = set(data["ids"]), data["speaker"]
    history.record(pid, f"批量修改说话人（{len(ids)} 句）")

    def fn(p):
        for s in p.segments:
            if s.id in ids:
                s.speaker = cid
                s.speaker_confirmed = True
                s.flags = [f for f in s.flags if f != "speaker_guess"]
    return {"project": update(pid, fn).to_json()}


@app.get("/api/projects/{pid}/outdated")
def outdated(pid: str):
    return refresh.report(P(pid))


@app.get("/api/projects/{pid}/stale-voices")
def stale_voices(pid: str):
    """Lines whose selected take no longer matches: voiced for another character, or the English line changed since."""
    p = P(pid)
    return {"ids": [s.id for s in p.segments if p.take(s) and (getattr(p.take(s), "speaker", "") not in ("", s.speaker)
                                                               or (s.tgt and p.take(s).text.strip() != s.tgt.strip()))]}


@app.post("/api/projects/{pid}/characters/{cid}/save-to-library")
def save_to_library(pid: str, cid: str, data: dict = Body(default={})):
    """Store this character's voiceprint + best reference lines in its project's voice library."""
    p = P(pid)
    c = p.char(cid)
    if not c:
        raise HTTPException(404, "该角色不存在，可能已被合并或删除。")
    vocals, _ = pipeline.stems(p)
    try:
        with timed("save_char", pid):
            item = voicelib.save_character(p, c, vocals)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if p.series_id:
        series_mod.add_to_cast(p.series_id, [c.name])

    def fn(p):
        p.char(cid).library_id = item["id"]
    update(pid, fn)
    return {"library": voicelib.public(item)}


# each project has its own voice library (voicelib.py): /api/series/{sid}/voices

@app.get("/api/series/{sid}/voices")
def get_voices(sid: str):
    return [voicelib.public(x) for x in voicelib.library(sid)]


@app.get("/api/series/{sid}/voices/{vid}/sample")
def voice_sample(sid: str, vid: str):
    import io

    import soundfile as sf
    item = voicelib.get(sid, vid)
    if not item:
        raise HTTPException(404, "声音库中没有该角色。")
    buf = io.BytesIO()
    sf.write(buf, voicelib.sample(sid, item), media.SR, format="WAV")
    return Response(buf.getvalue(), media_type="audio/wav")


@app.patch("/api/series/{sid}/voices/{vid}")
def patch_voice(sid: str, vid: str, data: dict = Body(...)):
    item = voicelib.rename(sid, vid, data["name"]) if "name" in data else voicelib.get(sid, vid)
    if not item:
        raise HTTPException(404, "声音库中没有该角色。")
    return voicelib.public(item)


@app.delete("/api/series/{sid}/voices/{vid}")
def delete_voice(sid: str, vid: str):
    voicelib.remove(sid, vid)
    return {"ok": True}


# ------------------------------------------------------------------ static

class _UI(StaticFiles):
    """UI files must never be served from the WebView cache: after the exe is updated in place
    (post-commit fast sync) a cached app.js would keep running the old version. The fonts never change
    in place (scripts/fetch_fonts.py), so they are kept: 10 MB need not be checked on every start."""

    def file_response(self, full_path, *args, **kwargs):
        r = super().file_response(full_path, *args, **kwargs)
        fonts = str(full_path).endswith(".woff2")
        r.headers["Cache-Control"] = "public, max-age=31536000, immutable" if fonts else "no-cache"
        return r


def _boot_json():
    """What the home page shows at once, sent inside the page: the cards were drawn a moment after the heading,
    after four more requests (2026-11-10). Each part is what its own request returns; a part that fails is
    left out and the page asks for it as before."""
    out = {}
    for key, fn in (("projects", projects), ("series", list_series), ("version", version), ("disk", disk), ("system", system)):
        try:
            out[key] = fn()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    # inside <script>: no "</" may end it early
    return json.dumps(out, ensure_ascii=False, default=str).replace("</", "<\\/")


@app.get("/")
@app.get("/index.html")
def index():
    """The page with the theme and text size already on <html>: the first frame is drawn in the chosen colours
    (no dark flash before a light theme). mode 'system' is re-resolved by the page itself (web/index.html)."""
    from .themes import clean, resolve
    cfg = settings.load()
    c = clean({k: cfg.get(k) for k in ("style", "mode", "ui_size", "editor_layout")})
    page = (WEB / "index.html").read_text(encoding="utf-8").replace(
        '<html lang="zh-CN">', f'<html lang="zh-CN" data-style="{c["style"]}" data-mode="{c["mode"]}" data-look="{resolve(c["style"], c["mode"])}" data-size="{c["ui_size"]}" data-layout="{c["editor_layout"]}">', 1)
    page = page.replace("<!--boot-->", f"<script>window.__boot = {_boot_json()};</script>", 1)
    from .timeline import mark
    mark("home page sent")
    return Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


app.mount("/", _UI(directory=str(WEB), html=True), name="web")
