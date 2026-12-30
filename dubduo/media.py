"""ffmpeg helpers. All paths are passed as Windows-friendly absolute paths."""
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

from . import paths

SR = 44100  # working sample rate for all audio stems


def _run(args, progress=None, dur=0.0):
    """ffmpeg / ffprobe. Inside a job the user may stop it: the process is killed (control.py).
    progress(share): called as ffmpeg reports how far into the `dur` seconds it is."""
    from . import control
    if progress and dur > 0:
        proc = subprocess.Popen([args[0], "-progress", "pipe:1", "-nostats", *args[1:]], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        err = []
        t = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
        t.start()
        try:
            for line in proc.stdout:  # every half second
                key, _, v = line.partition("=")
                if key == "out_time_us" and v.strip().isdigit():
                    progress(min(int(v) / 1e6 / dur, 1.0))
                control.check(pause=False)
        except BaseException:
            proc.kill()
            raise
        finally:
            proc.wait()
            t.join(5)
        r = subprocess.CompletedProcess(args, proc.returncode, "", "".join(err))
    elif not control.current():
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    else:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        out = {}
        t = threading.Thread(target=lambda: out.update(zip(("stdout", "stderr"), proc.communicate())), daemon=True)
        t.start()
        try:
            control.wait(t)
        except control.Stopped:
            proc.kill()
            t.join(5)
            raise
        r = subprocess.CompletedProcess(args, proc.returncode, out.get("stdout", ""), out.get("stderr", ""))
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(map(str, args[:6]))} …\n{r.stderr[-1500:]}")
    return r.stdout


def part(dst):
    """Where to write `dst` until it is complete ('video.part.mp4': ffmpeg picks the format from the extension)."""
    dst = Path(dst)
    return dst.with_name(f"{dst.stem}.part{dst.suffix}")


def _run_to(args, dst, progress=None, dur=0.0):
    """Run ffmpeg writing to a temporary file, then move it into place. Stages decide "already done" by
    a file existing, so a half-written file (window closed, crash) must never get the final name."""
    tmp = part(dst)
    try:
        _run(args + [str(tmp)], progress, dur)
        paths.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def write_atomic(path, data: bytes):
    tmp = part(path)
    tmp.write_bytes(data)
    paths.replace(tmp, path)


TEXT_SUBS = ("ass", "ssa", "subrip", "srt", "mov_text", "webvtt", "text")  # picture subtitles (PGS, DVD) carry no text


def probe(path):
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=index,codec_type,codec_name:stream_tags=language,title",
                "-show_chapters", "-of", "json", str(path)])
    d = json.loads(out)
    streams = d.get("streams", [])
    return {
        "duration": float(d.get("format", {}).get("duration", 0) or 0),
        "audio": [s for s in streams if s["codec_type"] == "audio"],
        "subtitles": [
            {"index": s["index"], "lang": s.get("tags", {}).get("language", ""), "title": s.get("tags", {}).get("title", ""), "codec": s.get("codec_name"),
             "text": s.get("codec_name") in TEXT_SUBS}
            for s in streams if s["codec_type"] == "subtitle"
        ],
        "chapters": [{"start": float(c.get("start_time", 0)), "end": float(c.get("end_time", 0)), "title": c.get("tags", {}).get("title", "")}
                     for c in d.get("chapters", [])],
    }


# ---------------------------------------------------------------- clip picker (reads the source directly)

def _bytes(args):
    r = subprocess.run(args, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr.decode('utf-8', 'replace')[-500:]}")
    return r.stdout


def _cached(kind, src, *key, ext):
    import hashlib
    from .paths import CACHE
    st = Path(src).stat()
    h = hashlib.sha1(f"{src}|{st.st_size}|{st.st_mtime}|{key}".encode()).hexdigest()[:20]
    d = CACHE / "preview" / kind
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{h}.{ext}"


def frame(src, t, width=320):
    """One JPEG frame at t seconds (fast keyframe seek), cached."""
    f = _cached("frame", src, round(t, 1), width, ext="jpg")
    if not f.exists():
        data = _bytes(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.2f}", "-i", str(src), "-frames:v", "1",
                       "-vf", f"scale={width}:-2", "-q:v", "5", "-f", "image2", "-c:v", "mjpeg", "pipe:1"])
        write_atomic(f, data)
        return data
    return f.read_bytes()


def subtitle_band(src, t, share=0.3, width=1280):
    """PNG of the bottom `share` of the frame at t seconds (where subtitles sit), scaled for reading (not cached)."""
    return _bytes(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.2f}", "-i", str(src), "-frames:v", "1",
                   "-vf", f"crop=iw:ih*{share}:0:ih*{1 - share},scale={width}:-2", "-f", "image2", "-c:v", "png", "pipe:1"])


