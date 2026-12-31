#!/usr/bin/env python3
"""Actors whose actions take turns (Config.one_at_a_time, docs/turns.md), and numbers that SQLite cannot store. Usage and rules as in faults.py.

The images probe-turns and probe-turns-b are the test actor with that setting. Its action `tale` writes three lines with two waits of v ms
between them; the numbers in the lines tell whose they are. Between the lines of one call there may be none of another. Waits of 150 ms and
more are saved. Calls with a number are tested much further by tests/calls/turns.sh, and so are planned ones."""
import collections
import faults
from faults import *

faults.TESTS.clear()
WAYS = [dict(FROZEN_JOIN_END=0), dict(FROZEN_JOIN_WAIT=1, FROZEN_KEY=key(OLD)), dict(NUMBERED=1), dict(NUMBERED=1, FROZEN_JOIN_WAIT=1, FROZEN_KEY=key(OLD))]
CHECKED = dict(program="everypoint-checked")
PACKED = [dict(FROZEN_EXAMPLES=2), dict(FROZEN_EXAMPLES=2, NUMBERED=1)] # the record of a call that waits ends early: what others read of it has to be in what is left
def tale(v): one = 10 + v % 7 + 1; return [f"A0 {v}", f"A1 {one}", f"A2 {one * 10 + v % 7 + 2}"]
def told(a): return [w for w, in a.rows("SELECT what FROM log ORDER BY id")] if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
def go(a, calls, image="probe-turns", program="everypoint", **env): return a.run(calls, image=image, program=program, **env)
def in_turn(lines):
    """The numbers of the tales in these lines, in order, or 0 if one is not whole or another is inside it."""
    out = []
    while lines:
        v = int(lines[0].split()[1]) if lines[0].startswith("A0 ") else 0
        if not v or lines[:3] != tale(v): return 0
        out.append(v); lines = lines[3:]
    return out


@test
def one_after_the_other_in_the_order_they_came(a):
    wrong = []; calls = "tale:155,tale:150,tale:153,tale:152"
    for env in WAYS + PACKED + [dict(DURABLE=0), dict(NUMBERED="some")]:
        some = calls.replace("tale:150", "tale:#150").replace("tale:152", "tale:#152") if env.get("NUMBERED") == "some" else calls # with and without a number in one line
        a.clean(); code = go(a, some, **env, **CHECKED)
        if code or in_turn(told(a)) != [155, 150, 153, 152] or len(a.heard) != 4 or any(not h.startswith("ok") for h in a.heard): wrong.append(f"{env}: exit {code}, {a.heard}, {told(a)}")
        a.clean(); go(a, some, image="probe", **env) # the same actor without the setting: they overlap, so this test sees the difference
        if in_turn(told(a)) or len(told(a)) != 12: wrong.append(f"{env} without the setting: {told(a)}")
    return wrong


@test
def the_server_dies_at_every_moment(a):
    # What was under way goes on first. What had not started is lost with its caller, and never found half done.
    wrong = []; seen = collections.Counter()
    for env in WAYS:
        for kill in range(1, 400):
            a.clean(); died = go(a, "tale:150,tale:151,tale:152", KILL=kill, **env)
            if died != 137: break
            mid = told(a); code = go(a, "tale:160,tale:155", **env); got = in_turn(told(a))
            seen[len(mid)] += 1
            if code or not got or got[-2:] != [160, 155] or got[:-2] != [150, 151, 152][:len(got) - 2] or len(got) - 2 < (len(mid) + 2) // 3 or [h.split()[0] for h in a.heard] != ["ok"] * 2: wrong.append(f"{env} stopped at {kill} after {mid}: exit {code}, {a.heard}, {told(a)}")
        else: wrong.append(f"{env}: it never ended")
    return wrong + [f"moments: {seen}"] * (len(seen) < 10)


