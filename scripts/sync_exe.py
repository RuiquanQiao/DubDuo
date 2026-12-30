"""Bring dist/DubDuo up to date after a commit.

Full PyInstaller builds take minutes (torch is huge). Most commits only touch our own code
(dubduo/, web/), so this script first tries a fast path:
  - web/   → copied straight into dist/DubDuo/_internal/web
  - dubduo/*.py → compiled and replaced inside the PYZ is not possible, so the package is also
    shipped as plain files in dist/DubDuo/_internal/dubduo (the spec excludes it from the PYZ),
    and we copy the .py files there.
Anything else (requirements, spec, launcher) triggers a full rebuild. It is built beside the program (dist/new/DubDuo) and
put in its place when DubDuo is closed: replacing the files of a running program would break it (it loads parts of itself
as it goes). A small process waits for that; the next commit does it too.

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
NEW = ROOT / "dist" / "new" / "DubDuo"   # a finished full build that waits for the program to be closed
READY = NEW / ".built_from"               # written last: the build is complete
LOG = ROOT / ".cache" / "build_exe.log"
FULL_TRIGGERS = ("DubDuo.spec", "launcher.py", "requirements.txt", "scripts/build_exe.bat")


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def full_build(head):
    t = time.time()
    r = subprocess.run([str(ROOT / "scripts" / "build_exe.bat"), str(NEW.parent)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    LOG.write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode != 0 or not (NEW / "DubDuo.exe").exists():
        print(f"[DubDuo] exe build FAILED, see {LOG}")
        sys.exit(1)
    (NEW / "_internal" / "dubduo" / "_build.txt").write_text(git("rev-parse", "--short", "HEAD"), encoding="utf-8")
    READY.write_text(head)
    print(f"[DubDuo] full exe build done in {time.time() - t:.0f}s")


def running():
    """The installed DubDuo.exe is open."""
    exe = DIST / "DubDuo.exe"
    if not exe.exists():
        return False
    try:  # Windows refuses to open a running program for writing; nothing is written
        with open(exe, "r+b"):
            return False
    except PermissionError:
        return True


def install():
    """Put the finished build in the place of the program. False: the program is open (or a file of it still in use)."""
    if not READY.exists():
        return True
    if running():
        return False
    old = DIST.with_name("old")
    shutil.rmtree(old, ignore_errors=True)
    if DIST.exists():
        try:
            DIST.rename(old)  # all or nothing
        except OSError:
            return False
    NEW.rename(DIST)
    shutil.rmtree(NEW.parent, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    print("[DubDuo] the new build is in place")
    return True


def wait_and_install():
    while not install():
        time.sleep(5)


def mirror(src, dst):
    """Make dst the same as src, also while DubDuo is running: its DLL is then locked, and deleting the folder first
    would stop halfway and leave a broken program. A file in use can still be renamed; it goes at the next update."""
    skip = ("__pycache__",)
    want = {f.relative_to(src) for f in src.rglob("*") if f.is_file() and not set(f.parts) & set(skip)}
    for f in [f for f in dst.rglob("*") if f.is_file()] if dst.exists() else []:
        if f.relative_to(dst) not in want:
            try:
                f.unlink()
            except PermissionError:  # still in use
                pass
    for rel in want:
        a, b = src / rel, dst / rel
        if b.exists() and a.read_bytes() == b.read_bytes():
            continue
        b.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(a, b)
        except PermissionError:
            b.rename(b.with_name(f"{b.name}.{time.time_ns()}.old"))
            shutil.copy2(a, b)


def fast_sync(internal=INTERNAL):
    for sub in ("web", "dubduo"):
        mirror(ROOT / sub, internal / sub)
    print("[DubDuo] exe updated (fast sync of dubduo/ and web/)")


def held():
    """Not now: a command of the developer's own says so (git config dubduo.hold-sync "<command>"; exit code other than 0),
    for example while a full-screen program must not be disturbed. The next run catches up."""
    cmd = git("config", "--get", "dubduo.hold-sync")
    return bool(cmd) and subprocess.run(cmd, shell=True, capture_output=True).returncode != 0


def main():
    if "--wait" in sys.argv:
        return wait_and_install()
    if held():
        print("[DubDuo] exe NOT updated: held back by dubduo.hold-sync; the next commit or `python scripts/sync_exe.py` does it")
        return
    install()  # a build left waiting by an earlier commit
    head = git("rev-parse", "HEAD")
    at = READY if READY.exists() else STAMP
    prev = at.read_text().strip() if at.exists() else ""
    need_full = "--full" in sys.argv or not prev or not (at.parent / "DubDuo.exe").exists()
    if not need_full:
        changed = git("diff", "--name-only", prev, head).splitlines()
        need_full = any(c.startswith(FULL_TRIGGERS) for c in changed)
    if need_full:
        full_build(head)
    else:
        fast_sync(at.parent / "_internal")
        # the exe has no .git: tell dubduo/versions.py which commit it is running
        (at.parent / "_internal" / "dubduo" / "_build.txt").write_text(git("rev-parse", "--short", "HEAD"), encoding="utf-8")
        at.write_text(head)
    if not install():
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--wait"], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=0x08000000 | 0x00000200 if sys.platform == "win32" else 0)  # no window, its own group
        print("[DubDuo] DubDuo is open: the new build takes its place as soon as it is closed")


if __name__ == "__main__":
    main()
