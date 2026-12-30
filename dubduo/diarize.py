"""Stage 3: who is speaking.

Measured on a labelled benchmark (4 JJK clips with 7–10 speakers each from the
official subtitles' speaker field, plus the hand-labelled AoT Eren/Armin scene):

  old: agglomerative, threshold 0.6 ..................... 80 % correct, AoT split into 11 "characters"
  new: assign_labels() below ............................ 89 % correct, AoT split into 6
  (strict = each auto character counted as one person, duration-weighted)

Pipeline
1. Embed every line (WeSpeaker ResNet293).
2. Over-cluster the reliable lines (≥1.2 s) with a strict threshold → many small, pure clusters.
3. Keep clusters with ≥2 lines as seeds; merge seeds whose centroids are similar (same actor, calm vs shouting).
4. Assign every line to the nearest seed; re-estimate centroids from confident lines; repeat.
5. one_person(): groups that turn out to be the same voice are joined, and a group without enough real speech is
   not a person. A 40-minute video of one man talking came out as six characters: after step 4 two of the groups
   were 0.91 alike, and the 67 lines of "角色 D" were 0.7 s long at the median, too short for a voiceprint; the
   short lines resembled each other more than the man. Same score on the benchmark, one group for that video.
6. Each line gets a confidence = margin between best and second-best character.

User corrections are anchors: propagate() re-assigns the remaining unlocked lines using
centroids that include the corrected/locked lines, so one fix also fixes similar lines.
"""
import numpy as np

from . import voiceprint
from .media import SR
from .voicelib import MATCH_THRESHOLD  # noqa: F401  (kept importable from here)

RELIABLE_SEC = 1.2
SEED_DIST = 0.55          # strict over-clustering (cosine distance, average linkage)
SEED_MIN = 2
MERGE_SIM = 0.55          # merge seeds whose centroids are at least this similar
SAME_SIM = 0.60           # finished groups this similar are one person (different characters: at most 0.53, Gojo and Geto)
REAL_MIN = 2              # a person has at least this many lines of RELIABLE_SEC …
REAL_SHARE = 0.2          # … and they are at least this share of the group; below, it is short noises that sound alike
LOW_CONF = 0.10           # best-minus-second similarity margin under this → "speaker_guess"


def embed_segments(vocals, segments):
    cut = [(s.id, int(s.start * SR), int(s.end * SR)) for s in segments]
    cut = [(i, a, b) for i, a, b in cut if b - a >= SR * 0.25]
    return dict(zip([i for i, _, _ in cut], voiceprint.embed_all([vocals[a:b] for _, a, b in cut], SR)))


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


def one_person(X, dur, labels):
    """Labels after joining the groups that are one voice, and handing out the groups that are no person.
    labels: any values (character ids too); the larger group's label stays."""
    X, dur, lab = _norm(X), np.asarray(dur), np.array(labels)
    while True:
        ks = sorted(set(lab.tolist()), key=lambda k: -dur[lab == k].sum())
        if len(ks) < 2:
            return lab
        C = _centroids(X, dur, lab, ks)
        M = np.triu(C @ C.T, 1)
        i, j = np.unravel_index(np.argmax(M), M.shape)
        if M[i, j] >= SAME_SIM:
            lab[lab == ks[j]] = ks[i]
            continue
        real = [dur[lab == k] >= RELIABLE_SEC for k in ks]
        solid = [n for n, r in enumerate(real) if r.sum() >= REAL_MIN and r.mean() >= REAL_SHARE]
        if not solid or len(solid) == len(ks):
            return lab
        for n in [n for n in range(len(ks)) if n not in solid]:
            for x in np.where(lab == ks[n])[0]:
                lab[x] = ks[solid[int(np.argmax(C[solid] @ X[x]))]]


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
    pred = one_person(X, dur, pred)
    C = _centroids(X, dur, pred, np.arange(len(C)), C)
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


def nearest_character(emb, centroids: dict):
    """centroids: {char_id: emb}. Returns (char_id, sim)."""
    best, best_sim = "", -1.0
    for cid, c in centroids.items():
        s = voiceprint.cos(emb, c)
        if s > best_sim:
            best, best_sim = cid, s
    return best, best_sim


# ---------------------------------------------------------------- two speakers in one line
# Speech detection cuts lines at pauses, so a quick exchange ("…fewer sorcerer clans." / "Be a bit
# more serious, Satoru.") can end up as one line with one speaker. The dub then gives both halves one
# voice. Each pause inside a line is tried as a cut: the two sides are embedded separately and the
# line is split only when they sound like two different, well-known characters. On JJK S2E03 this
# found the mixed lines checked by hand. Two different characters can sound fairly alike as a whole
# (Gojo vs Geto 0.49–0.53), so only near-identical voices are ruled out. When clustering split one
# person in two (calm vs sobbing) a line of theirs may be split too; each half then still gets that
# person's voice, which costs nothing audible.

SPLIT_SIDE_SIM = 0.35      # the two halves must sound this different …
SPLIT_FIT = 0.55           # … each half clearly like its character …
SPLIT_CHARS_APART = 0.6    # … and the two characters not near-identical voices
SPLIT_MIN_SIDE = 0.6       # seconds on each side of the cut


def pauses(x, min_len=0.12):
    """Times (s, from the start of x) of the middle of quiet stretches inside a line."""
    hop = SR // 100
    env = np.array([np.sqrt(np.mean(x[i:i + hop] ** 2)) for i in range(0, len(x) - hop, hop)])
    if not len(env):
        return []
    low = env < max(env.max() * 0.12, 1e-4)
    out, i = [], 0
    while i < len(low):
        if not low[i]:
            i += 1
            continue
        j = i
        while j < len(low) and low[j]:
            j += 1
        if (j - i) / 100 >= min_len:
            out.append((i + j) / 2 / 100)
        i = j
    return out


def find_splits(vocals, segments, centroids: dict):
    """centroids: {char_id: emb} of the episode's characters. Returns [(seg_id, cut time, left char, right char)]."""
    C = {k: v / (np.linalg.norm(v) + 1e-9) for k, v in centroids.items()}
    out, cuts, sides = [], {}, []
    for s in segments:
        if s.dur < 2 * SPLIT_MIN_SIDE + 0.2:
            continue
        x = vocals[int(s.start * SR):int(s.end * SR)]
        cuts[s.id] = [c for c in pauses(x) if SPLIT_MIN_SIDE <= c <= s.dur - SPLIT_MIN_SIDE]
        sides += [part for c in cuts[s.id] for part in (x[:int(c * SR)], x[int(c * SR):])]
    prints = iter(voiceprint.embed_all(sides, SR))
    for s in segments:
        best = None
        for c in cuts.get(s.id, []):
            a, b = next(prints), next(prints)
            sim = float(a @ b)
            if sim >= SPLIT_SIDE_SIM:
                continue
            ca = max(C, key=lambda k: C[k] @ a)
            cb = max(C, key=lambda k: C[k] @ b)
            if ca == cb or C[ca] @ a < SPLIT_FIT or C[cb] @ b < SPLIT_FIT or C[ca] @ C[cb] >= SPLIT_CHARS_APART:
                continue
            if best is None or sim < best[0]:
                best = (sim, c, ca, cb)
        if best:
            out.append((s.id, round(s.start + best[1], 3), best[2], best[3]))
    return out
