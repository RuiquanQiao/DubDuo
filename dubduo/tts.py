"""Stage 5: voice. Two ways to speak a line in the character's voice:

- timbre       speaker embedding only → stable voice, neutral delivery
- performance  in-context prompt = a short sample of the character + THIS line's original audio, so the
               dubbed take inherits the original actor's energy (shouts, whispers, sobs)

How emotion is steered (Qwen3-TTS voice cloning takes no "say it angrily" instruction; it continues
whatever the reference audio sounds like):
1. The line's own original audio is the last thing in the prompt (performance mode).
2. The character sample before it: the cleanest clips (from other episodes of the series too when
   the character barely speaks here, voicelib.py). Picking it by emotion was measured to hurt.
3. The text: translation words and punctuates the line by the script reading's emotion/delivery.
Takes are NOT picked by how closely their pitch/loudness follow the original: word order differs between
languages, so fitting the original contour is the wrong target. Retries only guard against
accidents: a voice that is not the character's, a take that runs away.

Every generation becomes a new Take; old takes are kept so the user can compare and pick.
"""
import threading

import numpy as np
from .lazy import torch

from . import analysis, langs, models, prosody, versions, voiceprint
from .media import SR, write
from .project import Take, new_id

TOKENS_PER_SEC = 12  # Qwen3-TTS 12 Hz codec
GOOD_SIM = 0.5       # voiceprint similarity considered "sounds like the character"
RETRIES = 2
FLOOR = 0.3         # voice similarity below this: not the character any more (flagged "voice_off")
OWN_MIN_SEC = 8.0    # below this much clean audio in the episode, the timbre also uses other episodes' clips


def _load(model_id):
    from qwen_tts import Qwen3TTSModel
    dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
    return Qwen3TTSModel.from_pretrained(model_id, device_map=models.device(), dtype=dtype)


def model(model_id):
    return models.get(f"tts:{model_id}", lambda: _load(model_id))


def _resample(x, sr_from, sr_to):
    import librosa
    return x if sr_from == sr_to else librosa.resample(np.asarray(x, dtype=np.float32), orig_sr=sr_from, target_sr=sr_to)


