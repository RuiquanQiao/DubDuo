"""Inaudible AI watermark (Meta AudioSeal) on every generated take.

It marks DubDuo output as synthetic so it can be identified later (China's AIGC labelling rules,
YouTube's synthetic-content policy). It is on by default; open-source users can switch it off in
settings, which is their call and their responsibility.
"""
import numpy as np

from . import paths  # noqa: F401  (sets AUDIOSEAL_CACHE_DIR)

WM_SR = 16000
_gen = None
_det = None


def _load():
    global _gen, _det
    if _gen is None:
        import torch  # noqa: F401
        from audioseal import AudioSeal
        _gen = AudioSeal.load_generator("audioseal_wm_16bits")
        _det = AudioSeal.load_detector("audioseal_detector_16bits")
    return _gen, _det


def apply(wav, sr):
    """Add the watermark (computed at 16 kHz, upsampled and added back at the original rate)."""
    import librosa
    import torch
    if len(wav) < sr // 4:
        return wav
    gen, _ = _load()
    x16 = librosa.resample(np.asarray(wav, dtype=np.float32), orig_sr=sr, target_sr=WM_SR)
    with torch.no_grad():
        wm = gen.get_watermark(torch.from_numpy(x16)[None, None], WM_SR)[0, 0].numpy()
    wm = librosa.resample(wm, orig_sr=WM_SR, target_sr=sr)[: len(wav)]
    out = np.asarray(wav, dtype=np.float32).copy()
    out[: len(wm)] += wm
    return out


def detect(wav, sr):
    """Probability (0–1) that the audio carries the DubDuo/AudioSeal watermark."""
    import librosa
    import torch
    _, det = _load()
    x16 = librosa.resample(np.asarray(wav, dtype=np.float32), orig_sr=sr, target_sr=WM_SR)
    with torch.no_grad():
        p, _ = det.detect_watermark(torch.from_numpy(x16)[None, None], WM_SR)
    return float(p)
