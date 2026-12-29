"""The real DubDuo window, started where nobody sees it: on a Windows desktop of its own (CreateDesktop). It does not
appear on the screen or in Alt+Tab, takes no focus, and the user's mouse and keyboard are never touched: everything
is done with window messages and the page's debugging port. Used by test_window.py and scripts/shot_window.py."""
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))
from cdp import Browser, _free_port, _WS  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.CreateDesktopW.restype = user32.GetThreadDesktop.restype = ctypes.c_void_p
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
user32.SetThreadDesktop.argtypes = [ctypes.c_void_p]
user32.CloseDesktop.argtypes = [ctypes.c_void_p]
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("r1", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                ("d", wintypes.DWORD * 7), ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD), ("r2", wintypes.WORD),
                ("r3", ctypes.c_void_p), ("h", wintypes.HANDLE * 3)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]


class Page(Browser):
    """The page inside the window, over WebView2's debugging port."""

    def __init__(self, port, timeout=90):
        end = time.time() + timeout
        while True:  # the start-up page is replaced by the real one
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
                tab = next(t for t in tabs if t["type"] == "page" and t["url"].startswith("http"))
                break
            except (OSError, StopIteration):
                if time.time() > end:
                    raise
                time.sleep(0.2)
        self.ws, self.id, self.errors = _WS(tab["webSocketDebuggerUrl"]), 0, []
        self.call("Runtime.enable")

    def until(self, cond, timeout=10.0):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(f"!!({cond})"):
                    return True
            except RuntimeError:  # between two pages there is nothing to ask
                pass
            time.sleep(0.1)
        raise TimeoutError(f"timed out waiting for: {cond}")

    def close(self):
        self.ws.s.close()


class Window:
    def __init__(self, home, cmd=None):
        """`cmd`: what to start (default: this source tree); `home`: a throw-away DUBDUO_HOME."""
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        name = f"DubDuoTest{os.getpid()}"
        if os.environ.get("GITHUB_ACTIONS"):
            # nobody sits at that machine, so the ordinary desktop will do. On one of its own WebView2 found no window there
            # ("Invalid window handle", 2026-12-30); probably because everything runs as administrator there, which would also be
            # why the port below has to be set inside the program: the variable alone was not heeded
            name, self.desk = None, user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
        else:
            self.desk = user32.CreateDesktopW(name, None, None, 0, 0x10000000, None)
        if not self.desk or not user32.SetThreadDesktop(self.desk):  # this thread now sees that desktop's windows only
            raise ctypes.WinError(ctypes.get_last_error())
        self.port = _free_port()
        env = {**os.environ, "DUBDUO_HOME": str(home), "DUBDUO_DATA": str(Path(home) / "data"), "PYTHONIOENCODING": "utf-8",
               "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={self.port}"}
        block = ctypes.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in env.items()) + "\0\0")
        si = STARTUPINFO(lpDesktop=name)
        si.cb = ctypes.sizeof(si)
        pi = PROCESS_INFORMATION()
        cmd = cmd or [sys.executable, "-c", f"import sys; sys.path.insert(0, r'{ROOT}'); sys.stdout = sys.stderr = open(r'{home}/dubduo.log', 'a', encoding='utf-8', buffering=1); "
                      f"import webview; webview.settings['REMOTE_DEBUGGING_PORT'] = {self.port}; from dubduo.app import main; main()"]
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
        if not kernel32.CreateProcessW(None, line, None, None, False, 0x400 | 0x08000000, block, str(ROOT), ctypes.byref(si), ctypes.byref(pi)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.proc, self.log = pi, Path(home) / "dubduo.log"
        self.hwnd = self._find()

    def _find(self, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            for h, title in self.top_windows():
                if title == "DubDuo":
                    return h
            time.sleep(0.05)
        raise TimeoutError("the window did not appear")

    def top_windows(self):
        found = []

        def each(h, _):
            buf = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(h, buf, 64)
            if user32.IsWindowVisible(h):
                found.append((h, buf.value))
            return True
        user32.EnumDesktopWindows(ctypes.c_void_p(self.desk), ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
        return found

    def overlays(self):
        """Frame.cs' two invisible windows: [(hwnd, rect)], topmost first. They are the layered children."""
        out, h = [], user32.GetWindow(self.hwnd, 5)
        while h:
            if user32.GetWindowLongW(h, -20) & 0x80000:
                out.append((h, self.rect(h), bool(user32.IsWindowVisible(h))))
            h = user32.GetWindow(h, 2)
        return out

    def rect(self, h=None):
        r = wintypes.RECT()
        user32.GetWindowRect(h or self.hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def client(self):
        """The page's area on the screen."""
        r, p = wintypes.RECT(), wintypes.POINT(0, 0)
        user32.GetClientRect(self.hwnd, ctypes.byref(r))
        user32.ClientToScreen(self.hwnd, ctypes.byref(p))
        return p.x, p.y, p.x + r.right, p.y + r.bottom

    def send(self, msg, w=0, l=0, h=None):
        return user32.SendMessageW(h or self.hwnd, msg, w, l)

    def post(self, msg, w=0, l=0, h=None):
        return user32.PostMessageW(h or self.hwnd, msg, w, l)

    def told_buttons(self):
        """Where the window says its minimise, maximise and close buttons are (WM_GETTITLEBARINFOEX): Windows asks this
        to place the snap layouts."""
        class Info(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("bar", wintypes.RECT), ("state", wintypes.DWORD * 6), ("rect", wintypes.RECT * 6)]
        t = Info()
        t.cb = ctypes.sizeof(t)
        self.send(0x33F, 0, ctypes.addressof(t))
        return [(t.rect[i].left, t.rect[i].top, t.rect[i].right, t.rect[i].bottom) for i in (2, 3, 5)]

    @property
    def zoomed(self):
        return bool(user32.IsZoomed(self.hwnd))

    @property
    def iconic(self):
        return bool(user32.IsIconic(self.hwnd))

    @property
    def scale(self):
        return user32.GetDpiForWindow(self.hwnd) / 96

    def running(self):
        return kernel32.WaitForSingleObject(self.proc.hProcess, 0) == 0x102

    def shot(self, path):
        from shot_exe import capture
        capture(self.hwnd).save(path)

    def close(self):
        if self.running():
            self.post(0x10)  # WM_CLOSE
            if kernel32.WaitForSingleObject(self.proc.hProcess, 8000):
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
        user32.CloseDesktop(self.desk)


def point(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)
