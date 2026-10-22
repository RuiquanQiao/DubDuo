"""The data folder (layout.py): the move from <program>/workspace, folders that follow the data, a new data folder.
No models, no network: episodes are project.json files with a few stand-in media. Run: python tests/test_layout.py"""
import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

_cache = Path(__file__).resolve().parent.parent / ".cache"
_cache.mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-layout-", dir=_cache))  # a throw-away DubDuo home, never the real one
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ["DUBDUO_HOME"] = str(home)
os.environ.pop("DUBDUO_DATA", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


# ---- the old layout, as DubDuo kept it before the data folder
ws = home / "workspace"
old_exports = home / "my exports"  # the export folder the user had chosen
for d in ("projects", "series", "library", "downloads"):
    (ws / d).mkdir(parents=True)
old_exports.mkdir()
(ws / "settings.json").write_text(json.dumps({"export_dir": str(old_exports)}), encoding="utf-8")
(ws / "series" / "jjk_1.json").write_text(json.dumps({"id": "jjk_1", "name": "咒术回战: 第二季?"}, ensure_ascii=False), encoding="utf-8")
(ws / "series" / "aot_2.json").write_text(json.dumps({"id": "aot_2", "name": "进击的巨人"}, ensure_ascii=False), encoding="utf-8")
dl = ws / "downloads" / "d1"
dl.mkdir()
(dl / "ep [BV1].mkv").write_bytes(b"v" * 100)
(ws / "downloads" / "unused").mkdir()


def old_episode(pid, sid, source, exported=None):
    d = ws / "projects" / pid
    d.mkdir()
    (d / "audio.flac").write_bytes(b"a")
    ex = [{"kind": "mkv", "path": str(exported), "at": 1.0, "sig": None}] if exported else []
    (d / "project.json").write_text(json.dumps({"id": pid, "name": pid, "stage": "voiced", "duration": 60.0, "created": 1.0, "segments": [],
                                                 "source": str(source), "series_id": sid, "exports": ex,
                                                 "source_url": "https://b23.tv/x" if "downloads" in str(source) else ""},
                                                ensure_ascii=False), encoding="utf-8")


video = home / "videos" / "aot.mkv"
video.parent.mkdir()
video.write_bytes(b"x")
(old_exports / "e1 [英文配音].mkv").write_bytes(b"done")
old_episode("e1", "jjk_1", video, old_exports / "e1 [英文配音].mkv")
(old_exports / "e3 [英文配音].mkv").write_bytes(b"moved by hand")  # recorded in Downloads, moved by the user afterwards
old_episode("e2", "jjk_1", dl / "ep [BV1].mkv")
old_episode("e3", "aot_2", video, home / "Downloads" / "e3 [英文配音].mkv")
(ws / "library" / "characters.json").write_text(json.dumps([{"id": "v1", "name": "Gojo", "series": "jjk_1", "episodes": ["e1"],
                                                          "refs": [{"file": "a.wav", "ep": "e1"}]}]), encoding="utf-8")
(ws / "library" / "v1").mkdir()
(ws / "library" / "v1" / "a.wav").write_bytes(b"w")

from dubduo import exports, layout, paths, settings  # noqa: E402
from dubduo import series as series_mod  # noqa: E402
from dubduo.project import Project, list_projects  # noqa: E402

layout.migrate(log=lambda m: None)
data = paths.data()
check(data == old_exports, f"the chosen export folder becomes the data folder: {data}")
check(settings.load()["data_dir"] == str(old_exports), "and is remembered")
jjk = data / "咒术回战_ 第二季_"
check((jjk / "series.json").is_file() and (data / "进击的巨人" / "series.json").is_file(), f"a folder per project, named after it: {sorted(x.name for x in data.iterdir())}")
check((jjk / "e1" / "project.json").is_file() and (jjk / "e2" / "audio.flac").is_file(), "episodes are in their project's folder")
check((data / "进击的巨人" / "e3").is_dir(), "each in its own project")
e1 = Project.load("e1")
check(Path(e1.exports[0]["path"]) == jjk / "导出" / "e1 [英文配音].mkv" and Path(e1.exports[0]["path"]).read_bytes() == b"done",
      f"an exported video moves into the project's 导出 folder: {e1.exports[0]['path']}")
e2 = Project.load("e2")
check(Path(e2.source).is_file() and Path(e2.source).parent.parent == jjk / "下载", f"a downloaded video moves into 下载: {e2.source}")
check(Path(e1.source) == video, "a video of the user's own is not moved")
e3 = Project.load("e3")
check(Path(e3.exports[0]["path"]) == data / "进击的巨人" / "导出" / "e3 [英文配音].mkv" and Path(e3.exports[0]["path"]).is_file(),
      f"an export the user moved into the export folder is found by name: {e3.exports[0]['path']}")
check((jjk / "声音库" / "v1" / "a.wav").is_file() and (jjk / "声音库" / "characters.json").is_file(), "the voice library goes into its project's folder")
check(not (data / "声音库").exists(), "no voice library is left shared by every project")
check(not any((ws / d).exists() for d in ("projects", "series", "library", "downloads")), "nothing is left in the old places")
check((data / "下载" / "unused").is_dir(), "a download no episode uses is kept for tidy(), not deleted")
check({x["id"] for x in list_projects()} == {"e1", "e2", "e3"} and len(series_mod.all_series()) == 2, "everything is found again")
layout.migrate(log=lambda m: None)
check({x["id"] for x in list_projects()} == {"e1", "e2", "e3"}, "running the move again changes nothing")

# ---- a new project gets its own folder; a new episode goes into it
s = series_mod.create("Frieren")
check((data / "Frieren" / "series.json").is_file(), "a new project has its own folder")
p = Project(id="f1", name="f1", source=str(video), series_id=s.id)
p.save()
check((data / "Frieren" / "f1" / "project.json").is_file(), "a new episode is saved in its project's folder")

# ---- an episode moved to another project: its folder, its export and its own download follow
from dubduo.project import update  # noqa: E402
update("e2", lambda q: setattr(q, "series_id", s.id))
layout.sync()
e2 = Project.load("e2")
check(e2.dir == data / "Frieren" / "e2", f"a moved episode's folder follows it: {e2.dir}")
check(Path(e2.source).is_file() and Path(e2.source).parent.parent == data / "Frieren" / "下载", f"its download follows: {e2.source}")
busy = {"e1"}
update("e1", lambda q: setattr(q, "series_id", s.id))
layout.sync(busy=lambda pid: pid in busy)
check(Project.load("e1").dir == jjk / "e1", "an episode being processed stays where it is for now")
busy.clear()
layout.sync()
e1 = Project.load("e1")
check(e1.dir == data / "Frieren" / "e1", "and moves at the next sync")
check(Path(e1.exports[0]["path"]).parent == data / "Frieren" / "导出" and Path(e1.exports[0]["path"]).is_file(), "with its exported video")
check(not jjk.exists() or (jjk / "series.json").exists(), "the old project's folder stays while the project exists")

# ---- a renamed project: its folder is renamed, stored paths are rewritten
s.name = "葬送的芙莉莲"
s.save()
layout.sync()
new = data / "葬送的芙莉莲"
check(new.is_dir() and not (data / "Frieren").exists(), f"a renamed project's folder is renamed: {sorted(x.name for x in data.iterdir())}")
e1, e2 = Project.load("e1"), Project.load("e2")
check(e1.dir.parent == new and Path(e1.exports[0]["path"]).is_file() and Path(e2.source).is_file(), "paths stored in its episodes still work")
check(exports.folder(e1) == new / "导出", "exports go to the renamed folder")

# ---- a new data folder: everything moves; the user's own files stay
(data / "my notes.txt").write_text("mine", encoding="utf-8")
other = home / "elsewhere" / "DubDuo"
layout.move_data(other)
check(paths.data() == other and settings.load()["data_dir"] == str(other), "the new data folder is used")
check({x["id"] for x in list_projects()} == {"e1", "e2", "e3", "f1"}, "every episode is found there")
e1, e2 = Project.load("e1"), Project.load("e2")
check(e1.dir == other / "葬送的芙莉莲" / "e1" and Path(e1.exports[0]["path"]).is_file() and Path(e2.source).is_file(),
      f"with its exports and downloads: {e1.exports[0]['path']}")
check(any((d / "声音库" / "v1" / "a.wav").is_file() for d in other.iterdir()), "the voice library moves with its project")
check((data / "my notes.txt").is_file(), "a file of the user's own stays in the old folder")
try:
    layout.move_data(other / "inside")
    check(False, "a folder inside the data folder is refused")
except ValueError:
    check(True, "a folder inside the data folder is refused")

print(f"\n{len(fails)} failed" if fails else "\nall ok")
sys.exit(1 if fails else 0)
