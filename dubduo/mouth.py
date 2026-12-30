"""Is anybody on screen while a line is spoken?

A line during which NO head is on screen cannot have a visible mouth, so it is treated as off-screen and may run longer.
Everything else keeps the strict on-screen rules. (Whether a mouth moves was measured too until 2026-12-30: too weak a
signal to drive timing, AUC 0.72 on JJK S2 and 0.63 on the AoT finale, and nothing used it.)

A small silent copy of the preview video (3 pictures a second, 640 wide) is searched for anime heads, also seen from the
side or cut off by the frame (deepghs detector, YOLOv8s, MIT). A picture that is almost the one before is not searched
again: anime holds its drawings. Result: mouth.json next to the project, {"fps", "faces": [heads per picture]}.
"""
import json
import subprocess

import numpy as np

FPS = 3
W, H = 640, 360
STILL = 1.5          # mean change of the picture (0–255, shrunk to 64×36) up to which it is the same drawing
REPO, FILE, THRESH = "deepghs/anime_head_detection", "head_detect_v1.6_s/model.onnx", 0.381  # the F1-optimal threshold published with it
_session = None


def _detector():
    global _session
    if _session is None:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        prov = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
        _session = ort.InferenceSession(hf_hub_download(REPO, FILE), providers=prov)
    return _session


def detect(rgb):
    """Heads in one RGB frame → [(x0, y0, x1, y1, score)] in pixel coords."""
    h, w = rgb.shape[:2]
    s = 640 / max(h, w)
    nh, nw = int(round(h * s)), int(round(w * s))
    import cv2
    img = np.full((640, 640, 3), 114, np.uint8)
    img[:nh, :nw] = cv2.resize(rgb, (nw, nh))
    x = img.transpose(2, 0, 1)[None].astype(np.float32) / 255
    out = _detector().run(None, {"images": x})[0][0]  # (5, anchors): cx, cy, w, h, score
    out = out.T if out.shape[0] == 5 else out
    out = out[out[:, 4] > THRESH]
    if not len(out):
        return []
    boxes = np.stack([out[:, 0] - out[:, 2] / 2, out[:, 1] - out[:, 3] / 2, out[:, 0] + out[:, 2] / 2, out[:, 1] + out[:, 3] / 2], 1) / s
    xywh = [[float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])] for b in boxes]
    keep = cv2.dnn.NMSBoxes(xywh, out[:, 4].tolist(), THRESH, 0.5)
    return [(*boxes[i].tolist(), float(out[i, 4])) for i in np.array(keep).reshape(-1)]


def heads(video):
    """bytes of a small copy (media.small_copy) → heads on screen in each of its pictures."""
    import os
    import tempfile

    import cv2

    from . import control
    fd, name = tempfile.mkstemp(suffix=".mp4")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(video)
        raw = subprocess.Popen(["ffmpeg", "-v", "error", "-i", name, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out, last = [], None
        try:
            while len(buf := raw.stdout.read(W * H * 3)) == W * H * 3:
                control.check()
                rgb = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
                tiny = cv2.resize(rgb, (64, 36), interpolation=cv2.INTER_AREA).astype(np.int16)
                if last is not None and np.abs(tiny - last).mean() <= STILL:
                    out.append(out[-1])
                    continue
                out.append(len(detect(rgb)))
                last = tiny
        finally:
            raw.kill()
            raw.wait()
        return out
    finally:
        os.unlink(name)


def analyze(video, progress=None, duration=0.0):
    from . import analysis, media
    parts = media.small_copy(video, FPS, W, H, duration)
    return {"fps": FPS, "faces": [n for part in analysis.run("heads", parts, progress=progress) for n in part]}


_cache = {}


def load(project):
    f = project.dir / "mouth.json"
    if not f.exists():
        return None
    key = (str(f), f.stat().st_mtime)
    if key not in _cache:
        _cache.clear()
        _cache[key] = json.loads(f.read_text())
    return _cache[key]


def save(project, track):
    from .media import write_atomic
    write_atomic(project.dir / "mouth.json", json.dumps(track).encode())


NO_FACE = 0.15  # share of the line's frames with a head on screen below which the line counts as off screen


def annotate(project):
    """Set seg.auto_offscreen from the mouth track (no-op for projects without one)."""
    track = load(project)
    if not track:
        return
    for s in project.segments:
        s.auto_offscreen = line_stats(track, s.start, s.end)["face"] < NO_FACE


def line_stats(track, start, end):
    """The share of the line's pictures with a head on screen."""
    fps = track["fps"]
    i, j = int(start * fps), max(int(end * fps), int(start * fps) + 1)
    fc = np.array(track["faces"][i:j])
    return {"face": round(float((fc > 0).mean()), 2) if len(fc) else 0.0}
