"""Videos from a link (yt-dlp: YouTube, Bilibili, Niconico and well over a thousand other sites, plus any
page that plays an ordinary HTML5 / HLS video).

A downloaded video is a working file, not the user's own copy:
- It lives in <project>/下载/<id>/ in the data folder (layout.py) with the subtitles the site offers (Japanese, English, Chinese,
  as .srt next to it, where the new-episode window finds them like any sidecar file).
- The episode records the link (Project.source_url). After an export the download is deleted (设置 ›
  下载 can keep it instead): the exported MKV already holds the original picture and Japanese track,
  untouched. When a step needs the video again (another export after edits), ensure() downloads it
  once more to the same place.
- A download no episode uses (the window was closed before 添加) is removed after a day (tidy()).

Downloads run on their own threads, beside the GPU job queue: a 1 GB download must not hold up voicing.
"""
import re
import shutil
import threading
import time
from pathlib import Path

from . import settings
from . import layout, paths
from .project import list_projects, new_id

# at most 1080p, by the shorter side (a portrait 1080x1920 video is 1080p too): the export copies the picture
# as it is, and a 4K source only makes every step slower. H.264 first: every player and editor reads it.
FORMAT = "bv*+ba/b"
FORMAT_SORT = ["res:1080", "vcodec:h264", "acodec:aac"]
SUB_LANGS = ["ja", "ja-.*", "jpn", "en", "en-.*", "eng", "zh.*", "chi", "-live_chat", "-danmaku"]
ORPHAN_AGE = 24 * 3600
# browsers whose sign-ins a download uses, as yt-dlp names them, read on their own: the user only gives a
# link. Firefox last, so its cookies win where two browsers are signed in to one site. Chrome and Edge
# since 2024 (version 127 / 130) lock their sign-ins to themselves (app-bound encryption) and are skipped.
BROWSERS = ["chrome", "edge", "brave", "opera", "vivaldi", "chromium", "firefox"]
# YouTube may flag an account whose cookies a downloader uses: its sign-in is sent only when the video
# cannot be had without it (members-only, age check)
GUARDED = ("youtube.com", "google.com", "youtu.be")

_tasks = {}
_unreadable = set()  # browsers that failed once (not installed, or locked): not tried again this run


class Cancelled(Exception):
    pass


class Task:
    def __init__(self, url):
        self.id = new_id("d")
        self.url = url
        self.status, self.progress, self.message, self.error = "running", 0.0, "正在读取链接…", ""
        self.title, self.path, self.cancel = "", "", False
        self.started = time.time()

    def to_json(self):
        return {k: getattr(self, k) for k in ("id", "url", "status", "progress", "message", "error", "title", "path")}


def start(url, sid=""):
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("请输入以 http:// 或 https:// 开头的视频链接。")
    t = Task(url)
    _tasks[t.id] = t
    for old in [x for x in _tasks.values() if x.status != "running" and time.time() - x.started > 6 * 3600]:
        _tasks.pop(old.id, None)

    def run():
        try:
            t.path = str(fetch(url, layout.series_dir(sid) / paths.DOWNLOADS_NAME / new_id(), t.id, say=lambda m, p=None: _say(t, m, p), stop=lambda: t.cancel))
            t.status, t.progress, t.message = "done", 1.0, "已下载"
        except Cancelled:
            t.status, t.message = "cancelled", "已取消"
        except Exception as e:  # noqa: BLE001  (shown in the window)
            t.status, t.error = "error", explain(e)
            t.message = t.error
    threading.Thread(target=run, daemon=True, name=f"dubduo-download-{t.id}").start()
    return t


def _say(t, msg, progress):
    t.message = msg
    if progress is not None:
        t.progress = progress


def get(tid):
    return _tasks.get(tid)


def cancel(tid):
    """Stop a download; what it wrote so far is removed."""
    t = _tasks.get(tid)
    if t and t.status == "running":
        t.cancel = True
    return t


