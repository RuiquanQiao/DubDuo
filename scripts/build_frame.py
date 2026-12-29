"""Compile dubduo/frame/Frame.cs (the window frame) with the C# compiler that ships with Windows.
The DLL is committed (about 15 KB), so a fresh checkout and the exe need no build step; tests/test_window.py
fails when it does not belong to the current source. Run after changing Frame.cs: python scripts/build_frame.py"""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

FRAME = Path(__file__).resolve().parent.parent / "dubduo" / "frame"


def source_hash():
    return hashlib.sha256((FRAME / "Frame.cs").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def main():
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    r = subprocess.run([str(csc), "/nologo", "/target:library", "/optimize+", "/platform:anycpu", "/warnaserror+",
                        "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", f"/out:{FRAME / 'DubDuoFrame.dll'}", str(FRAME / "Frame.cs")],
                       capture_output=True, text=True, errors="replace")
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    (FRAME / "built_from.txt").write_text(source_hash(), encoding="utf-8")
    print("built", FRAME / "DubDuoFrame.dll")


if __name__ == "__main__":
    main()