class VoiceBank:
    """Per-job cache of each character's reference audio, prompts and delivery baselines."""

    def __init__(self, project, vocals):
        from . import script
        self.p = project
        self.vocals = vocals
        self.lock = threading.RLock()  # several lines are voiced at once in the cloud; only the call itself runs unlocked
        self._timbre = {}
        self._pool = {}
        self.centroid = {}
        self.base = script.baselines(project)   # how each character usually sounds in the original
        self._take_base = {}
        from .pipeline import _embeddings
        self.emb = _embeddings(project)

    def clip(self, seg):
        return self.vocals[int(seg.start * SR):int(seg.end * SR)]

    # ------------------------------------------------------------ reference pool

    def pool(self, char):
        """Candidate reference clips, best first: [{audio, text, dur, emotion, arousal, q, own, id}].
        This episode's lines of the character, then (if it is in the series library) other episodes'."""
        if char.id in self._pool:
            return self._pool[char.id]
        from . import script
        own = [s for s in self.p.segments if s.speaker == char.id and s.src and s.mode != "original"]
        embs = [self.emb[s.id] for s in own if s.id in self.emb and s.dur >= 1.0]
        cen = np.mean(embs, axis=0) if embs else None
        out = []
        for s in own:
            picked = s.id in char.ref_segments
            if not picked and (not (1.0 <= s.dur <= 8.0) or "speaker_guess" in s.flags):
                continue
            sim = voiceprint.cos(self.emb[s.id], cen) if cen is not None and s.id in self.emb else 0.5
            q = sim + 0.15 * min(s.dur, 4.0) / 4.0 + 0.1 * (s.asr_conf > 0.5) + 0.1 * s.speaker_confirmed + 5.0 * picked
            out.append({"audio": None, "seg": s, "text": s.src, "dur": s.dur, "emotion": (s.direction or {}).get("emotion", ""),
                        "arousal": script.line_arousal(s, self.base), "q": q, "own": True, "id": s.id})
        if char.library_id:
            from . import voicelib
            item = voicelib.get(self.p.series_id, char.library_id)
            if item:
                lib = voicelib.clips(self.p.series_id, item, exclude_ep=self.p.id)
                lb = prosody.baseline([r.get("prosody") for _, r in lib if r.get("prosody")])
                for audio, r in lib:
                    out.append({"audio": audio, "seg": None, "text": r.get("text", ""), "dur": len(audio) / SR, "emotion": r.get("emotion", ""),
                                "arousal": prosody.arousal(prosody.relative(r.get("prosody"), lb)) if r.get("prosody") else None,
                                "q": r.get("sim", 0.5) - 0.05 + 0.15 * min(len(audio) / SR, 4.0) / 4.0, "own": False, "id": r["file"]})
        out.sort(key=lambda c: -c["q"])
        self._pool[char.id] = out
        return out

    def audio(self, c):
        return c["audio"] if c["audio"] is not None else self.clip(c["seg"])

    def refs(self, char, max_sec=14.0):
        """Reference clips for the timbre: this episode's cleanest first; other episodes fill in when
        the character barely speaks here."""
        pool = self.pool(char)
        own = [c for c in pool if c["own"]]
        rest = [c for c in pool if not c["own"]] if sum(c["dur"] for c in own) < OWN_MIN_SEC else []
        out, total = [], 0.0
        for c in own + rest:
            if total >= max_sec:
                break
            out.append(c)
            total += c["dur"]
        return out

    def voice(self, char):
        """(audio, its transcript) the character's timbre is taken from: the clips of refs(), one after another."""
        if char.id not in self._timbre:
            refs = self.refs(char)
            gap = np.zeros(int(0.15 * SR), dtype=np.float32)
            if refs:
                audio, text = np.concatenate([np.concatenate([self.audio(c), gap]) for c in refs]), "　".join(c["text"] for c in refs)
            else:
                fallback = [s for s in self.p.segments if s.speaker == char.id][:3]
                audio = np.concatenate([np.concatenate([self.clip(s), gap]) for s in fallback]) if fallback else np.zeros(SR, dtype=np.float32)
                text = "　".join(s.src for s in fallback)
            embs = voiceprint.embed_all([self.audio(c) for c in refs if c["dur"] >= 1.0] or [audio], SR)
            self.centroid[char.id] = np.mean(embs, axis=0)
            self._timbre[char.id] = (audio, text)
        return self._timbre[char.id]

    def context(self, char, target, max_sec=6.0, skip=()):
        """Short in-context sample of the character (audio, its original text) placed before the performance line:
        the cleanest clips (this episode first). skip = clip ids to avoid (a retry tries a different sample).

        Choosing these clips by the target line's emotion was tried and made delivery WORSE
        (AoT, 35 emotional lines: distance to the original 2.95 vs 2.55, voice
        similarity 0.440 vs 0.415), so the line's own original audio stays the only emotion source."""
        cands = [c for c in self.pool(char) if c["id"] != target.id and c["id"] not in skip and 0.8 <= c["dur"] <= 7.0]
        cands.sort(key=lambda c: (not c["own"], -c["q"]))
        out, total = [], 0.0
        for c in cands:
            if total >= max_sec:
                break
            out.append(c)
            total += c["dur"]
        gap = np.zeros(int(0.15 * SR), dtype=np.float32)
        audio = np.concatenate([np.concatenate([self.audio(c), gap]) for c in out]) if out else np.zeros(0, dtype=np.float32)
        return audio, "　".join(c["text"] for c in out), [c["id"] for c in out]

    # ------------------------------------------------------------ delivery check

    def take_base(self, char):
        """How this character's dubbed takes usually sound (from takes generated so far)."""
        if char.id not in self._take_base:
            feats = [t.prosody for s in self.p.segments if s.speaker == char.id for t in s.takes if t.prosody]
            self._take_base[char.id] = prosody.baseline(feats)
        return self._take_base[char.id] or self.base.get(char.id)

    def judge(self, char, f):
        """(features, arousal) of a generated take: how worked-up it is against the character's other takes,
        only used to warn when a strongly emotional line came out flat (pipeline.mark_emotion)."""
        if not f:
            return {}, None
        return f, prosody.arousal(prosody.relative(f, self.take_base(char)))


