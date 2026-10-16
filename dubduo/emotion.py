"""Emotion as a function of time, not a label.

A label ("playful ×3") says nothing about WHERE in the line the voice rises, whether a word is held,
whether it breaks off, or how this line sits in the scene. Three levels:

1. Within a line: the arousal curve A(τ).
   Every 20 ms: pitch, loudness and spectral tilt (vocal effort), each measured against the
   character's own usual voice, and how breathy / unvoiced the sound is. A(τ) is their weighted sum
   over normalised time τ ∈ [-1, 1]. It is described by
   - Legendre coefficients (level, trend, arch, late turn): the shape, independent of how long the
     line is;
   - events: stress peaks (with the Japanese characters under them), held notes, voice breaks,
     cut-off endings.
   Linguistic intonation is removed first: a question rises because it is a question, not because
   the speaker is moved. Each character's typical shape per sentence type (question / statement) is
   subtracted; what remains is the affect.

2. Across the scene: the emotional state is hidden and moves smoothly; each line is a noisy look at
   it. A Kalman filter + Rauch–Tung–Striebel smoother per character (and one for the whole scene)
   gives the trajectory ("arc"), its direction, and the innovation: how far a line's delivery breaks
   from where the scene was heading. A large innovation is a turning point (JJK S2E03 257: Gojo
   suddenly shouting 「同化はなし！」 in a teasing exchange).

3. Into English (what the measurements on JJK S2E03 and AoT showed, see docs §15 第十五轮):
   the voice model carries a line's overall state (how worked up, pitch, loudness, breathiness, how it
   ends) but only large within-line movements; small shape differences are lost in measurement noise.
   Splitting the line into phrases with one prompt each, or splicing renditions prompted by each
   original phrase, did not help consistently. What is used: the description goes to the director and
   the translator (who put the stressed word where English stresses: the end of the phrase), and lines
   where the delivery matters most (turning points, strong arousal, voice cracks) get more takes to
   choose from.
"""
import numpy as np

from .media import SR

FS = 16000
HOP = 320                   # 20 ms frames
DT = HOP / FS
UNIT = {"pitch": 3.0, "loud": 6.0, "tilt": 4.0}   # one "audible unit" of change in semitones / dB / dB
WEIGHT = {"pitch": 0.40, "loud": 0.35, "tilt": 0.25}
DEG = 3                     # Legendre degree: level, trend, arch, late turn
QUESTION = ("?", "？", "か", "の", "かい", "かな")


# ---------------------------------------------------------------- frames

def frames(wav, sr=SR):
    """Raw per-frame measurements (20 ms): semitones above 55 Hz (nan when unvoiced), voicing
    probability, loudness dB, spectral tilt dB (1–4 kHz against 0–1 kHz). None when too short."""
    import librosa
    x = np.asarray(wav, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1)
    if sr != FS:
        x = librosa.resample(x, orig_sr=sr, target_sr=FS)
    if len(x) < FS * 0.25 or np.max(np.abs(x)) < 1e-4:
        return None
    f0, _, vp = librosa.pyin(x, fmin=65, fmax=1100, sr=FS, frame_length=1024, hop_length=HOP)
    S = np.abs(librosa.stft(x, n_fft=1024, hop_length=HOP)) ** 2
    freqs = librosa.fft_frequencies(sr=FS, n_fft=1024)
    lo = S[(freqs >= 80) & (freqs < 1000)].sum(0) + 1e-10
    hi = S[(freqs >= 1000) & (freqs < 4000)].sum(0) + 1e-10
    rms = librosa.feature.rms(y=x, frame_length=1024, hop_length=HOP)[0]
    n = min(len(f0), S.shape[1], len(rms))
    with np.errstate(divide="ignore", invalid="ignore"):
        st = 12 * np.log2(f0[:n] / 55.0)
    return {"st": st.astype(np.float32), "vp": vp[:n].astype(np.float32),
            "loud": (20 * np.log10(rms[:n] + 1e-9)).astype(np.float32),
            "tilt": (10 * np.log10(hi[:n] / lo[:n])).astype(np.float32)}


def speech_mask(fr):
    loud = fr["loud"]
    return (loud > max(loud.max() - 30, -55)) & np.isfinite(loud)


def raw(fr):
    """Per-line medians used for a character's baseline."""
    m = speech_mask(fr)
    if m.sum() < 8:
        return None
    v = m & np.isfinite(fr["st"]) & (fr["vp"] > 0.3)
    return {"pitch": float(np.median(fr["st"][v])) if v.sum() >= 3 else None,
            "loud": float(np.median(fr["loud"][m])), "tilt": float(np.median(fr["tilt"][m])),
            "rate": _rate(fr, m), "voicing": _voicing(fr, m)}


