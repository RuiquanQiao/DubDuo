"""Start-up timeline in dubduo.log: seconds since the process started at each step, so a slow start can be
diagnosed from the log instead of guessed (2026-11-10)."""
import ctypes
import sys
import time

_t0 = None


def _process_start():
    """When Windows started this process (before Python itself loaded), as time.time()."""
    if sys.platform != "win32":
        return time.time()
    c, e, k, u = (ctypes.c_ulonglong() for _ in range(4))
    h = ctypes.windll.kernel32.GetCurrentProcess()
    if not ctypes.windll.kernel32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
        return time.time()
    return c.value / 1e7 - 11644473600  # FILETIME (100 ns since 1601) -> Unix time


def mark(what):
    global _t0
    if _t0 is None:
        _t0 = _process_start()
    print(f"start-up {time.time() - _t0:5.2f}s {what}", flush=True)
