"""Which lines are sung: opening and ending themes, insert songs. Those keep the original singing.

Neither ear nor text alone is enough (measured on JJK S2E03):
- Sound: singing holds notes, speech glides (prosody "steady" / "notes"). The theme songs separate
  cleanly, but a character sobbing through a monologue over music is almost as steady.
- Music in the background says nothing: dialogue is often spoken over music.
- Text: lyrics read like lyrics (imagery, repetition, no reply to anyone), and the opening and ending
  sit where they always sit. The speech recogniser garbles singing, which is a clue too.
So the language model reads the whole script with each line's time and how melodic it sounds, and
decides by meaning; the measurement then vetoes lines that are clearly spoken. Without a language
model only long runs of clearly melodic lines count as a song.

Song lines: flag "song", mode "original", speaker = the 歌曲 character (not dubbed). They stay out of
voice clustering and the voice library, and are not translated. The user can undo it per line.
"""
import json

import numpy as np

from . import llm, prosody, series
from .media import SR
from .project import PALETTE, Character, new_id

NAME = "歌曲"
SPOKEN = 0.55          # steadiness below this: clearly speech, whatever the text looks like
MELODIC = (0.72, 1.2)  # steadiness, held notes per second: sounds sung


def measure(project, vocals, progress=None):
    """Delivery features (incl. steadiness) for lines that lack them. Returns the number measured."""
    todo = [s for s in project.segments if s.dur >= 0.4 and "steady" not in (s.prosody or {})]
    for n, s in enumerate(todo):
        f = prosody.features(vocals[int(s.start * SR):int(s.end * SR)])
        s.prosody = f or {"none": True, "steady": 0.0}
        if progress and n % 10 == 0:
            progress(n / len(todo))
    return len(todo)


def melodic(s):
    p = s.prosody or {}
    if "steady" not in p or s.dur < 1.0:
        return None
    return round(min(1.0, max(0.0, (p["steady"] - 0.55) / 0.25) * 0.6 + max(0.0, min(1.0, (p.get("notes", 0) - 0.6) / 1.2)) * 0.4), 2)


def _sounds_sung(s):
    p = s.prosody or {}
    return s.dur >= 1.0 and p.get("steady", 0) >= MELODIC[0] and p.get("notes", 0) >= MELODIC[1]


def _fmt(t):
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def ask(project, segs):
    """The language model's verdict: set of segment ids that are sung."""
    rows = []
    for n, s in enumerate(segs):
        m = melodic(s)
        rows.append(f"{n + 1} [{_fmt(s.start)}–{_fmt(s.end)}]" + (f" melodic={m}" if m is not None else "") + f" {s.src}")
    user = {
        "task": "This is the Japanese speech-recognition script of one anime episode, with times. Find every line that is SUNG "
                "(opening theme, ending theme, insert song), so it keeps the original singing instead of being dubbed.",
        "how": [
            "Judge by what the words are. Lyrics: imagery and feelings, repetition, no reply to anyone, not part of the scene's "
            "conversation. Dialogue: people talking to each other about what is happening, even when music plays underneath.",
            "The opening usually starts within the first few minutes after a short cold open and lasts about 90 seconds; the ending "
            "is near the end, before the next-episode preview. Insert songs can appear anywhere, often over an emotional scene.",
            "Speech recognition garbles singing (odd words, stretched vowels like とーけーてー, half-English). That is a clue for lyrics.",
            "melodic (0–1) is measured from the voice: how much it holds musical notes. Singing is usually above 0.6; speech is "
            "usually below 0.4, but sobbing or chanting can be high. Use it together with the words, never alone.",
            "Dialogue that overlaps the start or end of a song (a character speaking while the theme starts) is NOT sung.",
            "The next-episode preview and narration are spoken, not sung.",
        ],
        "series_notes": series.context(project),
        "script": rows,
        "reply_format": {"songs": [{"kind": "opening|ending|insert", "lines": [12, 13, 14]}]},
    }
    from .translate import _u
    res = llm.chat(usage=_u(), temperature=0.1, timeout=300, messages=[{"role": "user", "content": json.dumps(user, ensure_ascii=False)}])
    items = res.get("songs", []) if isinstance(res, dict) else res
    out = set()
    for it in items if isinstance(items, list) else []:
        for n in (it.get("lines") or []) if isinstance(it, dict) else []:
            try:
                k = int(n) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= k < len(segs):
                out.add(segs[k].id)
    return out


