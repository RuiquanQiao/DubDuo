"""Stage 3: who is speaking.

Measured on a labelled benchmark (poc/diar_bench.py: 4 JJK clips with 7–10 speakers each from the
official subtitles' speaker field, plus the hand-labelled AoT Eren/Armin scene):

  old: agglomerative, threshold 0.6 ..................... 80 % correct, AoT split into 11 "characters"
  new: assign_labels() below ............................ 89 % correct, AoT split into 6
  (strict = each auto character counted as one person, duration-weighted)

Pipeline
1. Embed every line (WeSpeaker ResNet293).
2. Over-cluster the reliable lines (≥1.2 s) with a strict threshold → many small, pure clusters.
3. Keep clusters with ≥2 lines as seeds; merge seeds whose centroids are similar (same actor, calm vs shouting).
4. Assign every line to the nearest seed; re-estimate centroids from confident lines; repeat.
5. Each line gets a confidence = margin between best and second-best character.

User corrections are anchors: propagate() re-assigns the remaining unlocked lines using
centroids that include the corrected/locked lines, so one fix also fixes similar lines.
"""
import json

import numpy as np

from . import voiceprint
from .media import SR
from .paths import LIBRARY

RELIABLE_SEC = 1.2
SEED_DIST = 0.55          # strict over-clustering (cosine distance, average linkage)
SEED_MIN = 2
MERGE_SIM = 0.55          # merge seeds whose centroids are at least this similar
LOW_CONF = 0.10           # best-minus-second similarity margin under this → "speaker_guess"
MATCH_THRESHOLD = 0.6     # cluster-to-library similarity to auto-name a character


def embed_segments(vocals, segments):
    embs = {}
    for s in segments:
        a, b = int(s.start * SR), int(s.end * SR)
        if b - a < SR * 0.25:
            continue
        embs[s.id] = voiceprint.embed(vocals[a:b], SR)
    return embs


def _norm(C):
    C = np.asarray(C, dtype=np.float32)
    return C / (np.linalg.norm(C, axis=-1, keepdims=True) + 1e-9)


def _centroids(X, dur, lab, ks, fallback=None):
    out = []
    for n, k in enumerate(ks):
        m = (lab == k) & (dur >= 1.0)
        if not m.any():
            m = lab == k
        out.append(X[m].mean(0) if m.any() else fallback[n])
    return _norm(out)


def _margin(sims):
    if sims.shape[1] < 2:
        return np.ones(len(sims))
    s = np.sort(sims, axis=1)
    return s[:, -1] - s[:, -2]


def assign_labels(X, dur):
    """Unsupervised: returns (labels 0..k-1 sorted by total speaking time, confidence per line)."""
    from sklearn.cluster import AgglomerativeClustering
    X = _norm(X)
    dur = np.asarray(dur)
    if len(X) == 0:
        return np.zeros(0, int), np.zeros(0)
    if len(X) == 1:
        return np.zeros(1, int), np.ones(1)
    rel = np.where(dur >= RELIABLE_SEC)[0]
    if len(rel) < 4:
        rel = np.arange(len(X))
    lab = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                  distance_threshold=SEED_DIST).fit(X[rel]).labels_
    size = np.bincount(lab)
    seeds = [k for k in range(len(size)) if size[k] >= SEED_MIN] or [int(np.argmax(size))]
    C = [X[rel][lab == k].mean(0) for k in seeds]
    C = list(_norm(C))
    while len(C) > 1:
        M = np.array(C) @ np.array(C).T
        np.fill_diagonal(M, -1)
        i, j = np.unravel_index(np.argmax(M), M.shape)
        if M[i, j] < MERGE_SIM:
            break
        c = _norm(C[i] + C[j])
        C = [x for n, x in enumerate(C) if n not in (i, j)] + [c]
    C = np.array(C)
    pred = (X @ C.T).argmax(1)
    for _ in range(3):
        ks = np.arange(len(C))
        C = _centroids(X, dur, pred, ks, C)
        new = (X @ C.T).argmax(1)
        if (new == pred).all():
            break
        pred = new
    # drop empty clusters, order by speaking time
    used = sorted(set(pred.tolist()), key=lambda k: -dur[pred == k].sum())
    remap = {k: n for n, k in enumerate(used)}
    pred = np.array([remap[k] for k in pred])
    C = C[used]
    return pred, _margin(X @ C.T)


# 0.6 occasionally moved a line the user had already looked at to the wrong speaker; 0.7 never did
# on the benchmark. Measured benefit is small (≈5 % fewer clicks), so it errs on the safe side.
PROPAGATE_SIM = 0.7


def propagate(X, labels, anchors: dict, changed=None):
    """After the user fixes a line, also fix lines that sound almost the same.

    anchors: {index: label} — every line the user set or locked; never changed here.
    changed: indices the user just corrected (default: all anchors).
    A non-anchor line is moved to a corrected line's speaker if that corrected line is its
    nearest anchor and the voices are very similar (cos > PROPAGATE_SIM). Everything else stays,
    so a fix can only ever repair, never scramble, the rest of the episode. (Re-clustering
    everything around the fix was tried and made the AoT scene worse: 92 % → 84 %.)
    Returns {index: new_label} for the lines that moved.
    """
    X = _norm(X)
    if not anchors:
        return {}
    A = np.array(sorted(anchors))
    changed = set(anchors) if changed is None else set(changed)
    S = X @ X[A].T
    moved = {}
    for i in range(len(X)):
        if i in anchors:
            continue
        j = A[int(np.argmax(S[i]))]
        if j in changed and S[i].max() > PROPAGATE_SIM and anchors[j] != labels[i]:
            moved[i] = anchors[j]
    return moved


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
