"""Desktop entry point: a native window (Edge WebView2) around the UI.

The FastAPI backend still runs, but on a random free port bound to 127.0.0.1 inside this process;
the user never sees or types an address. Closing the window quits everything.
"""
import os
import socket
import sys
import threading
import time
from pathlib import Path


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _home():
    """Data folder. A dev build in <repo>/dist/DubDuo/ uses the repo (same projects and models as
    the source checkout); a standalone copy of the exe folder is portable and keeps data beside it."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        repo = exe_dir.parent.parent
        return repo if (repo / "dubduo" / "__init__.py").exists() else exe_dir
    return Path(__file__).resolve().parent.parent


def main():
    os.environ.setdefault("DUBDUO_HOME", str(_home()))
    os.environ["DUBDUO_APP"] = "1"  # the data folder defaults to 视频/DubDuo (paths.default_data)
    if getattr(sys, "frozen", False):
        # windowed exe has no console: keep a log file for diagnosing problems (at most ~10 MB with the previous one)
        from .storage import rotate_log
        rotate_log(Path(os.environ["DUBDUO_HOME"]) / "dubduo.log")
        log = open(Path(os.environ["DUBDUO_HOME"]) / "dubduo.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    from .winproc import install
    from .timeline import mark
    mark("python and the log ready")
    install()  # no flashing black windows when ffmpeg & co. run (also when started with pythonw, start.bat)
    _pin_torch_dlls()

    import webview
    mark("webview imported")

    from . import settings, themes

    cfg = settings.load()
    global _look
    _look = themes.resolve(themes.clean(cfg.get("theme"), cfg.get("ui_size"))[0])
    look = themes.LOOKS[_look]
    servers = []

    def boot():
        """The window is already on screen (start-up page in the theme's colours) while the server loads: importing
        it takes 3-6 s (torch, the models' libraries), which used to pass with no window at all (2026-11-10)."""
        mark("window open, loading the server")
        import uvicorn

        from .server import app
        mark("server imported")
        port = _free_port()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        servers.append(server)
        threading.Thread(target=server.run, daemon=True).start()
        for _ in range(400):
            if server.started:
                break
            time.sleep(0.025)
        mark("server answering")
        _window.load_url(f"http://127.0.0.1:{port}/")

    global _window
    _window = webview.create_window("DubDuo", html=_splash(look), width=1500, height=940, min_size=(1100, 700),
                                    background_color=look["bg"], js_api=Bridge())
    _window.events.shown += lambda: _titlebar(_look)
    webview.start(boot, private_mode=False, storage_path=str(Path(os.environ["DUBDUO_HOME"]) / "workspace" / "webview"))
    for s in servers:
        s.should_exit = True


def _pin_torch_dlls():
    """Load torch's c10.dll (and with it the C++ runtime it was built with) before the window loads pythonnet. If
    pythonnet comes first, an older runtime is already in the process and torch fails later with WinError 1114.
    This used to be done by importing all of torch before the window (2-5 s of no window); loading the one DLL
    takes a few milliseconds. torch itself is imported when first used (lazy.py)."""
    if sys.platform != "win32":
        return
    import ctypes
    import importlib.util
    try:
        if getattr(sys, "frozen", False):
            lib = Path(sys._MEIPASS) / "torch" / "lib"
        else:
            spec = importlib.util.find_spec("torch")  # finds the package without running it
            lib = Path(spec.origin).parent / "lib" if spec and spec.origin else None
        if lib and (lib / "c10.dll").is_file():
            os.add_dll_directory(str(lib))
            ctypes.WinDLL(str(lib / "c10.dll"))
    except OSError as e:  # torch then loads it itself, as before
        print("torch dlls:", e)


def _splash(look):
    """What the window shows for the few seconds before the server answers: the logo and one line, in the theme."""
    fg = look["caption_text"]
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
html, body {{ height: 100%; margin: 0; background: {look["bg"]}; color: {fg}; font: 15px "Inter", "Microsoft YaHei UI", sans-serif; }}
body {{ display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; }}
span {{ opacity: .6; }}
</style></head><body><svg width="56" height="56" viewBox="0 0 32 32"><circle cx="11" cy="16" r="9" fill="#ff6b4a"/>
<circle cx="21" cy="16" r="9" fill="#4a8cff" fill-opacity=".85"/></svg><span>正在启动 DubDuo…</span></body></html>"""


_look = "graphite"


def _titlebar(look):
    """Windows draws the title bar white by default. Colour it like the theme's top bar (Windows 11; Windows 10
    takes the dark/light mode only). Found by title and process, not through the Window object (see below).
    Called again when the theme changes (Bridge.set_look)."""
    from .themes import LOOKS
    t = LOOKS.get(look, LOOKS["graphite"])
    rgb = lambda h: int(h[5:7] + h[3:5] + h[1:3], 16)  # #rrggbb -> COLORREF (0x00bbggrr)
    try:
        import ctypes
        from ctypes import wintypes
        user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
        pid = os.getpid()
        found = []

        def each(hwnd, _):
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            buf = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(hwnd, buf, 64)
            if owner.value == pid and buf.value == "DubDuo" and user32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True
        user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
        for hwnd in found:
            on = ctypes.c_int(1 if t["dark"] else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (19 before Windows 10 20H1)
                if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), 4) == 0:
                    break
            for attr, col in ((35, t["caption"]), (36, t["caption_text"]), (34, t["border"])):  # caption, caption text, border
                c = ctypes.c_int(rgb(col))
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(c), 4)
        return bool(found)
    except Exception as e:  # cosmetic: never stop the app
        print("title bar:", e)
        return False


# Kept at module level on purpose: pywebview walks every attribute of the js_api object to expose
# it to JavaScript, and touching the Window object from that thread hangs WebView2.
_window = None


class Bridge:
    """Native helpers exposed to the page as window.pywebview.api.* (methods only, no attributes)."""

    def pick_file(self, kind="video"):
        import webview
        types = ("视频 (*.mkv;*.mp4;*.webm;*.mov;*.avi;*.flv;*.ts;*.m2ts)", "所有文件 (*.*)") if kind == "video" else \
            ("字幕 (*.ass;*.ssa;*.srt)", "所有文件 (*.*)")
        r = _window.create_file_dialog(webview.FileDialog.OPEN, file_types=types)
        return r[0] if r else ""

    def pick_folder(self, start=""):
        import webview
        r = _window.create_file_dialog(webview.FileDialog.FOLDER, directory=start if start and os.path.isdir(start) else "")
        return r[0] if r else ""

    def reveal(self, path):
        """A folder opens; a file is shown selected in its folder."""
        if os.path.isfile(path):
            import subprocess
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(path)
        return True

    def open(self, path):
        """Open a file with its default program (an exported video: the user's player)."""
        os.startfile(path)
        return True

    def set_look(self, look):
        """The page changed (or previews) its theme: the title bar follows."""
        global _look
        _look = look
        return _titlebar(look)


if __name__ == "__main__":
    main()
