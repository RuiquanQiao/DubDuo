"""With 设置 › 处理位置 on 云端 this computer measures nothing itself (2026-12-30: the search for heads in the picture kept all its
processor cores busy although the cloud was chosen), and a soundtrack separated in pieces is one soundtrack again.
The cloud is a stand-in: no account, no network. Run: python tests/test_analysis.py"""
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from dubduo import analysis, cloud, control, diarize, emotion, media, mouth, paths, prosody, settings, songs, voiceprint, watermark  # noqa: E402
from dubduo.media import SR  # noqa: E402
from dubduo.project import Project, Segment  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


rng = np.random.default_rng(1)
t = np.arange(SR * 3) / SR
voice = (0.3 * np.sin(2 * np.pi * 220 * t * (1 + 0.02 * np.sin(5 * t)))).astype(np.float32)

# ---- everything measured goes through one door
settings.save({"compute": {"where": "cloud"}})
sent = []
ANSWER = {"voiceprint": np.ones(4) / 2, "prosody": {"pitch": 1.0, "steady": 0.1, "notes": 0.0}, "emotion": None, "mark": None, "heads": [1, 0], "read": ["字幕"], "speech": None}


def away(what, clips, sr, batch, progress=None):
    sent.append((what, len(clips), sr))
    return [np.zeros(len(c), np.float32) if what in ("mark", "speech") else ANSWER[what] for c in clips]


real_tools, real_one, cloud.tools = cloud.tools, analysis._one, away
analysis._one = lambda what, *a: check(False, f"{what} was measured on this computer")
segs = [Segment(id=f"s{i}", start=i, end=i + 0.9, src="あ") for i in range(3)]
p = Project(id="x", name="x", source="x.mkv", segments=segs)
check(set(diarize.embed_segments(voice, segs)) == {"s0", "s1", "s2"} and sent[-1] == ("voiceprint", 3, 16000), "voiceprints of all lines in one request, at the rate they are measured at")
songs.measure(p, voice)
check(segs[1].prosody.get("pitch") == 1.0 and sent[-1] == ("prosody", 3, 16000), "delivery of all lines in one request")
long = np.tile(voice, 25) * np.linspace(0.5, 1, len(voice) * 25, dtype=np.float32)
watermark.apply(long, SR)
check(sent[-1] == ("mark", 3, 16000), f"watermark: 75 s in three parts, {sent[-1]}")
n = len(sent)
watermark.apply(long, SR)
check(sent[n:] == [], "the same sound again, as in an export after the dub track: nothing sent")
part = long.copy()
part[-SR:] *= 0.5
watermark.apply(part, SR)
check(sent[n:] == [("mark", 1, 16000)], f"one line changed: only its half minute is sent, {sent[n:]}")
real_copy, media.small_copy = media.small_copy, lambda *a: [b"one", b"two"]
check(mouth.analyze("v.mp4", duration=240)["faces"] == [1, 0, 1, 0], "heads on screen: the parts of the video one after the other")
media.small_copy = real_copy
cloud.tools, analysis._one = real_tools, real_one

settings.save({"compute": {"where": "local"}})
f = prosody.features(voice)
check(f and abs(f["pitch"] - 24) < 1, "on this computer the same call measures here")
check(emotion.measure(voice) is not None and analysis.run("voiceprint", []) == [], "nothing to measure: nothing asked")

# ---- a small copy of a video in parts, in order and complete
with tempfile.TemporaryDirectory(dir=paths.CACHE) as d:
    v = Path(d) / "v.mp4"
    media._run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=24:d=10", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(v)])
    parts = media.small_copy(v, 3, 640, 360, 10, part=5)
    mouth.detect = lambda rgb: [1]
    n = [len(mouth.heads(x)) for x in parts]
    check(len(parts) == 2 and sum(n) == 30, f"10 s at 3 pictures a second in two parts: {n}")

# ---- the separation in pieces
check(len(cloud.pieces(SR * 60, SR)) == 1 and len(cloud.pieces(SR * 720, SR)) == 6 and cloud.pieces(SR * 7200, SR)[-1][1] == SR * 7200, "one piece per two minutes, at most six")
cloud.PIECE = 5
with tempfile.TemporaryDirectory(dir=paths.CACHE) as d:
    d = Path(d)
    n = SR * 21
    music = 0.05 * rng.standard_normal((n, 2)).astype(np.float32)
    speech = np.stack([np.sin(2 * np.pi * 300 * np.arange(n) / SR)] * 2, 1).astype(np.float32) * np.linspace(0.2, 0.93, n, dtype=np.float32)[:, None]
    speech[-SR // 2:] = 0
    sf.write(str(d / "audio.flac"), np.clip(speech + music, -1, 1), SR, subtype="PCM_24")
    edges = cloud.pieces(n, SR)

    def one(fn, data, model, overlap, gpu=""):
        """audio-separator: finds the sine, and lowers the whole piece when it is louder than 0.9"""
        x, _ = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
        a = next(a for a in (max(e[0] - cloud.MARGIN * SR, 0) for e in edges) if np.abs(np.clip(speech + music, -1, 1)[a:a + 2000] - x[:2000]).max() < 1e-3)
        y = speech[a:a + len(x)]
        b = io.BytesIO()
        sf.write(b, y * min(1, 0.9 / np.abs(y).max()), SR, format="FLAC", subtype="PCM_24")
        return {"vocals.flac": b.getvalue()}
    cloud.ensure, cloud._function, cloud._call = lambda say=None: None, lambda name: name, one
    cloud.separate(d / "audio.flac", d, "m", 2)
    from dubduo import separate
    got = sf.read(str(d / "vocals.flac"), dtype="float32")[0] * separate.scale(d)
    worst = float(np.abs(got - speech).max())
    check(len(got) == n and worst < 0.02, f"{len(edges)} pieces, each lowered by its own factor, are one voice track again (largest error {worst:.4f})")
    check((d / "bgm.peaks50.json").exists() and not list(d.glob("*.part*")), "the music's waveform is there, no half-written files")

    begun = []
    cloud.separate(d / "audio.flac", d, "m", 2, first=lambda: begun.append(1))
    check(begun == [1], "the next step's machines are asked for once, when the first piece is back")

# ---- several calls at once
check(cloud.side_by_side([lambda i=i: i for i in range(12)], 3) == list(range(12)), "answers in the order of the questions")


def bad():
    raise cloud.CloudError("no credit")


def slow():
    control.sleep(30)


try:
    cloud.side_by_side([slow, bad, slow])
    check(False, "a failure must be reported")
except cloud.CloudError as e:
    check(str(e) == "no credit", "one that fails ends the others and gives its reason")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
