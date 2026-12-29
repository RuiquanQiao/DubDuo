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

# rented cards: six calls at once on at most four cards for 100 s, then 60 s pause (they stay up), then one call for 10 s,
# then 500 s nothing (they went after 120), then one call for 10 s and the 120 s it stays ready
m = usage.Meter("voice")
for _ in range(6):
    m.begin("qwen", "L4", 4, 120, now=0)
for _ in range(6):
    m.end("qwen", "L4", 120, now=100)
m.begin("qwen", "L4", 4, 120, now=160)
m.end("qwen", "L4", 120, now=170)
m.begin("qwen", "L4", 4, 120, now=670)
m.end("qwen", "L4", 120, now=680)
m.begin("separate", "L4", 1, 120, now=0)
m.end("separate", "L4", 120, now=30)
got, other = m.record("done")["cloud"]
ok(other["step"] == "prepare" and other["seconds"] == 150, f"separation runs on a machine of its own: {other}")
want = 4 * (100 + 60 + 10 + 120) + 10 + 120
ok(got["seconds"] == want and got["usd"] == round(want / 3600 * 0.80, 4), f"card seconds {got}, expected {want}")

print("; ".join(bad) if bad else "ok")
sys.exit(1 if bad else 0)
