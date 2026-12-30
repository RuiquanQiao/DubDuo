"""Proofreading the speech recognition: lines that make no sense in context are checked against the
subtitles burned into the picture, then corrected.

Why (JJK S2E03, 22 of 314 lines recognised with low confidence): Gojo's 「同化はなし！」 ("no merging,
then") was heard as 「どうかなし」 and translated "who knows!"; 「星漿体のガキ」 was heard as 「清掃隊のガキ」.
The words before and after usually give the answer, and many video files carry the subtitles in the
picture (fansubs: Chinese + Japanese), which read both lines exactly.

1. The language model reads the whole script (times, uncertain lines marked) and lists lines that look
   misheard, with what was probably said.
2. Without subtitle data in the file: if the picture has subtitles at all (a few dialogue frames are read
   first), the bottom of the frame is read (OCR) during each suspicious line.
3. The language model decides each line with that evidence; verify() keeps what the evidence supports.
   A correction read on screen is applied ("asr_screen", the recognised text kept in seg.heard; the
   on-screen translation becomes the line's reference). A correction from context alone is applied too
   ("asr_fixed", 2026-10-23: whoever edits an episode expects the text put right, not only its translation, e.g.
   「双飞的硕士」 → 「双非的硕士」), with what was heard kept in seg.heard and one click to put it back.
   The translator corrects lines this step missed the same way (translate.py "said", correct()).
"""
import json
import re
import threading

import numpy as np

from . import llm, media, series, songs
from .project import Project

BOTTOM = 0.30        # share of the frame height read for subtitles
CHUNK = 8            # runs of lines per language-model call (one call for a whole episode gave unstable answers)
SAMPLE = 6           # dialogue frames read to decide whether the picture carries subtitles at all
_TEXT = re.compile(r"[぀-ヿ一-鿿A-Za-z]")


_reading = threading.Lock()  # one picture at a time: the reader is not made for several


def _engine():
    from rapidocr import RapidOCR

    from . import models
    return models.get("ocr:rapidocr", lambda: RapidOCR(params={"Global.log_level": "error"}))


def screen_text(project: Project, times, progress=None):
    """Text in the bottom of the picture at each of the times (seconds of the episode): [[lines], …], top to bottom."""
    from . import analysis, control
    pngs = []
    for t in times:
        control.check()
        # the source, not the 720p preview copy: at 720p 「黒井さんじゃ」 was read as 「黒井からじゃ」
        pngs.append(media.subtitle_band(project.source, project.clip_start + t, BOTTOM) or b"")
    return analysis.run("read", pngs, progress=progress)


def read(png):
    """The lines of text in one picture."""
    import cv2
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
    if img is None:
        return []
    with _reading:
        r = _engine()(img)
    if not r.txts:
        return []
    # reading order: rows top to bottom, boxes on one row left to right
    rows = sorted(zip(r.boxes, r.txts, r.scores), key=lambda x: (round(float(np.mean(np.asarray(x[0])[:, 1])) / 24), float(np.min(np.asarray(x[0])[:, 0]))))
    return [t.strip() for _, t, sc in rows if sc >= 0.6 and len(_TEXT.findall(t)) >= 2]


