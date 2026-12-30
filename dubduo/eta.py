"""How long a job will take, so the user knows whether to wait or come back in an hour.

Each step's cost is modelled as seconds per minute of video. The defaults are measured on a 6 GB
laptop GPU (whole pipeline ≈ 5× the video length); every step that runs over a whole episode
then refines the number for this machine, so the estimate follows the user's own GPU, model
size and translation service.

A running job is judged by what it has finished: lines voiced, lines listened to, minutes of video encoded. The time left
of a step is what is left of it at the speed of the last minute and a half; only a step that has finished nothing yet is
counted down from what it usually takes (a rented machine needs a minute or two to start, which says nothing about its
speed afterwards). Between two results the estimate goes on counting down, it does not take the silence for slowness.
"""
import json
import math
import threading
import time

from .paths import WORKSPACE

FILE = WORKSPACE / "timing.json"

# seconds of processing per minute of video. Measured on a whole episode (JJK S02E03, 24 min,
# 1080p 10-bit HEVC source, RTX 4050 6 GB laptop, cloud LLM, 2026-10-16): 2 h 17 min end to end.
DEFAULTS = {
    "prepare": 85,     # separation (GPU) in parallel with preview video + face check (CPU); was 117 run serially
    "transcribe": 8,   # incl. the song check (pitch measurement + one language-model call)
    "diarize": 10,     # incl. looking for two speakers in one line (voiceprints of both sides of each pause)
    "script": 4,       # language model
    "translate": 4,    # language model
    "voice": 200,      # voice cloning, ~11 lines/min of video, retries for hard lines
    "qc": 2,
    "mix": 2,          # watermark in 30 s chunks on the GPU (was ~7 on the CPU in one pass)
    "render": 15,
    "review": 12,      # 复查台词: missed lines + song check + two-speaker lines, before translating/voicing what changed
}
LABELS = {"prepare": "分离人声", "transcribe": "语音识别", "diarize": "区分角色", "script": "剧本分析", "translate": "翻译",
          "voice": "配音", "qc": "回听校验", "mix": "合成音轨", "render": "导出", "review": "复查台词", "fix": "重配误读台词",
          "voice_load": "加载配音模型", "voice_line": "生成配音"}

# what a task is called in 设置 › 用量 (usage.py): the steps above run on their own, and these
TASKS = {**LABELS, "auto": "整集处理", "update": "全部更新", "voice-line": "单句配音", "retranslate": "重新翻译单句", "refit": "调整译文时长", "glossary": "生成术语表",
         "vocab": "提取表达", "cast": "识别角色", "library": "保存到声音库", "test_llm": "测试语言模型", "earlier": "此前累计"}
STATUS = {"done": "已完成", "error": "未完成", "stopped": "已终止"}

# Single actions (one line, one request): seconds per action, refined from every run on this machine.
# The UI fills a progress bar over this time so a 15 s wait never looks like a hang.
ACTIONS = {
    "voice_line": 14,     # one take of one line (model already loaded)
    "voice_line_cloud": 40,  # one line in the cloud: mostly starting the machine
    "voice_load": 20,     # loading the voice model when it is not in memory
    "retranslate": 12,
    "refit": 12,
    "glossary": 30,
    "vocab": 40,
    "cast": 30,
    "library": 25,        # saving the episode's characters to the voice library
    "save_char": 10,
    "sample": 3,
    "test_llm": 6,
    "probe": 3,
}
_lock = threading.Lock()


def _load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(d):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    tmp.replace(FILE)


# the same steps with their work sent to Modal (cloud.py): learned apart, so switching does not spoil either estimate
# ("@cloud2": what was learned before the lines were voiced in batches, 2026-12-30, is several times too long)
CLOUD = {"prepare": 13, "transcribe": 17, "diarize": 5, "script": 6, "translate": 4, "voice": 9, "qc": 2, "mix": 4}   # 12 minutes of anime, every machine started cold (2026-12-30)


def _key(step):
    from . import cloud
    return step + "@cloud2" if step in CLOUD and cloud.on() else step


