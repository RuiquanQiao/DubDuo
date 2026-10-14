"""ffmpeg helpers. All paths are passed as Windows-friendly absolute paths."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100  # working sample rate for all audio stems


def _run(args):
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(map(str, args[:6]))} …\n{r.stderr[-1500:]}")
    return r.stdout


def probe(path):
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=index,codec_type,codec_name:stream_tags=language,title",
                "-of", "json", str(path)])
    d = json.loads(out)
    streams = d.get("streams", [])
    return {
        "duration": float(d.get("format", {}).get("duration", 0) or 0),
        "audio": [s for s in streams if s["codec_type"] == "audio"],
        "subtitles": [
            {"index": s["index"], "lang": s.get("tags", {}).get("language", ""), "title": s.get("tags", {}).get("title", ""), "codec": s.get("codec_name")}
            for s in streams if s["codec_type"] == "subtitle"
        ],
    }


def _has_nvenc():
    try:
        return "h264_nvenc" in _run(["ffmpeg", "-hide_banner", "-encoders"])
    except Exception:
        return False


NVENC = _has_nvenc()


def make_proxy(src, dst, start=0.0, dur=0.0, height=720):
    """Browser-playable H.264 copy of the video (no audio; audio is played from separate stems)."""
    cut = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{dur:.3f}"] if dur else [])
    enc = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "26"] if NVENC else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24"]
    args = ["ffmpeg", "-v", "error", "-y", *cut, "-i", str(src), "-map", "0:v:0", "-an", "-sn",
            "-vf", f"scale=-2:{height},format=yuv420p", *enc, "-g", "48", "-movflags", "+faststart", str(dst)]
    try:
        _run(args)
    except RuntimeError:
        if not NVENC:
            raise
        enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24"]
        _run(args[:args.index("-c:v")] + enc + ["-g", "48", "-movflags", "+faststart", str(dst)])


def extract_audio(src, dst, start=0.0, dur=0.0, stream=0):
    cut = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{dur:.3f}"] if dur else [])
    _run(["ffmpeg", "-v", "error", "-y", *cut, "-i", str(src), "-map", f"0:a:{stream}", "-ac", "2", "-ar", str(SR), str(dst)])


def extract_subtitle(src, index, dst):
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", f"0:{index}", str(dst)])


def to_m4a(wav, dst):
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-c:a", "aac", "-b:a", "160k", str(dst)])


def read_mono(path, sr=SR):
    x, file_sr = sf.read(str(path), dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if file_sr != sr:
        import librosa
        x = librosa.resample(x, orig_sr=file_sr, target_sr=sr)
    return x


def write(path, x, sr=SR):
    sf.write(str(path), np.asarray(x, dtype=np.float32), sr)


# Disclosure in the file itself, next to the inaudible AudioSeal watermark in the audio.
AI_TAGS = ["-metadata", "comment=English dub generated with AI voice cloning (DubDuo)", "-metadata", "encoded_by=DubDuo"]


def mux_final(src, start, dur, dub_wav, orig_wav, subs, dst, burn=None):
    """MKV: original video + English dub track (default) + original Japanese track + subtitle tracks.
    subs: list of (path, lang, title). Set burn to a subtitle path to produce an MP4 with burned subs instead."""
    cut = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{dur:.3f}"] if dur else [])
    if burn:
        enc = ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21"] if NVENC else ["-c:v", "libx264", "-crf", "20", "-preset", "medium"]
        sub_path = str(burn).replace("\\", "/").replace(":", "\\:")
        _run(["ffmpeg", "-v", "error", "-y", *cut, "-i", str(src), "-i", str(dub_wav), "-map", "0:v:0", "-map", "1:a",
              "-vf", f"subtitles='{sub_path}',format=yuv420p", *enc, "-c:a", "aac", "-b:a", "192k", "-shortest", *AI_TAGS, str(dst)])
        return
    args = ["ffmpeg", "-v", "error", "-y", *cut, "-i", str(src), "-i", str(dub_wav), "-i", str(orig_wav)]
    for p, _, _ in subs:
        args += ["-i", str(p)]
    args += ["-map", "0:v:0", "-map", "1:a", "-map", "2:a"]
    for i in range(len(subs)):
        args += ["-map", f"{i + 3}:s"]
    args += ["-c:v", "copy", "-c:a", "flac", "-c:s", "ass" if dst.suffix == ".mkv" else "mov_text",
             "-metadata:s:a:0", "language=eng", "-metadata:s:a:0", "title=English (DubDuo AI dub)",
             "-metadata:s:a:1", "language=jpn", "-metadata:s:a:1", "title=Japanese (original)",
             "-disposition:a:0", "default", "-disposition:a:1", "0"]
    args += AI_TAGS
    for i, (_, lang, title) in enumerate(subs):
        args += [f"-metadata:s:s:{i}", f"language={lang}", f"-metadata:s:s:{i}", f"title={title}"]
    _run(args + [str(dst)])


def ffmpeg_ok():
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
