"""What a task used (dubduo/usage.py), run by scripts/check.py: tokens and rented seconds land on the right task."""
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home import HOME  # noqa: E402
(Path(HOME) / "workspace").mkdir()
(Path(HOME) / "workspace" / "settings.json").write_text(json.dumps({"data_dir": HOME + "/data", "llm": {"base_url": "http://x", "model": "m1", "api_key": ""}}), encoding="utf-8")
from dubduo import llm, pipeline, usage  # noqa: E402
from dubduo.project import Project  # noqa: E402

bad = []


def ok(cond, what):
    if not cond:
        bad.append(what)


class Reply:
    status_code, text = 200, ""

    def json(self):
        return {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 100, "completion_tokens": 7}}


llm._post = lambda *a, **k: Reply()
ask = lambda: llm.chat([{"role": "user", "content": "x"}])

p = Project(id="p1", name="第 1 集", source="x.mkv", clip_dur=600)
p.usage = {"prompt_tokens": 5000, "completion_tokens": 50, "calls": 3}
p.save()

# a job: its own thread and a helper thread, two steps; meanwhile a request on another thread has a record of its own
ready, go = threading.Event(), threading.Event()


def work(job):
    job.step = 0
    ask()
    ready.set()
    go.wait(5)
    job.step = 1
    t = threading.Thread(target=ask)
    t.start()
    t.join()


job = pipeline.submit("p1", "auto", work, plan=[("script", 1), ("translate", 1)])
ready.wait(10)
m = usage.begin("retranslate", "p1")
ask()
usage.finish(m, "done")
go.set()


def finished(j):
    for _ in range(200):
        if j.finished:
            return
        threading.Event().wait(0.05)


finished(job)
stop = pipeline.submit("p1", "voice", lambda j: (ask(), 1 / 0))
finished(stop)
idle = pipeline.submit("p1", "mix", lambda j: None)
finished(idle)

rows = usage.rows()
ok([r["kind"] for r in rows] == ["earlier", "retranslate", "auto", "voice"], f"tasks recorded: {[r['kind'] for r in rows]}")
if not bad:
    old, one, auto, failed = rows
    ok(old["llm"][0]["prompt"] == 5000, "the tokens counted before are lost")
    ok([(u["step"], u["prompt"], u["calls"]) for u in auto["llm"]] == [("script", 100, 1), ("translate", 100, 1)], f"steps of the job: {auto['llm']}")
    ok(one["llm"][0]["prompt"] == 100 and one["llm"][0]["model"] == "m1", "the request beside the job")
    ok(failed["status"] == "error" and failed["llm"][0]["completion"] == 7, "a failed task was paid for too")
    ok(auto["name"] == "第 1 集" and auto["minutes"] == 10, "name and length")
ok("第 1 集" in usage.csv() and usage.csv().count("\n") == 6, f"csv: {usage.csv()}")

# rented machines report when they started and when each call ended; they stay up, and paid, for 120 s after the last one
m = usage.Meter("voice")
m.ran("qwen", "L4", 120, "a", 1000, 1060)
m.ran("qwen", "L4", 120, "b", 1010, 1100)
m.ran("qwen", "L4", 120, "a", 1000, 1090)   # the same machine, a later line
m.ran("qwen", "L4", 120, "a", 1000, 1080)   # answers may arrive out of order
m.ran("separate", "L4", 120, "c", 1000, 1030)
got, other = m.record("done")["cloud"]
want = (1090 + 120 - 1000) + (1100 + 120 - 1010)
ok(got["seconds"] == want and got["usd"] == round(want / 3600 * usage.PRICE["L4"], 4), f"machine seconds {got}, expected {want}")
ok(other["step"] == "prepare" and other["seconds"] == 150, f"separation runs on a machine of its own: {other}")
n = usage.Meter("voice")
n.ran("qwen", "L4", 120, "a", 1000, 1200)   # the next task on a machine that is still up: only what is new
ok(n.record("done")["cloud"][0]["seconds"] == 110, f"charged twice: {n.record('done')['cloud']}")

print("; ".join(bad) if bad else "ok")
sys.exit(1 if bad else 0)
