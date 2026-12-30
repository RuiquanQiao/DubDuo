"""Local or cloud (设置 › 模型, 2026-12-30; dubduo/cloud.py): which step runs where, what a voice model that only runs in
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
check(not cloud.on() and not cloud.translates(), "everything runs on this computer until the user chooses the cloud")
# the settings of 2026-12-30 01:00: the cloud was chosen, and translation still asked Ollama on this computer
import json  # noqa: E402
settings.SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
settings.SETTINGS_FILE.write_text(json.dumps({"compute": {"where": "cloud", "separate": True, "asr": False, "voice": True},
                                              "llm": {"provider": "ollama", "base_url": "http://localhost:11434/v1", "model": "gemma4:31b-cloud", "api_key": ""}}), encoding="utf-8")
check(cloud.on() and cloud.translates() and "asr" not in settings.load()["compute"], "the cloud means every model, the language model too; older switches per step are gone")
from dubduo import llm  # noqa: E402
asked, real_chat, real_post = [], cloud.chat, llm._post
cloud.chat = lambda model, body: asked.append((model, body)) or {"choices": [{"message": {"content": '{"ok": 1}'}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}
llm._post = lambda *a: check(False, "nothing asks a service on this computer")
check(llm.chat([{"role": "user", "content": "x"}]) == {"ok": 1} and asked[0][0] == settings.CLOUD_LLM and asked[0][1]["response_format"], "a question goes to the model in the cloud")
llm._post = real_post
cloud._asked["q"] = time.time() - 60
check("正在启动" in cloud.starting(), "a question that waits for the machine to start says so")
cloud._asked.clear()
check(cloud.starting() == "", "and nothing is said otherwise")
settings.save({"llm": {"via": "api"}})
check(cloud.on() and not cloud.translates(), "a service with the user's own key can still translate")
settings.save({"llm": {"via": "auto"}})
def no_credit(model, body):
    raise cloud.CloudError("本月额度已用完。")
cloud.chat = no_credit
check("额度" in refused(lambda: llm.chat([{"role": "user", "content": "x"}])), "what is wrong in the cloud reaches the user as it is, at once")
cloud.chat = real_chat
check(eta._key("voice") == "voice@cloud2" and eta._key("script") == "script@cloud2" and eta._key("render") == "render", "the time a step takes is learned separately for each place")
settings.save({"compute": {"where": "local"}})
check(not cloud.on() and eta._key("voice") == "voice", "back to this computer")

# ---- the account, chosen and limited in the settings
def toml(**who):
    cloud.TOKEN_FILE.write_text("".join(f'[{n}]\ntoken_id = "ak-{n}"\ntoken_secret = "as-{n}"\n' + ("active = true\n" if a else "") for n, a in who.items()), encoding="utf-8")


toml(one=False, two=True)
check(cloud._token()[2] == "two", "without a choice, the account Modal's own command line uses")
cloud.choose("one")
check(cloud._token()[2] == "one" and settings.load()["compute"]["where"] == "local", "another account of this computer can be chosen, the place stays")
settings.save({"compute": {"where": "local"}})
check(cloud._token()[2] == "one", "and is still chosen after another setting is saved")
cloud.choose("")
check(cloud._token() is None and len(cloud._profiles()) == 2, "signing out leaves Modal's own file as it is")
check("重新添加" in refused(lambda: cloud.choose("three")), "an account that is not there is refused")
check("格式" in refused(lambda: cloud.add_token("x", "y")) and len(cloud._profiles()) == 2, "something that is no token is not kept")
cloud._keep("ak-new", "as-new", "new")
import tomllib  # noqa: E402
kept = tomllib.loads(cloud.TOKEN_FILE.read_text(encoding="utf-8"))
check(cloud._token()[2] == "new" and kept["two"].get("active") and not kept["new"].get("active"), "a new account is used here; the command line keeps its own")
real_account = cloud._account
cloud._account = lambda fresh=False: {"used": 12.0}
settings.save({"compute": {"limit": 10}})
check("上限" in refused(cloud.within_limit), "no work is sent once the month's limit is reached")
settings.save({"compute": {"limit": 0}})
check(refused(cloud.within_limit) == "", "0: no limit")
settings.save({"compute": {"limit": 30, "account": ""}})
cloud._account = real_account
cloud.TOKEN_FILE.unlink()
settings.save({"asr": {"multi": "openai/whisper-large-v3"}})
check(asr.model_for("en") == "openai/whisper-large-v3" and asr.model_for("ja") == asr.JA_MODEL, "the recognition model of the other languages is the chosen one")
settings.save({"asr": {"multi": asr.MULTI}})

# ---- voice models
check(isinstance(tts.engine(settings.QWEN, "en") if tts.model.__name__ and setattr(tts, "model", lambda m: None) is None else None, tts.LocalQwen), "Qwen3-TTS runs on this computer")
check("仅可在云端运行" in refused(lambda: tts.engine(INDEX, "en")), "a cloud-only model on this computer is refused with what to do, not quietly sent away")
settings.save({"compute": {"where": "cloud"}})
check("不支持" in refused(lambda: tts.engine(INDEX, "ko")), "a language the model does not speak is refused before anything starts")
check("连接" in refused(lambda: tts.engine(settings.QWEN, "en")), "without an account the message says to connect one")


# ---- a stage in the "cloud"
class Fake:
    kind, workers = "qwen", cloud.WORKERS['qwen']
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
from dubduo import analysis  # noqa: E402
judging = {"now": 0, "peak": 0}


def measured(what, clips, sr, batch, progress=None):
    if what == "take":
        judging["now"] += 1
        judging["peak"] = max(judging["peak"], judging["now"])
        time.sleep(0.2)
        judging["now"] -= 1
    v = np.ones(8) / np.sqrt(8)
    return [(v, None) if what == "take" else v if what == "voiceprint" else None for _ in clips]


cloud.tools = measured
tts.voiceprint.embed = lambda x, sr: np.ones(8) / np.sqrt(8)
p = Project(id="ep1", name="ep", source=str(home / "ep.mkv"), stage="translated", tgt_lang="en", src_lang="ja", duration=30)
p.characters = [Character(id="c1", name="A", color="#888888")]
cloud.WORKERS["qwen"] = 5   # fewer than there are lines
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

    def count(self, *a):
        pass

    each = pipeline.Job.each

    def part(self, name, otherwise=None):
        return otherwise


from dubduo import qc
heard, real_listen = [], qc.listen
qc.listen = lambda p_, todo, progress=None: heard.extend(s.id for s in todo) or {s.id: (s.take_id, p_.take(s).text, 0.0) for s in todo}

job = Job()
pipeline.stage_voice(Project.load("ep1"), job)
q = Project.load("ep1")
check(all(len(s.takes) == 1 and (q.dir / s.takes[0].file).exists() for s in q.segments), f"8 lines voiced side by side are all kept ({sum(bool(s.takes) for s in q.segments)} of 8)")
check(2 <= Fake.peak <= cloud.WORKERS['qwen'], f"several at a time (saw {Fake.peak})")
check(judging["peak"] > 1, f"takes are judged side by side too, not one after the other ({judging['peak']} at once)")
check(job.said[-1][1] > 0.9 and all(a[1] <= b[1] for a, b in zip(job.said, job.said[1:]) if a[1] is not None and b[1] is not None), "progress only goes forward")
check(all(l["act"] is not None and l["lang"] != "en" for l in Fake.lines), "Qwen gets the performance as sound and the language by its name")

for model, want in ((INDEX, lambda l: l["act"] is not None and l["lang"] == "en" and not l["direction"]), (DRAMA, lambda l: l["act"] is None and l["direction"] == "very angry, shouting")):
    Fake.lines.clear()
    settings.save({"tts": {"model": model}})
    pipeline.stage_voice(Project.load("ep1"), Job(), only=["s0", "s1"])
    check(Fake.lines and all(want(l) for l in Fake.lines), f"{settings.TTS_MODELS[model]['name']} gets what it understands")
check(heard == ["s0", "s1"] * 2, f"several lines voiced again are listened back to; a first voicing is not, its own step follows ({heard})")

# ---- failing and stopping
Fake.fail = "本月额度已用尽。"
Fake.lines.clear()
before = [len(s.takes) for s in Project.load("ep1").segments]
check("额度" in refused(lambda: pipeline.stage_voice(Project.load("ep1"), Job(), only=[s.id for s in p.segments])), "a failure in the cloud reaches the user as it is")
check(len(Fake.lines) <= 2 * cloud.WORKERS['qwen'] and [len(s.takes) for s in Project.load("ep1").segments] == before, f"the rest is not sent after it ({len(Fake.lines)} of 8), nothing half-done is stored")

qc.listen = real_listen

# ---- recognition
settings.save({"compute": {"where": "cloud"}})
sent = []
cloud.whisper = lambda what, model, clips, lang, progress=None, **k: (sent.append((what, len(clips))), [("hello", 0.9)] * len(clips) if what == "transcribe" else ["ja"] * len(clips))[1]
x = np.zeros(10 * SR, dtype=np.float32)
check(asr.transcribe(x, [(0, 1), (2, 3)], lang="ja") == [("hello", 0.9)] * 2 and asr.detect(x, [(0, 1), (2, 3)]) == ("ja", 1.0) and sent == [("transcribe", 2), ("detect", 2)], "recognition goes to the cloud too")
settings.save({"compute": {"where": "local"}})
asr.on_model = lambda what, model, clips, lang, **k: [("here", 0.5)] * len(clips)
check(asr.transcribe(x, [(0, 1)], lang="ja") == [("here", 0.5)], "and stays here when this computer is chosen")
check(asr.transcribe(x, [], lang="ja") == [], "no lines: nothing is started")

# ---- closing the program while calls are under way
import subprocess  # noqa: E402

code = """
import threading, time, sys
from dubduo import app, cloud
class Call:
    def get(self, timeout): time.sleep(0.05); raise TimeoutError
    def cancel(self): print('cancelled', flush=True)
from concurrent.futures import ThreadPoolExecutor
pool = ThreadPoolExecutor(2)
[pool.submit(cloud._wait, Call()) for _ in range(2)]
time.sleep(0.3)
getattr(app, '_end', lambda: None)()
"""
try:
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "DUBDUO_HOME": str(home)}, capture_output=True, text=True, timeout=30)
    check(r.returncode == 0 and r.stdout.count("cancelled") == 2, f"the program ends at once and its calls are cancelled {r.stdout.split()} {r.stderr[-300:]}")
except subprocess.TimeoutExpired:
    check(False, "the process stays after the window is closed")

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
check(m.record("done")["cloud"] == [{"step": "transcribe", "gpu": "L4", "seconds": 180, "usd": 0.037}], f"60 s at work and 120 s ready are booked: {m.record('done')['cloud']}")
usage.finish(m, "done")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
