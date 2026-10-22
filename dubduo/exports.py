"""Exported videos: where they go, what they are called, whether they still match the episode.

- Where: the 导出 folder of the episode's project, in the data folder (layout.py). An exported video is
  the user's finished product, not a working file: it is kept apart from the working files, never
  tidied away, and stays when its episode is deleted.
- Which: each export is recorded in the episode (Project.exports: kind, path, when, signature), so a
  moved folder still finds the earlier ones (layout.py rewrites the paths), and an export that is current is opened
  instead of being made again.
- Current: the signature covers everything that goes into the video (the dub track, the subtitle
  text, character names). Any change to those makes the export out of date.

Episodes exported before 2026-10-20 kept their videos in <episode>/export/; migrate() moves them to the
export folder once (with the subtitle files the MKV already contains removed).
"""
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from . import paths, subtitles

KINDS = {"mkv": "MKV", "mp4": "MP4"}


def folder(p):
    """The episode's project's 导出 folder."""
    from . import layout
    return layout.series_dir(p.series_id) / paths.EXPORTS_NAME


def tag(p):
    """「[英文配音]」, 「[中文配音]」 …: the dub language in the file name."""
    from . import langs
    return f"[{langs.written(p.tgt_lang)}配音]"


def file_name(p, kind):
    """The episode's own name, readable in a file list: 「<name> [英文配音].mkv」."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", p.name).strip(" .") or p.id
    return f"{name[:150]} {tag(p)}.{kind}"


def target(p, kind):
    """Where a new export of this kind goes. The previous export of the same kind is replaced; a file of
    the same name that is not ours is never overwritten."""
    d = folder(p)
    ours = {Path(e["path"]) for e in p.exports}
    f = d / file_name(p, kind)
    n = 2
    while f.exists() and f not in ours:
        f = d / file_name(p, kind).replace(f" {tag(p)}", f" {tag(p)} ({n})")
        n += 1
    return f


def signature(p):
    """Changes whenever the exported video would come out different."""
    data = [p.edited_at, p.clip_start, p.clip_dur,
            [(a, b, t, sp) for kind in ("tgt", "src") for a, b, t, sp in subtitles.events(p, kind)],
            [(c.id, c.name) for c in p.characters]]
    return hashlib.sha1(json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:16]


def record(p, kind, path, sig, at):
    """Remember an export (p is changed in place: call inside project.update). A previous export of the
    same kind is replaced, and its file removed when it was somewhere else."""
    for e in [e for e in p.exports if e["kind"] == kind]:
        if Path(e["path"]) != Path(path):
            Path(e["path"]).unlink(missing_ok=True)
        p.exports.remove(e)
    p.exports.append({"kind": kind, "path": str(path), "at": at, "sig": sig})


def status(p, sig=None):
    """The episode's exported videos that still exist: [{kind, path, name, size, at, current}], newest first."""
    out = []
    for e in p.exports:
        f = Path(e["path"])
        if not f.is_file():
            continue  # deleted or moved by the user
        if sig is None and e.get("sig"):
            sig = signature(p)
        # exports from before signatures: current when nothing affecting the dub track changed since
        current = e["sig"] == sig if e.get("sig") else p.edited_at <= e["at"]
        out.append({"kind": e["kind"], "path": str(f), "name": f.name, "size": f.stat().st_size, "at": e["at"], "current": current})
    return sorted(out, key=lambda x: -x["at"])


def tidy():
    """Half-written videos left in the 导出 folders by a crash or a closed window (ours only, by name)."""
    import time
    from . import layout
    for d in layout.series_dirs():
        for f in (d / paths.EXPORTS_NAME).glob("* [[]*配音]*.part.*"):
            if time.time() - f.stat().st_mtime > 3600:
                f.unlink(missing_ok=True)


def migrate(project_dir, log=print):
    """Move the videos of an old <episode>/export/ folder to the export folder and record them; remove
    the subtitle files beside them (the MKV contains them). A video open in a player is left for next time."""
    from .project import update
    old = Path(project_dir) / "export"
    if not old.is_dir():
        return
    pid = Path(project_dir).name
    for f in sorted(old.iterdir()):
        kind = f.suffix[1:].lower()
        if kind not in KINDS or ".part." in f.name:
            continue
        at = f.stat().st_mtime

        def move(p, f=f, kind=kind, at=at):
            dst = target(p, kind)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dst))
            os.utime(dst, (at, at))
            p.exports = [e for e in p.exports if e["kind"] != kind] + [{"kind": kind, "path": str(dst), "at": at, "sig": None}]
            log(f"export moved: {f.name} -> {dst}")
        try:
            update(pid, move)
        except OSError as e:
            log(f"export not moved yet ({f.name}): {e}")
    if not any(f.suffix[1:].lower() in KINDS and ".part." not in f.name for f in old.iterdir()):
        shutil.rmtree(old, ignore_errors=True)
