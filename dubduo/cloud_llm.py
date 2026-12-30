"""The language model in the user's Modal account: reads the script and translates (vLLM, OpenAI requests).

An app of its own, apart from cloud_app.py, and with none of DubDuo's other files: its stored start (below) is lost with
every change to what the app consists of, and storing a new one takes eight minutes. So it is put there again only when
this file changes, not with every version of DubDuo.
"""
import time

import modal

from .cloud_machine import _metered, _once, _ready, awake

NAME = "dubduo-llm"
IDLE = 120          # seconds the machine waits for more work before it stops
GPU = "H100"

app = modal.App(NAME, include_source=False)
llm_volume = modal.Volume.from_name("dubduo-llm", create_if_missing=True)
own = {"module": "dubduo", "ignore": ~modal.FilePatternMatcher("**/dubduo/__init__.py", "**/dubduo/cloud_llm.py", "**/dubduo/cloud_machine.py", "__init__.py", "cloud_llm.py", "cloud_machine.py")}
LLM_ENV = {"HF_HOME": "/models/hf", "VLLM_CACHE_ROOT": "/models/vllm", "XDG_CACHE_HOME": "/models/xdg", "VLLM_ENGINE_READY_TIMEOUT_S": "1500"}
llm_image = (modal.Image.from_registry("vllm/vllm-openai:v0.36.0", setup_dockerfile_commands=["RUN ln -sf $(command -v python3) /usr/local/bin/python"])
             .entrypoint([]).add_local_python_source(own["module"], ignore=own["ignore"]))   # LLM_ENV not here: a folder under /models in the image keeps the volume from being mounted
fetch_image = (modal.Image.debian_slim(python_version="3.12").pip_install("huggingface_hub[cli,hf_transfer]")
               .add_local_python_source(own["module"], ignore=own["ignore"]))

# how each model is served: the command of its vLLM recipe (recipes.vllm.ai). The small second model guesses the next words
# and the large one only confirms them: the same translation in a third of the time (75 lines: 51 s → 15 s, 2026-12-30)
LLM_DRAFT = {"RedHatAI/gemma-4-31B-it-FP8-block": "google/gemma-4-31B-it-assistant"}
LLM_FLAGS = {"RedHatAI/gemma-4-31B-it-FP8-block": ["--reasoning-parser", "gemma4", "--kv-cache-dtype", "fp8"]}


@app.function(image=fetch_image, volumes={"/models": llm_volume}, timeout=7200, cpu=4, memory=8192, env={"HF_HOME": "/models/hf", "HF_XET_HIGH_PERFORMANCE": "1"})
def fetch_llm(model: str) -> bool:
    """The model into the volume, once, without a graphics card waiting for it."""
    from huggingface_hub import snapshot_download
    for m in (model, LLM_DRAFT[model]):
        snapshot_download(m)
    llm_volume.commit()
    return True


# Starting the server takes six minutes. So Modal keeps a picture of the machine as it is once the server is up (memory
# snapshot, with the graphics card's memory), and the next start continues from there. For the picture the model is moved
# out of the card's memory (sleep), and back when a machine wakes up from it.
@app.cls(image=llm_image, env={**LLM_ENV, "VLLM_SERVER_DEV_MODE": "1", "TORCH_CPP_LOG_LEVEL": "FATAL"}, gpu=GPU, volumes={"/models": llm_volume}, memory=98304,
         timeout=1800, startup_timeout=1500, scaledown_window=IDLE, max_containers=1, enable_memory_snapshot=True, experimental_options={"enable_gpu_snapshot": True})
@modal.concurrent(max_inputs=16)
class Llm:
    model_id: str = modal.parameter()

    def _post(self, path, body=None):
        import json
        import urllib.error
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1:8000" + path, json.dumps(body).encode() if body else b"", {"Content-Type": "application/json"}, method="POST")
        try:
            return urllib.request.urlopen(req, timeout=900).read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(e.read().decode("utf-8", "replace")[:500]) from None

    def _chat(self, body):
        import json
        return json.loads(self._post("/v1/chat/completions", {**body, "model": "m", "chat_template_kwargs": {"enable_thinking": False}}))

    @modal.enter(snap=True)
    @_once
    def load(self):
        import json
        import subprocess
        import urllib.request
        self.log = open("/tmp/server.log", "w")
        draft = json.dumps({"model": LLM_DRAFT[self.model_id], "num_speculative_tokens": 4})
        self.p = subprocess.Popen(["vllm", "serve", self.model_id, "--served-model-name", "m", "--port", "8000", "--max-model-len", "65536", "--max-num-seqs", "16",
                                   "--language-model-only", "--enable-sleep-mode", "--speculative-config", draft, *LLM_FLAGS[self.model_id]], stdout=self.log, stderr=subprocess.STDOUT)
        t0 = time.time()
        while True:
            try:
                if urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=5).status == 200:
                    break
            except Exception:  # noqa: BLE001  (not up yet)
                pass
            if self.p.poll() is not None or time.time() - t0 > 1400:
                raise RuntimeError(open("/tmp/server.log").read()[-1500:])
            time.sleep(1)
        llm_volume.commit()  # what was compiled for this card: the next full start is shorter
        for _ in range(2):
            self._chat({"messages": [{"role": "user", "content": "Translate to English: 急げ"}], "max_tokens": 40})
        self._post("/sleep?level=1")

    @modal.enter(snap=False)
    def wake(self):
        awake()
        if not self.broken:
            self._post("/wake_up")

    @modal.method()
    @_metered
    def chat(self, body: dict) -> dict:
        """An OpenAI chat request → its answer. None: only be there (cloud.warm)."""
        _ready(self)
        return self._chat(body) if body else {}
