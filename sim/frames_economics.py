#!/usr/bin/env python3
"""Most calls are small frames that every machine can continue, some are memory images that need a machine with a hypervisor. How many
machines of which kind does the same work need when machines are taken away, and how much is done again? One table.

  sim/frames_economics.py [--seeds 3] [--jobs 2] [--quick] [--keep FILE]

The work is that of economics.py: calls that compute 20 s in 1 to 5 parts with a save after each, as many as keep 12 machines busy. A
machine that is taken is replaced by one of its kind, which is ordered at that moment and joins 30 s later. For each way to run the work
this looks for the smallest fleet that is ENOUGH: in every seed the queue does not grow, and the median call of each kind ends at most
30 s later than on a machine of its own. In one pool the engine places an actor on any machine that may have it, so frames also fill
the machines with a hypervisor. With two pools they do not. All times are simulated and follow from these assumptions. A frame and an image are read and written
equally fast here, and saves are equally frequent: what a smaller save may gain beyond that is not in this table."""
import argparse
import json
import multiprocessing
import os
import statistics
import sys

import economics as E
import scale
from run import S, C, check, decisions
import run

WORK, LATE = 12, 30  # machines that the calls keep busy; seconds that the median call may be late


class World(C.World):
    share = 1.0

    def is_memory(self, call):
        return self.full is not None and int(C.digest("kind", call), 16) % 1000 < 1000 * self.share


class Apart(C.Placement):
    """Two pools: an actor without a memory call goes to a machine without a hypervisor, if there is one."""

    def ensure(self, actor):
        leaving = self.leaving
        frames = {n for n in self.seen if n in self.w.only_frames and n not in leaving}
        if frames and not self.full.get(actor, (None, False))[1]:
            self.leaving = leaving | (set(self.seen) - frames)
        super().ensure(actor)
        self.leaving = leaving


