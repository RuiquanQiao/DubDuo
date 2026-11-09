"""Home-page speed and appearance (2026-11-10): episode summaries are remembered but follow every change on disk;
the page arrives with the chosen theme and text size on <html>; bad values fall back. No models, no network.
Run: python tests/test_appearance.py"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

_cache = Path(__file__).resolve().parent.parent / ".cache"
_cache.mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-appearance-", dir=_cache))  # a throw-away DubDuo home, never the real one
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ["DUBDUO_HOME"] = str(home)
os.environ["DUBDUO_DATA"] = str(home / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dubduo import project, settings, themes  # noqa: E402
from dubduo.project import Project, Segment, list_projects, update  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


# ---- summaries: remembered, but never stale
p = Project(id="ep1", name="first", source=str(home / "ep.mkv"), stage="voiced")
p.segments = [Segment(id=f"s{i}", start=i, end=i + 1, src="なにか", tgt=f"line {i}") for i in range(3)]
p.save()
check([x["lines"] for x in list_projects()] == [3], "a new episode is listed with its 3 lines")

calls = []
real = json.loads
project.json.loads = lambda s, *a, **k: (calls.append(1), real(s, *a, **k))[1]
for _ in range(5):
    list_projects()
project.json.loads = real
check(len(calls) == 0, f"an unchanged project.json is not parsed again (parsed {len(calls)} times in 5 listings)")

time.sleep(0.02)
update("ep1", lambda q: (q.segments.append(Segment(id="s9", start=9, end=10, src="x", tgt="y")), setattr(q, "name", "renamed")))
got = list_projects()[0]
check(got["lines"] == 4 and got["name"] == "renamed", f"an edited episode shows its new name and 4 lines (got {got['name']!r}, {got['lines']})")

# a file rewritten with the same size and the same time stamp is the only case not seen; one edited outside DubDuo is
f = p.dir / "project.json"
d = json.loads(f.read_text(encoding="utf-8"))
d["name"] = "edited by hand, longer name"
f.write_text(json.dumps(d), encoding="utf-8")
check(list_projects()[0]["name"] == "edited by hand, longer name", "a project.json changed outside DubDuo is read again")

a = list_projects()[0]
a["job"] = "x"
a["voice_versions"].append("v9")
b = list_projects()[0]
check("job" not in b and "v9" not in b["voice_versions"], "what a caller adds to a summary does not leak into the next listing")

shutil.rmtree(p.dir)
check(list_projects() == [], "a deleted episode disappears from the list")

# ---- themes
check(themes.clean("nonsense", "huge") == ("graphite", "standard"), "unknown theme and size fall back to 石墨 and 标准")
check(themes.resolve("system") in ("graphite", "daylight"), "跟随系统 resolves to 石墨 or 日光")
check(all(themes.resolve(t) == t for t in themes.LOOKS), "each named theme shows itself")
css = (Path(__file__).resolve().parent.parent / "web" / "style.css").read_text(encoding="utf-8")
check(all(f'[data-look="{t}"]' in css for t in themes.LOOKS), "every theme in themes.py has its colours in style.css")
check(all(f'[data-size="{z}"]' in css for z in themes.SIZES), "every text size in themes.py has its scale in style.css")
js = (Path(__file__).resolve().parent.parent / "web" / "ui.js").read_text(encoding="utf-8")
check(all(f'id: "{t}"' in js for t in themes.THEMES), "every theme can be chosen in the settings window (web/ui.js THEMES)")

from fastapi.testclient import TestClient  # noqa: E402
from dubduo.server import app  # noqa: E402
c = TestClient(app)
settings.save({"theme": "paper", "ui_size": "large"})
page = c.get("/").text
check('data-theme="paper" data-look="paper" data-size="large"' in page, "the page arrives with the chosen theme and size on <html>")
r = c.put("/api/settings", json={"theme": "bogus", "ui_size": "compact"}).json()["settings"]
check((r["theme"], r["ui_size"]) == ("graphite", "compact"), f"a bad theme sent to the server is stored as 石墨 (got {r['theme']}, {r['ui_size']})")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
