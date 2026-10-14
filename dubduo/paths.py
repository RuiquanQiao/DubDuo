"""Where DubDuo keeps things. Everything lives under the repo (or DUBDUO_HOME), never in the user profile."""
import os
from pathlib import Path

ROOT = Path(os.environ.get("DUBDUO_HOME", Path(__file__).resolve().parent.parent))
CACHE = ROOT / ".cache"
WORKSPACE = ROOT / "workspace"
PROJECTS = WORKSPACE / "projects"
LIBRARY = WORKSPACE / "library"  # 跨项目的角色声音库
SETTINGS_FILE = WORKSPACE / "settings.json"
WEB = ROOT / "web"

# Model downloads go into the repo's .cache instead of ~/.cache.
os.environ.setdefault("HF_HOME", str(CACHE / "hf"))
os.environ.setdefault("TORCH_HOME", str(CACHE / "torch"))
os.environ.setdefault("AUDIOSEAL_CACHE_DIR", str(CACHE))  # audioseal appends /audioseal
# torch.compile needs a C++ toolchain (cl.exe) on Windows; most users don't have one.
os.environ.setdefault("TORCHDYNAMO_DISABLE", "1")

for p in (CACHE, PROJECTS, LIBRARY):
    p.mkdir(parents=True, exist_ok=True)
