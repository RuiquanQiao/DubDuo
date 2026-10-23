"""Stage 4: translation written for dubbing, not for subtitles.

Any source language into any dub language (langs.py). The Japanese-specific rules (honorifics, names
kept in their Japanese reading) only apply when the source is Japanese.

Every line gets a syllable budget derived from the original line's duration, because a dub that
fits by wording sounds far better than one squeezed by time-stretching (human ADR practice).
The whole scene is sent at once so the model sees context, characters and running jokes.
"""
import re
import threading

from . import control, langs, llm

_local = threading.local()  # tokens spent by this thread since the last take_usage()


def _u():
    if not hasattr(_local, "u"):
        _local.u = {}
    return _local.u


def take_usage():
    """Tokens this thread spent since the last call; the caller books them on the project."""
    u = dict(_u())
    _u().clear()
    return u


DEFAULT_RATE = langs.rate("en")  # English syllables per second for natural dubbed speech; recalibrated per project

HONORIFIC_RULES = {
    "keep": "Keep Japanese honorifics as suffixes (Megumi-kun, Gojo-sensei, senpai). Keep name order as in the original.",
    # what professional English dubs do: the relationship is kept, the Japanese word is not
    "adapt": "Localize honorifics the way a professional English dub does: NEVER leave Japanese suffixes or titles (-san, -kun, "
             "-chan, -sama, -dono, senpai, sensei) in the English. Keep the person's NAME; only the suffix becomes English. Carry the same "
             "relationship in English: a polite -san to an adult "
             "or a servant → 'Miss Kuroi' / 'Mr. Nanami', or just the name between equals; -sama → 'Lady …' / 'Lord …' / 'Master' "
             "/ 'my lady'; -chan and -kun → the plain name or an affectionate nickname; senpai → the name; sensei → 'Mr. …' / "
             "'Ms. …', 'Teach', or the name. E.g. Kuroi-san → Miss Kuroi, Tengen-sama → Master Tengen, Riko-chan → Riko. A change in how someone refers to themselves or others (ore → boku, dropping a "
             "title) becomes a change in register and word choice, not a Japanese word.",
    "drop": "Drop honorifics entirely and use plain names, never Japanese suffixes or titles.",
}
# the same rule for a dub in another language than English
HONORIFIC_OTHER = {
    "keep": "Keep Japanese honorifics as they are (Megumi-kun, Gojo-sensei, senpai), written the way {tgt} fans write them.",
    "adapt": "Localize honorifics the way a professional {tgt} dub does: never leave Japanese suffixes or titles (-san, -kun, "
             "-chan, -sama, senpai, sensei) as Japanese words. Keep the person's name and carry the same relationship with the "
             "forms of address {tgt} speakers use.",
    "drop": "Drop honorifics entirely and use plain names, never Japanese suffixes or titles.",
}

# What of the original a dubbed line should not contain: the source's own script where the dub language is
# written differently (kana in an English or Chinese line, Hangul in an English one …), and honorific suffixes
# when they are not meant to be kept
_SCRIPT_RE = {"ja": re.compile(r"[ぁ-ゖァ-ヺ]"), "ko": langs.HANGUL, "zh": langs.HAN, "ru": langs.CYRILLIC,
              "ar": langs.ARABIC, "th": langs.THAI, "hi": langs.DEVANAGARI}
_JA_ALL = re.compile(r"[぀-ヿ㐀-鿿]")  # kana and kanji: in a line not written in Chinese characters
_SUFFIX = re.compile(r"\b[A-Za-z]+-(?:san|kun|chan|sama|dono|senpai|sensei|nee|nii)\b|\b(?:senpai|sensei)\b", re.I)


