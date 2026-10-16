"""Stage 5: voice. Two ways to speak a line in the character's voice:

- timbre       speaker embedding only → stable voice, neutral delivery
- performance  in-context prompt = a short sample of the character + THIS line's original Japanese
               audio, so the English take inherits the original actor's energy (shouts, whispers, sobs)

How emotion is steered (Qwen3-TTS voice cloning takes no "say it angrily" instruction; it continues
whatever the reference audio sounds like):
1. The line's own original audio is the last thing in the prompt (performance mode).
2. The character sample before it: the cleanest clips (from other episodes of the series too when
   the character barely speaks here, voicelib.py). Picking it by emotion was measured to hurt.
3. The text: translation words and punctuates the line by the script reading's emotion/delivery.
4. Every take is measured (prosody.py) and compared with the original line; when retrying, the take
   that sounds like the character AND is delivered most like the original wins.

Every generation becomes a new Take; old takes are kept so the user can compare and pick.
"""
import numpy as np
import torch

from . import models, prosody, versions, voiceprint
from .media import SR, write
from .project import Take, new_id

TOKENS_PER_SEC = 12  # Qwen3-TTS 12 Hz codec
GOOD_SIM = 0.5       # voiceprint similarity considered "sounds like the character"
# prosody distance above which a take is retried for delivery. Matched take/original pairs average ≈1.6
# and random pairs ≈1.9 (AoT, 241 lines), so only clearly-off takes cost an extra generation.
GOOD_EMO = 2.0
EMO_WEIGHT = 0.12    # how much a worse delivery costs against voice similarity when picking among retries
RETRIES = 2
RETRIES_KEEN = 4     # turning points and strongly emotional lines (emotion.importance)
FLOOR = 0.3          # voice similarity below this: not the character any more (flagged "voice_off")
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
            item = voicelib.get(char.library_id)
            if item:
                lib = voicelib.clips(item, exclude_ep=self.p.id)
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

    def timbre_prompt(self, tts, char):
        if char.id not in self._timbre:
            refs = self.refs(char)
            gap = np.zeros(int(0.15 * SR), dtype=np.float32)
            if refs:
                audio = np.concatenate([np.concatenate([self.audio(c), gap]) for c in refs])
            else:
                fallback = [s for s in self.p.segments if s.speaker == char.id][:3]
                audio = np.concatenate([np.concatenate([self.clip(s), gap]) for s in fallback]) if fallback else np.zeros(SR, dtype=np.float32)
            self._timbre[char.id] = tts.create_voice_clone_prompt(ref_audio=(audio, SR), x_vector_only_mode=True)
            embs = [voiceprint.embed(self.audio(c), SR) for c in refs if c["dur"] >= 1.0] or [voiceprint.embed(audio, SR)]
            self.centroid[char.id] = np.mean(embs, axis=0)
        return self._timbre[char.id]

    def context(self, char, target, max_sec=6.0, skip=()):
        """Short in-context sample of the character (audio, japanese text) placed before the performance line:
        the cleanest clips (this episode first). skip = clip ids to avoid (a retry tries a different sample).

        Choosing these clips by the target line's emotion was tried and made delivery WORSE
        (poc/emotion_ab.py, AoT 35 emotional lines: distance to the original 2.95 vs 2.55, voice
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
        """How this character's English takes usually sound (from takes generated so far)."""
        if char.id not in self._take_base:
            feats = [t.prosody for s in self.p.segments if s.speaker == char.id for t in s.takes if t.prosody]
            self._take_base[char.id] = prosody.baseline(feats)
        return self._take_base[char.id] or self.base.get(char.id)

    def judge(self, char, seg, wav):
        """(features, arousal, distance to the original's delivery) of a generated take."""
        f = prosody.features(wav)
        if not f:
            return {}, None, None
        rel_t = prosody.relative(f, self.take_base(char))
        if not seg.prosody:
            seg.prosody = prosody.features(self.clip(seg)) or {"none": True}
        rel_o = prosody.relative(seg.prosody, self.base.get(char.id)) if "pitch" in seg.prosody else None
        return f, prosody.arousal(rel_t), prosody.distance(rel_o, rel_t)


def emotional(seg, bank):
    """Is delivery worth checking for this line? (calm lines: any take that sounds like the character is fine)"""
    from . import script
    d = seg.direction or {}
    a = script.line_arousal(seg, bank.base) if seg.prosody else None
    return d.get("intensity", 0) >= 2 or d.get("delivery", "normal") not in ("normal", "") or (a is not None and abs(a) >= 0.7)


