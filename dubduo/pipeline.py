"""Orchestrates stages over a project, as background jobs with progress reporting.

Each stage only fills in what is missing or not locked, so re-running is cheap and never
clobbers the user's manual edits.
"""
import functools
import json
import queue
import shutil
import threading
import time
import traceback
from pathlib import Path

import numpy as np

from . import asr, checks, cloud, control, diarize, download, errors, eta, exports, fetching, fit, langs, llm, media, mix, models, proofread, refresh, settings, songs, storage, subtitles, translate, tts, usage, versions, voicelib
from . import paths
from . import series as series_mod
from . import layout
from .project import PALETTE, Character, Project, Segment, is_placeholder, new_id, slug, update

# ---------------------------------------------------------------- jobs

_jobs = {}
_queue_lock = threading.Lock()  # guards starting the single job worker (one GPU job at a time)
LIVE = ("running", "paused", "queued")  # a job that holds or waits for the worker


class Job:
    def __init__(self, pid, kind, fn):
        self.id = new_id("j")
        self.pid, self.kind, self.fn = pid, kind, fn
        self.status, self.progress, self.message, self.error = "queued", 0.0, "等待处理…", ""
        self.log = []
        self.started = self.finished = None
        self.created = time.time()
        self.steps, self.step = [], 0   # [(name, expected seconds)] for the step list in the UI
        self.step_started = None
        self.used = {}                  # index of a finished step → seconds it took
        self.clock = eta.Clock()
        self.learn = None               # (step, video minutes): refine this machine's speed on success
        self.control = "run"            # what the user asked for: run / pause / stop (control.py)
        self.paused_at = None
        self.meter = None               # what it uses in the cloud (usage.py)
        self._wake = threading.Event()

    def remaining(self):
        return self.clock.remaining(self.steps, self.step, self.started, self.step_started, now=self.paused_at)

    def go(self, i, setup=0.0):
        """Step i begins: the one before it is over, and what it took is remembered."""
        now, c = time.time(), self.clock
        if self.step_started:
            self.used[self.step] = now - self.step_started
            if c.unit == "句" and len(c.marks) > 1 and c.marks[-1][1] == c.total >= 20 and self.steps[self.step][0] in ("voice", "qc"):
                (t1, d1), (t2, d2) = c.marks[0], c.marks[-1]
                if c.setup > eta.WARM or not cloud.on():  # a machine that was still up says nothing about starting one
                    eta.learn_lines(self.steps[self.step][0], t1 - self.step_started, (t2 - t1) / (d2 - d1))
        self.step, self.step_started = i, now
        c.enter(setup)

    def part(self, name, otherwise=None):
        """The sub-job of the planned step `name`, which begins now. Not planned: `otherwise`."""
        i = next((i for i, (n, _) in enumerate(self.steps) if n == name and i >= self.step), None)
        if i is None:
            return otherwise
        if i != self.step or not self.step_started:  # the first one began with the job
            self.go(i)
        total = sum(e for _, e in self.steps) or 1.0
        return _Step(self, sum(e for _, e in self.steps[:i]) / total, self.steps[i][1] / total)

    def count(self, done, total, unit="句"):
        """What the running step has finished, and of how much."""
        name = self.steps[self.step][0] if self.step < len(self.steps) else ""
        if name == "fix":
            return  # a few lines, several rounds: judged by its usual time
        if not done and name in ("voice", "qc") and unit == "句":  # now the lines are known: better than by the video's length
            for i in range(self.step, len(self.steps)):
                n, e = self.steps[i]
                if n in ("voice", "qc", "fix"):
                    setup, e = eta.lines(n, total, e)
                    self.steps[i] = (n, e)
                    if i == self.step:
                        self.clock.setup = setup
        self.clock.count(done, total, unit)

    def each(self, msg, lo, hi, n):
        """A progress function for a step over n lines: progress(share of them done)."""
        self.count(0, n)

        def progress(f):
            self.count(round(f * n), n)
            self.say(msg(f) if callable(msg) else f"{msg}… {int(f * 100)}%", lo + (hi - lo) * f)
        return progress

    def ask(self, what):
        """The user pauses, resumes or stops the job. A queued job is only stopped (it never starts)."""
        if self.status not in LIVE or (self.status == "queued" and what == "pause"):
            return False
        self.control = what
        self._wake.set()
        return True

    def checkpoint(self, pause=True, main=True):
        """Called by the job's own thread wherever it can stop or wait (control.check, every say).
        main=False: a helper thread of the job (stage_prepare); it waits too, the main thread keeps the books."""
        if self.control == "stop":
            raise control.Stopped()
        if pause and not main:
            while self.control == "pause":
                time.sleep(0.5)
            if self.control == "stop":
                raise control.Stopped()
            return
        if not pause or self.control != "pause" or self.status != "running":
            return
        self.status, self.paused_at = "paused", time.time()
        self.log.append(f"{time.strftime('%H:%M:%S')} 已暂停")
        while self.control == "pause":
            self._wake.wait(1.0)
            self._wake.clear()
        # the time spent paused is not working time: the elapsed time and the estimate skip it
        gap = time.time() - self.paused_at
        self.started += gap
        if self.step_started:
            self.step_started += gap
        self.clock.shift(gap)
        self.status, self.paused_at = "running", None
        if self.control == "stop":
            raise control.Stopped()
        self.log.append(f"{time.strftime('%H:%M:%S')} 继续处理")

    def plan(self, steps):
        self.steps = list(steps)
        self.clock.plan = sum(e for _, e in self.steps)

    def say(self, msg, progress=None):
        self.message = msg
        self.log.append(f"{time.strftime('%H:%M:%S')} {msg}")
        if progress is not None:
            self.progress = progress
            if len(self.steps) == 1:
                self.clock.fraction(progress)
        if control.current() == self.checkpoint:  # only the job's own thread may stop or wait here
            self.checkpoint()

    def to_json(self):
        out = {k: getattr(self, k) for k in ("id", "pid", "kind", "status", "progress", "message", "error", "started", "finished", "control")}
        out["log"] = self.log[-30:]
        out["steps"] = [{"key": n, "label": eta.LABELS.get(n, n), "expect": round(e), "used": round(self.used[i]) if i in self.used else None}
                        for i, (n, e) in enumerate(self.steps)]
        out["step"] = self.step
        if self.status in ("running", "paused"):
            out["elapsed"] = round((self.paused_at or time.time()) - self.started)
            if self.status == "running" and cloud.starting():
                out["message"] = cloud.starting() + "…"
            rem = self.remaining()
            out["eta"] = None if rem is None else round(rem)
            out["share"] = round(self.clock.shown, 3)
            out["work"] = self.work()
            out["cloud"] = self.meter.live() if self.meter and (cloud.on() or self.meter.machines) else None
        elif self.status == "queued":
            ahead = [j for j in _jobs.values() if j.status in LIVE and j.created < self.created]
            out["ahead"] = len(ahead)
            # the wait is what the jobs in front still need, as far as they know
            waits = [j.remaining() if j.started else j.clock.plan for j in ahead]
            out["wait"] = round(sum(w for w in waits if w)) if all(waits) else None
            out["eta"] = round(self.clock.plan) if self.clock.plan else None
        return out


    def work(self):
        """What the estimate is made of, for the user to check it against: pieces finished, speed, time since the last one."""
        c, now = self.clock, self.paused_at or time.time()
        each, _ = c.speed() if c.unit else (None, 0)
        out = {"state": c.state, "unit": c.unit, "total": c.total if c.unit else 0, "done": c.marks[-1][1] if c.unit and c.marks else 0,
               "speed": round(60 / each, 1) if each else None, "last": round(now - c.marks[-1][0]) if c.unit and c.marks else None,
               "in_step": round(now - (self.step_started or self.started)), "setup": round(c.setup), "rest": round(c.current), "bars": []}
        if c.unit and len(c.marks) > 1:
            t0 = self.step_started or self.started
            width = max((now - t0) / 40, 1.0)
            bars, last = [0] * 40, 0
            for t, d in c.marks:
                bars[min(max(int((t - t0) / width), 0), 39)] += d - last
                last = d
            out["bars"] = [round(b, 1) for b in bars]
        return out


def submit(pid, kind, fn, plan=None, learn=None):
    """Run fn(job) in the background, one GPU job at a time.
    plan: [(step, expected seconds)] for the remaining-time estimate (stage_all sets its own);
    learn: (step, video minutes) to refine this machine's speed when a whole-episode run succeeds."""
    job = Job(pid, kind, fn)
    if plan:
        job.plan(plan)
    job.learn = learn
    _jobs[job.id] = job
    for old in [j for j in list(_jobs.values()) if j.finished and time.time() - j.finished > 6 * 3600][:-20]:
        _jobs.pop(old.id, None)  # keep memory bounded in a long session; recent results stay visible
    _start_worker()
    _queue.put(job)
    return job


# one worker, first come first served: the UI promises "前面还有 N 个任务", and a plain lock does not keep order
_queue = queue.Queue()
_worker = None


def _start_worker():
    global _worker
    with _queue_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, daemon=True, name="dubduo-jobs")
            _worker.start()