def leftover(text, honorifics, src="ja", tgt="en"):
    """The bit of the original a dubbed line should not contain, or ''."""
    a, b = langs.script(src), langs.script(tgt)
    pat = None
    if a != b and not (a == "zh" and b == "ja"):  # Japanese writes Chinese characters too
        pat = _JA_ALL if a == "ja" and b != "zh" else _SCRIPT_RE.get(a)
    m = pat.search(text or "") if pat else None
    if m:
        return m.group()
    if src == "ja" and b == "latin" and honorifics != "keep":
        m = _SUFFIX.search(text or "")
        if m:
            return m.group()
    return ""


def syllables(text: str, lang="en") -> int:
    """Spoken length of a line in the dub language (syllables; Chinese characters; Japanese morae)."""
    return langs.syllables(text, lang)


def budget(seg, rate=DEFAULT_RATE):
    return max(1, round(seg.dur * rate))


UNIT = {"zh": "Chinese characters (one syllable each)", "ja": "morae (kana count)", "ko": "Hangul syllable blocks"}


def unit(project):
    """What the syllable budget counts in the dub language."""
    return UNIT.get(langs.script(project.tgt_lang), "syllables")


def names(project):
    """(source language, dub language) as English names for the prompts."""
    src = project.src_lang if project.src_lang in langs.LANGS else "ja"
    return langs.name(src), langs.name(project.tgt_lang)


def _honorifics(project):
    if project.src_lang != "ja":
        return ""
    if project.tgt_lang == "en":
        return HONORIFIC_RULES.get(project.honorifics, HONORIFIC_RULES["keep"])
    return HONORIFIC_OTHER.get(project.honorifics, HONORIFIC_OTHER["keep"]).format(tgt=langs.name(project.tgt_lang))


def _system(project):
    from . import series
    src, tgt = names(project)
    notes = {c["name"]: c.get("notes", "") for c in series.cast(project)}
    chars = "\n".join(f"- {c.name}" + (f": {notes[c.name]}" if notes.get(c.name) else "") for c in project.characters if c.name) or "- (unknown)"
    gloss = "\n".join(f"- {g['src']} → {g['tgt']}" + (f" ({g['note']})" if g.get("note") else "") for g in series.glossary(project)) or "- (none)"
    story = f"\nWhat happens in this episode: {project.scene}\n" if project.scene else ""
    ja = project.src_lang == "ja"
    rules = [
        f"Each line has a syllable budget (≈ how long the original line is), counted in {unit(project)}. Stay within ±15% of it. "
        "Fit by rewording, never by cramming.",
        "Keep the speaker's personality and register (rough, cold, polite, childish …). Keep interjections short, the way "
        f"{tgt} speakers say them.",
        "Keep how each character addresses others: a given name stays the given name, a family name stays the family name; "
        "that choice shows how close they are." + (" (Geto says 悟 → \"Satoru\", never \"Gojo\".)" if ja else ""),
        f"Names and terms must follow the glossary exactly. Keep people's names as names; do not leave other {src} words "
        f"untranslated (written out in {src} or transliterated) unless the glossary keeps them as a term.",
        _honorifics(project),
        f"If a line is only a gasp/scream/laugh with no words, output it as a short {tgt} equivalent.",
        f"The {src} comes from speech recognition and may contain homophone mistakes"
        + (" (e.g. 樹齢 heard instead of 呪霊 in a sorcery anime)" if ja else "")
        + ". Translate what the speaker most plausibly SAID given the context (the lines around it, the video title, the "
        f"series notes). For EVERY line, write in \"said\" the {src} line as the speaker actually said it: copy the original "
        "character for character and change only the words that were misheard (fillers, stammers, repetitions and word "
        "order stay exactly as they are; nothing is polished). If a correction is made, mention it in \"note\".",
        "A line may contain two speakers when someone interrupts; translate it as one line anyway.",
        "If you are unsure of the meaning (pun, wordplay), still translate and explain in \"note\".",
        "A line may come with \"acting\" (emotion, delivery, who it is said to) from the voice director. Word and punctuate it so "
        "an actor would naturally deliver it that way: short and clipped when shouting or in pain, trailing off (\"…\") when "
        "hesitant, \"!\" only when the voice is actually raised. The voice is generated from your text, so punctuation matters.",
        "\"the original actor\" says what was measured in the original performance (stress, build-up, breaking off…). Use it to "
        f"understand what the line means to the character in this moment, then write what a {tgt} actor would say to carry "
        f"the same nuance. {tgt} word order may differ: do not copy where the original puts its stress or rise.",
        "\"note\" is for the user, a Chinese speaker: write it in Chinese.",
    ]
    return f"""You are the script adapter for a {tgt} dub of a {src} video (anime, film, show or online video).
Write natural spoken {tgt} that an actor can perform, matching each line's meaning, tone, and character voice.

Hard rules:
""" + "\n".join(f"- {r}" for r in rules if r) + f"""

Characters in this scene:
{chars}

Glossary:
{gloss}

Series / scene notes: {series.context(project) or '(none)'}
{story}"""


