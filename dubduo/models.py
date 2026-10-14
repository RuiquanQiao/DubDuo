"""GPU model pool. Laptop GPUs have ~6 GB, so only one heavy model is kept loaded at a time."""
import gc
import threading

import torch

from . import paths  # noqa: F401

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
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def device():
    return "cuda:0" if torch.cuda.is_available() else "cpu"


def gpu_info():
    if not torch.cuda.is_available():
        return {"cuda": False}
    free, total = torch.cuda.mem_get_info()
    return {"cuda": True, "name": torch.cuda.get_device_name(0), "free_gb": round(free / 2**30, 1), "total_gb": round(total / 2**30, 1),
            "loaded": _current["name"]}
