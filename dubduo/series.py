"""A series (作品) groups the episodes of one show.

What the episodes share:
- the cast: names, how each character talks (fed to script reading and translation)
- the glossary and series notes (fix "領域展開 → Domain Expansion" once, every episode uses it)
- the voice library entries (voicelib.py): each character's voiceprint and reference clips, collected
  from every episode, so episode 5 can borrow a scream recorded in episode 2

An episode's own glossary/notes still exist and win over the series' for that episode.
Stored as workspace/series/<id>.json.
"""
import json
import time
from dataclasses import asdict, dataclass, field

from .paths import WORKSPACE
from .project import new_id, slug

DIR = WORKSPACE / "series"
DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class Series:
    id: str
    name: str
    context: str = ""                             # series notes for the translator / script reader
    glossary: list = field(default_factory=list)  # [{src, tgt, note}]
    cast: list = field(default_factory=list)      # [{name, ja, notes}]  ja = how the name is written in Japanese
    honorifics: str = "keep"
    created: float = field(default_factory=time.time)

    def save(self):
        tmp = DIR / f"{self.id}.json.tmp"
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(DIR / f"{self.id}.json")

    def to_json(self):
        return asdict(self)


def load(sid):
    if not sid:
        return None
    f = DIR / f"{sid}.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    return Series(**{k: v for k, v in d.items() if k in Series.__dataclass_fields__})


def all_series():
    out = []
    for f in sorted(DIR.glob("*.json")):
        try:
            out.append(load(f.stem))
        except (OSError, ValueError, TypeError):
            continue
    return sorted([s for s in out if s], key=lambda s: s.created)


def create(name, **kw):
    s = Series(id=f"{slug(name)}_{new_id()}", name=name.strip() or "未命名作品", **kw)
    s.save()
    return s


def delete(sid):
    f = DIR / f"{sid}.json"
    if f.exists():
        f.unlink()


# ---------------------------------------------------------------- what an episode actually uses

def of(project):
    return load(project.series_id)


def glossary(project):
    """Series glossary + the episode's own; the episode wins for the same Japanese term."""
    s = of(project)
    merged = {g["src"]: g for g in (s.glossary if s else []) if g.get("src")}
    merged.update({g["src"]: g for g in project.glossary if g.get("src")})
    return list(merged.values())


def context(project):
    s = of(project)
    parts = [f"Series: {s.name}. {s.context}".strip() if s else "", project.context]
    return "\n".join(p for p in parts if p)


def cast(project):
    s = of(project)
    return list(s.cast) if s else []


def add_to_cast(sid, names):
    """Remember character names confirmed in an episode, so the next episode can be named from them."""
    s = load(sid)
    if not s:
        return
    have = {c["name"] for c in s.cast}
    new = [n for n in names if n and n not in have]
    if new:
        s.cast += [{"name": n, "ja": "", "notes": ""} for n in new]
        s.save()


def guess_episode(path):
    """'…S02E05…' → 'S02E05', '… - 87 (BDRip…' → 'E87'."""
    import re
    name = str(path).replace("\\", "/").split("/")[-1]
    m = re.search(r"[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})", name)
    if m:
        return f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}"
    m = re.search(r"(?:第|EP?|[ _-])(\d{1,3})(?:話|话|集)?(?=[ _.\])-]|$)", name, flags=re.I)
    return f"E{int(m.group(1)):02d}" if m else ""
