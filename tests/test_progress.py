"""What a job reports about its own progress (pipeline.Job, media.py). Run: python tests/test_progress.py

Real encoding with ffmpeg: the share done comes from ffmpeg itself, a broken file is still an error, stopping leaves nothing
half-written. And a job of three steps: each one begins once, counts its lines and remembers its time."""
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
from dubduo import control, media, pipeline  # noqa: E402

bad = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        bad.append(what)


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    src = d / "s.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=1280x720:d=60", "-pix_fmt", "yuv420p", str(src)], check=True)
    got = []
    media.make_proxy(src, d / "p.mp4", 0, 60, progress=got.append)
    check((d / "p.mp4").stat().st_size > 0 and got and got == sorted(got) and got[-1] > 0.9, f"encoding reports how far it is ({len(got)} reports)")
    try:
        media.make_proxy(d / "none.mp4", d / "q.mp4", 0, 60, progress=got.append)
        check(False, "a missing video is an error")
    except RuntimeError as e:
        check("none.mp4" in str(e), "a missing video is still an error, with ffmpeg's reason")
    result = []

    def stopped():
        def stop(pause=True):
            raise control.Stopped()
        control.bind(stop)
        try:
            media.make_proxy(src, d / "r.mp4", 0, 60, progress=lambda f: None)
        except control.Stopped:
            result.append(1)
    t = threading.Thread(target=stopped)
    t.start()
    t.join(30)
    check(result == [1] and not list(d.glob("r*")), "stopped while encoding: nothing half-written stays")


def revoice(job):
    v = job.part("voice")
    v.count(0, 30)
    v.say("正在启动云端配音模型…", 0.05)
    time.sleep(0.7)
    for i in range(30):
        v.count(i + 1, 30)
        v.say("…", 0.05 + 0.9 * (i + 1) / 30)
        time.sleep(0.04)
    p = job.part("qc").each("正在回听校验", 0.05, 0.95, 30)
    p(0.5)
    time.sleep(0.5)
    p(1.0)
    job.part("fix").say("…", 0.0)
    time.sleep(0.4)


job, seen = pipeline.submit("none", "voice", revoice, plan=[("voice", 30), ("qc", 5), ("fix", 3)]), []
while not job.finished:
    o = job.to_json()
    if o["status"] == "running":
        seen.append((o["step"], o["work"]["done"], o["work"]["total"], o["share"]))
    time.sleep(0.1)
check(job.status == "done", f"the job ends ({job.error})")
check([s for s, *_ in seen] == sorted(s for s, *_ in seen) and {s for s, *_ in seen} == {0, 1, 2}, "its three steps follow each other")
check(any(0 < d < 30 for s, d, n, _ in seen if s == 0) and any((d, n) == (15, 30) for s, d, n, _ in seen if s == 1), "the lines finished are counted in each")
check(all(b[3] >= a[3] for a, b in zip(seen, seen[1:])), "the bar never goes back")
check(set(job.used) >= {0, 1} and 1.5 < job.used[0] < 6, "each step keeps the time it took")

print(f"\n{len(bad)} failed" if bad else "\nall passed")
sys.exit(bool(bad))