def has_subtitles(project: Project, lines):
    """Does the picture carry subtitles? Read a few confidently recognised dialogue lines spread over the episode."""
    pool = [s for s in lines if s.dur >= 1.2 and "asr_low" not in s.flags]
    if len(pool) < 3:
        return False
    pick = [pool[int(i)] for i in np.linspace(0, len(pool) - 1, min(SAMPLE, len(pool)))]
    hits = sum(bool(x) for x in screen_text(project, [s.start + s.dur / 2 for s in pick]))
    return hits >= max(2, len(pick) // 2)


def _row(n, s):
    return {"line": n, "time": f"{int(s.start // 60):02d}:{s.start % 60:04.1f}", "ja": s.src,
            **({"uncertain": True} if "asr_low" in s.flags else {}), **({"subtitle": s.ref} if s.ref else {})}


def _items(res):
    """The reply's lines wherever the model put them: {"lines": […]}, a bare list, or one {"lines": […]} per item."""
    if isinstance(res, dict):
        if "id" in res or "line" in res:
            return [res]
        return [x for v in res.values() if isinstance(v, (list, dict)) for x in _items(v)]
    if isinstance(res, list):
        return [x for v in res for x in _items(v)]
    return []


def suspects(project: Project, lines):
    """{seg id: what was probably said} for lines the language model finds misheard."""
    from .translate import _u
    from .translate import names
    src = names(project)[0]
    user = {
        "task": f"This {src} video script comes from speech recognition, which mishears words: homophones, names and "
                "special terms of the series heard as common words, garbled syllables. Find the lines that do not make "
                "sense where they are, and say what the speaker most probably said.",
        "how": [
            "Read each line together with the lines around it: a follow-up often repeats the word that was misheard.",
            "Lines marked uncertain were recognised with low confidence; they are the most likely mistakes, but check every line.",
            "Use the series notes and the cast: names and terms of the series are often heard as ordinary words.",
            "subtitle, when given, is the official subtitle at that time (maybe another language): trust it for the meaning.",
            "Do not touch lines that make sense, interjections, or gasps. Do not polish wording; only fix what was misheard.",
        ],
        "series_notes": series.context(project),
        "cast": [c.name for c in project.characters if c.name and c.name_source != "song"],
        "glossary": [g["src"] for g in series.glossary(project)],
        "script": [_row(n + 1, s) for n, s in enumerate(lines)],
        "reply_format": {"lines": [{"line": 12, "probably": f"what was said, in {src}", "why": "short reason"}]},
    }
    res = llm.chat(usage=_u(), temperature=0.1, timeout=300, messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}])
    out = {}
    for it in _items(res):
        try:
            k = int(it.get("line")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if 0 <= k < len(lines):
            out[lines[k].id] = str(it.get("probably") or "").strip()
    return out


def groups(lines, todo):
    """Runs of neighbouring lines around the suspicious ones: [[index, …]]. A burned-in subtitle often holds two
    of our lines (JJK S2E03: 「相手は次」 + 「人質交換的な出方でくるだろ」), so they are decided together."""
    idx = sorted({n for n, s in enumerate(lines) if s.id in todo})
    out = []
    for n in idx:
        lo, hi = max(0, n - 1), min(len(lines) - 1, n + 1)
        if out and lo <= out[-1][-1] + 1:
            out[-1].extend(range(out[-1][-1] + 1, hi + 1))
        else:
            out.append(list(range(lo, hi + 1)))
    return out


def decide(project: Project, lines, todo, guesses, screen):
    """{seg id: {"ja": text, "basis": "screen"|"context", "translation": on-screen translation}} for every line the
    language model would change (checked by verify())."""
    items = []
    for g in groups(lines, todo):
        rows = []
        for n in g:
            s = lines[n]
            row = {"id": s.id, "heard": s.src, "seconds": round(s.dur, 1)}
            if s.id in todo:
                row["suspicious"] = True
            if guesses.get(s.id):
                row["probably"] = guesses[s.id]
            if s.ref:
                row["subtitle"] = s.ref
            if s.id in screen:
                row["on_screen_during_this_line"] = screen[s.id]
            rows.append(row)
        n0 = g[0]
        items.append({"before": [x.src for x in lines[max(0, n0 - 2):n0]], "lines": rows,
                      "after": [x.src for x in lines[g[-1] + 1:g[-1] + 3]]})
    out = {}
    from . import cloud
    parts = [items[i:i + CHUNK] for i in range(0, len(items), CHUNK)]
    ask = [lambda x=x: _decide(project, x) for x in parts]   # none needs another's answer
    for got in cloud.side_by_side(ask, 6) if parts and cloud.translates() else (f() for f in ask):
        out.update(got)
    return verify(lines, todo, screen, out)


def _decide(project, items):
    from .translate import _u
    from .translate import names
    src = names(project)[0]
    user = {
        "task": f"Each item is a short run of consecutive lines of a {src} video script from speech recognition. Lines marked "
                f"suspicious may be misheard. Give the {src} each line of the run actually says (in the field \"ja\").",
        "how": [
            f"on_screen_during_this_line is text read from the bottom of the picture (burned-in subtitles, often {src} "
            "plus a translation; maybe a sign). One subtitle often holds TWO of these lines, or only part of one. Split "
            "it: each line gets only the words its own audio says (compare with what was heard and how long it is); "
            "words of the neighbouring line stay in that line. Never copy the same words into two lines.",
            f"When the on-screen {src} holds the line, use it exactly (basis screen). Never mix in words of the other "
            "language.",
            "Without it, decide from the lines around, the series notes and probably (basis context); sure = true only "
            "when the context leaves no doubt (a name or term of the series heard as a similar-sounding word).",
            "When what was heard is right, return it unchanged. Lyrics shown on screen belong to a song, not to a line.",
            "translation: this line's part of the on-screen subtitle in the other language (basis screen only), else empty.",
        ],
        "series_notes": series.context(project),
        "glossary": [g["src"] for g in series.glossary(project)],
        "items": items,
        "reply_format": {"lines": [{"id": "…", "ja": f"the line in {src}", "basis": "screen|context", "sure": True, "translation": ""}]},
    }
    res = llm.chat(usage=_u(), temperature=0.1, timeout=400, messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}])
    out = {}
    for it in _items(res):
        if isinstance(it, dict) and it.get("id") and str(it.get("ja") or "").strip():
            out[it["id"]] = {"ja": str(it["ja"]).strip(), "basis": "screen" if it.get("basis") == "screen" else "context",
                             "sure": it.get("sure") is True, "translation": str(it.get("translation") or "").strip()}
    return out


