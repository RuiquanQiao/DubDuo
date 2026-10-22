"""Cross-episode voice library: per character, a voiceprint plus reference clips from every episode.

Why more episodes help even though nothing is trained: the TTS only ever hears ~10 s of reference
per line, so what matters is *which* 10 s. A bigger pool lets DubDuo
- drop clips that don't sound like the character (music bleed, cross-talk, mislabelled lines),
- average the timbre over many clean clips instead of trusting one take,
- find a clip whose emotion matches the line being dubbed (a scream for a scream),
- recognise the character by voice in a new episode (voiceprint centroid).

Stored as workspace/library/characters.json plus one folder of wav clips per character.
Entry: {id, name, series, emb, n, episodes, refs: [{file, text, dur, ep, emotion, intensity, prosody, sim}]}
"""
import json
import threading
import time

import numpy as np

from . import media, prosody, voiceprint
from .media import SR
from . import paths
from .project import new_id

MATCH_THRESHOLD = 0.6     # cluster-to-library similarity to auto-name a character
CLEAN_SIM = 0.45          # a clip further than this from the character's voiceprint is not used as reference
PER_EPISODE = 14          # reference clips kept per character per episode
MAX_REFS = 90
LOCK = threading.RLock()  # every read-modify-write of characters.json (jobs and editor requests run in parallel)


def library():
    f = paths.library() / "characters.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def save_library(items):
    f = paths.library() / "characters.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def get(vid):
    return next((x for x in library() if x["id"] == vid), None)


def public(item):
    """Entry without the embedding (for the UI)."""
    return {k: v for k, v in item.items() if k not in ("emb", "contrib")} | {"clips": len(item.get("refs", []))}


def match(centroid, series=""):
    """Best library entry for a voice. Within a series only that series' characters are considered."""
    best, best_sim = None, 0.0
    for item in library():
        if series and item.get("series") != series:
            continue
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


def save_character(project, char, vocals, series=""):
    """Add (or refresh) this episode's contribution for one character. Returns the library entry."""
    own = [s for s in project.segments if s.speaker == char.id and s.dur >= 0.8 and "song" not in s.flags]  # singing is not their voice
    lines = [s for s in own if "speaker_guess" not in s.flags] or own
    if not lines:
        raise ValueError(f"「{char.name}」的台词不足")
    from . import diarize
    embs = diarize.embed_segments(vocals, lines)
    if not embs:
        raise ValueError(f"「{char.name}」缺少足够长的台词")
    with LOCK:  # read-modify-write of characters.json: the editor may rename or delete entries meanwhile
        return _merge(project, char, vocals, series, lines, embs)


def _merge(project, char, vocals, series, lines, embs):
    lib = library()
    item = next((x for x in lib if x["id"] == char.library_id), None) if char.library_id else None
    if item is None:
        item = next((x for x in lib if x["name"] == char.name and x.get("series", "") == series and series), None)
    if item is None:
        item = {"id": new_id("v"), "name": char.name, "series": series, "emb": [], "n": 0, "refs": [], "episodes": []}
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
    item["series"] = series or item.get("series", "")
    item["updated"] = time.time()

    vdir = paths.library() / item["id"]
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
    save_library(lib)
    char.library_id = item["id"]
    return item


def clips(item, exclude_ep=""):
    """Reference clips of a library entry from other episodes: [(audio, ref_dict)]."""
    out = []
    for r in item.get("refs", []):
        if r.get("ep") == exclude_ep:
            continue
        f = paths.library() / item["id"] / r["file"]
        if f.exists():
            out.append((media.read_mono(f), r))
    return out


def sample(item, n=3):
    """A few clips back to back (to hear who a library character is)."""
    refs = sorted(item.get("refs", []), key=lambda r: -r.get("sim", 0))[:n]
    gap = np.zeros(int(0.35 * SR), dtype=np.float32)
    parts = []
    for r in refs:
        f = paths.library() / item["id"] / r["file"]
        if f.exists():
            parts += [media.read_mono(f), gap]
    return np.concatenate(parts) if parts else gap


def rename(vid, name):
    with LOCK:
        lib = library()
        item = next((x for x in lib if x["id"] == vid), None)
        if item:
            item["name"] = name
            save_library(lib)
        return item


def remove(vid):
    import shutil
    with LOCK:
        save_library([x for x in library() if x["id"] != vid])
    d = paths.library() / vid
    if d.exists() and d.parent == paths.library():
        shutil.rmtree(d)
