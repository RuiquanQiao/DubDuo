"""The data folder (paths.data()): everything of the user's work in one place, one subfolder per project.

    <data>/
      咒术回战/                  a project (series.py), named after it; renamed with it
        series.json               the project's settings: cast, glossary, notes
        S02E01_教室_9e8ad3ff/     an episode's working files (project.json, stems, takes …)
        导出/                     its exported videos (exports.py)
        下载/                     videos downloaded from a link (download.py), deleted after export
        声音库/                   its voice library (voicelib.py): characters' voiceprints and clips

Files are found by scanning, not by remembered paths: an episode is wherever its project.json is, a
project wherever its series.json is. Folders follow the data: an episode moved to another project, a
renamed project or a new data folder are moved on disk, but only while nothing works on them (a job, a
download, a player holding a file open); otherwise at the next sync() (start-up, the next change).
Paths stored in episodes (a downloaded source video, exported videos) are rewritten when they move.

Before the data folder (2026-10-22) the work lived in <program>/workspace/{projects,series,library,
downloads} and exports in a chosen export folder: migrate() moves it all once. On 2026-10-22 the voice
library was one <data>/声音库 shared by every project; migrate() hands each project its own entries.
"""
import json
import os
import re
import shutil
import threading
from pathlib import Path

from . import paths
from .paths import DOWNLOADS_NAME, EXPORTS_NAME, LIBRARY_NAME

SERIES_FILE = "series.json"
_lock = threading.RLock()
_episodes = {}  # pid -> episode folder
_series = {}    # sid -> project folder


# ---------------------------------------------------------------- finding things

def _scan():
    eps, ser = {}, {}
    root = paths.data()
    if root.is_dir():
        for d in root.iterdir():
            if not d.is_dir() or d.name == LIBRARY_NAME:
                continue
            if (d / "project.json").is_file():  # an episode without a project (only for a moment: adopt_loose)
                eps[d.name] = d
                continue
            f = d / SERIES_FILE
            if f.is_file():
                try:
                    ser[json.loads(f.read_text(encoding="utf-8"))["id"]] = d
                except (OSError, ValueError, KeyError):
                    pass
            for e in d.iterdir():
                if e.is_dir() and (e / "project.json").is_file():
                    eps[e.name] = e
    with _lock:
        _episodes.clear()
        _episodes.update(eps)
        _series.clear()
        _series.update(ser)


def find(pid):
    """The folder of episode `pid`, or None."""
    d = _episodes.get(pid)
    if d is None or not (d / "project.json").is_file():
        _scan()
        d = _episodes.get(pid)
    return d


def episode_dir(pid, sid=""):
    """Where episode `pid` is, or where a new one goes (in its project's folder)."""
    return find(pid) or series_dir(sid) / pid


def episode_dirs():
    _scan()
    return list(_episodes.values())


def series_dir(sid):
    """The project's folder; the data folder itself for an episode without a project."""
    d = _series.get(sid) if sid else None
    if sid and (d is None or not (d / SERIES_FILE).is_file()):
        _scan()
        d = _series.get(sid)
    return d or paths.data()


def series_dirs():
    _scan()
    return list(_series.values())


def series_file(sid):
    d = series_dir(sid)
    return d / SERIES_FILE if sid and d != paths.data() else None


