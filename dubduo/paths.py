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
LIBRARY = WORKSPACE / "library"  # 跨项目的角色声音库
SETTINGS_FILE = WORKSPACE / "settings.json"
WEB = BUNDLE / "web"

# Models (10+ GB). Default next to the data so a rebuilt exe never re-downloads; override with
# DUBDUO_CACHE (e.g. ~/.cache/dubduo) to share one copy between several installs.
CACHE = Path(os.environ.get("DUBDUO_CACHE", ROOT / ".cache"))
os.environ.setdefault("HF_HOME", str(CACHE / "hf"))
os.environ.setdefault("TORCH_HOME", str(CACHE / "torch"))
os.environ.setdefault("AUDIOSEAL_CACHE_DIR", str(CACHE))  # audioseal appends /audioseal
# torch.compile needs a C++ toolchain (cl.exe) on Windows; most users don't have one.
os.environ.setdefault("TORCHDYNAMO_DISABLE", "1")

for p in (CACHE, PROJECTS, LIBRARY):
    p.mkdir(parents=True, exist_ok=True)