def rate(step):
    """Seconds per video minute for a step, where it runs now."""
    k = _key(step)
    r = _load().get(k)
    return r["rate"] if r else (CLOUD if k != step else DEFAULTS).get(step, 20)


def expect(step, minutes, share=1.0):
    return rate(step) * max(minutes, 0.1) * share


def learn(step, seconds, minutes):
    """Remember how long a whole-episode run of `step` took. Short or odd runs are ignored."""
    if minutes < 0.5 or seconds <= 0:
        return  # (actions are learned with minutes = 1)
    r = seconds / minutes
    step = _key(step)
    with _lock:
        d = _load()
        old = d.get(step)
        n = old["n"] if old else 0
        # the first measurement replaces the default; later ones are averaged, recent runs counting more
        new = r if not old else old["rate"] + (r - old["rate"]) * max(0.3, 1 / (n + 1))
        d[step] = {"rate": round(new, 2), "n": n + 1, "last": round(r, 2)}
        _save(d)


# Steps that work line by line: (seconds until the first line is back, seconds per line after that). In the cloud the first
# is the machines starting. Measured on 250 lines, seven machines side by side (2026-12-31). "fix": the misread lines again.
LINES = {"voice@cloud2": (120, 0.85), "qc@cloud2": (20, 0.12), "fix@cloud2": (45, 0.0), "fix": (0, 0.9)}
WARM = 6   # the same with the machine still up from the last task


def _lines(step):
    from . import cloud
    k = step + "@cloud2" if cloud.on() else step
    r = _load().get("lines:" + k)
    setup, each = (r["setup"], r["each"]) if r else LINES.get(k, (None, None))
    if setup is not None and step == "voice" and cloud.on() and cloud.warm_now():
        setup = min(setup, WARM)
    return setup, each


def lines(step, n, otherwise=0.0):
    """Expected seconds of a step over n lines: (until the first one is back, in all). Unknown here: `otherwise`."""
    setup, each = _lines(step)
    if setup is None:
        return 0.0, otherwise
    if step == "fix":  # few lines: most likely none is misread
        return 0.0, setup * min(1.0, n / 25) + each * n
    return setup, setup + each * n


def learn_lines(step, setup, each):
    from . import cloud
    k = "lines:" + (step + "@cloud2" if cloud.on() else step)
    with _lock:
        d = _load()
        old = d.get(k)
        mix = lambda name, new: round(new if not old else old[name] + (new - old[name]) * 0.4, 3)  # noqa: E731
        d[k] = {"setup": mix("setup", setup), "each": mix("each", each)}
        _save(d)


def action(kind):
    """Expected seconds of one action on this machine."""
    r = _load().get("action:" + kind)
    return r["rate"] if r else ACTIONS.get(kind, 10)


def learn_action(kind, seconds):
    if seconds <= 0:
        return
    learn("action:" + kind, seconds, 1.0)


def measured():
    """The actions done on this machine before, with their seconds."""
    return {k: round(action(k), 1) for k in ACTIONS if "action:" + k in _load()}


def episode(minutes, steps=("prepare", "transcribe", "diarize", "script", "translate", "voice", "qc", "mix")):
    """Expected seconds for processing a new episode end to end, and whether it is measured on this machine."""
    d = _load()
    return sum(expect(s, minutes) for s in steps), all(_key(s) in d for s in steps)


