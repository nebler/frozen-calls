#!/usr/bin/env python3
"""The most bytes a saved call may have (FROZEN_SAVE_BYTES, docs/saved-calls.md). Usage and rules as in faults.py.

The test actor's action `grows` keeps 1, 2, 3 and 4 times v KB, with a write and a wait each time; `swells` 3, 3, 1 and 3 times."""
import collections
import faults
from faults import *

faults.TESTS.clear()
WAYS = [dict(FROZEN_JOIN_END=0), dict(FROZEN_JOIN_WAIT=1, FROZEN_KEY=key(OLD)), dict(NUMBERED=1), dict(NUMBERED=1, FROZEN_JOIN_WAIT=1)]
CODE = "wall.save_too_large"
def told(a): return [w for w, in a.rows("SELECT what FROM log ORDER BY id")] if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
def tables(a): return {n for n, in a.rows("SELECT name FROM sqlite_master")}
def failures(a, env):
    """What the database says of calls that failed: code and message."""
    return a.rows("SELECT fault_group || '.' || fault_code, fault_message FROM _calls WHERE state = 2" if "NUMBERED" in env else "SELECT code, message FROM _frozen_failed")
def open_(a, env): return [] if not {"_calls", "_frozen"} <= tables(a) else a.rows("SELECT length(place) FROM _calls WHERE state = 0 AND step > 0" if "NUMBERED" in env else "SELECT length(computer) FROM _frozen")
def sent(a): return open(a.folder + "/db.sent").read().splitlines() if os.path.exists(a.folder + "/db.sent") else []
def go(a, calls, program="everypoint", **env): return a.run(calls, image="probe", program=program, **env)
CHECKED = dict(program="everypoint-checked") # with the address checker, and three times as slow
def largest(a, calls, **env):
    """The bytes of the largest save of these calls: the least limit under which they end well."""
    low, high = 100, 1 << 20
    while high - low > 1:
        half = (low + high) // 2; a.clean(); code = go(a, calls, FROZEN_SAVE_BYTES=half, **env); assert code == 0
        if a.heard[0].startswith("ok"): high = half
        else: low = half
    return high


@test
def a_call_that_grows_too_large_ends_and_its_step_is_undone(a):
    wrong = []
    for env in WAYS:
        a.clean(); code = go(a, "grows:10,wait:300", FROZEN_SAVE_BYTES=40000, **env, **CHECKED); f = failures(a, env)
        if code or sorted(a.heard) != [f"error 10 {CODE}", "ok 300"] or told(a).count("round 1") != 1 or told(a).count("round 2") != 1 or "round 3" in told(a) or "after" not in told(a): wrong.append(f"{env}: exit {code}, {a.heard}, {told(a)}")
        if len(f) != 1 or f[0][0] != CODE or not 40000 < int(f[0][1].split(" bytes")[0].split()[-1]) < 50000 or "allows 40000" not in f[0][1] or open_(a, env): wrong.append(f"{env}: recorded {f}, {open_(a, env)} open")
        if f"ends: {f[0][1]}" not in a.err: wrong.append(f"{env}: nothing in the log")
    return wrong


@test
def the_limit_is_exact(a):
    # A save of so many bytes is kept, and the message names the bytes that were one too many.
    wrong = []
    for env in ({}, dict(NUMBERED=1)):
        n = largest(a, "wait:300", **env); a.clean(); go(a, "wait:300", FROZEN_SAVE_BYTES=n - 1, **env)
        if a.heard != [f"error 300 {CODE}"] or f"has to keep {n} bytes" not in a.err or f"allows {n - 1};" not in a.err: wrong.append(f"{env}: {n}, {a.heard}")
    return wrong


@test
def nothing_is_left_of_a_call_whose_first_save_is_too_large(a):
    wrong = []
    for env in WAYS:
        for calls in ("wait:300", "nap:300"): # a write first, and a wait first
            a.clean(); code = go(a, calls, FROZEN_SAVE_BYTES=100, **env, **CHECKED); f = failures(a, env)
            if code or a.heard != [f"error 300 {CODE}"] or told(a) or open_(a, env) or [c for c, _ in f] != [CODE] * ("NUMBERED" in env): wrong.append(f"{calls} {env}: exit {code}, {a.heard}, {told(a)}, {f}")
    return wrong


@test
def a_write_whose_wait_is_too_large_stays(a):
    # The memory comes into use after the write. With FROZEN_JOIN_WAIT=1 both would be one save, and the write must not go for that.
    wrong = []
    for env in WAYS:
        a.clean(); code = go(a, "fattens:30", FROZEN_SAVE_BYTES=30000, **env, **CHECKED)
        if code or a.heard != [f"error 30 {CODE}"] or told(a) != ["round 1"] or [c for c, _ in failures(a, env)] != [CODE] or open_(a, env): wrong.append(f"{env}: exit {code}, {a.heard}, {told(a)}, {failures(a, env)}")
        a.clean(); code = go(a, "fattens:30", FROZEN_SAVE_BYTES=60000, **env)
        if code or a.heard != ["ok 30"] or told(a) != ["round 1", "round 2"]: wrong.append(f"{env}, below the limit: exit {code}, {a.heard}, {told(a)}")
    return wrong


