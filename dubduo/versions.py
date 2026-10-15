"""Which DubDuo made what.

Every stage run, translation and voice take is stamped with the version that produced it, so an old
project can be told apart from what the current version would do ("this line was voiced by 0.1.0,
before emotion matching existed"). Projects from before stamping existed count as 0.1.0.

VERSION is bumped for every batch of user-visible changes and described in CHANGES. BUILD is the git
commit (source checkout) or the commit the exe was synced from (written by scripts/sync_exe.py).
"""
import subprocess
from functools import lru_cache
from pathlib import Path

from . import __version__

VERSION = __version__
LEGACY = "0.1.0"

# newest first; shown to the user when a project was made with an older version
CHANGES = [
    ("0.2.0", [
        "作品（多集）：同一部作品的各集共享角色声音库、术语表和设定，声音参考可以跨集挑选",
        "读剧本：AI 通读整集台词，给角色认名字，标出每句的情绪、语气和对谁说",
        "情绪检查：测量每句配音和原句的语气差距，原句激动、配音平淡的标「情绪不够」；多次生成时留语气最接近原句的",
        "翻译时带上每句的情绪和语气提示",
        "新建项目默认整集，用可视化的片段选择器节选，可以跳过不想配的段落",
        "版本记录：每句配音、每次翻译都记下是哪个版本做的",
    ]),
    ("0.1.0", ["第一版：分离、识别、区分角色、翻译、配音、精修编辑器、导出"]),
]


@lru_cache(maxsize=1)
def build():
    here = Path(__file__).resolve().parent
    f = here / "_build.txt"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()[:12]
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=here.parent, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def stamp():
    """'0.2.0' or '0.2.0+abc1234' — what gets stored on takes and runs."""
    b = build()
    return f"{VERSION}+{b}" if b else VERSION


def base(v):
    """'0.2.0+abc1234' → '0.2.0'; '' (made before stamping) → LEGACY."""
    return (v or LEGACY).split("+")[0]


def key(v):
    return tuple(int(x) if x.isdigit() else 0 for x in base(v).split("."))


def older(v):
    return key(v) < key(VERSION)


def changes_since(v):
    """What changed after version v: [(version, [notes])]."""
    return [(ver, notes) for ver, notes in CHANGES if key(ver) > key(v)]


def info():
    return {"version": VERSION, "build": build(), "stamp": stamp(), "changes": [{"version": v, "notes": n} for v, n in CHANGES]}
