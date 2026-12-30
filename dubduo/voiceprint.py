"""Speaker embeddings. Used for: grouping lines by speaker, matching speakers to the cross-episode
character library, and scoring how close a generated take is to the character's voice.

WeSpeaker ResNet293 (ONNX, CPU). On anime it separated characters clearly better than
SpeechBrain ECAPA and the TTS model's own speaker encoder (see docs, M0 experiment 3).
"""
import numpy as np

from . import paths

REPO, FILE = "Wespeaker/wespeaker-voxceleb-resnet293-LM", "voxceleb_resnet293_LM.onnx"
EMB_SR = 16000
_sess = None


def _load():
    global _sess
    if _sess is None:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        path = hf_hub_download(REPO, FILE, cache_dir=str(paths.MODELS / "hf" / "hub"))
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        _sess = ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])
    return _sess


def embed(wav, sr):
    """L2-normalised embedding of a mono float waveform."""
    return embed_all([wav], sr)[0]


def embed_all(wavs, sr, progress=None):
    from . import analysis
    return analysis.run("voiceprint", wavs, sr, progress)


def measure(wav, sr):
    import librosa
    import torch
    import torchaudio
    wav = np.asarray(wav, dtype=np.float32)
    if sr != EMB_SR:
        wav = librosa.resample(wav, orig_sr=sr, target_sr=EMB_SR)
    if len(wav) < EMB_SR // 2:
        wav = np.pad(wav, (0, EMB_SR // 2 - len(wav)))
    f = torchaudio.compliance.kaldi.fbank(torch.from_numpy(wav)[None] * 32768, num_mel_bins=80, frame_length=25,
                                          frame_shift=10, sample_frequency=EMB_SR, dither=0.0)
    f = f - f.mean(0)
    s = _load()
    e = s.run(None, {s.get_inputs()[0].name: f[None].numpy()})[0][0]
    return e / (np.linalg.norm(e) + 1e-9)


def cos(a, b):
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def unload():
    pass  # CPU session is cheap to keep
