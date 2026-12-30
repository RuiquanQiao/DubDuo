"""Who is speaking, merging characters, and misread takes.

- diarize.one_person: one person talking for 40 minutes is one character, whatever the short lines sound like;
  two people stay two.
- merging: several characters at once; lines that were only undecided between two halves of a person are settled.
- pipeline.listen_back: a misread take is voiced again and the better one is selected.
Run: python tests/test_speakers.py"""
import home  # noqa: F401  (a throw-away home, before dubduo)
import numpy as np
from fastapi.testclient import TestClient

from dubduo import diarize, pipeline, qc, server
from dubduo.project import Character, Project, Segment, Take

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


rng = np.random.default_rng(3)
unit = lambda v: v / np.linalg.norm(v)
person = [unit(rng.standard_normal(256)) for _ in range(3)]
short = unit(rng.standard_normal(256))   # what very short lines have in common, whoever speaks


def lines(who, n, seconds, own=None):
    """Voiceprints as measured on real speech: the shorter the line, the less of the speaker is in it."""
    out = []
    for d in seconds * np.exp(rng.normal(0, 0.25, n)):
        mine = own or min(d / 3, 1.0)
        # one voice drifts over an episode: two moods of it
        mood = unit(person[who] + 0.45 * unit(rng.standard_normal(256)))
        out.append((unit(mine * mood + (1 - mine) * 1.1 * short + 0.045 * rng.standard_normal(256)), d, who))
    return out


def grouped(rows):
    X, d, who = (np.array(x) for x in zip(*rows))
    lab, conf = diarize.assign_labels(X, d)
    return lab, conf, d, who


one = lines(0, 300, 3.2) + lines(0, 60, 0.6) + lines(0, 34, 0.7) + lines(0, 6, 1.4, own=0.2)  # a few longer ones, mumbled
lab, conf, d, who = grouped(one)
check(len(set(lab)) == 1, f"one person is one character: {np.bincount(lab)}")
check((conf >= diarize.LOW_CONF).all(), "and none of the lines is in doubt")
two = lines(0, 80, 3) + lines(1, 80, 3) + lines(2, 30, 2.5)
lab, conf, d, who = grouped(two)
check(len(set(lab)) == 3 and all(len(set(lab[who == w])) == 1 for w in range(3)), f"three people stay three: {np.bincount(lab)}")
X = np.array([r[0] for r in one])
joined = diarize.one_person(X, np.array([r[1] for r in one]), np.array(["a"] * 250 + ["b"] * 50 + ["c"] * 60 + ["d"] * 40, dtype=object))
check(set(joined) == {"a"}, "groups made by an earlier version are recognised as one person")

# ---- merging
c = TestClient(server.app)
p = Project(id="solo", name="solo", source="", tgt_lang="en", stage="voiced")
p.characters = [Character(id=k, name=n, color="#888888", name_source=s) for k, n, s in [("a", "主讲人", "ai"), ("b", "角色 B", ""), ("c", "角色 C", ""), ("d", "角色 D", "")]]
p.characters[1].ai_name = "主讲人（可能与 主讲人 为同一角色）"
t = 0.0
for i, (e, sec, _) in enumerate(one):
    k = "a" if i < 250 else "b" if i < 300 else "c" if i < 360 else "d"
    p.segments.append(Segment(id=f"s{i}", start=t, end=t + float(sec), speaker=k, src="x", tgt="Hello there, my friend.", flags=["speaker_guess"] if i % 2 else []))
    t += float(sec) + 0.1
p.save()
np.savez(p.dir / "embeddings.npz", ids=np.array([s.id for s in p.segments]), X=X)
check(pipeline.same_person(p) == [["a", "b", "c", "d"]] and not pipeline.merge_suggestions(p), f"offered as one step, not as six pairs: {pipeline.same_person(p)}")
p.characters[1].name_source, p.characters[1].name = "user", "来宾"
check(all("b" not in g[1:] for g in pipeline.same_person(p)), "a character the user named is never offered away")
r = c.post("/api/projects/solo/characters/b/merge", json={"into": "a", "also": ["c", "d"]})
q = Project.load("solo")
check(r.status_code == 200 and [x.id for x in q.characters] == ["a"] and {s.speaker for s in q.segments} == {"a"}, "several characters merge in one step")
check(not any("speaker_guess" in s.flags for s in q.segments), "no line is left in doubt between one person and themselves")
check(c.post("/api/projects/solo/characters/a/merge", json={"into": "gone"}).status_code == 404 and len(Project.load("solo").segments) == len(one), "merging into a character that is gone changes nothing")

# ---- listening back
q.segments = q.segments[:3]
for s in q.segments:
    s.takes, s.take_id = [Take(id=f"old_{s.id}", file="x.wav", text=s.tgt, duration=1.0, mode="timbre")], f"old_{s.id}"
q.save()
wer_of = {"old_s0": 0.0, "old_s1": 0.8, "old_s2": 0.5, "new1_s1": 0.1, "new1_s2": 0.9, "new2_s2": 0.7}
voiced = []


def fake_voice(p, job, only=None, check=True, **k):
    voiced.append(sorted(only))

    def fn(fresh):
        for s in fresh.segments:
            if s.id in only:
                n = Take(id=f"new{len(voiced)}_{s.id}", file="x.wav", text=s.tgt, duration=1.0, mode="timbre")
                s.takes.append(n)
                s.take_id = n.id
    pipeline.update(p.id, fn)


real = pipeline.stage_voice, qc.listen
pipeline.stage_voice = fake_voice
qc.listen = lambda p, segs, progress=None: {s.id: (s.take_id, "…", wer_of[s.take_id]) for s in segs}


class Quiet:
    def say(self, *a):
        pass
    count = part = say
    each = pipeline.Job.each


pipeline.listen_back("solo", Quiet())
pipeline.stage_voice, qc.listen = real
q = Project.load("solo")
check(voiced == [["s1", "s2"], ["s2"]], f"only misread lines are voiced again, twice at most: {voiced}")
check([s.take_id for s in q.segments] == ["old_s0", "new1_s1", "old_s2"], f"the take closest to its text is selected: {[s.take_id for s in q.segments]}")
check([("misread" in s.flags) for s in q.segments] == [False, False, True], "what still reads wrong keeps its label")

print(f"{len(fails)} failed" if fails else "all passed")
raise SystemExit(bool(fails))
