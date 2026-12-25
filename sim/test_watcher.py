#!/usr/bin/env python3
"""The watcher's rules against the simplest thing that could be right: one table, changed in the order in which the requests came.
Every message can come twice, late, or with an old number, and many can wait for one commit.

  sim/test_watcher.py [STORIES]"""
import random
import sys

from watcher import Watcher


def story(seed):
    """None, or what went wrong."""
    rng, table, last = random.Random(seed), {}, 0      # the table as it should be once everything that came is saved
    w, saved, saved_last, told, sent, conn = Watcher(1, {}, 0, True), {}, 0, set(), [], 0
    flight, count = None, 0
    for step in range(60):
        event = rng.choice(["store", "remove", "remove", "twice", "commit", "commit", "restart"] if step < 50 else ["commit"])
        if event == "restart" and rng.random() < 0.8:
            continue
        if event == "restart":  # a new life reads what is saved; what waited is asked for again by those who wait
            w, table, last, flight = Watcher(1, dict(saved), saved_last, True), dict(saved), saved_last, None
            continue
        if event == "commit":
            if not flight:
                continue
            ticket, rows, saved_last = flight
            flight = None
            for actor, row in rows.items():
                saved.pop(actor, None)
                if row:
                    saved[actor] = row
            out = w.on("committed", ticket=ticket)
        else:
            if event == "store":
                conn += 1
                message = ("store", dict(conn=conn, whom=rng.choice("abc"), due=step))
            elif event == "remove":  # with the number that its actor was told last, or an older one
                known = sorted(told)
                if not known:
                    continue
                actor, nr = rng.choice(known)
                message = ("remove", dict(whom=actor, nr=nr))
            else:
                if not sent:
                    continue
                message = sent[-1]
                if message[0] == "store":
                    conn += 1
                    message = ("store", dict(message[1], conn=conn))
            sent.append(message)
            name, f = message
            if name == "store":
                last += 1
                table[f["whom"]] = (last, f["due"])
            elif table.get(f["whom"], (None,))[0] == f["nr"]:
                del table[f["whom"]]
            out = w.on(name, **f)
        for a in out:
            if a[0] == "keep":
                if flight:
                    return "two commits at the same time"
                flight = a[1:]
            elif a[0] == "stored":
                count += 1
                if a[3] > saved_last:
                    return "told before it was saved"
                told.add((a[2], a[3]))
    if not flight and not w.waiting and saved != table:
        return "saved %s, but it should be %s" % (saved, table)
    return None


def main(stories):
    bad = 0
    for seed in range(1, stories + 1):
        try:
            wrong = story(seed)
        except Exception as e:
            wrong = "it crashed: %r" % e
        if wrong:
            bad += 1
            if bad <= 3:
                print("story %d: %s" % (seed, wrong))
    print("%d stories of the watcher: %s" % (stories, "%d wrong" % bad if bad else "all as the table says"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3000))
