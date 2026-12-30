"""A throw-away DubDuo home full of worst-case data, for the UI / API checks.

Real episodes are tame; the UI breaks on the extremes. So this builds projects with:
- the longest names seen in the wild (fansub file names with no spaces to break at)
- 19 characters, long names, AI suggestions with long evidence
- lines with every flag, long Japanese / English / notes / acting notes, many takes
- a whole-episode (24 min) timeline, a series with long cast notes and glossary
Media are generated with ffmpeg (a 60 s test pattern + tones), so nothing from the user is touched.

    python tests/fixture.py <home dir>      (scripts/check.py calls build())
"""
import hashlib
import json
import os
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

LONG_FILE = "【酷漫字幕组】咒术回战.Jujutsu.Kaisen.S02E16.BD1080P.x265.10bit.AAC.Japanese.CHS-JPN"
LONG_JA = "そうか…お前がそこまで言うなら、俺はもう何も言わねえよ。だがな、覚えておけ。呪術師ってのは、最後は一人で死ぬんだ"
LONG_EN = ("Fine… if that's how you feel, I won't say another word. But remember this: in the end, every sorcerer "
           "dies alone, and nobody—not even you, Satoru—gets to choose otherwise.")
NAMES = ["Satoru Gojo the Strongest Sorcerer", "Geto", "Yaga", "Mei Mei", "Utahime Iori", "Shoko", "Riko Amanai", "Misato Kuroi",
         "Toji Fushiguro", "角色 J", "角色 K", "角色 L", "Kiyotaka Ijichi", "角色 N", "Nanako", "Mimiko", "角色 Q", "角色 R", "店员"]
SECONDS = 60


CACHE = Path(__file__).resolve().parent.parent / ".cache" / "check_media"


def ff(*args):
    """ffmpeg, its last argument the file to write. The same recipe is encoded once and copied afterwards: every episode of
    the fixture has the same picture and sound, and encoding them each time took most of a check on a busy computer."""
    *recipe, out = args
    key = [f"{Path(a).name}:{hashlib.sha1(Path(a).read_bytes()).hexdigest()}" if i and recipe[i - 1] == "-i" and "=" not in a else a for i, a in enumerate(recipe)]
    kept = CACHE / (hashlib.sha1(json.dumps(key).encode()).hexdigest() + Path(out).suffix)
    if not kept.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        part = kept.with_name(f"{os.getpid()}_{kept.name}")
        subprocess.run(["ffmpeg", "-v", "error", "-y", *recipe, str(part)], check=True)
        os.replace(part, kept)
    shutil.copy(kept, out)


def media(dirpath, video=True):
    d = Path(dirpath)
    d.mkdir(parents=True, exist_ok=True)
    if video:
        ff("-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=12:duration={SECONDS}", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(d / "video.mp4"))
    ff("-f", "lavfi", "-i", f"sine=frequency=220:duration={SECONDS}:sample_rate=44100", "-af", "volume=0.3,tremolo=f=0.5:d=0.9", str(d / "vocals.wav"))
    ff("-f", "lavfi", "-i", f"anoisesrc=d={SECONDS}:c=pink:r=44100:a=0.05", str(d / "bgm.wav"))
    shutil.copy(d / "vocals.wav", d / "audio.wav")
    for n in ("audio", "vocals", "bgm"):
        ff("-i", str(d / f"{n}.wav"), "-c:a", "aac", "-b:a", "64k", str(d / f"{n}.m4a"))
    shutil.copy(d / "audio.m4a", d / "dub.m4a")  # the dub track of episodes that went through 合成音轨


