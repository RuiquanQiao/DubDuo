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
    # torch is not imported here any more: it took 2-5 s before the window could appear (2026-11-10).
    # app.main pins torch's DLLs before the window loads pythonnet (the WinError 1114 this import used to prevent).
    from dubduo.app import main
    main()
