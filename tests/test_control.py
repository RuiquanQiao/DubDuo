"""Pausing and stopping a job (control.py, pipeline.Job): a paused job waits and its clock stands still, a
stopped one ends as "stopped" (not a failure), a translation stopped half-way keeps the batches it finished,
and a request to the language model in flight does not hold up a stop. Run: python tests/test_control.py"""
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
import httpx  # noqa: E402

from dubduo import control, llm, pipeline, translate  # noqa: E402
from dubduo.project import Project, Segment  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def wait_for(cond, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


# ---- pause, resume, stop on a job that reports progress
steps = []


def work(job):
    for i in range(200):
        steps.append(i)
        job.say(f"第 {i} 步", i / 200)
        time.sleep(0.02)


job = pipeline.submit("no-such-episode", "test", work)
check(wait_for(lambda: job.status == "running" and len(steps) > 3), "the job starts")
check(job.ask("pause"), "pause accepted")
check(wait_for(lambda: job.status == "paused"), "the job pauses at its next progress report")
n = len(steps)
el = job.to_json()["elapsed"]
time.sleep(1.2)
check(len(steps) == n, f"nothing runs while paused ({n} → {len(steps)})")
check(job.to_json()["elapsed"] == el, "the elapsed time stands still while paused")
check(job.ask("run") and wait_for(lambda: len(steps) > n + 2), "resume: the job goes on")
check(job.to_json()["elapsed"] < el + 1.2, "the paused time is not counted as working time")
check(job.ask("stop") and wait_for(lambda: job.finished), "stop: the job ends")
check(job.status == "stopped" and not job.error, f"a stopped job is 'stopped', not a failure ({job.status}, {job.error!r})")
check(len(steps) < 200, "it stopped before the end")

# ---- a paused job can be stopped without resuming it first
steps.clear()
job = pipeline.submit("no-such-episode", "test", work)
wait_for(lambda: len(steps) > 3)
job.ask("pause")
wait_for(lambda: job.status == "paused")
job.ask("stop")
check(wait_for(lambda: job.finished) and job.status == "stopped", "a paused job can be stopped")

# ---- a queued job is cancelled before it starts and cannot be paused
gate = threading.Event()
first = pipeline.submit("no-such-episode", "test", lambda j: gate.wait(10))
second_ran = []
second = pipeline.submit("no-such-episode", "test", lambda j: second_ran.append(1))
wait_for(lambda: first.status == "running")
check(not second.ask("pause"), "a queued job cannot be paused")
check(second.ask("stop"), "a queued job can be cancelled")
gate.set()
check(wait_for(lambda: second.finished) and second.status == "stopped" and not second_ran, "a cancelled job never runs")

# ---- a request in flight does not hold up a stop
slow = threading.Event()


def slow_post(url, **kw):
    slow.wait(20)
    return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})


httpx.post = slow_post
CFG = {"base_url": "http://llm.invalid/v1", "model": "m", "api_key": ""}
job = pipeline.submit("no-such-episode", "test", lambda j: llm.chat([{"role": "user", "content": "x"}], cfg=CFG))
wait_for(lambda: job.status == "running")
time.sleep(0.3)
t0 = time.time()
job.ask("stop")
check(wait_for(lambda: job.finished, 3) and job.status == "stopped", f"a stop does not wait for the language model ({time.time() - t0:.1f} s)")
slow.set()

# ---- a translation stopped half-way keeps the batches it finished
tmp = Path(tempfile.mkdtemp(prefix="dubduo-control-", dir=Path(__file__).resolve().parent.parent / ".cache"))
try:
    from dubduo import layout
    layout.find = lambda pid: tmp / pid if (tmp / pid).exists() else None
    layout.episode_dir = lambda pid, sid="": tmp / pid
    p = Project(id="ep", name="ep", source="", src_lang="ja", tgt_lang="en")
    p.segments = [Segment(id=f"s{i}", start=i * 2.0, end=i * 2.0 + 1.5, src=f"台詞{i}") for i in range(60)]
    p.save()
    calls = []

    def answer(url, json=None, **kw):
        import json as js
        lines = js.loads(json["messages"][-1]["content"])["lines"]
        calls.append(len(lines))
        if len(calls) == 2:
            time.sleep(0.5)  # the user presses 终止 during the second batch
        out = {"lines": [{"id": r["id"], "tgt": "Line " + r["id"]} for r in lines]}
        return httpx.Response(200, json={"choices": [{"message": {"content": js.dumps(out)}}]})
    httpx.post = answer
    from dubduo import settings
    real = settings.load

    def cfg():
        c = real()
        c["llm"] = CFG
        return c
    settings.load = cfg
    job = pipeline.submit("ep", "translate", lambda j: pipeline.stage_translate(Project.load("ep"), j))
    wait_for(lambda: len(calls) >= 2)
    job.ask("stop")
    wait_for(lambda: job.finished)
    q = Project.load("ep")
    done = [s for s in q.segments if s.tgt]
    check(job.status == "stopped", f"translation stopped ({job.status} {job.error})")
    check(len(done) == 25, f"the finished batch is kept: {len(done)} of 60 lines translated (expected 25)")
    check(not any("untranslated" in s.flags for s in q.segments), "lines not reached are not flagged as failed")
    check(q.stage != "translated", "the episode is not marked as translated")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ---- outside a job, checkpoints do nothing
control.check()
control.sleep(0.01)
check(True, "checkpoints outside a job are harmless")

print("all ok" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
