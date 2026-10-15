"""Remaining-time estimate on simulated jobs (run by scripts/check.py).

A job planned at 1000 s that really takes 2000 s (a slower machine than the defaults), with one step
that is 3× slower than planned. The estimate must converge on the truth and never jump around.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dubduo.eta import Clock  # noqa: E402


def simulate(plan, real_steps):
    """real_steps: [(planned share, real seconds)]. Returns [(t, true remaining, estimate)]."""
    c = Clock()
    c.plan = plan
    total = sum(r for _, r in real_steps)
    out, t, base = [], 0.0, 0.0
    for share, real in real_steps:
        for k in range(1, 41):
            t_now = t + real * k / 40
            progress = base + share * k / 40
            est = c.remaining(1000.0, progress, now=1000.0 + t_now)
            out.append((t_now, total - t_now, est))
        t += real
        base += share
    return out


def main():
    trace = simulate(1000, [(0.3, 600), (0.1, 300), (0.6, 1100)])   # 2000 s in reality
    bad = []
    prev = None
    for t, true, est in trace:
        if est is None:
            continue
        if t > 400 and true > 100 and abs(est - true) / true > 0.25:
            bad.append(f"at {t:.0f}s: estimate {est:.0f}s, truth {true:.0f}s")
        if prev is not None and est > prev[1] + (t - prev[0]) * 0.6 + 60:
            bad.append(f"at {t:.0f}s: estimate jumped up from {prev[1]:.0f}s to {est:.0f}s")
        prev = (t, est)
    print("\n".join(f"{t:6.0f}s  truth {true:6.0f}s  estimate {est if est is None else round(est):>6}" for t, true, est in trace[::10]))
    if bad:
        print("\n".join(bad[:10]))
        sys.exit(1)


if __name__ == "__main__":
    main()
