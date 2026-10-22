"""Cross-episode voice library: per character, a voiceprint plus reference clips from every episode.

Why more episodes help even though nothing is trained: the TTS only ever hears ~10 s of reference
per line, so what matters is *which* 10 s. A bigger pool lets DubDuo
- drop clips that don't sound like the character (music bleed, cross-talk, mislabelled lines),
- average the timbre over many clean clips instead of trusting one take,
- find a clip whose emotion matches the line being dubbed (a scream for a scream),
- recognise the character by voice in a new episode (voiceprint centroid).

Each project (series.py) has its own: <project folder>/声音库/characters.json plus one folder of wav clips
per character, so it goes wherever the project's folder goes (renamed, moved, another data folder).
Projects never see each other's voices; every function takes the project's id (`sid`).
Entry: {id, name, emb, n, episodes, contrib, refs: [{file, text, dur, ep, emotion, intensity, prosody, sim}]}
"""
import json
import shutil
import threading
import time

import numpy as np

from . import layout, media, prosody, voiceprint
from .media import SR
from .paths import LIBRARY_NAME
from .project import new_id

MATCH_THRESHOLD = 0.6     # cluster-to-library similarity to auto-name a character
CLEAN_SIM = 0.45          # a clip further than this from the character's voiceprint is not used as reference
PER_EPISODE = 14          # reference clips kept per character per episode
MAX_REFS = 90
LOCK = threading.RLock()  # every read-modify-write of characters.json (jobs and editor requests run in parallel)
NO_PROJECT = "本集不属于任何项目，无法存入声音库。"


def folder(sid):
    """The project's voice library folder; None without a (still existing) project."""
    f = layout.series_file(sid) if sid else None
    return f.parent / LIBRARY_NAME if f and f.exists() else None


def library(sid):
    d = folder(sid)
    f = d / "characters.json" if d else None
    return json.loads(f.read_text(encoding="utf-8")) if f and f.exists() else []


def save_library(sid, items):
    d = folder(sid)
    if d is None:
        raise ValueError(NO_PROJECT)
    _write(d, items)


def _write(d, items):
    f = d / "characters.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def get(sid, vid):
    return next((x for x in library(sid) if x["id"] == vid), None)


def public(item):
    """Entry without the embedding (for the UI)."""
    return {k: v for k, v in item.items() if k not in ("emb", "contrib")} | {"clips": len(item.get("refs", []))}


def match(centroid, sid):
    """Best entry of the project's library for a voice."""
    best, best_sim = None, 0.0
    for item in library(sid):
        if not item.get("emb"):
            continue
        sim = voiceprint.cos(centroid, np.array(item["emb"]))
        if sim > best_sim:
            best, best_sim = item, sim
    return (best, best_sim) if best_sim >= MATCH_THRESHOLD else (None, best_sim)


