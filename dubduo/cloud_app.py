"""The part of DubDuo that runs on Modal (设置 › 处理位置 › 云端): everything that loads a graphics card.

- Separate   voices out of the soundtrack          the same code as on this computer (separate.py)
- Whisper    speech recognition and listening back  the same code (asr.py)
- tools      the small measurements                the same code (analysis.py)
- Qwen / Index / Drama   one voice model each       one line per call; several run side by side

Deployed into the user's own Modal account by cloud.py; nothing here is shared with anyone. At the top only modal and
the standard library: this file is imported on this computer (to deploy) and in every container, and the voice models'
images do not have DubDuo's other libraries. A container goes away after two idle minutes, and with it the cost.

Voice of a character: its reference audio is stored once under a hash (modal.Dict, forgotten by Modal after a week
without use) and every line names the hash, so a whole episode does not send the same clips 300 times.
"""
import os
import time

import modal

from .cloud_machine import _metered, _metered_each, _once, _ready, awake

NAME = "dubduo"
IDLE = 120          # seconds a container waits for more work before it stops
SHORT = 5           # the same for the separation: an episode needs its machines once
GPU = {"separate": "L4", "whisper": "L4", "qwen": "L40S", "index": "L4", "drama": "H100", "llm": "H100", "speech": "L4", "tools": "CPU"}

app = modal.App(NAME)
models_volume = modal.Volume.from_name("dubduo-hf-cache", create_if_missing=True)
drama_volume = modal.Volume.from_name("dubduo-drama3", create_if_missing=True)
voices = modal.Dict.from_name("dubduo-voices", create_if_missing=True)

HOME = "/cache/dubduo"
ENV = {"HF_HOME": "/cache/hf", "DUBDUO_HOME": HOME, "DUBDUO_CACHE": HOME + "/cache", "HF_XET_HIGH_PERFORMANCE": "1"}

base_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "git", "sox", "libsox-dev")
    .pip_install("torch==2.11.0", "torchaudio==2.11.0", "torchvision==0.26.0", extra_index_url="https://download.pytorch.org/whl/cu128")
    .pip_install("qwen-tts==0.1.1", "transformers==4.57.3", "accelerate==1.12.0", "audio-separator[gpu]==0.47.0", "librosa", "soundfile", "audioread")
    .env(ENV)
)
tools_image = base_image.pip_install("audioseal==0.2.0", "rapidocr==3.10.0", "opencv-python-headless").env({"NUMBA_CACHE_DIR": "/cache/numba"})  # librosa is compiled once, not by every machine
# the two images below are the ones of the listening test (docs/voice-models.md): same steps, so Modal does not build them again
index_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "git-lfs", "ffmpeg")
    .pip_install("uv", "huggingface_hub[cli]")
    .run_commands(
        "git clone --depth 1 https://github.com/index-tts/index-tts.git /opt/index-tts",
        "cd /opt/index-tts && uv sync",
        "cd /opt/index-tts && hf download IndexTeam/IndexTTS-2.5 --local-dir=checkpoints",
    )
)
# The image's own start-up script installs the newest upstream code each time, which stopped matching the libraries in the
# image (2026-12-30: "No module named sglang.srt.entrypoints.server_utils"). Both are pinned: the image by its digest, the
# code to the commit that raised those libraries to the version the image has (sglang 1.0.0).
drama_image = (modal.Image.from_registry("hongccc/sglang-omni@sha256:c19e7152c0a6c8ff1a78615b51eecc88257c3fe4f8e0ffc3003db2afcc3f76a3")
               .run_commands("git init -q /workspace/sglang-omni && cd /workspace/sglang-omni"
                             " && git fetch -q --depth 1 https://github.com/sgl-project/sglang-omni.git a6ff6c4dfb4687fc535eb80236eb2494368d20bd && git checkout -q FETCH_HEAD"
                             " && python3 -m pip install --no-deps --no-build-isolation -e .")
               .env({"SGLANG_OMNI_AUTO_CLONE": "0"}).workdir("/workspace/sglang-omni"))
fetch_image = modal.Image.debian_slim(python_version="3.12").pip_install("huggingface_hub[cli,hf_transfer]")


class VoiceGone(Exception):
    """The reference audio under this hash has expired: send it again."""


def _voice(key, seen):
    if key not in seen:
        got = voices.get(key)
        if got is None:
            raise VoiceGone(key)
        seen[key] = got
    return seen[key]


def _array(data):
    import io

    import soundfile as sf
    x, sr = sf.read(io.BytesIO(data), dtype="float32")
    return x, sr


def _flac(x, sr):
    import io

    import numpy as np
    import soundfile as sf
    b = io.BytesIO()
    sf.write(b, np.asarray(x, dtype=np.float32), sr, format="FLAC")
    return b.getvalue()


# ---------------------------------------------------------------- voices out of the soundtrack

