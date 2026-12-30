"""What people read when something goes wrong, and small edits that used to lose something. Run: python tests/test_errors.py

A failure is told in Chinese and without the name of a Python class; a model downloaded the first time says how far it is;
a line split in two keeps text in both halves; separating the voices again does not send a finished episode back."""
import errno
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
import httpx  # noqa: E402

from dubduo import checks, errors, eta, fetching, llm, media, pipeline  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


CASES = [
    (llm.LLMError("语言模型返回错误 401。"), "语言模型返回错误 401。"),
    (OSError(errno.ENOSPC, "No space left on device"), "磁盘空间不足"),
    (PermissionError(13, "Permission denied", "a.mp4"), "a.mp4"),
    (FileNotFoundError(2, "No such file", "b.mkv"), "b.mkv"),
    (FileNotFoundError(2, "No such file", "ffmpeg"), "未安装 FFmpeg"),
    (RuntimeError("CUDA out of memory. Tried to allocate 2 GiB"), "显存或内存不足"),
    (RuntimeError("ffmpeg failed: x …\nmoov atom not found"), "已损坏"),
    (ConnectionError("reset by peer"), "网络连接失败"),
    (RuntimeError("couldn't connect to 'https://huggingface.co'"), "模型下载失败"),
]
for e, want in CASES:
    got = errors.explain(e)
    check(want in got and not re.search(r"\b\w+(Error|Exception)\b", got), f"{type(e).__name__} → {got}")
check("KeyError" in errors.explain(KeyError("x")) and "程序内部错误" in errors.explain(KeyError("x")), "an unforeseen error says it is the program's own")


def fail(job):
    raise llm.LLMError("语言模型没有响应。")


job = pipeline.submit("no-such-episode", "test", fail)
import time  # noqa: E402
end = time.time() + 10
while not job.finished and time.time() < end:
    time.sleep(0.05)
check(job.error == "语言模型没有响应。", f"a failed job gives the sentence alone: {job.error!r}")

real = httpx.Client.send


def refused(self, request, **kw):
    raise httpx.ConnectError("[WinError 10061] refused", request=request)


httpx.Client.send = refused
try:
    llm._post("http://127.0.0.1:9/v1/chat/completions", {}, {}, 5)
    check(False, "an unreachable model is an error")
except llm.LLMError as e:
    check("Ollama" in str(e) and "WinError" not in str(e), f"an unreachable local model: {e}")
finally:
    httpx.Client.send = real

broken = Path(home.HOME if hasattr(home, "HOME") else ".") / "broken.mp4"
broken.write_bytes(b"not a video" * 100)
try:
    media.probe(broken)
    check(False, "a broken video is an error")
except RuntimeError as e:
    check("已损坏" in errors.explain(e), f"a broken video: {errors.explain(e)}")
finally:
    broken.unlink()

check(eta.measured() == {}, "no time is given for what this machine has never done")

# ---- split
check(checks.cut("おはよう、元気ですか", 0.4) == ("おはよう、", "元気ですか"), "split at the pause")
check(checks.cut("one two three four", 0.5) == ("one two", "three four"), "split between words")
check(all(checks.cut("あいうえお", x)[i] for x in (0.05, 0.5, 0.95) for i in (0, 1)), "neither half is empty")
check(checks.cut("", 0.5) == ("", "") and checks.cut("あ", 0.5) == ("あ", ""), "nothing to split")

# ---- first download of a model
from huggingface_hub.utils import tqdm  # noqa: E402

said = []
fetching.begin(said.append)
bar = tqdm(total=400 * 2 ** 20, unit="B", unit_scale=True, disable=True)
bar.update(100 * 2 ** 20)
fetching.end()
bar.update(100 * 2 ** 20)
check(len(said) == 1 and "100 MB / 400 MB" in said[0], f"the download says how far it is, and stops with the job: {said}")

# ---- lines voiced again: the track the episode plays from is built again too
from dubduo import server, storage  # noqa: E402
from dubduo.project import Character, Project, Segment, Take, update  # noqa: E402

q = Project(id="remix", name="remix", source="x.mp4", stage="voiced", characters=[Character(id="c0", name="A", color="#888888")],
            segments=[Segment(id=f"s{i}", start=i, end=i + 1, speaker="c0", src="x", tgt="Hello there.",
                              takes=[Take(id=f"t{i}", file=f"takes/{i}.wav", text="Hello there.", duration=1.0, mode="timbre")], take_id=f"t{i}") for i in range(3)])
q.save()
(q.dir / "takes").mkdir(exist_ok=True)
old = time.time() - 1000
for i in range(3):
    (q.dir / f"takes/{i}.wav").write_bytes(b"x")
