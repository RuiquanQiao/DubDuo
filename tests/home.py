"""Imported by a test before dubduo: a throw-away home, so nothing is written into the user's own workspace."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="dubduo_test_")
os.environ["DUBDUO_HOME"] = HOME
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
