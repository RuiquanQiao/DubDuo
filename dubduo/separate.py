"""Stage 1: split the soundtrack into dialogue (vocals) and everything else (music + effects)."""
import logging
import sys
from contextlib import contextmanager
from pathlib import Path

from . import models, paths


def run(audio_wav: Path, out_dir: Path, model_name: str, overlap: int = 2, log=print):
    """Writes into a scratch folder and moves vocals.flac into place last: it existing means separation
    finished (an interrupted run must not look done). The music stem is not needed for dubbing (the dub
    track starts from the original soundtrack, mix.py); it is kept only as the timeline's waveform."""
    import os
    import shutil

    from audio_separator.separator import Separator

    from . import media
    work = out_dir / "separate.part"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()

    def load():
        sep = Separator(
            log_level=logging.WARNING,
            model_file_dir=str(paths.MODELS / "separator_models"),
            output_dir=str(work),
            output_format="FLAC",
            mdxc_params={"segment_size": 256, "override_model_segment_size": False, "batch_size": 1, "overlap": overlap, "pitch_shift": 0},
        )
        sep.load_model(model_filename=model_name)
        return sep

    sep = models.get(f"sep:{model_name}", load)
    sep.output_dir = str(work)  # a cached separator still points at the previous episode's folder
    if getattr(sep, "model_instance", None) is not None:
        sep.model_instance.output_dir = str(work)
        sep.model_instance.output_format = "FLAC"
    log("分离人声与背景音乐…")
    with _stoppable():
        sep.separate(str(audio_wav), custom_output_names={"Vocals": "vocals", "Instrumental": "bgm"})
    media.peaks(work / "bgm.flac", cache=out_dir / "bgm.peaks50.json")
    os.replace(work / "vocals.flac", out_dir / "vocals.flac")
    shutil.rmtree(work, ignore_errors=True)
    scale(out_dir)
    return out_dir / "vocals.flac"


def scale(d):
    """How much louder the voice is in the original soundtrack than in the dialogue stem.

    audio-separator lowers every stem whose peak passes 0.9 to that peak (normalization_threshold), one factor
    for the whole file. Subtracting the stem as written then leaves part of the voice in the dub track:
    中国就业博主 (a man talking close to the microphone) had its voice 1.128× louder than the stem, 11 % of the
    Chinese was left under the English, and speech recognition still read it word for word. The factor is
    the least-squares fit of the stem to the soundtrack over the whole file (the music is uncorrelated with the
    voice; JJK S2E03, never lowered: 1.006). The library never raises a stem, so it is at least 1.
    Measured once per stem and kept next to it."""
    import json

    import numpy as np
    import soundfile as sf

    from . import media
    d = Path(d)
    v, a = media.stem(d, "vocals"), media.stem(d, "audio")
    if not (v.exists() and a.exists()):
        return 1.0
    cache = d / "vocals.scale.json"
    try:
        c = json.loads(cache.read_text())
        if c.get("mtime") == v.stat().st_mtime:
            return c["scale"]
    except (OSError, ValueError, KeyError):
        pass
    num = den = 0.0
    with sf.SoundFile(str(a)) as fa, sf.SoundFile(str(v)) as fv:
        while True:
            x, y = fa.read(media.SR * 60, dtype="float32", always_2d=True), fv.read(media.SR * 60, dtype="float32", always_2d=True)
            n = min(len(x), len(y))
            if not n:
                break
            if x.shape[1] != y.shape[1]:
                x, y = x[:n].mean(axis=1, keepdims=True), y[:n].mean(axis=1, keepdims=True)
            num += float(np.sum(x[:n] * y[:n]))
            den += float(np.sum(y[:n] * y[:n]))
    k = round(min(max(num / den, 1.0), 2.0), 4) if den > 0 else 1.0
    media.write_atomic(cache, json.dumps({"scale": k, "mtime": v.stat().st_mtime}).encode())
    return k


@contextmanager
def _stoppable():
    """audio-separator runs each chunk of the track through tqdm: the job is paused or stopped between two
    chunks (a few seconds)."""
    import tqdm as tq

    from . import control
    mods = [m for m in (sys.modules.get("audio_separator.separator.architectures." + n) for n in ("mdxc_separator", "mdx_separator", "vr_separator"))
            if m is not None and getattr(m, "tqdm", None) is not None]
    check = control.current()

    def wrapped(it=None, *a, **k):
        for x in tq.tqdm(it, *a, disable=True, **k):
            if check:
                check()
            yield x
    old = [(m, m.tqdm) for m in mods]
    for m in mods:
        m.tqdm = wrapped
    try:
        yield
    finally:
        for m, f in old:
            m.tqdm = f
