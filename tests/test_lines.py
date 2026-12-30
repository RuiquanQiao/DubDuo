"""Line-level checks on simulated inputs: missed speech, voice tails, song lyrics, two speakers in one
line, leftover Japanese in English, and quick exchanges in subtitles. Run: python tests/test_lines.py"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)

from dubduo import asr, mix, songs, subtitles, translate  # noqa: E402
from dubduo.media import SR  # noqa: E402
from dubduo.project import Character, Project, Segment, Take  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def tone(sec, f=220.0, amp=0.3):
    t = np.arange(int(sec * SR)) / SR
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)


def stem(parts):
    """[(start, end)] of voice in a 12 s dialogue stem, silence elsewhere."""
    x = np.zeros(12 * SR, dtype=np.float32)
    for a, b in parts:
        x[int(a * SR):int(b * SR)] = tone(b - a)[: int(b * SR) - int(a * SR)]
    return x


# ---- voice outside every line is found (the VAD missed a shout), covered voice is not
v = stem([(1.0, 2.0), (5.0, 7.5)])
seg = Segment(id="a", start=1.0, end=2.0, src="x")
runs = asr.uncovered(v, [seg])
check(len(runs) == 1 and abs(runs[0][0] - 5.0) < 0.1 and abs(runs[0][1] - 7.5) < 0.1, f"uncovered voice found: {runs}")
check(asr.uncovered(v, [seg, Segment(id="b", start=4.9, end=7.6, src="y")]) == [], "covered voice is not reported")
check(asr._union([(0, 1), (3, 4)], [(0.8, 1.5), (5, 6)]) == [(0, 1.5), (3, 4), (5, 6)], "speech regions are joined")

# ---- loudness completes the VAD without joining its lines: breathing between two sentences stays a pause,
# a long shout between two lines the VAD did hear becomes a line of its own, voice with no VAD at all is added
db = np.full(int(20 / asr.HOP), -80.0)
for a, b in [(1.0, 3.6), (5.0, 12.0), (14.0, 16.0)]:  # continuous voice (incl. the breath at 2.0–2.6)
    db[int(a / asr.HOP):int(b / asr.HOP)] = -20.0
vad = [(1.0, 2.0), (2.6, 3.6), (5.0, 5.6), (11.0, 12.0)]
got = asr._with_loudness(vad, db, -40.0)
check((1.0, 2.0) in got and (2.6, 3.6) in got, f"a breath between two lines does not join them: {got}")
check(any(abs(a - 5.9) < 0.05 and abs(b - 10.7) < 0.05 for a, b in got), f"a long shout between two lines is its own line: {got}")
check(any(abs(a - 14.0) < 0.05 and abs(b - 16.0) < 0.05 for a, b in got), f"voice the VAD missed entirely is added: {got}")

# ---- a dubbed line is muted until the voice stops; never into a line that keeps its original audio
p = Project(id="t", name="t", source="")
p.characters = [Character(id="c", name="A", color="#fff")]
take = Take(id="t1", file="x.wav", text="Hi", duration=1.0, mode="performance")
line = Segment(id="l", start=1.0, end=1.6, speaker="c", src="x", tgt="Hi", takes=[take], take_id="t1")
p.segments = [line]
v = stem([(1.0, 2.2)])  # the voice runs 0.6 s past the line's end
span = mix.mute_spans(p, v)["l"]
check(abs(span[1] - 2.2) < 0.1, f"tail of the voice is muted with the line: {span}")
p.segments = [line, Segment(id="k", start=1.9, end=2.5, speaker="c", src="…", mode="original")]
span = mix.mute_spans(p, v)["l"]
check(span[1] <= 1.9 + 1e-6, f"muting stops where a kept-original line starts: {span}")

# ---- the dub track is the original (stereo, every sample) except where a line is dubbed
import tempfile  # noqa: E402

import soundfile as sf  # noqa: E402

from dubduo import settings  # noqa: E402

with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / ".cache") as tmp:
    class P(Project):
        @property
        def dir(self):
            return Path(tmp)
    rng = np.random.default_rng(0)
    music = (0.1 * rng.standard_normal((6 * SR, 2))).astype(np.float32)  # wide stereo music
    voice = np.zeros((6 * SR, 2), dtype=np.float32)
    voice[SR:2 * SR] = tone(1.0)[:, None]
    sf.write(Path(tmp) / "audio.wav", music + voice, SR)
    sf.write(Path(tmp) / "vocals.wav", voice, SR)
    sf.write(Path(tmp) / "take.wav", tone(0.8, f=330), SR)
    p = P(id="t", name="t", source="")
    p.characters = [Character(id="c", name="A", color="#fff")]
    p.segments = [Segment(id="l", start=1.0, end=2.0, speaker="c", src="x", tgt="Hi", take_id="t1",
                          takes=[Take(id="t1", file="take.wav", text="Hi", duration=0.8, mode="performance")])]
    keep = settings.load
    settings.load = lambda: {**keep(), "watermark": False}
    mix.render(p, (music + voice).mean(1), None, Path(tmp) / "dub.wav")
    settings.load = keep
    out, _ = sf.read(Path(tmp) / "dub.wav", dtype="float32", always_2d=True)
    check(out.shape[1] == 2, "the dub track is stereo")
    check(np.abs(out[3 * SR:] - (music + voice)[3 * SR:]).max() < 1e-4, "outside the dubbed line the track is the original")
    rest = (out - music)[int(1.2 * SR):int(1.7 * SR)].mean(1)  # what is left on top of the music in the line
    spec = np.abs(np.fft.rfft(rest))
    at = lambda f: spec[int(round(f * len(rest) / SR))]
    check(at(330) > 20 * at(220), f"in the dubbed line the Japanese voice is replaced by the English take ({at(220):.1f} vs {at(330):.1f})")

    # ---- disk space: waste removed, stems converted to lossless FLAC, the dub track unchanged by it
    import json
    import os
    import time
    from dubduo import storage
    d = Path(tmp)
    (d / "takes").mkdir()
    sf.write(d / "takes" / "listed.wav", tone(0.5), SR)
    sf.write(d / "takes" / "orphan.wav", tone(0.5), SR)
    os.utime(d / "takes" / "orphan.wav", (time.time() - 2 * 86400,) * 2)
    sf.write(d / "takes" / "orphan_new.wav", tone(0.5), SR)  # may be a take being generated right now
    sf.write(d / "bgm.wav", music, SR)
    (d / "vocals.m4a").write_bytes(b"x")
    (d / "project.json").write_text(json.dumps({"segments": [{"takes": [{"file": "takes/listed.wav"}]}]}), encoding="utf-8")
    before = out.copy()
    storage.tidy(d)
    check((d / "audio.flac").exists() and (d / "vocals.flac").exists() and not (d / "audio.wav").exists() and not (d / "vocals.wav").exists(),
          "stems are kept as FLAC")
    check(not (d / "bgm.wav").exists() and (d / "bgm.peaks50.json").exists(), "the music stem is kept only as its waveform")
    check(not (d / "dub.wav").exists() and not (d / "vocals.m4a").exists(), "the export's temporary track and unused previews are removed")
    check((d / "takes" / "listed.wav").exists() and (d / "takes" / "orphan_new.wav").exists() and not (d / "takes" / "orphan.wav").exists(),
          "take files no longer listed are removed, recent ones and listed ones kept")
    settings.load = lambda: {**keep(), "watermark": False}
    mix.render(p, (music + voice).mean(1), None, d / "dub.wav")
    settings.load = keep
    after, _ = sf.read(d / "dub.wav", dtype="float32", always_2d=True)
    check(np.abs(after - before).max() < 1e-4, f"the dub track is the same from FLAC stems ({np.abs(after - before).max():.2e})")

# ---- song lyrics: gaps inside a song are filled, clearly spoken lines are vetoed, sound-only fallback
def sung_line(i, start, steady=0.8, notes=1.8, dur=4.0):
    return Segment(id=f"s{i}", start=start, end=start + dur, src="歌", prosody={"steady": steady, "notes": notes})


p = Project(id="t", name="t", source="")
p.segments = [sung_line(i, 60 + 5 * i) for i in range(6)] + [Segment(id="talk", start=100, end=103, src="話", prosody={"steady": 0.4, "notes": 0.3})]
check(songs.by_sound(sorted(p.segments, key=lambda s: s.start)) == {f"s{i}" for i in range(6)}, "a run of melodic lines is a song without a language model")
check(songs._spoken(p.find("talk")) and not songs._spoken(p.find("s1")), "steadiness separates speech from singing")
orig = songs.ask
songs.ask = lambda project, segs: ({"s0", "s1", "s3", "s4", "s5", "talk"}, {})  # the model skipped s2 and wrongly took the speech
got, _ = songs.detect(p)
songs.ask = orig
check("s2" in got and "talk" not in got, f"song gap filled, spoken line vetoed: {sorted(got)}")
# the ending played early under the last scene: a melodic line repeating its lyrics is the song; speech is not
p.segments += [Segment(id="early", start=20, end=24, src="朱に月は暗い、アタマフライ", prosody={"steady": 0.75, "notes": 1.5}),
               Segment(id="said", start=30, end=33, src="月は暗いね", prosody={"steady": 0.4, "notes": 0.2})]
p.find("s3").src = "首筋に月は暗い。頭ふらいと"
songs.ask = lambda project, segs: ({"s0", "s1", "s2", "s3", "s4", "s5"}, {})
got, _ = songs.detect(p)
songs.ask = orig
check("early" in got and "said" not in got, f"a melodic line repeating lyrics is the song played early: {sorted(got)}")
p.segments = [s for s in p.segments if s.id not in ("early", "said")]
check(songs._within("いいんでしょうか", "いいんでしょうか、観光なんて。月は暗い") and not songs._within("別の言葉", "いいんでしょうか"),
      "a mixed line keeps only its own spoken words")
p.segments[0].flags.append("not_song")
n = songs.mark(p, got)
c = songs.character(p)
check(n == 5 and not c.dub and p.find("s0").mode != "original" and p.find("s1").mode == "original" and p.find("s1").speaker == c.id,
      "song lines keep the original singing; the user's 'not a song' is respected")
songs.unmark(p.find("s1"), "c")
check(not songs.is_song(p.find("s1")) and p.find("s1").mode == "" and "not_song" in p.find("s1").flags, "a song line can be turned back into dialogue")

# ---- Japanese left in English
for text, mode, want in [("Trade Riko for Kuroi-san.", "adapt", "Kuroi-san"), ("Gojo-sensei!", "adapt", "Gojo-sensei"),
                         ("Thanks, senpai.", "drop", "senpai"), ("Gojo-sensei!", "keep", ""), ("Miss Kuroi", "adapt", ""),
                         ("sensational", "adapt", ""), ("黒井さん", "keep", "黒")]:
    check(translate.leftover(text, mode) == want, f"leftover({text!r}, {mode}) = {translate.leftover(text, mode)!r}")

# ---- quick exchanges between two speakers share one subtitle; the dub still has two lines
p = Project(id="t", name="t", source="")
p.characters = [Character(id="a", name="A", color="#fff"), Character(id="b", name="B", color="#fff")]
p.segments = [Segment(id="1", start=1.0, end=2.0, speaker="a", tgt="Huh?"), Segment(id="2", start=2.1, end=3.0, speaker="b", tgt="Get down!"),
              Segment(id="3", start=8.0, end=12.0, speaker="a", tgt="A long line on its own."),
              Segment(id="4", start=13.0, end=14.0, speaker="b", tgt="...", mode="original"),
              Segment(id="5", start=20.0, end=24.0, speaker="b", tgt="Lyrics", flags=["song"])]
ev = subtitles.events(p, "tgt")
check(len(ev) == 2 and ev[0][2] == "- Huh?\\N- Get down!" and ev[1][2] == "A long line on its own.",
      f"exchange merged, breaths and lyrics left out of the English subtitles: {[e[2] for e in ev]}")

# ---- proofreading: a subtitle on screen holding two lines is split between them, never copied into both;
# corrections the picture confirms are applied, guesses from context are only suggestions
from dubduo import proofread, tts  # noqa: E402

p = Project(id="t", name="t", source="")
p.segments = [Segment(id=f"q{i}", start=10.0 * i, end=10.0 * i + 1.2, src=t) for i, t in
              enumerate(["清掃隊のガキが同化を拒んだ時?", "そン時は…", "どうかなし", "ふふ、いいのかい?", "天苗はこのまま交戦に連れていく"])]
lines, todo = p.segments, {"q0", "q2", "q4"}
check(proofread.groups(lines, todo) == [[0, 1, 2, 3, 4]], f"neighbouring suspicious lines are decided together: {proofread.groups(lines, todo)}")
check(proofread.groups(lines, {"q0"}) == [[0, 1]], "a run reaches one line past the suspicious one")
screen = {"q0": ["星浆体的小屁孩拒绝同化的时候吗", "星漿体のガキが", "同化を拒んだとき？"],
          "q2": ["那个时候并没有同化", "そんときは…", "同化はなし！"]}
got = proofread.verify(lines, todo, screen, {
    "q0": {"ja": "星漿体のガキが同化を拒んだとき？", "basis": "screen", "sure": True, "translation": "星浆体的小屁孩拒绝同化的时候吗"},
    "q1": {"ja": "そんときは…", "basis": "screen", "sure": True, "translation": ""},
    "q2": {"ja": "そんときは…同化はなし！", "basis": "screen", "sure": True, "translation": ""},      # took the neighbour's words too
    "q4": {"ja": "莉子はこのまま高専に連れていく", "basis": "screen", "sure": True, "translation": ""},  # not on screen: a guess
})
check(got.get("q0", {}).get("ja") == "星漿体のガキが同化を拒んだとき？", f"a correction read on screen is kept: {got.get('q0')}")
check("q2" not in got, "a line that takes over its neighbour's words is refused")
check(got.get("q4", {}).get("basis") == "context", f"a 'screen' correction not on screen is only a guess: {got.get('q4')}")
got = proofread.verify(lines, todo, screen, {"q2": {"ja": "同化はなし！", "basis": "screen", "sure": True, "translation": "并没有同化"},
                                             "q3": {"ja": "ふふ、いいのかい？", "basis": "context", "sure": True, "translation": ""},
                                             "q4": {"ja": "天内はこのまま高専に連れていく", "basis": "context", "sure": False, "translation": ""}})
check(set(got) == {"q2"}, f"guesses about lines nobody doubted, or unsure ones, are dropped: {sorted(got)}")
changed = proofread.apply(p, {"q2": {"ja": "同化はなし！", "basis": "screen", "translation": "并没有同化"},
                              "q4": {"ja": "天内はこのまま高専に連れていく", "basis": "context", "translation": ""}})
q2, q4 = p.find("q2"), p.find("q4")
check(q2.src == "同化はなし！" and q2.heard == "どうかなし" and "asr_screen" in q2.flags and q2.ref == "并没有同化",
      "a line corrected from the picture keeps what was heard and gets the on-screen translation as reference")
check(q4.src.startswith("天内") and q4.heard == "天苗はこのまま交戦に連れていく" and "asr_fixed" in q4.flags and not q4.guess and set(changed) == {"q2", "q4"},
      "a correction from context is applied, what was heard is kept for 还原")
# the translator's correction (translate.py "said") goes the same way; spacing or punctuation alone changes nothing
from dubduo.project import Segment  # noqa: E402
z = Segment(id="z", start=0, end=1, src="然后我是双飞的硕士")
check(proofread.correct(z, "然后我是双非的硕士") and z.src == "然后我是双非的硕士" and z.heard == "然后我是双飞的硕士" and "asr_fixed" in z.flags,
      "双飞 heard, 双非 meant: the original is corrected and what was heard kept")
check(not proofread.correct(z, "然后我是双非的硕士。"), "a correction that only adds punctuation changes nothing")

# ---- a take far longer than its words is a runaway (a word held as a long shout), whatever the line's length
nat, slack = tts._expected("who knows!")
check(max(1.2 * 1.3, nat, slack) < 2.0, f"'who knows!' may not run to 2.4 s: limit {max(1.2 * 1.3, nat, slack):.2f}")
check(max(3.0 * 1.3, *tts._expected("I already talked it over with Satoru, so it's fine.")) > 3.0, "a normal long line keeps room")

# ---- subtitle languages: Chinese names with ・ are not Japanese; a bilingual fansub is both
L = lambda *xs: [{"text": x} for x in xs]
check(subtitles.languages(L("山姆・威尔逊", "听听马文・盖伊的原声", "局长", "史蒂夫")) == ["zh"], "a Chinese file with a middle dot in names is Chinese")
check(set(subtitles.languages(L("何かに使えるかもしれない", "也许能派上用场", "そんな!", "怎么会"))) == {"ja", "zh"}, "a bilingual fansub holds both languages")
check(subtitles.languages(L("Who knows?", "In that case...", "Satoru.")) == ["en"], "English subtitles are English")

# ---- reference subtitles in the dub language are the dub script; other languages are only a reference
p = Project(id="t", name="t", source="")
check(translate._same_language(p, [{"reference_translation": "Who knows?"}]) and not translate._same_language(p, [{"reference_translation": "那个时候并没有同化"}]),
      "English reference subtitles are used as the line of an English dub, Chinese ones only for meaning")
p.tgt_lang = "zh"
check(translate._same_language(p, [{"reference_translation": "那个时候并没有同化"}]) and not translate._same_language(p, [{"reference_translation": "Who knows?"}]),
      "Chinese reference subtitles are the line of a Chinese dub")

# ---- any language into any language (langs.py)
from dubduo import langs  # noqa: E402

check(Project.from_json({"id": "t", "name": "t", "source": "", "src_lang": "Japanese", "tgt_lang": "English"}).src_lang == "ja",
      "episodes from before language choice read as Japanese → English")
check(langs.syllables("我们今天来聊聊秋招", "zh") == 9 and langs.syllables("Hello there, my friend", "en") == 5,
      "a Chinese line is counted in characters, an English one in syllables")
check(translate.leftover("我是双非硕士", "adapt", "zh", "en") == "我" and translate.leftover("I'm a master's student", "adapt", "zh", "en") == "",
      "Chinese left in an English dub is caught")
check(translate.leftover("我是双非硕士", "adapt", "zh", "ja") == "", "a Japanese dub of a Chinese video may use kanji")
check(translate.leftover("黒井さんに会った", "adapt", "ja", "zh") == "さ", "kana left in a Chinese dub of a Japanese video is caught")
check(translate.leftover("Trade Riko for Kuroi-san.", "adapt", "zh", "en") == "", "honorific rules only apply to Japanese videos")
check(subtitles.languages(L("안녕하세요", "감사합니다", "뭐라고?")) == ["ko"], "Korean subtitles are Korean")
check(subtitles.pick.__defaults__ == ("ja", "en"), "subtitle choice defaults stay Japanese → English for the command line")

# ---- emotion curves: a voice rising to a shout at the end reads as building up, stressed at the end;
# the scene smoother marks a sudden outburst after calm lines as a turning point
from dubduo import emotion  # noqa: E402

t_ = np.arange(int(1.5 * SR)) / SR
f0 = 180 * 2 ** ((t_ / 1.5) ** 2 * 10 / 12)                     # pitch rises 10 semitones, mostly at the end
amp = 0.05 + 0.3 * (t_ / 1.5) ** 2                               # and gets louder
sig = (amp * np.sin(2 * np.pi * np.cumsum(f0) / SR)).astype(np.float32)
calm = (0.1 * np.sin(2 * np.pi * 180 * t_)).astype(np.float32)
fr = emotion.measure(sig)
base = emotion.baseline([emotion.raw(emotion.measure(calm))] * 3)
e = emotion.encode(fr, base, "同化はなし")
check(e is not None and e["shape"][0] > 0.3 and e["level"] > 0, f"a voice rising to a shout builds up: {e and (e['level'], e['shape'])}")
top = max(e["peaks"], key=lambda x: x[2]) if e and e["peaks"] else None
check(top is not None and top[0] > 0.3 and "し" in top[3], f"the stress is found at the end, on its characters: {top}")
check("builds up" in emotion.describe(e), f"described in words: {emotion.describe(e)}")
xs, slope, nu = emotion.smooth([0, 3, 6, 9, 12, 15], [0.0, 0.1, -0.1, 0.0, 2.5, 2.3])
check(nu[4] > 2 and abs(nu[2]) < 1 and xs[5] > xs[1], f"an outburst after calm lines is a turning point: {np.round(nu, 2)}")
xs, _, nu = emotion.smooth([0, 3, 100], [0.0, 0.0, 2.5])
check(abs(nu[2]) < 1.5, f"after a long gap (new scene) a different level is not a surprise: {np.round(nu, 2)}")
check(emotion.sentence_type("いいのかい?") == "q" and emotion.sentence_type("同化はなし！") == "s", "questions are told from statements")

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
