"""Undo / redo for edits made in the editor (not for background jobs).

Before each user edit the server records a snapshot of project.json. Undo restores it, except
that voice takes are additive: takes generated after the snapshot are kept, so undoing a speaker
change never throws away a voice that took a minute to render.

The steps are kept on disk in the episode's folder (history/), so they survive closing the program:
each snapshot gzip-compressed in its own file (a 740 KB project.json is about 115 KB, so 80 steps stay under 10 MB), at most MAX
steps, the oldest dropped first. index.json lists the undo and redo steps, newest last.
"""
import gzip
import json
import threading
import time
import uuid

from . import layout
from .project import Project, _lock as project_lock

MAX = 80
DIR = "history"
_lock = threading.Lock()
_stacks = {}  # pid -> {"undo": [[label, file]], "redo": [...]}: index.json, read once per run
_pending = {}  # pid -> redo stack cleared by the last record(), in case that edit turns out to change nothing


def _dir(pid):
    d = layout.find(pid)
    if d is None:
        raise FileNotFoundError(pid)
    return d / DIR


def _st(pid):
    if pid not in _stacks:
        st = {"undo": [], "redo": []}
        try:
            f = _dir(pid) / "index.json"
            if f.is_file():
                got = json.loads(f.read_text(encoding="utf-8"))
                # only steps whose snapshot is still there (a half-written step after a crash is skipped)
                st = {k: [s for s in got.get(k, []) if (f.parent / s[1]).is_file()] for k in ("undo", "redo")}
        except (OSError, ValueError, FileNotFoundError):
            pass
        _stacks[pid] = st
    return _stacks[pid]


def _save(pid):
    """Write index.json and remove snapshot files no step refers to any more."""
    st = _st(pid)
    d = _dir(pid)
    d.mkdir(exist_ok=True)
    tmp = d / "index.json.tmp"
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "index.json")
    keep = {s[1] for k in ("undo", "redo") for s in st[k]}
    for f in d.glob("*.json.gz"):
        if f.name not in keep:
            try:
                f.unlink()
            except OSError:
                pass


def _put(pid, text):
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex}.json.gz"
    d = _dir(pid)
    d.mkdir(exist_ok=True)
    (d / name).write_bytes(gzip.compress(text.encode("utf-8"), 6))
    return name


def _get(pid, name):
    return gzip.decompress((_dir(pid) / name).read_bytes()).decode("utf-8")


def record(pid, label, job=False):
    """job: recorded by a long run before its first change, not by a request that settle() follows."""
    with _lock, project_lock:
        st = _st(pid)
        st["undo"].append([label, _put(pid, (_dir(pid).parent / "project.json").read_text(encoding="utf-8"))])
        del st["undo"][:-MAX]
        if not job:
            _pending[pid] = list(st["redo"])
        st["redo"].clear()
        _save(pid)


def settle(pid):
    """Called after every editing request: an edit that failed or changed nothing must not leave an
    undo step that does nothing (and must not have thrown away the redo stack)."""
    with _lock, project_lock:
        redo = _pending.pop(pid, None)
        if redo is None:
            return
        try:
            st = _st(pid)
            if not st["undo"]:
                return
            cur = (_dir(pid).parent / "project.json").read_text(encoding="utf-8")
            if _get(pid, st["undo"][-1][1]) == cur:
                st["undo"].pop()
                st["redo"] = redo
                _save(pid)
        except (OSError, FileNotFoundError):
            return


def labels(pid):
    try:
        st = _st(pid)
    except FileNotFoundError:
        return {"undo": "", "redo": ""}
    return {"undo": st["undo"][-1][0] if st["undo"] else "", "redo": st["redo"][-1][0] if st["redo"] else ""}


def take_files(project_dir):
    """Names of the voice take files the saved steps of an episode refer to: storage.tidy keeps them, so
    undoing 删除台词 brings the line back with its voice."""
    d = project_dir / DIR
    out = set()
    try:
        idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    for k in ("undo", "redo"):
        for _, name in idx.get(k, []):
            try:
                p = json.loads(gzip.decompress((d / name).read_bytes()))
            except (OSError, ValueError, EOFError):
                continue
            out |= {str(t["file"]).replace("\\", "/").rsplit("/", 1)[-1] for s in p.get("segments", []) for t in s.get("takes", [])}
    return out


def _restore(pid, src, dst):
    with _lock, project_lock:
        st = _st(pid)
        if not st[src]:
            return None, ""
        label, name = st[src].pop()
        snap = _get(pid, name)
        cur = Project.load(pid)
        st[dst].append([label, _put(pid, json.dumps(cur.to_json(), ensure_ascii=False, indent=1))])
        old = Project.from_json(json.loads(snap))
        takes = {s.id: s.takes for s in cur.segments}
        for s in old.segments:
            if s.id in takes:
                ids = {t.id for t in s.takes}
                s.takes = s.takes + [t for t in takes[s.id] if t.id not in ids]
        # job-owned fields always come from the current state
        old.stage, old.mixed_at, old.exports = cur.stage, cur.mixed_at, cur.exports
        old.source, old.source_url = cur.source, cur.source_url  # a folder moved since (layout.py): the file is where it is now
        old.edited_at = time.time()
        old.save()
        _save(pid)
        return old, label


def undo(pid):
    return _restore(pid, "undo", "redo")


def redo(pid):
    return _restore(pid, "redo", "undo")