def _work():
    while True:
        job = _queue.get()
        if job.control == "stop":  # cancelled while it waited
            job.status, job.finished = "stopped", time.time()
            job.say("已取消")
            continue
        job.status, job.started = "running", time.time()
        if job.kind != "voice-line":
            _mark(job.pid, lambda p: setattr(p, "running", {"kind": job.kind, "at": round(time.time())}))
        control.bind(job.checkpoint)
        if job.steps:
            job.go(0)
        meter = job.meter = usage.begin(job.kind, job.pid, step=lambda j=job: j.steps[j.step][0] if j.step < len(j.steps) else "", job=True)
        try:
            if not cloud.on():
                fetching.begin(job.say)
            with storage.LOCK:  # storage.tidy never converts or removes a file a job is reading
                job.fn(job)
            control.bind(None)
            job.status, job.progress = "done", 1.0
            job.say("完成")
            if job.learn:
                eta.learn(job.learn[0], time.time() - job.started, job.learn[1])
            _record_run(job.pid, job.kind)
        except control.Stopped:
            # what was finished is saved; the rest is left undone, as after a closed window, but not a failure
            control.bind(None)
            job.status = "stopped"
            job.say("已终止")
            _mark(job.pid, lambda p: setattr(p, "running", {}))
        except Exception as e:  # surface every failure to the UI
            control.bind(None)
            job.status, job.error = "error", errors.explain(e)
            job.say("处理未完成：" + job.error)
            traceback.print_exc()
            # one line failing is reported in the editor; the home page shows what stopped episode-level work
            err = {"kind": job.kind, "error": job.error, "at": round(time.time())} if job.kind != "voice-line" else None
            _mark(job.pid, lambda p: (setattr(p, "running", {}), err and setattr(p, "failed", err)))
        finally:
            control.bind(None)
            fetching.end()
            usage.finish(meter, job.status)
        job.paused_at = None
        job.finished = time.time()
        try:  # what this run left behind (a failed export's dub.wav, superseded takes…)
            d = layout.find(job.pid)
            if d:
                storage.tidy(d, busy=bool(active_for(job.pid)))
        except Exception:
            traceback.print_exc()


def _mark(pid, fn):
    try:
        update(pid, fn)
    except FileNotFoundError:
        pass  # project deleted while the job ran


def _record_run(pid, kind):
    def fn(p):
        p.runs = (p.runs + [{"stage": kind, "ver": versions.stamp(), "at": round(time.time())}])[-60:]
        p.running = {}
        # work succeeding again settles an earlier failure; what is still undone shows as 未完成
        p.failed = {}
    _mark(pid, fn)


def demo_jobs(spec):
    """For scripts/check.py only: jobs frozen in each state (no thread runs them), so the progress UI
    is laid out and audited like everything else. spec: 'pid:running,pid:paused,pid:queued'."""
    base = time.time()
    for i, item in enumerate(filter(None, spec.split(","))):
        pid, state = item.split(":")
        job = Job(pid, "auto", None)
        job.created = base + i  # in the order given: created in the same instant, the queue order was left to chance
        job.plan([(n, eta.expect(n, 24)) for n, _ in AUTO_STEPS])
        if state in ("running", "paused"):
            job.status, job.started, job.step, job.progress = state, time.time() - 3725, 5, 0.47
            job.step_started = now = time.time() - (600 if state == "paused" else 0)
            job.step_started -= 340
            job.used = dict(enumerate((300, 380, 240, 150, 160)))
            job.clock.enter(90)
            for n in range(1, 174):
                job.clock.count(n, 400, now=now - 2 - (173 - n) * 1.4)
            job.meter = usage.demo()
            job.message = "正在为「Satoru Gojo the Strongest Sorcerer」生成配音（第 173 / 400 句，含 3 个候选版本）…"
            if state == "paused":
                job.paused_at = time.time() - 600
        _jobs[job.id] = job


def live_jobs():
    """Every job under way or waiting, the running one first."""
    return sorted((j for j in _jobs.values() if j.status in LIVE), key=lambda j: (j.status == "queued", j.created))


def active_for(pid):
    """The episode's running job, else its first queued one (for the progress on the home page)."""
    live = [j for j in _jobs.values() if j.pid == pid and j.status in LIVE]
    live.sort(key=lambda j: (j.status == "queued", j.created))
    return live[0].to_json() if live else None


def jobs_for(pid):
    return [j.to_json() for j in _jobs.values() if j.pid == pid][-10:]


def get_job(jid):
    return _jobs.get(jid)


# ---------------------------------------------------------------- stems cache

_stems = {}


def stems(p: Project):
    """(vocals, None): the separated voices, mono. The second slot is where the music stem used to be;
    nothing uses it (the dub track starts from the original soundtrack)."""
    f = media.stem(p.dir, "vocals")
    key = (p.id, str(f), f.stat().st_mtime if f.exists() else 0)
    if key not in _stems:
        _stems.clear()
        _stems[key] = (media.read_mono(f), None)
    return _stems[key]


# ---------------------------------------------------------------- create

def create(source, name="", start=0.0, dur=0.0, audio_stream=0, sub_ja="", sub_ref="", sub_ref_stream=None, skip=(), series_id="", episode="", source_url="",
           src_lang="", tgt_lang=""):
    """dur 0 = to the end. skip: [(a, b)] in source time; lines there are left in the original language.
    src_lang / tgt_lang: codes of langs.py ("" = the project's default; source "auto" = detect from the audio)."""
    src = Path(source)
    if not src.exists():
        raise FileNotFoundError(source)
    info = media.probe(src)
    full = info["duration"]
    dur = min(dur or full, full - start)
    p = Project(id=f"{slug(name or src.stem)}_{new_id()}", name=name or src.stem, source=str(src), clip_start=start, clip_dur=dur, duration=dur,
                series_id=series_id, episode=episode or series_mod.guess_episode(src), created_with=versions.stamp(),
                source_url=source_url if download.owns(src) else "")
    s = series_mod.load(series_id)
    if s:
        p.honorifics = s.honorifics
    p.src_lang = langs.code(src_lang or (s.src_lang if s else ""), langs.AUTO)
    p.tgt_lang = langs.code(tgt_lang or (s.tgt_lang if s else ""), "en")
    skip = [(max(a - start, 0.0), min(b - start, dur)) for a, b in skip if b > start and a < start + dur]
    p.dir.mkdir(parents=True, exist_ok=True)
    (p.dir / "input.json").write_text(
        __import__("json").dumps({"audio_stream": audio_stream, "sub_ja": sub_ja, "sub_ref": sub_ref, "sub_ref_stream": sub_ref_stream,
                                  "skip": [[round(a, 2), round(b, 2)] for a, b in skip if b - a > 0.5]}, ensure_ascii=False),
        encoding="utf-8")
    p.save()
    return p


def _inputs(p):
    import json
    f = p.dir / "input.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


# ---------------------------------------------------------------- stages

def _need_source(p, job):
    """The source video, downloaded again from its link if it was deleted after an export (download.py)."""
    if not Path(p.source).exists() and p.source_url:
        download.ensure(p, say=lambda m, x=None: job.say(m))


def job_is_whole(job):
    """Whether further steps follow this one in the same run."""
    return isinstance(job, _SubJob)


def stage_prepare(p: Project, job: Job):
    inp = _inputs(p)
    cfg = settings.load()
    if not (media.stem(p.dir, "audio").exists() and (p.dir / "video.mp4").exists()):
        _need_source(p, job)
    if not media.stem(p.dir, "audio").exists():
        job.say("正在提取音轨…", 0.02)
        media.extract_audio(p.source, p.dir / "audio.flac", p.clip_start, p.clip_dur, inp.get("audio_stream", 0))
    # Two independent chains run side by side, each about as long as the video: the preview video and
    # the on-screen face check (CPU: decoding, onnxruntime) and the vocal separation (GPU).
    away = cloud.on(cfg)
    state = {"video": 0.0, "error": None, "note": "", "pieces": None}
    check = functools.partial(control.current(), main=False) if control.current() else None

    def video_chain():
        control.bind(check)
        try:
            if not (p.dir / "video.mp4").exists():
                media.make_proxy(p.source, p.dir / "video.mp4", p.clip_start, p.clip_dur, progress=lambda f: state.update(video=0.3 * f))
            state["video"] = 0.3
            if not (p.dir / "mouth.json").exists():
                from . import mouth
                mouth.save(p, mouth.analyze(p.dir / "video.mp4", duration=p.duration,
                                            progress=lambda f: state.update(video=0.3 + 0.7 * f)))
            state["video"] = 1.0
        except control.Stopped:
            pass
        except Exception as e:  # reported by the main thread
            state["error"] = e

    def separation():
        control.bind(check)
        try:
            if not media.stem(p.dir, "vocals").exists():
                from . import separate
                a, m, o = media.stem(p.dir, "audio"), cfg["separator"]["model"], cfg["separator"]["overlap"]
                if away:
                    cloud.separate(a, p.dir, m, o, say=lambda t: state.update(note=t), progress=lambda k, n: state.update(pieces=(k, n)),
                                   first=lambda: cloud.ahead("transcribe", cfg) if job_is_whole(job) else None)
                else:
                    separate.run(a, p.dir, m, o, log=lambda m: None)
                    models.release()
        except control.Stopped:
            models.release()
        except Exception as e:
            state["error"] = e

    chains = [threading.Thread(target=f, daemon=True, name=f"dubduo-{f.__name__}") for f in (video_chain, separation)]
    for t in chains:
        t.start()
    try:
        while any(t.is_alive() for t in chains):
            # what is really known: the pieces that are back from the cloud. On this computer the separation says nothing
            # until it is done; no percentage is made up for it
            k, n = state["pieces"] or (0, 0)
            over = not chains[1].is_alive()
            sep = 1.0 if over else k / n if n else 0.0
            vid = state["video"]
            if state["note"] and cloud.deployment()["state"] == "working":
                job.say(state["note"], 0.03 + 0.435 * vid)
                chains[1].join(1)
                continue
            parts = [("云端" if away else "") + "人声分离" + ("已完成" if over else f" {k}/{n} 段" if n else "进行中"),
                     "画外音检测" + ("已完成" if vid >= 1 else f" {int(vid * 100)}%")]
            job.say("正在分离人声并检测画外音台词：" + "，".join(parts), 0.03 + 0.87 * (sep + vid) / 2 if n or over else None)
            chains[0].join(1) if chains[0].is_alive() else chains[1].join(1)
    except control.Stopped:
        chains[1].join(30)  # the next job must not share the GPU with a separation still winding down
        raise
    if state["error"]:
        raise state["error"]
    job.say("正在生成试听音频…", 0.92)
    if not (p.dir / "audio.m4a").exists():  # the editor plays the original from this
        media.to_m4a(media.stem(p.dir, "audio"), p.dir / "audio.m4a")
    # reference subtitles (embedded stream or external file)
    if inp.get("sub_ref_stream") is not None and not (p.dir / "ref.ass").exists():
        media.extract_subtitle(p.source, inp["sub_ref_stream"], p.dir / "ref.ass")
    elif inp.get("sub_ref") and not (p.dir / "ref.ass").exists():
        shutil.copy(inp["sub_ref"], p.dir / ("ref" + Path(inp["sub_ref"]).suffix))
    if stage_index(p.stage) < stage_index("separated"):  # done again for an episode further on: 继续处理 must not start over from here
        p.stage = "separated"
    p.save()