def _voicing(fr, m):
    """How clearly voiced the louder half of the speech is (mean voicing probability): breathy, whispered,
    rough or sobbing delivery lowers it."""
    loud = fr["loud"][m]
    return float(np.mean(fr["vp"][m][loud >= np.median(loud)]))


def _rate(fr, m):
    """Syllable nuclei per second: loudness peaks inside speech."""
    from scipy.signal import find_peaks
    l = np.convolve(np.where(m, fr["loud"], fr["loud"][m].min()), np.ones(3) / 3, mode="same")
    peaks, _ = find_peaks(l, prominence=3.0, distance=4)
    return float(len(peaks) / max(m.sum() * DT, 0.2))


def baseline(raws):
    """A character's usual voice from its lines' raw() medians (None if fewer than 3 lines)."""
    raws = [r for r in raws if r]
    if len(raws) < 3:
        return None
    pick = lambda k: [r[k] for r in raws if r.get(k) is not None]
    return {k: float(np.median(pick(k))) for k in ("pitch", "loud", "tilt", "rate", "voicing") if pick(k)}


# ---------------------------------------------------------------- one line

def curve(fr, base):
    """(τ, A(τ), pitch(τ), loud(τ)) over the speech span, each relative to the character's usual voice
    in audible units. Unvoiced frames inside speech take the pitch interpolated from their neighbours."""
    m = speech_mask(fr)
    idx = np.flatnonzero(m)
    if len(idx) < 8:
        return None
    a, b = idx[0], idx[-1] + 1
    st = fr["st"][a:b].astype(float)
    voiced = np.isfinite(st) & (fr["vp"][a:b] > 0.3)
    base = base or {}
    p = np.full(b - a, np.nan)
    if voiced.sum() >= 3:
        p = np.interp(np.arange(b - a), np.flatnonzero(voiced), st[voiced])
        p = (p - base.get("pitch", np.median(st[voiced]))) / UNIT["pitch"]
    l = (fr["loud"][a:b] - base.get("loud", np.median(fr["loud"][m]))) / UNIT["loud"]
    t = (fr["tilt"][a:b] - base.get("tilt", np.median(fr["tilt"][m]))) / UNIT["tilt"]
    A = WEIGHT["loud"] * l + WEIGHT["tilt"] * t + (WEIGHT["pitch"] * np.nan_to_num(p) if np.isfinite(p).any() else 0)
    k = np.ones(5) / 5
    A = np.convolve(np.pad(A, 2, mode="edge"), k, mode="valid")
    tau = np.linspace(-1, 1, b - a)
    return tau, A, p, l, voiced, (a, b)


def _legendre(tau, y, w=None, deg=DEG):
    from numpy.polynomial import legendre
    if len(tau) <= deg:
        return [float(np.mean(y))] + [0.0] * deg
    return [float(c) for c in legendre.legfit(tau, y, deg, w=w)]