def story(share, full, others, stay, apart, life, notice, length, seed):
    """`share` of the calls are memory images. `full` machines have a hypervisor, `others` do not. `stay`: nobody takes the full ones. `apart`: two pools."""
    decisions.Actor.most = 1000
    World.share = share
    w = World(seed, decisions, servers=full + others, server=scale.Worker, full=full, placement=Apart if apart else C.Placement,
              limits={"lost_after": 46 * S, "beat": S, "keep": 10**6 * S, "commit": 2 * S, "patience": 10**6 * S})
    gap, calls = E.COMPUTE / WORK, 0
    while (calls + 1) * gap < length * S:
        call = "c%d" % calls
        w.add_call(call, "a%d" % calls, E.parts(w.rng))
        w.at(calls * gap, w.ask, call, "a%d" % calls, 1000)
        calls += 1
    targets = others if stay else full + others

    def remove():
        there = [n for n, s in sorted(w.servers.items()) if s.leaving is None and not (stay and n not in w.only_frames)]
        if there and w.now < length * S:
            name = w.rng.choice(there)
            w.leave(name, notice * S, max(0, notice - 2) * S) if notice else w.stop(name)
            w.at(E.BOOT * S, w.add_server)
            w.at(life * S / targets, remove)
    if life and targets:
        w.at(life * S / targets / 2, remove)
    paid = []

    def count():
        n = sum(name not in w.only_frames for name in w.servers)
        paid.append((n, len(w.servers) - n))
        w.at(S, count)
    count()
    waiting = lambda: sum(1 for c in w.sent_at if c not in w.ended_at)  # noqa: E731
    w.run(length * S // 2)
    half = waiting()
    w.run(length * S)
    late = {True: [], False: []}
    for c, t in w.sent_at.items():
        late[w.is_memory(c)].append(max(0, w.ended_at.get(c, w.now) - t - E.COMPUTE) / S)
    result = w.result(run.VERSIONS)
    result[0]["disturbed"] = True
    v = check.judge(*run.disturbed_moves(result))
    return {"redone": 100 * (1 - (w.useful_ns + sum(s.under_way() for s in w.servers.values())) / w.computed_ns), "memory": late[True] and statistics.median(late[True]),
            "frame": late[False] and statistics.median(late[False]), "grows": waiting() > half * 1.5 + 15, "rules": sorted(set(v.rules) - {"A1"}),
            "word": v.why if not v.checked else [], "paid": [sum(p[i] for p in paid) / len(paid) for i in (0, 1)]}


def job(args):
    return args, story(*args)


def enough(rs):
    return all(not r["grows"] and max(r["memory"] or 0, r["frame"] or 0) <= LATE for r in rs)


class Stories:
    """Each story is told once, also when a run is cut into pieces."""

    def __init__(self, pool, keep, seeds, length):
        self.pool, self.keep, self.seeds, self.length, self.done = pool, keep, seeds, length, {}
        if keep and os.path.exists(keep):
            with open(keep) as f:
                self.done = {tuple(a): r for a, r in map(json.loads, f)}

    def tell(self, cells, seeds):
        jobs = [c + (self.length, seed) for c in cells for seed in seeds]
        for a, r in self.pool.imap_unordered(job, [j for j in jobs if j not in self.done]):
            self.done[a] = r
            if self.keep:
                with open(self.keep, "a") as f:
                    f.write(json.dumps([a, r]) + "\n")
        return [[self.done[c + (self.length, seed)] for seed in seeds] for c in cells]


def smallest(stories, share, fulls, stay, apart, life, notice, begin, most=48):
    """The fewest machines; among equals the fewest with a hypervisor. Sizes are tried upwards from `begin`. The other seeds are only
    asked about a fleet that is enough with the first one."""
    for n in range(begin, most):
        shapes = [(n, 0)] if share == 1.0 else [(f, n - f) for f in fulls]
        cells = [(share, f, o, stay, apart, life, notice) for f, o in shapes]
        for c, first in zip(cells, stories.tell(cells, [1])):
            if enough(first):
                rs = first + stories.tell([c], range(2, stories.seeds + 1))[0]
                if enough(rs):
                    return c[1], c[2], rs
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--quick", action="store_true", help="two rows, one seed, short stories, from 21 machines: only that it works")
    p.add_argument("--keep")
    a = p.parse_args()
    few, many = (2, 3, 4, 5, 6), (4, 6, 8, 10, 12)
    ways = [("all memory images", 1.0, None, False, False), ("9 of 10 frames, one pool", 0.1, many, False, False),
            ("9 of 10 frames, two pools", 0.1, few, False, True), ("two pools, those with a hypervisor stay", 0.1, few, True, True)]
    rows = [(0, 0), (3600, 30), (3600, 0), (1200, 30), (1200, 0), (400, 30), (400, 0), (200, 30), (200, 0)]
    if a.quick:
        rows, a.seeds, ways = [(0, 0), (400, 0)], 1, [(n, s, f and (4,), stay, apart) for n, s, f, stay, apart in ways]
    found = {}  # way, notice -> the size that was enough when machines lived longer: fewer are hardly ever enough now
    print("| a machine lives | notice | " + " | ".join("%s: %s" % (w[0], x) for w in ways for x in ("machines", "redone")) + " |\n|" + "---|" * (2 + 2 * len(ways)))
    with multiprocessing.Pool(a.jobs) as pool:
        stories = Stories(pool, a.keep, a.seeds, 600 if a.quick else 1200)
        for life, notice in rows:
            cells = []
            for name, share, fulls, stay, apart in ways:
                best = smallest(stories, share, fulls, stay, apart, life, notice, max(21 if a.quick else WORK + 1, found.get((name, notice), found.get((name, 0), 0)) - 1))
                if not best:
                    cells += ["none below 48", "-"]
                    continue
                f, o, rs = best
                found[name, notice] = f + o
                redone = sorted(r["redone"] for r in rs)
                cells += ["%d" % f if share == 1.0 else "%d + %d" % (f, o), "%.1f (%.1f to %.1f)%%" % (statistics.median(redone), redone[0], redone[-1])]
            print("| %s | %s | %s |" % (E.span(life) if life else "for ever", E.span(notice) if notice else "none", " | ".join(cells)), flush=True)
        broken = sorted({x for r in stories.done.values() for x in r["rules"] + r["word"]})
    print("%d stories, rules broken: %s" % (len(stories.done), ", ".join(broken) or "none"))
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
