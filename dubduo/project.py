"""Project = one video being dubbed. Stored as project.json plus media files in its own folder.

A project is a list of Segments (one spoken line each). Every stage reads and writes segments,
and each segment carries its own status so a single line can be redone without touching others.
"""
import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from .paths import PROJECTS

_lock = threading.RLock()


@dataclass
class Take:
    """One generated voice take for a segment. Several takes can coexist; one is selected."""
    id: str
    file: str            # relative to project dir
    text: str            # the English text it was generated from
    duration: float      # raw TTS duration (s)
    mode: str            # "timbre" | "performance"
    perf_ref: str = ""
    similarity: float = 0.0   # voiceprint similarity to the character (0–1)
    speaker: str = ""         # character the take was voiced as (to detect stale takes after re-assignment)
    heard: str = ""           # what an English ASR heard in this take (qc.py)
    wer: float = -1.0         # word error rate of `heard` vs `text`; -1 = not checked
    created: float = field(default_factory=time.time)


@dataclass
class Segment:
    id: str
    start: float
    end: float
    speaker: str = ""         # character id
    src: str = ""             # Japanese transcript
    tgt: str = ""             # English translation
    candidates: list = field(default_factory=list)  # alternative translations [{text, note}]
    note: str = ""            # translator note (pun, honorific choice …)
    perf_ref: str = ""        # performance reference: "" = this line's own original audio, or another segment id
    mode: str = ""            # "" = project default; "timbre" | "performance" | "original"
    takes: list = field(default_factory=list)
    take_id: str = ""         # selected take
    speed: float = 1.0        # applied time-stretch
    offset: float = 0.0       # manual nudge of dub start (s)
    fit: dict = field(default_factory=dict)  # last timing-fit report
    offscreen: Optional[bool] = None  # user's choice: True/False; None = use auto_offscreen
    auto_offscreen: bool = False      # no face on screen during the line (mouth.py) → may run longer
    ref: str = ""             # reference subtitle text overlapping this line (official subs etc.)
    speaker_confirmed: bool = False  # the user set/approved this line's speaker
    locked: bool = False      # locked lines are never overwritten by batch re-runs
    flags: list = field(default_factory=list)
    asr_conf: float = 1.0

    @property
    def dur(self):
        return self.end - self.start

    @property
    def is_offscreen(self):
        return self.auto_offscreen if self.offscreen is None else self.offscreen


@dataclass
class Character:
    id: str
    name: str
    color: str
    ref_segments: list = field(default_factory=list)  # segment ids used as voice reference
    library_id: str = ""      # link to cross-project voice library entry
    dub: bool = True          # False = keep original Japanese for this character


@dataclass
class Project:
    id: str
    name: str
    source: str               # absolute path of the source video
    clip_start: float = 0.0
    clip_dur: float = 0.0
    duration: float = 0.0
    src_lang: str = "Japanese"
    tgt_lang: str = "English"
    stage: str = "created"    # created → separated → transcribed → diarized → translated → voiced → rendered
    honorifics: str = "keep"  # keep | adapt | drop
    default_mode: str = "performance"
    glossary: list = field(default_factory=list)   # [{src, tgt, note}]
    context: str = ""          # series / scene notes for the translator
    reference_subs: str = ""   # optional official subtitles text used as translation reference
    characters: list = field(default_factory=list)
    segments: list = field(default_factory=list)
    created: float = field(default_factory=time.time)
    purpose: str = "private"   # private | own | licensed — what the user declared at creation (kept as a record)
    edited_at: float = 0.0     # last change that affects the dub track
    mixed_at: float = 0.0      # last time dub.m4a was rebuilt
    usage: dict = field(default_factory=dict)   # LLM tokens spent on this project {prompt_tokens, completion_tokens, calls}
    vocab: list = field(default_factory=list)   # learning mode: [{en, zh, seg, note}]

    # ---------- helpers ----------
    @property
    def dir(self) -> Path:
        return PROJECTS / self.id

    def seg(self, sid) -> Segment:
        for s in self.segments:
            if s.id == sid:
                return s
        raise KeyError(sid)

    def char(self, cid) -> Optional[Character]:
        return next((c for c in self.characters if c.id == cid), None)

    def take(self, seg: Segment) -> Optional[Take]:
        return next((t for t in seg.takes if t.id == seg.take_id), None)

    def to_json(self):
        return asdict(self)

    def add_usage(self, u):
        for k, v in (u or {}).items():
            self.usage[k] = self.usage.get(k, 0) + v

    def save(self):
        with _lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "project.json.tmp"
            tmp.write_text(json.dumps(self.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.dir / "project.json")

    @classmethod
    def from_json(cls, d):
        d = dict(d)
        d["characters"] = [Character(**c) for c in d.get("characters", [])]
        segs = []
        for s in d.get("segments", []):
            s = dict(s)
            s["takes"] = [Take(**t) for t in s.get("takes", [])]
            if s.get("offscreen") is False and "auto_offscreen" not in s:
                s["offscreen"] = None  # projects before auto detection: False was just the default
            segs.append(Segment(**s))
        d["segments"] = segs
        return cls(**d)

    @classmethod
    def load(cls, pid) -> "Project":
        with _lock:
            return cls.from_json(json.loads((PROJECTS / pid / "project.json").read_text(encoding="utf-8")))


def update(pid, fn):
    """Load the latest project, apply fn(project), save — under the lock. Background jobs use this so
    they never overwrite edits the user made in the editor while the job was running."""
    with _lock:
        p = Project.load(pid)
        before = json.dumps([(s.start, s.end, s.take_id, s.offset, s.mode, s.speaker) for s in p.segments] + [c.dub for c in p.characters])
        r = fn(p)
        after = json.dumps([(s.start, s.end, s.take_id, s.offset, s.mode, s.speaker) for s in p.segments] + [c.dub for c in p.characters])
        if before != after:
            p.edited_at = time.time()
        p.save()
        return p if r is None else r


def new_id(prefix=""):
    return prefix + uuid.uuid4().hex[:8]


def slug(name):
    s = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_")
    return s[:40] or "project"


def list_projects():
    out = []
    for p in sorted(PROJECTS.glob("*/project.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({k: d[k] for k in ("id", "name", "stage", "duration", "created")} | {"lines": len(d["segments"])})
        except Exception:
            continue
    return out


PALETTE = ["#e8590c", "#1c7ed6", "#2f9e44", "#ae3ec9", "#f08c00", "#0ca678", "#d6336c", "#4263eb", "#74b816", "#868e96"]