def snippet(src, t, dur=6.0, stream=0):
    """A few seconds of the source's audio as WAV (to listen where a range starts / ends)."""
    return _bytes(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.2f}", "-t", f"{dur:.2f}", "-i", str(src), "-map", f"0:a:{stream}",
                   "-ac", "1", "-ar", "22050", "-f", "wav", "pipe:1"])


def envelope(src, stream=0, per_sec=2):
    """Loudness of the whole source, per_sec values per second (0–255), cached. Shows where people talk."""
    f = _cached("env", src, stream, per_sec, ext="json")
    if not f.exists():
        sr = 8000
        raw = _bytes(["ffmpeg", "-v", "error", "-i", str(src), "-map", f"0:a:{stream}", "-ac", "1", "-ar", str(sr), "-f", "s16le", "pipe:1"])
        x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
        hop = sr // per_sec
        n = len(x) // hop
        env = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1))
        env = (np.clip(env / (np.percentile(env, 99) + 1e-9), 0, 1) * 255).astype(int).tolist()
        write_atomic(f, json.dumps({"per_sec": per_sec, "peaks": env}).encode())
    return json.loads(f.read_text())


_nvenc = None


def nvenc():
    """Whether this ffmpeg has the NVIDIA encoder. Asked the first time a video is encoded, not at start-up (it ran
    ffmpeg on every start, 2026-11-10), and remembered on disk for the same ffmpeg file."""
    global _nvenc
    if _nvenc is not None:
        return _nvenc
    from .paths import CACHE
    exe = shutil.which("ffmpeg")
    if not exe:
        return False
    st = Path(exe).stat()
    key, memo = f"{exe}|{st.st_size}|{st.st_mtime_ns}", CACHE / "nvenc.json"
    try:
        d = json.loads(memo.read_text(encoding="utf-8"))
        if d.get("ffmpeg") == key:
            _nvenc = bool(d["nvenc"])
            return _nvenc
    except (OSError, ValueError, KeyError):
        pass
    try:
        _nvenc = "h264_nvenc" in _run(["ffmpeg", "-hide_banner", "-encoders"])
    except Exception:
        return False
    try:
        write_atomic(memo, json.dumps({"ffmpeg": key, "nvenc": _nvenc}).encode())
    except OSError:
        pass
    return _nvenc


