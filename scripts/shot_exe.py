"""Screenshot of the real app window, title bar included (check.py only sees the page inside a browser).
Starts dist/DubDuo/DubDuo.exe on a desktop of its own (tests/window_host.py: nothing appears on the screen), captures its
window, closes it. The grey strips left, right and below are the invisible resize borders; on the screen they are transparent.
Run after changes to the window or the page frame: python scripts/shot_exe.py → .cache/check/shots/exe_window.png
"""
import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "DubDuo" / "DubDuo.exe"
OUT = ROOT / ".cache" / "check" / "shots" / "exe_window.png"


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
    sys.path.insert(0, str(ROOT / "tests"))
    from window_host import Page, Window
    home = ROOT / ".cache" / "check" / "home"  # check.py's made-up projects, never the real ones
    w = Window(home, [str(EXE)])
    try:
        p = Page(w.port)
        p.until("document.querySelector('.home')", 30)
        time.sleep(1.5)  # fonts
        OUT.parent.mkdir(parents=True, exist_ok=True)
        w.shot(OUT)
        print(OUT)
    finally:
        w.close()


if __name__ == "__main__":
    main()
