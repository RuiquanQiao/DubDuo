"""Videos from a link: the download is a working file, deleted after export and fetched again when needed.
No network: fetch() is replaced by a stand-in that writes a file. Run: python tests/test_download.py"""
import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

_cache = Path(__file__).resolve().parent.parent / ".cache"
_cache.mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-download-", dir=_cache))  # a throw-away DubDuo home, never the real one
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ["DUBDUO_HOME"] = str(home)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dubduo import download, exports, paths, settings  # noqa: E402
from dubduo import series as series_mod  # noqa: E402
from dubduo.project import Project, update  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


fetched = []


def fake_fetch(url, folder, tag="", say=lambda m, p=None: None, stop=lambda: False, stem=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{stem or 'Episode 1 [abc]'}.mkv"
    f.write_bytes(b"x" * 1000)
    (folder / f"{stem or 'Episode 1 [abc]'}.ja.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nこんにちは\n", encoding="utf-8")
    fetched.append(url)
    return f


real_fetch = download.fetch
download.fetch = fake_fetch
sid = series_mod.create("咒术回战").id
DOWNLOADS = paths.data() / "咒术回战" / "下载"

check(not download.owns(home / "elsewhere.mkv"), "a video the user picked is not ours to delete")
try:
    download.start("ftp://x")
    check(False, "a link that is not http(s) is refused")
except ValueError:
    check(True, "a link that is not http(s) is refused")

# a download, made into an episode
video = fake_fetch("https://example.com/v", DOWNLOADS / "d1")
check(download.owns(video), "a download is ours")
p = Project(id="ep1", name="Episode 1", source=str(video), source_url="https://example.com/v", series_id=sid)
p.save()


def exported(pid, current=True):
    def fn(fresh):
        out = exports.folder(fresh) / f"{pid}.mkv"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"v")
        exports.record(fresh, "mkv", out, exports.signature(fresh) if current else "old", time.time())
    update(pid, fn)


# not exported yet: kept
check(download.release(Project.load("ep1")) == 0 and video.exists(), "no export yet: the download stays")
exported("ep1")
settings.save({"download_cleanup": False})
check(download.release(Project.load("ep1")) == 0 and video.exists(), "the setting keeps downloads")
settings.save({"download_cleanup": True})

# a second episode cut from the same download, not exported: the video must stay for it
q = Project(id="ep2", name="Episode 1 part 2", source=str(video), source_url="https://example.com/v", series_id=sid)
q.save()
check(download.release(Project.load("ep1")) == 0 and video.exists(), "another episode of the same download still needs it")
exported("ep2")
check(download.release(Project.load("ep1"), busy=lambda pid: pid == "ep2") == 0, "another episode being processed keeps it")
freed = download.release(Project.load("ep1"))
check(freed == 1000 and not video.exists(), f"exported: the video is deleted ({freed} bytes)")
check((video.parent / "Episode 1 [abc].ja.srt").exists(), "its subtitle file stays")

# needed again: fetched from the link, to the same path
got = download.ensure(Project.load("ep1"))
check(got == video and video.exists() and fetched[-1] == "https://example.com/v", "needed again: downloaded to the same path")

# an episode from a local file never has a link to fall back on
local = home / "local.mkv"
r = Project(id="ep3", name="local", source=str(local))
try:
    download.ensure(r)
    check(False, "a missing local video is an error")
except RuntimeError as e:
    check("找不到原视频" in str(e), "a missing local video is an error")
check(download.release(r) == 0, "a local video is never deleted")

# deleting episodes: the download goes with the last one that uses it
download.forget(Project.load("ep1"))
check(video.parent.exists(), "deleting one episode keeps a download another uses")
shutil.rmtree(Project.load("ep1").dir)
download.forget(Project.load("ep2"))
shutil.rmtree(Project.load("ep2").dir)
check(not video.parent.exists(), "deleting the last episode removes the download")

# a download nobody used (window closed before 添加): removed after a day
lone = fake_fetch("https://example.com/w", DOWNLOADS / "d2").parent
check(download.tidy() == 0 and lone.exists(), "an unused download is kept for a day")
old = time.time() - 2 * 86400
os.utime(lone, (old, old))
check(download.tidy() > 0 and not lone.exists(), "an unused download older than a day is removed")

# Bilibili with no sign-in on this computer: yt-dlp fails, the 720p of its phone page is fetched instead
def no_signin(*a, **k):
    raise RuntimeError("ERROR: [BiliBili] 1uanE6dErS: Unable to extract initial state")


def phone(url, folder, stem, say, stop):
    f = Path(folder) / "phone.mkv"
    f.write_bytes(b"p")
    phoned.append(url)
    return f


phoned = []
saved = download._run, download._bilibili_720, download._browser_cookies
download._run, download._bilibili_720, download._browser_cookies = no_signin, phone, lambda: []
for u in ("https://www.bilibili.com/video/BV1uanE6dErS", "https://b23.tv/abc123", "https://m.bilibili.com/video/BV1uanE6dErS?p=2"):
    got = real_fetch(u, home / "bili")
    check(got.name == "phone.mkv" and phoned[-1] == u, f"Bilibili without a sign-in falls back to 720p: {u}")
try:
    real_fetch("https://example.com/v", home / "other")
    check(False, "another site's failure is not hidden by the Bilibili fallback")
except RuntimeError:
    check(len(phoned) == 3, "another site's failure is not hidden by the Bilibili fallback")
check(not download._BILI.search("https://notbilibili.com/video/BV1uanE6dErS"), "a look-alike domain is not Bilibili")
download._run, download._bilibili_720, download._browser_cookies = saved

# failures read as the window shows them
check("登录" in download.explain(Exception("ERROR: [vimeo] 1: The web client only works when logged-in. Use --cookies")), "sign-in needed is explained")
check("地区" in download.explain(Exception("This video may be deleted or geo-restricted")), "region lock is explained")
check("网址" in download.explain(Exception("ERROR: Unsupported URL: https://x")), "a page without video is explained")

print("\n" + ("all passed" if not fails else f"{len(fails)} failed"))
sys.exit(1 if fails else 0)
