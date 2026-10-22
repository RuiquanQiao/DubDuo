"""Pausing and stopping a running job (pipeline.Job) from the UI.

A job thread binds its job's checkpoint here; the long loops (translation batches, lines being voiced, speech
recognition batches, chunks of vocal separation, a language-model request in flight) call check(). Stopping
raises Stopped there; pausing blocks there until the user resumes. Outside a job, check() does nothing.

Stopped derives from BaseException so the many `except Exception` that keep an episode going past one
failing line never swallow it.
"""
import threading
import time

_local = threading.local()


class Stopped(BaseException):
    def __init__(self):
        super().__init__("已终止")
        self.partial = None  # what a step finished before it was stopped, when it can keep that


def bind(fn):
    """fn(pause=True): raise Stopped / block while paused. None unbinds."""
    _local.fn = fn


def current():
    """This thread's checkpoint, to bind in a helper thread the job starts."""
    return getattr(_local, "fn", None)


def check(pause=True):
    """pause=False: only stop here (a request in flight is left to finish before pausing)."""
    fn = current()
    if fn:
        fn(pause)


def wait(thread, poll=0.25):
    """Join a helper thread, giving up on it as soon as the job is stopped (it finishes on its own)."""
    while thread.is_alive():
        thread.join(poll)
        check(pause=False)


def sleep(seconds):
    end = time.time() + seconds
    while time.time() < end:
        check(pause=False)
        time.sleep(min(0.25, max(0.0, end - time.time())))
