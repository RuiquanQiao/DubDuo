"""A series groups the episodes of one show. In the UI it is the 项目 (project) and each video is an
episode (集); the code keeps the old names: Series = 项目, Project = 集. Every episode belongs to one.

What the episodes share:
- the cast: names, how each character talks (fed to script reading and translation)
- the glossary and series notes (fix "領域展開 → Domain Expansion" once, every episode uses it)
- the voice library (voicelib.py, the project folder's 声音库): each character's voiceprint and
  reference clips, collected from every episode, so episode 5 can borrow a scream recorded in episode 2

An episode's own glossary/notes still exist and win over the series' for that episode.
Stored as series.json in the project's own folder in the data folder (layout.py), which is named after it.
"""
import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field

from . import layout, paths
from .project import list_projects, new_id, slug, update


@dataclass
class Series:
    id: str
    name: str
    context: str = ""                             # series notes for the translator / script reader
    glossary: list = field(default_factory=list)  # [{src, tgt, note}]
    cast: list = field(default_factory=list)      # [{name, ja, notes}]  ja = how the name is written in Japanese
    honorifics: str = "adapt"
    src_lang: str = "auto"                        # default for new episodes (langs.py); each episode keeps its own
    tgt_lang: str = "en"
    created: float = field(default_factory=time.time)

    def save(self):
        f = layout.series_file(self.id)
        if f is None:  # a new project: its own folder
            d = layout.new_series_dir(self.name)
            layout.remember_series(self.id, d)
            f = d / layout.SERIES_FILE
        tmp = f.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")
        paths.replace(tmp, f)

    def to_json(self):
        return asdict(self)


def load(sid):
    if not sid:
        return None
    f = layout.series_file(sid)
    if f is None or not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    return Series(**{k: v for k, v in d.items() if k in Series.__dataclass_fields__})


def all_series():
    out = []
    for d in layout.series_dirs():
        try:
            data = json.loads((d / layout.SERIES_FILE).read_text(encoding="utf-8"))
            out.append(Series(**{k: v for k, v in data.items() if k in Series.__dataclass_fields__}))
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return sorted([s for s in out if s], key=lambda s: s.created)


def create(name, **kw):
    s = Series(id=f"{slug(name)}_{new_id()}", name=name.strip() or "未命名项目", **kw)
    s.save()
    return s


def delete(sid):
    """The project's settings go; its folder goes once its episodes have moved out (layout.sync)."""
    f = layout.series_file(sid)
    if f and f.exists():
        f.unlink()
        layout.forget()


def title_from(name):
    """A project title from an episode name: '[Spade] Shingeki no Kyojin - 87 (BDRip…)' → 'Shingeki no Kyojin'."""
    name = re.sub(r"\.(mkv|mp4|webm|mov|avi|flv|ts|m2ts)$", "", name.strip(), flags=re.I)
    t = re.sub(r"[\[【(（][^\]】)）]*[\]】)）]", " ", name)
    t = re.sub(r"[\[【(（][^\]】)）]*$", "", t)  # cut-off bracket at the end
    t = re.sub(r"[Ss]\d{1,2}[ ._-]?[Ee]\d{1,3}.*$|\s-\s*\d{1,3}\b.*$|\s-\s*$", "", t)
    t = re.sub(r"[\s._]+", " ", t).strip(" -_")
    if len(t) < 2:  # '[DBD-Raws][进击的巨人 最终季][完结篇][1080P]…': the title is one of the brackets
        tech = re.compile(r"raws|rip|\d{3,4}p|hevc|avc|x26\d|flac|aac|bit|mkv|mp4|字幕|简|繁|双语|^\d+$", re.I)
        parts = [p.strip() for p in re.findall(r"[\[【(（]([^\]】)）]+)", name)]
        t = next((p for p in parts if len(p) >= 2 and not tech.search(p)), "")
    return t or name.strip() or "未命名项目"


_adopting = threading.Lock()


def adopt_loose():
    """Give every episode without a (still existing) series one of its own, so nothing sits outside a
    project: episodes from before projects existed, or those of a project that was split up.
    Returns {episode id: its new project}."""
    with _adopting:
        have = {s.id for s in all_series()}
        loose = [x for x in list_projects() if x["series_id"] not in have]
        out = {}
        for x in loose:
            s = create(title_from(x["name"]))
            update(x["id"], lambda p, sid=s.id: setattr(p, "series_id", sid))
            out[x["id"]] = s.id
        return out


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
    """Notes for the language model: the series, the episode's own notes and the video's title (a title like
    「满身debuff的双非硕大厂学长…」 names words that speech recognition mishears, here 双非 heard as 双飞)."""
    s = of(project)
    parts = [f"Series: {s.name}. {s.context}".strip() if s else "", f"Video title: {project.name}" if project.name else "", project.context]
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


# a release file name rather than a title: fansub brackets with codec, resolution or source tags
RELEASE = re.compile(r"\b(?:\d{3,4}p|x26[45]|hevc|avc|bd-?rip|web-?(?:dl|rip)|bdrip|aac|flac|10-?bit|bd\d{3,4}p)\b", re.I)


def episode_name(stem):
    """The name an episode starts with: the title in a release file name ('[Group] Show - 05 [1080p HEVC]'
    → 'Show'), else the file name as it is. web/api.js epTitle shows older episodes the same way."""
    return title_from(stem) if RELEASE.search(stem) else stem


def guess_episode(path):
    """'…S02E05…' → 'S02E05', '… - 87 (BDRip…' → 'E87'."""
    import re
    name = str(path).replace("\\", "/").split("/")[-1]
    m = re.search(r"[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})", name)
    if m:
        return f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}"
    m = re.search(r"(?:第|EP?|[ _-])(\d{1,3})(?:話|话|集)?(?=[ _.\])-]|$)", name, flags=re.I)
    return f"E{int(m.group(1)):02d}" if m else ""
