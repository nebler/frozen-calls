#!/usr/bin/env python3
"""Nothing in the protocol may depend on what a saved call looks like: a memory image, a small frame made by the compiler, or
one now and the other later. The same story must give the same history, line by line, with all three."""
import sys

import run
import cluster as C


def story(scenario, seed, kind):
    real = C.World.__init__

    def init(self, *args, **f):
        real(self, *args, **dict(f, payloads=kind))
    C.World.__init__ = init
    try:
        return run.SCENARIOS[scenario](seed, run.decisions)
    finally:
        C.World.__init__ = real


def main(seeds, without=()):
    bad = 0
    scenarios = sorted(set(run.SCENARIOS) - set(without) - {"takeovers"})  # there only a frame can be taken over, so the kinds must differ
    for scenario in scenarios:
        for seed in range(1, seeds + 1):
            a, b, c = [story(scenario, seed, kind) for kind in ("memory", "frame", "mixed")]
            if not a == b == c:
                bad += 1
                print("%s, seed %d: the histories differ" % (scenario, seed))
    print("%d stories, three kinds of payload each: %s" % (seeds * len(scenarios), "%d differ" % bad if bad else "all the same"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3, sys.argv[2:]))  # how many seeds, and scenarios to leave out
