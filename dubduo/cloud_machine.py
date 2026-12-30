"""What the machines of both cloud apps (cloud_app.py, cloud_llm.py) have in common. Standard library only."""
import os
import time
import uuid

ME = {"born": time.time(), "machine": os.environ.get("MODAL_TASK_ID") or uuid.uuid4().hex}   # this container


def awake():
    """Started from a stored picture of another machine (cloud_llm.py), which has that machine's name and time."""
    ME.update(born=time.time(), machine=os.environ.get("MODAL_TASK_ID") or uuid.uuid4().hex)


def _metered(work):
    """The result and (machine, when it started, when this call ended), from which usage.py works out the cost: the caller
    cannot tell the minutes it waited for a free machine, which cost nothing, from the ones that are paid."""
    import functools

    @functools.wraps(work)
    def run(*args, **kwargs):
        out = work(*args, **kwargs)
        return out, (ME["machine"], ME["born"], time.time())
    return run


def _metered_each(work):
    """The same for a method that answers several calls at once (modal.batched)."""
    import functools

    @functools.wraps(work)
    def run(*args, **kwargs):
        out = work(*args, **kwargs)
        return [(x, (ME["machine"], ME["born"], time.time())) for x in out]
    return run


def _once(load):
    """A model that does not start fails the lines that wait for it. Left to Modal, a container that fails while starting is
    started again and again, each time on a paid graphics card, while the caller waits (2026-12-06 and 12-30)."""
    import functools

    @functools.wraps(load)
    def run(self):
        self.broken = ""
        try:
            load(self)
        except Exception as e:  # noqa: BLE001
            self.broken = f"{type(e).__name__}: {e}"[-1500:]
            print("model did not start:", self.broken)
    return run


def _ready(self):
    if self.broken:
        raise RuntimeError("model did not start: " + self.broken)