@app.function(image=base_image, gpu=GPU["separate"], volumes={"/cache": models_volume}, timeout=3600, scaledown_window=SHORT, max_containers=6)
@_metered
def separate(audio: bytes, model: str, overlap: int) -> dict:
    """A piece of the soundtrack (FLAC) → {"vocals.flac": bytes}. Cut and joined by cloud.separate."""
    import tempfile
    from pathlib import Path

    from dubduo import separate as sep
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / "audio.flac").write_bytes(audio)
        sep.run(d / "audio.flac", d, model, overlap, log=print)
        out = {"vocals.flac": (d / "vocals.flac").read_bytes()}
    models_volume.commit()
    return out


# ---------------------------------------------------------------- speech recognition

@app.function(image=base_image, gpu=GPU["whisper"], volumes={"/cache": models_volume}, timeout=1800, scaledown_window=IDLE)
@_metered
def whisper(what: str, model: str, clips: list, lang: str) -> list:
    """what: "transcribe" → [(text, confidence)], "listen" → [text], "detect" → [language code] for 16 kHz FLAC clips."""
    from dubduo import asr
    out = asr.on_model(what, model, [_array(c)[0] for c in clips], lang)
    models_volume.commit()
    return out


# ---------------------------------------------------------------- the small measurements (analysis.py)

def _measure(what, clips, sr):
    from dubduo import analysis
    out = analysis.here(what, [_array(c)[0] if sr else c for c in clips], sr)
    models_volume.commit()
    return out


# Loading the libraries takes a machine 15 seconds: it is stored as it is afterwards (memory snapshot) and started from there.
@app.cls(image=tools_image, cpu=8, memory=8192, volumes={"/cache": models_volume}, timeout=1800, scaledown_window=60, max_containers=6, enable_memory_snapshot=True)
@modal.concurrent(max_inputs=4)
class Tools:
    @modal.enter(snap=True)
    @_once
    def load(self):
        import numpy as np

        from dubduo import analysis
        x = np.sin(np.arange(32000) / 12, dtype=np.float32) * 0.2
        for what in ("take", "emotion"):
            analysis.here(what, [x], 16000)
        models_volume.commit()

    @modal.enter(snap=False)
    def wake(self):
        awake()

    @modal.method()
    @_metered
    def measure(self, what: str, clips: list, sr: int) -> list:
        _ready(self)
        return _measure(what, clips, sr)


@app.function(image=tools_image, volumes={"/cache": models_volume}, timeout=3600)
def fetch_small() -> None:
    from dubduo import dialogue
    dialogue._download(None)
    models_volume.commit()


@app.function(image=tools_image, gpu=GPU["speech"], volumes={"/cache": models_volume}, timeout=1800, scaledown_window=60, max_containers=4)
@_metered
def tools_gpu(what: str, clips: list, sr: int) -> list:
    return _measure(what, clips, sr)


# ---------------------------------------------------------------- voice models. speak(line) → FLAC
# line: {"text", "lang", "voice": hash of the character's reference audio, "voice_text", "act": FLAC of this line's
#        original performance or None (then a calm reading), "act_context": (FLAC, text) or None, "act_text",
#        "direction": "angry, shouting", "max_seconds"}

# Lines are voiced sixteen at a time. One by one the card mostly waits: 5.7 s a line on an L4, 2.0 s on an L40S; in batches of
# 16 on the L40S 0.25 s, at an eighth of the price per line (2026-12-30). Modal gathers the calls of a moment into a batch.
@app.cls(image=base_image, gpu=GPU["qwen"], volumes={"/cache": models_volume}, timeout=1800, scaledown_window=IDLE, max_containers=2)
class Qwen:
    model_id: str = modal.parameter()

    @modal.enter()
    @_once
    def load(self):
        import torch
        from qwen_tts import Qwen3TTSModel
        self.tts = Qwen3TTSModel.from_pretrained(self.model_id, device_map="cuda:0", dtype=torch.bfloat16)
        self.seen, self.timbre = {}, {}
        models_volume.commit()

    def _prompt(self, line):
        key = line["voice"]
        if key not in self.timbre:
            self.timbre[key] = self.tts.create_voice_clone_prompt(ref_audio=_array(_voice(key, self.seen)), x_vector_only_mode=True)
        if not line.get("act"):
            return self.timbre[key][0]
        p = self.tts.create_voice_clone_prompt(ref_audio=_array(line["act"]), ref_text=line["act_text"], x_vector_only_mode=False)[0]
        p.ref_spk_embedding = self.timbre[key][0].ref_spk_embedding  # the timbre of the character, the performance of the line
        return p

    @modal.batched(max_batch_size=16, wait_ms=150)
    @_metered_each
    def speak(self, line: list) -> list:
        _ready(self)
        import torch
        out = [b""] * len(line)   # None: only to be there (cloud.ahead)
        at = [i for i, x in enumerate(line) if x is not None]
        # together, except a line with a seed: it must come out the same whoever its neighbours are
        for part in [[i for i in at if line[i].get("seed") is None]] + [[i] for i in at if line[i].get("seed") is not None]:
            if not part:
                continue
            rows = [line[i] for i in part]
            if rows[0].get("seed") is not None:
                torch.manual_seed(rows[0]["seed"])
            wavs, sr = self.tts.generate_voice_clone(text=[r["text"] for r in rows], language=[r["lang"] for r in rows], voice_clone_prompt=[self._prompt(r) for r in rows],
                                                     max_new_tokens=int(max(r["max_seconds"] for r in rows) * 12))
            for i, r, w in zip(part, rows, wavs):
                out[i] = _flac(w[:int(r["max_seconds"] * sr)], sr)
        return out


