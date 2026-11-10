"""Heavy libraries imported when first used, not when DubDuo starts.

`import torch` takes 2-5 s and nothing on the home page needs it, but four modules imported it at the
top, so the window and the home page waited for it on every start (measured 2026-11-10). They now say
`from .lazy import torch`: the name stands for the module and imports it on first attribute access.
"""
import importlib
import sys
import threading

_lock = threading.Lock()


class LazyModule:
    def __init__(self, name):
        self.__dict__["_name"] = name
        self.__dict__["_mod"] = None

    def _load(self):
        mod = self.__dict__["_mod"]
        if mod is None:
            with _lock:
                mod = self.__dict__["_mod"] or importlib.import_module(self.__dict__["_name"])
                self.__dict__["_mod"] = mod
        return mod

    def __getattr__(self, attr):
        return getattr(self._load(), attr)

    def __setattr__(self, attr, value):
        setattr(self._load(), attr, value)

    def __repr__(self):
        return f"<lazy {self.__dict__['_name']}{' (loaded)' if self.__dict__['_mod'] else ''}>"


def loaded(name):
    return name in sys.modules


torch = LazyModule("torch")
