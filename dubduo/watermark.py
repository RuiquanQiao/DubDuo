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


CHUNK = 30.0  # seconds: a whole episode in one pass took ~8 min on the CPU; chunks on the GPU take seconds


def apply(wav, sr):
    """Add the watermark (computed at 16 kHz, upsampled and added back at the original rate), chunk by
    chunk. Silent stretches of the dub track (no English line) carry nothing to mark and are skipped."""
    import librosa

    from . import analysis
    if len(wav) < sr // 4:
        return wav
    out = np.asarray(wav, dtype=np.float32).copy()
    step = int(CHUNK * sr)
    at = [a for a in range(0, len(out), step) if len(out[a:a + step]) >= sr // 4 and np.any(np.abs(out[a:a + step]) > 1e-4)]
    x16 = [librosa.resample(out[a:a + step], orig_sr=sr, target_sr=WM_SR) for a in at]
    for a, wm in zip(at, analysis.run("mark", x16, WM_SR)):
        part = out[a:a + step]
        wm = librosa.resample(wm.astype(np.float32), orig_sr=WM_SR, target_sr=sr)[: len(part)]
        out[a:a + len(wm)] += wm * _active(part, sr)[: len(wm)]
    if _gen is not None:
        import torch
        _gen.to("cpu")
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    return out


def measure(x16):
    """What to add to 16 kHz sound to mark it."""
    import torch
    gen, _ = _load()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    with torch.no_grad():
        return gen.to(dev).get_watermark(torch.from_numpy(np.ascontiguousarray(x16, dtype=np.float32))[None, None].to(dev), WM_SR)[0, 0].float().cpu().numpy()


def _active(x, sr, pad=0.1):
    """1 where the English take is sounding (± pad, with soft edges), 0 elsewhere: the mark goes on the
    dubbed speech only, so music and kept-original passages stay identical to the source."""
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    k = max(int(pad * sr), 1)
    on = maximum_filter1d((np.abs(x) > 1e-4).astype(np.float32), size=2 * k)
    ramp = uniform_filter1d(on, size=k)
    return np.clip(ramp, 0.0, 1.0)


def detect(wav, sr):
    """Probability (0–1) that the audio carries the DubDuo/AudioSeal watermark."""
    import librosa
    import torch
    _, det = _load()
    x16 = librosa.resample(np.asarray(wav, dtype=np.float32), orig_sr=sr, target_sr=WM_SR)
    with torch.no_grad():
        p, _ = det.detect_watermark(torch.from_numpy(x16)[None, None], WM_SR)
    return float(p)
