"""What the voice model is given to say: the line written out as it is read aloud in the dub language.

Why (中国就业博主, 2026-10-23): the voice model reads digits in the language of the voice it imitates, not
the language it is told to speak. With a Chinese reference voice, "class of 2025" came out as 「二零二五」
(heard back as "class of Aisho"), "12k" as "Sharky", "20k" as "Archcake": 26 of 682 English lines had digits.
Which reading is right is a matter of the line ("2025" a year → "twenty twenty-five", "211" a tier of
Chinese universities → "two-one-one", "11k" a salary → "eleven K"), so the language model writes it,
with the original line next to it. The text the user sees and edits, and the subtitles, keep the digits;
the take records what was said (Take.said).
"""
import json
import re

from . import langs, llm, series

# what a voice model may read in the wrong language: digits, and symbols that stand for words
NEEDS = re.compile(r"[0-9０-９%％$€£¥@&#+=＋/]")
CHUNK = 40
_cache = {}


def needs(text):
    return bool(NEEDS.search(text or ""))


def _key(project, text):
    return (project.tgt_lang, text)


def prepare(project, items):
    """Write out the lines that need it, in a few calls. items: [(segment, text)]. Fills the cache;
    a failed call leaves those lines as written (the voice model then reads them as before)."""
    todo, seen = [], set()
    for s, t in items:
        k = _key(project, t)
        if needs(t) and k not in _cache and k not in seen:
            seen.add(k)
            todo.append((s, t))
    lang = langs.name(project.tgt_lang)
    for i in range(0, len(todo), CHUNK):
        part = todo[i:i + CHUNK]
        user = {
            "task": f"Each line below is {lang} dialogue that a text-to-speech voice will read aloud. Rewrite it exactly as "
                    f"a native {lang} speaker says it: spell out every number, year, date, time, percentage, amount, unit, "
                    "symbol and abbreviation with digits in words of that language, the way it is read in this context "
                    "(a year as a year, a salary like 20k as people say it, a code or name the way it is pronounced). "
                    "Change nothing else: same words, same order, same punctuation.",
            "context": series.context(project),
            "lines": [{"n": n + 1, "text": t, "original": s.src} for n, (s, t) in enumerate(part)],
            "reply_format": {"lines": [{"n": 1, "spoken": f"the line as read aloud, in {lang}"}]},
        }
        try:
            from .translate import _u
            res = llm.chat(usage=_u(), temperature=0.1, timeout=300, messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}])
        except llm.LLMError:
            continue
        rows = res.get("lines") if isinstance(res, dict) else res
        for r in rows if isinstance(rows, list) else []:
            try:
                n = int(r.get("n")) - 1
            except (TypeError, ValueError, AttributeError):
                continue
            said = str(r.get("spoken") or "").strip()
            if 0 <= n < len(part) and said and not re.search(r"[0-9０-９]", said):
                _cache[_key(project, part[n][1])] = said


def say(project, seg, text):
    """The text for the voice model (the written text when nothing needs writing out or it could not be done)."""
    if not needs(text):
        return text
    k = _key(project, text)
    if k not in _cache:
        prepare(project, [(seg, text)])
    return _cache.get(k, text)