class Clock:
    """The time a job still needs, from what its running step has finished (count, or fraction for a step that has no
    pieces to count)."""

    RECENT = 90.0    # seconds of results the speed is taken from
    SETTLE = 12.0    # seconds over which a new estimate replaces the old one: by the clock, however often it is asked
    LATER = 1.0      # a finish that moves back does so by at most this many seconds per second: seen as standing still, not jumping

    def __init__(self):
        self.plan = 0.0          # expected seconds in all, 0 = unknown (for the queue)
        self.end = self.at = None
        self.state = "expected"  # starting: nothing back yet | measured | late: nothing back for much longer than usual | expected
        self.current = 0.0       # what the running step still needs
        self.shown = 0.0         # share of the time passed; the bar never goes back
        self.enter(0.0)

    def enter(self, setup=0.0):
        """A new step begins; setup: seconds it usually takes until its first result."""
        self.marks, self.total, self.unit, self.setup, self.zero = [], 0, "", setup, None

    def count(self, done, total, unit="句", now=None):
        if total != self.total or (self.marks and done < self.marks[-1][1]):
            self.marks = []
        self.total, self.unit = total, unit
        if not done and not self.setup:
            self.zero = (now or time.time(), 0)  # no start of its own to wait for: the speed counts from here
        if done > (self.marks[-1][1] if self.marks else 0):
            self.marks.append((now or time.time(), done))

    def fraction(self, f, now=None):
        if self.unit or f < 0.1:  # the first tenth is what steps report before anything is done
            return
        if not self.marks or f > self.marks[-1][1]:
            self.total = 1
            self.marks.append((now or time.time(), f))

    def shift(self, gap):
        """The job was paused this long."""
        self.marks = [(t + gap, d) for t, d in self.marks]
        self.zero = self.zero and (self.zero[0] + gap, 0)
        if self.end is not None:
            self.end += gap
            self.at += gap

    def speed(self):
        """Seconds per piece lately, and how many pieces that is judged by; None before two results."""
        marks = ([self.zero] if self.zero else []) + self.marks
        if len(marks) < 2:
            return None, 0
        t2, d2 = marks[-1]
        t1, d1 = next(m for m in marks if m[0] >= t2 - self.RECENT)
        if d1 == d2:
            t1, d1 = marks[-2]
        return (t2 - t1) / (d2 - d1), d2 - d1

    def _current(self, expect, start, now):
        spent = now - start
        if not self.marks:
            self.state = "starting" if self.unit else "expected"
            if self.unit and spent > (max(1.5 * self.setup, self.setup + 20) if self.setup else 1.5 * max(expect, 30)):
                self.state = "late"
            # over its usual time: held, not run down to nothing
            return max(expect - spent, expect - self.setup, 0.15 * expect)
        t2, d2 = self.marks[-1]
        left = self.total - d2
        if not left:  # everything is back; some steps have a little more to do
            return 0.0 if self.setup else max(0.0, min(expect - spent, 0.25 * expect))
        usual = max(expect - self.setup, 0.0) / (self.total or 1)
        if self.unit:
            each, n = self.speed()
        else:
            each, n = (t2 - start) / d2, d2
        w = min(1.0, n / (0.1 * self.total)) if each is not None else 0.0
        each = (each or 0.0) * w + usual * (1 - w)
        need, quiet = left * each, now - t2
        self.state = "measured" if w else "expected"
        if self.unit and left and quiet > 25 and len(self.marks) > 1:
            gaps = max(b[0] - a[0] for a, b in zip(self.marks, self.marks[1:]))
            if quiet > 2 * gaps:
                self.state = "late"
        return max(need - quiet, 0.3 * need)

    def remaining(self, steps, i, started, step_started, now=None):
        """steps: [(name, expected seconds)]; i: the running one."""
        if not started:
            return self.plan or None
        now = now or time.time()
        if i >= len(steps):
            steps, i = [("", 0.0)], 0
        start = step_started or started
        expect = steps[i][1]
        if not expect and not self.marks:
            return None
        cur = self.current = self._current(expect, start, now)
        # how the steps so far compare with what they usually take says something about the later ones, but not all:
        # trusted in proportion to how much is done, and at most half-way
        f = self.marks[-1][1] / self.total if self.marks else 0.0
        before, total = sum(e for _, e in steps[:i]), sum(e for _, e in steps) or 1.0
        done = before + expect * f
        k = ((start - started) + (now - start + cur) * f) / done if done > 0 else 1.0
        k = 1.0 + (min(max(k, 0.25), 4.0) - 1.0) * 0.5 * min(1.0, done / (0.5 * total))
        end = now + cur + sum(e for _, e in steps[i + 1:]) * k
        if self.end is not None:
            dt = max(now - self.at, 0.0)
            end = self.end + min((end - self.end) * (1 - math.exp(-dt / self.SETTLE)), self.LATER * dt)
        self.end, self.at = end, now
        rest = max(0.0, end - now)
        self.shown = max(self.shown, min(0.99, (now - started) / max(now - started + rest, 1e-6)))
        return rest
