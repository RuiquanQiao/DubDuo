"""Each project's own voice library (voicelib.py): the move from the shared 声音库, projects not seeing each
other's voices, the library following its project, a project split up. No models: entries are written by hand.
Run: python tests/test_voicelib.py"""
import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

_cache = Path(__file__).resolve().parent.parent / ".cache"
_cache.mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-voicelib-", dir=_cache))  # a throw-away DubDuo home, never the real one
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ["DUBDUO_HOME"] = str(home)
os.environ["DUBDUO_DATA"] = str(home / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from dubduo import layout, paths, settings, voicelib  # noqa: E402
from dubduo import series as series_mod  # noqa: E402
from dubduo.project import Project, list_projects  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def vec(k):
    v = np.zeros(256)
    v[k] = 1.0
    return v.tolist()


settings.save({"data_dir": str(paths.data())})
jjk, job = series_mod.create("咒术回战"), series_mod.create("中国就业博主")
for pid, sid in (("j1", jjk.id), ("j2", jjk.id), ("b1", job.id)):
    Project(id=pid, name=pid, source="x.mkv", series_id=sid).save()

# ---- the shared library of 2026-10-22, at the data folder's root
shared = paths.data() / "声音库"


def entry(vid, name, eps, series=""):
    (shared / vid).mkdir(parents=True)
    for e in eps:
        (shared / vid / f"{e}.wav").write_bytes(b"w")
    return {"id": vid, "name": name, "series": series, "emb": vec(len(eps)), "n": len(eps), "episodes": eps,
            "contrib": {e: {"emb": vec(i), "n": 1} for i, e in enumerate(eps)}, "refs": [{"file": f"{e}.wav", "ep": e, "sim": 0.8} for e in eps]}


items = [entry("v_gojo", "Gojo", ["j1", "j2"], jjk.id),      # names its project
         entry("v_geto", "Geto", ["j2"]),                     # names none: found by its episodes
         entry("v_mix", "Narrator", ["j1", "b1"]),            # learned in two projects: each takes its part
         entry("v_lost", "Ghost", ["gone"])]                  # no project claims it
(shared / "characters.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
layout.migrate(log=lambda m: None)

jdir, bdir = layout.series_dir(jjk.id), layout.series_dir(job.id)
names = lambda sid: sorted(x["name"] for x in voicelib.library(sid))  # noqa: E731
check(names(jjk.id) == ["Geto", "Gojo", "Narrator"], f"the project's characters go into its own 声音库: {names(jjk.id)}")
check(names(job.id) == ["Narrator"], f"and only its own: {names(job.id)}")
check((jdir / "声音库" / "v_gojo" / "j1.wav").is_file() and (jdir / "声音库" / "v_geto" / "j2.wav").is_file(), "with their clips")
b_mix = voicelib.get(job.id, "v_mix")
check([r["ep"] for r in b_mix["refs"]] == ["b1"] and b_mix["episodes"] == ["b1"] and (bdir / "声音库" / "v_mix" / "b1.wav").is_file()
      and not (bdir / "声音库" / "v_mix" / "j1.wav").exists(), "a character learned in two projects: each takes the clips of its own episodes")
check(not any("series" in x for x in voicelib.library(jjk.id)), "entries no longer name a project")
left = json.loads((shared / "characters.json").read_text(encoding="utf-8"))
check([x["id"] for x in left] == ["v_lost"] and not (shared / "v_gojo").exists() and (shared / "v_lost").is_dir(),
      "what no project claims stays in the old folder, nothing else")
layout.migrate(log=lambda m: None)
check(names(jjk.id) == ["Geto", "Gojo", "Narrator"], "running the move again changes nothing")

# ---- projects don't see each other's voices
check(voicelib.match(np.array(vec(2)), job.id)[0] is None, "a voice of one project is not recognised in another")
check(voicelib.match(np.array(vec(2)), jjk.id)[0]["name"] == "Gojo", "it is in its own")
check(voicelib.get(job.id, "v_gojo") is None, "nor can another project read its entry")
voicelib.remove(job.id, "v_gojo")
check(voicelib.get(jjk.id, "v_gojo") is not None, "nor delete it")
voicelib.rename(jjk.id, "v_geto", "Suguru")
check("Suguru" in names(jjk.id) and names(job.id) == ["Narrator"], "a rename stays in its project")
check(voicelib.library("") == [] and voicelib.folder("") is None, "no project, no voice library")

# ---- the library follows its project
jjk.name = "咒术回战 第二季"
jjk.save()
layout.sync()
check(layout.series_dir(jjk.id).name == "咒术回战 第二季" and "Gojo" in names(jjk.id), "a renamed project keeps its voices")
layout.move_data(home / "elsewhere")
check(names(jjk.id) == ["Gojo", "Narrator", "Suguru"] and names(job.id) == ["Narrator"], "a new data folder: every project keeps its own")
check(not (paths.data() / "声音库").exists() or json.loads((paths.data() / "声音库" / "characters.json").read_text(encoding="utf-8"))[0]["id"] == "v_lost",
      "nothing shared appears in the new folder")

# ---- a project split up: each episode takes its share
from dubduo import server  # noqa: E402
server.delete_series(jjk.id)
own = {x["id"]: x["series_id"] for x in list_projects()}
s1, s2 = own["j1"], own["j2"]
check(s1 != s2 and jjk.id not in (s1, s2), "the episodes become projects of their own")
check(names(s1) == ["Gojo", "Narrator"] and names(s2) == ["Gojo", "Suguru"], f"each with the voices it contributed: {names(s1)} / {names(s2)}")
g1 = voicelib.get(s1, "v_gojo")
check([r["ep"] for r in g1["refs"]] == ["j1"] and (voicelib.folder(s1) / "v_gojo" / "j1.wav").is_file()
      and not (voicelib.folder(s1) / "v_gojo" / "j2.wav").exists(), "and only its own clips")
check(g1["emb"] == vec(0), "its voiceprint is its own episode's")

# ---- a clip without a measurable voice (a gasp) in the library
from dubduo import prosody  # noqa: E402
gasp, said = {"none": True, "steady": 0.0}, [{"pitch": 20.0 + i, "range": 4.0, "bright": 1.0} for i in range(3)]
base = prosody.baseline([gasp, *said])
check(base and base["pitch"] == 21.0 and prosody.arousal(prosody.relative(gasp, base)) is None, "is left out of the character's usual delivery: the next episode can be voiced")

print(f"\n{len(fails)} failed" if fails else "\nall ok")
sys.exit(1 if fails else 0)
