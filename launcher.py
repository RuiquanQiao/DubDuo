# PyInstaller entry point (kept outside the package so relative imports in dubduo/ work).
import multiprocessing
import sys
from pathlib import Path

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        # dubduo/ is shipped as plain .py files in _internal (see DubDuo.spec)
        sys.path.insert(0, sys._MEIPASS)
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    # torch's DLLs must initialise before pythonnet/WebView2 loads, otherwise c10.dll fails (WinError 1114)
    import torch  # noqa: F401
    from dubduo.app import main
    main()
