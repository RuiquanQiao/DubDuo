"""Disk space. A whole episode needs gigabytes; nothing the user did not ask for may pile up.

What an episode keeps (everything else is removed by tidy()):
- project.json and the small analysis files (curves, embeddings, mouth, peaks, vocals.scale): the work itself
- audio.flac   the original soundtrack (the dub track is built on it)          ~110 MB / 24 min
- vocals.flac  the separated voices (removing the Japanese, voice references)  ~60 MB
- video.mp4    the editor's preview video; audio.m4a / dub.m4a for playback
- songsep.npz  speech separated from songs (float16, compressed)
- takes/       the generated takes still listed in project.json (at most 8 per line) or in a saved undo step
- history/     the last 80 undo / redo steps of the editor, gzip-compressed (history.py)   ~10 MB at most
Exported videos are not here: they go to the project's 导出 folder (exports.py), and are never tidied.

Removed or never written:
- the music stem (bgm): the dub track starts from the original soundtrack; only its waveform is kept
- dub.wav and render.part/ (the subtitle files muxed into an export): made for each export, deleted right after
- unused previews (vocals.m4a, bgm.m4a), leftovers of interrupted writes (*.part.*), take files no
  longer listed (beyond the last 8 versions of a line, deleted lines)
Episodes from before this (WAV stems) are converted to FLAC when idle: lossless, about half the size.

All work on an episode holds LOCK, as do the jobs (pipeline._work): a file is never converted or removed
while a job reads it.
"""
import os
import shutil
import threading
import time
from pathlib import Path

from . import media, paths

LOCK = threading.RLock()
UNUSED = ("vocals.m4a", "bgm.m4a")
ORPHAN_AGE = 24 * 3600   # a take file not listed for this long is not part of an edit in progress
LOG_MAX = 5 * 2 ** 20


def tidy(project_dir, busy=False):
    """Remove the waste of one episode folder; convert WAV stems to FLAC. busy: a job is queued or running
    for it (only what no job can be using is touched then). Returns bytes freed."""
    d = Path(project_dir)
    if not (d / "project.json").exists():
        return 0
    before = _size(d)
    with LOCK:
        now = time.time()
        # half-written files: left behind by a crash or a closed window (a young one may be a write in progress)
        for f in list(d.glob("*.part.*")) + list(d.glob("*.tmp")):
            if now - f.stat().st_mtime > 3600:
                _rm(f)
        for n in UNUSED:
            _rm(d / n)
        if not busy:
            shutil.rmtree(d / "separate.part", ignore_errors=True)
            shutil.rmtree(d / "render.part", ignore_errors=True)
            _rm(d / "dub.wav")
            bgm = d / "bgm.wav"
            if bgm.exists():
                media.peaks(bgm)  # the timeline still draws it
                _rm(bgm)
            for name in ("audio", "vocals"):
                _to_flac(d, name)
            _songsep(d)
            _orphan_takes(d)
            _rescaled(d)
    return max(before - _size(d), 0)


def _rescaled(d):
    """Episodes mixed before the dialogue stem was subtracted at its true level (separate.scale, 2026-10-23):
    where the stem had been written quieter, part of the original voice is still in the dub track and in
    the exported video. Measured once; such an episode counts as changed, so the editor offers to rebuild the
    dub track and the home page shows the export as needing a new one; the server rebuilds the dub track
    itself right after (stale_mix)."""
    import json
    import time

    from . import separate
    from .project import update
    if (d / "vocals.scale.json").exists() or not media.stem(d, "vocals").exists():
        return
    mixed = json.loads((d / "project.json").read_text(encoding="utf-8")).get("mixed_at", 0)
    if separate.scale(d) > 1.001 and mixed:
        update(d.name, lambda p: setattr(p, "edited_at", time.time()))


def stale_mix(d):
    """The dub track was built before the stem's true level was measured, and the stem had been lowered:
    it still holds part of the original voice. Rebuilding it takes seconds and changes nothing the user made."""
    import json
    c = d / "vocals.scale.json"
    try:
        k = json.loads(c.read_text())["scale"]
        mixed = json.loads((d / "project.json").read_text(encoding="utf-8")).get("mixed_at", 0)
    except (OSError, ValueError, KeyError):
        return False
    return k > 1.001 and 0 < mixed < c.stat().st_mtime and (d / "dub.m4a").exists()


def newer_takes(d):
    """Lines were voiced again after the dub track was built (up to 0.2.0 the track was not rebuilt then): playing the
    episode still gives the old voices."""
    import json
    try:
        p = json.loads((d / "project.json").read_text(encoding="utf-8"))
        mixed = p.get("mixed_at", 0)
        if not 0 < mixed < p.get("edited_at", 0):
            return False
        files = [t["file"] for s in p["segments"] for t in s.get("takes", []) if t["id"] == s.get("take_id")]
        return sum((d / f).exists() and (d / f).stat().st_mtime > mixed for f in files) > 1  # one line: the user is at work on it
    except (OSError, ValueError, KeyError):
        return False


