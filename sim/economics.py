#!/usr/bin/env python3
"""What do machines cost that can be taken away at any time? One table.

  sim/economics.py [--seeds 5] [--jobs 2] [--quick] [--keep FILE]

Every row is told with several seeds. A cell is the median of the seeds, and in brackets the smallest and the largest. With --keep each
finished story is added to FILE, and stories that are there already are not told again, so a long run can be done in pieces.

20 machines with one processor each. Calls keep them busy for 60% of the time: each computes 20 s in all, in 1 to 5 parts of 1 to
60 s with a save after each. One machine is taken away every so often, with notice or without. The new one is ordered at that moment and
joins 30 seconds later. The cluster gives up on a silent machine after 46 s, as seen on the real engine with its usual setting (13 s with
the short one). With notice, calls may compute until 2 s before the end; then they are cut back to their last save.
All times are simulated and follow from these assumptions."""
import argparse
import json
import multiprocessing
import os
import statistics
import sys

import scale
from run import MS, S, C, check, decisions
import run

COMPUTE, MACHINES, LOAD, BOOT = 20 * S, 20, 0.6, 30
COLUMNS = ("one machine taken every", "that is, each machine lives", "notice", "given up after", "machines paid for", "redone", "later by, median", "later by, 99 of 100",
           "waiting at half time", "waiting at the end", "kept up")