class LocalQwen:
    """Qwen3-TTS on this computer's card. The cloud's twin is cloud_app.Qwen."""
    workers = 1

    def __init__(self, model_id):
        self.tts, self.model_id = model(model_id), model_id
        self.timbre = {}

    def speak(self, line, voice, sr):
        key = id(voice)  # the bank keeps one array per character for the whole job
        if key not in self.timbre:
            self.timbre[key] = self.tts.create_voice_clone_prompt(ref_audio=(voice, sr), x_vector_only_mode=True)
        prompt = self.timbre[key]
        if line["act"] is not None:
            prompt = self.tts.create_voice_clone_prompt(ref_audio=(line["act"], sr), ref_text=line["act_text"], x_vector_only_mode=False)
            # keep the character's timbre embedding, take only the performance from the ICL codes
            prompt[0].ref_spk_embedding = self.timbre[key][0].ref_spk_embedding
        if line["seed"] is not None:
            torch.manual_seed(line["seed"])
        wavs, rate = self.tts.generate_voice_clone(text=line["text"], language=line["lang"], voice_clone_prompt=prompt,
                                                   max_new_tokens=int(line["max_seconds"] * TOKENS_PER_SEC))
        return wavs[0], rate


def engine(model_id, lang):
    """The chosen voice model where the user wants it to run (设置 › 模型). Says why when it can't."""
    from . import cloud, settings
    info = settings.TTS_MODELS.get(model_id)
    if info and lang not in info["langs"]:
        raise RuntimeError(f"{info['name']} 不支持{langs.label(lang)}配音，请在「设置 › 模型」中选择其他配音模型。")
    if info and cloud.on():
        v = cloud.Voice(model_id)
        v.workers = cloud.WORKERS[info["engine"]]
        return v
    if info and not info["local"]:
        raise RuntimeError(f"{info['name']} 仅可在云端运行，请在「设置 › 模型」中将处理位置改为云端，或选择其他配音模型。")
    return LocalQwen(model_id)


def _direction(seg):
    """The script reading's emotion and delivery as Drama 3 takes them: "angry, shouting"."""
    d = seg.direction or {}
    e = d.get("emotion") or ""
    strong = {1: "slightly ", 3: "very "}.get(d.get("intensity") or 0, "")
    say = d.get("delivery") or ""
    return ", ".join(x for x in (strong + e if e and e != "neutral" else "", say if say != "normal" else "") if x)