def _norm(text):
    import unicodedata
    text = unicodedata.normalize("NFKC", text or "")  # ９９ → 99
    return songs._kana(re.sub(r"[「」『』（）()…・,、。.!?！？～〜ー―\-\s]", "", text or ""))


def verify(lines, todo, screen, got):
    """Keep only corrections the evidence supports:
    - "screen": every phrase of it must be in the text read from the picture around that line;
    - "context": only for suspicious lines, and only when the model is sure;
    - no line may take over words of its neighbour (a subtitle holding two lines, copied into both)."""
    pos = {s.id: n for n, s in enumerate(lines)}
    seen = {}
    for g in groups(lines, todo):
        joined = _norm("".join(x for n in g for x in screen.get(lines[n].id, [])))
        for n in g:
            seen[lines[n].id] = joined
    out = {}
    for sid, d in got.items():
        if sid not in pos or lines[pos[sid]].locked:
            continue
        s = lines[pos[sid]]
        if d["basis"] == "screen":
            parts = [p for p in re.split(r"[、。,.!?！？…\s]+", d["ja"]) if len(_norm(p)) >= 2]
            if not parts or not seen.get(sid) or not all(_norm(p) in seen[sid] for p in parts):
                d = {**d, "basis": "context", "translation": ""}
        if d["basis"] == "context":
            # a guess the subtitle on screen does not confirm stays a guess (JJK S2E03: 「桃鉄99年」 on screen,
            # the model "sure" of 「桃谷とか」)
            d = {**d, "translation": ""}
            if not (sid in todo and d["sure"]) or screen.get(sid):
                continue
        if d["ja"] == s.src and not d["translation"]:
            continue
        out[sid] = d
    # each line as the model split the subtitle (also lines it left unchanged), to catch words given to two lines
    final = {s.id: got[s.id]["ja"] if s.id in got else s.src for s in lines}
    for sid in list(out):
        n = pos[sid]
        mine, heard = _norm(out[sid]["ja"]), _norm(lines[n].src)
        for m in (n - 1, n + 1):
            if 0 <= m < len(lines):
                other = _norm(final[lines[m].id])
                if songs._shared(mine, other) >= 4 and songs._shared(heard, other) < 4:
                    out.pop(sid)
                    break
    return out


