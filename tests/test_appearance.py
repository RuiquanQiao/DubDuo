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

# an edit made while something reads the file is kept (Windows refuses to replace an open file)
import threading  # noqa: E402
held = open(f, encoding="utf-8")
threading.Timer(0.4, held.close).start()
try:
    update("ep1", lambda q: setattr(q, "name", "edited while read"))
except OSError as e:
    print(e)
held.close()
check(list_projects()[0]["name"] == "edited while read", "an edit is saved although project.json was open for reading")

shutil.rmtree(p.dir)
check(list_projects() == [], "a deleted episode disappears from the list")

# ---- styles, light and dark
check(themes.clean({"style": "nonsense", "mode": "x", "ui_size": "huge", "other": 1}) == {"style": "linear", "mode": "system", "ui_size": "standard"}, "unknown style, mode and size fall back to the defaults")
check(themes.resolve("notion", "system") in ("notion-light", "notion-dark"), "跟随系统 resolves to the style's light or dark look")
check(themes.resolve("paper", "dark") == "paper-dark" and themes.resolve("bogus", "light") == "linear-light", "a style and a mode give a look")
WEB = Path(__file__).resolve().parent.parent / "web"
css = (WEB / "style.css").read_text(encoding="utf-8")
check(all(css.count(f'[data-look="{t}"] {{') == 1 for t in themes.LOOKS), "every look in themes.py has its colours in style.css, once")
import re  # noqa: E402
for t, v in themes.LOOKS.items():
    block = css[css.index(f'[data-look="{t}"] {{'):]
    bg = re.search(r"--bg: (#\w+)", block)[1]
    if bg != v["bg"]:
        check(False, f"{t}: the window behind the page is {v['bg']}, the page {bg}")
check(all(f'[data-size="{z}"]' in css for z in themes.SIZES), "every text size in themes.py has its scale in style.css")
js = (WEB / "ui.js").read_text(encoding="utf-8")
check(all(f'id: "{t}"' in js for t in [*themes.STYLES, *themes.MODES, *themes.SIZES, *themes.LAYOUTS]), "every style, mode, size and layout can be chosen in the settings (web/ui.js)")

# a box that scrolls without an opaque ground is drawn again for every step instead of moved (2026-12-30: 592 redraws in one
# scroll of the settings against 13): the settings felt slow to refresh
for box in (r"\.page", r"\.modal \.body", r"\.inspector", r"\.list"):
    rule = re.search(r"^" + box + r" \{([^}]*)\}", css, re.M)[1]
    check(re.search(r"background: var\(--(bg|panel)\)", rule), f"{box}: scrolls on an opaque ground")
check("*:hover" not in css, "no rule changes every element under the pointer (it repainted all of them while scrolling)")

from fastapi.testclient import TestClient  # noqa: E402
from dubduo.server import app  # noqa: E402
c = TestClient(app)
# settings of a version before 2026-12-30: light or dark is kept, the design is the new default
settings.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
settings.SETTINGS_FILE.write_text(json.dumps({"theme": "paper", "ui_size": "large"}), encoding="utf-8")
s = settings.load()
check((s["style"], s["mode"], s["ui_size"], "theme" in s) == ("linear", "light", "large", False), "an old theme 纸本 becomes the new style in its light mode")
settings.save({"style": "paper", "mode": "dark"})
check((settings.load()["style"], settings.load()["mode"]) == ("paper", "dark"), "a style chosen afterwards stays")
settings.SETTINGS_FILE.write_text(json.dumps({**settings.load(), "rev": 1, "editor_layout": "split"}), encoding="utf-8")
check(settings.load()["editor_layout"] == "stack", "the new layout is shown once to who used the old default")
settings.save({"editor_layout": "split"})
check(settings.load()["editor_layout"] == "split", "and the old one, chosen again, stays")
settings.save({"editor_layout": "stack"})
page = c.get("/").text
check('data-style="paper" data-mode="dark" data-look="paper-dark" data-size="large" data-layout="stack"' in page, "the page arrives with the chosen look, size and layout on <html>")
r = c.put("/api/settings", json={"style": "bogus", "ui_size": "compact"}).json()["settings"]
check((r["style"], r["mode"], r["ui_size"]) == ("linear", "dark", "compact"), "a bad style is stored as the default, what was not sent stays")
r = c.put("/api/settings", json={"watermark": False}).json()["settings"]
check((r["watermark"], r["style"], r["llm"]["model"]) == (False, "linear", settings.DEFAULTS["llm"]["model"]), "one switch saved by itself changes nothing else")
check(c.put("/api/settings", json={"tts": {"model": "no/such"}}).status_code == 400, "an unknown voice model is refused")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
