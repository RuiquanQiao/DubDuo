"""Stage 3½: read the script like a dubbing director, before anything is translated or voiced.

1. Measure how each original line is delivered (prosody.py): the LLM can't hear, so it gets a coarse
   "voice raised / quiet compared to how this character usually talks" hint next to the text.
2. Name the characters. Voice clustering only knows "角色 A"; the LLM reads the whole episode and
   uses what people say: self-introductions, being called by name and answering, how others refer
   to them, pronouns and speech style, plus the series cast list. Each name comes with evidence.
   Only placeholder names are touched; a confident guess renames, an unsure one is a suggestion.
   (It names whole voice clusters. Re-assigning single lines by text was measured to make speaker
   accuracy worse, see docs §15 第五轮, so line-level doubts are only shown as hints.)
3. Direct every line: emotion, intensity, delivery (whisper / shout / sob …), who it is said to,
   and a short acting note. Translation uses this to word the line, voicing uses it to pick an
   emotionally matching reference, and the user can correct any of it.
"""
import json
import re

import numpy as np

from . import control, llm, prosody, series
from .media import SR
from .project import is_placeholder

EMOTIONS = ["neutral", "happy", "playful", "tender", "sad", "angry", "fear", "surprise", "determined", "smug", "cold", "pain"]
DELIVERIES = ["normal", "soft", "whisper", "shout", "scream", "sobbing", "laughing", "mumble", "strained"]


def measure(project, vocals):
    """Fill seg.prosody for lines that don't have it. Returns the number measured."""
    todo = [s for s in project.segments if not s.prosody and s.dur >= 0.4]
    for s, f in zip(todo, prosody.features_all([vocals[int(s.start * SR):int(s.end * SR)] for s in todo])):
        s.prosody = f or {"none": True}
    return len(todo)


def baselines(project):
    by = {}
    for s in project.segments:
        if s.prosody and "pitch" in s.prosody:
            by.setdefault(s.speaker, []).append(s.prosody)
    return {c: prosody.baseline(v) for c, v in by.items()}


def line_arousal(seg, bases):
    if not seg.prosody or "pitch" not in seg.prosody:
        return None
    return prosody.arousal(prosody.relative(seg.prosody, bases.get(seg.speaker)))


def _voice_hint(a):
    if a is None:
        return ""
    return "much louder/higher than usual" if a >= 1.5 else "raised" if a >= 0.7 else "quieter than usual" if a <= -0.7 else ""


def _labels(project):
    """Short labels for the LLM: named characters keep their name, placeholders become A, B, C …"""
    out, n = {}, 0
    for c in project.characters:
        if is_placeholder(c.name) or c.name_source in ("", "ai"):
            out[c.id] = f"#{chr(65 + n) if n < 26 else n}"
            n += 1
        else:
            out[c.id] = c.name
    return out


def _usage():
    from .translate import _u
    return _u()


# ---------------------------------------------------------------- 2. names

