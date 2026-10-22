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
            model_file_dir=str(paths.CACHE / "separator_models"),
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
    return out_dir / "vocals.flac"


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
