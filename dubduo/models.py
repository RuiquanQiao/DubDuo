"""GPU model pool. Laptop GPUs have ~6 GB, so only one heavy model is kept loaded at a time."""
import ctypes
import gc
import sys
import threading

from . import paths  # noqa: F401
from .lazy import torch

_lock = threading.RLock()
_current = {"name": None, "obj": None}


def get(name, loader):
    with _lock:
        if _current["name"] != name:
            release()
            _current["obj"] = loader()
            _current["name"] = name
        return _current["obj"]


def release():
    with _lock:
        _current["name"] = None
        _current["obj"] = None
        gc.collect()
        if "torch" in sys.modules and torch.cuda.is_available():  # nothing to free before torch was ever loaded
            torch.cuda.empty_cache()


def device():
    return "cuda:0" if torch.cuda.is_available() else "cpu"


class _Mem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


_nvml = None


def _nvml_info():
    """The card's name and memory from the NVIDIA driver (nvml.dll, installed with every NVIDIA driver): about 50 ms,
    while asking torch means importing it (2-5 s) and starting CUDA (~1.7 s), which delayed the home page
    (2026-11-10). None when there is no NVIDIA driver."""
    global _nvml
    if sys.platform != "win32":
        return None
    try:
        if _nvml is None:
            lib = ctypes.WinDLL("nvml.dll")
            if lib.nvmlInit_v2() != 0:
                return None
            _nvml = lib
        dev = ctypes.c_void_p()
        if _nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev)) != 0:
            return None
        name = ctypes.create_string_buffer(96)
        mem = _Mem()
        if _nvml.nvmlDeviceGetName(dev, name, 96) != 0 or _nvml.nvmlDeviceGetMemoryInfo(dev, ctypes.byref(mem)) != 0:
            return None
        return {"name": name.value.decode("utf-8", "replace"), "free": mem.free, "total": mem.total}
    except (OSError, AttributeError):
        return None


_gpu_ready = threading.Event()


def _gpu_memo():
    from .paths import CACHE
    return CACHE / "gpu.json"


def wake_gpu():
    """Start the driver in the background at start-up. On this laptop (a switchable graphics card that sleeps) the
    first question to the driver takes ~2 s whoever asks, NVML or CUDA (measured 2026-11-10)."""
    def run():
        try:
            info = gpu_info()
            import json
            _gpu_memo().write_text(json.dumps({k: info[k] for k in ("cuda", "name", "total_gb", "free_gb") if k in info}), encoding="utf-8")
        except Exception:  # noqa: BLE001  (the badge then waits for a real answer)
            pass
        finally:
            _gpu_ready.set()
    threading.Thread(target=run, daemon=True, name="dubduo-gpu").start()


def gpu_info_now():
    """For the top bar and the first-run check: the live answer once the driver is awake, until then the card
    remembered from the last start (name and memory do not change; free memory may be a little out of date).
    The first start ever waits for the driver."""
    if not _gpu_ready.is_set():
        try:
            import json
            d = json.loads(_gpu_memo().read_text(encoding="utf-8"))
            return {**d, "loaded": _current["name"], "remembered": True}
        except (OSError, ValueError):
            _gpu_ready.wait(10)
    return gpu_info()


def gpu_info():
    n = _nvml_info()
    if n:
        free, total, name = n["free"], n["total"], n["name"]
    else:
        if not torch.cuda.is_available():
            return {"cuda": False}
        free, total = torch.cuda.mem_get_info()
        name = torch.cuda.get_device_name(0)
    return {"cuda": True, "name": name, "free_gb": round(free / 2**30, 1), "total_gb": round(total / 2**30, 1), "loaded": _current["name"]}