def folder_name(name):
    """A project's name as a folder name Windows accepts."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name or "").strip(" .")[:80].strip(" .")
    return n or "未命名项目"


def _unique(parent, name):
    f = parent / name
    n = 2
    while f.exists() or f.name == LIBRARY_NAME:
        f = parent / f"{name} ({n})"
        n += 1
    return f


def new_series_dir(name):
    root = paths.data()
    root.mkdir(parents=True, exist_ok=True)
    d = _unique(root, folder_name(name))
    d.mkdir()
    return d


def remember_series(sid, d):
    with _lock:
        _series[sid] = d


def forget():
    """Folders were moved: look again, and drop what remembered the old paths."""
    _scan()
    import sys
    pipeline = sys.modules.get("dubduo.pipeline")
    if pipeline:  # home-page cards remember paths
        pipeline._cards.clear()


# ---------------------------------------------------------------- moving things

def _under(path, root):
    try:
        return Path(path).resolve().is_relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return False


def _moved(path, old, new):
    return str(Path(new) / Path(path).resolve().relative_to(Path(old).resolve()))


def rebase(old, new):
    """Paths stored in episodes that pointed into `old` now point into `new` (after a move)."""
    from .project import list_projects, update
    for x in list_projects():
        def fix(p):
            if p.source and _under(p.source, old):
                p.source = _moved(p.source, old, new)
            for e in p.exports:
                if _under(e["path"], old):
                    e["path"] = _moved(e["path"], old, new)
        try:
            update(x["id"], fix)
        except (OSError, ValueError):
            continue


def _move(src, dst):
    """Rename (same drive) or copy and delete (another drive). Raises OSError when a file is in use."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dst)
    except OSError:
        if Path(src).drive.lower() == Path(dst).drive.lower():
            raise  # same drive: a file is open (a player, a job); try again later
        shutil.copytree(src, dst) if Path(src).is_dir() else shutil.copy2(src, dst)
        shutil.rmtree(src) if Path(src).is_dir() else os.remove(src)


def _move_file_into(f, folder):
    """Move one file into `folder`, keeping its name (with (2) … if taken). Returns the new path."""
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / f.name
    n = 2
    while dst.exists():
        dst = folder / f"{f.stem} ({n}){f.suffix}"
        n += 1
    _move(f, dst)
    return dst


def place(pid, busy=lambda pid: False):
    """Move an episode into its project's folder (with its exports and its own download). False when it
    could not be moved now (busy, a file in use): it stays where it is and still works."""
    from .project import Project, list_projects, update
    cur = find(pid)
    if cur is None:
        return True
    p = Project.load(pid)
    target_parent = series_dir(p.series_id)
    if not p.series_id or target_parent == paths.data() or cur.parent == target_parent or busy(pid):
        return cur.parent == target_parent
    old_parent = cur.parent
    try:
        dst = _unique(target_parent, pid)
        _move(cur, dst)
    except OSError:
        return False
    forget()
    new_exports = target_parent / EXPORTS_NAME

    def fix(q):
        for e in q.exports:
            f = Path(e["path"])
            if f.is_file() and _under(f, old_parent / EXPORTS_NAME):
                try:
                    e["path"] = str(_move_file_into(f, new_exports))
                except OSError:
                    pass
    update(pid, fix)
    # its downloaded video: moved along unless another episode (still in the old project) uses it
    src = Path(Project.load(pid).source)
    if _under(src, old_parent / DOWNLOADS_NAME) and src.parent.parent == old_parent / DOWNLOADS_NAME:
        others = [x for x in list_projects() if x["id"] != pid and x.get("source") and Path(x["source"]).parent == src.parent]
        if not others and src.parent.exists():
            try:
                d = _unique(target_parent / DOWNLOADS_NAME, src.parent.name)
                _move(src.parent, d)
                update(pid, lambda q: setattr(q, "source", str(d / src.name)))
            except OSError:
                pass
    _drop_if_empty(old_parent)
    return True


def _drop_if_empty(d):
    """Remove a project folder left with nothing in it (empty 导出 / 下载 included)."""
    if d == paths.data() or not d.is_dir() or (d / SERIES_FILE).exists():
        return
    for sub in (EXPORTS_NAME, DOWNLOADS_NAME, LIBRARY_NAME):
        try:
            (d / sub).rmdir()
        except OSError:
            pass
    try:
        d.rmdir()
    except OSError:
        pass


