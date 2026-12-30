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

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
