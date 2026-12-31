#!/usr/bin/env python3
"""On a real engine: actors whose calls take turns (docs/turns.md), and a number that SQLite cannot store.

usage: turns_engine.py     needs an engine (start-engine.sh; PORT is its port, 6420), build/bin/server and tests/everypoint/build.sh"""
import tempfile, threading, time
import operators
from operators import World, check, wrong


def tale(v): one = 10 + v % 7 + 1; return [f"A0 {v}", f"A1 {one}", f"A2 {one * 10 + v % 7 + 2}"]
def in_turn(lines):
    """The tales in these lines, in order, or None if one is not whole or another is inside it."""
    lines = [l for l in lines if l]; out = []
    for i in range(0, len(lines), 3):
        v = int(lines[i].split()[1]) if lines[i].startswith("A0 ") else -1
        if lines[i:i + 3] != tale(v): return None
        out.append(v)
    return out
def ask(w, key, *vs, action="tale"):
    """All of them, one a little after the other, without waiting."""
    out = []
    for v in vs: out.append(w.later(key, action, str(v))); time.sleep(0.15)
    return out
def heard(all_, seconds):
    end = time.time() + seconds
    while time.time() < end and not all(all_): time.sleep(0.1)
    return [str(h[0])[:160] if h else None for h in all_]
def lines(w, key): return w.told(key)


with tempfile.TemporaryDirectory() as f, World("turns", f) as w:
    p = w.server("probe", admin=0); h = heard(ask(w, "free", 700, 701, 702), 30); got = lines(w, "free")
    check(in_turn(got) is None and len(got) == 9, "without the setting three calls overlap (the control)", got)
    p = w.swap(p, "kill", image="probe-turns", admin=0)

    h = heard(ask(w, "a", 700, 701, 702, 703), 40); got = lines(w, "a")
    check(in_turn(got) == [700, 701, 702, 703] and all(x and x.startswith("(200") for x in h), "with it they run one after the other, in the order they came", h, got)

    out = ask(w, "dies", 4000, 701, 702); time.sleep(0.5); p = w.swap(p, "kill", image="probe-turns", admin=0); again = heard(ask(w, "dies", 703), 60); got = lines(w, "dies"); order = in_turn(got)
    check(bool(order) and order[0] == 4000 and 703 in order and len(set(order)) == len(order) and again[0].startswith("(200"), "the server is killed: the call under way goes on first, then new ones", heard(out, 1), again, got)
    print("       heard by those that were there:", heard(out, 1))

    out = ask(w, "leaves", 15000, 701, 702); time.sleep(0.5); p = w.swap(p, "terminate", image="probe-turns", admin=0); h = heard(out, 5); again = heard(ask(w, "leaves", 703), 90); got = lines(w, "leaves"); order = in_turn(got)
    check(bool(order) and order[0] == 15000 and 703 in order and len(set(order)) == len(order) and again[0].startswith("(200"), "the server is told to leave: the same", h, again, got)
    print("       heard by those that were there:", h)

    big = w.call("big", "numbers", "1"); got = ",".join(lines(w, "big"))
    check(got.count("sql.integer_too_large") == 2 and "18446744073709551615 does not fit" in got and "9223372036854775807" in got, "a number that is too large is refused and not saved as nothing", big, got)

    p = w.swap(p, "kill", image="probe-turns-short", admin=0); out = ask(w, "late", 3300) ; more = ask(w, "late", 701, 702); h = heard(out + more, 30); time.sleep(9); got = lines(w, "late")
    # tale:3300 takes 6.6 s and an action may take 4: by its turn nobody waits for the others any more.
    check(in_turn(got) == [3300], "a call whose caller has given up never begins", h, got)
    print("       heard:", h)
print("BAD" if wrong else "all right")
raise SystemExit(bool(wrong))