def _ja_subs(p, sub_ja):
    """Path of the subtitles in the source language (the key keeps its old name "sub_ja"): an external file,
    or "stream:N" = a text subtitle stream of the video."""
    if not str(sub_ja).startswith("stream:"):
        return sub_ja
    f = p.dir / "ja_sub.ass"
    if not f.exists():
        media.extract_subtitle(p.source, int(sub_ja.split(":")[1]), f)
    return f


def _ref_lines(p):
    f = next(iter(sorted(p.dir.glob("ref.*"))), None)
    if not f or f.suffix == ".json":
        return []
    lines = subtitles.load(f)
    found = subtitles.languages(lines)
    # a bilingual fansub (Chinese + Japanese) as reference: its translation is the reference, not the original
    lang = next((x for x in found if x != p.src_lang), found[0] if found else "en")
    lines = subtitles.dialogue_only(lines, lang)
    return [l | {"start": l["start"] - p.clip_start, "end": l["end"] - p.clip_start} for l in lines
            if p.clip_start - 1 <= l["start"] <= p.clip_start + p.clip_dur + 1]


def stage_transcribe(p: Project, job: Job):
    inp = _inputs(p)
    cfg = settings.load()
    cloud.warm(cfg)  # needed after the recognition, about as long from now as it takes to start (any sooner is paid waiting)
    vocals, _ = stems(p)
    keep = {s.id: s for s in p.segments if s.locked}
    skip = inp.get("skip") or []

    def skipped(a, b):  # ranges the user excluded in the clip picker stay untouched (original audio)
        m = (a + b) / 2
        return any(x <= m <= y for x, y in skip)
    lines = []
    if inp.get("sub_ja"):
        job.say("正在从原文字幕导入台词…", 0.05)
        lines = subtitles.load(_ja_subs(p, inp["sub_ja"]))
        if p.src_lang == langs.AUTO:
            update(p.id, lambda fresh: setattr(fresh, "src_lang", subtitles.guess_lang(lines)))
            p = Project.load(p.id)
        # subtitles in another language than the one now chosen for the episode: recognise the speech instead
        lines = subtitles.dialogue_only(lines, p.src_lang)
        lines = [l for l in lines if p.clip_start <= l["start"] < p.clip_start + p.clip_dur
                 and not skipped(l["start"] - p.clip_start, l["end"] - p.clip_start)]
    if lines:
        segs = []
        for l in lines:
            a, b = asr.tighten(vocals, l["start"] - p.clip_start, l["end"] - p.clip_start)
            text = l["text"].replace(" ", "　") if p.src_lang == "ja" else l["text"]
            segs.append(Segment(id=new_id("s"), start=round(a, 3), end=round(b, 3), src=text, asr_conf=1.0))
        segs = _merge_dupes(segs)
    else:
        job.say("正在检测台词位置…", 0.05)
        spans = [(a, b) for a, b in asr.find_lines(vocals) if not skipped(a, b)]
        if p.src_lang == langs.AUTO:
            job.say("正在识别视频的语言…", 0.08)
            lang, share = asr.detect(vocals, spans)
            job.say(f"视频语言：{langs.label(lang)}（{round(share * 100)}% 的抽样台词判断为此语言）", 0.09)
            update(p.id, lambda fresh: setattr(fresh, "src_lang", lang))
            p = Project.load(p.id)
        what = langs.label(p.src_lang)
        job.say(f"正在识别{what}，共 {len(spans)} 句…", 0.1)
        res = asr.transcribe(vocals, spans, cfg["asr"]["model"], lang=p.src_lang,
                             progress=job.each(f"正在识别{what}", 0.1, 0.95, len(spans)))
        segs = [Segment(id=new_id("s"), start=round(a, 3), end=round(b, 3), src=t, asr_conf=round(c, 3)) for (a, b), (t, c) in zip(spans, res) if t]
        for s in segs:
            if s.asr_conf < 0.45 and len(s.src.strip("…・.!?！？ っッー")) >= 3:
                s.flags.append("asr_low")
        models.release()
    refs = _ref_lines(p)
    for s in segs:
        s.ref = subtitles.overlap_text(refs, s.start, s.end)
        if p.src_lang == "ja" and checks.is_nonverbal(s.src):
            s.mode = "original"  # gasps / laughs keep the actor's own breath; switchable per line
    p.segments = sorted(list(keep.values()) + [s for s in segs if not any(_overlaps(s, k) for k in keep.values())], key=lambda s: s.start)
    find_songs(p, job, vocals, 0.86)
    separate_songs(p, job, 0.9)
    if not lines:
        proofread.apply(p, check_hearing(p, job, 0.93, 0.06))
    p.checked = {k: versions.stamp() for k in ("recover", "songs", "proofread")}
    p.add_usage(translate.take_usage())
    p.stage = "transcribed"
    p.save()


def find_songs(p, job, vocals, at=0.0):
    """Decide which lines are sung and which mix speech with lyric fragments, and apply it to p (in memory).
    Returns (sung ids, {id: spoken part})."""
    job.say("正在识别歌曲（片头曲、片尾曲、插曲）…", at)
    songs.measure(p, vocals)
    sung, mixed = songs.detect(p, log=job.say)
    apply_songs(p, sung, mixed)
    return sung, mixed


def separate_songs(p, job, at=0.0):
    """Speech vs. singing inside song spans (dialogue.py), so dubbed lines there keep the singing.
    Optional: without it (no download, no GPU memory) those lines take the singing out as before."""
    if not songs.spans(p):
        (p.dir / "songsep.npz").unlink(missing_ok=True)
        return
    job.say("正在分离歌曲中的对白与歌声…", at)
    from . import dialogue
    try:
        dialogue.run(p, log=job.say)
    except Exception as e:  # noqa: BLE001  (network, disk, GPU memory: the episode goes on)
        traceback.print_exc()
        job.say(f"歌曲中的对白与歌声未能分离，与歌曲重叠的台词配音时歌声会中断：{type(e).__name__}: {e}")


def check_hearing(p, job, at=0.0, span=0.05):
    """Misheard lines (proofread.py): {id: decision}, not yet applied. The picture is read only when the
    file brought no subtitles. Without a language model nothing changes."""
    job.say("正在结合上下文校对语音识别结果…", at)
    has_subs = any(s.ref for s in p.segments)
    try:
        got, burned = proofread.run(p, use_screen=not has_subs, log=job.say,
                                    progress=lambda f: job.say("正在读取画面字幕，校对可疑台词…" if f > 0.3 else "正在结合上下文校对语音识别结果…", at + span * f))
    except llm.LLMError as e:
        job.say(f"未能校对语音识别结果（语言模型未响应：{e}）")
        return {}
    finally:
        models.release()
    n = sum(d["ja"] != p.find(k).src for k, d in got.items())
    if n:
        job.say(f"校对语音识别：{n} 句需更正"
                + ("（已参考画面字幕）" if burned else ""), at + span)
    return got


def apply_songs(p, sung, mixed):
    """Returns (lines that became songs, lines whose lyric fragments were cut)."""
    n = songs.mark(p, sung)
    cut = songs.trim(p, mixed)
    songs.flag_overlaps(p)
    return n, cut


def _merge_dupes(segs):
    out = []
    for s in sorted(segs, key=lambda s: s.start):
        if out and out[-1].src == s.src and s.start - out[-1].end < 0.3:
            out[-1].end = max(out[-1].end, s.end)
            continue
        out.append(s)
    return out


def _overlaps(a, b):
    return min(a.end, b.end) - max(a.start, b.start) > 0.3 * min(a.dur, b.dur)