def make_proxy(src, dst, start=0.0, dur=0.0, height=720, progress=None):
    """Browser-playable H.264 copy of the video (no audio; audio is played from separate stems)."""
    cut = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{dur:.3f}"] if dur else [])
    hw = nvenc()
    enc = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "26"] if hw else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24"]
    head = ["ffmpeg", "-v", "error", "-y", "-hwaccel", "auto", *cut, "-i", str(src), "-map", "0:v:0", "-an", "-sn", "-vf", f"scale=-2:{height},format=yuv420p"]
    tail = ["-g", "48", "-movflags", "+faststart"]
    try:
        _run_to(head + enc + tail, dst, progress, dur)
    except RuntimeError:
        if not hw:
            raise
        _run_to(head + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24"] + tail, dst, progress, dur)


def small_copy(src, fps, w, h, duration, part=120):
    """[bytes] of a silent miniature of the video, one per `part` seconds, for finding heads (mouth.py)."""
    import tempfile
    n = max(round(duration / part), 1)
    enc = ["-c:v", "h264_nvenc", "-preset", "p1", "-cq", "30", "-forced-idr", "1"] if nvenc() else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"]
    with tempfile.TemporaryDirectory(dir=Path(src).parent) as d:
        cut = f"expr:gte(t,n_forced*{duration / n:.6f})"
        head = ["ffmpeg", "-v", "error", "-y", "-hwaccel", "auto", "-i", str(src), "-an", "-vf", f"fps={fps},scale={w}:{h},format=yuv420p"]
        tail = ["-force_key_frames", cut, "-f", "segment", "-segment_time", f"{duration / n:.6f}", "-reset_timestamps", "1", str(Path(d) / "%03d.mp4")]
        try:
            _run(head + enc + tail)
        except RuntimeError:
            _run(head + ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"] + tail)
        return [f.read_bytes() for f in sorted(Path(d).glob("*.mp4"))]


def extract_audio(src, dst, start=0.0, dur=0.0, stream=0):
    cut = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{dur:.3f}"] if dur else [])
    _run_to(["ffmpeg", "-v", "error", "-y", *cut, "-i", str(src), "-map", f"0:a:{stream}", "-ac", "2", "-ar", str(SR)], dst)


def extract_subtitle(src, index, dst):
    _run_to(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", f"0:{index}"], dst)


def to_m4a(wav, dst):
    _run_to(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-c:a", "aac", "-b:a", "160k"], dst)


def stem(d, name):
    """An episode's working audio ("audio" = the original soundtrack, "vocals" = separated voices):
    <name>.flac (lossless, about half the size), or <name>.wav in episodes made before FLAC.
    The .flac path when neither exists yet."""
    f = Path(d) / f"{name}.flac"
    w = Path(d) / f"{name}.wav"
    return w if not f.exists() and w.exists() else f


def peaks(f, per_sec=50, cache=None):
    """Waveform envelope for the timeline (0–255 per bucket), cached as JSON next to the audio. The cache
    outlives the audio: the music stem is only kept as this envelope."""
    cache = Path(cache or Path(f).with_name(f"{Path(f).stem}.peaks{per_sec}.json"))
    if cache.exists() and (not Path(f).exists() or cache.stat().st_mtime >= Path(f).stat().st_mtime):
        return cache.read_text()
    x = read_mono(f)
    hop = SR // per_sec
    n = len(x) // hop
    env = np.abs(x[: n * hop]).reshape(n, hop).max(axis=1)
    env = (env / (env.max() + 1e-9) * 255).astype(int).tolist()
    data = json.dumps({"per_sec": per_sec, "peaks": env})
    write_atomic(cache, data.encode())
    return data


def read_mono(path, sr=SR):
    x, file_sr = sf.read(str(path), dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if file_sr != sr:
        import librosa
        x = librosa.resample(x, orig_sr=file_sr, target_sr=sr)
    return x


def write(path, x, sr=SR):
    tmp = part(path)
    sf.write(str(tmp), np.asarray(x, dtype=np.float32), sr)
    paths.replace(tmp, path)


# Disclosure in the file itself, next to the inaudible AudioSeal watermark in the audio.
def _ai_tags(lang="en"):
    from . import langs
    return ["-metadata", f"comment={langs.name(lang).split(' ')[0]} dub generated with AI voice cloning (DubDuo)", "-metadata", "encoded_by=DubDuo"]



def mux_final(src, start, dur, dub_wav, orig_stream, subs, dst, burn=None, langs=("en", "ja"), progress=None):
    """MKV: original video + dub track (default) + original-language track + subtitle tracks.
    langs: (dub language, source language) codes. The video and the original track are copied from the source as they are (no quality lost, no larger
    than the source); the dub is AAC 256 kbps. orig_stream: the source's audio stream number.
    subs: list of (path, lang, title). Set burn to a subtitle path to produce an MP4 with burned subs instead."""
    cut = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{dur:.3f}"] if dur else [])
    if burn:
        enc = ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21"] if nvenc() else ["-c:v", "libx264", "-crf", "20", "-preset", "medium"]
        sub_path = str(burn).replace("\\", "/").replace(":", "\\:")
        _run_to(["ffmpeg", "-v", "error", "-y", *cut, "-i", str(src), "-i", str(dub_wav), "-map", "0:v:0", "-map", "1:a",
                 "-vf", f"subtitles='{sub_path}',format=yuv420p", *enc, "-c:a", "aac", "-b:a", "192k", "-shortest", *_ai_tags(langs[0])], dst, progress, dur)
        return
    from . import langs as L
    args = ["ffmpeg", "-v", "error", "-y", *cut, "-i", str(src), "-i", str(dub_wav)]
    for p, _, _ in subs:
        args += ["-i", str(p)]
    args += ["-map", "0:v:0", "-map", "1:a", "-map", f"0:a:{orig_stream}"]
    for i in range(len(subs)):
        args += ["-map", f"{i + 2}:s"]
    args += ["-c:v", "copy", "-c:a:0", "aac", "-b:a:0", "256k", "-c:a:1", "copy", "-c:s", "ass" if dst.suffix == ".mkv" else "mov_text",
             "-metadata:s:a:0", f"language={L.iso3(langs[0])}", "-metadata:s:a:0", f"title={L.name(langs[0]).split(' ')[0]} (DubDuo AI dub)",
             "-metadata:s:a:1", f"language={L.iso3(langs[1])}", "-metadata:s:a:1", f"title={L.name(langs[1]).split(' ')[0]} (original)",
             "-disposition:a:0", "default", "-disposition:a:1", "0"]
    args += _ai_tags(langs[0])
    for i, (_, lang, title) in enumerate(subs):
        args += [f"-metadata:s:s:{i}", f"language={lang}", f"-metadata:s:s:{i}", f"title={title}"]
    _run_to(args, dst, progress, dur)


def ffmpeg_ok():
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
