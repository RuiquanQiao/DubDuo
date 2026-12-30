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
# a full build that is held back is done on its own afterwards; copying files is never held back
s.WAITING = home / "waiting"
done, started, code = [], [], 0
s.ask = lambda key: code
check(s.catch_up(lambda: done.append("built")) and done == ["built"], "held back: built as soon as the waiting command returns")
code = 1
check(not s.catch_up(lambda: done.append("no")) and len(done) == 1, "the waiting command failed: nothing is built in the middle of it")
lock = s.only_one()
code = 0
check(lock is not None and not s.catch_up(lambda: done.append("twice")) and len(done) == 1, "only one process waits, however many commits")
s.os.close(lock)
changed = "web/app.js"
s.git = lambda *a: changed if a[0] == "diff" else "abc"
s.INTERNAL, s.held, s.later, s.full_build = s.DIST / "_internal", lambda: True, started.append, lambda head: done.append("full")
s.fast_sync = lambda internal: ((internal / "dubduo").mkdir(exist_ok=True), done.append("copied"))
sys.argv = ["sync_exe.py"]
s.main()
check(done[1:] == ["copied"] and not started, "changed files are copied at once, held back or not")
changed = "requirements.txt"
s.main()
check(done[1:] == ["copied"] and started == ["--catch-up"], "a full build waits for its turn")
print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
