"""Mouth track: is the speaker's mouth on screen, and is it moving?

Generative lip sync is out (real-face models paint photoreal lips onto 2D art). What the timing fit
needs is much simpler: for each line, "is a mouth flapping on screen right now?". Anime mouths are
2–3 drawings swapped on 2s/3s, so pixel change inside the lower part of a face box is a strong signal.

1. Decode the proxy video at 12 fps, 1280 px wide.
2. Every 3rd frame detect anime faces (for the mouth crop) and heads (presence: also catches profiles
   and heads cut off by the frame edge); deepghs detectors, YOLOv8s, MIT. Boxes are carried between.
3. Mouth activity = share of clearly changed pixels in the lower-middle of each face minus the same
   in its upper half (so camera pans and whole-face motion don't count), max over faces.

Measured (poc/mouth_variants.py, lines vs. silent gaps): AUC 0.72 on JJK S2, 0.63 on the AoT finale.
That is too weak to drive timing on its own (speakers are often off screen or tiny), so it is used
in the safe direction only: a line during which NO face is on screen cannot have a visible mouth,
so it is treated as off-screen and may run longer. Everything else keeps the strict on-screen rules.
Result is cached as mouth.json next to the project.
"""
import json
import subprocess

import numpy as np

from . import control

FPS = 12
W = 1280
DETECT_EVERY = 4   # detection runs at 3 fps; boxes are reused in between
# (repo, file, F1-optimal threshold published with the model); both MIT
DETECTORS = {
    "face": ("deepghs/anime_face_detection", "face_detect_v1.4_s/model.onnx", 0.307),  # tight box → mouth crop
    "head": ("deepghs/anime_head_detection", "head_detect_v1.6_s/model.onnx", 0.381),  # also finds profiles / cut-off heads → presence
}
_sessions = {}


def _detector(kind):
    if kind not in _sessions:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        repo, file, _ = DETECTORS[kind]
        prov = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
        _sessions[kind] = ort.InferenceSession(hf_hub_download(repo, file), providers=prov)
    return _sessions[kind]


def detect(rgb, kind="face"):
    """Faces (or heads) in one RGB frame → [(x0, y0, x1, y1, score)] in pixel coords."""
    THRESH = DETECTORS[kind][2]
    h, w = rgb.shape[:2]
    s = 640 / max(h, w)
    nh, nw = int(round(h * s)), int(round(w * s))
    import cv2
    img = np.full((640, 640, 3), 114, np.uint8)
    img[:nh, :nw] = cv2.resize(rgb, (nw, nh))
    x = img.transpose(2, 0, 1)[None].astype(np.float32) / 255
    out = _detector(kind).run(None, {"images": x})[0][0]  # (5, anchors): cx, cy, w, h, score
    out = out.T if out.shape[0] == 5 else out
    out = out[out[:, 4] > THRESH]
    if not len(out):
        return []
    boxes = np.stack([out[:, 0] - out[:, 2] / 2, out[:, 1] - out[:, 3] / 2, out[:, 0] + out[:, 2] / 2, out[:, 1] + out[:, 3] / 2], 1) / s
    xywh = [[float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])] for b in boxes]
    keep = cv2.dnn.NMSBoxes(xywh, out[:, 4].tolist(), THRESH, 0.5)
    return [(*boxes[i].tolist(), float(out[i, 4])) for i in np.array(keep).reshape(-1)]


def _frames(path):
    """Yields RGB frames at FPS, W px wide."""
    import shutil
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(path)],
                           capture_output=True, text=True)
    st = json.loads(probe.stdout)["streams"][0]
    h = int(round(st["height"] * W / st["width"] / 2) * 2)
    proc = subprocess.Popen([shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={FPS},scale={W}:{h}",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    n = W * h * 3
    while True:
        buf = proc.stdout.read(n)
        if len(buf) < n:
            break
        yield np.frombuffer(buf, np.uint8).reshape(h, W, 3)
    proc.wait()


def _crop(gray, box, part):
    x0, y0, x1, y1 = box
    fw, fh = x1 - x0, y1 - y0
    if part == "mouth":   # lower-middle of the face box
        a, b, c, d = x0 + fw * 0.2, y0 + fh * 0.55, x1 - fw * 0.2, y1
    else:                 # upper half (eyes/hair): reference for whole-face motion
        a, b, c, d = x0 + fw * 0.1, y0, x1 - fw * 0.1, y0 + fh * 0.5
    H, Wd = gray.shape
    a, c = int(max(a, 0)), int(min(c, Wd))
    b, d = int(max(b, 0)), int(min(d, H))
    if c - a < 4 or d - b < 4:
        return None
    return gray[b:d, a:c].astype(np.int16)


def analyze(video, progress=None, duration=None):
    """Returns {"fps", "activity": [per frame 0..1], "faces": [heads on screen per frame]}."""
    import cv2
    act, faces = [], []
    boxes, heads, prev_gray = [], 0, None
    total = int((duration or 0) * FPS) or None
    for i, rgb in enumerate(_frames(video)):
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        cut = prev_gray is not None and float(np.mean(cv2.absdiff(cv2.resize(gray, (64, 36)), cv2.resize(prev_gray, (64, 36))))) > 28
        if i % DETECT_EVERY == 0 or cut:
            boxes = [b[:4] for b in detect(rgb, "face") if (b[2] - b[0]) * (b[3] - b[1]) > 1600]
            heads = max(len(boxes), len(detect(rgb, "head")))
        a = 0.0
        if prev_gray is not None and not cut:
            for b in boxes:
                m0, m1 = _crop(prev_gray, b, "mouth"), _crop(gray, b, "mouth")
                u0, u1 = _crop(prev_gray, b, "upper"), _crop(gray, b, "upper")
                if m0 is None or u0 is None:
                    continue
                # share of mouth-area pixels that changed clearly, minus the same for the upper face
                dm, du = (np.abs(m1 - m0) > 20).mean(), (np.abs(u1 - u0) > 20).mean()
                a = max(a, float(np.clip((dm - du) * 4, 0, 1)))
        act.append(round(a, 3))
        faces.append(heads)
        prev_gray = gray
        if progress and total and i % 60 == 0:
            progress(min(i / total, 1.0))
        if i % 30 == 0:
            control.check()  # a helper thread of the job: it pauses and stops with it
    return {"fps": FPS, "activity": act, "faces": faces}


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
    """Mouth evidence for one line: share of frames with a face, mean activity, and the time the
    mouth stops moving (relative to line start) if it does so before the line ends."""
    fps = track["fps"]
    i, j = int(start * fps), max(int(end * fps), int(start * fps) + 1)
    act = np.array(track["activity"][i:j])
    fc = np.array(track["faces"][i:j])
    if not len(act):
        return {"face": 0.0, "act": 0.0}
    moving = np.where(act > 0.08)[0]
    return {"face": round(float((fc > 0).mean()), 2), "act": round(float(act.mean()), 3),
            "last_move": round(float((moving[-1] + 1) / fps), 2) if len(moving) else None}
