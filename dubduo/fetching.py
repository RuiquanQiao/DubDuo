"""Models downloaded the first time they are used: several GB, during which a step used to stand still without a word. The
download library counts the bytes for its own console line; the same numbers go to `say`."""
import threading
import time

_lock = threading.Lock()
_files = {}      # id(bar) -> [bytes done, bytes in all]
_seen = []       # (time, bytes done in all): the speed of the last seconds
_say = None
_told = 0.0


def text(done, total, speed):
    from .download import _span
    size = lambda b: f"{b / 2 ** 30:.1f} GB" if b >= 2 ** 30 else f"{b / 2 ** 20:.0f} MB"  # noqa: E731
    out = f"首次使用，正在下载模型：{size(done)} / {size(total)}"
    if speed > 0:
        out += f"，{speed / 2 ** 20:.1f} MB/s，剩余约 {_span(max(1, (total - done) / speed))}"
    return out


def _count(bar, n):
    global _told
    with _lock:
        f = _files.get(id(bar))
        if not f or not _say:
            return
        f[0] += n
        now, done, total = time.time(), sum(x[0] for x in _files.values()), sum(x[1] for x in _files.values())
        _seen.append((now, done))
        while _seen[0][0] < now - 10:
            _seen.pop(0)
        if now - _told < 1 and done < total or total < 20 * 2 ** 20:  # a small file is not worth a word
            return
        _told = now
        t0, d0 = _seen[0]
        _say("模型下载完成，正在载入…" if done >= total else text(done, total, (done - d0) / (now - t0) if now - t0 > 2 else 0))


def watch(cls):
    """Counts what a progress bar class (tqdm of huggingface_hub) is told, also while its console line is switched off."""
    if getattr(cls, "_dubduo", False):
        return
    init, update = cls.__init__, cls.update

    def __init__(self, *a, **kw):
        init(self, *a, **kw)
        if kw.get("unit") == "B" and kw.get("total"):
            with _lock:
                _files[id(self)] = [kw.get("initial") or 0, kw["total"]]

    def update_(self, n=1):
        _count(self, n or 0)
        return update(self, n)
    cls.__init__, cls.update, cls._dubduo = __init__, update_, True


def begin(say):
    """Downloads until end() are reported to `say`."""
    global _say
    from huggingface_hub.utils import tqdm
    watch(tqdm)
    with _lock:
        _files.clear()
        _seen.clear()
        _say = say


def end():
    global _say
    _say = None
