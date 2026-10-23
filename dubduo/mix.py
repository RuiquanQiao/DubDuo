"""Stage 6: build the dub track.

The track is the original soundtrack, untouched (stereo, every sample), except where a line is dubbed:
there the original voice (the separated dialogue stem, with short fades) is subtracted and the dubbed
take added in the centre. Music-only passages, lines kept in the original language, non-verbal lines and song lyrics
are therefore exactly the original. Inside songs the dialogue stem also holds the singing; there only
the speech separated from it (dialogue.py) is subtracted, so a theme fading in under a dubbed line keeps
its voice. (Until 2026-10 the track was rebuilt from mono stems everywhere,
which collapsed the stereo image of the music for the whole episode.)
A dubbed line is muted until the original voice actually stops, not just to the line's end time:
line timing from speech detection often ends 0.2–0.6 s early, and that tail of the original voice would
otherwise be heard right after the dubbed line. The takes
are placed per the timing fit, levelled to the original actor's loudness for that line, and mixed
over the music/effects stem.
"""
import numpy as np

from . import fit, media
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


def _stereo(path, a, b):
    import soundfile as sf
    x, _ = sf.read(str(path), start=a, stop=b, dtype="float32", always_2d=True)
    return np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x


def _voice(path, lo, hi, sep, line=None):
    """The original voice to remove for samples lo..hi: the dialogue stem, except inside songs, where it is
    only the speech separated from the singing (dialogue.run) — if that separation holds enough of the
    line's voice (line: its samples); where the model took the speech for music, the whole stem is used."""
    from . import separate
    from .dialogue import TRUST
    stem = _stereo(path, lo, hi) * separate.scale(path.parent)  # the stem as loud as the voice in the soundtrack
    for a, b, sp in sep:
        x0, x1 = max(lo, int(a * SR)), min(hi, int(a * SR) + len(sp))
        if x0 >= x1:
            continue
        if line:
            l0, l1 = max(line[0], x0), min(line[1], x1)
            if l1 > l0 and _rms(sp[l0 - int(a * SR):l1 - int(a * SR)]) < TRUST * _rms(stem[l0 - lo:l1 - lo]):
                continue
        stem[x0 - lo:x1 - lo] = sp[x0 - int(a * SR):x1 - int(a * SR)]
    return stem


def render(project, vocals, bgm, out_path, only=None):
    """vocals: the mono dialogue stem (timing and loudness); the stereo original and stereo stem are read
    from the project folder. only: optional set of segment ids to dub (others keep original).
    Returns per-line report."""
    import soundfile as sf
    orig, _ = sf.read(str(media.stem(project.dir, "audio")), dtype="float32", always_2d=True)
    n = min(len(orig), len(vocals))
    out = orig[:n]
    if out.shape[1] == 1:
        out = np.repeat(out, 2, axis=1)
    dub = np.zeros(n, dtype=np.float32)
    report = []
    fit.apply(project)
    spans = mute_spans(project, vocals[:n], only)
    from . import dialogue
    sep = dialogue.load(project)
    for s in project.segments:
        t = project.take(s)
        if s.id not in spans:
            continue
        a, b = int(s.start * SR), int(s.end * SR)
        orig_level = _rms(vocals[a:b])
        # remove the original actor for this line, including the voice running past its edges
        lo, hi = max(int(spans[s.id][0] * SR) - FADE, 0), min(int(spans[s.id][1] * SR) + FADE, n)
        stem = _voice(media.stem(project.dir, "vocals"), lo, hi, sep, (a, b))
        gain = np.ones(hi - lo, dtype=np.float32)
        gain[:FADE] = np.linspace(0, 1, min(FADE, hi - lo), dtype=np.float32)[: len(gain[:FADE])]
        gain[-FADE:] = np.minimum(gain[-FADE:], np.linspace(1, 0, len(gain[-FADE:]), dtype=np.float32))
        out[lo:hi] -= stem[: hi - lo] * gain[:, None]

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
    out += dub[:, None]
    # a loud take must not clip; turn down only that English line there, never the whole soundtrack
    over = np.flatnonzero(np.max(np.abs(out), axis=1) > 0.98)
    for c in np.unique(over // (SR // 2)):  # half-second blocks that clip
        a, b = c * (SR // 2), min((c + 1) * (SR // 2), n)
        base, d = out[a:b] - dub[a:b, None], dub[a:b, None]
        g = 1.0
        while g > 0.05 and np.max(np.abs(base + g * d)) > 0.98:
            g *= 0.85
        out[a:b] = np.clip(base + g * d, -0.98, 0.98)
    write(out_path, out)
    return report


def line_preview(project, seg, vocals, bgm, pad=0.6):
    """Short mix around one line (for the editor's ▶ button) without rendering the whole track; built
    the same way as the full track (stereo original, original voice removed only for the line)."""
    a = max(seg.start - pad, 0)
    b = seg.end + pad + 1.2
    ia, ib = int(a * SR), min(int(b * SR), len(vocals))
    out = _stereo(media.stem(project.dir, "audio"), ia, ib)
    t = project.take(seg)
    if t and seg.mode != "original":
        from .asr import loudness, tail
        db, thr = loudness(vocals[ia:ib], SR)
        nxt = next((x.start for x in sorted(project.segments, key=lambda x: x.start)
                    if x.start >= seg.end and not dubbed(project, x)), seg.end + TAIL)
        end = max(seg.end, a + tail(db, thr, seg.end - a, min(seg.end + TAIL, nxt) - a))
        from . import dialogue
        stem = _voice(media.stem(project.dir, "vocals"), ia, ib, dialogue.load(project),
                      (int(seg.start * SR), int(seg.end * SR)))[: len(out)]
        gain = np.zeros(len(out), dtype=np.float32)
        lo, hi = int((seg.start - a) * SR), int((end - a) * SR)
        gain[lo:hi] = 1.0
        gain[max(lo - FADE, 0):lo] = np.linspace(0, 1, lo - max(lo - FADE, 0), dtype=np.float32)
        gain[hi:hi + FADE] = np.linspace(1, 0, len(gain[hi:hi + FADE]), dtype=np.float32)
        out = out - stem * gain[:, None]
        orig_level = _rms(vocals[int(seg.start * SR):int(seg.end * SR)])
        wav = fit.stretch(read_mono(project.dir / t.file), seg.fit.get("speed", 1.0) if seg.fit else 1.0)
        if _rms(wav) > 1e-5 and orig_level > 1e-5:
            wav = wav * min(orig_level / _rms(wav), 6.0)
        st = max(int((seg.fit.get("start", seg.start) if seg.fit else seg.start) * SR) - ia, 0)
        en = min(st + len(wav), len(out))
        out[st:en] += wav[: en - st, None]
    return np.clip(out, -0.98, 0.98)