def fetch(url, folder, tag="", say=lambda m, p=None: None, stop=lambda: False, stem=None):
    """Download the video at `url` (and its subtitles) into `folder`. Returns the video's path (.mkv).
    stem: the file name without extension (a download made again goes back to the same path)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    state = {"title": "", "file": 0}

    def hook(d):
        if stop():
            raise Cancelled()
        if d["status"] == "downloading":
            done, total = d.get("downloaded_bytes") or 0, d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            frac = done / total if total else 0.0
            # a separate picture and sound file are downloaded one after the other: the picture is most of it
            share = (0.0, 0.85) if state["file"] == 0 else (0.85, 0.13)
            parts = [f"{done / 2 ** 20:.0f} / {total / 2 ** 20:.0f} MB" if total else f"{done / 2 ** 20:.0f} MB"]
            if d.get("speed"):
                parts.append(f"{d['speed'] / 2 ** 20:.1f} MB/s")
            if d.get("eta"):
                parts.append(f"剩余约 {_span(d['eta'])}")
            say(f"正在下载{('「' + state['title'] + '」') if state['title'] else ''}：{'，'.join(parts)}",
                min(0.98, share[0] + share[1] * frac))
        elif d["status"] == "finished":
            state["file"] += 1

    def post(d):
        if d["status"] == "started" and d.get("postprocessor") in ("Merger", "FFmpegVideoRemuxer"):
            say("正在合并画面与声音…", 0.98)

    opts = {
        "format": FORMAT,
        "format_sort": FORMAT_SORT,
        # Bilibili's video servers refuse one long request for a whole picture stream (HTTP 567) and
        # serve it in 10 MB pieces; other sites don't mind
        "http_chunk_size": 10 * 2 ** 20,
        "merge_output_format": "mkv",
        "outtmpl": {"default": str(folder / ((stem or "%(title).120B [%(id)s]") + ".%(ext)s"))},
        "windowsfilenames": True,
        "noplaylist": True,
        "playlist_items": "1",  # a playlist link: its first video
        "writesubtitles": True,
        "subtitleslangs": SUB_LANGS,
        "subtitlesformat": "srt/ass/vtt/best",
        "postprocessors": [{"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"},
                           {"key": "FFmpegVideoRemuxer", "preferedformat": "mkv"}],  # one container whatever the site serves: a later download lands on the same path
        "ignoreerrors": False,
        "retries": 5, "fragment_retries": 10,
        "concurrent_fragment_downloads": 4,
        "progress_hooks": [hook], "postprocessor_hooks": [post],
        "quiet": True, "no_warnings": True, "noprogress": True,
        "js_runtimes": _js_runtimes(),
        "logger": _Log(),
    }
    jar = _browser_cookies()
    youtube = any(d in url.lower() for d in GUARDED)
    try:
        try:
            files = _run(opts, url, [c for c in jar if not c.domain.lstrip(".").endswith(GUARDED)], say, state)
        except Exception as e:  # noqa: BLE001
            if _BILI.search(url) and not isinstance(e, Cancelled):
                # no Bilibili sign-in on this computer (outside China its web page then asks for a captcha):
                # the 720p its phone page plays for everyone
                files = [_bilibili_720(url, folder, stem, say, stop)]
            elif not youtube or isinstance(e, Cancelled) or "登录" not in explain(e):
                raise
            else:
                say("该视频需要登录，正在使用浏览器中的登录状态重试…", 0.0)
                files = _run(opts, url, jar, say, state)
    except BaseException:
        if not stem:  # a fresh download that failed or was cancelled leaves nothing behind
            shutil.rmtree(folder, ignore_errors=True)
        raise
    video = next((f for f in files if f.exists()), None) or next(iter(sorted(folder.glob("*.mkv"))), None)
    if not video:
        raise RuntimeError("下载完成，但未找到视频文件。")
    for f in folder.glob("*.vtt"):  # subtitles the converter could not turn into srt are no use here
        f.unlink(missing_ok=True)
    return video


def _run(opts, url, cookies, say, state):
    import yt_dlp
    with yt_dlp.YoutubeDL(opts) as ydl:
        for c in cookies:
            ydl.cookiejar.set_cookie(c)
        info = ydl.extract_info(url, download=False)
        if info.get("entries") is not None:
            info = next((e for e in info["entries"] if e), None)
            if not info:
                raise RuntimeError("该链接中没有可下载的视频。")
        state["title"] = (info.get("title") or "")[:60]
        say(f"正在下载「{state['title']}」…", 0.0)
        info = ydl.process_ie_result(info, download=True)
        return [Path(r["filepath"]) for r in info.get("requested_downloads") or [] if r.get("filepath")]


_BILI = re.compile(r"(^|[/.])(bilibili\.com|b23\.tv)/", re.I)
_PHONE = {"Accept-Language": "zh-CN,zh;q=0.9", "Referer": "https://m.bilibili.com/"}


def _bilibili_720(url, folder, stem, say, stop):
    """A Bilibili video without a sign-in: the phone web page and its player (720p, H.264 + AAC in one MP4).
    Only 1080p and above need an account, at Bilibili's choice; with a browser signed in, yt-dlp gets those."""
    import json
    import subprocess
    from urllib.parse import parse_qs, urlparse
    from curl_cffi import requests
    from yt_dlp.utils import sanitize_filename

    s = requests.Session(impersonate="safari_ios", timeout=30)
    if "b23.tv" in url.lower():  # a short link: where it leads
        url = s.get(url, allow_redirects=False).headers.get("location") or url
    m = re.search(r"(BV[0-9A-Za-z]{10})", url) or re.search(r"/av(\d+)", url, re.I)
    if not m:
        raise RuntimeError("Unsupported URL: " + url)
    vid = m.group(1) if m.group(1).startswith("BV") else "av" + m.group(1)
    page = s.get(f"https://m.bilibili.com/video/{vid}", headers=_PHONE).text
    i = page.find("__INITIAL_STATE__=")
    if i < 0:
        raise RuntimeError("Unable to extract the phone page of " + vid)
    view = json.JSONDecoder().raw_decode(page[i + len("__INITIAL_STATE__="):])[0]["video"]["viewInfo"]
    if not view or not view.get("pages"):
        raise RuntimeError("video unavailable: " + vid)
    n = int((parse_qs(urlparse(url).query).get("p") or ["1"])[0])
    part = view["pages"][min(max(n, 1), len(view["pages"])) - 1]
    title = view["title"] if len(view["pages"]) == 1 else f"{view['title']} P{part['page']} {part['part']}"
    q = {"bvid": view["bvid"], "cid": part["cid"], "qn": 80, "platform": "html5", "high_quality": 1}
    play = s.get("https://api.bilibili.com/x/player/playurl", params=q, headers=_PHONE).json()
    if play.get("code") != 0 or not (play.get("data") or {}).get("durl"):
        raise RuntimeError(f"Bilibili playurl {play.get('code')}: {play.get('message')}")
    name = stem or (sanitize_filename(title).encode()[:120].decode(errors="ignore") + f" [{view['bvid']}]")
    say(f"正在下载「{title[:60]}」…", 0.0)
    pieces, total = [], sum(d["size"] for d in play["data"]["durl"])
    done = 0
    for k, d in enumerate(play["data"]["durl"]):
        f = folder / f"{name}.part{k}.mp4"
        with open(f, "wb") as out:
            for at in range(0, d["size"], 10 * 2 ** 20):  # 10 MB a request: a whole stream at once gets HTTP 567
                if stop():
                    raise Cancelled()
                r = s.get(d["url"], headers={**_PHONE, "Range": f"bytes={at}-{min(at + 10 * 2 ** 20, d['size']) - 1}"})
                if r.status_code not in (200, 206):
                    raise RuntimeError(f"Bilibili video server: HTTP {r.status_code}")
                out.write(r.content)
                done += len(r.content)
                say(f"正在下载「{title[:60]}」：{done / 2 ** 20:.0f} / {total / 2 ** 20:.0f} MB", min(0.98, 0.98 * done / total))
        pieces.append(f)
    say("正在合并画面与声音…", 0.98)
    video = folder / f"{name}.mkv"
    lst = folder / f"{name}.parts.txt"
    lst.write_text("".join(f"file '{f.name}'\n" for f in pieces), encoding="utf-8")
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)],
                       check=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    finally:
        for f in (*pieces, lst):
            f.unlink(missing_ok=True)
    return video


