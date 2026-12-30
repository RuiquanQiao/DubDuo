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

from . import layout, paths

_lock = threading.RLock()


@dataclass
class Take:
    """One generated voice take for a segment. Several takes can coexist; one is selected."""
    id: str
    file: str            # relative to project dir
    text: str            # the dub-language text it was generated from
    duration: float      # raw TTS duration (s)
    mode: str            # "timbre" | "performance"
    said: str = ""       # what the voice model was given: numbers and symbols written out (spoken.py); "" = before 2026-10-23
    perf_ref: str = ""
    similarity: float = 0.0   # voiceprint similarity to the character (0–1)
    speaker: str = ""         # character the take was voiced as (to detect stale takes after re-assignment)
    heard: str = ""           # what speech recognition heard in this take (qc.py)
    lang: str = ""            # language it speaks ("" = English, takes from before language choice)
    wer: float = -1.0         # word error rate of `heard` vs `text`; -1 = not checked
    arousal: Optional[float] = None  # how worked up the take sounds vs the character's other takes (prosody.arousal)
    prosody: dict = field(default_factory=dict)
    ver: str = ""             # DubDuo version that generated it ("" = before versions were recorded → 0.1.0)
    tts: str = ""             # voice model that spoke it ("" = before 2026-12-31, not recorded)
    created: float = field(default_factory=time.time)


@dataclass
class Segment:
    id: str
    start: float
    end: float
    speaker: str = ""         # character id
    src: str = ""             # transcript in the source language
    tgt: str = ""             # translation in the dub language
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
    # script reading (script.py): {emotion, intensity 0–3, delivery, to, note, speaker_hint, ver, by: "ai"|"user"}
    direction: dict = field(default_factory=dict)
    prosody: dict = field(default_factory=dict)  # measured delivery of the original line (prosody.py)
    emotion: dict = field(default_factory=dict)  # emotion curve of the original line, encoded (emotion.py)
    tgt_ver: str = ""         # version that wrote the current translation
    heard: str = ""           # recognised text before src was changed (lyric fragments cut, misheard words corrected)
    guess: str = ""           # what the line probably says, judged from context only (proofread.py): a suggestion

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
    library_id: str = ""      # its entry in the project's voice library (voicelib.py)
    dub: bool = True          # False = keep this character's original voice
    name_source: str = ""     # where the name came from: "" placeholder | user | ai | library | subs
    name_evidence: str = ""   # why the AI thinks this is the name (shown to the user)
    ai_name: str = ""         # AI's guess when it was not confident enough to rename