def generate(project, seg, bank: VoiceBank, model_id, text=None, mode=None, seed=None):
    """Generate one take for seg. Returns the Take (already appended & selected)."""
    tts = model(model_id)
    char = project.char(seg.speaker)
    if char is None:
        raise ValueError("此句尚未指定角色")
    text = (text or seg.tgt).strip()
    if not text:
        raise ValueError("此句尚无译文")
    mode = mode or seg.mode or project.default_mode
    if mode == "original":
        mode = "performance"
    if seed is not None:
        torch.manual_seed(seed)

    timbre = bank.timbre_prompt(tts, char)
    max_tokens = int(max(seg.dur * 2.2, 3.0) * TOKENS_PER_SEC)
    perf_src = (project.find(seg.perf_ref) if seg.perf_ref else None) or seg  # reference line may have been merged away
    used = []

    def run(kind):
        if kind == "performance":
            ctx_audio, ctx_text, ids = bank.context(char, perf_src, skip=used)
            used.extend(ids[:1])  # a retry tries a different leading sample
            gap = np.zeros(int(0.15 * SR), dtype=np.float32)
            audio = np.concatenate([ctx_audio, gap, bank.clip(perf_src)]) if len(ctx_audio) else bank.clip(perf_src)
            ref_text = (ctx_text + "　" + perf_src.src).strip("　")
            prompt = tts.create_voice_clone_prompt(ref_audio=(audio, SR), ref_text=ref_text, x_vector_only_mode=False)
            # keep the character's timbre embedding, take only the performance from the ICL codes
            prompt[0].ref_spk_embedding = timbre[0].ref_spk_embedding
        else:
            prompt = timbre
        wavs, sr = tts.generate_voice_clone(text=text, language=project.tgt_lang, voice_clone_prompt=prompt, max_new_tokens=max_tokens)
        return _resample(wavs[0], sr, SR)

    # Sampling is random and some draws drift away from the character's voice (seen as voiceprint
    # similarity collapsing to ~0.1) or come out flat. Generate, score, retry a couple of times; keep the best.
    check_emo = emotional(seg, bank)
    longest = max(seg.dur * 1.3, *_expected(text))
    best = None

    def score(wav, kind):
        sim = voiceprint.cos(voiceprint.embed(wav, SR), bank.centroid[char.id]) if char.id in bank.centroid else 0.0
        feats, aro, dist = bank.judge(char, seg, wav)
        return {"wav": wav, "kind": kind, "sim": sim, "feats": feats, "aro": aro, "dist": dist,
                "score": sim - (EMO_WEIGHT * dist if check_emo and dist is not None else 0.0)}

    # where the delivery matters most (a turning point in the scene, a strongly worked-up line, a voice that
    # cracks) more draws are made to choose from; calm lines stop at the first good one
    from . import emotion
    keen = emotion.importance(seg.emotion) >= 1.0
    for attempt in range(1 + (RETRIES_KEEN if keen else RETRIES)):
        kind = mode
        wav = _trim(run(kind))
        if kind == "performance" and len(wav) / SR > longest:
            # the performance prompt ran away: kept talking, or held a word as a long shout copied from the
            # original (JJK S2E03 「同化はなし！」 → "who knooows", 2.4 s for 2 syllables)
            kind, wav = "timbre", _trim(run("timbre"))
        cur = score(wav, kind)
        if best is None or cur["score"] > best["score"]:
            best = cur
        good_voice = cur["sim"] >= GOOD_SIM
        good_emo = not check_emo or cur["dist"] is None or cur["dist"] <= (GOOD_EMO * 0.75 if keen else GOOD_EMO)
        if (good_voice and good_emo) or seg.dur < 0.8:
            break
    if best["kind"] == "performance" and best["sim"] < FLOOR and len(best["wav"]) / SR >= 0.8:
        # every performance draw lost the character's voice (a scream copied from the original): the plain
        # timbre prompt keeps the voice, at the cost of a calmer delivery
        cur = score(_trim(run("timbre")), "timbre")
        if cur["sim"] > best["sim"]:
            best = cur
    take = Take(id=new_id("t"), file=f"takes/{seg.id}_{new_id()}.wav", text=text, duration=len(best["wav"]) / SR, mode=best["kind"],
                perf_ref=seg.perf_ref, similarity=round(max(best["sim"], 0.0), 3), speaker=char.id, ver=versions.stamp(),
                emo_dist=-1.0 if best["dist"] is None else best["dist"], arousal=best["aro"], prosody=best["feats"])
    (project.dir / "takes").mkdir(exist_ok=True)
    write(project.dir / take.file, best["wav"])
    seg.takes.append(take)
    seg.takes = seg.takes[-8:]  # keep the last 8 takes per line
    seg.take_id = take.id
    if best["feats"]:
        bank._take_base.pop(char.id, None)
    return take


def _expected(text):
    """(natural length of the text, a little slack) in seconds: longer than the larger one means the take ran away."""
    from . import translate
    n = translate.syllables(text) / translate.DEFAULT_RATE
    return n * 1.8, n + 1.0


def _trim(wav, top_db=38, pad=0.03):
    import librosa
    if len(wav) == 0:
        return wav
    _, (a, b) = librosa.effects.trim(wav, top_db=top_db)
    p = int(pad * SR)
    return wav[max(a - p, 0):min(b + p, len(wav))]
