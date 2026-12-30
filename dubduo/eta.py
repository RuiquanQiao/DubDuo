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
          "voice": "配音", "qc": "回听校验", "mix": "合成音轨", "render": "导出", "review": "复查台词",
          "voice_load": "加载配音模型", "voice_line": "生成配音"}

# what a task is called in 设置 › 用量 (usage.py): the steps above run on their own, and these
TASKS = {**LABELS, "auto": "整集处理", "voice-line": "单句配音", "retranslate": "重新翻译单句", "refit": "调整译文时长", "glossary": "生成术语表",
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
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        tmp.replace(FILE)


def action(kind):
    """Expected seconds of one action on this machine."""
    r = _load().get("action:" + kind)
    return r["rate"] if r else ACTIONS.get(kind, 10)


def learn_action(kind, seconds):
    if seconds <= 0:
        return
    learn("action:" + kind, seconds, 1.0)


def actions():
    return {k: round(action(k), 1) for k in ACTIONS}


def episode(minutes, steps=("prepare", "transcribe", "diarize", "script", "translate", "voice", "qc", "mix")):
    """Expected seconds for processing a new episode end to end, and whether it is measured on this machine."""
    d = _load()
    return sum(expect(s, minutes) for s in steps), all(_key(s) in d for s in steps)


class Clock:
    """Remaining-time estimate for one job. `progress` is 0..1 and, for planned jobs, proportional to
    expected time (see pipeline._SubJob), so plan and observation measure the same thing."""

    MIN_ELAPSED = 8.0

    def __init__(self):
        self.plan = 0.0        # expected total seconds, 0 = unknown
        self.end = None        # smoothed absolute finish time
        self.at = 0.0

    def remaining(self, started, progress, now=None, steps=None, step=0, step_started=None):
        """steps: expected seconds per step (the plan); step: index of the running one, started at
        step_started. Steps differ in how far off the defaults they are (video decoding may be slow
        on one machine, the GPU fast), so the running step is judged by its own speed and only a
        damped overall factor from the finished steps is applied to the ones still to come."""
        if not started:
            return self.plan or None
        now = now or time.time()
        elapsed = now - started
        p = min(max(progress, 0.0), 0.999)
        if steps and len(steps) > 1 and step_started:
            rem = self._by_steps(steps, step, p, now - step_started, step_started - started)
        else:
            rem = self._overall(p, elapsed)
        if rem is None:
            return None
        return self._smooth(now, rem)

    def _overall(self, p, elapsed):
        observed = elapsed * (1 - p) / p if p > 0.02 and elapsed > self.MIN_ELAPSED else None
        if observed is None:  # no progress reported yet (one line being voiced): count the plan down by the clock
            return max(self.plan - elapsed, 0.08 * self.plan) if self.plan else None
        if not self.plan:
            return observed
        # the plan only covers the first stretch; by 15 % done this machine's real speed decides
        w = min(1.0, p / 0.15)
        return self.plan * (1 - p) * (1 - w) + observed * w

    def _by_steps(self, steps, i, p, in_step, done_time):
        total = sum(steps) or 1.0
        base = sum(steps[:i]) / total
        share = steps[i] / total if i < len(steps) else 0.0
        f = min(max((p - base) / share, 0.0), 0.999) if share else 1.0
        # how much slower/faster than planned the job is so far (finished steps + the running one), trusted
        # in proportion to how much was done and at most half-way: one slow step (video decoding) says
        # little about the others. Continuous in time, so the countdown doesn't jump at step changes;
        # a uniformly slow machine is caught by each step's own speed, and learn() fixes the defaults.
        planned_done = sum(steps[:i]) + steps[i] * f if i < len(steps) else total
        spent = done_time + in_step
        k = spent / planned_done if planned_done > 0 and spent > self.MIN_ELAPSED else 1.0
        k = 1.0 + (min(max(k, 0.25), 4.0) - 1.0) * 0.5 * min(1.0, planned_done / (0.5 * total))
        planned_cur = steps[i] * (1 - f) * k
        if f <= 0.05:  # a step that reports no progress of its own (loading a model): count it down by the clock
            cur = max(steps[i] * k - in_step, 0.08 * steps[i] * k)
        elif in_step > self.MIN_ELAPSED:
            w = min(1.0, f / 0.3)
            cur = planned_cur * (1 - w) + in_step * (1 - f) / f * w
        else:
            cur = planned_cur
        return cur + sum(steps[i + 1:]) * k

    def _smooth(self, now, rem):
        end = now + rem
        if self.end is not None and now - self.at < 30:
            end = self.end + (end - self.end) * 0.25  # smooth: no jumping countdown
        self.end, self.at = end, now
        return max(0.0, self.end - now)
