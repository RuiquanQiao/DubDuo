"""Stage 1: split the soundtrack into dialogue (vocals) and everything else (music + effects)."""
import logging
from pathlib import Path

from . import models, paths


def run(audio_wav: Path, out_dir: Path, model_name: str, overlap: int = 2, log=print):
    """Writes into a scratch folder and moves bgm.wav, then vocals.wav, into place: vocals.wav existing
    means separation finished (an interrupted run must not look done)."""
    import os
    import shutil

    from audio_separator.separator import Separator
    work = out_dir / "separate.part"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()

    def load():
        sep = Separator(
            log_level=logging.WARNING,
            model_file_dir=str(paths.CACHE / "separator_models"),
            output_dir=str(work),
            output_format="WAV",
            mdxc_params={"segment_size": 256, "override_model_segment_size": False, "batch_size": 1, "overlap": overlap, "pitch_shift": 0},
        )
        sep.load_model(model_filename=model_name)
        return sep

    sep = models.get(f"sep:{model_name}", load)
    sep.output_dir = str(work)  # a cached separator still points at the previous episode's folder
    if getattr(sep, "model_instance", None) is not None:
        sep.model_instance.output_dir = str(work)
    log("分离人声与背景音乐…")
    sep.separate(str(audio_wav), custom_output_names={"Vocals": "vocals", "Instrumental": "bgm"})
    for name in ("bgm", "vocals"):
        os.replace(work / f"{name}.wav", out_dir / f"{name}.wav")
    shutil.rmtree(work, ignore_errors=True)
    return out_dir / "vocals.wav", out_dir / "bgm.wav"
