"""Stage 6: build the dub track.

Dubbed characters are removed from the dialogue stem (with short fades); characters set to "keep
original", non-verbal lines, song lyrics and anything not covered by a line stay in Japanese.
A dubbed line is muted until the original voice actually stops, not just to the line's end time:
line timing from speech detection often ends 0.2–0.6 s early, and that tail of Japanese would
otherwise be heard right after the English line. The English takes
are placed per the timing fit, levelled to the original actor's loudness for that line, and mixed
over the music/effects stem.
"""
import numpy as np

from . import fit
from .media import SR, read_mono, write

FADE = int(0.025 * SR)


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


TAIL = 0.8   # at most this much original voice after a line's end is treated as part of it
HEAD = 0.25


def dubbed(project, s, only=None):
    char = project.char(s.speaker)
    return not ((char is not None and not char.dub) or s.mode == "original" or not project.take(s)
                or (only is not None and s.id not in only))


def mute_spans(project, vocals, only=None):
    """{segment id: (start, end)} of original voice to remove for each dubbed line: the line plus the
    rest of the voice that runs on past its edges, never into a line that keeps its original audio."""
    from .asr import loudness, tail
    db, thr = loudness(vocals, SR)
    segs = sorted(project.segments, key=lambda s: s.start)
    out = {}
    for i, s in enumerate(segs):
        if not dubbed(project, s, only):
            continue
        nxt = next((x.start for x in segs[i + 1:] if not dubbed(project, x, only)), s.end + TAIL)
        prv = next((x.end for x in reversed(segs[:i]) if not dubbed(project, x, only)), s.start - HEAD)
        end = max(s.end, tail(db, thr, s.end, min(s.end + TAIL, nxt)))
        k = int(s.start / 0.02)
        lo = max(s.start - HEAD, prv)
        while k > 0 and (k - 1) * 0.02 > lo and db[k - 1] > thr:
            k -= 1
        out[s.id] = (min(s.start, k * 0.02), end)
    return out


def _mute(dia, a, b):
    n = len(dia)
    a, b = max(a, 0), min(b, n)
    dia[a:b] = 0
    lo = max(a - FADE, 0)
    dia[lo:a] *= np.linspace(1, 0, a - lo, dtype=np.float32)
    hi = min(b + FADE, n)
    dia[b:hi] *= np.linspace(0, 1, hi - b, dtype=np.float32)


def render(project, vocals, bgm, out_path, only=None):
    """only: optional set of segment ids to dub (others keep original). Returns per-line report."""
    n = min(len(vocals), len(bgm))
    dia = vocals[:n].copy()
    dub = np.zeros(n, dtype=np.float32)
    report = []
    fit.apply(project)
    spans = mute_spans(project, vocals[:n], only)
    for s in project.segments:
        t = project.take(s)
        if s.id not in spans:
            continue
        a, b = int(s.start * SR), int(s.end * SR)
        orig_level = _rms(vocals[a:b])
        # mute the original actor for this line, including the voice running past its edges
        _mute(dia, int(spans[s.id][0] * SR), int(spans[s.id][1] * SR))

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
        from .asr import loudness, tail
        db, thr = loudness(vocals[ia:ib], SR)
        nxt = next((x.start for x in sorted(project.segments, key=lambda x: x.start)
                    if x.start >= seg.end and not dubbed(project, x)), seg.end + TAIL)
        end = max(seg.end, a + tail(db, thr, seg.end - a, min(seg.end + TAIL, nxt) - a))
        _mute(dia, int((seg.start - a) * SR), int((end - a) * SR))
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
