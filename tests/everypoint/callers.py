#!/usr/bin/env python3
"""What a caller can do to the other callers of the same actor: the stories of docs/callers-judged.md.

usage: callers.py [WORD]...      runs the stories whose name contains one of the words, all without arguments
As in rivet_errors.py: "wrong" is what the page tells of today, "right" is what should happen. Exits with 1 if any story is not
as it is noted. PROGRAM=name takes another build of the server from build/bin. SEEDS=n: how many runs with random arguments.
"""
import os, random, resource, subprocess, sys
from rivet_errors import NUMBERED, main, run, written

STORIES = []


def story(today):
    def note(f): STORIES.append((f.__name__.replace("_", " "), f, today)); return f
    return note


def text(s):
    b = s.encode(); return (bytes([0x60 + len(b)]) if len(b) < 24 else bytes([0x78, len(b)])) + b


def numbered(value, number, spaces=0):
    """The arguments [value, {frozen_call: number}]. The test actor reads the digits of the value and no spaces behind them."""
    head = b"\x79" + (len(value) + spaces).to_bytes(2, "big") + value.encode() if spaces else text(value)
    return "0x82" + head.hex() + (f"~{spaces}~" if spaces else "") + (b"\xa1" + text("frozen_call") + text(number)).hex()


def heard_at(a, name): return next(int(m.split()[1]) for l, m in zip(a.log, a.log[1:]) if m.startswith("heard_at") and l.split()[1] == name)


def rows(a, where="1"): return a.rows(f"SELECT count(*) FROM _calls WHERE {where}")[0][0]


# ---- harm to the whole server

@story("wrong")
def big_inputs_of_waiting_calls_are_not_counted(a):
    """60 inputs of 60,000 bytes at once, where all calls of an actor together may hold 1 MB."""
    run(a, ",".join("wait:" + numbered(str(3000 + i), f"n{i}", 60000) for i in range(60)), FROZEN_ACTOR_BYTES=1000000)
    refused = sum("too_m" in w for w in a.told.values())
    return "wrong" if not refused and len(a.told) == 60 else "right" if refused >= 40 else refused


@story("wrong")
def four_times_as_many_new_numbers_cost_far_more_than_four_times(a):
    """In processor time of the server, whose one thread serves all actors."""
    def cost(n):
        a.clean(); before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime
        code = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1])\nfrom rivet_errors import *\nimport resource\na = run(Actor(sys.argv[2]), ','.join(f'wait:{100000 + i}' for i in range(int(sys.argv[3]))), NUMBERED=1)\n"
                               "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime, len(a.told))", os.path.dirname(os.path.abspath(__file__)), a.folder, str(n)],
                              env=dict(os.environ, PROGRAM=os.environ.get("PROGRAM_FAST", "everypoint")), capture_output=True, text=True)
        used, told = code.stdout.split(); assert int(told) == n
        return float(used)
    few, many = cost(300), cost(1200)
    print(f"      300 numbers: {few:.2f} s, 1,200: {many:.2f} s, {many / few:.0f} times as much")
    return "wrong" if many > 8 * few else "right"


# ---- harm to the callers of one actor

FULL = {"FROZEN_ACTOR_CALLS": 20, "HOURS": 2}


@story("right")
def those_who_wait_for_one_answer_fill_the_actor(a):
    """Each costs its sender one small request, and nothing at all after that. They are let go when an action's time is over (300 s), and somebody else gets in."""
    run(a, "wait:3000000,quiet:," + ",".join(["_attach:3000000"] * 30) + ",quiet:,pass:335000,wait:200", **FULL, **NUMBERED)
    return "wrong" if a.told["200"] == "wall.too_many_calls" else "right" if a.told["200"] == "answered" else a.told


@story("right")
def a_full_actor_does_not_take_a_cancel(a):
    """So nobody can end the call that they all wait for."""
    run(a, "wait:3000000,quiet:," + ",".join(["_attach:3000000"] * 30) + ",quiet:,_cancel:3000000", **FULL, **NUMBERED)
    last = [l for l in a.heard if "3000000" in l][-1]
    return "wrong" if last == "ok 3000000" else "right" if "cancelled" in last else last


@story("wrong")
def one_long_numbered_call_holds_up_the_others(a):
    """90 ms, 90 ms and 90 ms of waiting, too short to be saved as a wait, and three commits."""
    run(a, "rounds:90,input:7", COMMIT_MS=25, **NUMBERED)
    alone, behind = heard_at(a, "90"), heard_at(a, "7")
    return "wrong" if behind >= alone > 200 else "right" if behind < alone else (alone, behind)


@story("right")
def one_long_call_without_a_number_holds_up_nobody(a):
    run(a, "rounds:90,input:7", COMMIT_MS=25)
    return "right" if heard_at(a, "7") == 0 else heard_at(a, "7")


