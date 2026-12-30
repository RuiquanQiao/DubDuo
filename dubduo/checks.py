"""Cheap per-line checks that turn into flags in the editor's "需要看" filter."""
import re

# Lines that are only a gasp / laugh / grunt: dubbing these into English sounds worse than the
# original breath, so they default to "keep original" (the user can still switch them to dub).
_NONVERBAL = re.compile(r"^[\s…・.。、,!?！？～〜ー―っッんンぁ-ぉァ-ォあアうウえエおオはハふフへヘほホくクぐグひヒ]*$")
_FILLER_KANA = set("はハふフへヘほホくクぐグひヒあアうウえエおオんンっッぁぃぅぇぉァィゥェォ")


_WORDS = {"うん", "ううん", "ああ", "あぁ", "ええ", "はい", "おう", "へえ", "ほう"}  # short, but real answers ("yeah", "no", "huh")


def is_nonverbal(text: str) -> bool:
    t = (text or "").strip()
    if not t or re.sub(r"[\s…・.。、,!?！？～〜ー―]", "", t) in _WORDS:
        return False
    core = re.sub(r"[\s…・.。、,!?！？～〜ー―]", "", t)
    if not core:
        return True  # "…", "!?"
    return bool(_NONVERBAL.match(t)) and len(set(core) - _FILLER_KANA) == 0 and len(core) <= 6


def glossary(project):
    """Flag lines whose Japanese contains a glossary term but whose English doesn't use its translation."""
    from . import series
    terms = [(g["src"], g["tgt"].lower()) for g in series.glossary(project) if g.get("src") and g.get("tgt")]
    for s in project.segments:
        bad = bool(s.tgt) and any(src in s.src and tgt not in s.tgt.lower() for src, tgt in terms)
        s.flags = [f for f in s.flags if f != "glossary"] + (["glossary"] if bad else [])


def japanese_left(project):
    """Flag dubbed lines that still contain the original language (its script, or Japanese honorific suffixes
    the episode does not keep). The flag keeps its old name "ja_left"."""
    from .translate import leftover
    for s in project.segments:
        bad = bool(s.tgt) and bool(leftover(s.tgt, project.honorifics, project.src_lang, project.tgt_lang))
        s.flags = [f for f in s.flags if f != "ja_left"] + (["ja_left"] if bad else [])


def affected_by_glossary(project, old, new):
    """Lines whose Japanese contains a term that was added or whose translation changed."""
    before = {g["src"]: g["tgt"] for g in old if g.get("src")}
    changed = [g["src"] for g in new if g.get("src") and before.get(g["src"]) != g.get("tgt")]
    return [s.id for s in project.segments if s.tgt and not s.locked and any(c in s.src for c in changed)]


def cut(text, part):
    """A line's text in two for a split at `part` of its time: at the pause nearest to there, else between two words, else
    between two characters. Neither half is empty unless the text is a single character."""
    text = (text or "").strip()
    if len(text) < 2:
        return text, ""
    want = part * len(text)
    ends = [m.end() for m in re.finditer(r"[。、，！？…!?,.;；:：—]+[」』”\"']?\s*|\u3000", text)]
    words = [m.end() for m in re.finditer(r"\s+", text)]
    near = [i for i in ends if 0 < i < len(text) and abs(i - want) <= max(4, 0.3 * len(text))]
    at = min(near or [i for i in words if 0 < i < len(text)] or [min(max(round(want), 1), len(text) - 1)], key=lambda i: abs(i - want))
    return text[:at].strip(), text[at:].strip()
