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
        install()  # no flashing black windows when ffmpeg & co. run

    import uvicorn
    import webview

    from .server import app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)

    global _window
    _window = webview.create_window("DubDuo", f"http://127.0.0.1:{port}/", width=1500, height=940, min_size=(1100, 700),
                                    background_color="#0f1115", js_api=Bridge())
    _window.events.shown += _dark_titlebar
    webview.start(private_mode=False, storage_path=str(Path(os.environ["DUBDUO_HOME"]) / "workspace" / "webview"))
    server.should_exit = True


def _dark_titlebar():
    """Windows draws the title bar white by default, above a dark app. Ask for the dark one, coloured like
    the app's top bar (Windows 11; Windows 10 takes the dark mode only). Found by title and process, not
    through the Window object (see below)."""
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
            on = ctypes.c_int(1)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (19 before Windows 10 20H1)
                if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), 4) == 0:
                    break
            for attr, rgb in ((35, 0x232323), (36, 0xE6E6E6), (34, 0x383838)):  # caption, caption text, border (COLORREF)
                c = ctypes.c_int(rgb)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(c), 4)
    except Exception as e:  # cosmetic: never stop the app
        print("dark title bar:", e)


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


if __name__ == "__main__":
    main()
