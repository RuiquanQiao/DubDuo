"""Undo / redo (history.py): the steps survive closing the program, stay bounded, and keep the voice of a
deleted line for undo. No models, no network. Run: python tests/test_history.py"""
import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

_cache = Path(__file__).resolve().parent.parent / ".cache"
_cache.mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-history-", dir=_cache))  # a throw-away DubDuo home, never the real one
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ["DUBDUO_HOME"] = str(home)
os.environ["DUBDUO_DATA"] = str(home / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dubduo import history, storage  # noqa: E402
from dubduo.project import Project, Segment, Take  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


p = Project(id="ep1", name="ep", source=str(home / "ep.mkv"), stage="voiced")
p.segments = [Segment(id=f"s{i}", start=i, end=i + 1, src="なにか", tgt=f"line {i}") for i in range(3)]
p.segments[1].takes = [Take(id="t1", file="takes/s1_t1.flac", text="line 1", duration=1, mode="timbre")]
p.save()
(p.dir / "takes").mkdir()
take = p.dir / "takes" / "s1_t1.flac"
take.write_bytes(b"x")


def edit(label, fn):
    history.record("ep1", label)
    q = Project.load("ep1")
    fn(q)
    q.save()
    history.settle("ep1")


edit("修改译文", lambda q: setattr(q.segments[0], "tgt", "changed"))
edit("删除台词", lambda q: q.segments.pop(1))
check(history.labels("ep1") == {"undo": "删除台词", "redo": ""}, "two edits leave 删除台词 to undo")

# an edit that changes nothing leaves no step
edit("修改译文", lambda q: None)
check(history.labels("ep1")["undo"] == "删除台词", "an edit that changed nothing is not an undo step")

# closing the program: the in-memory stacks are gone, the steps are read back from the episode's folder
history._stacks.clear()
check(history.labels("ep1") == {"undo": "删除台词", "redo": ""}, "the steps survive closing the program")

# the deleted line's voice is kept by tidy while an undo step refers to it
os.utime(take, (time.time() - 3 * 24 * 3600,) * 2)
storage.tidy(p.dir)
check(take.exists(), "tidy keeps the voice of a deleted line while undo can bring it back")

q, label = history.undo("ep1")
check(label == "删除台词" and len(q.segments) == 3 and q.segments[1].takes[0].file == "takes/s1_t1.flac", "undo brings the line back with its voice")
history._stacks.clear()
check(history.labels("ep1") == {"undo": "修改译文", "redo": "删除台词"}, "redo also survives closing the program")
q, _ = history.redo("ep1")
check(len(q.segments) == 2, "redo deletes the line again")

# bounded: at most MAX steps, and no snapshot file is left behind that no step refers to
for i in range(history.MAX + 10):
    edit(f"修改译文 {i}", lambda q, i=i: setattr(q.segments[0], "tgt", f"v{i}"))
files = list((p.dir / "history").glob("*.json.gz"))
check(len(history._st("ep1")["undo"]) == history.MAX and len(files) == history.MAX, f"at most {history.MAX} steps on disk ({len(files)} files, {len(history._st('ep1')['undo'])} steps)")

if fails:
    print(f"\n{len(fails)} failed")
    sys.exit(1)
print("\nall passed")
