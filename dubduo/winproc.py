"""Hide console windows of child processes in the windowed exe.

The exe has no console, so Windows opens a new black window for every console program it starts
(ffprobe/ffmpeg when a video is added, thumbnails, waveform, audio extraction …) and closes it a
moment later. To a user that looks like something crashed. Patching Popen once covers our own calls
and those made inside libraries.
"""
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000
_CONSOLE_FLAGS = 0x00000010 | 0x00000008 | CREATE_NO_WINDOW  # CREATE_NEW_CONSOLE, DETACHED_PROCESS


def install():
    if sys.platform != "win32" or getattr(subprocess.Popen, "_dubduo_quiet", False):
        return
    base = subprocess.Popen

    class QuietPopen(base):
        _dubduo_quiet = True

        def __init__(self, *args, **kwargs):
            flags = kwargs.get("creationflags", 0) or 0
            if not flags & _CONSOLE_FLAGS:  # a caller that asked for a console keeps it
                kwargs["creationflags"] = flags | CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)

    subprocess.Popen = QuietPopen
