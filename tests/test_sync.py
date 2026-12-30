"""Updating the program after a commit (scripts/sync_exe.py): a full build never touches a program that is open, and takes
its place once it is closed (2026-12-30: PyInstaller emptied the folder of the running program first). Run: python tests/test_sync.py"""
import atexit
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if sys.platform != "win32":
    print("skipped: Windows only")
    sys.exit(0)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import sync_exe as s  # noqa: E402

(ROOT / ".cache").mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-sync-", dir=ROOT / ".cache"))
atexit.register(shutil.rmtree, home, ignore_errors=True)
s.DIST, s.NEW = home / "DubDuo", home / "new" / "DubDuo"
s.READY, s.STAMP = s.NEW / ".built_from", s.DIST / ".built_from"
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def make(folder, text, done=True):
    (folder / "_internal").mkdir(parents=True)
    shutil.copy(Path(sys.base_prefix) / "python.exe", folder / "DubDuo.exe")  # any program that can be started
    for f in Path(sys.base_prefix).glob("python3*.dll"):
        shutil.copy(f, folder)
    (folder / "_internal" / "x.txt").write_text(text)
    if done:
        (folder / ".built_from").write_text(text)


now = lambda: (s.DIST / "_internal" / "x.txt").read_text()
make(s.DIST, "old")
check(s.install() and now() == "old", "nothing waiting: nothing happens")
make(s.NEW, "half", done=False)
check(s.install() and now() == "old", "an unfinished build is not used")
(s.NEW / ".built_from").write_text("new")

p = subprocess.Popen([str(s.DIST / "DubDuo.exe"), "-S", "-c", "import time; time.sleep(60)"], creationflags=0x08000000,
                     env={"PYTHONHOME": sys.base_prefix, "SYSTEMROOT": r"C:\Windows"})
try:
    time.sleep(0.5)
    check(p.poll() is None and s.running(), "an open program is noticed")
    check(not s.install() and now() == "old" and s.READY.exists(), "while it is open its files stay as they are and the build waits")
finally:
    p.kill()
    p.wait()
end = time.time() + 15
while not s.install() and time.time() < end:  # as wait_and_install does: Windows holds the files of a closed program a moment longer
    time.sleep(0.2)
check( now() == "half" and not s.NEW.parent.exists() and not (home / "old").exists(), f"closed: the new build is in its place, nothing is left over ({now()}, {[str(f.relative_to(home)) for f in home.rglob("*")][:9]})")
real, s.git = s.git, lambda *a: f'"{sys.executable}" -c "raise SystemExit({code})"' if "dubduo.hold-sync" in a else real(*a)
for code, want in ((1, True), (0, False)):
    check(s.held() is want, f"the developer's own check answers {code}: the update {'waits' if want else 'goes on'}")
s.git = lambda *a: ""
check(not s.held(), "without such a check the update goes on")
# an update that is held back is done on its own once it may be (before, it was left for the next commit)
s.WAITING = home / "waiting"
answers, done = iter([True, False, True, False, False]), []
s.held = lambda: next(answers)
check(s.catch_up(lambda: done.append(next(answers, "end")), every=0) and done == ["end"], "held back: it waits, is sure that it is over, then updates once")
lock = s.only_one()
check(lock is not None and not s.catch_up(lambda: done.append("twice"), every=0) and len(done) == 1, "only one process waits, however many commits")
s.os.close(lock)
started = []
s.held, s.later, s.sync, sys.argv = lambda: True, started.append, lambda: done.append("now"), ["sync_exe.py"]
s.main()
check(started == ["--catch-up"] and len(done) == 1, "a commit made meanwhile updates nothing and leaves a process waiting")
print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