@story("wrong")
def a_stranger_cancels_a_number_before_its_call_comes(a):
    run(a, f"_cancel:0x81{text('order-17').hex()},quiet:,wait:" + numbered("100", "order-17"))
    return "wrong" if a.told["arg1"] == "call.cancelled" and not written(a) else "right" if written(a) == ["before", "after"] else a.told


@story("wrong")
def a_stranger_uses_a_number_first(a):
    run(a, "input:" + numbered("9", "order-17") + ",quiet:,wait:" + numbered("100", "order-17"))
    return "wrong" if a.told["arg1"] == "call.conflict" and not written(a) else "right" if written(a) == ["before", "after"] else a.told


@story("wrong")
def every_cancel_of_an_unknown_number_leaves_a_row_for_ever(a):
    run(a, ",".join(f"_cancel:{i}" for i in range(50)) + ",pass:20000,input:99", CALL_KEEP_MS=1000, **NUMBERED)
    a.run("", image="probe", CALL_KEEP_MS=1000, WALL_S=999999)  # long after the time for which answers are kept
    return "wrong" if rows(a, "number != '99'") == 50 else "right" if not rows(a, "number != '99'") else rows(a)


# ---- what does no harm, or no more than its share

@story("right")
def many_who_fetch_an_answer_disturb_nobody(a):
    """More than Rivet lets wait. Only 32 of them ask at a time, so its queue never gets full."""
    run(a, "wait:#100,quiet:,pass:20000," + ",".join(["_peek:#100"] * 400) + ",wait:300,wait:#301", NUMBERED="some")
    ok = set(a.told.values()) == {"answered"} and not a.stops and "queue full" not in a.log
    return "right" if ok and max(heard_at(a, "300"), heard_at(a, "#301")) < 21000 else (a.told, a.stops)


@story("right")
def a_cancel_gets_through_a_crowd(a):
    run(a, "wait:3000000,quiet:," + ",".join(f"input:{i}" for i in range(300)) + ",_cancel:3000000", HOURS=2, **NUMBERED)
    return "right" if a.told["3000000"] == "call.cancelled" and heard_at(a, "3000000") < 1000 else a.told["3000000"]


def any_value(r, deep=0):
    k = r.randrange(12 if deep < 6 else 5); more = lambda: any_value(r, deep + 1)
    if k < 2: return text(r.choice(["frozen_call", "frozen_reply", "value", "a", "n%d" % r.randrange(9), "ask:x", "due:1", "frozen_from", ""]))
    if k == 2: return bytes([r.randrange(24)])
    if k == 3: return bytes([r.choice([0x18, 0x19, 0x1a, 0x1b, 0x38, 0xf4, 0xf6, 0xf7, 0xf9, 0xfb])]) + r.randbytes(r.choice([1, 2, 4, 8]))
    if k == 4: return b"\x43abc"
    if k < 8: n = r.randrange(4); return bytes([0x80 + n]) + b"".join(more() for _ in range(n))
    if k < 10: n = r.randrange(4); return bytes([0xa0 + n]) + b"".join(more() for _ in range(2 * n))
    if k == 10: return b"\x9f" + more() + b"\xff"
    return r.choice([b"\x5b", b"\x7b", b"\x9b", b"\xbb", b"\x7f", b"\xbf", b"\xc0" * r.randrange(80), b"\x81" * r.randrange(80)]) + r.randbytes(r.randrange(10))


def any_arguments(r):
    b = b"\x82" + any_value(r) + b"\xa1" + text("frozen_call") + text(r.choice(["n1", "n2", "n%d" % r.randrange(999), "\n"])) if r.random() < .5 else b"\x81" + any_value(r) if r.random() < .5 else any_value(r)
    b = bytearray(b or b"\0")
    if r.random() < .5:
        for _ in range(r.randrange(1, 4)): b[r.randrange(len(b))] = r.choice([0, 0xff, 0x7f, 0x9f, 0xbf, 0x1b, r.randrange(256)])
    return bytes(b[:r.randrange(1, len(b) + 1)] if r.random() < .2 else b)


@story("right")
def broken_and_random_arguments_harm_nobody(a):
    """150 requests in each run, ordinary ones and all reserved names, with the address checker. The neighbour is answered and the actor stays."""
    names = ["input", "_attach", "_peek", "_cancel", "_visit", "_needed", "_thanks", "_frozen", "_store"]
    for seed in range(int(os.environ.get("SEEDS", 25))):
        r = random.Random(seed); a.clean()
        run(a, ",".join(f"{r.choice(names)}:0x{any_arguments(r).hex()}" for _ in range(150)) + ",quiet:,wait:100")
        if a.code or a.stops or a.hangs or a.told.get("100") != "answered" or len(a.told) != 151: return seed, a.code, a.stops, a.hangs, len(a.told), a.err[-300:]
    return "right"


if __name__ == "__main__": main(STORIES)
