"""The small measurements on sound and picture, here or in the cloud, whichever 设置 › 处理位置 says.

Each is a function of one clip. Together they are most of what a computer still had to do when every model was in the
cloud: finding heads in the picture alone kept all processor cores at work for 8 minutes of a 12-minute video (2026-12-30).
run() is the only way in; the same code (here()) runs on this computer and in the cloud's machine (cloud_app.tools).
"""
import copy
import hashlib
import threading

import numpy as np

RATE = {"voiceprint": 16000, "prosody": 16000, "emotion": 16000, "take": 16000, "mark": 16000}   # what each listens to; less to send
GPU = {"speech", "mark"}      # worth a graphics card; the others run on processors
BATCH = {"voiceprint": 16, "prosody": 16, "emotion": 16, "mark": 24, "read": 8}   # clips per machine and call; else 1


def _one(what, clip, sr):
    if what == "voiceprint":
        from . import voiceprint
        return voiceprint.measure(clip, sr)
    if what == "prosody":
        from . import prosody
        return prosody.measure(clip, sr)
    if what == "take":  # what a new take is judged by, in one trip
        from . import prosody, voiceprint
        return voiceprint.measure(clip, sr), prosody.measure(clip, sr)
    if what == "emotion":
        from . import emotion
        return emotion.measure(clip, sr)
    if what == "mark":
        from . import watermark
        return watermark.measure(clip)
    if what == "speech":
        from . import dialogue
        return dialogue.speech(clip, sr)
    if what == "read":
        from . import proofread
        return proofread.read(clip)
    if what == "heads":
        from . import mouth
        return mouth.heads(clip)
    raise KeyError(what)


def here(what, clips, sr, progress=None):
    from . import control
    out = []
    for i, c in enumerate(clips):
        control.check()
        out.append(_one(what, c, sr))
        if progress:
            progress((i + 1) / len(clips))
    return out


# What was measured since the program started, and how much of it is kept: several steps ask for the same lines, and an
# export after the dub track, or after one line was changed, marks the same half minutes of sound again.
KEEP = {"voiceprint": 20000, "prosody": 20000, "mark": 60}
_lock = threading.Lock()
_known = {what: {} for what in KEEP}


def run(what, clips, sr=0, progress=None):
    """One result per clip, in order. clips: mono or stereo float32 at sr, or bytes (a picture, a video)."""
    clips = list(clips)
    if what not in KEEP:
        return _run(what, clips, sr, progress)
    known = _known[what]
    keys = [(sr, hashlib.sha1(np.ascontiguousarray(c).tobytes()).digest()) for c in clips]
    have = {k: known[k] for k in keys if k in known}
    new = {k: c for k, c in zip(keys, clips) if k not in have}
    have.update(zip(new, _run(what, list(new.values()), sr, progress)))
    with _lock:
        known.update((k, have[k]) for k in new)
        for k in list(known)[:max(len(known) - KEEP[what], 0)]:
            del known[k]
    return [copy.copy(have[k]) for k in keys]


def _run(what, clips, sr, progress):
    from . import cloud
    if not clips:
        return []
    if not cloud.on():
        return here(what, clips, sr, progress)
    to = RATE.get(what, sr)
    if sr and to != sr:
        import librosa
        clips, sr = [librosa.resample(np.asarray(c, dtype=np.float32), orig_sr=sr, target_sr=to) for c in clips], to
    return cloud.tools(what, clips, sr, BATCH.get(what, 1), progress)
