"""Subtitle import/export. Imported subtitles serve two purposes:
- Japanese subs → skip ASR (lines and text come from the file, timing is tightened to the voice)
- English/other subs → per-line translation reference; ASS 'Name' fields → speaker hints
"""
import re
from pathlib import Path

import pysubs2

JA = re.compile(r"[぀-ヿ一-鿿]")


def load(path):
    subs = pysubs2.load(str(path), encoding="utf-8")
    lines = []
    for ev in subs:
        if ev.is_comment:
            continue
        text = re.sub(r"\s+", " ", ev.plaintext.replace("\n", " ")).strip()
        if not text:
            continue
        lines.append({"start": ev.start / 1000, "end": ev.end / 1000, "text": text, "name": ev.name.strip(), "style": ev.style})
    return lines


def dialogue_only(lines, lang):
    """Heuristic filter for fansub ASS files that mix signs, karaoke, staff credits and two languages."""
    out = []
    for l in lines:
        st = l["style"].lower()
        if any(k in st for k in ("sign", "title", "staff", "op", "ed", "ruby", "screen", "tm-", "song", "kara", "note")):
            continue
        is_ja = bool(re.search(r"[぀-ヿ]", l["text"]))
        if lang == "ja" and not is_ja:
            continue
        if lang != "ja" and is_ja:
            continue
        out.append(l)
    # de-duplicate identical consecutive lines (common for top/bottom duplicates)
    dedup = []
    for l in out:
        if dedup and dedup[-1]["text"] == l["text"] and abs(dedup[-1]["start"] - l["start"]) < 0.3:
            continue
        dedup.append(l)
    return dedup


def guess_lang(lines):
    sample = " ".join(l["text"] for l in lines[:200])
    if re.search(r"[぀-ヿ]", sample):
        return "ja"
    if JA.search(sample):
        return "zh"
    return "en"


def overlap_text(lines, start, end):
    hits = [l["text"] for l in lines if l["end"] > start + 0.1 and l["start"] < end - 0.1]
    return " / ".join(dict.fromkeys(hits))


def overlap_name(lines, start, end):
    best, best_ov = "", 0.0
    for l in lines:
        ov = min(l["end"], end) - max(l["start"], start)
        if l["name"] and ov > best_ov:
            best, best_ov = l["name"], ov
    return best


MERGE_GAP = 0.3   # two lines this close …
MERGE_SHORT = 1.6  # … each this short, by different speakers: one subtitle with a dash per speaker
MERGE_SPAN = 4.0


def events(project, which):
    """[(start, end, text, name)]: one per line, except quick exchanges, which read better as one two-line
    subtitle ("- Huh?" / "- Get down!") than as two subtitles flashing by. The dub still voices each line
    with its own speaker; only the display is combined."""
    rows = []
    for s in sorted(project.segments, key=lambda s: s.start):
        text = s.tgt if which == "tgt" else s.src
        if which == "tgt" and "song" in s.flags:
            continue  # lyrics keep the original singing; the English track has no lyrics
        if text and (which != "tgt" or re.search("[A-Za-z0-9]", text)):  # a bare "..." for a breath is no subtitle
            rows.append([s.start, s.end, text, s.speaker])
    out = []
    for r in rows:
        last = out[-1] if out else None
        if (last and last[4] == 1 and r[3] != last[3] and r[0] - last[1] < MERGE_GAP and r[1] - r[0] < MERGE_SHORT
                and last[1] - last[0] < MERGE_SHORT and r[1] - last[0] <= MERGE_SPAN):
            last[1], last[2], last[4] = r[1], "- " + last[2] + "\\N- " + r[2], 2
            continue
        out.append(r + [1])
    return [(a, b, text, sp) for a, b, text, sp, _ in out]


def export(project, path: Path, which="tgt", offset=0.0):
    subs = pysubs2.SSAFile()
    subs.info["PlayResX"], subs.info["PlayResY"] = "1920", "1080"
    st = subs.styles["Default"]
    st.fontname, st.fontsize, st.outline, st.shadow, st.marginv = "Arial", 58, 3, 1, 60
    jp = st.copy()
    jp.fontname, jp.fontsize, jp.marginv = "Yu Gothic", 44, 20
    subs.styles["JA"] = jp
    name = lambda sp: project.char(sp).name if project.char(sp) else ""
    for kind in (["tgt", "src"] if which == "both" else [which]):
        for a, b, text, sp in events(project, kind):
            subs.append(pysubs2.SSAEvent(start=int((a - offset) * 1000), end=int((b - offset) * 1000), text=text, name=name(sp),
                                         style="JA" if which == "both" and kind == "src" else "Default"))
    subs.sort()
    subs.save(str(path))
    return path
