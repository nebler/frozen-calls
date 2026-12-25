#!/usr/bin/env python3
"""An actor sleeps because its one open call waits. A scheduled call of the same actor is due long before that wait ends. It must begin
then, and not when the wait is over: on a server whose decisions know the row, and on one that keeps it to itself (`planned`)."""
import sys

import cluster as C
import decisions

S = C.S


def late(by_rows, seed):
    w = C.World(seed, decisions, servers=2, by_rows=by_rows)
    w.add_call("c", "a", [{"kind": "saved", "compute": C.MS, "later": {"call": "due:c", "wait": 12 * S, "program": [{"kind": "ended", "compute": C.MS}]}},
                          {"kind": "waiting", "compute": C.MS, "wait": 60 * S}, {"kind": "ended", "compute": C.MS}])

    def ask():  # until the call is saved. While somebody waits for it, the actor does not sleep
        if "c" not in w.storage.actor("a")["rows"]:
            w.ask("c", "a", 1)
            w.at(S, ask)
    w.at(S, ask)
    w.run(70 * S)
    lines = [x for x in w.rec.lines if x["event"] == "accepted" and x["call"] == "due:c" and x["writer"] == "journal"]
    due = [x["due_ns"] for x in w.rec.lines if x["event"] == "effect"]
    slept = any(x["event"] == "emptied" and x["mono_ns"] < 12 * S for x in w.rec.lines if "mono_ns" in x)
    return (lines[0]["wall_ns"] - due[0]) / S if lines else None, slept


def main():
    bad = 0
    for by_rows in (False, True):
        told = [late(by_rows, seed) for seed in range(1, 21)]
        wrong = [t for t, slept in told if t is None or not 0 <= t < 3 or not slept]
        bad += len(wrong)
        print("%s: %d actors slept, the scheduled call began at most %.1f s after its time" % (
            "the server keeps the row" if by_rows else "the decisions know the row", sum(s for _, s in told), max(99 if t is None else t for t, _ in told)))
    print("40 stories: %s" % ("%d wrong" % bad if bad else "every scheduled call began on time"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