def stage_diarize(p: Project, job: Job):
    vocals, _ = stems(p)
    job.say("正在提取声纹…", 0.05)
    todo = [s for s in p.segments if not s.locked and not songs.is_song(s)]
    embs = diarize.embed_segments(vocals, todo)
    refs = _ref_lines(p)
    named = {s.id: subtitles.overlap_name(refs, s.start, s.end) for s in todo} if refs else {}
    # drop auto-named characters from a previous run; user-named ones stay
    locked_chars = {s.speaker for s in p.segments if s.locked}
    p.characters = [c for c in p.characters if c.name_source not in ("", "ai") or c.id in locked_chars]
    existing = {c.name: c for c in p.characters}

    def char_named(name, source=""):
        if name not in existing:
            c = Character(id=new_id("c"), name=name, color=PALETTE[len(existing) % len(PALETTE)], name_source=source)
            existing[name] = c
            p.characters.append(c)
        return existing[name]

    if named and sum(1 for v in named.values() if v) > 0.6 * len(todo):
        job.say("正在采用参考字幕中的角色名…", 0.5)
        for s in todo:
            if named.get(s.id):
                s.speaker = char_named(named[s.id], "subs").id
        # lines without a name: nearest named character by voice
        cents = {}
        for c in p.characters:
            e = [embs[s.id] for s in todo if s.speaker == c.id and s.id in embs]
            if e:
                cents[c.id] = np.mean(e, axis=0)
        for s in todo:
            if not s.speaker and s.id in embs and cents:
                s.speaker, sim = diarize.nearest_character(embs[s.id], cents)
                s.flags.append("speaker_guess")
    else:
        job.say("正在按声音区分角色…", 0.4)
        ids = [s.id for s in todo if s.id in embs]
        X = np.array([embs[i] for i in ids]) if ids else np.zeros((0, 256))
        dur = np.array([p.seg(i).dur for i in ids])
        labels, conf = diarize.assign_labels(X, dur)
        cents = [X[labels == k].mean(0) for k in range(labels.max() + 1)] if len(ids) else []
        # characters the user already named/kept (re-running) are matched first, then the library
        known = {}
        for c in p.characters:
            e = [embs[s.id] for s in p.segments if s.speaker == c.id and s.locked and s.id in embs]
            if e:
                known[c.id] = np.mean(e, axis=0)
        cluster_char, letter = {}, 0
        for k, cen in enumerate(cents):
            if known:
                cid, sim = diarize.nearest_character(cen, known)
                if sim >= diarize.MATCH_THRESHOLD:
                    cluster_char[k] = p.char(cid)
                    continue
            item, sim = voicelib.match(cen, p.series_id)
            if item:
                c = char_named(item["name"], "library")
                c.library_id = item["id"]
            else:
                c = char_named(f"角色 {chr(65 + letter)}" if letter < 26 else f"角色 {letter + 1}")
                letter += 1
            cluster_char[k] = c
        lab_of = {i: (int(l), float(m)) for i, l, m in zip(ids, labels, conf)}
        fallback = cluster_char.get(0)
        for s in todo:
            s.flags = [f for f in s.flags if f != "speaker_guess"]
            if s.id in lab_of:
                k, margin = lab_of[s.id]
                s.speaker = cluster_char[k].id
                # very short lines ("…", "ん?") are always uncertain but rarely matter; only flag real lines
                if margin < diarize.LOW_CONF and s.dur >= 0.8:
                    s.flags.append("speaker_guess")
            elif fallback:
                s.speaker = fallback.id
                s.flags.append("speaker_guess")
    np.savez(p.dir / "embeddings.npz", ids=np.array(list(embs)), X=np.array(list(embs.values())))
    # merge, don't overwrite: lines may have been edited (text, lock) while voices were being compared
    assigned = {s.id: (s.speaker, [f for f in s.flags if f == "speaker_guess"]) for s in todo}
    chars = p.characters

    def commit(fresh):
        for s in fresh.segments:
            if s.id in assigned and not s.locked:
                s.speaker = assigned[s.id][0]
                s.flags = [f for f in s.flags if f != "speaker_guess"] + assigned[s.id][1]
        have = {c.id for c in chars}
        fresh.characters = chars + [c for c in fresh.characters if c.id not in have]
        fresh.characters = [c for c in fresh.characters if any(s.speaker == c.id for s in fresh.segments)]
        fresh.stage = "diarized"
    update(p.id, commit)
    job.say("正在检查一句中是否有两人说话…", 0.8)
    split_mixed(Project.load(p.id), job, vocals, embs)


def _char_centroids(p: Project, emb):
    cents = {}
    for c in p.characters:
        if c.name_source == "song":
            continue
        e = [emb[s.id] for s in p.segments if s.speaker == c.id and s.id in emb and s.dur >= 1.0 and not songs.is_song(s)]
        if len(e) >= 2:
            cents[c.id] = np.mean(e, axis=0)
    return cents


def split_mixed(p: Project, job, vocals, emb=None):
    """Split lines in which two characters speak (see diarize.find_splits). Each half is transcribed
    again, gets its own speaker and has to be translated and voiced anew. Returns the new line ids."""
    emb = emb if emb is not None else _embeddings(p)
    todo = [s for s in p.segments if not s.locked and not songs.is_song(s) and s.mode != "original"]
    # a voice group of mostly gasps and grunts (JJK S2E03 角色 F: median 0.6 s) has no reliable voiceprint
    # and split「悟、昨日から…」off Geto; only groups with mostly real lines can take half of a line
    real = {c.id for c in p.characters if np.mean([s.dur >= 1.0 for s in p.segments if s.speaker == c.id] or [0]) >= 0.5}
    cuts = diarize.find_splits(vocals, todo, {k: v for k, v in _char_centroids(p, emb).items() if k in real})
    if not cuts:
        _checked(p.id, "split")
        return []
    job.say(f"发现 {len(cuts)} 句含两人台词，正在拆分并重新识别…")
    halves = []
    for sid, at, _, _ in cuts:
        s = p.seg(sid)
        halves += [(s.start, at), (at, s.end)]
    texts = asr.transcribe(vocals, halves, settings.load()["asr"]["model"], lang=src_lang(p))
    models.release()
    new = {}
    for n, (sid, at, ca, cb) in enumerate(cuts):
        (ta, qa), (tb, qb) = texts[2 * n], texts[2 * n + 1]
        if not ta or not tb:
            continue
        new[sid] = [Segment(id=new_id("s"), start=p.seg(sid).start, end=at, src=ta, asr_conf=round(qa, 3), speaker=ca, flags=["split"]),
                    Segment(id=new_id("s"), start=at, end=p.seg(sid).end, src=tb, asr_conf=round(qb, 3), speaker=cb, flags=["split"])]
    for parts in new.values():
        emb.update(diarize.embed_segments(vocals, parts))
    np.savez(p.dir / "embeddings.npz", ids=np.array(list(emb)), X=np.array(list(emb.values())))

    def commit(fresh):
        out = []
        for old in list(fresh.segments):
            if old.id in new and not old.locked:
                fresh.segments.remove(old)
                for s in new[old.id]:
                    s.ref = old.ref
                    fresh.segments.append(s)
                    out.append(s.id)
        fresh.segments.sort(key=lambda s: s.start)
        fresh.checked = {**fresh.checked, "split": versions.stamp()}
        return out
    return update(p.id, commit)


def recover_missed(p: Project, job, vocals):
    """Voice outside every line (speech the detector missed, e.g. shouting over music): transcribe it and
    add the real words as new lines with the nearest character by voice. Returns the new line ids."""
    runs = [(max(a - 0.1, 0), b + 0.1) for a, b in asr.uncovered(vocals, p.segments)]
    if not runs:
        _checked(p.id, "recover")
        return []
    job.say(f"正在识别 {len(runs)} 处未被识别的人声…")
    texts = asr.transcribe(vocals, runs, settings.load()["asr"]["model"], lang=src_lang(p))
    models.release()
    found = [Segment(id=new_id("s"), start=round(a, 3), end=round(b, 3), src=tx, asr_conf=round(q, 3), flags=["recovered"])
             for (a, b), (tx, q) in zip(runs, texts) if tx and not checks.is_nonverbal(tx) and q >= 0.35]
    emb = _embeddings(p)
    if found:
        emb.update(diarize.embed_segments(vocals, found))
        np.savez(p.dir / "embeddings.npz", ids=np.array(list(emb)), X=np.array(list(emb.values())))
    cents = _char_centroids(p, emb)
    for s in found:
        if s.id in emb and cents:
            s.speaker = diarize.nearest_character(emb[s.id], cents)[0]
            s.flags.append("speaker_guess")

    def commit(fresh):
        have = [(x.start, x.end) for x in fresh.segments]
        add = [s for s in found if all(min(e, s.end) - max(a, s.start) < 0.3 * s.dur for a, e in have)]
        for s in add:
            if not fresh.char(s.speaker):
                s.speaker = ""
        fresh.segments = sorted(fresh.segments + add, key=lambda s: s.start)
        fresh.checked = {**fresh.checked, "recover": versions.stamp()}
        return [s.id for s in add]
    return update(p.id, commit)


def _checked(pid, what):
    update(pid, lambda fresh: setattr(fresh, "checked", {**fresh.checked, what: versions.stamp()}))