def _acting(s):
    d = s.direction or {}
    if not d.get("emotion"):
        return None
    parts = [d["emotion"] + (f" ×{d['intensity']}" if d.get("intensity") else "")]
    if d.get("delivery") and d["delivery"] != "normal":
        parts.append(d["delivery"])
    if d.get("to"):
        parts.append("to " + d["to"])
    if d.get("note"):
        parts.append(d["note"])
    from . import emotion
    heard = emotion.describe(s.emotion) if s.emotion else ""
    if heard:
        parts.append("the original actor: " + heard)
    return ", ".join(parts)


def _who(project, s):
    return project.char(s.speaker).name if project.char(s.speaker) else "?"


def _line_block(project, segs, rate):
    rows = []
    for s in segs:
        row = {"id": s.id, "speaker": _who(project, s), "original": s.src, "seconds": round(s.dur, 2), "syllable_budget": budget(s, rate)}
        if _acting(s):
            row["acting"] = _acting(s)
        if s.ref:
            row["reference_translation"] = s.ref
        if "asr_low" in s.flags:
            row["heard_uncertain"] = True
        if s.guess:
            row["probably_said"] = s.guess
        rows.append(row)
    return rows


def _following(project, seg, n):
    later = sorted((s for s in project.segments if s.start > seg.start and s.src and "song" not in s.flags), key=lambda s: s.start)
    return later[:n]


def _same_language(project, rows):
    """The reference subtitles are in the dub's language: they can be used as the dub script."""
    refs = " ".join(r.get("reference_translation", "") for r in rows)
    if not refs:
        return False
    want = langs.script(project.tgt_lang)
    return langs.script_of(refs) == want and (want != "latin" or project.tgt_lang == "en" or not re.search(r"\b(the|and|you)\b", refs, re.I))


def translate_batch(project, segs, rate=DEFAULT_RATE, context_before=(), progress=None, chunk=25, fix=None):
    """Translate many lines with scene context. Returns {seg_id: {"tgt":…, "note":…}}. Stopped by the user
    (control.Stopped), the exception carries the lines translated so far as .partial."""
    out = {}
    try:
        return _translate_batch(project, segs, rate, context_before, progress, chunk, fix, out)
    except control.Stopped as e:
        e.partial = out
        raise