@test
def the_storage_fails_once(a):
    wrong = []; n = collections.Counter()
    for env in WAYS:
        for what in ("begin", "statement", "save", "wait", "commit", "end", "job", "any"):
            for nth in (1, 2, 4):
                for how in ("refuse", "before", "after", "queue"):
                    a.clean(); code = go(a, "tale:150,tale:151,tale:152", FAIL=f"{what}:{nth}:{how}", may_miss=True, **env)
                    if not any(l.startswith("fault") for l in a.log): continue
                    if code: wrong.append(f"{env} {what}:{nth}:{how}: exit {code}"); continue
                    n[what] += 1; heard = list(a.heard); go(a, "", **env); lines = told(a)
                    # A step that nobody could save ends its call there; the next one starts only after that.
                    order = [int(l.split()[1]) for l in lines if l.startswith("A0 ")]; whole = in_turn(lines)
                    if order != sorted(order) or len(heard) != 3 or (not whole and not any(h.startswith("error") for h in heard)): wrong.append(f"{env} {what}:{nth}:{how}: {heard}, {lines}")
                    starts = [i for i, l in enumerate(lines) if l.startswith("A0 ")] + [len(lines)]
                    if any(lines[s:e] != tale(int(lines[s].split()[1]))[:e - s] for s, e in zip(starts, starts[1:])): wrong.append(f"{env} {what}:{nth}:{how}: mixed, {lines}")
    return wrong + [f"faults: {n}"] * (min(n[w] for w in ("begin", "statement", "save", "commit", "any")) < 10)


@test
def one_that_crashes_or_fails_lets_the_next_one_go(a):
    wrong = []
    for env in WAYS + [dict(DURABLE=0)]:
        for bad in ("trap:1", "fail:1", "early:1", "loop:1", "badsql:1"):
            a.clean(); code = go(a, f"{bad},tale:10,{bad.replace('1', '2')},tale:11", **env, **CHECKED); lines = told(a)
            tales = [l for l in lines if l[0] == "A"]
            if code or in_turn(tales) != [10, 11] or len(a.heard) != 4 or " ".join(tale(10)) not in " ".join(lines): wrong.append(f"{env} {bad}: exit {code}, {a.heard}, {lines}")
    return wrong


@test
def the_same_number_twice(a):
    # Somebody who asks again for a call in the line waits for that one call. Who asks for one that is over gets its answer at once,
    # although another call is under way.
    wrong = []
    for env in WAYS[2:]:
        a.clean(); code = go(a, "tale:10,tale:11,tale:11,tale:12,tale:11,tale:10", **env, **CHECKED)
        if code or in_turn(told(a)) != [10, 11, 12] or sorted(a.heard) != sorted(["ok 10"] * 2 + ["ok 11"] * 3 + ["ok 12"]): wrong.append(f"{env}: exit {code}, {a.heard}, {told(a)}")
        a.clean(); go(a, "tale:10", **env); code = go(a, "wait:60000,tale:10,tale:11", **env, **CHECKED) # wait:60000 takes a minute
        if code or a.heard != ["ok 10", "ok 60000", "ok 11"]: wrong.append(f"{env}, a call that is over: exit {code}, {a.heard}")
    return wrong


@test
def who_waits_too_long_is_told_and_nothing_of_it_runs(a):
    # The actor's calls may take 300 s. With a number the table tells its caller, without one Rivet has done so (GAVE_UP).
    wrong = []
    for env in WAYS[2:]:
        a.clean(); code = go(a, "wait:400000,tale:10", FROZEN_MAX_WAIT_MS=3600000, **env, **CHECKED); go(a, "", **env)
        if code or not any(h.startswith("error 10 call.unknown") for h in a.heard + a.err.splitlines()) and "A0 10" in told(a): wrong.append(f"{env}: exit {code}, {a.heard}, {told(a)}")
        if told(a) != ["before", "after"]: wrong.append(f"{env}: {told(a)}")
    for env in WAYS[:2] + [dict(DURABLE=0)]:
        a.clean(); code = go(a, "tale:10,tale:11,tale:12", GAVE_UP=2, **env, **CHECKED)
        if code or in_turn(told(a)) != [10, 12]: wrong.append(f"{env}: exit {code}, {a.heard}, {told(a)}")
        a.clean(); code = go(a, "tale:10,tale:11", GAVE_UP=1, **env) # one that has started goes on, as always
        if code or in_turn(told(a)) != [10, 11]: wrong.append(f"{env}, the first: exit {code}, {a.heard}, {told(a)}")
    return wrong