def _browser_cookies():
    """The sign-ins of every browser on this computer that DubDuo can read, in memory only (never written
    to disk). Members-only videos, and Bilibili outside China, need them."""
    from yt_dlp.cookies import extract_cookies_from_browser
    jar = {}
    for b in BROWSERS:
        if b in _unreadable:
            continue
        try:
            for c in extract_cookies_from_browser(b, logger=_Quiet()):
                jar[(c.domain, c.path, c.name)] = c
        except Exception:  # noqa: BLE001  (not installed, or its sign-ins are locked to itself)
            _unreadable.add(b)
    return list(jar.values())


def ensure(p, say=lambda m, p=None: None):
    """The episode's source video, downloaded again from its link when it was deleted after an export.
    Raises when it is missing and cannot be fetched."""
    src = Path(p.source)
    if src.exists():
        return src
    if not p.source_url:
        raise RuntimeError(f"找不到原视频：{p.source}。请将其放回原处。")
    say("原视频已在导出后删除，正在从原链接重新下载…", 0.0)
    try:
        fetch(p.source_url, src.parent, stem=src.stem, say=say)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"无法重新下载原视频：{explain(e)}") from e
    if not src.exists():
        raise RuntimeError("重新下载完成，但视频文件与原先不一致，请重新添加本集。")
    return src


def owns(path):
    """Is this a video DubDuo downloaded (and may delete)? It is in a 下载 folder of the data folder."""
    try:
        rel = Path(path).resolve().relative_to(paths.data().resolve())
    except (OSError, ValueError):
        return False
    return paths.DOWNLOADS_NAME in rel.parts[:-1]


def _folders():
    """Every 下载 folder in the data folder."""
    return [d / paths.DOWNLOADS_NAME for d in [paths.data(), *layout.series_dirs()] if (d / paths.DOWNLOADS_NAME).is_dir()]


