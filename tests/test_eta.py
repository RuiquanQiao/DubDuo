"""The time left (eta.Clock), on simulated jobs and on a recorded one. Run: python tests/test_eta.py

1. Steps that only report a fraction: a machine slower than the defaults throughout, and one with a single slow step.
2. A recorded cloud run: 250 lines, seven machines side by side, the first line back after 144 s, then in bursts. The
   estimate has to follow what is finished, and must not grow while nothing comes back for a few seconds.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
from dubduo import eta, pipeline  # noqa: E402
from dubduo.eta import Clock  # noqa: E402

bad = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        bad.append(what)


def simulate(plan, real):
    """plan / real: seconds per step. Returns [(t, true remaining, estimate)]."""
    c, steps = Clock(), [(str(i), e) for i, e in enumerate(plan)]
    total, out, t = sum(real), [], 0.0
    for i, r in enumerate(real):
        c.enter()
        for k in range(1, 41):
            now = t + r * k / 40
            c.fraction(k / 40, now=1000.0 + now)
            out.append((now, total - now, c.remaining(steps, i, 1000.0, 1000.0 + t, now=1000.0 + now)))
        t += r
    return out


def judge(name, trace, tol, after):
    off = max(abs(e - true) / true for t, true, e in trace if t > after and true > 120)
    check(off <= tol, f"{name}: at most {off:.0%} off (allowed {tol:.0%})")
    check(all(e2 <= e1 + 0.01 for (_, _, e1), (_, _, e2) in zip(trace, trace[1:])), f"{name}: the time left never grows")


plan = [300, 100, 150, 450]
judge("first run, everything 2x slower", simulate(plan, [2 * x for x in plan]), 0.65, after=300)
judge("first run, first step 3x slower", simulate(plan, [900, 100, 150, 450]), 0.65, after=300)
judge("learned, ±20 % per step", simulate(plan, [360, 80, 170, 400]), 0.25, after=100)

# ---- the recorded run: (seconds since the start, lines finished), every tenth line and the pauses between
VOICED = [(144.2, 1), (147.6, 10), (152.1, 20), (162.0, 30), (175.6, 40), (182.4, 50), (184.3, 60), (192.9, 70), (200.1, 80), (209.5, 88),
          (213.2, 100), (222.3, 110), (231.6, 117), (234.1, 126), (245.0, 136), (246.8, 146), (252.5, 147), (255.3, 148), (263.0, 149), (270.3, 158),
          (272.3, 167), (278.4, 171), (287.6, 178), (288.5, 183), (294.5, 184), (297.6, 195), (303.4, 209), (309.4, 211), (318.2, 222), (325.7, 233),
          (333.8, 237), (338.0, 243), (344.4, 246), (349.8, 250)]
HEARD = [(376, 64), (382, 128), (389, 192), (395, 250)]
END = 449.0


def replay(steps, setup, poll=1.5, stop=END):
    c, out, seen = Clock(), [], 0
    c.enter(setup)
    c.count(0, 250, now=1000.0)
    at, step, step_at = 0.0, 0, 0.0
    marks = [(t, 0, n) for t, n in VOICED] + [(t, 1, n) for t, n in HEARD] + [(396, 2, 0)]
    while at < stop:
        while seen < len(marks) and marks[seen][0] <= at:
            t, s, n = marks[seen]
            seen += 1
            if s != step:
                c.enter(20 if s == 1 else 0)
                step, step_at = s, t if s == 2 else 350.0
                if s == 1:
                    c.count(0, 250, now=1350.0)
            if s < 2:
                c.count(n, 250, now=1000.0 + t)
        rest = c.remaining(steps, step, 1000.0, 1000.0 + step_at, now=1000.0 + at)
        out.append((at, stop - at, rest, c.state, c.shown))
        at += poll
    return out


steps = [("voice", 120 + 0.85 * 250), ("qc", 50.0), ("fix", 45.0)]
run = replay(steps, 120)
print("\n".join(f"  {t:5.0f}s  truth {a:4.0f}s  estimate {e:4.0f}s  {s}  {p:.0%}" for t, a, e, s, p in run[::20]))
off = max(abs(e - a) for t, a, e, _, _ in run)
check(off <= 60, f"recorded run: never more than {off:.0f} s off in 449 s")
check(all(b[2] <= a[2] + 0.01 for a, b in zip(run, run[1:])), "recorded run: the time left never grows")
stuck = max(j - i for i in range(len(run)) for j in range(i, len(run)) if run[i][2] - run[j][2] < 5 and run[i][2] > 10) * 1.5
check(stuck <= 40, f"recorded run: it never stands still for more than {stuck:.0f} s")
check(all(b[4] >= a[4] for a, b in zip(run, run[1:])), "the bar never goes back")
often = {round(t): e for t, _, e, _, _ in replay(steps, 120, poll=0.5)}
check(max(abs(often[round(t)] - e) for t, _, e, _, _ in run if round(t) in often) < 8, "how often it is looked at does not matter")

# ---- a start that takes much longer than usual is said, not counted down to nothing
c = Clock()
c.enter(60)
c.count(0, 100, now=1000.0)
rest = [c.remaining([("voice", 160.0)], 0, 1000.0, 1000.0, now=1000.0 + t) for t in range(0, 300, 2)]
check(c.state == "late" and rest[-1] > 80, f"machines that do not come: reported as late, {rest[-1]:.0f} s still shown for the 100 lines")
# ---- machines that stop answering in the middle
c = Clock()
c.enter(5)
for n in range(1, 51):
    c.count(n, 100, now=1000.0 + 5 + n)
c.remaining([("voice", 105.0)], 0, 1000.0, 1000.0, now=1056.0)
check(c.state == "measured", "lines coming in: the time left is measured")
c.remaining([("voice", 105.0)], 0, 1000.0, 1000.0, now=1100.0)
check(c.state == "late", "no line for 45 s where one came every second: reported as late")

# ---- pieces are learned: the next run is planned from this one
eta.learn_lines("voice", 144.2, 0.82)
check(eta.lines("voice", 100) == (144.2, 144.2 + 82), "the start and the time per line are learned apart")
job = pipeline.Job("none", "voice", None)
job.plan([("voice", 1.0), ("qc", 1.0), ("fix", 1.0)])
job.status, job.started = "running", __import__("time").time()
job.go(0)
job.count(0, 100)
check(job.steps[0][1] > 200, "once the lines are known, the plan follows their number")
job.count(40, 100)
out = job.to_json()
check((out["work"]["done"], out["work"]["total"], out["work"]["unit"]) == (40, 100, "句"), "the interface gets what is finished, not only a percentage")
sub = job.part("qc")
check(job.step == 1 and 0 in job.used and sub is not None and job.part("mix", "none") == "none", "the next step begins, the one before keeps its time")

print(f"\n{len(bad)} failed" if bad else "\nall passed")
sys.exit(bool(bad))
