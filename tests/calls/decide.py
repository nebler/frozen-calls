#!/usr/bin/env python3
"""calls/decide.c against the reference sim/decisions.py, with sleeping actors and with a low limit of open calls: both give the
same history, line by line. Only the order of "unknown" replies that are given at once is free (sim/INTERFACE.md).
sim/test_remote.py does the same for programs that cannot sleep.   usage: decide.py [SEEDS [PROGRAM]]"""
import itertools, os, sys, types
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ROOT + "/sim")
import remote, run
seeds = int(sys.argv[1]) if sys.argv[1:] else 2; program = sys.argv[2] if sys.argv[2:] else ROOT + "/build/bin/decide"
os.environ["LIKE_THE_REFERENCE"] = "1"; bad = n = 0; seen = set()


class Sorted:
    """An actor of either side, whose "unknown" replies that follow each other come in the order of their callers."""
    def __init__(self, actor): self.actor = actor
    def __getattr__(self, name): return getattr(self.actor, name)
    def on(self, event, **f):
        out = []
        for unknown, some in itertools.groupby(self.actor.on(event, **f) or [], lambda a: a[0] == "unknown"): out += sorted(some, key=str) if unknown else some
        seen.update([event] + [a[0] for a in out] + [a[4] for a in out if a[0] == "reply" and a[4] == "busy"] + ["deadline" for a in out if a[0] == "commit" and a[2].get("fault") == "deadline"])
        return out


for most in (1000, 3):
    os.environ["MOST"] = str(most); reference = type("Actor", (run.decisions.Actor,), {"most": most})
    for scenario in sorted(run.SCENARIOS):
        for seed in range(1, seeds + 1):
            far = remote.Remote(program, True); n += 1
            a, b = (run.SCENARIOS[scenario](seed, types.SimpleNamespace(Actor=lambda *x, new=new: Sorted(new(*x)), SLEEPS=True)) for new in (reference, far.Actor)); far.close()
            if a != b: bad += 1; print(f"{scenario} seed {seed}, at most {most} calls: differs")
missing = {"rest", "left", "alarm_at", "asleep", "busy", "deadline"} - seen
print(f"{n} stories, {bad} differ" + (f"; never reached: {', '.join(sorted(missing))}" if missing else "")); sys.exit(bool(bad or missing))
