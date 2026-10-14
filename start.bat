@echo off
setlocal
cd /d "%~dp0"
set "PIP_CACHE_DIR=%~dp0.cache\pip"
set "HF_HOME=%~dp0.cache\hf"

where ffmpeg >nul 2>nul || (
  echo [DubDuo] FFmpeg not found. Install it ^(e.g. "winget install Gyan.FFmpeg"^) and run this again.
  pause & exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [DubDuo] First run: creating virtual environment in .venv ...
  py -3.12 -m venv .venv 2>nul || python -m venv .venv || (echo Python 3.10-3.12 is required. & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  where nvidia-smi >nul 2>nul && (
    echo [DubDuo] NVIDIA GPU found, installing CUDA PyTorch ...
    ".venv\Scripts\python.exe" -m pip install torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128
  ) || (
    ".venv\Scripts\python.exe" -m pip install torch torchaudio torchvision
  )
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || (pause & exit /b 1)
  rem some dependencies pull a CPU torch; put the CUDA build back
  where nvidia-smi >nul 2>nul && ".venv\Scripts\python.exe" -m pip install --force-reinstall --no-deps torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128
)

".venv\Scripts\python.exe" -m pip install -q pywebview
start "" ".venv\Scripts\pythonw.exe" -c "import sys; sys.path.insert(0, r'%~dp0.'); import torch; from dubduo.app import main; main()"
