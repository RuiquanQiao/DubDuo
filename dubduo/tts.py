"""Stage 5: voice. Two ways to speak a line in the character's voice:

- timbre       speaker embedding only → stable voice, neutral delivery
- performance  in-context prompt = a short sample of the character + THIS line's original Japanese
               audio, so the English take inherits the original actor's energy (shouts, whispers, sobs)

Every generation becomes a new Take; old takes are kept so the user can compare and pick.
"""
import numpy as np
import torch

from . import models, voiceprint
from .media import SR, write
from .project import Take, new_id

TOKENS_PER_SEC = 12  # Qwen3-TTS 12 Hz codec
GOOD_SIM = 0.5       # voiceprint similarity considered "sounds like the character"
RETRIES = 2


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
    """Per-project cache of each character's reference audio and prompts."""

    def __init__(self, project, vocals):
        self.p = project
        self.vocals = vocals
        self._timbre = {}
        self._ctx = {}
        self.centroid = {}

    def clip(self, seg):
        return self.vocals[int(seg.start * SR):int(seg.end * SR)]

    def refs(self, char, max_sec=14.0):
        """Reference lines: user-picked ones first, then the character's longest confident lines."""
        own = [s for s in self.p.segments if s.speaker == char.id and s.src and s.mode != "original"]
        picked = [s for s in own if s.id in char.ref_segments]
        rest = sorted((s for s in own if s.id not in char.ref_segments and 1.0 <= s.dur <= 8.0 and "speaker_guess" not in s.flags),
                      key=lambda s: (-(s.asr_conf > 0.5), -min(s.dur, 4.0)))
        out, total = [], 0.0
        for s in picked + rest:
            if total >= max_sec:
                break
            out.append(s)
            total += s.dur
        return out

    def timbre_prompt(self, tts, char):
        if char.id not in self._timbre:
            refs = self.refs(char) or [s for s in self.p.segments if s.speaker == char.id][:3]
            gap = np.zeros(int(0.15 * SR), dtype=np.float32)
            audio = np.concatenate([np.concatenate([self.clip(s), gap]) for s in refs]) if refs else np.zeros(SR, dtype=np.float32)
            self._timbre[char.id] = tts.create_voice_clone_prompt(ref_audio=(audio, SR), x_vector_only_mode=True)
            embs = [voiceprint.embed(self.clip(s), SR) for s in refs if s.dur >= 1.0] or [voiceprint.embed(audio, SR)]
            self.centroid[char.id] = np.mean(embs, axis=0)
        return self._timbre[char.id]

    def context(self, char, exclude, max_sec=6.0):
        """Short in-context sample of the character (audio, japanese text) used before the performance line."""
        refs = [s for s in self.refs(char, max_sec=max_sec) if s.id != exclude.id]
        gap = np.zeros(int(0.15 * SR), dtype=np.float32)
        audio = np.concatenate([np.concatenate([self.clip(s), gap]) for s in refs]) if refs else np.zeros(0, dtype=np.float32)
        text = "　".join(s.src for s in refs)
        return audio, text


def generate(project, seg, bank: VoiceBank, model_id, text=None, mode=None, seed=None):
    """Generate one take for seg. Returns the Take (already appended & selected)."""
    tts = model(model_id)
    char = project.char(seg.speaker)
    if char is None:
        raise ValueError("这一句还没有指定角色")
    text = (text or seg.tgt).strip()
    if not text:
        raise ValueError("这一句还没有译文")
    mode = mode or seg.mode or project.default_mode
    if mode == "original":
        mode = "performance"
    if seed is not None:
        torch.manual_seed(seed)

    timbre = bank.timbre_prompt(tts, char)
    max_tokens = int(max(seg.dur * 2.2, 3.0) * TOKENS_PER_SEC)
    perf_src = project.seg(seg.perf_ref) if seg.perf_ref else seg

    def run(kind):
        if kind == "performance":
            ctx_audio, ctx_text = bank.context(char, perf_src)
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
    # similarity collapsing to ~0.1). Generate, score, and retry a couple of times; keep the best.
    best = None
    for attempt in range(1 + RETRIES):
        kind = mode
        wav = run(kind)
        if kind == "performance" and len(wav) / SR > max(seg.dur * 2.0, seg.dur + 2.0):
            kind, wav = "timbre", run("timbre")  # performance prompt ran away (kept talking)
        wav = _trim(wav)
        sim = voiceprint.cos(voiceprint.embed(wav, SR), bank.centroid[char.id]) if char.id in bank.centroid else 0.0
        if best is None or sim > best[2]:
            best = (wav, kind, sim)
        if sim >= GOOD_SIM or seg.dur < 0.8:
            break
    wav, mode, sim = best
    take = Take(id=new_id("t"), file=f"takes/{seg.id}_{new_id()}.wav", text=text, duration=len(wav) / SR, mode=mode,
                perf_ref=seg.perf_ref, similarity=round(max(sim, 0.0), 3), speaker=char.id)
    (project.dir / "takes").mkdir(exist_ok=True)
    write(project.dir / take.file, wav)
    seg.takes.append(take)
    seg.takes = seg.takes[-8:]  # keep the last 8 takes per line
    seg.take_id = take.id
    return take


def _trim(wav, top_db=38, pad=0.03):
    import librosa
    if len(wav) == 0:
        return wav
    _, (a, b) = librosa.effects.trim(wav, top_db=top_db)
    p = int(pad * SR)
    return wav[max(a - p, 0):min(b + p, len(wav))]
