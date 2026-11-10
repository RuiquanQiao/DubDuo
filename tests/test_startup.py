"""Start-up (2026-11-10): no console program runs while DubDuo starts (its window flashed black on every start),
torch is not loaded before it is needed (the window waited 2-5 s for it), a start does not rewrite any episode,
the home page arrives with its cards inside the page, and the cards are remembered across starts.
No models, no network. Run: python tests/test_startup.py"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_cache = ROOT / ".cache"
_cache.mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-startup-", dir=_cache))  # a throw-away DubDuo home, never the real one
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ["DUBDUO_HOME"] = str(home)
os.environ["DUBDUO_DATA"] = str(home / "data")
sys.path.insert(0, str(ROOT))

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


from dubduo import winproc  # noqa: E402

# ---- package-manager shims: the real program is found, so its console window can be hidden
real = home / "lib" / "ffmpeg" / "tools" / "bin" / "ffmpeg.exe"
real.parent.mkdir(parents=True)
real.write_bytes(b"MZ real ffmpeg")
shim = home / "bin" / "ffmpeg.exe"
shim.parent.mkdir()
shim.write_bytes(b"MZ\0\0shim" + "..\\\\lib\\ffmpeg\\tools\\bin\\ffmpeg.exe".encode("utf-16-le") + b"\0\0more")  # as Chocolatey writes it
check(Path(winproc.real_exe(shim)) == real.resolve(), f"a Chocolatey shim leads to the real ffmpeg (got {winproc.real_exe(shim)})")
scoop = home / "scoop" / "ffprobe.exe"
scoop.parent.mkdir()
scoop.write_bytes(b"MZ scoop shim")
scoop.with_suffix(".shim").write_text(f'path = "{real}"\n', encoding="utf-8")
check(Path(winproc.real_exe(scoop)) == real.resolve(), "a Scoop shim leads to the program its .shim file names")
check(winproc.real_exe(real) == str(real), "a real program is left as it is")
gone = home / "bin2" / "ffmpeg.exe"
gone.parent.mkdir()
gone.write_bytes(b"MZ" + "..\\missing\\ffmpeg.exe".encode("utf-16-le"))
check(winproc.real_exe(gone) == str(gone), "a shim whose program is missing is left as it is")

# ---- an episode on disk, then a start of the server in a fresh process (as the exe does)
from dubduo.project import Project, Segment  # noqa: E402

p = Project(id="ep1", name="first", source=str(home / "ep.mkv"), stage="voiced")
p.segments = [Segment(id=f"s{i}", start=i, end=i + 1, src="なにか", tgt=f"line {i}") for i in range(3)]
p.save()
pj = p.dir / "project.json"
old = time.time() - 3600
os.utime(pj, (old, old))
before = pj.stat().st_mtime_ns

probe = r"""
import json, sys
spawned = []
sys.addaudithook(lambda ev, a: spawned.append(str(a[1])[:80]) if ev in ("subprocess.Popen", "os.system") else None)
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
from dubduo.server import app
torch_at_import = "torch" in sys.modules
with TestClient(app) as c:
    page = c.get("/").text
    system = c.get("/api/system").json()
print(json.dumps({"spawned": spawned, "torch": torch_at_import, "torch_after": "torch" in sys.modules, "page": page,
                  "system_gpu": "cuda" in system["gpu"]}))
"""
env = {**os.environ, "DUBDUO_BUILD": "test"}
r = subprocess.run([sys.executable, "-c", probe, str(ROOT)], capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
try:
    out = json.loads(r.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    print(r.stdout[-2000:], r.stderr[-3000:])
    out = None
check(out is not None, "the server starts and answers in a fresh process")
if out:
    # git (the build stamp of a source checkout) is not a console window in the exe, which ships _build.txt
    others = [s for s in out["spawned"] if "git" not in s]
    check(not others, f"no program is started while the server starts and serves the home page (started: {others})")
    check(not out["torch"], "importing the server does not load torch")
    check(not out["torch_after"], "the home page and /api/system do not load torch")
    check(out["system_gpu"], "/api/system still says whether there is a graphics card")
    page = out["page"]
    i = page.find("window.__boot = ")
    boot = None
    if i >= 0:
        try:
            boot = json.loads(page[i + len("window.__boot = "):page.index(";</script>", i)])
        except ValueError:
            boot = None
    check(boot is not None, "the page carries the home page's data (window.__boot)")
    if boot:
        check([x["id"] for x in boot.get("projects", [])] == ["ep1"] and "steps" in boot["projects"][0], "the page carries the episode cards, steps included")
        check(any(e["id"] == "ep1" for s in boot.get("series", []) for e in s["episodes"]), "the page carries the projects with their episodes")
        check("version" in boot and "free" in boot.get("disk", {}), "the page carries the version and the space left")
        check("cuda" in boot.get("system", {}).get("gpu", {}), "the page carries the graphics card and first-run check (they appeared later and pushed the cards down)")
from dubduo import layout  # noqa: E402
layout.forget()
pj = layout.find("ep1") / "project.json"  # the first start files a loose episode under a project of its own
r0 = subprocess.run([sys.executable, "-c", probe, str(ROOT)], capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
before = pj.stat().st_mtime_ns
r0 = subprocess.run([sys.executable, "-c", probe, str(ROOT)], capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
check(pj.stat().st_mtime_ns == before, "starting DubDuo does not rewrite an episode's project.json (it said 'updated just now' after every start)")

# ---- cards remembered across starts: a new process does not read the episode again
r2 = subprocess.run([sys.executable, "-c", r"""
import sys
sys.path.insert(0, sys.argv[1])
from dubduo import pipeline, project
loads = []
real = project.Project.load
project.Project.load = classmethod(lambda cls, pid: (loads.append(pid), real.__func__(cls, pid))[1])
pipeline.Project = project.Project
c = pipeline.card("ep1")
print(len(loads), c["steps"][0]["key"])
""", str(ROOT)], capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
got = (r2.stdout.strip().splitlines() or ["?"])[-1]
check(got.split()[0] == "0", f"a card made in an earlier start is used without reading the episode again (episode reads: {got.split()[0]})")
time.sleep(0.02)
from dubduo.project import update  # noqa: E402
from dubduo import pipeline  # noqa: E402
update("ep1", lambda q: q.segments.append(Segment(id="s9", start=9, end=10, src="x", tgt="y")))
pipeline._cards.clear()
pipeline._cards_disk = None
check(pipeline.card("ep1")["voiced"] == 0 and "ep1" in json.loads((pipeline._cards_file()).read_text(encoding="utf-8")),
      "a changed episode gets a new card")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
