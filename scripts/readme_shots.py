"""The pictures of the README (docs/images/): python scripts/readme_shots.py

A made-up series with a drawn picture and invented lines, opened in the real interface by the headless browser of the
checks, in a throw-away home. Nothing of the user's own projects is read.
"""
import math
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
OUT = ROOT / "docs" / "images"
CAST = [("Haru", "#e0795a"), ("Mio", "#4f8fe0"), ("Old Keeper", "#5fa777")]
LINES = [  # who, Japanese, English, emotion, strength, delivery
    (0, "ねえ、灯りが消えてる。", "Hey, the light's gone out.", "fear", 1, "normal"),
    (1, "そんなはずない。昨日はちゃんと点いてた。", "That can't be. It was burning just fine last night.", "surprise", 2, "normal"),
    (0, "船が戻ってくるまで、あと一時間しかないんだぞ！", "The boats are back in an hour. One hour!", "fear", 3, "shout"),
    (2, "騒ぐな。灯台は逃げやせん。", "Quiet down. A lighthouse isn't going anywhere.", "cold", 1, "normal"),
    (1, "でも、このままじゃ誰も港に入れないよ。", "But like this, nobody finds the harbor.", "sad", 2, "normal"),
    (2, "だから登るんだ。油を持ってこい。", "Which is why we climb. Fetch the oil.", "determined", 2, "normal"),
    (0, "……俺、高いところ苦手なんだけど。", "I'm... not great with heights.", "tender", 1, "whisper"),
    (1, "手、つないであげようか？", "Want me to hold your hand?", "playful", 1, "normal"),
    (0, "うるさい！行くぞ！", "Shut up! Let's go!", "angry", 3, "shout"),
    (2, "二百十三段だ。数えながら登れ。", "Two hundred and thirteen steps. Count them.", "neutral", 1, "normal"),
    (1, "見て、水平線の向こう。帆が見える。", "Look, past the horizon. I can see sails.", "happy", 3, "normal"),
    (0, "間に合った……点けるぞ、せーの！", "We made it... Lighting it. Ready, and!", "happy", 3, "shout"),
]
SEC = 48