def build(home):
    home = Path(home)
    if home.exists():
        shutil.rmtree(home)
    (home / "workspace").mkdir(parents=True)
    data = home / "data"  # the data folder (paths.data): a project's folder each, with its voice library
    (home / "workspace" / "settings.json").write_text(json.dumps({"llm_ok": False, "data_dir": str(data)}), encoding="utf-8")
    # what earlier tasks used (usage.py): a long name, a failed task, one with tokens and rented cards, more than ten
    now, long_name = time.time(), "进击的巨人 S4 (2020.12) [Spade][BDrip][1080p] 第 30 集 最终章 完结篇 特别加长版"
    row = lambda i, kind, name, status, llm, cloud: json.dumps({"at": round(now - 7300 * (i + 1)), "seconds": 40 + 700 * (i % 3), "kind": kind, "pid": "", "name": name, "minutes": 24, "status": status,
        "llm": [{"step": s, "model": m, "prompt": a, "completion": b, "calls": c} for s, m, a, b, c in llm], "cloud": [{"step": w, "gpu": g, "seconds": s, "usd": u} for w, g, s, u in cloud]}, ensure_ascii=False) + "\n"
    (home / "workspace" / "usage.jsonl").write_text("".join(reversed([
        row(0, "auto", long_name, "done", [("script", "gemma4:31b-cloud", 182000, 41000, 14), ("translate", "gemma4:31b-cloud", 1264000, 98000, 41)], [("prepare", "L4", 420, 0.09), ("transcribe", "L4", 300, 0.07), ("voice", "L4", 1680, 0.37)]),
        row(1, "voice", "第 2 集", "error", [], [("voice", "H100", 377, 0.41)]),
        *[row(i, "retranslate", "第 2 集", "stopped" if i == 4 else "done", [("", "deepseek/deepseek-chat-v3.2-exp:free", 3100, 240, 1)], []) for i in range(2, 13)]])), encoding="utf-8")
    # real folders look like this: spaces, full-width and ASCII brackets, parentheses (which break an unquoted CSS url())
    src_dir = home / "videos" / "进击的巨人 S4 (2020.12)" / "[Spade][BDrip][1080p][简日双语] it's 100% (test)"
    src_dir.mkdir(parents=True)
    # the "source video" the new-project flow opens: long fansub-style name, with a sidecar subtitle
    ff("-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=12:duration={SECONDS}", "-f", "lavfi", "-i", f"sine=frequency=330:duration={SECONDS}",
       "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(src_dir / f"{LONG_FILE}.mp4"))
    (src_dir / f"{LONG_FILE}.ass").write_text("[Script Info]\n", encoding="utf-8")

    os.environ["DUBDUO_HOME"] = str(home)
    for m in [m for m in sys.modules if m.startswith("dubduo")]:
        del sys.modules[m]
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from dubduo import exports, paths
    from dubduo import series as series_mod
    from dubduo.project import PALETTE, Character, Project, Segment, Take

    s = series_mod.create("咒术回战 Jujutsu Kaisen 第二季 怀玉·玉折 / 涩谷事变（超长作品名测试）",
                          context="长设定。" * 40, honorifics="keep")
    s.cast = [{"name": n, "ja": "五条悟" * 3, "notes": "自称「僕」，轻佻自信，爱开玩笑，说话拖长音，经常用反问句挑衅对方。" * 2} for n in NAMES[:14]]
    s.glossary = [{"src": f"領域展開{i}", "tgt": f"Domain Expansion: Unlimited Void {i}", "note": "招式名，官方英文版译法" * 2} for i in range(30)]
    s.save()

    def project(pid, name, duration, n_lines, n_chars, series_id="", episode="", rich=True):
        p = Project(id=pid, name=name, source=str(src_dir / f"{LONG_FILE}.mp4"), clip_dur=duration, duration=duration,
                    stage="voiced", series_id=series_id, episode=episode, created_with="")
        media(p.dir)
        for k in range(n_chars):
            nm = NAMES[k % len(NAMES)]
            src = "ai" if k % 4 == 0 else "user" if k % 4 == 1 else "library" if k % 4 == 2 else ""
            p.characters.append(Character(id=f"c{k}", name=nm, color=PALETTE[k % len(PALETTE)], name_source=src,
                                          name_evidence="被#B在第12行称为“悟”，且自称“オレ”，说话狂妄，讨论力量与责任，符合五条悟性格。" * (2 if k % 3 == 0 else 1),
                                          ai_name="Kento Nanami（可能和 Satoru Gojo the Strongest Sorcerer 是同一人）" if src == "" else "",
                                          library_id="v1" if k % 5 == 0 else ""))
        step = duration / n_lines
        for i in range(n_lines):
            a = i * step
            seg = Segment(id=f"s{i}", start=round(a, 2), end=round(a + step * 0.8, 2), speaker=f"c{i % n_chars}",
                          src=LONG_JA if i % 3 == 0 else "なにか?", tgt=LONG_EN if i % 3 == 0 else "Something?",
                          note="Corrected 樹齢 (tree age) to 呪霊 (cursed spirit) based on context; pun on 五条/五女 kept as Gojo." if i % 4 == 0 else "",
                          ref="Official: " + LONG_EN if i % 5 == 0 else "", locked=i % 9 == 0, speaker_confirmed=i % 2 == 0,
                          flags=["asr_low", "speaker_guess", "glossary", "misread", "emo_flat", "overflow"] if (rich and i % 3 == 0) else [],
                          direction={"emotion": ["angry", "playful", "neutral", "sad", "fear", "smug"][i % 6], "intensity": i % 4,
                                     "delivery": ["shout", "normal", "whisper", "sobbing"][i % 4], "to": "Satoru Gojo the Strongest Sorcerer",
                                     "note": "强忍怒气、压低声音、最后一个字突然爆发出来" if i % 2 == 0 else "", "by": "ai",
                                     "speaker_hint": "Toji Fushiguro" if i % 7 == 0 else ""},
                          prosody={"pitch": 30.0 + i % 5, "range": 4.0, "bright": 0.5, "loud": -20.0},
                          emotion={"level": round(math.sin(i / 5) * 2.5, 2), "shape": [0.6, -0.5, 0.2], "res": [0.6, -0.5, 0.2],
                                   "peaks": [[0.6, 2.0, 1.2, "なし"]], "hold": 0.5 if i % 4 == 0 else 0.1, "breaks": i % 7 == 0, "end": -14.0,
                                   "breath": 0.4, "rate": 1.4, "turn": 2.6 if i % 11 == 0 else 0.3, "tension": round(math.sin(i / 9), 2)},
                          candidates=[{"en": LONG_EN, "note": "更口语，" * 10, "syllables": 44}, {"en": "Something?", "note": "", "syllables": 3}] if i == 0 else [])
            if rich and seg.src:
                for t in range(3 if i % 2 == 0 else 1):
                    tk = Take(id=f"t{i}_{t}", file=f"takes/s{i}_{t}.wav", text=seg.tgt, duration=step * (0.7 + 0.3 * t), mode="performance" if t % 2 == 0 else "timbre",
                              similarity=0.4 + 0.1 * t, speaker=seg.speaker, heard="something completely different " * 2, wer=0.6 if t == 0 else 0.1,
                              arousal=(-1.5 if t == 0 else 0.3), prosody={"pitch": 30.0, "range": 4.0, "bright": 0.5, "loud": -20},
                              ver="" if t == 0 else "0.2.0+abc1234")
                    seg.takes.append(tk)
                seg.take_id = seg.takes[-1].id
                seg.fit = {"start": seg.start, "window": step, "speed": 1.31 if i % 3 == 0 else 1.0, "overflow": 0.4 if i % 3 == 0 else 0,
                           "status": "overflow" if i % 3 == 0 else "ok", "take_dur": step, "orig_dur": seg.end - seg.start}
            p.segments.append(seg)
        if rich:  # line states from the line checks: lyrics, Japanese left in English, recovered, split, edited after voicing
            singer = Character(id="c_song", name="歌曲", color=PALETTE[3], dub=False, name_source="song")
            p.characters.append(singer)
            for i, s in enumerate(p.segments):
                if i in (4, 10):
                    s.flags, s.mode, s.speaker = ["song"], "original", singer.id
                elif i == 5:
                    s.tgt, s.flags = "Trade Riko for Kuroi-san.", s.flags + ["ja_left"]  # also differs from its take: needs re-voicing
                elif i == 7:
                    s.flags = s.flags + ["recovered", "speaker_guess"]
                elif i == 8:
                    s.flags = s.flags + ["split"]
                elif i == 11:  # dialogue under a song, with a lyric fragment cut out of the recognised text
                    s.flags, s.heard = s.flags + ["over_song", "lyrics_cut"], s.src + "。月は暗い、頭フライト、今日はどこにも行けず"
                elif i == 12:  # misheard, corrected from the subtitle burned into the picture; take not like the character
                    s.heard, s.src = "清掃隊のガキが同化を拒んだ時?天花様と戦うことになるかもしれないよ、それでもいいのかい", s.src
                    s.flags = s.flags + ["asr_screen", "voice_off"]
                elif i == 13:  # misheard, only a suggestion from context
                    s.guess, s.flags = "そんときは…同化はなし！天元様と戦うことになるかもしれないよ、ビビってんの？", s.flags + ["asr_guess"]
        (p.dir / "takes").mkdir(exist_ok=True)
        tone = p.dir / "takes" / "_tone.wav"
        ff("-f", "lavfi", "-i", "sine=frequency=440:duration=0.5:sample_rate=44100", str(tone))
        for seg in p.segments:
            for tk in seg.takes:
                shutil.copy(tone, p.dir / tk.file)
        # emotion curves of the originals (line panel chart): a rise to a peak, with a gap where the voice pauses
        import numpy as np
        x = np.linspace(-1, 1, 80)
        curve = np.stack([2.5 * np.exp(-((x - 0.6) / 0.3) ** 2) - 0.5, np.where(np.abs(x) < 0.9, x, np.nan), x * 0.8]).astype(np.float16)
        np.savez_compressed(p.dir / "curves.npz", **{s.id: curve for s in p.segments})
        p.glossary = [{"src": "呪霊", "tgt": "cursed spirit", "note": "长备注" * 20}]
        p.context = "本集备注" * 30
        p.vocab = [{"en": "pick on someone your own size", "zh": "欺负跟自己实力相当的人" * 3, "note": "用法说明" * 15, "seg": "s0"} for _ in range(12)]
        p.usage = {"prompt_tokens": 123456, "completion_tokens": 45678, "calls": 42}
        p.scene = "剧情摘要。" * 30
        p.runs = [{"stage": "auto", "ver": "0.1.0", "at": 1760000000}, {"stage": "script", "ver": "0.2.0+abc1234", "at": 1760500000}]
        out = exports.folder(p)  # the project's 导出 folder in the throw-away data folder
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"{name} [英文配音].mkv"
        f.write_bytes(b"x")
        p.exports = [{"kind": "mkv", "path": str(f), "at": __import__("time").time(), "sig": None}]
        p.save()
        return p


    now = time.time()
    ln = project("long_names_s1", LONG_FILE + "（全角括号）超长项目名测试", SECONDS, 60, 19, s.id, "S02E16")
    ln.mixed_at = ln.edited_at = now + 600  # every step done, then edited after the export: 需重新导出
    ln.created = now - 3 * 86400
    ln.save()
    ep = project("whole_episode_s2", "整集 24 分钟", 1440, 400, 8, s.id, "S02E17")
    ep.checked = {"recover": "0.3.0", "songs": "0.3.0", "split": "0.3.0"}  # went through the line checks
    # one voice was split into three characters, two of them unnamed: the overview offers to join them
    import numpy as np
    for c in ep.characters[5:7]:
        c.name, c.name_source, c.ai_name = f"角色 {c.name[0]}", "", ""
    ep.save()
    voice = np.eye(256)
    np.savez(ep.dir / "embeddings.npz", ids=np.array([x.id for x in ep.segments]),
             X=np.array([voice[0 if x.speaker in ("c0", "c5", "c6") else 1 + int(x.speaker[1:])] if x.speaker[1:].isdigit() else voice[99] for x in ep.segments]))
    from dubduo import versions
    alone = project("standalone_s3", "短", SECONDS, 3, 1, rich=False)
    for s_ in alone.segments:  # nothing from an older version here
        s_.tgt_ver = versions.VERSION
    alone.save()
    # one episode per home-card state
    for i in range(5):
        m = project(f"more_{i}", LONG_FILE.replace("16", str(20 + i)), SECONDS, 2, 1, s.id, f"S02E{20 + i}", rich=i == 4)
        m.created = now - (i + 1) * 3600 * 20
        if i == 0:  # the app was closed while it ran
            m.stage, m.running = "diarized", {"kind": "auto", "at": now - 7200}
        elif i == 1:  # the last run failed
            m.stage = "transcribed"
            m.failed = {"kind": "auto", "at": now - 600, "error": "LLMError: 翻译模型连接失败（HTTP 401：API Key 无效或已过期，请在设置中检查翻译服务的 API Key）"}
        elif i == 3:  # the video was moved away
            m.stage, m.source = "translated", str(src_dir / "已移走的视频.mkv")
            for s_ in m.segments:
                s_.tgt = ""
        elif i == 4:  # done and exported
            m.mixed_at, m.edited_at = now - 300, now - 400
        m.save()
        if i == 4:
            m.exports[0]["at"] = now - 200
            m.save()

    # voice library entries (with clips) for the series panel, in the project's own 声音库
    from dubduo import voicelib
    lib, ld = [], voicelib.folder(s.id)
    for k in range(4):
        vid = f"v{k}"
        (ld / vid).mkdir(parents=True)
        shutil.copy(Project.load("long_names_s1").dir / "vocals.wav", ld / vid / "a.wav")
        lib.append({"id": vid, "name": NAMES[k], "emb": [0.1] * 256, "n": 120, "episodes": ["long_names_s1", "whole_episode_s2"],
                    "refs": [{"file": "a.wav", "text": LONG_JA, "dur": 3.0, "ep": "x", "emotion": "angry", "prosody": {}, "sim": 0.8}] * 3})
    (ld / "characters.json").write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")
    # downloaded models for 设置 › 存储空间: one in use, one optional, one no longer used (long name)
    for mid in ("Qwen/Qwen3-TTS-12Hz-1.7B-Base", "Qwen/Qwen3-TTS-12Hz-0.6B-Base", "Wespeaker/wespeaker-voxceleb-gemini-DFresnet114-LM-very-long-name"):
        m = home / ".cache" / "hf" / "hub" / ("models--" + mid.replace("/", "--")) / "blobs"
        m.mkdir(parents=True)
        (m / "x").write_bytes(b"0" * 2 ** 20)
    info = {"home": str(home), "videos": str(src_dir), "series": s.id}
    (home / "fixture.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return info


if __name__ == "__main__":
    print(build(sys.argv[1]))
