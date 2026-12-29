"""What every task used: tokens of the language model, seconds of rented graphics card (设置 › 用量).

One line of JSON per finished task in workspace/usage.jsonl, also for a task that failed or was stopped: it was paid for
all the same. A task is a job (pipeline.Job) or a single request (retranslate a line, suggest a glossary). Tokens are the
numbers the service reports. The cloud part is an estimate: the time the cards worked for this task and the two minutes
they stay ready afterwards, at the list price of the card. The exact bill is the one of the Modal account.
"""
import json
import threading
import time

from . import paths

FILE = paths.WORKSPACE / "usage.jsonl"
PRICE = {"L4": 0.80, "H100": 3.95}   # US dollars per hour, modal.com/pricing 2026-12
STEP = {"separate": "prepare", "whisper": "transcribe"}   # the work a card does (cloud_app.GPU) → its step; the rest is voice
_lock = threading.Lock()
_local = threading.local()
_job = None   # the meter of the job at work: its helper threads have none of their own


class Meter:
    def __init__(self, kind, pid="", step=lambda: ""):
        self.kind, self.pid, self.step, self.at = kind, pid, step, time.time()
        self.llm, self.cards, self.lock = {}, {}, threading.Lock()

    def tokens(self, model, prompt, completion):
        with self.lock:
            r = self.llm.setdefault((self.step(), model), [0, 0, 0])
            for i, n in enumerate((prompt, completion, 1)):
                r[i] += n

    def _card(self, work, gpu, idle, now):
        """Each kind of work has machines of its own. Books the time since the last change: the cards at work, or the ones still waiting for more."""
        c = self.cards.setdefault((work, gpu), {"busy": 0, "up": 0, "last": now, "seconds": 0.0})
        gone = now - c["last"]
        c["seconds"] += c["up"] * (gone if c["busy"] else min(gone, idle))
        if not c["busy"] and gone >= idle:
            c["up"] = 0
        c["last"] = now
        return c

    def begin(self, work, gpu, limit, idle, now=None):
        with self.lock:
            c = self._card(work, gpu, idle, time.time() if now is None else now)
            c["busy"] += 1
            c["up"] = max(c["up"], min(c["busy"], limit))

    def end(self, work, gpu, idle, now=None):
        with self.lock:
            self._card(work, gpu, idle, time.time() if now is None else now)["busy"] -= 1

    def record(self, status, idle=120):
        cloud = [{"step": STEP.get(w, "voice"), "gpu": g, "seconds": round(c["seconds"] + c["up"] * idle), "usd": round((c["seconds"] + c["up"] * idle) / 3600 * PRICE[g], 4)}
                 for (w, g), c in self.cards.items()]
        llm = [{"step": s, "model": m, "prompt": r[0], "completion": r[1], "calls": r[2]} for (s, m), r in self.llm.items()]
        return {"at": round(self.at), "seconds": round(time.time() - self.at), "kind": self.kind, "pid": self.pid, "status": status, "llm": llm, "cloud": cloud}


def current():
    return getattr(_local, "meter", None) or _job


def begin(kind, pid="", step=lambda: "", job=False):
    global _job
    m = _local.meter = Meter(kind, pid, step)
    if job:
        _job = m
    return m


def finish(m, status):
    """Never lets a full disk or the like fail the work it only describes."""
    global _job
    _local.meter = None
    if _job is m:
        _job = None
    if not m.llm and not m.cards:
        return
    try:
        row = {**m.record(status), **_episode(m.pid)}
        with _lock:
            _earlier()
            with FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        print("usage not recorded:", repr(e))


def _episode(pid):
    """Name and length are kept with the record: it stays readable after the episode is deleted."""
    if not pid:
        return {"name": "", "minutes": 0}
    from .project import Project
    try:
        p = Project.load(pid)
    except (OSError, ValueError, TypeError):
        return {"name": "", "minutes": 0}
    return {"name": p.name, "minutes": round((p.duration or p.clip_dur) / 60, 2)}


def _earlier():
    """The first time: the tokens each episode had counted before there were records per task."""
    if FILE.exists():
        return
    from . import layout
    from .project import Project
    rows = []
    for d in layout.episode_dirs():
        try:
            p = Project.load(d.name)
        except Exception:  # noqa: BLE001  (an unreadable episode has nothing to tell)
            continue
        u = p.usage or {}
        if u.get("calls"):
            rows.append({"at": round(p.edited_at or p.created), "seconds": 0, "kind": "earlier", "pid": p.id, "status": "done", "name": p.name,
                         "minutes": 0, "cloud": [], "llm": [{"step": "", "model": "", "prompt": u.get("prompt_tokens", 0),
                                                              "completion": u.get("completion_tokens", 0), "calls": u["calls"]}]})
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(rows, key=lambda r: r["at"])), encoding="utf-8")


def rows():
    with _lock:
        _earlier()
        text = FILE.read_text(encoding="utf-8")
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass  # the program was closed in the middle of a line
    return out


def csv():
    """One row per task, step and model (or card), for a spreadsheet."""
    import csv as c
    import io
    from . import eta
    f = io.StringIO()
    w = c.writer(f)
    w.writerow(["开始时间", "视频", "任务", "步骤", "结果", "用时（秒）", "模型或显卡", "调用次数", "输入 token", "输出 token", "显卡秒数", "估算费用（美元）"])
    for r in rows():
        head = [time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["at"])), r["name"], eta.TASKS.get(r["kind"], r["kind"])]
        for u in r["llm"]:
            w.writerow(head + [eta.LABELS.get(u["step"], ""), eta.STATUS.get(r["status"], ""), r["seconds"], u["model"], u["calls"], u["prompt"], u["completion"], "", ""])
        for u in r["cloud"]:
            w.writerow(head + [eta.LABELS.get(u["step"], ""), eta.STATUS.get(r["status"], ""), r["seconds"], u["gpu"], "", "", "", u["seconds"], u["usd"]])
    return "﻿" + f.getvalue()  # the mark Excel needs to read it as UTF-8
