"""Where DubDuo keeps things.

Two places:
- the program's own (ROOT, the exe folder or the repo, or DUBDUO_HOME): settings, logs, the
  downloaded models (MODELS) and caches (CACHE). Machine things, not the user's work.
- the data folder (data(), 设置 › 数据文件夹, by default 视频/DubDuo for the desktop app): the user's
  work, one subfolder per project (series.py) holding its episodes' working files, 导出/ (exported
  videos), 下载/ (videos downloaded from a link) and 声音库/ (its voice library, voicelib.py).
  Intermediate files inside it are still tidied away (storage.py, download.py).
"""
import os
import sys
from pathlib import Path

# Code/resources: the PyInstaller bundle dir when frozen, the repo otherwise.
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
# Program data (settings, logs, models): DUBDUO_HOME, set by the app to the exe folder or the repo.
ROOT = Path(os.environ.get("DUBDUO_HOME", Path(__file__).resolve().parent.parent))
WORKSPACE = ROOT / "workspace"
SETTINGS_FILE = WORKSPACE / "settings.json"
WEB = BUNDLE / "web"
# where the user's work was kept before the data folder (layout.migrate moves it once)
LEGACY_PROJECTS = WORKSPACE / "projects"
LEGACY_SERIES = WORKSPACE / "series"
LEGACY_LIBRARY = WORKSPACE / "library"
LEGACY_DOWNLOADS = WORKSPACE / "downloads"

LIBRARY_NAME, EXPORTS_NAME, DOWNLOADS_NAME = "声音库", "导出", "下载"

_data = None


def known_folder(guid, fallback):
    """A Windows user folder (Videos, Downloads …) wherever the user moved it."""
    if sys.platform == "win32":
        try:
            import ctypes
            import uuid

            class GUID(ctypes.Structure):
                _fields_ = [("b", ctypes.c_byte * 16)]
            g = GUID()
            ctypes.memmove(g.b, uuid.UUID(guid).bytes_le, 16)
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                return Path(path)
        except Exception:
            pass
    return Path.home() / fallback


def default_data():
    """视频/DubDuo for the desktop app; next to the program for the command line, servers and tests."""
    if os.environ.get("DUBDUO_APP"):
        return known_folder("{18989B1D-99B5-455B-841C-AB7C74E4DDFC}", "Videos") / "DubDuo"  # FOLDERID_Videos
    return WORKSPACE / "data"


def data():
    """The data folder: DUBDUO_DATA, else the one chosen in the settings, else default_data()."""
    global _data
    if _data is None:
        chosen = ""
        try:
            import json
            chosen = json.loads(SETTINGS_FILE.read_text(encoding="utf-8")).get("data_dir", "") if SETTINGS_FILE.exists() else ""
        except (OSError, ValueError):
            pass
        _data = Path(os.environ.get("DUBDUO_DATA") or chosen or default_data())
    return _data


def set_data(folder):
    global _data
    _data = Path(folder)


# What can be deleted at any time and is made again (previews, what the graphics card can do).
CACHE = Path(os.environ.get("DUBDUO_CACHE", ROOT / ".cache"))
MODEL_FOLDERS = ("hf", "torch", "separator_models", "bandit", "audioseal")


def _models():
    """The downloaded models (10+ GB), beside the program so that a rebuilt exe never downloads them again, and not in the
    cache: whoever empties that must not lose them. DUBDUO_MODELS (or DUBDUO_CACHE) shares one copy between several installs.

    Up to 0.2.0 they were in .cache. The program moves them once, when it starts (same disk: at once). Where that is not
    possible, because another copy of it has them open, or for the command line, they are used where they are."""
    if os.environ.get("DUBDUO_MODELS") or os.environ.get("DUBDUO_CACHE"):
        return Path(os.environ.get("DUBDUO_MODELS") or os.environ["DUBDUO_CACHE"])
    new, old = ROOT / "models", [CACHE / n for n in MODEL_FOLDERS if (CACHE / n).is_dir()]
    if not old:
        return new
    if not os.environ.get("DUBDUO_APP"):
        return new if new.is_dir() else CACHE
    moved = []
    try:
        new.mkdir(parents=True, exist_ok=True)
        for d in old:
            if not (new / d.name).exists():
                os.rename(d, new / d.name)
                moved.append(d)
        return new
    except OSError as e:
        print("models stay in .cache for now:", repr(e))
        for d in moved:  # all in one place, or none of them is found
            os.rename(new / d.name, d)
        try:
            new.rmdir()
        except OSError:
            return new   # it holds others already
        return CACHE


MODELS = _models()
os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
os.environ.setdefault("TORCH_HOME", str(MODELS / "torch"))
os.environ.setdefault("AUDIOSEAL_CACHE_DIR", str(MODELS))  # audioseal appends /audioseal
# model download mirror (设置 → 模型下载源), e.g. https://hf-mirror.com for users in mainland China.
# Must be set before huggingface_hub is imported, so it is read straight from the settings file.
try:
    import json as _json
    _mirror = _json.loads(SETTINGS_FILE.read_text(encoding="utf-8")).get("hf_endpoint", "") if SETTINGS_FILE.exists() else ""
    if _mirror:
        os.environ["HF_ENDPOINT"] = _mirror
except (OSError, ValueError):
    pass
# torch.compile needs a C++ toolchain (cl.exe) on Windows; most users don't have one.
os.environ.setdefault("TORCHDYNAMO_DISABLE", "1")

CACHE.mkdir(parents=True, exist_ok=True)
WORKSPACE.mkdir(parents=True, exist_ok=True)


def replace(tmp, dst, wait=3.0):
    """os.replace that waits for a reader. Windows refuses to replace a file while anything has it open (another request
    reading it, a virus scanner): an edit made at that moment was answered with an error and lost (2026-12-30)."""
    import time
    end = time.monotonic() + wait
    while True:
        try:
            return os.replace(tmp, dst)
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.02)
