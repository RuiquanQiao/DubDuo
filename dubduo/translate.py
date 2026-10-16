"""Stage 4: translation written for dubbing, not for subtitles.

Every line gets a syllable budget derived from the original line's duration, because a dub that
fits by wording sounds far better than one squeezed by time-stretching (human ADR practice).
The whole scene is sent at once so the model sees context, characters and running jokes.
"""
import re

from . import llm

import threading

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


DEFAULT_RATE = 4.3  # English syllables per second for natural dubbed speech; recalibrated per project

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

# Japanese left in an English line: kana/kanji, or honorific suffixes when they are not meant to be kept
_JA_SCRIPT = re.compile(r"[぀-ヿ㐀-鿿]")
_SUFFIX = re.compile(r"\b[A-Za-z]+-(?:san|kun|chan|sama|dono|senpai|sensei|nee|nii)\b|\b(?:senpai|sensei)\b", re.I)


def leftover(text, honorifics):
    """The Japanese bit an English line should not contain, or ''."""
    m = _JA_SCRIPT.search(text or "")
    if m:
        return m.group()
    if honorifics != "keep":
        m = _SUFFIX.search(text or "")
        if m:
            return m.group()
    return ""

_VOWELS = re.compile(r"[aeiouy]+")


def syllables(text: str) -> int:
    n = 0
    for w in re.findall(r"[A-Za-z']+", text.lower()):
        c = len(_VOWELS.findall(w))
        if w.endswith("e") and not w.endswith(("le", "ee")) and c > 1:
            c -= 1
        n += max(c, 1)
    n += len(re.findall(r"\d+", text)) * 2
    return n


def budget(seg, rate=DEFAULT_RATE):
    return max(1, round(seg.dur * rate))


def _system(project):
    from . import series
    notes = {c["name"]: c.get("notes", "") for c in series.cast(project)}
    chars = "\n".join(f"- {c.name}" + (f": {notes[c.name]}" if notes.get(c.name) else "") for c in project.characters if c.name) or "- (unknown)"
    gloss = "\n".join(f"- {g['src']} → {g['tgt']}" + (f" ({g['note']})" if g.get("note") else "") for g in series.glossary(project)) or "- (none)"
    story = f"\nWhat happens in this episode: {project.scene}\n" if project.scene else ""
    return f"""You are the ADR script adapter for an English dub of a Japanese anime.
Write natural spoken English that an actor can perform, matching each line's meaning, tone, and character voice.

Hard rules:
- Each line has a syllable budget (≈ how long the original line is). Stay within ±15% of it. Fit by rewording, never by cramming.
- Keep the speaker's personality and register (rough, cold, polite, childish …). Keep interjections short ("Huh?", "Tch.", "Wait—").
- Keep how each character addresses others: a given name stays the given name (Geto says 悟 → "Satoru", never "Gojo"),
  a family name stays the family name; that choice shows how close they are.
- Names and terms must follow the glossary exactly. Keep Japanese names as names (Gojo, Riko); do not leave other Japanese
  words in romaji (no "nani", "baka", "itadakimasu") unless the glossary keeps them as a term.
- {HONORIFIC_RULES.get(project.honorifics, HONORIFIC_RULES['keep'])}
- If a line is only a gasp/scream/laugh with no words, output it as a short English equivalent like "Ngh!" or "Ha!".
- The Japanese comes from speech recognition and may contain homophone mistakes (e.g. 樹齢 heard instead of 呪霊 in a sorcery anime). Translate what the speaker most plausibly SAID given the context, and mention the correction in "note".
- A line may contain two speakers when someone interrupts; translate it as one line anyway.
- If you are unsure of the meaning (pun, wordplay), still translate and explain in "note".
- A line may come with "acting" (emotion, delivery, who it is said to) from the voice director. Word and punctuate it so
  an actor would naturally deliver it that way: short and clipped when shouting or in pain, trailing off ("…") when
  hesitant, "!" only when the voice is actually raised. The voice is generated from your text, so punctuation matters.
- When the original actor stresses a word, put the English word carrying that meaning where English puts its stress:
  at the end of the phrase ("In that case… no merging!"), so the line peaks where the original peaks. When the original
  builds up toward the end, keep the strongest words last; when it breaks off, end the English abruptly too ("—").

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


def _line_block(project, segs, rate):
    rows = []
    for s in segs:
        who = project.char(s.speaker).name if project.char(s.speaker) else "?"
        row = {"id": s.id, "speaker": who, "ja": s.src, "seconds": round(s.dur, 2), "syllable_budget": budget(s, rate)}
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


def _english(project, rows):
    """The reference subtitles are in the dub's language (English): they can be used as the dub script."""
    refs = " ".join(r.get("reference_translation", "") for r in rows)
    return project.tgt_lang.lower().startswith("en") and bool(refs) and not re.search(r"[぀-ヿ一-鿿가-힣]", refs)


