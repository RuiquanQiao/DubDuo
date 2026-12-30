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


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def number(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{number(n // size)} {name}" + (f" {number(n % size)}" if n % size else "")


def _year(n):
    if n // 100 % 10 and n % 100 == 0:
        return f"{number(n // 100)} hundred"
    if 2000 <= n < 2010 or n % 1000 == 0:
        return number(n)
    return f"{number(n // 100)} " + (f"oh {number(n % 100)}" if n % 100 < 10 else number(n % 100))


_ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def _ordinal(n):
    head, sep, last = re.match(r"(.*?)([ -]?)([a-z]+)$", number(n)).groups()
    return head + sep + (_ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th"))


def plain(text):
    """English numbers and symbols written out by rule, for when the language model gives no usable answer. Plainer than
    its reading ("211" is a number here, not a name), but English: digits left in are read in the original's language."""
    import unicodedata
    t = unicodedata.normalize("NFKC", text)
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t)
    t = re.sub(r"([$€£¥])\s?(\d+(?:\.\d+)?)(\s?[kKmM]\b)?", lambda m: f"{m[2]}{m[3] or ''} " + {"$": "dollars", "€": "euros", "£": "pounds", "¥": "yuan"}[m[1]], t)
    t = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])(?!st\b|nd\b|rd\b|th\b|s\b)", " ", t)
    t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", lambda m: _ordinal(int(m[1])), t)
    t = re.sub(r"\b(\d{2}|[12]\d{3})s\b", lambda m: re.sub(r"y$", "ie", _year(int(m[1])) if len(m[1]) == 4 else number(int(m[1]))) + "s", t)
    t = re.sub(r"(\d+)\.(\d+)", lambda m: f"{number(int(m[1]))} point " + " ".join(number(int(d)) for d in m[2]), t)
    t = re.sub(r"\b(1[1-9]\d\d|20\d\d)\b(?!\s*(?:[kKmM]\b|%))", lambda m: _year(int(m[1])), t)
    t = re.sub(r"\d+", lambda m: number(int(m[0])) if len(m[0]) < 13 else " ".join(number(int(d)) for d in m[0]), t)
    for a, b in (("%", " percent"), ("&", " and "), ("@", " at "), ("+", " plus "), ("=", " equals "), ("/", " or "), ("#", " number ")):
        t = t.replace(a, b)
    return re.sub(r" +([,.!?;:])", r"\1", re.sub(r"\s+", " ", t)).strip()


def needs(text):
    return bool(NEEDS.search(text or ""))


def _key(project, text):
    return (project.tgt_lang, text)


def prepare(project, items):
    """Write out the lines that need it, in a few calls. items: [(segment, text)]. Fills the cache;
    a line without a usable answer is asked for once more, then say() writes it out by rule where there is one."""
    todo, seen = [], set()
    for s, t in items:
        k = _key(project, t)
        if needs(t) and k not in _cache and k not in seen:
            seen.add(k)
            todo.append((s, t))
    _ask(project, todo)
    _ask(project, [(s, t) for s, t in todo if _key(project, t) not in _cache])


def _ask(project, todo):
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
    return _cache.get(k) or (plain(text) if project.tgt_lang == "en" else text)
