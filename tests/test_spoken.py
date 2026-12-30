"""What the voice model reads, and how loud the voice is subtracted.

- spoken.py: lines with digits or symbols go to the language model in one call and come back written out;
  lines without them are not sent; without a usable reply an English line is written out by rule, never left with digits.
- separate.scale: a dialogue stem written quieter than the voice in the soundtrack (audio-separator lowers
  peaks above 0.9) is measured back to its true level, and never raised above it.
Run: python tests/test_spoken.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from dubduo import llm, separate, spoken  # noqa: E402
from dubduo.project import Project, Segment  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


calls = []


def fake_chat(messages, **k):
    import json
    lines = json.loads(messages[0]["content"])["lines"]
    calls.append(lines)
    said = {"Class of 2025.": "Class of twenty twenty-five.", "Only 12k.": "Only 12 K."}
    return {"lines": [{"n": x["n"], "spoken": said.get(x["text"], "")} for x in lines]}


llm.chat = fake_chat
spoken.series.context = lambda p: ""
p = Project(id="t", name="t", source="", tgt_lang="en")
segs = [Segment(id=f"s{i}", start=i, end=i + 1, src=src, tgt=tgt) for i, (src, tgt) in
        enumerate([("2025届", "Class of 2025."), ("你好", "Hello."), ("12k", "Only 12k.")])]
spoken.prepare(p, [(s, s.tgt) for s in segs])
check([x["text"] for x in calls[0]] == ["Class of 2025.", "Only 12k."], "only lines with digits are sent, in one call")
check(calls[0][0]["original"] == "2025届", "the original line goes with it")
check(spoken.say(p, segs[0], segs[0].tgt) == "Class of twenty twenty-five.", "a year comes back written out")
check(spoken.say(p, segs[1], segs[1].tgt) == "Hello.", "a line without digits is read as written")
check(len(calls) == 2 and [x["text"] for x in calls[1]] == ["Only 12k."], "a line whose reply still has digits is asked for once more")
check(spoken.say(p, segs[2], segs[2].tgt) == "Only twelve k.", "and then written out by rule")
n = len(calls)
spoken.say(p, segs[0], segs[0].tgt)
check(len(calls) == n, "a line written out once is not asked again")


def boom(*a, **k):
    raise llm.LLMError("offline")


llm.chat = boom
for text, want in [("In 1999.", "In nineteen ninety-nine."), ("50%? 40%?", "fifty percent? forty percent?"), ("1,000 or 2,000 problems", "one thousand or two thousand problems"),
                   ("HOT100 on July 11th", "HOT one hundred on July eleventh"), ("$20k in 2025", "twenty k dollars in twenty twenty-five"), ("The 22nd, 3.5 times", "The twenty-second, three point five times"),
                   ("Class of '26 & 700+", "Class of 'twenty-six and seven hundred plus"), ("the 1990s", "the nineteen nineties")]:
    got = spoken.say(p, segs[0], text)
    check(got == want, f"no language model: {text!r} is read {got!r}")
q = Project(id="q", name="q", source="", tgt_lang="fr")
check(spoken.say(q, segs[0], "En 1999.") == "En 1999.", "no language model and no rules for the language: left as written (the overview offers to voice it again)")

with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    rng = np.random.default_rng(0)
    sr = 44100
    voice = (rng.standard_normal((sr * 20, 2)) * 0.2).astype(np.float32)
    music = (rng.standard_normal((sr * 20, 2)) * 0.05).astype(np.float32)
    sf.write(d / "audio.flac", voice + music, sr)
    sf.write(d / "vocals.flac", voice / 1.128, sr)
    k = separate.scale(d)
    check(abs(k - 1.128) < 0.01, f"a lowered stem is measured back (1.128 → {k})")
    check((d / "vocals.scale.json").exists(), "the factor is kept next to the stem")
    sf.write(d / "vocals.flac", voice * 1.05, sr)
    check(separate.scale(d) == 1.0, "a newer stem is measured again, and never turned down")

print("\n" + ("all passed" if not fails else f"{len(fails)} failed"))
sys.exit(1 if fails else 0)