def name_characters(project):
    """Ask the LLM who each voice cluster is. Returns [{cid, name, confidence, evidence, same_as}]."""
    labels = _labels(project)
    unknown = [c for c in project.characters if labels[c.id].startswith("#")]
    if not unknown:
        return []
    segs = sorted(project.segments, key=lambda s: s.start)
    script, size = [], 0
    for n, s in enumerate(segs):
        if not s.src:
            continue
        row = f"{n + 1} [{labels.get(s.speaker, '?')}] {s.src}"
        size += len(row)
        if size > 24000:
            break
        script.append(row)
    counts = {c.id: sum(1 for s in segs if s.speaker == c.id) for c in project.characters}
    cast = series.cast(project)
    gloss = [f"{g['src']} → {g['tgt']}" for g in series.glossary(project)]
    from .translate import names
    src, tgt = names(project)
    ja = project.src_lang == "ja"
    user = {
        "task": f"This is the {src} script of an episode of a video (anime, show, film or online video). Speakers were grouped by VOICE only, so each group label "
                "(#A, #B …) is one unknown person. Work out the character name of every #label group.",
        "how": [
            "A name said IN a line belongs to the person being spoken TO or talked ABOUT, never to the speaker of that line. "
            "E.g. line '[#F] 硝子！心配したんだよ' means #F is NOT 硝子; #F is talking to her. The group of the NEXT line, answering, often IS that person.",
            "Being called something by others ('#D calls #E 歌姫先輩') is evidence for #E, not for #D. Read each clue carefully: who says it, to whom.",
            "Strong clues: self-introductions" + (" (俺は…だ)" if ja else "") + ", others answering a vocative, what only that character "
            "would talk about (their job, their abilities, their known catchphrases), how they refer to themselves"
            + (" (俺/僕/私/あたし/わし) and sentence endings" if ja else "") + ", personality.",
            "Use what you know about this series' characters and this part of the story.",
            "The groups come from voice clustering and can be slightly impure: a few lines in a group may belong to someone else. "
            "Decide by the majority of a group's lines.",
            "Two groups can be the same person (the same actor calm vs shouting). Then give both the same name and set same_as.",
            "Each character normally gets ONE group. Before answering, check you did not give one name to two groups by mistake.",
            "Minor characters with no clue: name them by role in Chinese, e.g. 士兵, 店员, and confidence low.",
            "A group whose lines are SUNG lyrics (opening / ending theme, insert song) is not a character: set song true. "
            "Its lines must keep the original singing, not be dubbed.",
            "confidence: high = the script makes it clear; medium = strongly suggested; low = a guess.",
            "clues: first list the line numbers and what they show (who speaks, to whom). Then decide the name.",
            "evidence: for the user, in formal written Chinese (书面语, no colloquialisms), at most 40 characters, quoting the decisive line. Your reasoning belongs in clues, not here.",
            "Use the spelling of the series cast list when the character is in it; otherwise the name as the official "
            f"{tgt} release writes it (family name or given name, whichever the show mostly uses"
            + (", e.g. Gojo, Eren" if tgt == "English" else "") + "). A real person (a vlogger, a host) without a known name: "
            "name them by role in Chinese, e.g. 主讲人, 采访者.",
        ],
        "series_notes": series.context(project),
        "series_cast": cast,
        "glossary": gloss[:80],
        "groups": [{"label": labels[c.id], "lines": counts.get(c.id, 0)} for c in unknown],
        "already_named": [labels[c.id] for c in project.characters if not labels[c.id].startswith("#")],
        "script": script,
        "reply_format": {"characters": [{"label": "#A", "clues": "line 12: … / line 30: …", "name": "…", "confidence": "high|medium|low",
                                         "evidence": "…", "same_as": "#C or empty", "song": False}]},
    }
    res = llm.chat(usage=_usage(), temperature=0.1, timeout=300,
                   messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}])
    items = res.get("characters", []) if isinstance(res, dict) else res
    by_label = {v: k for k, v in labels.items()}
    shown = {lab: project.char(cid).name for lab, cid in by_label.items() if project.char(cid)}

    def readable(text):  # the evidence is shown to the user: "#G" means nothing there, the character's name does
        return re.sub(r"#(?:[A-Z]|\d+)(?![A-Za-z0-9])", lambda m: f"「{shown.get(m.group(), m.group())}」", text)
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or it.get("label") not in by_label or not str(it.get("name", "")).strip():
            continue
        out.append({"cid": by_label[it["label"]], "name": str(it["name"]).strip()[:40],
                    "confidence": it.get("confidence", "low") if it.get("confidence") in ("high", "medium", "low") else "low",
                    "evidence": readable(str(it.get("evidence", "")).strip())[:160],
                    "same_as": by_label.get(it.get("same_as") or "", ""), "song": it.get("song") is True})
    return out


def apply_names(project, guesses):
    """Rename placeholder characters the AI is sure about; keep unsure ones as suggestions.
    Returns (renamed, suggested) counts."""
    renamed = suggested = 0
    taken = {c.name for c in project.characters}
    for g in guesses:
        c = project.char(g["cid"])
        if not c or c.name_source in ("user", "subs", "library"):
            continue
        c.name_evidence = g["evidence"]
        if g.get("song"):
            # a voice group that sings: its melodic lines become song lines; the rest (groups can be impure) stays dialogue
            from . import songs
            songs.mark(project, {s.id for s in project.segments if s.speaker == c.id and (songs.melodic(s) or 0) >= 0.5})
            c.name_evidence = ""
            continue
        # only "high" renames: on the JJK test clip "medium" was right 2 times out of 3, and a wrong name
        # that looks official is worse than a suggestion one click away
        sure = g["confidence"] == "high" and not g["same_as"] and g["name"] not in taken
        if sure:
            taken.discard(c.name)
            c.name, c.name_source, c.ai_name = g["name"], "ai", ""
            taken.add(c.name)
            renamed += 1
        else:
            c.ai_name = g["name"] + (f"（可能与 {project.char(g['same_as']).name} 为同一角色）" if g["same_as"] and project.char(g["same_as"]) else "")
            suggested += 1
    return renamed, suggested


