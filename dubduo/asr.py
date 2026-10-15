"""Stage 2: find spoken lines (VAD) and transcribe them (anime-whisper).

Lines can also be imported from an existing Japanese subtitle file; then only the timing is
tightened against the vocals and no ASR runs.
"""
import math
import re

import numpy as np
import torch

from . import models
from .media import SR

ASR_SR = 16000


def _vad(vocals_16k):
    from silero_vad import get_speech_timestamps, load_silero_vad
    vad = load_silero_vad()
    return get_speech_timestamps(
        torch.from_numpy(vocals_16k), vad, sampling_rate=ASR_SR, threshold=0.45,
        min_speech_duration_ms=200, min_silence_duration_ms=280, speech_pad_ms=60, return_seconds=True,
    )


HOP = 0.02  # loudness frames


def loudness(x, sr=ASR_SR):
    """Frame loudness (dB) of the separated dialogue stem and the level above which it is a voice."""
    import librosa
    db = 20 * np.log10(librosa.feature.rms(y=x, frame_length=int(2 * HOP * sr), hop_length=int(HOP * sr), center=False)[0] + 1e-9)
    loud = db[db > -70]
    ref = float(np.percentile(loud, 95)) if len(loud) else -20.0
    return db, max(ref - 26.0, -50.0)


def voiced_regions(db, thr, min_len=0.35, bridge=0.24):
    """Stretches where the dialogue stem is clearly audible. The speech detector (VAD) misses loud,
    excited speech over music (shouting, laughing on a beach with music: JJK S2E03 lost a 6 s line), but
    after separation the stem only holds voices, so its loudness is a reliable second opinion."""
    on = db > thr
    out, i, n, k = [], 0, len(on), int(bridge / HOP)
    while i < n:
        if not on[i]:
            i += 1
            continue
        j = i
        while j < n and (on[j] or on[j:j + k].any()):
            j += 1
        if (j - i) * HOP >= min_len:
            out.append((i * HOP, j * HOP))
        i = j
    return out


def _union(a, b):
    out = []
    for s, e in sorted(a + b):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def find_lines(vocals, max_len=9.0, min_gap=0.28):
    """Speech regions → dialogue lines. Splits long regions at their quietest point.
    VAD regions are joined with the stem's loud regions: that catches speech the VAD misses and keeps
    each line until the voice actually stops (VAD often ends a line 0.2–0.6 s early; the rest of the
    Japanese then stays audible after the English line ends)."""
    import librosa
    v16 = librosa.resample(vocals, orig_sr=SR, target_sr=ASR_SR)
    db, thr = loudness(v16)
    regions = _union([(r["start"], r["end"]) for r in _vad(v16)], voiced_regions(db, thr))
    lines = []
    for a, b in regions:
        if lines and a - lines[-1][1] < min_gap and b - lines[-1][0] <= max_len:
            lines[-1] = (lines[-1][0], b)
        else:
            lines.append((a, b))
    out = []
    for a, b in lines:
        stack = [(a, b)]
        while stack:
            s, e = stack.pop()
            if e - s <= max_len:
                out.append((s, e))
                continue
            # cut at the lowest-energy 100 ms window in the middle 60 %
            seg = v16[int(s * ASR_SR):int(e * ASR_SR)]
            hop = ASR_SR // 10
            rms = np.array([np.sqrt(np.mean(seg[i:i + hop] ** 2)) for i in range(0, len(seg) - hop, hop)])
            lo, hi = int(len(rms) * 0.2), int(len(rms) * 0.8)
            cut = s + (lo + int(np.argmin(rms[lo:hi]))) * 0.1 + 0.05
            stack += [(cut, e), (s, cut)]
    return sorted(out)


def _load_whisper(model_id):
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    proc = WhisperProcessor.from_pretrained(model_id)
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    model = WhisperForConditionalGeneration.from_pretrained(model_id, torch_dtype=dtype).to(models.device()).eval()
    return proc, model


_REPEAT = re.compile(r"(.{2,}?)\1{3,}")


def transcribe(vocals, spans, model_id="litagin/anime-whisper", batch=8, progress=None):
    """Returns [(text, confidence)] for each (start, end) span. Confidence = exp(mean token logprob)."""
    import librosa
    proc, model = models.get(f"asr:{model_id}", lambda: _load_whisper(model_id))
    v16 = librosa.resample(vocals, orig_sr=SR, target_sr=ASR_SR)
    out = []
    for i in range(0, len(spans), batch):
        chunk = spans[i:i + batch]
        audios = [v16[int(a * ASR_SR):int(b * ASR_SR)] for a, b in chunk]
        feats = proc(audios, sampling_rate=ASR_SR, return_tensors="pt").input_features.to(model.device, model.dtype)
        with torch.no_grad():
            gen = model.generate(feats, language="ja", task="transcribe", no_repeat_ngram_size=5, max_new_tokens=160,
                                 return_dict_in_generate=True, output_scores=True)
        scores = model.compute_transition_scores(gen.sequences, gen.scores, normalize_logits=True).float().cpu().numpy()
        texts = proc.batch_decode(gen.sequences, skip_special_tokens=True)
        for j, t in enumerate(texts):
            valid = scores[j][np.isfinite(scores[j]) & (scores[j] != 0)]
            conf = float(math.exp(valid.mean())) if len(valid) else 0.0
            t = t.strip()
            if _REPEAT.search(t):
                t, conf = _REPEAT.sub(r"\1\1", t), min(conf, 0.3)
            out.append((t, conf))
        if progress:
            progress(min(i + batch, len(spans)) / len(spans))
    return out


def uncovered(vocals, segments, min_len=0.5):
    """Audible voice outside every line: [(start, end)] of runs at least min_len long."""
    db, thr = loudness(vocals, SR)
    cov = np.zeros(len(db) + 1, bool)
    for s in segments:
        cov[int(s.start / HOP):int(np.ceil(s.end / HOP))] = True
    out = []
    for a, b in voiced_regions(db, thr):
        i, j = int(a / HOP), int(b / HOP)
        free = ~cov[i:j]
        k = 0
        while k < len(free):  # each contiguous uncovered run
            if not free[k]:
                k += 1
                continue
            m = k
            while m < len(free) and free[m]:
                m += 1
            if (m - k) * HOP >= min_len:
                out.append(((i + k) * HOP, (i + m) * HOP))
            k = m
    return out


def tail(db, thr, t, limit):
    """Where the voice that is audible at time t actually stops (≤ limit): the end of a line's audio."""
    i, n = int(t / HOP), min(int(limit / HOP), len(db))
    while i < n and db[max(i - 2, 0):i + 3].max() > thr:
        i += 1
    return i * HOP


def tighten(vocals, start, end, pad=0.05):
    """Snap a subtitle's (usually loose) timing to where the voice actually is."""
    a, b = int(max(start - 0.3, 0) * SR), int((end + 0.3) * SR)
    seg = vocals[a:b]
    if len(seg) < SR // 10:
        return start, end
    hop = SR // 100
    env = np.array([np.sqrt(np.mean(seg[i:i + hop] ** 2)) for i in range(0, len(seg) - hop, hop)])
    if env.max() < 1e-4:
        return start, end
    on = np.where(env > env.max() * 0.08)[0]
    s = a / SR + on[0] * 0.01 - pad
    e = a / SR + (on[-1] + 1) * 0.01 + pad
    # never move more than 0.3 s from the subtitle and keep a sane length
    s, e = max(s, start - 0.3), min(e, end + 0.3)
    return (s, e) if e - s > 0.15 else (start, end)