def picture(path):
    """A lighthouse at dusk."""
    from PIL import Image, ImageDraw, ImageFilter
    w, h = 1280, 720
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    sky = [(24, 30, 66), (92, 62, 110), (214, 112, 92), (250, 190, 120)]
    for y in range(470):
        t = y / 470 * 3
        a, b, f = sky[int(t)], sky[min(3, int(t) + 1)], t - int(t)
        d.line((0, y, w, y), fill=tuple(int(p + (q - p) * f) for p, q in zip(a, b)))
    glow = Image.new("RGB", (w, h))
    ImageDraw.Draw(glow).ellipse((300, 360, 520, 580), fill=(255, 214, 150))
    im.paste(Image.blend(im, Image.new("RGB", (w, h), (255, 224, 170)), .8), mask=glow.convert("L").filter(ImageFilter.GaussianBlur(26)))
    d = ImageDraw.Draw(im)
    for y in range(470, h):
        t = (y - 470) / 250
        d.line((0, y, w, y), fill=(int(120 - 96 * t), int(78 - 50 * t), int(104 - 48 * t)))
    for k in range(60):
        y, x = 474 + k * 4, 410 + math.sin(k * 1.7) * (18 + k * 2.2)
        d.line((x - 70 + k * .6, y, x + 70 - k * .6, y), fill=(236, 168, 122), width=2)
    beam = Image.new("L", (w, h))
    ImageDraw.Draw(beam).polygon([(952, 190), (0, 40), (0, 260)], fill=120)
    im.paste((255, 236, 190), mask=beam.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(im)
    d.polygon([(720, h), (800, 560), (900, 500), (1060, 505), (1180, 580), (w, 610), (w, h)], fill=(20, 20, 38))
    d.polygon([(905, 510), (926, 226), (978, 226), (1000, 510)], fill=(232, 222, 214))
    for i in (0, 2):
        a, b = 280 + i * 56, 336 + i * 56
        e = lambda y: (y - 226) / 284
        d.polygon([(926 - 21 * e(a), a), (978 + 22 * e(a), a), (978 + 22 * e(b), b), (926 - 21 * e(b), b)], fill=(190, 72, 66))
    d.rectangle((916, 216, 988, 228), fill=(30, 28, 48))
    d.rectangle((930, 174, 974, 216), fill=(255, 238, 186))
    d.polygon([(922, 174), (952, 146), (982, 174)], fill=(150, 52, 54))
    for x, k in ((816, 1.0), (858, .92)):  # two people on the rock
        d.ellipse((x - 9 * k, 520 - 40 * k, x + 9 * k, 520 - 22 * k), fill=(12, 12, 26))
        d.polygon([(x - 11 * k, 560), (x - 8 * k, 520 - 20 * k), (x + 8 * k, 520 - 20 * k), (x + 11 * k, 560)], fill=(12, 12, 26))
    im.save(path)


def build(home):
    os.environ["DUBDUO_HOME"], os.environ["DUBDUO_CACHE"] = str(home), str(home / ".cache")
    (home / "workspace").mkdir(parents=True)
    import json
    (home / "workspace" / "settings.json").write_text(json.dumps({"llm_ok": True, "data_dir": str(home / "data")}), encoding="utf-8")
    import numpy as np
    import soundfile as sf
    from dubduo import series, versions
    from dubduo.project import Character, Project, Segment, Take
    picture(home / "still.png")
    ff = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
    src = home / "The Lamp on Gull Rock 01.mp4"
    ff("-loop", "1", "-t", str(SEC), "-r", "12", "-i", str(home / "still.png"), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(src))
    sr, step = 44100, SEC / len(LINES)
    t = np.arange(SEC * sr) / sr
    rng = np.random.default_rng(3)
    loud = np.zeros_like(t)
    for i, x in enumerate(LINES):  # syllables, louder for the stronger lines
        a, b = i * step + .25, i * step + step * .82
        m = (t >= a) & (t < b)
        loud[m] = (.10 + .13 * x[4]) * np.abs(np.sin((t[m] - a) * 13)) * np.sin((t[m] - a) / (b - a) * np.pi) ** .5
    voice, music = loud * rng.uniform(-1, 1, len(t)), .04 * np.sin(t * 2 * np.pi * 110) * (1 + np.sin(t * .8))
    s = series.create("The Lamp on Gull Rock", context="", honorifics="adapt")
    for n in range(1, 4):
        p = Project(id=f"ep{n}", name=["The light goes out", "Two hundred steps", "Sails"][n - 1], source=str(src), clip_dur=SEC, duration=SEC, stage="voiced",
                    series_id=s.id, episode=f"S01E0{n}", created_with=versions.stamp())
        d = p.dir
        (d / "takes").mkdir(parents=True)
        (d / "video.mp4").write_bytes(src.read_bytes())
        for name, x in (("vocals", voice), ("bgm", music), ("audio", voice + music)):
            sf.write(d / f"{name}.wav", x.astype(np.float32), sr)
            ff("-i", str(d / f"{name}.wav"), "-c:a", "aac", "-b:a", "64k", str(d / f"{name}.m4a"))
        (d / "dub.m4a").write_bytes((d / "audio.m4a").read_bytes())
        p.characters = [Character(id=f"c{k}", name=c, color=col, name_source="user") for k, (c, col) in enumerate(CAST)]
        for i, (who, ja, en, emo, lv, how) in enumerate(LINES):
            g = Segment(id=f"s{i}", start=round(i * step + .25, 2), end=round(i * step + step * .82, 2), speaker=f"c{who}", src=ja, tgt=en, speaker_confirmed=True, tgt_ver=versions.stamp(),
                        direction={"emotion": emo, "intensity": lv, "delivery": how, "to": "", "note": "", "by": "ai"}, emotion={"level": round(lv - 1.4, 2)})
            for k in range(2):
                f = f"takes/s{i}_{k}.wav"
                sf.write(d / f, voice[int(g.start * sr):int(g.end * sr)].astype(np.float32), sr)
                g.takes.append(Take(id=f"t{i}_{k}", file=f, text=en, duration=g.end - g.start, mode="performance", similarity=.62 + .03 * k, speaker=g.speaker, heard=en, wer=0.0, arousal=lv - 1.4, ver=versions.stamp()))
            g.take_id = g.takes[-1].id
            g.fit = {"start": g.start, "window": step, "speed": 1.0, "overflow": 0, "status": "ok", "take_dur": g.end - g.start, "orig_dur": g.end - g.start}
            p.segments.append(g)
        now = time.time()
        p.checked = {"recover": "9", "songs": "9", "split": "9"}
        p.mixed_at, p.edited_at, p.created = now - 100, now - 200, now - n * 7200
        if n == 3:
            p.stage = "translated"
        p.save()


def main():
    from cdp import Browser
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        home = Path(t) / "home"
        build(home)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", MODAL_CONFIG_PATH=str(home / "none.toml"), DUBDUO_CHECK_JOBS="")
        srv = subprocess.Popen([sys.executable, "-m", "dubduo", "serve", "--port", "8797"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        b, url = None, "http://127.0.0.1:8797"
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(url + "/api/settings", timeout=1)
                    break
                except OSError:
                    time.sleep(.3)
            b = Browser(1500, 940)
            b.goto(url + "/", 1.5)
            b.shot(str(OUT / "home.png"))
            b.js("document.querySelector('.settings-btn').click()")
            b.wait(1)
            b.shot(str(OUT / "styles.png"))
            b.goto(url + "/#p/ep1", 2.5)
            b.js("document.querySelectorAll('.line')[2].click()")
            b.wait(1.5)
            b.shot(str(OUT / "editor.png"))
        finally:
            if b:
                b.close()
            srv.kill()
            srv.wait()


if __name__ == "__main__":
    main()
