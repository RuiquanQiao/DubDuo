"""Quality check after voicing: listen back to every dubbed take and write a per-episode report.

- Re-transcribe each selected take (English: whisper-small.en; other dub languages: the multilingual
  Whisper) and compare to the script (word error rate; character error rate for Chinese, Japanese and
  Korean, which have no spaces between words). TTS occasionally skips, repeats or garbles words; WER > MISREAD_WER flags the line "misread".
- Report: share of lines that fit, share sped up past 1.2×, misread rate, and how much of the original
  speaking time the dub covers (human dubs average ≈ 0.66 overlap with the original speech).
"""
import re

import numpy as np
from .lazy import torch

from . import control, langs, models
from .media import SR, read_mono

ASR_MODEL = "openai/whisper-small.en"   # MIT, ~1 GB VRAM in fp16
MISREAD_WER = 0.35


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _num(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + _num(n % 100))
    return str(n)


def _words(t):
    t = (t or "").lower().replace("%", " percent").replace("-", " ")
    t = re.sub(r"\*[^*]*\*", " ", t)  # *gasp* stage directions
    t = re.sub(r"\d+", lambda m: " " + _num(int(m.group())) + " ", t)
    return re.findall(r"[a-z']+", t)


def _units(t, lang):
    """Words, or characters for languages written without spaces."""
    if langs.script(lang) in ("zh", "ja", "ko", "th"):
        import unicodedata
        t = unicodedata.normalize("NFKC", t or "").lower()
        return [c for c in t if c.isalnum()]
    if lang == "en":
        return _words(t)
    return re.findall(r"\w+", (t or "").lower())


def wer(ref, hyp, names=(), lang="en"):
    """Word error rate. Words in `names` (character names, glossary terms) match anything:
    an English ASR can't spell 'Utahime' and that says nothing about the take."""
    r, h = _units(ref, lang), _units(hyp, lang)
    if not r:
        return 0.0
    names = {w for n in names for w in _units(n, lang)}
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            sub = 0 if r[i - 1] == h[j - 1] or r[i - 1] in names else 1
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + sub)
            prev = cur
    return d[len(h)] / len(r)


def names_of(project):
    from . import series
    return [c.name for c in project.characters] + [g["tgt"] for g in series.glossary(project) if g.get("tgt")]


def checkable(text, lang="en"):
    """Interjections ("Hm?", "Ah...") can't be judged by ASR; need at least 3 real words (5 characters)."""
    return len(_units(text, lang)) >= (5 if langs.script(lang) in ("zh", "ja", "ko", "th") else 3)


def _load(mid):
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    return WhisperProcessor.from_pretrained(mid), WhisperForConditionalGeneration.from_pretrained(mid, torch_dtype=dtype).to(models.device()).eval()


def listen(project, segs, progress=None, batch=8):
    """{seg_id: (take_id, heard_text, wer)} for the selected take of each segment."""
    import librosa
    from .asr import MULTI
    lang = project.tgt_lang
    mid = ASR_MODEL if lang == "en" else MULTI
    proc, model = models.get(f"asr:{mid}", lambda: _load(mid))
    gen = {} if lang == "en" else {"language": lang, "task": "transcribe"}
    out = {}
    names = names_of(project)
    for i in range(0, len(segs), batch):
        part = segs[i:i + batch]
        audios = [librosa.resample(read_mono(project.dir / project.take(s).file), orig_sr=SR, target_sr=16000) for s in part]
        feats = proc(audios, sampling_rate=16000, return_tensors="pt").input_features.to(model.device, model.dtype)
        with torch.no_grad():
            ids = model.generate(feats, max_new_tokens=120, attention_mask=None, **gen)
        for s, text in zip(part, proc.batch_decode(ids, skip_special_tokens=True)):
            t = project.take(s)
            # heard back as digits or as words: whichever the take is closer to
            out[s.id] = (t.id, text.strip(), round(min(wer(x, text, names, lang) for x in {t.text, t.said or t.text}), 2) if checkable(t.text, lang) else 0.0)
        if progress:
            try:
                progress(min(i + batch, len(segs)) / len(segs))
            except control.Stopped as e:
                e.partial = out
                raise
    return out


def report(project):
    dubbed = [s for s in project.segments if project.take(s) and s.mode != "original"
              and (project.char(s.speaker) is None or project.char(s.speaker).dub)]
    if not dubbed:
        return {}
    st = [s.fit.get("status") for s in dubbed]
    # overlap between where the dub sounds and where the original actor spoke
    inter = union = 0.0
    for s in dubbed:
        a0, a1 = s.start, s.end
        b0 = s.fit.get("start", s.start)
        b1 = b0 + project.take(s).duration / (s.fit.get("speed") or 1)
        ov = max(0.0, min(a1, b1) - max(a0, b0))
        inter += ov
        union += (a1 - a0) + (b1 - b0) - ov
    heard = [s for s in dubbed if project.take(s).wer >= 0]
    return {
        "lines": len(dubbed),
        "fit_ok": round(sum(x in ("ok", "stretched") for x in st) / len(st), 3),
        "fast": round(sum(s.fit.get("speed", 1) > 1.2 for s in dubbed) / len(dubbed), 3),
        "overflow": sum(x == "overflow" for x in st),
        "overlap": round(inter / union, 3) if union else 0.0,
        "checked": len(heard),
        "misread": sum("misread" in s.flags for s in dubbed),
        "mean_wer": round(float(np.mean([project.take(s).wer for s in heard])), 3) if heard else None,
        "emo_checked": sum(1 for s in dubbed if project.take(s).prosody),
        "emo_flat": sum("emo_flat" in s.flags for s in dubbed),
    }