def _pick(lines, embs, centroid, n):
    """Clean, varied reference lines: close to the voiceprint, 1–7 s, spread over different emotions."""
    scored = []
    for s in lines:
        if s.id not in embs or not (1.0 <= s.dur <= 7.0):
            continue
        sim = voiceprint.cos(embs[s.id], centroid)
        if sim < CLEAN_SIM:
            continue
        q = sim + 0.15 * min(s.dur, 4.0) / 4.0 + 0.1 * (s.asr_conf > 0.5) + 0.2 * s.speaker_confirmed
        scored.append((q, sim, s))
    scored.sort(key=lambda x: -x[0])
    out, seen = [], {}
    # round-robin over emotions so a character who mostly talks calmly still keeps their few shouts
    for q, sim, s in scored:
        emo = (s.direction or {}).get("emotion", "neutral")
        if seen.get(emo, 0) >= max(3, n // 3):
            continue
        seen[emo] = seen.get(emo, 0) + 1
        out.append((sim, s))
        if len(out) >= n:
            break
    return out


def save_character(project, char, vocals):
    """Add (or refresh) this episode's contribution for one character to its project's library.
    Returns the library entry."""
    if folder(project.series_id) is None:
        raise ValueError(NO_PROJECT)
    own = [s for s in project.segments if s.speaker == char.id and s.dur >= 0.8 and "song" not in s.flags]  # singing is not their voice
    lines = [s for s in own if "speaker_guess" not in s.flags] or own
    if not lines:
        raise ValueError(f"「{char.name}」的台词不足")
    from . import diarize
    embs = diarize.embed_segments(vocals, lines)
    if not embs:
        raise ValueError(f"「{char.name}」缺少足够长的台词")
    with LOCK:  # read-modify-write of characters.json: the editor may rename or delete entries meanwhile
        return _merge(project, char, vocals, lines, embs)


def _merge(project, char, vocals, lines, embs):
    sid = project.series_id
    lib = library(sid)
    item = next((x for x in lib if x["id"] == char.library_id), None) if char.library_id else None
    if item is None:
        item = next((x for x in lib if x["name"] == char.name), None)
    if item is None:
        item = {"id": new_id("v"), "name": char.name, "emb": [], "n": 0, "refs": [], "episodes": []}
        lib.append(item)
    ep_cent = np.mean(list(embs.values()), axis=0)
    ep_cent /= np.linalg.norm(ep_cent) + 1e-9
    # the episode's voiceprint is averaged from its clean lines only
    clean = [e for e in embs.values() if voiceprint.cos(e, ep_cent) >= CLEAN_SIM] or list(embs.values())
    emb = np.mean(clean, axis=0)
    eps = item.setdefault("episodes", [])
    if "contrib" not in item and item.get("emb"):  # entries saved by 0.1.0
        item["contrib"] = {"_legacy": {"emb": item["emb"], "n": item.get("n", 1)}}
    contrib = item.setdefault("contrib", {})  # per-episode (emb, n) so re-saving an episode replaces, not double counts
    contrib[project.id] = {"emb": emb.tolist(), "n": len(clean)}
    tot = sum(c["n"] for c in contrib.values())
    item["emb"] = (np.sum([np.array(c["emb"]) * c["n"] for c in contrib.values()], axis=0) / tot).tolist()
    item["n"] = tot
    if project.id not in eps:
        eps.append(project.id)
    item["name"] = char.name
    item["updated"] = time.time()

    vdir = folder(sid) / item["id"]
    vdir.mkdir(parents=True, exist_ok=True)
    for r in [r for r in item["refs"] if r.get("ep") == project.id]:
        (vdir / r["file"]).unlink(missing_ok=True)
    item["refs"] = [r for r in item["refs"] if r.get("ep") != project.id]
    cent = np.array(item["emb"])
    for sim, s in _pick(lines, embs, cent, PER_EPISODE):
        clip = vocals[int(s.start * SR):int(s.end * SR)]
        f = f"{project.id}_{s.id}.wav"
        media.write(vdir / f, clip)
        d = s.direction or {}
        item["refs"].append({"file": f, "text": s.src, "dur": round(s.dur, 2), "ep": project.id, "episode": project.episode,
                             "emotion": d.get("emotion", ""), "intensity": d.get("intensity", 0),
                             "prosody": s.prosody or prosody.features(clip) or {}, "sim": round(sim, 3)})
    if len(item["refs"]) > MAX_REFS:
        # keep the cleanest clips; never drop below a few per episode
        item["refs"].sort(key=lambda r: -r.get("sim", 0))
        drop = item["refs"][MAX_REFS:]
        item["refs"] = item["refs"][:MAX_REFS]
        for r in drop:
            (vdir / r["file"]).unlink(missing_ok=True)
    save_library(sid, lib)
    char.library_id = item["id"]
    return item


def clips(sid, item, exclude_ep=""):
    """Reference clips of a library entry from other episodes: [(audio, ref_dict)]."""
    out, d = [], folder(sid)
    for r in item.get("refs", []) if d else []:
        if r.get("ep") == exclude_ep:
            continue
        f = d / item["id"] / r["file"]
        if f.exists():
            out.append((media.read_mono(f), r))
    return out


def sample(sid, item, n=3):
    """A few clips back to back (to hear who a library character is)."""
    refs = sorted(item.get("refs", []), key=lambda r: -r.get("sim", 0))[:n]
    gap = np.zeros(int(0.35 * SR), dtype=np.float32)
    parts, d = [], folder(sid)
    for r in refs if d else []:
        f = d / item["id"] / r["file"]
        if f.exists():
            parts += [media.read_mono(f), gap]
    return np.concatenate(parts) if parts else gap


def rename(sid, vid, name):
    with LOCK:
        lib = library(sid)
        item = next((x for x in lib if x["id"] == vid), None)
        if item:
            item["name"] = name
            save_library(sid, lib)
        return item


def remove(sid, vid):
    d = folder(sid)
    if d is None:
        return
    with LOCK:
        save_library(sid, [x for x in library(sid) if x["id"] != vid])
    if vid and (d / vid).is_dir():
        shutil.rmtree(d / vid)


# ---------------------------------------------------------------- entries changing project

def _part(item, eps):
    """The share of an entry learned from the episodes `eps`, or None if they gave it nothing."""
    refs = [r for r in item.get("refs", []) if r.get("ep") in eps]
    contrib = {e: c for e, c in (item.get("contrib") or {}).items() if e in eps}
    if not refs and not contrib and not (set(item.get("episodes") or []) & eps):
        return None
    out = {k: v for k, v in item.items() if k not in ("refs", "contrib", "episodes", "series")}
    out |= {"refs": refs, "episodes": [e for e in item.get("episodes") or [] if e in eps], "contrib": contrib}
    if contrib:
        tot = sum(c["n"] for c in contrib.values())
        out["emb"] = (np.sum([np.array(c["emb"]) * c["n"] for c in contrib.values()], axis=0) / tot).tolist()
        out["n"] = tot
    return out


def _add(src_dir, item, sid):
    """Copy an entry (and its clips from `src_dir`) into the project's library; an entry with the same id is replaced."""
    dst = folder(sid)
    (dst / item["id"]).mkdir(parents=True, exist_ok=True)
    for r in item.get("refs", []):
        f = src_dir / item["id"] / r["file"]
        if f.is_file() and not (dst / item["id"] / r["file"]).exists():
            shutil.copy2(f, dst / item["id"] / r["file"])
    save_library(sid, [x for x in library(sid) if x["id"] != item["id"]] + [item])


def split(lib_dir, sid_of):
    """A project was split up (its series.json is gone): each episode takes what it contributed to the
    voices of the old library at `lib_dir` into its new project's. `sid_of` {episode id: new project}.
    The old library goes once everything has a new home."""
    f = lib_dir / "characters.json"
    if not f.is_file():
        return
    with LOCK:
        items = json.loads(f.read_text(encoding="utf-8"))
        for ep, sid in sid_of.items():
            if folder(sid) is None:
                continue
            for item in items:
                part = _part(item, {ep})
                if part is not None:
                    _add(lib_dir, part, sid)
        shutil.rmtree(lib_dir, ignore_errors=True)


def adopt_shared(log=print):
    """The voice library shared by every project (<data>/声音库, 2026-10-22, and before it <program>/workspace/
    library) into each project's own: an entry goes to the project it names, else to the project of the
    episodes it was learned from. Entries no project claims stay where they are. Safe to run again."""
    from . import paths
    from . import series as series_mod
    from .project import list_projects
    src = paths.data() / LIBRARY_NAME
    f = src / "characters.json"
    if not f.is_file():
        return
    with LOCK:
        items = json.loads(f.read_text(encoding="utf-8"))
        have = {s.id for s in series_mod.all_series()}
        ep_sid = {x["id"]: x["series_id"] for x in list_projects() if x["series_id"] in have}
        left = []
        for item in items:
            sids = {item["series"]} if item.get("series") in have else {ep_sid[e] for e in item.get("episodes") or [] if e in ep_sid}
            if not sids:
                left.append(item)
                continue
            for sid in sids:  # learned in episodes now in different projects: each takes its own part
                part = {k: v for k, v in item.items() if k != "series"} if len(sids) == 1 else \
                    _part(item, {e for e, s in ep_sid.items() if s == sid})
                if part is not None:
                    _add(src, part, sid)
        if left:
            log(f"{len(left)} voice library entries belong to no project; kept in {src}")
            for item in items:
                if item not in left and (src / item["id"]).is_dir():
                    shutil.rmtree(src / item["id"], ignore_errors=True)
            _write(src, left)
        else:
            shutil.rmtree(src, ignore_errors=True)
