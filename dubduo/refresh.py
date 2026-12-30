"""What of an episode is out of date, and one run that brings all of it up to date (全部更新).

People come back to episodes made weeks ago and cannot tell whether a fault they hear is an old recording or still there.
So one place decides what is out of date, and the home page, the episode's page and the run all use it. The run does
everything that depends on something else in one go: lines missed, translations, voices, listening back, the dub track
and the videos exported before. (Until 2026-12-31 each had its own notice and button, and finishing one raised the next.)
"""
import re

from . import cloud, eta, exports, history, songs, spoken, versions

CHECKS = ("recover", "songs", "split")   # pipeline.stage_review
CLOUD_START = 140   # s: the check comes first and waits for every machine to start (158 s for a one-minute episode, 2026-12-31)
OLD = ("text", "version", "model", "numbers", "review")   # made by an earlier DubDuo or another model; the rest are later edits
LABELS = {"text": "翻译由旧版本生成", "version": "配音由旧版本生成", "model": "配音由其他模型生成", "numbers": "数字可能按原声的语言读出",
          "changed": "说话人或台词已更改", "misread": "读音与台词不符", "unheard": "配音尚未回听校验"}


def unspoken(t):
    """Voiced before numbers and symbols were written out (spoken.py): "2025" was read in the language of the voice imitated."""
    return bool(re.search(r"[0-9０-９]", t.said) if t.said else spoken.NEEDS.search(t.text))


def _why(p, s, model):
    t = p.take(s)
    if versions.older(t.ver):
        return "version"
    if t.tts and t.tts != model:
        return "model"
    if (t.speaker and t.speaker != s.speaker) or (s.tgt and t.text.strip() != s.tgt.strip()):
        return "changed"
    if unspoken(t):
        return "numbers"
    if "misread" in s.flags and len(s.takes) < 3:  # drawn three times already: another draw will not come out better
        return "misread"
    return "unheard" if t.wer < 0 else ""


def _live(p, s):
    c = p.char(s.speaker)
    return not s.locked and s.mode != "original" and not songs.is_song(s) and (c is None or c.dub)


def lines(p):
    """{reason: [line ids]}, each line's voice under its first reason. Locked lines are the user's: never listed."""
    from . import settings
    out, model = {}, settings.load()["tts"]["model"]
    for s in p.segments:
        if s.tgt and not s.locked and not songs.is_song(s) and versions.older(s.tgt_ver):
            out.setdefault("text", []).append(s.id)
        if p.take(s) and _live(p, s) and (why := _why(p, s, model)):
            out.setdefault(why, []).append(s.id)
    return out


def unchecked(p):
    return any(not (p.checked or {}).get(k) for k in CHECKS)


def report(p):
    """For the pages: {"reasons": [{key, label, ids}], "review": bool, "old": made by an earlier version or model,
    "voices", "texts": lines to do again, "exports": kinds exported anew, "seconds": expected}. {} = nothing to do."""
    from . import pipeline
    if pipeline.stage_index(p.stage) < pipeline.stage_index("voiced"):
        return {}  # not finished yet: 继续处理 does the rest
    found, review = lines(p), unchecked(p)
    if not found and not review:
        return {}
    return {"reasons": [{"key": k, "label": l, "ids": found[k]} for k, l in LABELS.items() if k in found], "review": review,
            "old": review or any(k in OLD for k in found), "texts": len(found.get("text", [])), "voices": len(_voices(p, found)),
            "exports": _kinds(p), "seconds": round(sum(e for _, e in plan(p)))}


def summary(p):
    """The same for the episode's card: how many lines, not which."""
    r = report(p)
    return {k: r[k] for k in ("old", "texts", "voices", "review")} | {"reasons": [x["label"] for x in r["reasons"] if x["key"] in OLD]} if r else {}


def _voices(p, found):
    """Lines to voice: out of date, translated anew, or without a voice."""
    ids = {i for k, v in found.items() if k != "unheard" for i in v}
    return [s.id for s in p.segments if s.tgt and _live(p, s) and (s.id in ids or not s.takes)]


def _kinds(p):
    from pathlib import Path
    return [e["kind"] for e in exports.status(p)] if Path(p.source).exists() or p.source_url else []


def _directed(p):
    return any(s.direction for s in p.segments)


def plan(p):
    minutes, found = (p.duration or p.clip_dur) / 60, lines(p)
    n = max(sum(1 for s in p.segments if s.src and not songs.is_song(s)), 1)
    voices = len(_voices(p, found))
    texts = len(found.get("text", [])) + sum(1 for s in p.segments if s.src and not s.tgt and not s.locked and not songs.is_song(s))
    out = []
    if unchecked(p):
        out.append(("review", eta.expect("review", minutes) + (CLOUD_START if cloud.on() else 0)))
    if not _directed(p):
        out.append(("script", eta.expect("script", minutes)))
    if texts or unchecked(p):
        out.append(("translate", eta.expect("translate", minutes, min(1.0, max(texts, 5) / n))))
    out += [("voice", eta.lines("voice", max(voices, 1), eta.expect("voice", minutes, min(1.0, voices / n)))[1]),
            ("qc", eta.lines("qc", max(voices, 1), eta.expect("qc", minutes, min(1.0, voices / n)))[1]),
            ("fix", eta.lines("fix", max(voices, 1))[1]), ("mix", eta.expect("mix", minutes))]
    if _kinds(p):
        out.append(("render", eta.expect("render", minutes)))
    return out


def run(p, job):
    from . import pipeline as pl
    pid, kinds = p.id, _kinds(p)
    history.record(pid, "全部更新", job=True)  # it translates too: one step back returns every line

    def now():
        return pl.Project.load(pid)

    def step(name):
        return job.part(name, pl._SubJob(job, 0.0, 1.0))
    if unchecked(p):
        pl.stage_review(p, step("review"), follow=False)
    if not _directed(now()):
        pl.stage_script(now(), step("script"))
    p = now()
    texts = set(lines(p).get("text", [])) | {s.id for s in p.segments if s.src and not s.tgt and not s.locked and not songs.is_song(s)}
    if texts:
        pl.stage_translate(p, step("translate"), only=texts)
        p = now()
    voices = _voices(p, lines(p))
    if voices:
        pl.stage_voice(p, step("voice"), only=voices, check=False)
    pl.stage_qc(now(), step("qc"))
    pl.remix(pid, step("mix"))
    if kinds:
        pl.stage_render(now(), step("render"), kind=kinds)
