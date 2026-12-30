"""The models leave .cache once, all of them or none, and are found wherever they are."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
fails = []


def check(ok, what):
    print("ok  " if ok else "FAIL", what)
    if not ok:
        fails.append(what)


def start(home, app=True, hold=None, **env):
    """The folder a new process of DubDuo takes its models from."""
    e = {k: v for k, v in os.environ.items() if k not in ("HF_HOME", "TORCH_HOME", "AUDIOSEAL_CACHE_DIR", "DUBDUO_CACHE", "DUBDUO_MODELS", "DUBDUO_APP")}
    e.update(DUBDUO_HOME=str(home), PYTHONIOENCODING="utf-8", **({"DUBDUO_APP": "1"} if app else {}), **env)
    lock = f"import os; real = os.rename\ndef no(a, b):\n    if str(a).endswith({hold!r}): raise PermissionError(13, 'in use')\n    real(a, b)\nos.rename = no\n" if hold else ""
    code = lock + "from dubduo import paths, storage, dialogue, voiceprint; import os; print(paths.MODELS); print(os.environ['HF_HOME']); print(len(storage.models())); print(dialogue.FILE.exists())"
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=e, capture_output=True, text=True, encoding="utf-8", check=True).stdout.splitlines()[-4:]


def old(home):
    for f in ("hf/hub/models--a--b/blobs/x", "separator_models/m.ckpt", "bandit/checkpoint-multi.ckpt", "audioseal/x/y", "preview/p.mp4"):
        (home / ".cache" / f).parent.mkdir(parents=True, exist_ok=True)
        (home / ".cache" / f).write_bytes(b"model")
    return home


(ROOT / ".cache").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as d:
    d = Path(d)
    h = old(d / "one")
    check(start(h, app=False) == [str(h / ".cache"), str(h / ".cache" / "hf"), "1", "True"], "the command line uses them where they are")
    check(start(h, hold="bandit") == [str(h / ".cache"), str(h / ".cache" / "hf"), "1", "True"] and not (h / "models").exists(), "one is in use: all stay, none is lost")
    check(start(h) == [str(h / "models"), str(h / "models" / "hf"), "1", "True"], "the program moves them")
    check(sorted(x.name for x in (h / ".cache").iterdir()) == ["preview"] and sorted(x.name for x in (h / "models").iterdir()) == ["audioseal", "bandit", "hf", "separator_models"], "only the models")
    check(start(h) == start(h, app=False) == [str(h / "models"), str(h / "models" / "hf"), "1", "True"], "and finds them there from then on")
    check(start(d / "new")[:1] == [str(d / "new" / "models")], "a new installation")
    s = old(d / "shared")
    check(start(d / "two", DUBDUO_CACHE=str(s / ".cache"))[0] == str(s / ".cache") and start(d / "two", DUBDUO_MODELS=str(s))[0] == str(s), "a folder shared by several installations stays as it is")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
