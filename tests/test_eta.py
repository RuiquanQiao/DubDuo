"""Remaining-time estimate on simulated jobs (run by scripts/check.py).

1. A machine slower than the defaults on everything (each step takes 2× the plan).
2. One step much slower than planned (decoding a 10-bit HEVC source), the others as planned:
   the first step's slowness must not be extrapolated to the whole job.
The estimate must get close to the truth as the job advances and must not jump around.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import home  # noqa: E402, F401  (a throw-away home)
from dubduo.eta import Clock  # noqa: E402


def simulate(plan, real):
    """plan / real: seconds per step. Returns [(t, true remaining, estimate)]."""
    c = Clock()
    c.plan = sum(plan)
    total, out, t = sum(real), [], 0.0
    for i, (e, r) in enumerate(zip(plan, real)):
        base = sum(plan[:i]) / sum(plan)
        for k in range(1, 41):
            now = t + r * k / 40
            progress = base + e / sum(plan) * k / 40
            est = c.remaining(1000.0, progress, now=1000.0 + now, steps=plan, step=i, step_started=1000.0 + t)
            out.append((now, total - now, est))
        t += r
    return out


def judge(name, trace, tol, after):
    bad, prev = [], None
    for t, true, est in trace:
        if est is None:
            continue
        if t > after and true > 120 and abs(est - true) / true > tol:
            bad.append(f"{name} at {t:.0f}s: estimate {est:.0f}s, truth {true:.0f}s")
        if prev is not None and est > prev[1] + (t - prev[0]) * 0.6 + 60:
            bad.append(f"{name} at {t:.0f}s: estimate jumped up from {prev[1]:.0f}s to {est:.0f}s")
        prev = (t, est)
    print(name)
    print("\n".join(f"  {t:6.0f}s  truth {true:6.0f}s  estimate {round(est) if est is not None else '-':>6}" for t, true, est in trace[::12]))
    return bad


def main():
    plan = [300, 100, 150, 450]
    # first run on a new machine: the two cases cannot be told apart early, so either way the estimate
    # may be off by up to ~65 % before it converges; no jumps allowed
    bad = judge("first run, uniformly 2x slower", simulate(plan, [2 * x for x in plan]), 0.65, after=300)
    bad += judge("first run, first step 3x slower", simulate(plan, [900, 100, 150, 450]), 0.65, after=300)
    # after learning (timing.json): the plan is right within ±20 % per step → within 25 %
    bad += judge("learned, ±20 % per step", simulate(plan, [360, 80, 170, 400]), 0.25, after=100)
    if bad:
        print("\n".join(bad[:10]))
        sys.exit(1)


if __name__ == "__main__":
    main()