def _translate_batch(project, segs, rate, context_before, progress, chunk, fix, out):
    import json
    src, tgt = names(project)
    failed = None
    for i in range(0, len(segs), chunk):
        part = segs[i:i + chunk]
        prev = [{"speaker": _who(project, s), "original": s.src, "dub": out.get(s.id, {}).get("tgt") or s.tgt}
                for s in (list(context_before) + segs[:i])[-8:]]
        after = [{"speaker": _who(project, s), "original": s.src} for s in _following(project, part[-1], 4)]
        user = {
            "translate_from": src, "translate_into": tgt,
            "previous_lines_for_context": prev,
            "lines": _line_block(project, part, rate),
            **({"following_lines_for_context": after} if after else {}),
            "reply_format": {"lines": [{"id": "…", "tgt": f"the line in {tgt}", "note": "optional short note",
                                        "said": f"the {src} line as actually said (the original, misheard words corrected)"}]},
        }
        if fix:  # a second pass for lines that came back with some of the original left in them
            for r in user["lines"]:
                if fix.get(r["id"]):
                    r["previous_attempt"] = fix[r["id"]]
            user["about_previous_attempt"] = (f"previous_attempt left {src} in the {tgt} (an honorific suffix or {src} script). "
                                              "Make the SMALLEST change that fixes only that, following the honorific rule. Keep "
                                              f"everything else exactly: meaning, names, wording, length. Do not re-interpret the {src}.")
        if any(r.get("probably_said") for r in user["lines"]):
            user["about_probably_said"] = (f"probably_said: the {src} was probably misheard; this is a guess of what was "
                                           "said, from the lines around it. Translate whichever of the two makes sense.")
        if any(r.get("heard_uncertain") for r in user["lines"]):
            user["about_heard_uncertain"] = (f"heard_uncertain: speech recognition was unsure of this line's {src}. It is "
                                             "probably misheard; work out from the lines around it what was really said.")
        if any("reference_translation" in r for r in user["lines"]):
            user["about_reference_translation"] = (
                f"These are the official {tgt} subtitles: use their wording as the line, word for word, whenever it fits "
                "the syllable budget (within about 25%) and belongs to this line alone. Change it only as much as needed when "
                "it is far too long or short, when one subtitle covers several lines (split it between them), or when it "
                "contradicts the honorific rule." if _same_language(project, user["lines"]) else
                "These are official subtitles. Use them to understand meaning and terminology, but rewrite for speaking and "
                "for the syllable budget; subtitles are condensed for reading.")
        try:
            res = llm.chat(usage=_u(), messages=[{"role": "system", "content": _system(project)}, {"role": "user", "content": json.dumps(user, ensure_ascii=False)}])
        except llm.LLMError as e:
            # one batch still failing after retries: its lines stay untranslated (flagged, one click to redo);
            # the rest of the episode goes on. Only when nothing at all came back is the run a failure.
            failed = e
            if progress:
                progress(min(i + chunk, len(segs)) / len(segs))
            continue
        for item in res.get("lines", []) if isinstance(res, dict) else res:
            if isinstance(item, dict) and item.get("id"):
                text = item.get("tgt", item.get("en", ""))  # some models keep the old key
                out[item["id"]] = {"tgt": str(text or "").strip(), "note": str(item.get("note", "")).strip(),
                                   "said": str(item.get("said") or "").strip()}
        if progress:
            progress(min(i + chunk, len(segs)) / len(segs))
    if failed and not out:
        raise failed
    return out


def suggest_glossary(project, limit=40):
    """Let the LLM pull out names, techniques and recurring terms so the user can fix them once."""
    import json
    from . import series
    src, tgt = names(project)
    text = "\n".join(s.src for s in sorted(project.segments, key=lambda s: s.start) if s.src)[:12000]
    have = {g["src"] for g in series.glossary(project)}
    user = {
        "task": f"From this {src} dialogue, list proper nouns that must be translated into {tgt} consistently: character names, "
                "places, organisations, techniques/abilities, special terms. Give the standard form used by the official "
                f"{tgt} release / fandom if you know it. Skip common words.",
        "series_notes": series.context(project),
        "dialogue": text,
        "reply_format": {"terms": [{"src": f"term in {src}", "tgt": f"term in {tgt}", "note": "name / technique / place …"}]},
    }
    res = llm.chat(usage=_u(), messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}], temperature=0.2)
    terms = res.get("terms", []) if isinstance(res, dict) else res
    return [t for t in terms if isinstance(t, dict) and t.get("src") and t.get("tgt") and t["src"] not in have][:limit]


