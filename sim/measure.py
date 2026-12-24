#!/usr/bin/env python3
"""Machines are taken away at a steady rate while work goes on. What is finished, lost, done twice and done again?

  sim/measure.py [--seeds 3] [--jobs 2]        prints a table

20 machines. 300 calls arrive in 120 s, one actor each. A call has 1 to 5 parts that compute 1 ms to 20 s, or wait up to 10 s.
Every EVERY seconds one machine gets NOTICE and is gone after it (or is paused for good); a new one joins at once. This goes on for 240 s, then stops.
All times are simulated. They say what the rules cost under these assumptions, not how fast a real cluster is."""
import argparse
import multiprocessing
import statistics
import sys

import run
from run import MS, S, C, check, decisions

COLUMNS = ("every", "notice", "cut after", "how", "given up after", "finished by 240 s", "lost", "doubled", "redone", "delay p50", "delay p99", "drain max")


def story(seed, every, notice, cut, how, lost_after):
    w = C.World(seed, decisions, servers=20, limits={"lost_after": int(lost_after * S), "keep": 10_000 * S})
    during, spans, removed = 240 * S, {}, set()
    for i in range(300):
        call = "c%d" % i
        p = run.program(w.rng, fails=0, long=20 * S)
        spans[call] = sum(o["compute"] + o.get("wait", 0) for o in p)
        w.add_call(call, "a%d" % i, p)
        w.at(w.rng.randrange(120 * S), w.ask, call, "a%d" % i, 50)

    def remove():
        if w.now < during:
            staying = [n for n, s in sorted(w.servers.items()) if s.leaving is None and n not in removed]
            if staying:
                name = w.rng.choice(staying)
                if notice:
                    w.leave(name, int(notice * S), int(cut * S))
                elif how == "stop":
                    w.stop(name)
                else:
                    for slot in w.servers[name].actors.values():  # it never comes back, so this computing is thrown away
                        w.computed_ns += sum(w.now - began for began in slot["runs"].values())
                    w.pause(name, 10_000 * S)
                    removed.add(name)
            w.add_server()
            w.at(int(every * S), remove)
    w.at(int(every * S), remove)
    w.run(during)
    finished = len(w.ended_at)
    for t in range(60):  # no more removals: does every accepted call end?
        w.run(during + (t + 1) * 10 * S)
        if all(r["state"] == "ended" for a in w.storage.actors.values() for r in a["rows"].values()):
            break
    w.driver("heal")
    result = w.result(run.VERSIONS)
    result[0]["disturbed"] = False
    v = check.judge(*run.disturbed_moves(result))
    delays = [w.ended_at[c] - w.sent_at[c] - spans[c] for c in w.ended_at]
    drains = [min(m["empty_ns"], m.get("stopped_ns", m["empty_ns"])) - m["told_ns"] for m in w.moves if "empty_ns" in m]
    return {"finished": finished, "calls": 300, "lost": sum(1 for b in v.broken if b[0] == "A1"),
            "doubled": sum(1 for b in v.broken if b[0] in ("A2", "A3", "A4")), "other": sorted(set(v.rules) - {"A1", "A2", "A3", "A4"}),
            "useful": w.useful_ns, "computed": w.computed_ns, "delays": delays, "drain": max(drains or [0]), "why": v.why}


def cell(job):
    seeds, args = job
    rs = [story(s, *args) for s in range(1, seeds + 1)]
    delays = sorted(d for r in rs for d in r["delays"])
    other = sorted({x for r in rs for x in r["other"] + r["why"]})
    return args, ["%g s" % args[0], "%g s" % args[1], "%g s" % args[2] if args[1] else "none", args[3], "%g s" % args[4],
                  "%.1f%%" % (100 * sum(r["finished"] for r in rs) / sum(r["calls"] for r in rs)), str(sum(r["lost"] for r in rs)),
                  str(sum(r["doubled"] for r in rs)),
                  "%.1f%%" % (100 * (sum(r["computed"] for r in rs) / sum(r["useful"] for r in rs) - 1)),
                  "%.1f s" % (statistics.median(delays) / S), "%.1f s" % (delays[int(len(delays) * 0.99)] / S),
                  "%.2f s" % (max(r["drain"] for r in rs) / S) if args[1] else "none"], other


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--jobs", type=int, default=2)
    a = p.parse_args()
    cells = []
    for every in (2, 5, 20):
        # Two ways to use a long notice: leave within a second, or let calls compute until shortly before the end.
        cells += [(every, 120, 1, "stop", 46), (every, 120, 118, "stop", 46), (every, 30, 1, "stop", 46), (every, 30, 28, "stop", 46),
                  (every, 2, 1, "stop", 46)]
        # Without notice, with the times seen on the real engine: stopped or paused, usual deadline (40 s) or a short one (7 s).
        cells += [(every, 0, 1, "stop", 46), (every, 0, 1, "pause", 59), (every, 0, 1, "stop", 13), (every, 0, 1, "pause", 26)]
    with multiprocessing.Pool(a.jobs) as pool:
        rows = pool.map(cell, [(a.seeds, c) for c in cells], chunksize=1)
    print("| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS))
    bad = 0
    for _, row, other in rows:
        print("| " + " | ".join(row) + " |")
        if other or row[COLUMNS.index("lost")] != "0" or row[COLUMNS.index("doubled")] != "0":
            bad = 1
            print("  broken: %s" % other)
    return bad


if __name__ == "__main__":
    sys.exit(main())