def run(project: Project, use_screen=True, progress=None, log=None):
    """Find, check and decide misheard lines; nothing applied yet. Returns ({id: decision}, picture has subtitles)."""
    lines = sorted([s for s in project.segments if s.src and not songs.is_song(s)], key=lambda s: s.start)
    if not lines:
        return {}, False
    guesses = suspects(project, lines)
    todo = {s.id for s in lines if (s.id in guesses or "asr_low" in s.flags) and not s.locked}
    if progress:
        progress(0.3)
    screen, burned = {}, False
    if todo and use_screen:
        try:
            burned = has_subtitles(project, lines)
        except Exception as e:  # noqa: BLE001  (no OCR available: decide from context alone)
            if log:
                log(f"未能读取画面字幕，仅按上下文校对：{type(e).__name__}: {e}")
        if burned:
            at = [(s.id, t) for s in lines if s.id in todo
                  for t in ((s.start + 0.35 * s.dur, s.start + 0.75 * s.dur) if s.dur >= 2.0 else (s.start + 0.5 * s.dur,))]
            for (sid, _), seen in zip(at, screen_text(project, [t for _, t in at], progress and (lambda f: progress(0.3 + 0.5 * f)))):
                for x in seen:
                    if x not in screen.setdefault(sid, []):
                        screen[sid].append(x)
            screen = {k: v for k, v in screen.items() if v}
    if not todo:
        return {}, burned
    return decide(project, lines, todo, guesses, screen), burned


def apply(project: Project, decisions):
    """Correct the lines the picture confirms; lines judged from context only get a suggestion (seg.guess) for
    the user and the translator, their Japanese stays: on JJK S2E03 context alone turned 天内 into 莉子 and
    呪霊 into 呪力 as confidently as it fixed 高専. Returns the ids whose Japanese or suggestion changed."""
    changed = []
    for s in project.segments:
        d = decisions.get(s.id)
        if not d or s.locked:
            continue
        ja = re.sub(r"(?<=[^\x00-\x7f])[ 　]+(?=[^\x00-\x7f])", "", d["ja"])  # line breaks of the on-screen subtitle
        if _norm(ja) == _norm(s.src):  # only spacing or punctuation differs: what was heard stands
            ja = s.src
        if d["basis"] == "screen":
            if d["translation"] and not s.ref:
                s.ref = d["translation"]
            s.flags = [f for f in s.flags if f not in ("asr_low", "asr_guess")]  # the picture settles it
            s.guess = ""
            if ja != s.src:
                s.heard = s.heard or s.src
                s.src = ja
                s.flags = [f for f in s.flags if f != "asr_screen"] + ["asr_screen"]
                changed.append(s.id)
        elif correct(s, ja):
            changed.append(s.id)
    return changed


def correct(s, said):
    """Correct a line's original from context: what was heard stays in s.heard (还原 in the editor puts it
    back), the line is marked "asr_fixed". Only real changes count, not spacing or punctuation. Returns True
    when the line changed."""
    said = re.sub(r"(?<=[^\x00-\x7f])[ 　]+(?=[^\x00-\x7f])", "", said or "").strip()
    if not said or s.locked or _norm(said) == _norm(s.src):
        return False
    s.heard = s.heard or s.src
    s.src, s.guess = said, ""
    s.flags = [f for f in s.flags if f not in ("asr_low", "asr_guess", "asr_fixed")] + ["asr_fixed"]
    return True
