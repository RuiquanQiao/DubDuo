"""The part of DubDuo that runs on Modal (设置 › 处理位置 › 云端): the three jobs that load the graphics card.

- Separate   voices out of the soundtrack          the same code as on this computer (separate.py)
- Whisper    speech recognition and listening back  the same code (asr.py)
- Qwen / Index / Drama   one voice model each       one line per call; several containers run side by side

Deployed into the user's own Modal account by cloud.py; nothing here is shared with anyone. At the top only modal and
the standard library: this file is imported on this computer (to deploy) and in every container, and the voice models'
images do not have DubDuo's other libraries. A container goes away after two idle minutes, and with it the cost.

Voice of a character: its reference audio is stored once under a hash (modal.Dict, forgotten by Modal after a week
without use) and every line names the hash, so a whole episode does not send the same clips 300 times.
"""
import os
import time
import uuid

import modal

BORN, MACHINE = time.time(), os.environ.get("MODAL_TASK_ID") or uuid.uuid4().hex   # of this container
NAME = "dubduo"
IDLE = 120          # seconds a container waits for more work before it stops
GPU = {"separate": "L4", "whisper": "L4", "qwen": "L4", "index": "L4", "drama": "H100"}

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


def _metered(work):
    """The result and (machine, when it started, when this call ended), from which usage.py works out the cost: the caller
    cannot tell the minutes it waited for a free machine, which cost nothing, from the ones that are paid."""
    import functools

    @functools.wraps(work)
    def run(*args, **kwargs):
        out = work(*args, **kwargs)
        return out, (MACHINE, BORN, time.time())
    return run


def _once(load):
    """A model that does not start fails the lines that wait for it. Left to Modal, a container that fails while starting is
    started again and again, each time on a paid graphics card, while the caller waits (2026-12-06 and 12-30)."""
    import functools

    @functools.wraps(load)
    def run(self):
        self.broken = ""
        try:
            load(self)
        except Exception as e:  # noqa: BLE001
            self.broken = f"{type(e).__name__}: {e}"[-1500:]
            print("model did not start:", self.broken)
    return run


def _ready(self):
    if self.broken:
        raise RuntimeError("model did not start: " + self.broken)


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

@app.function(image=base_image, gpu=GPU["separate"], volumes={"/cache": models_volume}, timeout=3600, scaledown_window=IDLE)
@_metered
def separate(audio: bytes, model: str, overlap: int) -> dict:
    """The original soundtrack (FLAC) → {"vocals.flac": bytes, "bgm.peaks50.json": bytes}."""
    import tempfile
    from pathlib import Path

    from dubduo import separate as sep
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / "audio.flac").write_bytes(audio)
        sep.run(d / "audio.flac", d, model, overlap, log=print)
        out = {n: (d / n).read_bytes() for n in ("vocals.flac", "bgm.peaks50.json")}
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


# ---------------------------------------------------------------- voice models. speak(line) → FLAC
# line: {"text", "lang", "voice": hash of the character's reference audio, "voice_text", "act": FLAC of this line's
#        original performance or None (then a calm reading), "act_context": (FLAC, text) or None, "act_text",
#        "direction": "angry, shouting", "max_seconds"}

@app.cls(image=base_image, gpu=GPU["qwen"], volumes={"/cache": models_volume}, timeout=1800, scaledown_window=IDLE, max_containers=4)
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

    @modal.method()
    @_metered
    def speak(self, line: dict) -> bytes:
        _ready(self)
        import torch
        key = line["voice"]
        if key not in self.timbre:
            self.timbre[key] = self.tts.create_voice_clone_prompt(ref_audio=_array(_voice(key, self.seen)), x_vector_only_mode=True)
        prompt = self.timbre[key]
        if line.get("act"):
            prompt = self.tts.create_voice_clone_prompt(ref_audio=_array(line["act"]), ref_text=line["act_text"], x_vector_only_mode=False)
            prompt[0].ref_spk_embedding = self.timbre[key][0].ref_spk_embedding  # the timbre of the character, the performance of the line
        if line.get("seed") is not None:
            torch.manual_seed(line["seed"])
        wavs, sr = self.tts.generate_voice_clone(text=line["text"], language=line["lang"], voice_clone_prompt=prompt,
                                                 max_new_tokens=int(line["max_seconds"] * 12))
        return _flac(wavs[0], sr)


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


@app.cls(image=index_image, gpu=GPU["index"], volumes={"/cache": models_volume}, timeout=1800, scaledown_window=IDLE, max_containers=4)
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
        import base64
        import json
        import urllib.request
        ref = "data:audio/flac;base64," + base64.b64encode(_voice(line["voice"], self.seen)).decode()
        text = (f"[{line['direction']}] " if line.get("direction") else "") + line["text"]
        body = {"input": text, "response_format": "wav", "references": [{"audio_path": ref, "text": line["voice_text"]}]}
        req = urllib.request.Request("http://localhost:8000/v1/audio/speech", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=300).read()