def tidy_all(active=lambda pid: False, log=print):
    """Every episode, then the app's own caches. Run in the background at start-up."""
    freed = 0
    from . import layout
    for d in sorted(layout.episode_dirs()):
        try:
            freed += tidy(d, busy=active(d.name))
        except Exception as e:  # one episode must not stop the rest
            log(f"tidy {d.name}: {e}")
    _prune(paths.CACHE / "preview", 30 * 86400)
    if freed > 2 ** 20:
        log(f"storage: freed {freed / 2 ** 20:.0f} MB")
    return freed


def rotate_log(f):
    """Keep the log under LOG_MAX: the previous one is kept as .1, older ones are dropped."""
    f = Path(f)
    if f.exists() and f.stat().st_size > LOG_MAX:
        os.replace(f, f.with_suffix(f.suffix + ".1"))


# ---------------------------------------------------------------- disk use, models

def usage():
    """{free, total, episodes, models: [...]}: bytes, for the settings page."""
    from . import download, layout
    root = paths.data()
    du = shutil.disk_usage(root if root.exists() else paths.ROOT)
    episodes = sum(_size(d) for d in layout.episode_dirs())
    exported = sum(_size(d / paths.EXPORTS_NAME) for d in layout.series_dirs() if (d / paths.EXPORTS_NAME).is_dir())
    return {"free": du.free, "total": du.total, "episodes": episodes, "models": models(), "data": str(root),
            "downloads": download.size(), "exports": exported}


def _in_use():
    from . import settings
    cfg = settings.load()
    return {cfg["asr"]["model"], cfg["tts"]["model"], "openai/whisper-small.en", cfg["asr"]["multi"], "Wespeaker/wespeaker-voxceleb-resnet293-LM",
            "deepghs/anime_face_detection", "deepghs/anime_head_detection"}


def models():
    """Downloaded Hugging Face models: [{id, size, use}] with use = "in_use" (needed by the current
    settings), "optional" (a choice in the settings, downloaded again when chosen) or "unused"."""
    from . import settings
    hub = paths.MODELS / "hf" / "hub"
    used, optional = _in_use(), {k for k, m in settings.TTS_MODELS.items() if m["local"]}
    out = []
    for d in sorted(hub.glob("models--*")) if hub.exists() else []:
        mid = d.name[len("models--"):].replace("--", "/")
        out.append({"id": mid, "size": _size(d), "use": "in_use" if mid in used else "optional" if mid in optional else "unused"})
    return out


def delete_model(mid):
    """Remove a downloaded model that the current settings do not use. Returns bytes freed."""
    if mid in _in_use():
        raise ValueError("当前设置正在使用此模型，不能删除。")
    d = paths.MODELS / "hf" / "hub" / ("models--" + mid.replace("/", "--"))
    if not d.exists():
        return 0
    n = _size(d)
    shutil.rmtree(d)
    return n


# ---------------------------------------------------------------- helpers

def _size(p):
    p = Path(p)
    if p.is_file():
        return p.stat().st_size
    total = 0
    for root, _, files in os.walk(p):
        for n in files:
            f = os.path.join(root, n)
            try:
                if not os.path.islink(f):  # the model cache links each snapshot file to its blob
                    total += os.path.getsize(f)
            except OSError:
                pass
    return total


def _rm(f):
    try:
        Path(f).unlink(missing_ok=True)
    except OSError:
        pass  # open elsewhere (being played): next time


def _to_flac(d, name):
    w, f = d / f"{name}.wav", d / f"{name}.flac"
    if not w.exists():
        return
    if not f.exists():
        media._run_to(["ffmpeg", "-v", "error", "-y", "-i", str(w), "-c:a", "flac"], f)
        # peaks caches are dated by their audio: keep them valid (the samples are identical)
        for c in d.glob(f"{name}.peaks*.json"):
            os.utime(c)
    _rm(w)


def _songsep(d):
    """songsep.npz from before float16 + compression: about a third of the size, same sound."""
    import numpy as np
    f = d / "songsep.npz"
    if not f.exists():
        return
    with np.load(f) as z:
        if not z.files or z[z.files[0]].dtype == np.float16:
            return
        data = {k: z[k].astype(np.float16) for k in z.files}
    tmp = d / "songsep.part.npz"
    np.savez_compressed(tmp, **data)
    os.replace(tmp, f)


def _orphan_takes(d):
    import json
    t = d / "takes"
    if not t.exists():
        return
    p = json.loads((d / "project.json").read_text(encoding="utf-8"))
    listed = {Path(k["file"]).name for s in p.get("segments", []) for k in s.get("takes", [])}
    from . import history
    listed |= history.take_files(d)  # undoing 删除台词 brings the line back with its voice
    now = time.time()
    for f in t.iterdir():
        if f.is_file() and f.name not in listed and now - f.stat().st_mtime > ORPHAN_AGE:
            _rm(f)


def _prune(d, age):
    d = Path(d)
    if not d.exists():
        return
    now = time.time()
    for f in d.rglob("*"):
        if f.is_file() and now - f.stat().st_mtime > age:
            _rm(f)
