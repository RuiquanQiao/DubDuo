#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
export PIP_CACHE_DIR="$PWD/.cache/pip" HF_HOME="$PWD/.cache/hf"
command -v ffmpeg >/dev/null || { echo "[DubDuo] FFmpeg not found. Install it first."; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "[DubDuo] First run: creating virtual environment in .venv ..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  if command -v nvidia-smi >/dev/null; then
    .venv/bin/python -m pip install torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128
  else
    .venv/bin/python -m pip install torch torchaudio torchvision
  fi
  .venv/bin/python -m pip install -r requirements.txt
  if command -v nvidia-smi >/dev/null; then
    .venv/bin/python -m pip install --force-reinstall --no-deps torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128
  fi
fi
exec .venv/bin/python -m dubduo serve --browser "$@"
