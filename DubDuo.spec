# PyInstaller spec — builds dist/DubDuo/DubDuo.exe (one-folder, windowed).
# Build: .venv\Scripts\python -m PyInstaller DubDuo.spec --noconfirm   (or scripts\build_exe.bat)
from PyInstaller.utils.hooks import collect_all, collect_data_files, copy_metadata

# Our own code ships as plain files next to the exe (not inside the PYZ archive), so the
# post-commit hook can update the app in seconds by copying dubduo/ and web/ (scripts/sync_exe.py).
datas, binaries, hiddenimports = [("web", "web"), ("dubduo", "dubduo")], [], []

# packages that load data files / submodules dynamically
for pkg in ["qwen_tts", "audio_separator", "silero_vad", "audioseal", "librosa", "webview", "uvicorn",
            "onnxruntime", "transformers", "tokenizers", "sklearn", "audiotsm", "pysubs2", "omegaconf", "julius", "yt_dlp", "yt_dlp_ejs", "curl_cffi",
            "modal", "rotary_embedding_torch", "einops", "beartype", "soxr", "soundfile", "numba", "llvmlite", "cv2", "rapidocr"]:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# packages that read their own version via importlib.metadata at import time
for pkg in ["torch", "torchaudio", "transformers", "tokenizers", "huggingface_hub", "safetensors", "accelerate",
            "audio-separator", "qwen-tts", "numpy", "tqdm", "regex", "requests", "packaging", "filelock", "pyyaml",
            "librosa", "scipy", "onnxruntime", "onnxruntime-gpu", "pywebview", "audioseal", "modal"]:
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

# deno runs YouTube's player script for yt-dlp (dubduo/download.py looks for it next to the bundle)
import shutil as _sh, sys as _sys, os as _os
_deno = _os.path.join(_os.path.dirname(_sys.executable), "deno.exe")
if _os.path.isfile(_deno):
    binaries.append((_deno, "."))

a = Analysis(
    ["launcher.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ["uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.lifespan.on",
                                   "fastapi", "fastapi.staticfiles", "fastapi.responses", "httpx", "pysubs2",
                                   "sklearn.cluster", "sklearn.metrics", "scipy.optimize", "silero_vad", "speechbrain"],
    excludes=["dubduo","gradio", "matplotlib", "IPython", "jupyter", "tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "vllm",
              "tensorboard", "torch.utils.tensorboard"],
    noarchive=False,
)
# PyInstaller picks up an old MSVC runtime (14.36, from the Python install). torch 2.11 needs a newer
# one, and c10.dll then fails with WinError 1114. Use torch's own copies instead of the old ones.
import os, glob
_torch_lib = os.path.join(os.path.dirname(__import__("torch").__file__), "lib")
_RUNTIME = {"msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll",
            "msvcp140_atomic_wait.dll", "concrt140.dll"}
# Only the top-level copies: packages like sklearn ship a private msvcp140.dll in their own folder and
# load it by full path (sklearn/.libs), so those must stay.
a.binaries = [b for b in a.binaries if not (os.path.basename(b[0]).lower() in _RUNTIME and os.path.dirname(b[0]) in ("", "."))]
for f in glob.glob(os.path.join(_torch_lib, "*.dll")):
    if os.path.basename(f).lower() in _RUNTIME:
        a.binaries.append((os.path.basename(f), f, "BINARY"))

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="DubDuo", console=False, icon="docs/icon.ico",
          upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="DubDuo", upx=False)