update("remix", lambda x: (setattr(x, "mixed_at", old), setattr(x, "edited_at", time.time())))
check(storage.newer_takes(q.dir), "an episode voiced again whose track is older is found at start-up")
calls = []
real_voice, real_mix = pipeline.stage_voice, pipeline.stage_mix
pipeline.stage_voice = lambda p, job, **kw: calls.append("voice")
pipeline.stage_mix = lambda p, job, **kw: (calls.append("mix"), update(p.id, lambda x: setattr(x, "mixed_at", time.time())))
try:
    kw = {"only": ["s0", "s1"]}
    plan, _ = server._plan(Project.load("remix"), "voice", kw)
    job = pipeline.submit("remix", "voice", lambda j: server.STAGES["voice"](Project.load("remix"), j, **kw), plan=plan)
    end = time.time() + 10
    while not job.finished and time.time() < end:
        time.sleep(0.05)
finally:
    pipeline.stage_voice, pipeline.stage_mix = real_voice, real_mix
check(calls == ["voice", "mix"] and plan[-1][0] == "mix", f"voicing lines again ends with a new track: {calls}, {[n for n, _ in plan]}, {job.error!r}")
check(not storage.newer_takes(q.dir), "after that the track is up to date")

# ---- what is out of date, and one run that updates all of it
from dubduo import refresh, settings, versions  # noqa: E402

V, M = versions.VERSION, "Qwen/Qwen3-TTS-12Hz-1.7B-Base"


def line(i, said="Hello there.", text="Hello there.", tts="", ver=V, tgt="Hello there.", **kw):
    return Segment(id=f"s{i}", start=i, end=i + 1, speaker="c0", src="x", tgt=tgt, tgt_ver=V, take_id=f"t{i}", direction={"emotion": "calm"},
                   takes=[Take(id=f"t{i}", file=f"takes/{i}.wav", text=text, said=said, duration=1.0, mode="timbre", ver=ver, tts=tts, wer=0.0)], **kw)


u = Project(id="upd", name="upd", source="gone.mp4", stage="voiced", characters=[Character(id="c0", name="A", color="#888888")], duration=60,
            checked={k: V for k in refresh.CHECKS},
            segments=[line(0), line(1, ver="0.1.0"), line(2, tts="other/model"), line(3, said="", text="In 2025.", tgt="In 2025."),
                      line(4, tgt="Changed."), line(5, ver="0.1.0", locked=True), line(6, tts=settings.load()["tts"]["model"]),
                      line(7, said="In twenty twenty-five.", text="In 2025.", tgt="In 2025.")])
u.segments[0].tgt_ver = "0.1.0"
u.save()
r = refresh.report(u)
check({x["key"]: x["ids"] for x in r["reasons"]} == {"text": ["s0"], "version": ["s1"], "model": ["s2"], "numbers": ["s3"], "changed": ["s4"]},
      f"each line under its reason; locked and current lines are left alone: {r['reasons']}")
check(r["old"] and r["voices"] == 5 and refresh.summary(u)["old"], "the home page marks the episode")
u.stage = "translated"
check(refresh.report(u) == {}, "an episode not finished yet is not called outdated")
did = []


def translated(p, job, only=None, **kw):
    did.append(("translate", sorted(only)))
    update(p.id, lambda x: [(setattr(s, "tgt", "New text."), setattr(s, "tgt_ver", V)) for s in x.segments if s.id in only])


def voiced(p, job, only=None, **kw):
    did.append(("voice", sorted(only)))

    def fn(x):
        for s in x.segments:
            if s.id in only:
                s.takes.append(Take(id=s.id + "n", file="n.wav", text=s.tgt, said="words", duration=1.0, mode="timbre", ver=V, wer=0.0))
                s.take_id = s.id + "n"
    update(p.id, fn)


real = {k: getattr(pipeline, k) for k in ("stage_translate", "stage_voice", "stage_qc", "stage_mix")}
pipeline.stage_translate, pipeline.stage_voice = translated, voiced
pipeline.stage_qc = lambda p, job: did.append(("qc",))
pipeline.stage_mix = lambda p, job, **kw: (did.append(("mix",)), update(p.id, lambda x: setattr(x, "mixed_at", time.time() + 1)))
try:
    job = pipeline.submit("upd", "update", lambda j: refresh.run(Project.load("upd"), j), plan=server._plan(Project.load("upd"), "update", {})[0])
    end = time.time() + 10
    while not job.finished and time.time() < end:
        time.sleep(0.05)
finally:
    for k, v in real.items():
        setattr(pipeline, k, v)
check(did == [("translate", ["s0"]), ("voice", ["s0", "s1", "s2", "s3", "s4"]), ("qc",), ("mix",)], f"one run does all of it, in order: {did} {job.error!r}")
check(refresh.report(Project.load("upd")) == {}, "and leaves nothing that asks for another run")
from dubduo import history  # noqa: E402

history.settle("upd")
check(history.undo("upd")[0].seg("s0").tgt == "Hello there.", "the translations before the update can be brought back")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
