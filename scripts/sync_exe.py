"""Bring dist/DubDuo up to date after a commit.

Full PyInstaller builds take minutes (torch is huge). Most commits only touch our own code
(dubduo/, web/), so this script first tries a fast path:
  - web/   → copied straight into dist/DubDuo/_internal/web
  - dubduo/*.py → compiled and replaced inside the PYZ is not possible, so the package is also
    shipped as plain files in dist/DubDuo/_internal/dubduo (the spec excludes it from the PYZ),
    and we copy the .py files there.
Anything else (requirements, spec, launcher) triggers a full rebuild.

Usage: python scripts/sync_exe.py [--full]
"""
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist" / "DubDuo"
INTERNAL = DIST / "_internal"
STAMP = DIST / ".built_from"
LOG = ROOT / ".cache" / "build_exe.log"
FULL_TRIGGERS = ("DubDuo.spec", "launcher.py", "requirements.txt", "scripts/build_exe.bat")


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def full_build():
    t = time.time()
    r = subprocess.run([str(ROOT / "scripts" / "build_exe.bat")], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    LOG.write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode != 0 or not (DIST / "DubDuo.exe").exists():
        print(f"[DubDuo] exe build FAILED, see {LOG}")
        sys.exit(1)
    print(f"[DubDuo] full exe build done in {time.time() - t:.0f}s")


def fast_sync():
    for sub in ("web", "dubduo"):
        dst = INTERNAL / sub
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(ROOT / sub, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    print("[DubDuo] exe updated (fast sync of dubduo/ and web/)")


def main():
    head = git("rev-parse", "HEAD")
    prev = STAMP.read_text().strip() if STAMP.exists() else ""
    need_full = "--full" in sys.argv or not (DIST / "DubDuo.exe").exists() or not prev
    if not need_full:
        changed = git("diff", "--name-only", prev, head).splitlines()
        need_full = any(c.startswith(FULL_TRIGGERS) for c in changed)
    if need_full:
        full_build()
    else:
        fast_sync()
    STAMP.write_text(head)
    # the exe has no .git: tell dubduo/versions.py which commit it is running
    (INTERNAL / "dubduo" / "_build.txt").write_text(git("rev-parse", "--short", "HEAD"), encoding="utf-8")


if __name__ == "__main__":
    main()
