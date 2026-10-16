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
    webview.start(private_mode=False, storage_path=str(Path(os.environ["DUBDUO_HOME"]) / "workspace" / "webview"))
    server.should_exit = True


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

    def reveal(self, path):
        os.startfile(path if os.path.isdir(path) else os.path.dirname(path))
        return True


if __name__ == "__main__":
    main()
