"""Where DubDuo keeps things. Everything lives under the repo (or DUBDUO_HOME), never in the user profile."""
import os
from pathlib import Path

import sys

# Code/resources: the PyInstaller bundle dir when frozen, the repo otherwise.
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
# User data (projects, settings): DUBDUO_HOME, set by the app to the exe folder or the repo.
ROOT = Path(os.environ.get("DUBDUO_HOME", Path(__file__).resolve().parent.parent))
WORKSPACE = ROOT / "workspace"
PROJECTS = WORKSPACE / "projects"
LIBRARY = WORKSPACE / "library"  # 角色声音库（各集共用，按项目区分）
DOWNLOADS = WORKSPACE / "downloads"  # videos added from a link (download.py): working files
SETTINGS_FILE = WORKSPACE / "settings.json"
WEB = BUNDLE / "web"

# Models (10+ GB). Default next to the data so a rebuilt exe never re-downloads; override with
# DUBDUO_CACHE (e.g. ~/.cache/dubduo) to share one copy between several installs.
CACHE = Path(os.environ.get("DUBDUO_CACHE", ROOT / ".cache"))
os.environ.setdefault("HF_HOME", str(CACHE / "hf"))
os.environ.setdefault("TORCH_HOME", str(CACHE / "torch"))
os.environ.setdefault("AUDIOSEAL_CACHE_DIR", str(CACHE))  # audioseal appends /audioseal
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

for p in (CACHE, PROJECTS, LIBRARY):
    p.mkdir(parents=True, exist_ok=True)
