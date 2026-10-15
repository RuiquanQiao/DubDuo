"""How long a job will take, so the user knows whether to wait or come back in an hour.

Each step's cost is modelled as seconds per minute of video. The defaults are measured on a 6 GB
laptop GPU (whole pipeline ≈ 5× the video length); every step that runs over a whole episode
then refines the number for this machine, so the estimate follows the user's own GPU, model
size and translation service.

A running job combines two estimates: the plan (expected seconds of the steps still to do) and
what it has actually achieved so far. Early on the plan dominates; as the job advances, the
observed speed takes over. The finish time is smoothed so the countdown does not jump around.
"""
import json
import threading
import time

from .paths import WORKSPACE

FILE = WORKSPACE / "timing.json"

# seconds of processing per minute of video
DEFAULTS = {
    "prepare": 90,     # vocal/BGM separation, on-screen mouth detection
    "transcribe": 15,
    "diarize": 10,
    "script": 15,      # language model
    "translate": 30,   # language model
    "voice": 120,      # voice cloning, several takes for hard lines
    "qc": 15,
    "mix": 5,
    "render": 15,
}
LABELS = {"prepare": "分离人声", "transcribe": "日语识别", "diarize": "区分角色", "script": "剧本分析", "translate": "翻译",
          "voice": "配音", "qc": "回听校验", "mix": "合成音轨", "render": "导出"}
_lock = threading.Lock()


def _load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def rate(step):
    """Seconds per video minute for a step on this machine."""
    r = _load().get(step)
    return r["rate"] if r else DEFAULTS.get(step, 20)


def expect(step, minutes, share=1.0):
    return rate(step) * max(minutes, 0.1) * share


def learn(step, seconds, minutes):
    """Remember how long a whole-episode run of `step` took. Short or odd runs are ignored."""
    if minutes < 0.5 or seconds <= 0:
        return
    r = seconds / minutes
    with _lock:
        d = _load()
        old = d.get(step)
        n = old["n"] if old else 0
        # the first measurement replaces the default; later ones are averaged, recent runs counting more
        new = r if not old else old["rate"] + (r - old["rate"]) * max(0.3, 1 / (n + 1))
        d[step] = {"rate": round(new, 2), "n": n + 1, "last": round(r, 2)}
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        tmp.replace(FILE)


def episode(minutes, steps=("prepare", "transcribe", "diarize", "script", "translate", "voice", "qc", "mix")):
    """Expected seconds for processing a new episode end to end, and whether it is measured on this machine."""
    d = _load()
    return sum(expect(s, minutes) for s in steps), all(s in d for s in steps)


class Clock:
    """Remaining-time estimate for one job. `progress` is 0..1 and, for planned jobs, proportional to
    expected time (see pipeline._SubJob), so plan and observation measure the same thing."""

    MIN_ELAPSED = 8.0

    def __init__(self):
        self.plan = 0.0        # expected total seconds, 0 = unknown
        self.end = None        # smoothed absolute finish time
        self.at = 0.0

    def remaining(self, started, progress, now=None):
        if not started:
            return self.plan or None
        now = now or time.time()
        elapsed = now - started
        p = min(max(progress, 0.0), 0.999)
        observed = elapsed * (1 - p) / p if p > 0.02 and elapsed > self.MIN_ELAPSED else None
        if observed is None:
            if not self.plan:
                return None
            rem = self.plan * (1 - p)
        elif not self.plan:
            rem = observed
        else:
            # the plan only covers the first stretch; by 15 % done this machine's real speed decides
            w = min(1.0, p / 0.15)
            rem = self.plan * (1 - p) * (1 - w) + observed * w
        end = now + rem
        if self.end is not None and now - self.at < 30:
            end = self.end + (end - self.end) * 0.25  # smooth: no jumping countdown
        self.end, self.at = end, now
        return max(0.0, self.end - now)
