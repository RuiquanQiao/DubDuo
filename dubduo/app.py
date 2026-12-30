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
    _look = themes.resolve(cfg.get("style"), cfg.get("mode"))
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
    try:
        _own_title_bar()
    except Exception as e:  # noqa: BLE001  (the window then has Windows' title bar)
        print("title bar:", e)
    _window = webview.create_window("DubDuo", html=_splash(_look), width=1500, height=940, min_size=(1100, 700),
                                    background_color=look["bg"], js_api=Bridge())
    _window.events.shown += lambda: _frame_look(_look)
    _window.events.closing += _closing
    webview.start(boot, private_mode=False, storage_path=str(Path(os.environ["DUBDUO_HOME"]) / "workspace" / "webview"))
    for s in servers:
        s.should_exit = True
    _end()


_leave = {"ok": False}


def _closing():
    """Closing is up to the page first (web/app.js __closing): it stores what is being typed and asks when an episode is being
    processed, then calls Bridge.quit. A page that does not answer and Windows shutting
    down are not held up."""
    import ctypes
    if _leave["ok"] or (sys.platform == "win32" and ctypes.windll.user32.GetSystemMetrics(0x2000)):  # SM_SHUTTINGDOWN
        return True

    def ask():
        got = threading.Event()

        def run():
            try:
                if _window.evaluate_js("window.__closing ? (window.__closing(), 1) : 0"):
                    got.set()
            except Exception as e:  # noqa: BLE001
                print("closing:", e)
        threading.Thread(target=run, daemon=True).start()
        if not got.wait(3):  # the start-up page, or a page that hangs
            _quit()
    threading.Thread(target=ask, daemon=True).start()
    return False


def _quit():
    _leave["ok"] = True
    _window.destroy()


def _end():
    """Closing the window ends the program, whatever is still at work. Python would first wait for every line under way:
    with an episode being voiced the process stayed for minutes, unseen, and went on using the cloud."""
    if "dubduo.cloud" in sys.modules:
        sys.modules["dubduo.cloud"].leave()
    if "dubduo.llm" in sys.modules:
        sys.modules["dubduo.llm"].end_own()
    for f in (sys.stdout, sys.stderr):
        try:
            f.flush()
        except (AttributeError, OSError, ValueError):
            pass
    os._exit(0)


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
    """What the window shows for the few seconds before the server answers: the logo and one line, in the theme, under
    the same title bar as the page (web/window.js, inlined), so the window can already be moved or closed."""
    web = Path(__file__).resolve().parent.parent / "web"
    read = lambda name: (web / name).read_text(encoding="utf-8")
    css = read("style.css")
    tokens = css[css.index("/* ==== looks"):css.index("/* ==== end of looks")]  # the colours only
    return f"""<!doctype html><html lang="zh-CN" data-look="{look}"><head><meta charset="utf-8"><title>DubDuo</title><style>
{tokens}
{read("window.css")}
html, body {{ height: 100%; margin: 0; background: var(--bg); color: var(--text); font: 15px "Inter", "Noto Sans SC", "Microsoft YaHei UI", sans-serif; }}
body {{ display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; user-select: none; cursor: default; }}
body > span {{ opacity: .6; }}
</style></head><body><div class="win-drag"></div><svg width="56" height="56" viewBox="0 0 32 32"><circle cx="11" cy="16" r="9" fill="#ff6b4a"/>
<circle cx="21" cy="16" r="9" fill="#4a8cff" fill-opacity=".85"/></svg><span>正在启动 DubDuo…</span><script>{read("window.js")}</script></body></html>"""


_look = "linear-dark"
_frame = None  # DubDuo.Frame (frame/Frame.cs): the window without Windows' title bar


def _own_title_bar():
    """Take Windows' title bar off the window before it is first shown, and let the page act as one (web/window.js).
    pywebview's own `frameless` is not used: it removes the whole frame, and with it snapping, the shadow, round
    corners, resizing and the minimise animation. If anything here fails the window keeps Windows' title bar."""
    if sys.platform != "win32":
        return
    import clr
    from webview.platforms import edgechromium
    clr.AddReference(str(Path(__file__).resolve().parent / "frame" / "DubDuoFrame.dll"))
    from DubDuo import Frame
    cls = edgechromium.EdgeChrome
    create, ready, message = cls.__init__, cls.on_webview_ready, cls.on_script_notify

    def init(self, form, window, cache_dir):
        global _frame
        create(self, form, window, cache_dir)
        try:
            _frame = Frame(form, self.webview)
        except Exception as e:  # noqa: BLE001
            print("title bar:", e)

    def on_ready(self, sender, args):
        try:
            if _frame and args.IsSuccess:
                sender.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True  # CSS app-region: drag; before the first page
                _frame.Connect(sender.CoreWebView2)
        except Exception as e:  # noqa: BLE001
            print("title bar:", e)
        ready(self, sender, args)

    def on_message(self, sender, args):
        if not args.get_WebMessageAsJson().startswith('"frame:'):  # those go to Frame.cs directly
            message(self, sender, args)

    cls.__init__, cls.on_webview_ready, cls.on_script_notify = init, on_ready, on_message


def _frame_look(look):
    """The parts of the window Windows still draws, in the theme: the thin line around it, dark or light mode, and the
    colour that shows for a moment while the window grows. Found by title and process, not through the Window object
    (see below). Called again when the theme changes (Bridge.set_look)."""
    from .themes import LOOKS
    t = LOOKS.get(look, LOOKS["linear-dark"])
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
            c = ctypes.c_int(rgb(t["border"]))
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(c), 4)  # DWMWA_BORDER_COLOR
        if _frame:
            _frame.SetBack(t["bg"])
        return bool(found)
    except Exception as e:  # cosmetic: never stop the app
        print("window colours:", e)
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

    def quit(self):
        """The page has nothing left to store or to ask: the window closes."""
        threading.Thread(target=_quit, daemon=True).start()
        return True

    def set_look(self, look):
        """The page changed (or previews) its theme: the frame around the window follows."""
        global _look
        _look = look
        return _frame_look(look)


if __name__ == "__main__":
    main()