def sync(busy=lambda pid: False, downloading=False):
    """Bring the folders in line with the data: every episode in its project's folder, every project
    folder named after its project. What cannot move now is left for the next sync."""
    from . import series as series_mod
    from .project import list_projects
    eps = list_projects()
    for x in eps:
        if x["series_id"]:
            place(x["id"], busy)
    for s in series_mod.all_series():
        d = series_dir(s.id)
        want = folder_name(s.name)
        if d == paths.data() or d.name == want or re.fullmatch(re.escape(want) + r" \(\d+\)", d.name):
            continue
        if downloading or any(busy(x["id"]) for x in eps if x["series_id"] == s.id):
            continue
        new = _unique(d.parent, want)
        try:
            _move(d, new)
        except OSError:
            continue
        forget()
        rebase(d, new)
    for d in list(paths.data().iterdir()) if paths.data().is_dir() else []:
        if d.is_dir() and d.name != LIBRARY_NAME and not (d / "project.json").exists():
            _drop_if_empty(d)


def move_data(new):
    """Move the data folder: every project, loose episode and the voice library go to `new`; files of the
    user's own in the old folder stay. The caller makes sure nothing is working. Returns the new folder."""
    old = paths.data()
    new = Path(new)
    if not new.is_absolute():
        raise ValueError("数据文件夹须为完整路径，例如 D:\\DubDuo。")
    if old.exists() and new.resolve() == old.resolve():
        return old
    if _under(new, old):
        raise ValueError("新位置不能在当前数据文件夹之内。")
    new.mkdir(parents=True, exist_ok=True)
    ours = [d for d in old.iterdir() if d.is_dir() and (d.name == LIBRARY_NAME or (d / SERIES_FILE).is_file() or (d / "project.json").is_file())] \
        if old.is_dir() else []
    for d in ours:
        if d.name == LIBRARY_NAME and (new / LIBRARY_NAME).exists():
            _merge(d, new / LIBRARY_NAME)
            continue
        dst = _unique(new, d.name) if d.name != LIBRARY_NAME else new / LIBRARY_NAME
        _move(d, dst)
        paths.set_data(new)
        rebase(d, dst)
        paths.set_data(old)
    paths.set_data(new)
    from . import settings
    settings.save({"data_dir": str(new)})
    forget()
    try:
        old.rmdir()  # nothing else in it
    except OSError:
        pass
    return new


def _merge(src, dst):
    for f in src.iterdir():
        t = dst / f.name
        if t.exists():
            if f.is_dir() and t.is_dir():
                _merge(f, t)
            continue
        _move(f, t)
    shutil.rmtree(src, ignore_errors=True)


# ---------------------------------------------------------------- the move to a data folder (once)

def _adopt_exports(old_folder, log=print):
    """Exported videos into the 导出 folder of their project. A video no longer at its recorded path (the
    user moved the export folder's files by hand) is looked for by name in the last export folder."""
    from .project import _summary, update
    for d in episode_dirs():
        # runs on every start: look first, and load and save an episode only when one of its videos must move.
        # Saving every episode each time made every card say "updated just now", re-sorted the home page and
        # threw away every cache keyed by the file's time (2026-11-10).
        try:
            f = d / "project.json"
            x = _summary(f, f.stat())
        except (OSError, ValueError, KeyError):
            continue
        target = series_dir(x["series_id"]) / EXPORTS_NAME
        def moves(e):
            f = Path(e)
            if not f.is_file() and (old_folder / f.name).is_file():
                f = old_folder / f.name
            return f.is_file() and not _under(f, target)
        if not any(moves(e) for e in x["export_paths"] if e):
            continue

        def fix(p):
            folder = series_dir(p.series_id) / EXPORTS_NAME
            for e in p.exports:
                f = Path(e["path"])
                if not f.is_file() and (old_folder / f.name).is_file():
                    f = old_folder / f.name
                if f.is_file() and not _under(f, folder):
                    try:
                        e["path"] = str(_move_file_into(f, folder))
                    except OSError as err:
                        log(f"export {f.name} not moved yet: {err}")
        try:
            update(d.name, fix)
        except (OSError, ValueError):
            continue