@test
def a_server_that_leaves(a):
    # The one under way goes on elsewhere, or ends here. Those in the line are told that nothing of them was run, or run whole. And it is gone soon.
    wrong = []; seen = collections.Counter()
    for env in WAYS + PACKED + [dict(NUMBERED="some")]:
        for wait in (10, 200, 3000, 60000):
            for leave in range(3, 60, 3):
                calls = [wait + i for i in range(3)]; a.clean(); code = go(a, ",".join(f"tale:{'#' * (env.get('NUMBERED') == 'some' and i < 2)}{v}" for i, v in enumerate(calls)), LEAVE=leave, **env, **(CHECKED if env in PACKED else {})); heard = list(a.heard); left = [int(l.split()[1]) for l in a.log if l.startswith("left ")]
                again = go(a, "", **env); got = in_turn(told(a)) if told(a) else []; seen["left"] += len(left)
                if wait < 300 and any(ms > 2100 for ms in left): wrong.append(f"{env} {wait} ms, leaves at {leave}: gone only after {left} ms")
                never = [int(h.split()[1]) for h in heard if "wall.not_started" in h]; seen["not started"] += len(never); seen["whole"] += len(got or [])
                if code or again or got == 0 or got != calls[:len(got)] or set(never) & set(got) or any(h.startswith("ok") and int(h.split()[1]) not in got for h in heard): wrong.append(f"{env} {wait} ms, leaves at {leave}: exit {code} {again}, {heard}, {told(a)}")
    return wrong + [f"seen: {seen}"] * (seen["not started"] < 20 or seen["whole"] < 100 or seen["left"] < 100)


@test
def a_saved_call_whose_program_is_missing_holds_the_others_back(a):
    # It is half done, and another call would see that. Once the program is there it goes on, and then the others.
    wrong = []
    for env in WAYS:
        for kill in range(20, 60, 8):
            a.clean(); go(a, "tale:10", KILL=kill, **env); mid = told(a); step = a.rows("SELECT count(*) FROM _frozen")[0][0] + a.rows("SELECT count(*) FROM _calls WHERE state = 0 AND step > 0")[0][0]
            if not step: continue
            code = go(a, "tale:20", image="probe-turns-b", HOURS=2, **env)
            if told(a) != mid: wrong.append(f"{env} at {kill}: after {mid} the other program wrote {told(a)}")
            code = go(a, "tale:11", **env)
            if code or in_turn(told(a)) != [10, 11]: wrong.append(f"{env} at {kill}: exit {code}, {told(a)}")
    return wrong


@test
def a_program_that_did_not_have_the_setting(a):
    # Several calls are open when the server with the setting starts. All of them go on, and new ones wait for all.
    wrong = []
    for env in WAYS:
        for kill in (60, 80, 100):
            a.clean(); os.makedirs(a.folder + "/images"); on = dict(env, FROZEN_IMAGES=a.folder + "/images"); go(a, "tale:150,tale:151,tale:152", image="probe", KILL=kill, **on); n = len(told(a))
            code = go(a, "tale:160,tale:155", **on); lines = told(a)
            if code or n < 2 or in_turn(lines[-6:]) != [160, 155] or len(lines) % 3 or sorted(a.heard) != ["ok 155", "ok 160"]: wrong.append(f"{env} {kill}: {n} lines, then exit {code}, {a.heard}, {lines}, {a.err[-300:]}")
    return wrong


@test
def many_wait_in_the_line(a):
    # More than the actor may have: those are refused, and the others all run, in order. Their input counts as memory.
    wrong = []
    for env in WAYS[:3]:
        calls = ",".join(f"tale:{10 + i}" for i in range(200)); a.clean(); code = go(a, calls, FROZEN_ACTOR_CALLS=150, **env); got = in_turn(told(a))
        if code or not got or got != sorted(got) or len(got) < 100 or sum(h.startswith("error") for h in a.heard) != 200 - len(got): wrong.append(f"{env}: exit {code}, {len(got or [])} ran, {collections.Counter(h.split()[0] for h in a.heard)}")
    a.clean(); code = go(a, "wait:300," + ",".join(["input:8*60000"] * 40), FROZEN_ACTOR_BYTES=1000000)
    if code or not 15 < sum(h.startswith("ok") for h in a.heard) < 30: wrong.append(f"memory: exit {code}, {collections.Counter(' '.join(h.split()[:1] + h.split()[2:]) for h in a.heard)}")
    return wrong


@test
def a_number_that_the_database_cannot_store(a):
    # The program is told, in the words of Rivet's kit, and nothing else is written for it.
    wrong = []
    for env in WAYS + [dict(DURABLE=0)]:
        a.clean(); code = go(a, "numbers:1", image="probe", **env, **CHECKED); big = "%d does not fit: SQLite integers end at 9223372036854775807"
        rows = a.rows("SELECT what, typeof(what) FROM log ORDER BY id")
        want = ["9223372036854775807", "told sql.integer_too_large", big % 2**63, "told sql.integer_too_large", big % (2**64 - 1), "told wall.bad_query", "a value of a kind that this server does not know", "after"]
        if code or [w for w, _ in rows] != want or a.heard != ["ok 1"]: wrong.append(f"{env}: exit {code}, {a.heard}, {rows}")
    return wrong


if __name__ == "__main__": main()
