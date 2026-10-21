"""Exported videos: where they go, when one is current, moving old exports. Run: python tests/test_exports.py"""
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
home = Path(tempfile.mkdtemp(prefix="test-exports-", dir=_cache))  # a throw-away DubDuo home, never the real one
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ["DUBDUO_HOME"] = str(home)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dubduo import exports, history, settings  # noqa: E402
from dubduo.project import Character, Project, Segment, update  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


out = home / "out"
settings.save({"export_dir": str(out)})
check(exports.folder() == out, "the chosen export folder is used")
settings.save({"export_dir": ""})
check(exports.folder() == exports.downloads() and exports.downloads().name.lower() in ("downloads", "下载"), f"default is Downloads: {exports.downloads()}")
settings.save({"export_dir": str(out)})

p = Project(id="ep", name="【字幕组】咒术回战.S02E23: final?", source="x.mp4")
p.characters = [Character(id="c0", name="Gojo", color="#fff")]
p.segments = [Segment(id="s0", start=1, end=2, src="行くぞ", tgt="Let's go.", speaker="c0")]
p.save()

# names: readable, no characters Windows refuses; a stranger's file of the same name is never overwritten
f = exports.target(p, "mkv")
check(f.parent == out and f.name == "【字幕组】咒术回战.S02E23_ final_ [英文配音].mkv", f"file name: {f.name}")
out.mkdir()
f.write_bytes(b"someone else's")
check(exports.target(p, "mkv").name.endswith("[英文配音] (2).mkv"), "a file that is not ours keeps its name")
f.unlink()

# recorded export is current until something that goes into the video changes
f = exports.target(p, "mkv")
f.write_bytes(b"video")
sig = exports.signature(p)
update(p.id, lambda x: exports.record(x, "mkv", f, sig, time.time()))
p = Project.load(p.id)
check([e["current"] for e in exports.status(p)] == [True], "fresh export is current")
check(exports.target(p, "mkv") == f, "exporting again replaces our own file")


def edited(fn, what):
    q = Project.load("ep")
    fn(q)
    q.save()
    check(not exports.status(Project.load("ep"))[0]["current"], what)
    update("ep", lambda x: exports.record(x, "mkv", f, exports.signature(x), time.time()))


edited(lambda q: setattr(q.segments[0], "tgt", "Go!"), "an edited English line makes it out of date")
edited(lambda q: setattr(q.segments[0], "src", "行け"), "an edited Japanese subtitle makes it out of date")
edited(lambda q: setattr(q.characters[0], "name", "Satoru"), "a renamed character (subtitle speaker) makes it out of date")
edited(lambda q: setattr(q, "edited_at", time.time() + 5), "a changed dub track makes it out of date")
q = Project.load("ep")
q.glossary = [{"src": "a", "tgt": "b"}]
q.save()
check(exports.status(Project.load("ep"))[0]["current"], "a change that does not reach the video keeps it current")

# undo keeps the record of exports (the video exists whatever the editor undoes)
keep = Project.load("ep").exports
update("ep", lambda x: setattr(x, "exports", []))
history.record("ep", "edit before the export")  # snapshot without the export
update("ep", lambda x: setattr(x, "exports", keep))  # then the export finishes
history.undo("ep")
check(len(Project.load("ep").exports) == 1, "undo does not lose the export record")

# a deleted video disappears from the status; a moved export folder still finds earlier videos
settings.save({"export_dir": str(home / "elsewhere")})
check(exports.status(Project.load("ep"))[0]["path"] == str(f), "a changed export folder still finds earlier exports")
f.unlink()
check(exports.status(Project.load("ep")) == [], "a deleted video is no longer listed")

# old <episode>/export/ folders: videos moved to the export folder and recorded, subtitles removed
settings.save({"export_dir": str(out)})
old = Project(id="old", name="Old episode", source="x.mp4")
old.save()
(old.dir / "export").mkdir()
(old.dir / "export" / "Old_episode.dubduo.mkv").write_bytes(b"mkv")
(old.dir / "export" / "Old_episode.dubduo.mp4").write_bytes(b"mp4")
for n in ("en.ass", "ja.ass", "bilingual.ass"):
    (old.dir / "export" / n).write_text("x")
t0 = time.time() - 86400
os.utime(old.dir / "export" / "Old_episode.dubduo.mkv", (t0, t0))
exports.migrate(old.dir, log=lambda m: None)
st = {e["kind"]: e for e in exports.status(Project.load("old"))}
check(set(st) == {"mkv", "mp4"} and all(Path(e["path"]).parent == out for e in st.values()), f"old exports moved: {[e['path'] for e in st.values()]}")
check(abs(st["mkv"]["at"] - t0) < 2 and st["mkv"]["current"], "a moved export keeps its date and stays current")
check(not (old.dir / "export").exists(), "the old folder and its subtitle files are gone")
check(json.loads((old.dir / "project.json").read_text(encoding="utf-8"))["exports"][0]["sig"] is None, "moved exports have no signature yet")

print(f"\n{len(fails)} failed" if fails else "\nall ok")
sys.exit(1 if fails else 0)