def encode(fr, base, text=""):
    """The line's emotion: shape coefficients and events. None when there is too little voice."""
    from scipy.signal import find_peaks
    c = curve(fr, base)
    if c is None:
        return None
    tau, A, p, l, voiced, (a, b) = c
    coef = _legendre(tau, A)
    out = {"level": round(coef[0], 2), "shape": [round(x, 2) for x in coef[1:]],
           "pitch": round(float(np.nanmedian(p)), 2) if np.isfinite(p).any() else None,
           "loud": round(float(np.median(l)), 2), "dur": round(float((b - a) * DT), 2)}
    if np.isfinite(p).any() and voiced.sum() >= 4:
        out["pshape"] = [round(x, 2) for x in _legendre(tau[voiced], p[voiced], deg=2)[1:]]
    # stress peaks, located on the Japanese characters spoken there (spread evenly over the voice)
    chars = [ch for ch in text if ch.strip() and ch not in "…・、。，,.!?！？～〜「」『』()（）　"]
    # a peak counts by how far it stands above the rest of the line (a rise to a final shout has
    # little "prominence" on its own side but stands far above the line)
    pk, _ = find_peaks(np.pad(A, 1, constant_values=-1e9), distance=8)
    pk = pk - 1
    mid = float(np.median(A))
    peaks = sorted(((i, float(A[i]) - mid) for i in pk if A[i] - mid >= 0.4), key=lambda x: -x[1])[:3]
    out["peaks"] = [[round(float(tau[i]), 2), round(float(A[i]), 2), round(lift, 2),
                     _chars_at(chars, float(tau[i]))] for i, lift in sorted(peaks)]
    # held note: longest voiced run with steady pitch
    st = fr["st"][a:b]
    run = best = 0
    for i in range(1, len(st)):
        steady = voiced[i] and voiced[i - 1] and abs(st[i] - st[i - 1]) < 0.35
        run = run + 1 if steady else 0
        best = max(best, run)
    out["hold"] = round(best * DT, 2)
    jumps = np.abs(np.diff(st))[voiced[1:] & voiced[:-1]]
    out["breaks"] = int((jumps > 4).sum())
    n = max(3, (b - a) // 8)
    out["end"] = round(float(np.mean(fr["loud"][b - n:b]) - np.median(fr["loud"][a:b])), 1)  # dB vs. the line
    # breathiness: less clearly voiced than this character usually is (0 = as usual)
    v = _voicing(fr, speech_mask(fr))
    out["breath"] = round(max(0.0, (base or {}).get("voicing", v) - v) / 0.15, 2) if base and base.get("voicing") else 0.0
    rate = _rate(fr, speech_mask(fr))
    if base and base.get("rate"):
        out["rate"] = round(rate / base["rate"], 2)
    return out


def _chars_at(chars, tau, width=1):
    if not chars:
        return ""
    i = int(round((tau + 1) / 2 * (len(chars) - 1)))
    return "".join(chars[max(0, i - width):i + width + 1])


def sentence_type(text):
    t = (text or "").rstrip("…・。.!！ 　")
    return "q" if t.endswith(QUESTION) else "s"


def residual(e, template):
    """Shape minus the character's usual shape for this sentence type: intonation removed, affect left."""
    if not e:
        return None
    if not template:
        return list(e["shape"])
    return [round(x - y, 2) for x, y in zip(e["shape"], template)]


# ---------------------------------------------------------------- the scene

def smooth(times, obs, q=0.015, r=0.35, gap=30.0):
    # r: observation noise, a number or one per line (short or wordless lines are less reliable)
    """Kalman filter + RTS smoother of a scalar random walk observed at irregular times.
    times, obs: lines in time order (obs may be None). The state's variance grows with the time
    between lines (q per second), and jumps after a long gap (a new scene).
    Returns (smoothed level, smoothed slope per line, normalised innovation)."""
    n = len(times)
    xf, Pf, xp, Pp, nu = (np.zeros(n) for _ in range(5))
    x, P, last = 0.0, 1.0, None
    for k in range(n):
        dt = 0.0 if last is None else max(times[k] - last, 0.0)
        Q = 4.0 if dt > gap else q * dt  # a new scene: the state may be anywhere
        x_pred, P_pred = x, P + Q
        xp[k], Pp[k] = x_pred, P_pred
        y = obs[k]
        if y is None:
            x, P, nu[k] = x_pred, P_pred, 0.0
        else:
            S = P_pred + (r[k] if np.ndim(r) else r)
            nu[k] = (y - x_pred) / np.sqrt(S)
            K = P_pred / S
            x, P = x_pred + K * (y - x_pred), (1 - K) * P_pred
        xf[k], Pf[k], last = x, P, times[k]
    xs = xf.copy()
    for k in range(n - 2, -1, -1):
        C = Pf[k] / Pp[k + 1] if Pp[k + 1] > 0 else 0.0
        xs[k] = xf[k] + C * (xs[k + 1] - xp[k + 1])
    slope = np.gradient(xs, np.asarray(times, dtype=float)) if n > 1 else np.zeros(n)
    return xs, slope, nu


def arcs(project):
    """Per line: the character's smoothed arc, its direction, the innovation (turning point) and the
    whole scene's tension. Uses seg.emotion["level"]; writes arc / trend / turn / tension into it."""
    segs = sorted([s for s in project.segments if s.emotion and "level" in s.emotion], key=lambda s: s.start)
    if not segs:
        return
    by = {}
    for s in segs:
        by.setdefault(s.speaker, []).append(s)
    for lines in by.values():
        xs, slope, nu = smooth([s.start for s in lines], [s.emotion["level"] for s in lines], r=[_noise(s) for s in lines])
        for s, x, d, z in zip(lines, xs, slope, nu):
            s.emotion.update(arc=round(float(x), 2), trend=round(float(d) * 60, 2), turn=round(float(z), 2))
    xs, _, nu = smooth([s.start for s in segs], [s.emotion["level"] for s in segs], q=0.03, r=[_noise(s) for s in segs])
    for s, x in zip(segs, xs):
        s.emotion["tension"] = round(float(x), 2)


def _noise(s):
    """Observation noise of a line's level: a breath or a one-word line says little about the state."""
    import re
    words = len(re.sub(r"[…・、。，,.!?！？～〜ー「」　\s]", "", s.src or ""))
    return 0.35 * (1 + 2 * (s.dur < 0.8) + 4 * (words == 0))


# ---------------------------------------------------------------- a whole episode

def analyze(project, vocals, progress=None):
    """Measure every line (≥ 0.4 s): frames → character baselines → encode → intonation templates →
    scene arcs. Writes seg.emotion and the curves for display (curves.npz). Returns lines measured."""
    segs = [s for s in project.segments if s.dur >= 0.4 and s.src and "song" not in s.flags]
    fr = {}
    for n, s in enumerate(segs):
        f = frames(vocals[int(s.start * SR):int(s.end * SR)])
        if f:
            fr[s.id] = f
        if progress and n % 10 == 0:
            progress(0.8 * n / max(len(segs), 1))
    raws = {sid: raw(f) for sid, f in fr.items()}
    bases = {}
    for s in segs:
        bases.setdefault(s.speaker, []).append(raws.get(s.id))
    bases = {c: baseline(v) for c, v in bases.items()}
    for s in segs:
        e = encode(fr[s.id], bases.get(s.speaker), s.src) if s.id in fr else None
        s.emotion = e or {}
    templates(project)
    arcs(project)
    save_curves(project, fr, bases)
    if progress:
        progress(1.0)
    return len(fr)


def templates(project):
    """Each character's usual shape per sentence type (≥ 5 lines), and every line's residual."""
    groups = {}
    for s in project.segments:
        if s.emotion and "shape" in s.emotion:
            groups.setdefault((s.speaker, sentence_type(s.src)), []).append(s.emotion["shape"])
    tpl = {k: [float(x) for x in np.median(v, axis=0)] for k, v in groups.items() if len(v) >= 5}
    for s in project.segments:
        if s.emotion and "shape" in s.emotion:
            s.emotion["res"] = residual(s.emotion, tpl.get((s.speaker, sentence_type(s.src))))
    return tpl


def save_curves(project, fr, bases):
    import os
    data = {}
    by = {s.id: s for s in project.segments}
    for sid, f in fr.items():
        c = curve(f, bases.get(by[sid].speaker))
        if c:
            tau, A, p, l, voiced, _ = c
            data[sid] = np.stack([A, np.where(voiced, p, np.nan), l]).astype(np.float16)
    tmp = project.dir / "curves.part.npz"
    np.savez_compressed(tmp, **data)
    os.replace(tmp, project.dir / "curves.npz")


def load_curves(project):
    f = project.dir / "curves.npz"
    if not f.exists():
        return {}
    d = np.load(f)
    return {k: d[k].astype(np.float32) for k in d.files}


# ---------------------------------------------------------------- generation

def importance(e):
    """How much the delivery of this line matters: a turning point or a strong state."""
    if not e:
        return 0.0
    return max(abs(e.get("turn", 0)) / 2.0, abs(e.get("level", 0)) / 1.5, (e.get("breaks", 0) > 0) * 0.8)


# ---------------------------------------------------------------- words

def describe(e, lang="en"):
    """The emotion of a line in a few plain phrases (for the director, the translator and the user)."""
    if not e or "level" not in e:
        return ""
    zh = lang == "zh"
    out = []
    lv = e["level"]
    if abs(lv) >= 0.5:
        out.append(("明显高于平时" if lv >= 1.5 else "高于平时" if lv > 0 else "明显低于平时" if lv <= -1.5 else "低于平时") if zh else
                   ("much more worked up than usual" if lv >= 1.5 else "raised" if lv > 0 else "much quieter than usual" if lv <= -1.5 else "subdued"))
    sh = e.get("res") or e.get("shape") or [0, 0, 0]
    if sh[0] >= 0.4:
        out.append("越说越激动" if zh else "builds up toward the end")
    elif sh[0] <= -0.4:
        out.append("越说越弱" if zh else "fades / calms toward the end")
    if sh[1] <= -0.4:
        out.append("中段最强" if zh else "peaks in the middle")
    pk = [x for x in e.get("peaks", []) if x[2] >= 0.8]
    if pk:
        top = max(pk, key=lambda x: x[2])
        where = f"「{top[3]}」" if top[3] else ""
        out.append((f"重音落在{where}" if where else "有明显重音") if zh else (f"stress on {where}" if where else "a strong stress"))
    if e.get("hold", 0) >= 0.4:
        out.append(f"拖长 {e['hold']:.1f} 秒" if zh else f"holds a sound {e['hold']:.1f} s")
    if e.get("breaks", 0):
        out.append("破音" if zh else "voice cracks")
    if e.get("breath", 0) >= 0.3:
        out.append("气声多" if zh else "breathy / whispered")
    if e.get("end", 0) <= -12:
        out.append("戛然而止" if zh else "breaks off")
    r = e.get("rate")
    if r and (r >= 1.3 or r <= 0.75):
        out.append(("语速快" if r >= 1.3 else "语速慢") if zh else ("fast" if r >= 1.3 else "slow"))
    t = e.get("turn", 0)
    if abs(t) >= 2:
        out.append(("情绪陡然升高" if t > 0 else "情绪骤然回落") if zh else ("a sudden turn up from the flow of the scene" if t > 0 else "a sudden drop from the flow of the scene"))
    return "，".join(out) if zh else "; ".join(out)
