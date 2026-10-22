"""Undo / redo for edits made in the editor (not for background jobs).

Before each user edit the server records a snapshot of project.json. Undo restores it, except
that voice takes are additive: takes generated after the snapshot are kept, so undoing a speaker
change never throws away a voice that took a minute to render. Kept in memory per project.
"""
import json
import threading

from .project import Project, _lock as project_lock

MAX = 80
_stacks = {}
_lock = threading.Lock()


def _st(pid):
    return _stacks.setdefault(pid, {"undo": [], "redo": []})


_pending = {}  # pid -> redo stack cleared by the last record(), in case that edit turns out to change nothing


def record(pid, label):
    with _lock, project_lock:
        st = _st(pid)
        st["undo"].append((label, (Project.load(pid).dir / "project.json").read_text(encoding="utf-8")))
        del st["undo"][:-MAX]
        _pending[pid] = list(st["redo"])
        st["redo"].clear()


def settle(pid):
    """Called after every editing request: an edit that failed or changed nothing must not leave an
    undo step that does nothing (and must not have thrown away the redo stack)."""
    with _lock, project_lock:
        redo = _pending.pop(pid, None)
        st = _stacks.get(pid)
        if redo is None or not st or not st["undo"]:
            return
        try:
            cur = (Project.load(pid).dir / "project.json").read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        if st["undo"][-1][1] == cur:
            st["undo"].pop()
            st["redo"] = redo


def labels(pid):
    st = _st(pid)
    return {"undo": st["undo"][-1][0] if st["undo"] else "", "redo": st["redo"][-1][0] if st["redo"] else ""}


def _restore(pid, src, dst):
    with _lock, project_lock:
        st = _st(pid)
        if not st[src]:
            return None, ""
        label, snap = st[src].pop()
        cur = Project.load(pid)
        st[dst].append((label, json.dumps(cur.to_json(), ensure_ascii=False, indent=1)))
        old = Project.from_json(json.loads(snap))
        takes = {s.id: s.takes for s in cur.segments}
        for s in old.segments:
            if s.id in takes:
                ids = {t.id for t in s.takes}
                s.takes = s.takes + [t for t in takes[s.id] if t.id not in ids]
        # job-owned fields always come from the current state
        old.stage, old.mixed_at, old.exports = cur.stage, cur.mixed_at, cur.exports
        old.source, old.source_url = cur.source, cur.source_url  # a folder moved since (layout.py): the file is where it is now
        import time
        old.edited_at = time.time()
        old.save()
        return old, label


def undo(pid):
    return _restore(pid, "undo", "redo")


def redo(pid):
    return _restore(pid, "redo", "undo")