def by_sound(segs):
    """Fallback without a language model: runs of ≥ 4 melodic lines spanning ≥ 20 s."""
    out, run = set(), []
    for s in segs + [None]:
        if s is not None and _sounds_sung(s) and (not run or s.start - run[-1].end < 4):
            run.append(s)
            continue
        if len(run) >= 4 and run[-1].end - run[0].start >= 20:
            out |= {x.id for x in run}
        run = [s] if s is not None and _sounds_sung(s) else []
    return out


def detect(project, log=None):
    """Segment ids that are sung (decided, not yet applied). Needs measure() first."""
    segs = sorted([s for s in project.segments if s.src], key=lambda s: s.start)
    if not segs:
        return set()
    try:
        sung = ask(project, segs)
    except llm.LLMError as e:
        if log:
            log(f"歌曲识别改为仅按声音判断（语言模型未响应：{e}）")
        return by_sound(segs)
    # a line that clearly sounds spoken stays dialogue, whatever the words look like
    sung = {sid for sid in sung if not _spoken(project.find(sid))}
    # a short gap inside a song (the model skipped one garbled line of the ending) is the song too
    for i in range(1, len(segs) - 1):
        a, s, b = segs[i - 1], segs[i], segs[i + 1]
        if s.id not in sung and a.id in sung and b.id in sung and b.start - a.end < 12 and not _spoken(s):
            sung.add(s.id)
    return sung


def _spoken(s):
    p = (s.prosody or {}) if s else {}
    return s is None or (s.dur >= 1.0 and "steady" in p and p["steady"] < SPOKEN)


def character(project):
    """The project's 歌曲 character (created on first use): not dubbed, never voice-clustered."""
    c = next((c for c in project.characters if c.name_source == "song"), None)
    if c is None:
        c = Character(id=new_id("c"), name=NAME, color=PALETTE[len(project.characters) % len(PALETTE)], dub=False, name_source="song")
        project.characters.append(c)
    return c


def mark(project, ids):
    """Turn lines into song lines (skips locked ones and ones the user said are not sung). Returns how many changed."""
    n = 0
    c = None
    for s in project.segments:
        if s.id not in ids or s.locked or "song" in s.flags or "not_song" in s.flags:
            continue
        c = c or character(project)
        s.flags = [f for f in s.flags if f not in ("speaker_guess",)] + ["song"]
        s.mode, s.speaker = "original", c.id
        n += 1
    return n


def unmark(s, speaker=""):
    """The user says this line is spoken: dub it again, remember the choice."""
    s.flags = [f for f in s.flags if f != "song"] + (["not_song"] if "not_song" not in s.flags else [])
    if s.mode == "original":
        s.mode = ""
    if speaker:
        s.speaker = speaker
    if s.direction.get("sung"):
        s.direction = {k: v for k, v in s.direction.items() if k != "sung"}


def is_song(s):
    return "song" in s.flags


def nearest_speaker(project, s, emb):
    """Best non-song character for a line by voice (for lines that stop being songs)."""
    from . import diarize
    cents = {}
    for c in project.characters:
        if c.name_source == "song":
            continue
        e = [emb[x.id] for x in project.segments if x.speaker == c.id and x.id in emb and x.dur >= 1.0]
        if e:
            cents[c.id] = np.mean(e, axis=0)
    if s.id not in emb or not cents:
        return ""
    return diarize.nearest_character(emb[s.id], cents)[0]