def parts(rng):
    """20 s of computing, cut at random places."""
    cuts = sorted(rng.randrange(COMPUTE // MS) for _ in range(rng.randint(0, 4)))
    sizes = [b - a for a, b in zip([0] + cuts, cuts + [COMPUTE // MS])]
    return [{"kind": "saved", "compute": s * MS} for s in sizes[:-1]] + [{"kind": "ended", "compute": sizes[-1] * MS}]


class Slow(scale.Worker):
    """A server that needs some time before an actor works here that was somewhere else before."""

    def on_start(self, actor, gen, default=None):
        self.coming = getattr(self, "coming", {})
        if actor in self.actors or not self.w.storage.actor(actor)["life"]:
            super().on_start(actor, gen, default)
        elif self.coming.get(actor, 0) < gen:
            self.coming[actor] = gen
            self.after(self.w.start_time, super().on_start, actor, gen, default)


def story(every, notice, lost_after, length, seed=1, start=0):
    """`lost_after`: seconds from the loss of a machine until its actors are ordered elsewhere. `start`: from the order until they work there."""
    decisions.Actor.most = 1000
    w = C.World(seed, decisions, servers=MACHINES, server=Slow if start else scale.Worker,
                limits={"lost_after": int(lost_after * S), "beat": min(S, int(lost_after * S / 4)), "keep": 10**6 * S, "commit": 2 * S, "patience": 10**6 * S})
    w.start_time = int(start * S)
    gap, calls = COMPUTE / (LOAD * MACHINES), 0
    while (calls + 1) * gap < length * S:
        call = "c%d" % calls
        w.add_call(call, "a%d" % calls, parts(w.rng))
        w.at(calls * gap, w.ask, call, "a%d" % calls, 1000)
        calls += 1

    def remove():
        staying = [n for n, s in sorted(w.servers.items()) if s.leaving is None]
        if staying and w.now < length * S:
            name = w.rng.choice(staying)
            if notice:
                w.leave(name, notice * S, max(0, notice - 2) * S)
            else:
                w.stop(name)
            w.at(BOOT * S, w.add_server)
            w.at(every * S, remove)
    if every:
        w.at(every * S / 2, remove)
    paid = []

    def count():
        paid.append(len(w.servers))
        w.at(S, count)
    count()

    def waiting():
        return sum(1 for c, t in w.sent_at.items() if c not in w.ended_at)
    w.run(length * S // 2)
    half = waiting()
    w.run(length * S)
    end, redone = waiting(), 1 - (w.useful_ns + sum(s.under_way() for s in w.servers.values())) / w.computed_ns
    late = [w.ended_at[c] - w.sent_at[c] - COMPUTE for c in w.ended_at]
    # Calls that are not finished yet are late by at least their age.
    late += [max(0, w.now - t - COMPUTE) for c, t in w.sent_at.items() if c not in w.ended_at]
    result = w.result(run.VERSIONS)
    result[0]["disturbed"] = True
    v = check.judge(*run.disturbed_moves(result))
    return {"half": half, "end": end, "redone": redone, "late": sorted(late), "rules": sorted(set(v.rules) - {"A1"}), "calls": calls, "paid": sum(paid) / len(paid)}


def cell(job):
    r = story(*job)
    late = r["late"]
    return {"job": job, "paid": r["paid"], "redone": 100 * r["redone"], "median": statistics.median(late) / S, "most": late[int(len(late) * 0.99)] / S,
            "half": r["half"], "end": r["end"], "grows": r["end"] > r["half"] * 1.5 + 15, "rules": r["rules"]}


def several(rows, key, form):
    xs = [r[key] for r in rows]
    low, mid, high = (form % x for x in (min(xs), statistics.median(xs), max(xs)))
    return mid if low == high else "%s (%s to %s)" % (mid, low, high)


def line(job, rows):
    every, notice, lost_after, _ = job
    kept = sum(not r["grows"] for r in rows)
    return [span(every) if every else "never", span(every * MACHINES) if every else "-", span(notice) if notice else "none", span(lost_after) if not notice else "-",
            several(rows, "paid", "%.1f"), several(rows, "redone", "%.1f") + "%", several(rows, "median", "%.0f") + " s", several(rows, "most", "%.0f") + " s",
            several(rows, "half", "%.0f"), several(rows, "end", "%.0f"), "yes" if kept == len(rows) else "**no**" if not kept else "**%d of %d**" % (kept, len(rows))]


def span(s):
    return "%.3g h" % (s / 3600) if s >= 3600 else "%.3g min" % (s / 60) if s >= 60 else "%g s" % s


# 0.4 s: the parent of a killed process tells the engine; 6.4 and 45 s: the engine waits, with its lowest and its default settings
# (measured on the real engine, tests/real/RESULTS.md, section 3). With notice these three are not told.
MEASURED = (0.4, 6.4, 45)
RECOVERY, LIVES = (0.2, 0.4, 2, 6.4, 15, 45, 60), (3600, 1200, 400, 200, 100, 60)


def recovery(a, told):
    """How long until a call computes elsewhere? After a loss without notice the whole time counts from the loss. With 30 s of notice the
    engine need not notice anything, so there the same time is taken as the time to start the actor on its new machine."""
    length = 600 if a.quick else 1200
    lives, times = ((200,), (0.2, 60)) if a.quick else (LIVES, RECOVERY)
    cells = [(life / MACHINES, notice, 46 if notice else r, length, seed, r if notice else 0)
             for life in lives for notice in (0, 30) for r in times if not (notice and r in MEASURED) for seed in range(1, a.seeds + 1)]
    done = told(cells)
    print("| each machine lives | notice | recovery | redone | later by, median | later by, 99 of 100 | kept up |\n|" + "---|" * 7)
    for life in lives:
        for notice in (0, 30):
            for r in [r for r in times if not (notice and r in MEASURED)]:
                rows = [done[c] for c in cells if c[0] == life / MACHINES and c[1] == notice and (c[5] if notice else c[2]) == r]
                kept = sum(not x["grows"] for x in rows)
                print("| %s | %s | %s | %s%% | %s s | %s s | %s |" % (span(life), span(notice) if notice else "none", span(r), several(rows, "redone", "%.1f"),
                      several(rows, "median", "%.0f"), several(rows, "most", "%.0f"), "yes" if kept == len(rows) else "%d of %d" % (kept, len(rows))))
    return done


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--quick", action="store_true")
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--keep")
    p.add_argument("--recovery", action="store_true", help="the other table: how much the time counts until a call computes elsewhere")
    a = p.parse_args()
    cells = [(0, 0, 46, 600 if a.quick else 1800)]
    for every, length in ((3600, 7200), (300, 3600), (60, 1800), (20, 1200), (10, 1200), (5, 1200), (3, 1200)):
        if a.quick:
            length = min(length, 600)
        cells += [(every, n, 46, length) for n in (120, 30, 5)] + [(every, 0, 46, length), (every, 0, 13, length)]
    done = {}
    if a.keep and os.path.exists(a.keep):
        with open(a.keep) as f:
            done = {tuple(r["job"]): r for r in map(json.loads, f)}
    jobs = [c + (seed,) for seed in range(1, a.seeds + 1) for c in cells]
    with multiprocessing.Pool(a.jobs) as pool:
        def told(jobs):
            for r in pool.imap_unordered(cell, [j for j in jobs if j not in done], chunksize=1):
                done[tuple(r["job"])] = r
                if a.keep:
                    with open(a.keep, "a") as f:
                        f.write(json.dumps(r) + "\n")
            return done
        if a.recovery:
            recovery(a, told)
            broken = sorted({x for r in done.values() for x in r["rules"]})
            print("rules broken: %s" % (", ".join(broken) or "none"))
            return 1 if broken else 0
        told(jobs)
    print("| " + " | ".join(COLUMNS) + " |\n|" + "---|" * len(COLUMNS))
    for c in cells:
        print("| " + " | ".join(line(c, [done[c + (seed,)] for seed in range(1, a.seeds + 1)])) + " |")
    broken = sorted({x for j in jobs for x in done[j]["rules"]})
    print("rules broken: %s" % (", ".join(broken) or "none"))
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