def release(p, busy=lambda pid: False):
    """After an export: delete the episode's downloaded video, unless the settings keep it, the episode
    has no current export, another
    episode made from the same download still needs it (no current export, or work in progress), or
    there is no link to fetch it again. Returns bytes freed."""
    from . import exports
    from .project import Project
    if not p.source_url or not owns(p.source) or not settings.load().get("download_cleanup", True):
        return 0
    if not any(e["current"] for e in exports.status(p)):
        return 0
    folder = Path(p.source).parent
    for x in list_projects():
        if x["id"] == p.id or not x.get("source") or Path(x["source"]).parent != folder:
            continue
        other = Project.load(x["id"])
        if busy(x["id"]) or not any(e["current"] for e in exports.status(other)):
            return 0
    return _remove_video(folder)


def _remove_video(folder):
    """The video files only: the subtitle files stay (small, and an episode may still read them)."""
    freed = 0
    for f in Path(folder).glob("*"):
        if f.is_file() and f.suffix.lower() not in (".srt", ".ass", ".ssa"):
            freed += f.stat().st_size
            f.unlink(missing_ok=True)
    return freed


def forget(p):
    """An episode is deleted: its download goes too, unless another episode uses it."""
    if not owns(p.source):
        return
    folder = Path(p.source).parent
    if not any(x["id"] != p.id and x.get("source") and Path(x["source"]).parent == folder for x in list_projects()):
        shutil.rmtree(folder, ignore_errors=True)


def tidy():
    """Downloads no episode uses, a day after they were made (never while one is downloading)."""
    used = {Path(x["source"]).parent.resolve() for x in list_projects() if x.get("source")}
    if any(t.status == "running" for t in _tasks.values()):
        return 0
    freed = 0
    for top in _folders():
        for d in top.glob("*/"):
            if d.resolve() in used or time.time() - d.stat().st_mtime < ORPHAN_AGE:
                continue
            freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            shutil.rmtree(d, ignore_errors=True)
        try:
            top.rmdir()  # an empty 下载 folder
        except OSError:
            pass
    return freed


def size():
    return sum(f.stat().st_size for top in _folders() for f in top.rglob("*") if f.is_file())


def _js_runtimes():
    """YouTube's player must run JavaScript to give out its video links. deno ships with DubDuo (the
    'deno' pip package; in the exe, next to it); Node is used when the user has it installed."""
    import sys
    out = {}
    for f in (Path(getattr(sys, "_MEIPASS", "")) / "deno.exe" if getattr(sys, "frozen", False) else None,
              Path(sys.executable).parent / "deno.exe"):
        if f and f.is_file():
            out["deno"] = {"path": str(f)}
            break
    else:
        try:
            import deno
            out["deno"] = {"path": deno.find_deno_bin()}
        except Exception:  # noqa: BLE001
            pass
    if shutil.which("node"):
        out["node"] = {}
    return out or {"deno": {}}


def explain(e):
    """What went wrong, in the window's words: the common failures get a reason and what to do."""
    msg = str(e)
    low = msg.lower()
    for keys, text in (
        (("unsupported url",), "该网址不是可识别的视频页面。请打开视频的播放页面，复制地址栏中的链接。"),
        (("drm",), "该视频受数字版权保护（DRM），无法下载。"),
        (("sign in", "login", "log in", "cookies", "members only", "premium", "confirm you're not a bot", "not a bot"),
         "该视频需要登录后才能下载。请在 Firefox 中登录该网站后重试（新版 Chrome 和 Edge 的登录状态无法被其他程序读取）。"),
        (("geo", "not available in your country", "region"), "该视频在当前地区不可观看。"),
        (("private video", "video unavailable", "has been removed", "404"), "该视频不存在或已被删除，或未公开。"),
        (("ffmpeg",), "合并画面与声音需要 ffmpeg，请确认已安装 ffmpeg。"),
        (("timed out", "connection", "network", "getaddrinfo", "ssl"), "网络连接失败，请检查网络后重试。"),
    ):
        if any(k in low for k in keys):
            return text
    return "下载失败：" + msg.replace("ERROR: ", "")[:300]


def _span(sec):
    sec = int(sec)
    return f"{sec} 秒" if sec < 60 else f"{round(sec / 60)} 分钟"


class _Quiet:
    def debug(self, msg):
        pass

    info = warning = error = debug


class _Log:
    """yt-dlp talks through this: errors go to the log (the window shows explain()), the rest is dropped."""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        try:
            print("download:", msg)
        except UnicodeEncodeError:  # a console in the system code page (GBK) and a title it cannot show
            print("download:", msg.encode("ascii", "replace").decode())