def translate_batch(project, segs, rate=DEFAULT_RATE, context_before=(), progress=None, chunk=25, fix=None):
    """Translate many lines with scene context. Returns {seg_id: {"en":…, "note":…}}."""
    import json
    out, failed = {}, None
    for i in range(0, len(segs), chunk):
        part = segs[i:i + chunk]
        prev = [{"speaker": project.char(s.speaker).name if project.char(s.speaker) else "?", "ja": s.src, "en": out.get(s.id, {}).get("en") or s.tgt}
                for s in (list(context_before) + segs[:i])[-8:]]
        after = [{"speaker": project.char(s.speaker).name if project.char(s.speaker) else "?", "ja": s.src}
                 for s in _following(project, part[-1], 4)]
        user = {
            "previous_lines_for_context": prev,
            "lines": _line_block(project, part, rate),
            **({"following_lines_for_context": after} if after else {}),
            "reply_format": {"lines": [{"id": "…", "en": "English line", "note": "optional short note"}]},
        }
        if fix:  # a second pass for lines that came back with Japanese left in them
            for r in user["lines"]:
                if fix.get(r["id"]):
                    r["previous_attempt"] = fix[r["id"]]
            user["about_previous_attempt"] = ("previous_attempt left Japanese in the English (an honorific suffix or Japanese script). "
                                              "Make the SMALLEST change that fixes only that, following the honorific rule. Keep "
                                              "everything else exactly: meaning, names, wording, length. Do not re-interpret the Japanese.")
        if any(r.get("probably_said") for r in user["lines"]):
            user["about_probably_said"] = ("probably_said: the Japanese was probably misheard; this is a guess of what was "
                                           "said, from the lines around it. Translate whichever of the two makes sense.")
        if any(r.get("heard_uncertain") for r in user["lines"]):
            user["about_heard_uncertain"] = ("heard_uncertain: speech recognition was unsure of this line's Japanese. It is "
                                             "probably misheard; work out from the lines around it what was really said.")
        if any("reference_translation" in r for r in user["lines"]):
            user["about_reference_translation"] = (
                "These are the official English subtitles: use their wording as the line, word for word, whenever it fits "
                "the syllable budget (within about 25%) and belongs to this line alone. Change it only as much as needed when "
                "it is far too long or short, when one subtitle covers several lines (split it between them), or when it "
                "contradicts the honorific rule." if _english(project, user["lines"]) else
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
                out[item["id"]] = {"en": str(item.get("en", "")).strip(), "note": str(item.get("note", "")).strip()}
        if progress:
            progress(min(i + chunk, len(segs)) / len(segs))
    if failed and not out:
        raise failed
    return out


def suggest_glossary(project, limit=40):
    """Let the LLM pull out names, techniques and recurring terms so the user can fix them once."""
    import json
    from . import series
    text = "\n".join(s.src for s in sorted(project.segments, key=lambda s: s.start) if s.src)[:12000]
    have = {g["src"] for g in series.glossary(project)}
    user = {
        "task": "From this anime dialogue, list proper nouns that must be translated consistently: character names, "
                "places, organisations, techniques/abilities, special terms. Give the standard English used by the official "
                "English release / fandom if you know it. Skip common words.",
        "series_notes": series.context(project),
        "dialogue": text,
        "reply_format": {"terms": [{"src": "日本語", "tgt": "English", "note": "name / technique / place …"}]},
    }
    res = llm.chat(usage=_u(), messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}], temperature=0.2)
    terms = res.get("terms", []) if isinstance(res, dict) else res
    return [t for t in terms if isinstance(t, dict) and t.get("src") and t.get("tgt") and t["src"] not in have][:limit]


def retranslate(project, seg, instruction="", n=3, rate=DEFAULT_RATE, target_syllables=None):
    """Re-translate ONE line following the user's instruction. Returns [{"en", "note", "syllables"}]."""
    import json
    idx = project.segments.index(seg)
    around = project.segments[max(0, idx - 4): idx + 3]
    ctx = [{"speaker": project.char(s.speaker).name if project.char(s.speaker) else "?", "ja": s.src, "en": s.tgt, "this_line": s.id == seg.id} for s in around]
    want = target_syllables or budget(seg, rate)
    user = {
        "context": ctx,
        "line": {"ja": seg.src, "current_en": seg.tgt, "seconds": round(seg.dur, 2), "syllable_budget": want,
                 **({"reference_translation": seg.ref} if seg.ref else {}), **({"acting": _acting(seg)} if _acting(seg) else {}),
                 **({"probably_said": seg.guess, "about_probably_said": "the Japanese was probably misheard; this guess from "
                     "context may be what was said"} if seg.guess else {})},
        "user_instruction": instruction or "Give better alternatives.",
        "task": f"Write {n} different English versions of THIS line that follow the user instruction and fit the syllable budget. "
                "Make them genuinely different (wording, tone, length). Put the one you recommend first.",
        "reply_format": {"options": [{"en": "…", "note": "why / what changed"}]},
    }
    res = llm.chat(usage=_u(), messages=[{"role": "system", "content": _system(project)}, {"role": "user", "content": json.dumps(user, ensure_ascii=False)}], temperature=0.7)
    opts = res.get("options", []) if isinstance(res, dict) else res
    return [{"en": o["en"].strip(), "note": o.get("note", ""), "syllables": syllables(o["en"])} for o in opts if isinstance(o, dict) and o.get("en")][:n]


def refit(project, seg, target_syllables, longer=False):
    """Ask for a shorter (or longer) version of the current line with an explicit syllable target."""
    how = ("Make it LONGER, e.g. add a natural interjection or the addressee's name" if longer
           else "Make it SHORTER without losing the key meaning or the character's tone")
    opts = retranslate(project, seg, f"{how}. Target about {target_syllables} syllables.", n=3, target_syllables=target_syllables)
    return sorted(opts, key=lambda o: abs(o["syllables"] - target_syllables))


def vocab(project, level="intermediate", limit=30):
    """Learning mode: pick useful English expressions from the dub script, explained in Chinese."""
    import json
    lines = [{"id": s.id, "en": s.tgt, "ja": s.src} for s in sorted(project.segments, key=lambda s: s.start) if s.tgt]
    user = {
        "task": f"The user is a Chinese speaker learning English ({level}) by watching this anime dubbed into English. "
                f"Pick up to {limit} expressions from the English lines that are worth learning: idioms, phrasal verbs, "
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
