"""Local or cloud (设置 › 处理位置, 2026-12-30; dubduo/cloud.py): which step runs where, what a voice model that only runs in
the cloud does on this computer, several lines at once, stopping, and a model that fails. The cloud is replaced by a stand-in:
no account, no network, no graphics card. Run: python tests/test_cloud.py"""
import atexit
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
(ROOT / ".cache").mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-cloud-", dir=ROOT / ".cache"))
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ.update(DUBDUO_HOME=str(home), DUBDUO_DATA=str(home / "data"), MODAL_CONFIG_PATH=str(home / "modal.toml"))
os.environ.pop("MODAL_TOKEN_ID", None)
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from dubduo import asr, cloud, control, eta, pipeline, settings, tts  # noqa: E402
from dubduo.media import SR  # noqa: E402
from dubduo.project import Character, Project, Segment  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def refused(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return str(e)
    return ""


INDEX, DRAMA = "IndexTeam/IndexTTS-2.5", "fishaudio/drama-3"

# ---- which step runs where
check(not any(cloud.uses(s) for s in ("separate", "asr", "voice")), "everything runs on this computer until the user chooses the cloud")
settings.save({"compute": {"where": "cloud", "asr": False}})
check([cloud.uses(s) for s in ("separate", "asr", "voice")] == [True, False, True], "in the cloud, a step switched off stays on this computer")
check(eta._key("voice") == "voice@cloud" and eta._key("transcribe") == "transcribe", "the time a step takes is learned separately for each place")
settings.save({"compute": {"where": "local"}})
check(not cloud.uses("voice") and eta._key("voice") == "voice", "back to this computer")

# ---- voice models
check(isinstance(tts.engine(settings.QWEN, "en") if tts.model.__name__ and setattr(tts, "model", lambda m: None) is None else None, tts.LocalQwen), "Qwen3-TTS runs on this computer")
check("仅可在云端运行" in refused(lambda: tts.engine(INDEX, "en")), "a cloud-only model on this computer is refused with what to do, not quietly sent away")
settings.save({"compute": {"where": "cloud", "asr": True}})
check("不支持" in refused(lambda: tts.engine(INDEX, "ko")), "a language the model does not speak is refused before anything starts")
check("连接" in refused(lambda: tts.engine(settings.QWEN, "en")), "without an account the message says to connect one")


# ---- a stage in the "cloud"
class Fake:
    kind, workers = "qwen", cloud.WORKERS
    now = peak = 0
    lines, lock = [], threading.Lock()
    fail = None

    def __init__(self, model_id):
        self.kind = settings.TTS_MODELS[model_id]["engine"]

    def speak(self, line, voice, sr):
        with Fake.lock:
            Fake.now += 1
            Fake.peak = max(Fake.peak, Fake.now)
            Fake.lines.append(line)
        time.sleep(0.15)
        with Fake.lock:
            Fake.now -= 1
        if Fake.fail:
            raise cloud.CloudError(Fake.fail)
        t = np.arange(int(1.2 * 24000)) / 24000
        return (0.2 * np.sin(2 * np.pi * 180 * t)).astype(np.float32), 24000


cloud.Voice, cloud.ensure = Fake, lambda say=None: None
tts.voiceprint.embed = lambda x, sr: np.ones(8) / np.sqrt(8)
p = Project(id="ep1", name="ep", source=str(home / "ep.mkv"), stage="translated", tgt_lang="en", src_lang="ja", duration=30)
p.characters = [Character(id="c1", name="A", color="#888888")]
p.segments = [Segment(id=f"s{i}", start=i * 2, end=i * 2 + 1.5, src="なにかを言った", tgt=f"This is line number {'abcdefgh'[i]}.", speaker="c1",
                      direction={"emotion": "angry", "intensity": 3, "delivery": "shouting"}) for i in range(8)]
p.save()
import soundfile as sf  # noqa: E402
t = np.arange(30 * SR) / SR
sf.write(p.dir / "vocals.flac", (0.2 * np.sin(2 * np.pi * 200 * t)).astype(np.float32), SR)


class Job:
    def __init__(self):
        self.said = []

    def say(self, m, x=None):
        control.check()
        self.said.append((m, x))


job = Job()
pipeline.stage_voice(Project.load("ep1"), job)
q = Project.load("ep1")
check(all(len(s.takes) == 1 and (q.dir / s.takes[0].file).exists() for s in q.segments), f"8 lines voiced side by side are all kept ({sum(bool(s.takes) for s in q.segments)} of 8)")
check(2 <= Fake.peak <= cloud.WORKERS, f"several at a time, at most {cloud.WORKERS} (saw {Fake.peak})")
check(job.said[-1][1] > 0.9 and all(a[1] <= b[1] for a, b in zip(job.said, job.said[1:]) if a[1] is not None and b[1] is not None), "progress only goes forward")
check(all(l["act"] is not None and l["lang"] != "en" for l in Fake.lines), "Qwen gets the performance as sound and the language by its name")

for model, want in ((INDEX, lambda l: l["act"] is not None and l["lang"] == "en" and not l["direction"]), (DRAMA, lambda l: l["act"] is None and l["direction"] == "very angry, shouting")):
    Fake.lines.clear()
    settings.save({"tts": {"model": model}})
    pipeline.stage_voice(Project.load("ep1"), Job(), only=["s0", "s1"])
    check(Fake.lines and all(want(l) for l in Fake.lines), f"{settings.TTS_MODELS[model]['name']} gets what it understands")

# ---- failing and stopping
Fake.fail = "本月额度已用尽。"
Fake.lines.clear()
before = [len(s.takes) for s in Project.load("ep1").segments]
check("额度" in refused(lambda: pipeline.stage_voice(Project.load("ep1"), Job(), only=[s.id for s in p.segments])), "a failure in the cloud reaches the user as it is")
check(len(Fake.lines) <= 2 * cloud.WORKERS and [len(s.takes) for s in Project.load("ep1").segments] == before, f"the rest is not sent after it ({len(Fake.lines)} of 8), nothing half-done is stored")

# ---- recognition
settings.save({"compute": {"where": "cloud"}})
sent = []
cloud.whisper = lambda what, model, clips, lang, progress=None, **k: (sent.append((what, len(clips))), [("hello", 0.9)] * len(clips) if what == "transcribe" else ["ja"] * len(clips))[1]
x = np.zeros(10 * SR, dtype=np.float32)
check(asr.transcribe(x, [(0, 1), (2, 3)], lang="ja") == [("hello", 0.9)] * 2 and asr.detect(x, [(0, 1), (2, 3)]) == ("ja", 1.0) and sent == [("transcribe", 2), ("detect", 2)], "recognition goes to the cloud too")
settings.save({"compute": {"asr": False}})
asr.on_model = lambda what, model, clips, lang, **k: [("here", 0.5)] * len(clips)
check(asr.transcribe(x, [(0, 1)], lang="ja") == [("here", 0.5)], "and stays here when that step is switched off")
check(asr.transcribe(x, [], lang="ja") == [], "no lines: nothing is started")

# a finished call brings the machine's times along; one of the previous version, still up after an update, does not
from dubduo import usage  # noqa: E402


class Remote:
    def __init__(self, answer):
        self.answer = answer

    def spawn(self, *args):
        return self

    def get(self, timeout):
        return self.answer


m = usage.begin("qc")
check(cloud._call(Remote((["you"], ("m1", 100.0, 160.0))), gpu="whisper") == ["you"], "the answer without the machine's times")
check(cloud._call(Remote(["you"]), gpu="whisper") == ["you"], "an answer of the version before the update is accepted")
check(m.record("done")["cloud"] == [{"step": "transcribe", "gpu": "L4", "seconds": 180, "usd": 0.04}], f"60 s at work and 120 s ready are booked: {m.record('done')['cloud']}")
usage.finish(m, "done")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