@test
def the_server_dies_at_every_moment_of_it(a):
    # The write of the step that did not fit never stays, wherever the server stops, and the failure is recorded once.
    wrong = []; seen = collections.Counter()
    for env in WAYS:
        env = dict(env, FROZEN_SAVE_BYTES=40000, FROZEN_CRASHED=2)
        for kill in range(1, 200):
            a.clean(); died = go(a, "grows:10", KILL=kill, **env)
            if died != 137: break
            mid = told(a); begun = "_calls" in tables(a) and (mid or a.rows("SELECT 1 FROM _calls")); go(a, "", **env); f = [c for c, _ in failures(a, env)]
            seen[len(mid), len(f)] += 1
            if "round 3" in mid + told(a) or begun and (told(a) != ["round 1", "round 2"] or f != [CODE] or open_(a, env)): wrong.append(f"{env} stopped at {kill}: {mid}, then {told(a)}, {f}, {open_(a, env)}")
        else: wrong.append(f"{env}: it never ended")
    if min(seen[0, 1], seen[1, 1], seen[2, 1]) < 3: wrong.append(f"moments: {seen}")
    return wrong


@test
def a_call_that_was_saved_under_a_higher_limit_goes_on(a):
    # Also when it was small in between: the server that found it above its limit leaves it alone.
    wrong = []; took = collections.Counter()
    for env in WAYS:
        for calls, limit in (("grows:10", 25000), ("swells:10", 40000)):
            for kill in range(8 + len(env), 200, 5):
                a.clean(); died = go(a, calls, KILL=kill, **env)
                if died != 137: break
                size = open_(a, env)
                if not size or size[0][0] <= limit: continue
                mid = told(a); code = go(a, "", FROZEN_SAVE_BYTES=limit, **env); took[calls] += 1
                if code or told(a) != ["round 1", "round 2", "round 3", "round 4"] or failures(a, env) or open_(a, env): wrong.append(f"{calls} {env} stopped at {kill} after {mid}, {size}: exit {code}, {told(a)}, {failures(a, env)}")
    return wrong + [f"only {took}"] * (min(took["grows:10"], took["swells:10"]) < 15)


@test
def a_storage_that_fails_meanwhile(a):
    # While the failure is recorded, and in the step before it. The write that did not fit is never there.
    wrong = []
    for env in WAYS:
        for what in ("end", "save", "begin") if "NUMBERED" not in env else ("save", "begin"):
            for n in (1, 2, 3):
                for how in ("before", "after", "late"):
                    a.clean(); code = go(a, "grows:10", FROZEN_SAVE_BYTES=40000, FAIL=f"{what}:{n}:{how}", may_miss=True, **env, **(CHECKED if n == 1 else {})); heard = a.heard
                    if open_(a, env): go(a, "", FROZEN_SAVE_BYTES=40000, **env)
                    f = [c for c, _ in failures(a, env)]
                    if code or told(a) != ["round 1", "round 2"] or f != [CODE] or heard not in ([f"error 10 {CODE}"], ["error 10 wall.unknown"], ["error 10 call.unknown"]): wrong.append(f"{env} {what}:{n}:{how}: exit {code}, {heard}, {told(a)}, {f}")
    return wrong


@test
def an_event_that_does_not_fit_is_not_sent(a):
    wrong = []
    for env in (dict(FROZEN_EFFECTS=1), dict(FROZEN_EFFECTS=1, NUMBERED=1)):
        a.clean(); go(a, "tells:1", **env); all_ = sent(a); a.clean(); code = go(a, "tells:1", FROZEN_SAVE_BYTES=20000, **env, **CHECKED); some = sent(a)
        if len(all_) != 5 or code or a.heard != [f"error 1 {CODE}"] or [e.split()[0] for e in some] != [e.split()[0] for e in all_[:3]] or [c for c, _ in failures(a, env)] != [CODE] or open_(a, env): wrong.append(f"{env}: exit {code}, {a.heard}, {[e[:60] for e in some]} of {[e[:60] for e in all_]}, {failures(a, env)}")
    return wrong


@test
def a_limit_that_nobody_reaches_costs_no_request(a):
    # The same texts with values of the same kinds and lengths, with both settings and without them.
    wrong = []
    for env in WAYS:
        sent = []
        for more in ({}, dict(FROZEN_SAVE_BYTES=1 << 30, FROZEN_SAVE_WARN_BYTES=1 << 30), dict(FROZEN_SAVE_WARN_BYTES=1)):
            a.clean(); code = go(a, "grows:10,wait:300,fail:1,sleep:idle", SEED=5, SQL=a.folder + "/sql", **env, **more); sent.append(open(a.folder + "/sql").read())
            if code: wrong.append(f"{env} {more}: exit {code}")
        if sent[1:] != sent[:2] or len(sent[0].splitlines()) < 30: wrong.append(f"{env}: other requests")
    return wrong


@test
def the_lower_mark_only_writes_a_line(a):
    wrong = []; line = "a call is saved with "
    for env in WAYS:
        a.clean(); code = go(a, "grows:10", FROZEN_SAVE_WARN_BYTES=60000, **env); lines = [l for l in a.err.splitlines() if line in l]
        if code or a.heard != ["ok 10"] or not 1 <= len(lines) <= 3 or any(int(l.split(line)[1].split()[0]) < 60000 for l in lines): wrong.append(f"{env}: exit {code}, {a.heard}, {lines}")
        a.clean(); go(a, "grows:10", **env)
        if line in a.err: wrong.append(f"{env}: a line without the setting")
    a.clean(); go(a, ",".join(["grows:10"] * 20), FROZEN_SAVE_WARN_BYTES=20000); lines = [l for l in a.err.splitlines() if line in l]
    if not 1 <= len(lines) <= 5: wrong.append(f"{len(lines)} lines for 20 calls in two seconds")
    return wrong


if __name__ == "__main__": main()