INDEX_RUNNER = r'''
import json, sys
from indextts.infer_v2_5 import IndexTTS2
out = sys.stdout
sys.stdout = sys.stderr  # the model prints as it works; answers go out alone
tts = IndexTTS2(cfg_path="checkpoints/config.yaml", model_dir="checkpoints", use_bf16=True)
print("ready", file=out, flush=True)
for row in sys.stdin:
    x = json.loads(row)
    try:
        tts.infer(spk_audio_prompt=x["voice"], text=x["text"], lang=x["lang"], emo_audio_prompt=x["act"], output_path=x["out"])
        print("ok", file=out, flush=True)
    except Exception as e:
        print("error " + repr(e).replace("\n", " "), file=out, flush=True)
'''


@app.cls(image=index_image, gpu=GPU["index"], volumes={"/cache": models_volume}, timeout=1800, scaledown_window=IDLE, max_containers=7)
class Index:
    @modal.enter()
    @_once
    def load(self):
        import os
        import subprocess
        os.makedirs("/cache/index-tts", exist_ok=True)
        hfc = "/opt/index-tts/checkpoints/hf_cache"
        if not os.path.islink(hfc):
            subprocess.run(["rm", "-rf", hfc])
            os.symlink("/cache/index-tts", hfc)
        self.p = subprocess.Popen(["/opt/index-tts/.venv/bin/python", "-c", INDEX_RUNNER], cwd="/opt/index-tts", text=True,
                                  env={**os.environ, "PYTHONPATH": "/opt/index-tts"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._answer("ready")
        self.seen = {}
        models_volume.commit()

    def _answer(self, want):
        got = self.p.stdout.readline().strip()
        if got != want:
            raise RuntimeError("IndexTTS: " + (got or "the model process ended, see the log on modal.com"))

    @modal.method()
    @_metered
    def speak(self, line: dict) -> bytes:
        _ready(self)
        if line is None:  # only to be there (cloud.ahead)
            return b""
        import json
        from pathlib import Path
        voice, act, out = Path(f"/tmp/{line['voice']}.flac"), Path("/tmp/act.flac"), Path("/tmp/out.wav")
        if not voice.exists():
            voice.write_bytes(_voice(line["voice"], self.seen))
        if line.get("act"):
            act.write_bytes(line["act"])
        self.p.stdin.write(json.dumps({"voice": str(voice), "act": str(act) if line.get("act") else None, "text": line["text"],
                                       "lang": line["lang"], "out": str(out)}) + "\n")
        self.p.stdin.flush()
        self._answer("ok")
        return out.read_bytes()  # WAV: this image's own Python has no audio library


@app.function(image=fetch_image, volumes={"/models": drama_volume}, timeout=7200, env={"HF_HUB_ENABLE_HF_TRANSFER": "1"})
def fetch_drama() -> bool:
    """The 37 GB of Drama 3 into the volume, once, without a graphics card waiting for it. True if they were missing."""
    import os

    from huggingface_hub import snapshot_download
    if os.path.exists("/models/drama-3/.complete"):
        return False
    snapshot_download("fishaudio/drama-3", local_dir="/models/drama-3")
    open("/models/drama-3/.complete", "w").close()
    drama_volume.commit()
    return True


@app.cls(image=drama_image, gpu=GPU["drama"], volumes={"/models": drama_volume}, timeout=1800, startup_timeout=1800, scaledown_window=IDLE, max_containers=1)
@modal.concurrent(max_inputs=8)
class Drama:
    @modal.enter()
    @_once
    def load(self):
        import subprocess
        import time
        import urllib.request
        self.log = open("/tmp/server.log", "w")
        self.p = subprocess.Popen(["sgl-omni", "serve", "--model-path", "/models/drama-3", "--port", "8000"], stdout=self.log, stderr=subprocess.STDOUT)
        t0 = time.time()
        while True:
            try:
                if urllib.request.urlopen("http://localhost:8000/health", timeout=5).status == 200:
                    break
            except Exception:  # noqa: BLE001  (not up yet)
                pass
            if self.p.poll() is not None or time.time() - t0 > 1500:
                raise RuntimeError("Drama 3 did not start: " + open("/tmp/server.log").read()[-1500:])
            time.sleep(2)
        self.seen = {}

    @modal.method()
    @_metered
    def speak(self, line: dict) -> bytes:
        _ready(self)
        if line is None:  # only to be there (cloud.ahead)
            return b""
        import base64
        import json
        import urllib.request
        ref = "data:audio/flac;base64," + base64.b64encode(_voice(line["voice"], self.seen)).decode()
        text = (f"[{line['direction']}] " if line.get("direction") else "") + line["text"]
        body = {"input": text, "response_format": "wav", "references": [{"audio_path": ref, "text": line["voice_text"]}]}
        req = urllib.request.Request("http://localhost:8000/v1/audio/speech", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=300).read()