def generate(project, seg, bank: VoiceBank, speaker, text=None, mode=None, seed=None):
    """Generate one take for seg with an engine(). Returns the Take (already appended & selected)."""
    char = project.char(seg.speaker)
    if char is None:
        raise ValueError("此句尚未指定角色")
    text = (text or seg.tgt).strip()
    if not text:
        raise ValueError("此句尚无译文")
    mode = mode or seg.mode or project.default_mode
    if mode == "original":
        mode = "performance"
    from . import spoken
    said = spoken.say(project, seg, text)

    with bank.lock:
        voice, voice_text = bank.voice(char)
    kind_of = getattr(speaker, "kind", "qwen")
    perf_src = (project.find(seg.perf_ref) if seg.perf_ref else None) or seg  # reference line may have been merged away
    used = []

    def run(kind):
        line = {"text": said, "lang": langs.DUB.get(project.tgt_lang, "auto") if kind_of == "qwen" else project.tgt_lang, "seed": seed,
                "voice_text": voice_text, "act": None, "act_text": "", "direction": "", "max_seconds": max(seg.dur * 2.2, 3.0)}
        if kind == "performance":
            with bank.lock:
                act = bank.clip(perf_src)
                if kind_of == "qwen":  # continues what it hears: a sample of the character, then this line as it was performed
                    ctx_audio, ctx_text, ids = bank.context(char, perf_src, skip=used)
                    used.extend(ids[:1])  # a retry tries a different leading sample
                    gap = np.zeros(int(0.15 * SR), dtype=np.float32)
                    line["act"] = np.concatenate([ctx_audio, gap, act]) if len(ctx_audio) else act
                    line["act_text"] = (ctx_text + "　" + perf_src.src).strip("　")
                elif kind_of == "index":  # the emotion comes from this clip alone, the voice from the character's
                    line["act"] = act
                else:  # told in words
                    line["direction"] = _direction(perf_src)
        wav, sr = speaker.speak(line, voice, SR)
        return _resample(wav, sr, SR)

    # Sampling is random and some draws drift away from the character's voice (seen as voiceprint
    # similarity collapsing to ~0.1). Generate, retry a couple of times; keep the one most like the character.
    longest = max(seg.dur * 1.3, *_expected(said, project.tgt_lang)) * (1.4 if kind_of == "drama" else 1.0)  # Drama 3 speaks slowly by nature
    best = None

    def score(wav, kind):
        # measured outside the lock: with each take waiting for its answer from the cloud in turn, seven machines voiced
        # 8 lines in two minutes (2026-12-30)
        (print_, f), = analysis.run("take", [wav], SR)
        with bank.lock:
            sim = voiceprint.cos(print_, bank.centroid[char.id]) if char.id in bank.centroid else 0.0
            feats, aro = bank.judge(char, f)
        return {"wav": wav, "kind": kind, "sim": sim, "feats": feats, "aro": aro, "score": sim}

    from . import control
    for attempt in range(1 + RETRIES):
        if attempt:
            control.check(pause=False)  # a retry of a hard line: stopping need not wait for all of them
        kind = mode
        wav = _trim(run(kind))
        if kind == "performance" and len(wav) / SR > longest:
            # the performance prompt ran away: kept talking, or held a word as a long shout copied from the
            # original (JJK S2E03 「同化はなし！」 → "who knooows", 2.4 s for 2 syllables)
            kind, wav = "timbre", _trim(run("timbre"))
        cur = score(wav, kind)
        if best is None or cur["score"] > best["score"]:
            best = cur
        if cur["sim"] >= GOOD_SIM or seg.dur < 0.8:
            break
    if best["kind"] == "performance" and best["sim"] < FLOOR and len(best["wav"]) / SR >= 0.8:
        # every performance draw lost the character's voice (a scream copied from the original): the plain
        # timbre prompt keeps the voice, at the cost of a calmer delivery
        cur = score(_trim(run("timbre")), "timbre")
        if cur["sim"] > best["sim"]:
            best = cur
    take = Take(id=new_id("t"), file=f"takes/{seg.id}_{new_id()}.wav", text=text, said=said, duration=len(best["wav"]) / SR, mode=best["kind"],
                perf_ref=seg.perf_ref, similarity=round(max(best["sim"], 0.0), 3), speaker=char.id, ver=versions.stamp(), lang=project.tgt_lang, tts=getattr(speaker, "model_id", ""),
                arousal=best["aro"], prosody=best["feats"])
    (project.dir / "takes").mkdir(exist_ok=True)
    write(project.dir / take.file, best["wav"])
    seg.takes.append(take)
    seg.takes = seg.takes[-8:]  # keep the last 8 takes per line
    seg.take_id = take.id
    if best["feats"]:
        with bank.lock:
            bank._take_base.pop(char.id, None)
    return take


def _expected(text, lang="en"):
    """(natural length of the text, a little slack) in seconds: longer than the larger one means the take ran away."""
    n = langs.syllables(text, lang) / langs.rate(lang)
    return n * 1.8, n + 1.0


def _trim(wav, top_db=38, pad=0.03):
    import librosa
    if len(wav) == 0:
        return wav
    _, (a, b) = librosa.effects.trim(wav, top_db=top_db)
    p = int(pad * SR)
    return wav[max(a - p, 0):min(b + p, len(wav))]