def migrate(log=print):
    """Move the work kept in <program>\\workspace (and exports in the old export folder) into the data folder.
    The data folder is the export folder the user had chosen, if any (their videos are already there),
    else the default (视频\\DubDuo). Safe to run again after an interruption: it goes on where it stopped."""
    from . import settings
    cfg = settings.load()
    legacy = [d for d in (paths.LEGACY_PROJECTS, paths.LEGACY_SERIES, paths.LEGACY_LIBRARY, paths.LEGACY_DOWNLOADS)
              if d.is_dir() and any(d.iterdir())]
    if cfg.get("data_dir") and not legacy:
        _adopt_exports(Path(cfg.get("export_dir") or paths.data()), log)
        _adopt_library(log)
        return
    if not cfg.get("data_dir"):
        root = Path(os.environ.get("DUBDUO_DATA") or (cfg.get("export_dir") if legacy else "") or paths.default_data())
        settings.save({"data_dir": str(root)})
        paths.set_data(root)
    if not legacy:
        return
    root = paths.data()
    root.mkdir(parents=True, exist_ok=True)
    log(f"moving the work to the data folder {root}")
    # projects (series): a folder each, named after it
    for f in sorted(paths.LEGACY_SERIES.glob("*.json")) if paths.LEGACY_SERIES.is_dir() else []:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if series_dir(d.get("id", "")) == root:
            new = new_series_dir(d.get("name", ""))
            (new / SERIES_FILE).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            remember_series(d["id"], new)
        f.unlink()
    # episodes, into their project's folder
    for d in sorted(paths.LEGACY_PROJECTS.glob("*/")) if paths.LEGACY_PROJECTS.is_dir() else []:
        if not (d / "project.json").is_file():
            continue
        try:
            sid = json.loads((d / "project.json").read_text(encoding="utf-8")).get("series_id", "")
            _move(d, _unique(series_dir(sid), d.name))
        except (OSError, ValueError) as e:
            log(f"episode {d.name} not moved yet: {e}")
    forget()
    # the voice library
    shared = root / LIBRARY_NAME  # voicelib.adopt_shared() below hands it out to the projects
    if paths.LEGACY_LIBRARY.is_dir():
        _merge(paths.LEGACY_LIBRARY, shared) if shared.exists() else _move(paths.LEGACY_LIBRARY, shared)
    # downloaded videos: into the 下载 folder of the project of the episode that uses them. Episodes are read
    # straight from their files (an episode list that skipped one must not orphan its video); one nobody
    # uses goes to the data folder's own 下载, where download.tidy() removes it after a day
    from .project import update
    eps = []
    for e in episode_dirs():
        try:
            eps.append(json.loads((e / "project.json").read_text(encoding="utf-8")) | {"id": e.name})
        except (OSError, ValueError):
            continue
    for d in sorted(paths.LEGACY_DOWNLOADS.glob("*/")) if paths.LEGACY_DOWNLOADS.is_dir() else []:
        users = [x for x in eps if x.get("source") and _under(x["source"], d)]
        dst = _unique(series_dir(users[0].get("series_id", "") if users else "") / DOWNLOADS_NAME, d.name)
        try:
            _move(d, dst)
        except OSError as e:
            log(f"download {d.name} not moved yet: {e}")
            continue
        for x in users:
            update(x["id"], lambda p: setattr(p, "source", _moved(p.source, d, dst)))
    _adopt_exports(Path(cfg.get("export_dir") or root), log)
    for d in (paths.LEGACY_PROJECTS, paths.LEGACY_SERIES, paths.LEGACY_LIBRARY, paths.LEGACY_DOWNLOADS):
        try:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass
    forget()
    _adopt_library(log)
    log("data folder ready")


def _adopt_library(log=print):
    """The voice library shared by every project (<data>/声音库) into each project's own folder."""
    if (paths.data() / LIBRARY_NAME / "characters.json").is_file():
        from . import series, voicelib
        series.adopt_loose()  # an entry learned from an episode without a project goes with that episode
        voicelib.adopt_shared(log)
