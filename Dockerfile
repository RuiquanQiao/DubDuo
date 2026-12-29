# DubDuo for Linux servers with an NVIDIA GPU (on Windows, start.bat opens the desktop app instead).
#   docker build -t dubduo .
#   docker run --gpus all -p 7860:7860 -v dubduo-data:/data -v /path/to/videos:/videos dubduo
# Projects, settings and downloaded models (~10 GB) live in /data, so they survive upgrades.
FROM nvidia/cuda:12.8.1-cudnn-runtime-ubuntu24.04

ENV DEBIAN_FRONTEND=noninteractive PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1 \
    DUBDUO_HOME=/data DUBDUO_CACHE=/data/.cache
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ffmpeg fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN python3 -m venv /venv
ENV PATH=/venv/bin:$PATH
COPY requirements.txt .
RUN pip install torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128 \
    && grep -v -e pywebview -e pyinstaller requirements.txt > req.txt && pip install -r req.txt \
    && pip install --force-reinstall --no-deps torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128
COPY dubduo dubduo
COPY web web

VOLUME /data
EXPOSE 7860
CMD ["python", "-m", "dubduo", "serve", "--host", "0.0.0.0", "--port", "7860"]