def stage_review(p: Project, job: Job, follow=True):
    """For episodes processed before these checks existed (or to check again): find missed lines, song
    lyrics and lines with two speakers, then translate and voice what changed and rebuild the track
    (follow=False: the caller does, together with the rest of the episode)."""
    vocals, _ = stems(p)
    job.say("正在查找未被识别的台词…", 0.02)
    added = recover_missed(p, job, vocals)
    p = Project.load(p.id)
    job.say("正在识别歌曲…", 0.2)
    sung, mixed = find_songs(p, job, vocals, 0.2)
    usage = translate.take_usage()
    prosody_of = {s.id: s.prosody for s in p.segments}

    def commit(fresh):
        fresh.add_usage(usage)
        for s in fresh.segments:
            if prosody_of.get(s.id) and "steady" not in (s.prosody or {}):
                s.prosody = prosody_of[s.id]
        n, cut = apply_songs(fresh, sung, mixed)
        # a voice group that only held the singing (e.g. "Singer") is now empty; user-named ones stay
        fresh.characters = [c for c in fresh.characters if c.name_source not in ("", "ai") or any(s.speaker == c.id for s in fresh.segments)]
        fresh.checked = {**fresh.checked, "songs": versions.stamp()}
        return n, cut
    n_song, cut = update(p.id, commit)
    separate_songs(Project.load(p.id), job, 0.4)
    job.say("正在检查一句中是否有两人说话…", 0.42)
    split = split_mixed(Project.load(p.id), job, vocals)
    fixed = []
    if not _inputs(p).get("sub_ja"):
        heard = check_hearing(Project.load(p.id), job, 0.45, 0.08)

        def correct(fresh):
            fixed.extend(proofread.apply(fresh, heard))
            fresh.checked = {**fresh.checked, "proofread": versions.stamp()}
        update(p.id, correct)
    p = Project.load(p.id)
    # lines with lyrics cut out or a corrected original are translated anew (and the director reads them again)
    new = [i for i in dict.fromkeys(added + split + cut + fixed) if p.find(i)]
    if fixed and stage_index(p.stage) >= stage_index("scripted"):
        redirect(p, set(fixed))
        p = Project.load(p.id)
    if follow and new and stage_index(p.stage) >= stage_index("translated"):
        stage_translate(p, _SubJob(job, 0.55, 0.1), only=set(new))
        p = Project.load(p.id)
    if follow and new and stage_index(p.stage) >= stage_index("voiced"):
        stage_voice(p, _SubJob(job, 0.65, 0.3), only=[i for i in new if p.find(i) and p.find(i).tgt])
    if follow and (p.mixed_at or n_song or new):
        stage_mix(Project.load(p.id), _SubJob(job, 0.95, 0.05))
    job.say(f"复查完成：补充 {len(added)} 句遗漏台词，{n_song} 句识别为歌词并保留原唱，拆分 {len(split) // 2} 句两人台词"
            + (f"，{len(cut)} 句去除了混入的歌词" if cut else "") + (f"，校正 {len(fixed)} 句识别错误" if fixed else ""))


def _embeddings(p: Project):
    f = p.dir / "embeddings.npz"
    if not f.exists():
        return {}
    d = np.load(f)
    return dict(zip(d["ids"].tolist(), d["X"]))


def propagate_speaker(p: Project, sid: str):
    """The user just set the speaker of `sid`: move other unlocked, unconfirmed lines that sound
    nearly identical to it. The corrected line and every line the user touched become anchors."""
    emb = _embeddings(p)
    if sid not in emb:
        return []
    segs = [s for s in p.segments if s.id in emb and s.speaker and not songs.is_song(s)]
    idx = {s.id: n for n, s in enumerate(segs)}
    if sid not in idx:  # a song line, or one without a speaker: nothing to learn from
        return []
    X = np.array([emb[s.id] for s in segs])
    labels = np.array([s.speaker for s in segs], dtype=object)
    anchors = {idx[s.id]: s.speaker for s in segs if s.locked or s.speaker_confirmed or s.id == sid}
    moved = diarize.propagate(X, labels, anchors, changed=[idx[sid]])
    out = []
    for n, new in moved.items():
        s = segs[n]
        s.speaker = new
        if "speaker_guess" not in s.flags:
            s.flags.append("speaker_guess")  # moved automatically: worth a glance
        out.append(s.id)
    return out


def _voiced_lines(p: Project):
    """The lines with a voiceprint and a speaker, as arrays: (segments, voiceprints, seconds, speaker ids)."""
    emb = _embeddings(p)
    song = {c.id for c in p.characters if c.name_source == "song"}
    segs = [s for s in p.segments if s.id in emb and s.speaker and s.speaker not in song and not songs.is_song(s)]
    return segs, np.array([emb[s.id] for s in segs]), np.array([s.dur for s in segs]), np.array([s.speaker for s in segs], dtype=object)


def same_person(p: Project):
    """Characters that are one person by today's grouping (diarize.one_person), as lists of ids, the one with the most
    speech first. For episodes grouped before it existed; a character the user named is only ever the one that stays."""
    segs, X, dur, lab = _voiced_lines(p)
    if len(set(lab.tolist())) < 2:
        return []
    joined = diarize.one_person(X, dur, lab)
    out = {}
    for c in p.characters:
        m = lab == c.id
        if not m.any():
            continue
        goes = max(set(joined[m].tolist()), key=lambda k: dur[m & (joined == k)].sum())
        if goes == c.id or c.name_source not in ("", "ai") or dur[m & (joined == goes)].sum() < 0.8 * dur[m].sum():
            continue  # a group of short noises belongs to several people at once: no single one to join
        if is_placeholder(c.name) or (p.char(goes) and is_placeholder(p.char(goes).name)):  # two names: two people
            out.setdefault(goes, []).append(c.id)
    return [[k] + v for k, v in out.items() if p.char(k)]


def merge_suggestions(p: Project, threshold=0.45):
    """Pairs of characters whose voices are similar enough that they may be the same person
    (typically one actor split by emotion: calm vs shouting), without those same_person() already joins."""
    segs, X, dur, lab = _voiced_lines(p)
    if not len(segs):
        return []
    sure = [set(g) for g in same_person(p)]
    ids = [c.id for c in p.characters if ((lab == c.id) & (dur >= 1.0)).any()]
    C = diarize._centroids(diarize._norm(X), dur, lab, ids) if ids else []
    out = []
    for i, a in enumerate(ids):
        for j in range(i + 1, len(ids)):
            sim = float(C[i] @ C[j])
            if sim >= threshold and not any(a in g and ids[j] in g for g in sure):
                out.append({"a": a, "b": ids[j], "sim": round(sim, 2)})
    return sorted(out, key=lambda x: -x["sim"])[:6]


def merge_characters(p: Project, ids, into):
    """The lines of `ids` become `into`'s. Which speaker a line has is then judged again among those left: a line that
    was only undecided between two halves of one person no longer needs a look."""
    ids = set(ids) - {into}
    for s in p.segments:
        if s.speaker in ids:
            s.speaker = into
    for c in p.characters:
        if c.id in ids and c.ref_segments:
            p.char(into).ref_segments += [r for r in c.ref_segments if r not in p.char(into).ref_segments]
    p.characters = [c for c in p.characters if c.id not in ids]
    segs, X, dur, lab = _voiced_lines(p)
    if not len(segs):
        return
    left = sorted(set(lab.tolist()))
    X = diarize._norm(X)
    sims = X @ diarize._centroids(X, dur, lab, left).T
    margin = diarize._margin(sims)
    for s, m, best in zip(segs, margin, sims.argmax(1)):
        if "speaker_guess" in s.flags and m >= diarize.LOW_CONF and left[best] == s.speaker:
            s.flags = [f for f in s.flags if f != "speaker_guess"]
    # what it was called and why was said about a part of the person
    for c in p.characters:
        if c.ai_name and "（可能与" in c.ai_name and not any(o.name in c.ai_name for o in p.characters if o.id != c.id):
            c.ai_name = ""


def stage_script(p: Project, job: Job, names=True):
    """Read the script: measure delivery, name the characters, direct every line (see script.py)."""
    from . import script
    vocals, _ = stems(p)
    job.say("正在测量原声的音高、音量与明亮度…", 0.03)
    script.measure(p, vocals)
    measured = {s.id: s.prosody for s in p.segments}
    update(p.id, lambda fresh: [setattr(s, "prosody", measured[s.id]) for s in fresh.segments if s.id in measured and not s.prosody])
    measure_emotion(Project.load(p.id), job, vocals, 0.08)
    p = Project.load(p.id)
    if names and any(is_placeholder(c.name) or c.name_source in ("", "ai") for c in p.characters):
        job.say("正在识别角色名…", 0.15)
        from .llm import LLMError
        try:
            guesses = script.name_characters(p)
        except LLMError as e:  # names can be set by hand; the rest of the episode should not wait on this
            job.say(f"角色名识别未完成，可稍后在角色面板中手动命名：{e}")
            guesses = []

        def commit_names(fresh):
            r = script.apply_names(fresh, guesses)
            fresh.add_usage(translate.take_usage())
            return r
        renamed, suggested = update(p.id, commit_names)
        job.say(f"已识别 {renamed} 个角色" + (f"，另有 {suggested} 个给出建议名称" if suggested else ""), 0.3)
        p = Project.load(p.id)
    todo = [s for s in p.segments if s.src and not s.locked and (s.direction or {}).get("by") != "user" and not songs.is_song(s)]
    job.say(f"正在标注情绪与表达方式，共 {len(todo)} 句…", 0.32)
    stopped = None
    try:
        res, summary = script.direct(p, todo, progress=job.each("正在进行剧本分析", 0.32, 0.98, len(todo)))
    except control.Stopped as e:  # the lines already directed keep their direction
        if not e.partial:
            raise
        (res, summary), stopped = e.partial, e
    stamp = versions.stamp()

    def commit(fresh):
        fresh.add_usage(translate.take_usage())
        for s in fresh.segments:
            if s.id in res and not s.locked and (s.direction or {}).get("by") != "user":
                s.direction = res[s.id] | {"ver": stamp}
        # a second opinion on songs: the director thought it sung and it sounds melodic
        songs.mark(fresh, {s.id for s in fresh.segments if res.get(s.id, {}).get("sung") and (songs.melodic(s) or 0) >= 0.5})
        fresh.scene = summary
        if not stopped and stage_index(fresh.stage) < stage_index("scripted"):
            fresh.stage = "scripted"
    update(p.id, commit)
    if stopped:
        raise stopped


def measure_emotion(p: Project, job, vocals, at=0.0):
    """Emotion curves of the original lines and the scene arcs (emotion.py); relative to each character's
    usual voice, so measured again whenever the script is read (speakers may have changed)."""
    from . import emotion
    job.say("正在测量每句原声的情绪曲线…", at)
    emotion.analyze(p, vocals)
    got = {s.id: s.emotion for s in p.segments}
    update(p.id, lambda fresh: [setattr(s, "emotion", got.get(s.id) or {}) for s in fresh.segments])