# ---------------------------------------------------------------- 3. direction

def direct(project, segs=None, progress=None, chunk=40):
    """Per-line acting direction. Returns ({seg_id: direction}, scene_summary). Stopped by the user
    (control.Stopped), the exception carries what was directed so far as .partial."""
    got = {}
    try:
        return _direct(project, segs, progress, chunk, got)
    except control.Stopped as e:
        e.partial = (got, project.scene or "")
        raise


def _direct(project, segs, progress, chunk, out):
    from .translate import names
    src, tgt = names(project)
    segs = sorted(segs or [s for s in project.segments if s.src], key=lambda s: s.start)
    allsegs = sorted(project.segments, key=lambda s: s.start)
    bases = baselines(project)
    name = {c.id: c.name for c in project.characters}
    summary = project.scene or ""
    for i in range(0, len(segs), chunk):
        part = segs[i:i + chunk]
        first = allsegs.index(part[0])
        before = [{"speaker": name.get(s.speaker, "?"), "ja": s.src} for s in allsegs[max(0, first - 6):first] if s.src]
        lines = []
        for s in part:
            row = {"id": s.id, "speaker": name.get(s.speaker, "?"), "ja": s.src, "seconds": round(s.dur, 1)}
            from . import emotion
            hint = emotion.describe(s.emotion) if s.emotion else _voice_hint(line_arousal(s, bases))
            if hint:
                row["voice"] = hint
            lines.append(row)
        user = {
            "role": f"You are the voice director of a {tgt} dub of this {src} video. Read the scene and decide how each line is performed.",
            "series_notes": series.context(project),
            "story_so_far": summary,
            "previous_lines": before,
            "lines": lines,
            "fields": {
                "emotion": EMOTIONS,
                "intensity": "0 flat · 1 mild · 2 clear · 3 extreme",
                "delivery": DELIVERIES,
                "to": "who the line is said to (character name), or empty if to nobody / self",
                "note": "acting note in formal written Chinese (书面语), at most 20 characters, e.g. 强忍怒气，压低声音 / 半开玩笑地挑衅",
                "sung": "true ONLY if the line is sung lyrics (opening / ending theme, insert song), not speech; otherwise false",
                "speaker_doubt": "ONLY if the words make it clear the labelled speaker cannot be right (e.g. they call themselves by "
                                 "another character's name): the name of who probably says it. Otherwise empty.",
            },
            "about_voice": "'voice' (when present) is measured from the original audio, against how this character usually "
                           "sounds: how worked up, how the intensity moves through the line, where the stress falls, held "
                           "sounds, voice cracks, breathiness, a line that breaks off, and whether it is a sudden turn from the "
                           "flow of the scene. Trust it for intensity and delivery; read the words for which emotion it is.",
            "reply_format": {"lines": [{"id": "…", "emotion": "…", "intensity": 2, "delivery": "…", "to": "", "note": "…", "sung": False, "speaker_doubt": ""}],
                             "story_so_far": "updated summary of the episode so far, in formal written Chinese, at most 200 characters"},
        }
        try:
            res = llm.chat(usage=_usage(), temperature=0.3, timeout=300,
                           messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}])
        except llm.LLMError:
            # direction is optional help: a batch that keeps failing is left without it, the episode goes on
            if i + chunk >= len(segs) and not out:
                raise
            if progress:
                progress(min(i + chunk, len(segs)) / len(segs))
            continue
        if isinstance(res, dict):
            summary = str(res.get("story_so_far") or summary)[:400]
            items = res.get("lines", [])
        else:
            items = res
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("id"):
                continue
            emo = it.get("emotion") if it.get("emotion") in EMOTIONS else "neutral"
            dl = it.get("delivery") if it.get("delivery") in DELIVERIES else "normal"
            try:
                inten = int(np.clip(int(it.get("intensity", 1)), 0, 3))
            except (TypeError, ValueError):
                inten = 1
            out[it["id"]] = {"emotion": emo, "intensity": inten, "delivery": dl, "to": str(it.get("to") or "")[:40],
                             "note": str(it.get("note") or "")[:40], "speaker_hint": str(it.get("speaker_doubt") or "")[:40], "by": "ai",
                             **({"sung": True} if it.get("sung") is True else {})}
        if progress:
            progress(min(i + chunk, len(segs)) / len(segs))
    return out, summary
