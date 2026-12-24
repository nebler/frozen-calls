#!/usr/bin/env python3
"""Clocks that differ between machines (contract C15). What does a call notice, in true time?

  sim/clocks.py [--seeds 6]        prints a table. Exit code 1 if an answer is forgotten too early, or if anything is
wrong while the servers take the time from the placement service.

8 machines, 60 calls that wait 1 to 60 s, a machine stops or leaves every 4 s for 60 s, actors sleep while they wait. "Apart":
each machine's clock is wrong by up to this much, in both directions. "Jumps": every 5 s one clock is set forward or back."""
import argparse
import multiprocessing
import sys

import run
from run import MS, S, C, check, decisions

KEEP = 40 * S


class World(C.World):
    """Knows the true time of every commit."""
    def __init__(self, *a, **k):
        self.true = {}
        super().__init__(*a, **k)

    def journal(self, event, actor, life, server, build, wall, **f):
        if f.get("call"):
            self.true.setdefault((f["call"], f["step"], event), (self.now, f.get("elapsed_ns")))
        super().journal(event, actor, life, server, build, wall, **f)


def story(job):
    seed, apart, jumps, one = job
    w = World(seed, decisions, servers=8, lost_reply=0.02, lost_message=0.02,
              limits={"skew": max(1, apart * S), "keep": KEEP, "one_clock": one})
    for i in range(60):
        ops = [{"kind": "saved", "compute": 5 * MS}]
        for _ in range(w.rng.randint(1, 3)):
            ops += [{"kind": "waiting", "compute": MS, "wait": w.rng.randint(1, 60) * S}, {"kind": "saved", "compute": 5 * MS}]
        w.add_call("c%d" % i, "a%d" % (i % 15), ops + [{"kind": "ended", "compute": MS}])
        w.at(w.rng.randrange(40 * S), w.ask, "c%d" % i, "a%d" % (i % 15), 3)
    run.faults(w, 60 * S, 4 * S, True)
    if jumps:
        for t in range(5, 60, 5):
            w.at(t * S, lambda: w.servers and w.jump(w.rng.choice(sorted(w.servers)), w.rng.choice([-1, 1]) * jumps * S))
    w.run(60 * S)
    w.heal()
    w.run(60 * S + (400 + 6 * (apart + jumps)) * S)
    result = w.result(run.VERSIONS, (), 300 * S)
    result[0]["disturbed"] = True
    v = check.judge(*run.disturbed_moves(result))
    waits, elapsed, kept = [], [], []
    for (call, step, kind), (at, seen) in w.true.items():
        if kind == "waiting":
            after = next((w.true[k][0] for k in ((call, step + 1, e) for e in ("saved", "ended")) if k in w.true), None)
            if after:
                waits.append((after - at - w.programs[call][step - 1]["wait"]) / S)
        if kind == "ended":
            elapsed.append((seen - (at - w.true[call, 0, "accepted"][0])) / S)
            if (call, step + 1, "forgotten") in w.true:
                kept.append((w.true[call, step + 1, "forgotten"][0] - at) / S)
    return waits, elapsed, kept, v.rules, w.placement.starts, len(w.ended_at), v.text()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seeds", type=int, default=6)
    p.add_argument("--jobs", type=int, default=2)
    a = p.parse_args()
    rows = [(0, 0, False), (600, 0, False), (0, 600, False), (600, 600, False), (600, 0, True), (600, 600, True)]
    with multiprocessing.Pool(a.jobs) as pool:
        got = pool.map(story, [(s, *r) for r in rows for s in range(1, a.seeds + 1)], chunksize=1)
    columns = ("clocks apart", "jumps", "time taken from", "calls ended", "waits too short by, at most", "too long by, at most", "exact to 5 s",
               "`elapsed` wrong by", "answers kept at least", "starts of actors", "rules broken")
    print("| " + " | ".join(columns) + " |\n|" + "---|" * len(columns))
    fine = True
    for i, (apart, jumps, one) in enumerate(rows):
        rs = got[i * a.seeds:(i + 1) * a.seeds]
        waits, elapsed, kept = ([x for r in rs for x in r[k]] for k in (0, 1, 2))
        rules = sorted({x for r in rs for x in r[3]})
        fine &= min(kept) >= KEEP / S
        if one or not (apart or jumps):  # with clocks of their own the rest is only shown
            fine &= not rules and max(map(abs, waits)) < 10
        print("| " + " | ".join(["%d s" % apart, "%d s" % jumps, "placement service" if one else "own clock", str(sum(r[5] for r in rs)),
              "%.0f s" % max(0, -min(waits)), "%.0f s" % max(waits), "%.0f%%" % (100 * sum(abs(x) <= 5 for x in waits) / len(waits)),
              "%.0f to %.0f s" % (min(elapsed), max(elapsed)), "%.0f s" % min(kept), str(sum(r[4] for r in rs)), " ".join(rules) or "none"]) + " |")
    return 0 if fine else 1


if __name__ == "__main__":
    sys.exit(main())