def redirect(p: Project, ids):
    """Direct these lines again (their original text changed); the user's own directions stay."""
    from . import script
    todo = [s for s in p.segments if s.id in ids and s.src and not s.locked and (s.direction or {}).get("by") != "user"]
    if not todo:
        return
    try:
        res, _ = script.direct(p, todo)
    except llm.LLMError:
        return  # the old direction stays
    stamp = versions.stamp()

    def commit(fresh):
        fresh.add_usage(translate.take_usage())
        for s in fresh.segments:
            if s.id in res and not s.locked and (s.direction or {}).get("by") != "user":
                s.direction = res[s.id] | {"ver": stamp}
    update(p.id, commit)


STAGE_ORDER = ["created", "separated", "transcribed", "diarized", "scripted", "translated", "voiced", "rendered"]


def stage_index(stage):
    return STAGE_ORDER.index(stage) if stage in STAGE_ORDER else 0


def stage_translate(p: Project, job: Job, only=None, fix=False):
    """fix: the lines only need their leftover source-language bits removed (the honorific setting changed):
    each current dubbed line is edited minimally instead of translated again from the original."""
    todo = [s for s in p.segments if not s.locked and s.src and (only is None or s.id in only) and not songs.is_song(s)]
    if only is None:
        todo = [s for s in todo if not s.tgt]
    if not todo:
        return
    if job_is_whole(job) and only is None:
        cloud.ahead("voice")
    rate = calibrated_rate(p)
    job.say(f"正在翻译，共 {len(todo)} 句…", 0.05)
    if fix:
        prev = {s.id: s.tgt for s in todo if s.tgt and left_in(p, s.tgt)}
        res = {s.id: {"tgt": s.tgt, "note": s.note} for s in todo if s.tgt and s.id not in prev}
        job.say(f"正在修改 {len(prev)} 句译文中残留的原文称谓…", 0.1)
        todo_fix = [s for s in todo if s.id in prev]
        res.update(translate.translate_batch(p, todo_fix, rate=rate, fix=prev) if todo_fix else {})
    else:
        try:
            res = translate.translate_batch(p, todo, rate=rate, progress=job.each("正在翻译", 0.05, 0.9, len(todo)))
        except control.Stopped as e:  # the batches already translated are kept; the rest stays untranslated
            if e.partial:
                _commit_translation(p, todo, e.partial, only, partial=True)
            raise
    # lines that kept some of the original ("Kuroi-san", kana) get one more try with the problem pointed out
    left = {s.id: res[s.id]["tgt"] for s in todo if s.id in res and left_in(p, res[s.id]["tgt"])}
    if left:
        job.say(f"{len(left)} 句译文仍含原文称谓或原文文字，正在重新翻译…", 0.92)
        try:
            again = translate.translate_batch(p, [s for s in todo if s.id in left], rate=rate, fix=left)
            res.update({k: v for k, v in again.items() if v.get("tgt") and not left_in(p, v["tgt"])})
        except Exception:  # the first version stays; the line is flagged below
            pass
        except control.Stopped:
            _commit_translation(p, todo, res, only)
            raise
    missing = _commit_translation(p, todo, res, only)
    if missing:
        job.say(f"{missing} 句未获得译文，已标记，可单独重新翻译")


def _commit_translation(p, todo, res, only, partial=False):
    """partial: the run was stopped; only the lines it translated change (no "untranslated" flags, no stage)."""
    ids = {s.id for s in todo if not partial or s.id in res}
    spent = translate.take_usage()
    stamp = versions.stamp()

    def commit(fresh):
        fresh.add_usage(spent)
        missing = 0
        for s in fresh.segments:
            if s.id not in ids or s.locked:
                continue
            if only is None and s.tgt:
                continue  # the user typed a translation while this ran: theirs stays
            r = res.get(s.id)
            if not r or not r["tgt"]:
                missing += 1
                if "untranslated" not in s.flags:
                    s.flags.append("untranslated")
                continue
            s.tgt, s.note, s.tgt_ver = r["tgt"], r["note"], stamp
            s.flags = [f for f in s.flags if f != "untranslated"]
            if r.get("said"):  # the translator worked out a misheard word: the original is corrected too
                proofread.correct(s, r["said"])
        checks.glossary(fresh)
        checks.japanese_left(fresh)
        if only is None and not partial and stage_index(fresh.stage) < stage_index("translated"):
            fresh.stage = "translated"
        return missing
    return update(p.id, commit)


def src_lang(p):
    """The episode's source language; Japanese while it is still to be detected (older episodes)."""
    return p.src_lang if p.src_lang in langs.LANGS else "ja"


def left_in(p, text):
    """What of the original a dubbed line of this episode should not contain (translate.leftover)."""
    return translate.leftover(text, p.honorifics, p.src_lang, p.tgt_lang)


def calibrated_rate(p):
    """Syllables per second (in the dub language's unit, langs.syllables) the TTS actually produced for this
    episode, from takes in the episode's current dub language (falls back to the language's default)."""
    pairs = [(translate.syllables(t.text, p.tgt_lang), t.duration) for s in p.segments for t in s.takes
             if t.duration > 0.6 and (t.lang or "en") == p.tgt_lang]
    if len(pairs) < 5:
        return langs.rate(p.tgt_lang)
    syl, dur = zip(*pairs)
    return float(np.clip(sum(syl) / sum(dur), *langs.rate_range(p.tgt_lang)))


def stage_voice(p: Project, job: Job, only=None, regenerate=False, text=None, mode=None, check=True):
    """Voice the lines. Several lines voiced again outside a full run are listened back to at once (a full run does that
    in its own step, for one line the user is listening)."""
    if check and only is not None and len(only) > 1 and not job_is_whole(job):
        stage_voice(p, job.part("voice", _SubJob(job, 0.0, 0.75)), only=only, regenerate=regenerate, text=text, mode=mode, check=False)
        return listen_back(p.id, job.part("qc", _SubJob(job, 0.75, 0.25)), set(only))
    cfg = settings.load()
    vocals, _ = stems(p)
    if only is None:
        from . import script
        if script.measure(p, vocals):  # projects from before script reading: measure the originals once
            measured = {s.id: s.prosody for s in p.segments}
            update(p.id, lambda fresh: [setattr(s, "prosody", measured[s.id]) for s in fresh.segments if s.id in measured and not s.prosody])
        if not any(s.emotion for s in p.segments):  # projects from before emotion curves
            measure_emotion(p, job, vocals, 0.01)
            p = Project.load(p.id)
    bank = tts.VoiceBank(p, vocals)
    if only is not None:
        todo = [s for s in (p.find(i) for i in only) if s]
    else:
        todo = [s for s in p.segments if s.tgt and not s.locked and (regenerate or not s.takes)
                and s.mode != "original" and (p.char(s.speaker) is None or p.char(s.speaker).dub)]
    from . import spoken
    spoken.prepare(p, [(s, (text or s.tgt).strip()) for s in todo])  # numbers written out in a few calls, not one per line
    if not todo:
        speaker = None
    elif cloud.on(cfg):
        cloud.ensure(lambda m: job.say(m, 0.02))
        job.say("正在启动云端配音模型…", 0.02)
        speaker = tts.engine(cfg["tts"]["model"], p.tgt_lang)
    else:
        job.say("正在加载配音模型…", 0.02)
        speaker = tts.engine(cfg["tts"]["model"], p.tgt_lang)

    def voice(sid):
        """One line, start to finish. Returns a message when it was skipped."""
        # a whole episode takes an hour: the user keeps editing meanwhile. Voice what the line says *now*
        # (text, speaker, mode), and leave lines that were deleted, locked or switched to the original.
        q = Project.load(p.id)
        bank.p = q  # characters added or reassigned meanwhile get their own reference audio
        s = q.find(sid)
        if s is None or (only is None and (s.locked or s.mode == "original" or not s.tgt)):
            return ""
        try:
            tts.generate(q, s, bank, speaker, text=text, mode=mode)
        except ValueError as e:
            return f"已跳过：{e}"

        def commit(fresh, s=s):
            f = fresh.find(s.id)
            if f is None:
                return
            f.takes, f.take_id = s.takes, s.take_id
            if s.prosody and not f.prosody:
                f.prosody = s.prosody
            fit.apply(fresh)
            mark_misread(fresh)
            mark_emotion(fresh)
            mark_voice(fresh)
        update(p.id, commit)
        return ""

    n = max(len(todo), 1)
    if speaker is None or speaker.workers == 1 or len(todo) == 1:
        for i, s in enumerate(todo):
            job.count(i, len(todo))
            job.say(f"正在配音 {i + 1}/{len(todo)}：{s.tgt[:40]}", 0.05 + 0.9 * i / n)
            note = voice(s.id)
            if note:
                job.say(note)
    else:
        if job_is_whole(job) and only is None and any(n == "qc" for n, _ in job.job.steps):  # listened to next
            cloud.ahead("qc")
        _side_by_side(job, [s.id for s in todo], voice, speaker.workers)

    def finish(fresh):
        fit.apply(fresh)
        mark_emotion(fresh)
        mark_voice(fresh)
        if only is None and stage_index(fresh.stage) < stage_index("voiced"):
            fresh.stage = "voiced"
    update(p.id, finish)


def voice_and_mix(p: Project, job: Job, **kw):
    """Voicing asked for on its own. The episode plays from one finished track (dub.m4a): without mixing it again the new
    voices were heard line by line only, and playing the episode went on with the old ones (2026-12-31)."""
    part = job.part("voice", _SubJob(job, 0.0, 0.9)) if not kw.get("only") or len(kw["only"]) < 2 else job
    stage_voice(p, part, **kw)
    remix(p.id, job.part("mix", _SubJob(job, 0.9, 0.1)))


