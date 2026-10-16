"""Screenshot of the real app window, title bar included (check.py only sees the page inside a browser).
Starts dist/DubDuo/DubDuo.exe, waits for its window, captures it, closes it.
Run after changes to the window or the page frame: python scripts/shot_exe.py → .cache/check/shots/exe_window.png
"""
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "DubDuo" / "DubDuo.exe"
OUT = ROOT / ".cache" / "check" / "shots" / "exe_window.png"


def window_of(pid):
    user32 = ctypes.windll.user32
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
    return found[0] if found else None


def capture(hwnd):
    """The window as it draws itself (PrintWindow, full content incl. title bar), even when other windows cover it."""
    from PIL import Image
    user32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    wdc = user32.GetWindowDC(hwnd)
    mdc = gdi.CreateCompatibleDC(wdc)
    bmp = gdi.CreateCompatibleBitmap(wdc, w, h)
    gdi.SelectObject(mdc, bmp)
    user32.PrintWindow(hwnd, mdc, 2)  # PW_RENDERFULLCONTENT

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]
    bih = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bih), 0)
    gdi.DeleteObject(bmp)
    gdi.DeleteDC(mdc)
    user32.ReleaseDC(hwnd, wdc)
    return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)


def main():
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, not scaled
    proc = subprocess.Popen([str(EXE)])
    try:
        hwnd = None
        for _ in range(240):
            hwnd = window_of(proc.pid)
            if hwnd:
                break
            time.sleep(0.5)
        if not hwnd:
            sys.exit("the window did not appear")
        time.sleep(6)  # page load
        OUT.parent.mkdir(parents=True, exist_ok=True)
        capture(hwnd).save(OUT)
        print(OUT)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
