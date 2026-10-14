"""Stage 6: build the dub track.

Dubbed characters are removed from the dialogue stem (with short fades); characters set to "keep
original", non-verbal lines and anything not covered by a line stay in Japanese. The English takes
are placed per the timing fit, levelled to the original actor's loudness for that line, and mixed
over the music/effects stem.
"""
import numpy as np

from . import fit
from .media import SR, read_mono, write

FADE = int(0.025 * SR)


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


def render(project, vocals, bgm, out_path, only=None):
    """only: optional set of segment ids to dub (others keep original). Returns per-line report."""
    n = min(len(vocals), len(bgm))
    dia = vocals[:n].copy()
    dub = np.zeros(n, dtype=np.float32)
    report = []
    fit.apply(project)
    for s in project.segments:
        char = project.char(s.speaker)
        t = project.take(s)
        keep = (char is not None and not char.dub) or s.mode == "original" or not t or (only is not None and s.id not in only)
        if keep:
            continue
        a, b = int(s.start * SR), int(s.end * SR)
        orig_level = _rms(vocals[a:b])
        # mute the original actor for this line
        dia[a:b] = 0
        lo = max(a - FADE, 0)
        dia[lo:a] *= np.linspace(1, 0, a - lo, dtype=np.float32)
        hi = min(b + FADE, n)
        dia[b:hi] *= np.linspace(0, 1, hi - b, dtype=np.float32)

        wav = read_mono(project.dir / t.file)
        wav = fit.stretch(wav, s.fit.get("speed", 1.0))
        lvl = _rms(wav)
        if lvl > 1e-5 and orig_level > 1e-5:
            wav = wav * min(orig_level / lvl, 6.0)
        st = int(max(s.fit.get("start", s.start), 0) * SR)
        en = min(st + len(wav), n)
        dub[st:en] += wav[: en - st]
        report.append({"id": s.id, "speed": s.fit.get("speed"), "status": s.fit.get("status")})
    from . import settings
    if settings.load().get("watermark", True) and np.any(dub):
        from . import watermark
        dub = watermark.apply(dub, SR)
    mix = dia + dub + bgm[:n]
    peak = float(np.max(np.abs(mix))) if len(mix) else 1.0
    if peak > 0.98:
        mix *= 0.98 / peak
    write(out_path, mix)
    return report


def line_preview(project, seg, vocals, bgm, pad=0.6):
    """Short mix around one line (for the editor's ▶ button) without rendering the whole track."""
    a = max(seg.start - pad, 0)
    b = seg.end + pad + 1.2
    ia, ib = int(a * SR), min(int(b * SR), len(vocals))
    dia = vocals[ia:ib].copy()
    out = dia + bgm[ia:ib]
    t = project.take(seg)
    if t and seg.mode != "original":
        x0, x1 = int((seg.start - a) * SR), int((seg.end - a) * SR)
        dia[x0:x1] = 0
        orig_level = _rms(vocals[int(seg.start * SR):int(seg.end * SR)])
        wav = fit.stretch(read_mono(project.dir / t.file), seg.fit.get("speed", 1.0) if seg.fit else 1.0)
        if _rms(wav) > 1e-5 and orig_level > 1e-5:
            wav = wav * min(orig_level / _rms(wav), 6.0)
        st = int((seg.fit.get("start", seg.start) if seg.fit else seg.start) * SR) - ia
        st = max(st, 0)
        en = min(st + len(wav), len(dia))
        out = dia + bgm[ia:ib]
        out[st:en] += wav[: en - st]
    return out