def qc_and_mix(p: Project, job: Job):
    """回听校验 on its own: lines it voiced again belong in the track too."""
    stage_qc(p, job.part("qc", _SubJob(job, 0.0, 0.9)))
    remix(p.id, job.part("mix", _SubJob(job, 0.9, 0.1)))


def remix(pid, job):
    p = Project.load(pid)
    if p.edited_at > p.mixed_at and any(s.takes for s in p.segments):
        stage_mix(p, job)


def _side_by_side(job, ids, voice, workers):
    """Several lines at once, each in its own cloud container. The job's own thread reports, waits and stops; a line that
    fails stops the rest (the same reason would fail them too), and what is finished stays."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    check = functools.partial(control.current(), main=False) if control.current() else None

    def one(sid):
        control.bind(check)
        return voice(sid)
    job.count(0, len(ids))
    job.say(f"正在启动云端配音模型，共 {len(ids)} 句…", 0.05)
    pool = ThreadPoolExecutor(workers, thread_name_prefix="dubduo-voice")
    left = {pool.submit(one, i) for i in ids}
    done = 0
    try:
        while left:
            fin, left = wait(left, timeout=1, return_when=FIRST_COMPLETED)
            for f in fin:
                note = f.result()
                done += 1
                job.count(done, len(ids))
                if note:
                    job.say(note)
            if fin:
                job.say(f"正在云端配音，已完成 {done}/{len(ids)} 句…", 0.05 + 0.9 * done / len(ids))
            else:
                control.check()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def mark_voice(p: Project):
    """Flag takes that do not sound like the character (voiceprint; too short a take can't be judged)."""
    for s in p.segments:
        t = p.take(s)
        off = bool(t) and s.mode != "original" and t.duration >= 0.8 and 0 <= t.similarity < tts.FLOOR
        s.flags = [f for f in s.flags if f != "voice_off"] + (["voice_off"] if off else [])


FLAT = 1.0   # original this worked up (arousal) …
FLAT_GAP = 1.2  # … and the take this much calmer → "情绪不够"


def mark_emotion(p: Project):
    """Flag takes that came out clearly calmer than an emotional original line."""
    from . import script
    bases = script.baselines(p)
    for s in p.segments:
        t = p.take(s)
        a = script.line_arousal(s, bases) if s.prosody else None
        flat = bool(t) and t.arousal is not None and a is not None and a >= FLAT and t.arousal <= a - FLAT_GAP and s.mode != "original"
        s.flags = [f for f in s.flags if f != "emo_flat"] + (["emo_flat"] if flat else [])


def stage_qc(p: Project, job: Job):
    """Listen back to every dubbed line that hasn't been checked yet and flag misreads."""
    if job_is_whole(job):
        cloud.ahead("mix")
    listen_back(p.id, _SubJob(job, 0.0, 0.97))
    measure_takes(Project.load(p.id), job)


RETRY_MISREAD = 2


def listen_back(pid, job, ids=None):
    """Check the takes not listened to yet, and voice the misread ones again (up to RETRY_MISREAD times): drawing the
    same line again usually reads it right. The take closest to its text is the one selected; the others stay as
    versions. Before, a misread line only got a label: on a 40-minute episode 28 of them sat among 580 labelled lines."""
    from . import qc
    n = _listen(Project.load(pid), _SubJob(job, 0.0, 0.6), ids)
    fix = None
    for r in range(RETRY_MISREAD if n else 0):
        p = Project.load(pid)
        bad = {s.id: s.take_id for s in p.segments if "misread" in s.flags and not s.locked and s.mode != "original"
               and s.id in n and p.take(s).text.strip() == s.tgt.strip()}
        if not bad:
            break
        if fix is None and (fix := job.part("fix")):
            job = fix
        at = r / RETRY_MISREAD if fix else 0.6 + 0.4 * r / RETRY_MISREAD
        job.say(f"有 {len(bad)} 句读音与台词不符，正在重新配音…", at)
        stage_voice(p, _SubJob(job, at, 0.15), only=list(bad), check=False)
        _listen(Project.load(pid), _SubJob(job, at + 0.15, 0.05), set(bad))

        def best(fresh):
            for s in fresh.segments:
                old, new = next((t for t in s.takes if t.id == bad.get(s.id)), None), fresh.take(s)
                if old and new and new is not old and new.wer >= old.wer:
                    s.take_id = old.id
            fit.apply(fresh)
            mark_misread(fresh)
            mark_emotion(fresh)
            mark_voice(fresh)
        update(pid, best)


def _listen(p: Project, job, ids=None):
    """Returns the ids of the lines listened to."""
    from . import qc
    todo = [s for s in p.segments if p.take(s) and p.take(s).wer < 0 and s.mode != "original" and (ids is None or s.id in ids)]
    if todo:
        job.say(f"正在回听校验，共 {len(todo)} 句…", 0.05)
        stopped = None
        try:
            res = qc.listen(p, todo, progress=job.each("正在回听校验", 0.05, 0.95, len(todo)))
        except control.Stopped as e:
            res, stopped = e.partial or {}, e
        models.release()

        def commit(fresh):
            for s in fresh.segments:
                if s.id in res:
                    tid, heard, w = res[s.id]
                    t = next((t for t in s.takes if t.id == tid), None)
                    if t:
                        t.heard, t.wer = heard, w
            mark_misread(fresh)
        update(p.id, commit)
        if stopped:
            raise stopped
    return {s.id for s in todo}


def measure_takes(p: Project, job=None):
    """Takes made before delivery checking existed: measure them so old episodes get the same
    "情绪不够" check (cheap, CPU)."""
    from . import prosody, script
    todo = [s for s in p.segments if p.take(s) and not p.take(s).prosody and s.mode != "original"]
    if not todo:
        return
    if job:
        job.say(f"正在校验 {len(todo)} 句配音的情绪…", 0.98)
    vocals, _ = stems(p)
    script.measure(p, vocals)
    got = prosody.features_all([media.read_mono(p.dir / p.take(s).file) for s in todo])
    feats = {s.id: (p.take(s).id, f) for s, f in zip(todo, got)}
    prosody_of = {s.id: s.prosody for s in p.segments}

    def commit(fresh):
        for s in fresh.segments:
            if not s.prosody and prosody_of.get(s.id):
                s.prosody = prosody_of[s.id]
            if s.id in feats:
                t = next((t for t in s.takes if t.id == feats[s.id][0]), None)
                if t and feats[s.id][1]:
                    t.prosody = feats[s.id][1]
        # arousal needs every take of the character measured first (their baseline)
        tb = {}
        for s in fresh.segments:
            t = fresh.take(s)
            if t and t.prosody:
                tb.setdefault(s.speaker, []).append(t.prosody)
        tb = {c: prosody.baseline(v) for c, v in tb.items()}
        for s in fresh.segments:
            t = fresh.take(s)
            if s.id in feats and t and t.prosody and tb.get(s.speaker):
                t.arousal = prosody.arousal(prosody.relative(t.prosody, tb[s.speaker]))
        mark_emotion(fresh)
    update(p.id, commit)


def mark_misread(p: Project):
    from . import qc
    for s in p.segments:
        t = p.take(s)
        bad = bool(t) and t.wer > qc.MISREAD_WER and s.mode != "original"
        s.flags = [f for f in s.flags if f != "misread"] + (["misread"] if bad else [])


def stage_mix(p: Project, job: Job, keep_wav=False):
    """The dub track for the editor (dub.m4a). The full-quality WAV it is made from is only kept for an
    export that follows right away (stage_render); it is 250 MB per episode and rebuilt in seconds."""
    vocals, bgm = stems(p)
    job.say("正在合成配音音轨…", 0.2)
    mix.render(p, vocals, bgm, p.dir / "dub.wav")
    media.to_m4a(p.dir / "dub.wav", p.dir / "dub.m4a")
    if not keep_wav:
        (p.dir / "dub.wav").unlink(missing_ok=True)
    update(p.id, lambda fresh: setattr(fresh, "mixed_at", time.time()))


def stage_render(p: Project, job: Job, kind="mkv"):
    """kind: "mkv", "mp4", or both ("all", or a list). The videos go to the export folder (exports.py);
    the dub track and subtitle files they are made from are temporary."""
    kinds = [k for k in exports.KINDS if kind == "all" or k == kind or (isinstance(kind, list) and k in kind)] or ["mkv"]
    if not Path(p.source).exists():
        if not p.source_url:
            raise RuntimeError(f"找不到原视频：{p.source}。导出需要原视频，请将其放回原处。")
        download.ensure(p, say=lambda m, x=None: job.say(m, None if x is None else 0.15 * x))
    stage_mix(p, job, keep_wav=True)
    tmp = p.dir / "render.part"
    try:
        _render(p, job, kinds, tmp)
    finally:
        (p.dir / "dub.wav").unlink(missing_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)
    # a video downloaded from a link was only a working file: the export holds its picture and original track
    freed = download.release(Project.load(p.id), busy=lambda pid: any(j.pid == pid and j.status in LIVE for j in _jobs.values()))
    if freed:
        job.say(f"{job.message}；已删除下载的原视频（{freed / 2 ** 30:.1f} GB），需要时会从原链接重新下载")


def _render(p: Project, job: Job, kinds, tmp):
    p = Project.load(p.id)
    sig, at = exports.signature(p), time.time()
    tmp.mkdir(exist_ok=True)
    en = subtitles.export(p, tmp / "dub.ass", "tgt")
    ja = subtitles.export(p, tmp / "original.ass", "src")
    both = subtitles.export(p, tmp / "bilingual.ass", "both")
    src, tgt = src_lang(p), p.tgt_lang
    sn, tn = langs.name(src).split(" ")[0], langs.name(tgt).split(" ")[0]
    exports.folder(p).mkdir(parents=True, exist_ok=True)
    made = []
    length = max((p.duration or p.clip_dur) / 60, 0.01)
    for i, kind in enumerate(kinds):
        dst = exports.target(p, kind)

        def encoded(f, i=i):
            job.count(round((i + f) * length, 2), round(len(kinds) * length, 2), "分钟")
        if kind == "mkv":
            job.say("正在封装 MKV…", 0.5)
            media.mux_final(p.source, p.clip_start, p.clip_dur, p.dir / "dub.wav", _inputs(p).get("audio_stream", 0),
                            [(en, langs.iso3(tgt), tn), (ja, langs.iso3(src), sn), (both, langs.iso3(tgt), f"{tn} + {sn}")], dst,
                            langs=(tgt, src), progress=encoded)
        else:
            job.say("正在压制双语字幕 MP4…", 0.5 + 0.4 * i / len(kinds))
            media.mux_final(p.source, p.clip_start, p.clip_dur, p.dir / "dub.wav", None, [], dst, burn=both, progress=encoded)
        made.append((kind, dst))

    def done(fresh):
        fresh.stage = "rendered"
        for kind, dst in made:
            exports.record(fresh, kind, dst, sig, at)
    update(p.id, done)
    where = "、".join(str(d) for _, d in made)
    job.say(f"已导出：{where}")
    if p.series_id:
        job.say("正在将角色声音存入声音库…", 0.95)
        n = sync_library(Project.load(p.id), job)
        job.say(f"已导出：{where}；{n} 个角色已存入声音库")


def sync_library(p: Project, job=None):
    """Store every named character of this episode in its project's voice library. Returns how many."""
    vocals, _ = stems(p)
    done = {}
    for c in p.characters:
        if is_placeholder(c.name) or c.name_source == "song" or not any(s.speaker == c.id for s in p.segments):
            continue
        try:
            item = voicelib.save_character(p, c, vocals)
            done[c.id] = item["id"]
        except ValueError as e:
            if job:
                job.say(f"已跳过：{e}")

    def fn(fresh):
        for cid, vid in done.items():
            if fresh.char(cid):
                fresh.char(cid).library_id = vid
    update(p.id, fn)
    if p.series_id:
        series_mod.add_to_cast(p.series_id, [c.name for c in p.characters if c.id in done])
    return len(done)


AUTO_STEPS = [("prepare", stage_prepare), ("transcribe", stage_transcribe), ("diarize", stage_diarize), ("script", stage_script),
              ("translate", stage_translate), ("voice", stage_voice), ("qc", stage_qc), ("mix", stage_mix)]


def auto_plan(p: Project):
    """The steps a full run still has to do, with their expected seconds on this machine."""
    minutes = (p.duration or p.clip_dur) / 60
    gaps = missing(p)
    # a step already passed still runs when it left lines undone (stopped mid-way, lines added later); it
    # then only fills those in, so its time is its share of the lines
    out = []
    for i, (name, fn) in enumerate(AUTO_STEPS):
        if name in ("qc", "mix") or stage_index(p.stage) <= i or gaps.get(name):
            share = 1.0 if stage_index(p.stage) <= i else gaps[name] / max(gaps["lines"], 1)
            n, e = round(gaps["lines"] * share), eta.expect(name, minutes, share)
            out.append((name, fn, eta.lines(name, n, e)[1] if name in ("voice", "qc") and n else e))
            if name == "qc":  # done by stage_qc itself, for the lines it finds misread
                out.append(("fix", None, eta.lines("fix", n or minutes * 11)[1]))
    return out


def missing(p: Project):
    """Lines a finished step left undone (by the same rules stage_translate / stage_voice pick their work):
    {"lines": spoken lines, "translate": n, "voice": n}."""
    lines = [s for s in p.segments if s.src and not songs.is_song(s)]
    return {"lines": len(lines),
            "translate": sum(1 for s in lines if not s.tgt and not s.locked),
            "voice": sum(1 for s in lines if s.tgt and not s.locked and not s.takes and s.mode != "original"
                         and (p.char(s.speaker) is None or p.char(s.speaker).dub))}


# flags that describe a line rather than a problem with it (the same list as INFO_FLAGS in web/api.js)
INFO_FLAGS = {"short", "song", "not_song", "split", "recovered", "over_song", "lyrics_cut", "asr_screen"}
_cards = {}  # pid -> (key, card); kept on disk too (CARDS), so the first home page after a start needs no episode re-read
_cards_disk = None
_cards_lock = threading.Lock()


def _cards_file():
    return paths.CACHE / "cards.json"


def _card_key(f):
    """A card is valid for one state of project.json, and for the code that made it (this file)."""
    st = f.stat()
    return f"{f}|{st.st_mtime_ns}|{st.st_size}|{Path(__file__).stat().st_mtime_ns}|{Path(refresh.__file__).stat().st_mtime_ns}|{settings.load()['tts']['model']}"


def _remembered(pid, key):
    global _cards_disk
    with _cards_lock:
        if _cards_disk is None:
            try:
                _cards_disk = json.loads(_cards_file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _cards_disk = {}
        hit = _cards_disk.get(pid)
    return hit["card"] if hit and hit.get("key") == key else None


def _remember(pid, key, card):
    global _cards_disk
    with _cards_lock:
        if _cards_disk is None:
            _cards_disk = {}
        _cards_disk[pid] = {"key": key, "card": card}
        try:
            media.write_atomic(_cards_file(), json.dumps(_cards_disk, ensure_ascii=False).encode("utf-8"))
        except OSError:
            pass


def card(pid):
    """What the home page shows about an episode: when it was added and last changed, which steps are
    done, what stopped it, what needs a look, whether the export is current, the space it takes."""
    f = (layout.find(pid) or Path(pid)) / "project.json"
    key = _card_key(f)
    # an exported video the user deleted or moved changes the card without touching project.json
    if pid in _cards and _cards[pid][0] == key and all(Path(e["path"]).is_file() for e in _cards[pid][1]["exports"]):
        return _cards[pid][1]
    old = _remembered(pid, key)
    if old is not None and all(Path(e["path"]).is_file() for e in old["exports"]):
        _cards[pid] = (key, old)
        return old
    p = Project.load(pid)
    gaps = missing(p)
    i = stage_index(p.stage)
    voiced = [s for s in p.segments if p.take(s) and s.mode != "original"]
    done = exports.status(p)
    directed = any(s.direction for s in p.segments)
    steps = [
        ("prepare", "分离人声", i >= 1, 0),
        ("transcribe", "语音识别", i >= 2, 0),
        ("diarize", "区分角色", i >= 3, 0),
        # episodes translated before script reading existed went straight past it (and a full run won't redo it)
        ("script", "剧本分析", i >= 4 and (directed or i >= 5), 0),
        ("translate", "翻译", i >= 5 and not gaps["translate"], gaps["translate"] if i >= 5 else 0),
        ("voice", "配音", i >= 6 and not gaps["voice"], gaps["voice"] if i >= 6 else 0),
        ("qc", "回听校验", bool(voiced) and all(p.take(s).wer >= 0 for s in voiced), 0),
        ("mix", "合成音轨", p.mixed_at > 0 and p.mixed_at >= p.edited_at, 0),
    ]
    size = storage._size(p.dir)
    out = {
        # when its content last changed; the file is also rewritten when DubDuo converts or moves it, which made episodes
        # of different months "updated" at the same minute
        "created": p.created, "updated": max([p.created, p.edited_at, p.mixed_at] + [r.get("at", 0) for r in p.runs] + [e["at"] for e in done]),
        "steps": [{"key": k, "label": l, "done": d, "left": n, "skipped": k == "script" and d and not directed} for k, l, d, n in steps],
        "complete": all(d for _, _, d, _ in steps),
        "outdated": refresh.summary(p),
        "issues": sum(1 for s in p.segments if any(x not in INFO_FLAGS for x in s.flags)),
        "dubbed": gaps["lines"], "voiced": len(voiced),
        "exported_at": done[0]["at"] if done else 0.0, "exports": done,
        "export_stale": bool(done) and not any(e["current"] for e in done),
        # a downloaded video deleted after export is fetched again when needed: not a problem to show
        "source_missing": not Path(p.source).exists() and not p.source_url,
        "source_url": p.source_url,
        "running": p.running, "failed": p.failed, "size": size, "dir": str(p.dir),
    }
    _cards[pid] = (key, out)
    _remember(pid, key, out)
    return out


def stage_all(p: Project, job: Job):
    """Every remaining step. Each step gets a share of the progress bar equal to its share of the
    expected time, so the bar moves at an even pace and the remaining-time estimate holds."""
    plan = auto_plan(p)
    job.plan([(name, e) for name, _, e in plan])
    minutes = (p.duration or p.clip_dur) / 60
    for name, fn, _ in plan:
        if fn is None:  # part of the step before it
            continue
        t0 = time.time()
        fn(Project.load(p.id), job.part(name))
        eta.learn(name, time.time() - t0, minutes)


class _SubJob:
    """Maps a stage's 0..1 progress into a slice of the parent job."""

    def __init__(self, job, base, span):
        self.job, self.base, self.span = job, base, span

    def say(self, msg, progress=None):
        self.job.say(msg, None if progress is None else self.base + self.span * progress)

    def count(self, done, total, unit="句"):
        self.job.count(done, total, unit)

    each = Job.each

    def part(self, name, otherwise=None):
        return self.job.part(name, otherwise)


class _Step(_SubJob):
    """One planned step of a job: also tells the clock how far the step itself is."""

    def say(self, msg, progress=None):
        root = self.job
        if progress is not None and root.steps[root.step][0] != "fix":  # its rounds are no measure: often the first is the last
            root.clock.fraction(progress)
        super().say(msg, progress)
