"""Stage 3: who is speaking.

1. Embed every line (WeSpeaker).
2. Cluster only the reliable lines (≥1.2 s); short grunts and "…" carry too little voice.
3. Every line is assigned to the nearest real cluster; low-similarity assignments are flagged
   for the user instead of creating dozens of one-line "speakers".
4. Clusters are matched against the cross-project character library so recurring characters
   keep their names (and curated voice references) episode after episode.
"""
import json

import numpy as np

from . import voiceprint
from .media import SR
from .paths import LIBRARY

RELIABLE_SEC = 1.2
CLUSTER_DIST = 0.6        # average-linkage cosine distance; tuned on JJK S2 (Gojo/Geto/Yaga/Mei Mei)
GUESS_BELOW = 0.55        # line-to-cluster similarity under this → "speaker_guess"
MATCH_THRESHOLD = 0.6     # cluster-to-library similarity to auto-name a character


def embed_segments(vocals, segments):
    embs = {}
    for s in segments:
        a, b = int(s.start * SR), int(s.end * SR)
        if b - a < SR * 0.25:
            continue
        embs[s.id] = voiceprint.embed(vocals[a:b], SR)
    return embs


def cluster(embs: dict, durs: dict):
    """Returns ({seg_id: (cluster_idx, sim)}, [centroids]) with clusters sorted by size."""
    from sklearn.cluster import AgglomerativeClustering
    ids = list(embs)
    X = np.array([embs[i] for i in ids])
    rel = np.array([durs[i] >= RELIABLE_SEC for i in ids])
    if rel.sum() < 2:
        rel[:] = True
    if rel.sum() < 2:
        return {i: (0, 1.0) for i in ids}, [X.mean(0)]
    lab = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average", distance_threshold=CLUSTER_DIST).fit(X[rel]).labels_
    size = np.bincount(lab)
    keep = [k for k in range(len(size)) if size[k] >= 2] or list(range(len(size)))
    keep.sort(key=lambda k: -size[k])
    C = np.array([X[rel][lab == k].mean(0) for k in keep])
    C /= np.linalg.norm(C, axis=1, keepdims=True)
    sim = X @ C.T
    out = {i: (int(sim[n].argmax()), float(sim[n].max())) for n, i in enumerate(ids)}
    return out, list(C)


# ---------------- cross-project character library ----------------

def library():
    """[{id, name, series, emb(list), refs:[{file, text}], n}]"""
    f = LIBRARY / "characters.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def save_library(items):
    (LIBRARY / "characters.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def match_library(centroid, series=""):
    best, best_sim = None, 0.0
    for item in library():
        if series and item.get("series") and item["series"] != series:
            continue
        if not item.get("emb"):
            continue
        sim = voiceprint.cos(centroid, np.array(item["emb"]))
        if sim > best_sim:
            best, best_sim = item, sim
    return (best, best_sim) if best_sim >= MATCH_THRESHOLD else (None, best_sim)


def nearest_character(emb, centroids: dict):
    """centroids: {char_id: emb}. Returns (char_id, sim)."""
    best, best_sim = "", -1.0
    for cid, c in centroids.items():
        s = voiceprint.cos(emb, c)
        if s > best_sim:
            best, best_sim = cid, s
    return best, best_sim
