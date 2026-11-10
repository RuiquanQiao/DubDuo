"""Hide console windows of child processes in the windowed exe.

The exe has no console, so Windows opens a new black window for every console program it starts
(ffprobe/ffmpeg when a video is added, thumbnails, waveform, audio extraction …) and closes it a
moment later. To a user that looks like something crashed. Patching Popen once covers our own calls
and those made inside libraries.

Package managers put small launcher programs ("shims") on PATH instead of the real tool: Chocolatey's
C:\\ProgramData\\chocolatey\\bin\\ffmpeg.exe starts ...\\lib\\ffmpeg\\tools\\ffmpeg\\bin\\ffmpeg.exe. The flag
that hides the console reaches the shim but not the program the shim starts, whose console window then
flashed on every start of DubDuo (measured 2026-11-10). So the real folders of ffmpeg and ffprobe go
first on PATH, and every caller (ours and the libraries') starts the real program directly.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
_CONSOLE_FLAGS = 0x00000010 | 0x00000008 | CREATE_NO_WINDOW  # CREATE_NEW_CONSOLE, DETACHED_PROCESS
TOOLS = ("ffmpeg", "ffprobe")


def real_exe(path):
    """The program a package-manager shim starts, or `path` itself when it is not a shim (or the target is gone).
    Scoop: a 'name.shim' text file beside it ('path = "C:\\...\\name.exe"'). Chocolatey: the target's path is stored
    in the shim as UTF-16 text, relative to the shim's folder ('..\\lib\\ffmpeg\\tools\\ffmpeg\\bin\\ffmpeg.exe')."""
    p = Path(path)
    try:
        side = p.with_suffix(".shim")
        if side.is_file():
            m = re.search(r'^\s*path\s*=\s*"?([^"\r\n]+)"?', side.read_text(encoding="utf-8", errors="replace"), re.M)
            if m and Path(m.group(1)).is_file():
                return str(Path(m.group(1)).resolve())
        if p.stat().st_size < 2_000_000:  # shims are small; a real ffmpeg is tens of MB
            text = p.read_bytes().decode("utf-16-le", errors="ignore")
            name = re.escape(p.name)
            for m in re.finditer(r"[ -~]{0,240}?[\\/]" + name, text, re.I):
                cand = m.group(0).replace("\\\\", "\\").strip()
                t = Path(cand) if Path(cand).is_absolute() else (p.parent / cand)
                if t.is_file() and t.resolve() != p.resolve():
                    return str(t.resolve())
    except OSError:
        pass
    return str(p)


def real_tools():
    """Put the folders of the real ffmpeg / ffprobe first on PATH (see the module note). Returns the folders added."""
    added = []
    for name in TOOLS:
        found = shutil.which(name)
        if not found:
            continue
        real = real_exe(found)
        folder = str(Path(real).parent)
        if real != found and folder not in added:
            added.append(folder)
    if added:
        os.environ["PATH"] = os.pathsep.join(added + [os.environ.get("PATH", "")])
    return added


def install():
    if sys.platform != "win32" or getattr(subprocess.Popen, "_dubduo_quiet", False):
        return
    real_tools()
    base = subprocess.Popen

    class QuietPopen(base):
        _dubduo_quiet = True

        def __init__(self, *args, **kwargs):
            flags = kwargs.get("creationflags", 0) or 0
            if not flags & _CONSOLE_FLAGS:  # a caller that asked for a console keeps it
                kwargs["creationflags"] = flags | CREATE_NO_WINDOW
                if kwargs.get("startupinfo") is None:  # also passed on by programs that start another one
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = 0  # SW_HIDE
                    kwargs["startupinfo"] = si
            super().__init__(*args, **kwargs)

    subprocess.Popen = QuietPopen
