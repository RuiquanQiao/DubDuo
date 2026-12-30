"""Speech vs. singing inside songs: the second separation.

Vocal separation (separate.py) puts everything sung or spoken into the dialogue stem. Where a theme
fades in under the last lines of a scene, a dubbed line would then take the singing out with the
Japanese words: the ending loses its voice for the length of every English line. Inside song spans
only (songs.spans: a few minutes per episode), the dialogue stem is separated once more with a
cinematic dialogue / music / effects model, which counts singing as music. The mix then removes only
the speech there and the singing stays.

Measured on JJK S2E03 (ending fading in under Riko's last scene):
- The model is given the original mix, as it was trained. Given the separated dialogue stem it got it
  backwards (singing taken as speech, sobbing as music); given the mix, singing alone is -110 dB speech.
- It still takes some emotional speech over music for music (Riko sobbing: 14 % of the voice counted as
  speech, a calm line 71–95 %). mix.py therefore uses the separation for a line only when it holds at
  least TRUST of that line's voice; otherwise the whole voice is removed there as before (the singing
  drops for that line, but no Japanese is left under the English).

Model: BandIt v2, multilingual checkpoint (third_party/bandit_v2), 48 kHz, ~430 MB, downloaded at
first use into the model cache.
"""
import os
import urllib.request

import numpy as np

from . import media, models, paths
from .media import SR

URL = "https://zenodo.org/records/12701995/files/checkpoint-multi.ckpt?download=1"
FILE = paths.MODELS / "bandit" / "checkpoint-multi.ckpt"
FS = 48000
CHUNK = 8.0      # seconds per pass (the model's training length)
HOP = 6.0        # overlapping passes, cross-faded
PAD = 1.0        # extra seconds around each song span
TRUST = 0.5      # share of a dialogue line's voice the separated speech must hold to be used


MD5 = "fea2868787551b0cff36cfcf7c3622a3"  # Zenodo's checksum of checkpoint-multi.ckpt


def _download(log=None, tries=8):
    """Fetch the weights, resuming where a dropped connection left off (Zenodo is slow and does drop:
    the first try here stopped at 420 of 447 MB), and check them against Zenodo's checksum."""
    import hashlib
    FILE.parent.mkdir(parents=True, exist_ok=True)
    if FILE.exists():
        return FILE
    tmp = FILE.with_suffix(".part")
    if log:
        log("正在下载对白分离模型（约 430 MB，仅首次）…")
    for _ in range(tries):
        have = tmp.stat().st_size if tmp.exists() else 0
        req = urllib.request.Request(URL, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "ab" if have and r.status == 206 else "wb") as out:
                while chunk := r.read(1 << 20):
                    out.write(chunk)
            break
        except OSError:
            continue
    md5 = hashlib.md5()
    with open(tmp, "rb") as fh:
        while chunk := fh.read(1 << 24):
            md5.update(chunk)
    if md5.hexdigest() != MD5:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("对白分离模型下载不完整，请检查网络后重试")
    os.replace(tmp, FILE)
    return FILE


def _load():
    import torch

    from .third_party.bandit_v2 import Bandit
    model = Bandit(in_channels=1, stems=["speech", "music", "sfx"], band_type="musical", n_bands=64,
                   normalize_channel_independently=False, treat_channel_as_feature=True, n_sqm_modules=8, emb_dim=128,
                   rnn_dim=256, bidirectional=True, rnn_type="GRU", mlp_dim=512, hidden_activation="Tanh",
                   complex_mask=True, use_freq_weights=True, n_fft=2048, win_length=2048, hop_length=512,
                   window_fn="hann_window", normalized=True, pad_mode="reflect", onesided=True, fs=FS)
    state = torch.load(str(FILE), map_location="cpu", weights_only=False)
    state = {k.removeprefix("model."): v for k, v in state["state_dict"].items() if k.startswith("model.")}
    model.load_state_dict(state)  # strict: a wrong or damaged file must fail here, not separate badly
    return model.to(models.device()).eval()


def speech(x, sr=SR):
    """The spoken part of a stereo (n, 2) or mono stem excerpt, same shape and rate."""
    _download(None)
    import librosa
    import torch
    x = np.asarray(x, dtype=np.float32)
    mono = x.ndim == 1
    st = x[:, None] if mono else x
    y = librosa.resample(st.T, orig_sr=sr, target_sr=FS)  # (ch, n)
    model = models.get("dialogue:bandit_v2", _load)
    n, step, size = y.shape[1], int(HOP * FS), int(CHUNK * FS)
    out = np.zeros_like(y)
    weight = np.zeros(n, dtype=np.float32)
    fade = np.hanning(size).astype(np.float32) + 1e-3
    for a in range(0, max(n - size, 0) + step, step):
        part = y[:, a:a + size]
        if part.shape[1] < size:
            part = np.pad(part, ((0, 0), (0, size - part.shape[1])))
        with torch.no_grad():
            est = model(torch.from_numpy(part)[None].to(models.device()))[0, 0].float().cpu().numpy()  # speech stem
        m = min(size, n - a)
        out[:, a:a + m] += est[:, :m] * fade[:m]
        weight[a:a + m] += fade[:m]
    out /= np.maximum(weight, 1e-3)
    back = librosa.resample(out, orig_sr=FS, target_sr=sr).T[: len(st)]
    if len(back) < len(st):
        back = np.pad(back, ((0, len(st) - len(back)), (0, 0)))
    return back[:, 0] if mono else back


def run(project, log=None):
    """Write songsep.npz: the speech of the dialogue stem inside every song span (+ PAD). Returns the spans."""
    import soundfile as sf

    from . import cloud, songs
    spans = [(max(a - PAD, 0.0), b + PAD) for a, b in songs.spans(project)]
    if not spans:
        (project.dir / "songsep.npz").unlink(missing_ok=True)
        return []
    if not cloud.on():
        _download(log)
    clips = []
    with sf.SoundFile(str(media.stem(project.dir, "audio"))) as vf:  # the mix: what the model was trained on
        for a, b in spans:
            vf.seek(int(a * SR))
            x = vf.read(int((b - a) * SR), dtype="float32", always_2d=True)
            # float16 keeps the error around -66 dB below the speech, inaudible once subtracted; half the space
            clips.append(x)
    from . import analysis
    data = {f"{a:.3f}_{b:.3f}": y.astype(np.float16) for (a, b), y in zip(spans, analysis.run("speech", clips, SR))}
    models.release()
    tmp = project.dir / "songsep.part.npz"
    np.savez_compressed(tmp, **data)
    os.replace(tmp, project.dir / "songsep.npz")
    return spans


def load(project):
    """[(start, end, speech (n, 2))] saved by run(), or []."""
    f = project.dir / "songsep.npz"
    if not f.exists():
        return []
    d = np.load(f)
    out = []
    for k in d.files:
        a, b = (float(v) for v in k.split("_"))
        out.append((a, b, d[k].astype(np.float32)))
    return sorted(out, key=lambda r: r[0])
