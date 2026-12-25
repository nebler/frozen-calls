#!/usr/bin/env python3
"""Builds the C decisions of `calls/` and lets them decide in every scenario of the simulator, over the pipe.

  sim/pipe_check.py PROGRAM [--seeds 15] [--calls FOLDER]     PROGRAM is where the built program goes

`LEFT_OUT` names what they do not claim to do yet. It is printed at every run. If such a scenario passes, this check fails, so
that the list cannot grow old."""
import argparse
import os
import subprocess
import sys

import run

HERE = os.path.dirname(os.path.abspath(__file__))
LEFT_OUT = {"outward": "the C decisions leave outward requests and rows for later to the server. That is the scenario `planned`"}  # scenario: reason
MODES = ({"ENDS_DAMAGED": "1"}, {"ENDS_DAMAGED": "1", "LIKE_THE_REFERENCE": "1"})  # as the server uses them, and as the reference decides


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("program")
    p.add_argument("--seeds", type=int, default=15)
    p.add_argument("--calls", default=os.path.join(os.path.dirname(HERE), "calls"))
    p.add_argument("--one-mode", action="store_true", help="only as the server uses them")
    a = p.parse_args()
    modes = MODES[:1] if a.one_mode else MODES
    os.makedirs(os.path.dirname(os.path.abspath(a.program)), exist_ok=True)
    subprocess.run(["cc", "-O2", "-w", "-o", a.program, os.path.join(a.calls, "pipe.c"), os.path.join(a.calls, "decide.c")], check=True)
    bad = 0
    with open(os.path.join(a.calls, "pipe.c")) as f:
        if '"planned"' not in f.read():  # from the day it is there, the scenario counts
            LEFT_OUT["planned"] = "calls/pipe.c does not have the event `planned` yet"
    for mode in modes:
        for s in run.SCENARIOS:
            seeds = 2 if s in LEFT_OUT else max(1, a.seeds // 3) if s == "releases" else a.seeds  # that one takes as long as all others together
            r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), s, "--seeds", str(seeds), "--jobs", "1", "--decisions", os.path.abspath(a.program)],
                               capture_output=True, text=True, env=dict(os.environ, **mode))
            text, passed = r.stdout + r.stderr[-800:], "%d pass, 0 broken, 0 do not count" % seeds in r.stdout
            if s in LEFT_OUT:
                bad += passed
                print("%-10s left out: %s%s" % (s, LEFT_OUT[s], ". BUT IT PASSES NOW: take it off the list" if passed else ""))
            elif not passed:
                bad += 1
                print("BROKEN %s with %s:\n%s" % (s, " ".join(mode), text[:1500]))
    n = len(run.SCENARIOS) - len(LEFT_OUT)
    print("%d scenarios, %d stories each (releases: a third), %d modes: %s" % (n, a.seeds, len(modes), "%d problems" % bad if bad else "every scenario passes"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