@dataclass
class Project:
    id: str
    name: str
    source: str               # absolute path of the source video
    source_url: str = ""      # the link it was downloaded from (download.py): fetched again when needed
    clip_start: float = 0.0
    clip_dur: float = 0.0
    duration: float = 0.0
    src_lang: str = "ja"      # spoken in the video: a code of langs.LANGS, or "auto" until recognition detects it
    tgt_lang: str = "en"      # the dub's language (langs.DUB)
    stage: str = "created"    # created → separated → transcribed → diarized → translated → voiced → rendered
    honorifics: str = "adapt"  # keep | adapt | drop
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
    series_id: str = ""        # the series (shown as 项目) this episode belongs to, see series.py
    episode: str = ""          # e.g. "S02E01"
    created_with: str = ""     # DubDuo version that created the project ("" = 0.1.0)
    runs: list = field(default_factory=list)    # [{stage, ver, at}] every finished stage run
    scene: str = ""            # script reading: short summary of what happens (context for translation)
    checked: dict = field(default_factory=dict)  # {"recover"|"songs"|"split": version}: line checks this episode went through
    running: dict = field(default_factory=dict)  # {kind, at} while a job works on it; left behind = the app closed mid-run
    failed: dict = field(default_factory=dict)   # {kind, error, at} of the last job that failed, until one of that kind succeeds
    exports: list = field(default_factory=list)  # [{kind, path, at, sig}] the exported videos (exports.py)

    # ---------- helpers ----------
    @property
    def dir(self) -> Path:
        """Inside its project's folder in the data folder (layout.py)."""
        return layout.episode_dir(self.id, self.series_id)

    def seg(self, sid) -> Segment:
        for s in self.segments:
            if s.id == sid:
                return s
        raise KeyError(sid)

    def find(self, sid) -> Optional[Segment]:
        """Like seg(), but None for a line that no longer exists (deleted or merged while a job ran)."""
        return next((s for s in self.segments if s.id == sid), None)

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
            paths.replace(tmp, self.dir / "project.json")

    @classmethod
    def from_json(cls, d):
        d = _known(cls, d)
        from . import langs  # episodes before language choice stored "Japanese" / "English"
        d["src_lang"], d["tgt_lang"] = langs.code(d.get("src_lang"), "ja"), langs.code(d.get("tgt_lang"), "en")
        chars = []
        for c in d.get("characters", []):
            if "name_source" not in c:  # before name tracking: anything not "角色 X" was named by the user
                c = dict(c, name_source="" if is_placeholder(c.get("name", "")) else "user")
            chars.append(Character(**_known(Character, c)))
        d["characters"] = chars
        segs = []
        for s in d.get("segments", []):
            s = _known(Segment, s)
            s["takes"] = [Take(**_known(Take, t)) for t in s.get("takes", [])]
            if s.get("offscreen") is False and "auto_offscreen" not in s:
                s["offscreen"] = None  # projects before auto detection: False was just the default
            segs.append(Segment(**s))
        d["segments"] = segs
        return cls(**d)

    @classmethod
    def load(cls, pid) -> "Project":
        with _lock:
            d = layout.find(pid)
            if d is None:
                raise FileNotFoundError(pid)
            return cls.from_json(json.loads((d / "project.json").read_text(encoding="utf-8")))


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


def _known(cls, d):
    """Drop keys this version doesn't know (a project saved by a newer DubDuo still opens)."""
    names = cls.__dataclass_fields__
    return {k: v for k, v in d.items() if k in names}


def is_placeholder(name):
    return not name or bool(re.fullmatch(r"角色 \S{1,3}|新角色|\?", name))


def new_id(prefix=""):
    return prefix + uuid.uuid4().hex[:8]


def slug(name):
    s = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_")
    return s[:40] or "project"


# Summaries of project.json files, keyed by path and remembered with the file's (mtime, size): a whole
# episode's project.json is 0.1-0.6 MB, and the home page used to parse every one several times per request
# (2026-11-10: /api/series took 0.3 s for 5 episodes). A file that changed on disk is read again.
_SUMMARY = {}
_SUMMARY_LOCK = threading.Lock()


def _summary(p, st):
    key = (st.st_mtime_ns, st.st_size)
    with _SUMMARY_LOCK:
        hit = _SUMMARY.get(p)
    if hit and hit[0] == key:
        return hit[1]
    d = json.loads(p.read_text(encoding="utf-8"))
    vers = {t.get("ver", "") for s in d["segments"] for t in s.get("takes", []) if t.get("id") == s.get("take_id")}
    x = {k: d[k] for k in ("id", "name", "stage", "duration", "created")} | {
        "lines": len(d["segments"]), "series_id": d.get("series_id", ""), "episode": d.get("episode", ""), "source": d.get("source", ""),
        "created_with": d.get("created_with", ""), "voice_versions": sorted(vers), "export_paths": [e.get("path", "") for e in d.get("exports", [])]}
    with _SUMMARY_LOCK:
        _SUMMARY[p] = (key, x)
    return x


def list_projects():
    """One summary per episode, newest change first. Each call returns fresh dicts (callers add keys to them)."""
    found = []
    for d in layout.episode_dirs():
        p = d / "project.json"
        try:
            found.append((p, p.stat()))
        except OSError:
            continue
    out = []
    for p, st in sorted(found, key=lambda x: x[1].st_mtime, reverse=True):
        try:
            x = _summary(p, st)
        except Exception:
            continue
        out.append({**x, "voice_versions": list(x["voice_versions"]), "export_paths": list(x["export_paths"])})
    return out


PALETTE = ["#e8590c", "#1c7ed6", "#2f9e44", "#ae3ec9", "#f08c00", "#0ca678", "#d6336c", "#4263eb", "#74b816", "#868e96"]