def retranslate(project, seg, instruction="", n=3, rate=DEFAULT_RATE, target_syllables=None):
    """Re-translate ONE line following the user's instruction. Returns [{"tgt", "note", "syllables"}]."""
    import json
    src, tgt = names(project)
    idx = project.segments.index(seg)
    around = project.segments[max(0, idx - 4): idx + 3]
    ctx = [{"speaker": _who(project, s), "original": s.src, "dub": s.tgt, "this_line": s.id == seg.id} for s in around]
    want = target_syllables or budget(seg, rate)
    user = {
        "translate_from": src, "translate_into": tgt,
        "context": ctx,
        "line": {"original": seg.src, "current_dub": seg.tgt, "seconds": round(seg.dur, 2), "syllable_budget": want,
                 **({"reference_translation": seg.ref} if seg.ref else {}), **({"acting": _acting(seg)} if _acting(seg) else {}),
                 **({"probably_said": seg.guess, "about_probably_said": f"the {src} was probably misheard; this guess from "
                     "context may be what was said"} if seg.guess else {})},
        "user_instruction": instruction or "Give better alternatives.",
        "task": f"Write {n} different {tgt} versions of THIS line that follow the user instruction and fit the syllable budget. "
                "Make them genuinely different (wording, tone, length). Put the one you recommend first.",
        "reply_format": {"options": [{"tgt": "…", "note": "why / what changed"}]},
    }
    res = llm.chat(usage=_u(), messages=[{"role": "system", "content": _system(project)}, {"role": "user", "content": json.dumps(user, ensure_ascii=False)}], temperature=0.7)
    opts = res.get("options", []) if isinstance(res, dict) else res
    out = []
    for o in opts if isinstance(opts, list) else []:
        text = str((o.get("tgt") or o.get("en") or "") if isinstance(o, dict) else "").strip()
        if text:
            out.append({"tgt": text, "note": o.get("note", ""), "syllables": syllables(text, project.tgt_lang)})
    return out[:n]


def refit(project, seg, target_syllables, longer=False):
    """Ask for a shorter (or longer) version of the current line with an explicit syllable target."""
    how = ("Make it LONGER, e.g. add a natural interjection or the addressee's name" if longer
           else "Make it SHORTER without losing the key meaning or the character's tone")
    opts = retranslate(project, seg, f"{how}. Target about {target_syllables} {unit(project)}.", n=3, target_syllables=target_syllables)
    return sorted(opts, key=lambda o: abs(o["syllables"] - target_syllables))


def vocab(project, level="intermediate", limit=30):
    """Learning mode: pick useful expressions from the dub script, explained in Chinese."""
    import json
    _, tgt = names(project)
    lines = [{"id": s.id, "dub": s.tgt, "original": s.src} for s in sorted(project.segments, key=lambda s: s.start) if s.tgt]
    user = {
        "task": f"The user is a Chinese speaker learning {tgt} ({level}) by watching this video dubbed into {tgt}. "
                f"Pick up to {limit} expressions from the dub lines that are worth learning: idioms, phrasal verbs, "
                "natural spoken patterns, useful words. Skip trivial words and character names. For each give a short "
                "Chinese meaning and a one-line usage note in Chinese.",
        "lines": lines,
        "reply_format": {"items": [{"en": "expression as it appears", "zh": "中文意思", "note": "用法说明", "id": "line id"}]},
    }
    res = llm.chat(usage=_u(), messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}], temperature=0.3)
    items = res.get("items", []) if isinstance(res, dict) else res
    ids = {l["id"] for l in lines}
    return [{"en": i["en"], "zh": i.get("zh", ""), "note": i.get("note", ""), "seg": i.get("id") if i.get("id") in ids else ""}
            for i in items if isinstance(i, dict) and i.get("en")][:limit]
