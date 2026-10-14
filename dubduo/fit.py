"""Timing fit: place each take on the timeline without changing the picture.

Ladder (first rung that works wins), following human ADR practice and Amazon's dubbing research:
  1. words already fit (decided upstream by the syllable budget / take choice)
  2. borrow silence: start up to 40 ms early, end up to 180 ms late on screen, up to 1.5 s off screen
     (off screen = the user said so, or mouth.py saw no head on screen during the line)
  3. pitch-preserving time-stretch: ≤1.10 free, ≤1.20 ok, ≤1.30 hard cap (never slower than 0.9)
  4. still too long → flag the line so the editor can ask the LLM for a shorter version
The video is never touched here.
"""
from dataclasses import dataclass

import numpy as np

from .media import SR

EARLY = 0.04
LATE_ON = 0.18
LATE_OFF = 1.5
GUARD = 0.10
OK_SPEED = 1.20
MAX_SPEED = 1.30
SHORT_RATIO = 0.70


@dataclass
class Fit:
    start: float
    window: float
    speed: float
    overflow: float
    status: str  # ok | stretched | tight | overflow | short


def plan(project, seg, take_dur, next_start):
    late = LATE_OFF if seg.is_offscreen else LATE_ON
    start = seg.start + seg.offset
    limit_end = min(seg.end + late, next_start - GUARD) if next_start else seg.end + late
    window = max(limit_end - start + EARLY, 0.2)
    need = take_dur / window
    speed = 1.0 if need <= 1.0 else min(need, MAX_SPEED)
    if seg.speed and seg.speed != 1.0 and seg.fit.get("manual_speed"):
        speed = seg.speed
    placed = take_dur / speed
    overflow = max(placed - window, 0.0)
    if overflow > 0.05:
        status = "overflow"
    elif speed > OK_SPEED:
        status = "tight"
    elif speed > 1.02:
        status = "stretched"
    elif take_dur < seg.dur * SHORT_RATIO and seg.dur > 1.0:
        status = "short"
    else:
        status = "ok"
    # short lines sit where the original speech is densest: start with the original
    return Fit(start=start - (EARLY if need > 1.0 else 0.0), window=window, speed=round(speed, 3), overflow=round(overflow, 3), status=status)


def stretch(wav, speed):
    if abs(speed - 1.0) < 0.01:
        return wav
    from audiotsm import wsola
    from audiotsm.io.array import ArrayReader, ArrayWriter
    reader = ArrayReader(np.asarray(wav, dtype=np.float32)[None])
    writer = ArrayWriter(1)
    wsola(1, speed=speed).run(reader, writer)
    return writer.data[0]


def next_starts(project):
    """Start time of the next line by anyone, for each segment (lines are time-sorted)."""
    segs = sorted(project.segments, key=lambda s: s.start)
    out = {}
    for i, s in enumerate(segs):
        # lines that already overlap in the original (cross-talk) don't constrain each other
        nxt = next((t.start for t in segs[i + 1:] if t.start >= s.end - 0.05), None)
        out[s.id] = nxt
    return out


def apply(project):
    """Recompute fits for every line with a take. Mutates seg.fit / seg.speed / seg.flags."""
    from . import mouth
    mouth.annotate(project)
    nxt = next_starts(project)
    for s in project.segments:
        t = project.take(s)
        if not t:
            s.fit = {}
            continue
        f = plan(project, s, t.duration, nxt.get(s.id))
        manual = s.fit.get("manual_speed")
        s.fit = {"start": round(f.start, 3), "window": round(f.window, 3), "speed": f.speed, "overflow": f.overflow, "status": f.status,
                 "take_dur": round(t.duration, 3), "orig_dur": round(s.dur, 3), **({"manual_speed": True} if manual else {})}
        s.speed = f.speed
        s.flags = [x for x in s.flags if x not in ("overflow", "tight", "short")]
        if f.status in ("overflow", "tight", "short"):
            s.flags.append(f.status)
