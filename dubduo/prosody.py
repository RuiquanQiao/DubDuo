"""How a line is delivered, measured from the audio: pitch, pitch movement, brightness, loudness.

Used to check whether a dubbed take carries the same emotion as the original line. The cloned voice
and the original are "the same voice", so a shout in Japanese and a shout in English both sit higher
and brighter than that character's calm lines. Comparing each line to its character's own average
(not across characters) keeps a deep-voiced character's shout from looking calm.

    pitch    median F0, semitones above 55 Hz
    range    F0 spread (p90 − p10), semitones; flat = monotone, wide = animated
    bright   median spectral centroid, octaves above 500 Hz; shouting / tension pushes it up
    loud     RMS of the voiced part, dB (only meaningful within one recording)
"""
import numpy as np

from .media import SR

FS = 16000


def features(wav, sr=SR):
    import librosa
    x = np.asarray(wav, dtype=np.float32)
    if sr != FS:
        x = librosa.resample(x, orig_sr=sr, target_sr=FS)
    if len(x) < FS * 0.25 or np.max(np.abs(x)) < 1e-4:
        return None
    f0, voiced, _ = librosa.pyin(x, fmin=65, fmax=900, sr=FS, frame_length=1024, hop_length=320)
    f0 = f0[voiced & np.isfinite(f0)]
    cen = librosa.feature.spectral_centroid(y=x, sr=FS, n_fft=1024, hop_length=320)[0]
    rms = librosa.feature.rms(y=x, frame_length=1024, hop_length=320)[0]
    on = rms > max(rms.max() * 0.1, 1e-4)
    if len(f0) < 3 or not on.any():
        return None
    st = 12 * np.log2(f0 / 55.0)
    return {
        "pitch": round(float(np.median(st)), 2),
        "range": round(float(np.percentile(st, 90) - np.percentile(st, 10)), 2),
        "bright": round(float(np.log2(np.median(cen[on]) / 500.0)), 3),
        "loud": round(float(20 * np.log10(np.sqrt(np.mean(rms[on] ** 2)) + 1e-9)), 2),
    }


KEYS = ("pitch", "range", "bright")
# how much of each feature counts as "one unit" of difference (≈ a clearly audible change)
SCALE = {"pitch": 2.0, "range": 3.0, "bright": 0.25}


def baseline(feats):
    """Average delivery of one character (list of feature dicts) → dict, or None if too few lines."""
    feats = [f for f in feats if f]
    if len(feats) < 3:
        return None
    return {k: float(np.median([f[k] for f in feats])) for k in KEYS}


def relative(f, base):
    """Feature deltas of one line against its character's baseline, in 'audible units'."""
    if not f or not base:
        return None
    return {k: (f[k] - base[k]) / SCALE[k] for k in KEYS}


def arousal(rel):
    """One number for 'how worked up': higher, wider and brighter than usual → positive."""
    if not rel:
        return None
    return round(0.45 * rel["pitch"] + 0.25 * rel["range"] + 0.30 * rel["bright"], 2)


def distance(orig_rel, take_rel):
    """How differently the take is delivered from the original, in audible units (0 = same)."""
    if not orig_rel or not take_rel:
        return None
    return round(float(np.sqrt(np.mean([(orig_rel[k] - take_rel[k]) ** 2 for k in KEYS]))), 2)
