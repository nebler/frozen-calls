#!/usr/bin/env python3
"""What the server does today with errors of Rivet that it misunderstands: the stories of docs/rivet-errors.md,
and what a limit on answers has to put right (docs/answer-limit-judged.md).

usage: rivet_errors.py [WORD]...      runs the stories whose name contains one of the words, all without arguments
Each story is judged twice: is this what happens today, as the page says, or what should happen? A story that has become
right prints "right": then its line in STORIES and on the page has to change. Exits with 1 if any story is not as it is noted.
PROGRAM=name takes another build of the server from build/bin, for example one with a repair.
"""
import os, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from faults import Actor

STORIES = []


def story(today):  # today: "wrong", or "right" once it is repaired
    def note(f): STORIES.append((f.__name__.replace("_", " "), f, today)); return f
    return note


def run(a, calls, **env):
    """One run of the test actor. `loops`: the actor stopped again and again. `hangs`: a caller waited for an hour."""
    a.code = a.run(calls, image="probe", program=os.environ.get("PROGRAM", "everypoint-checked"), may_miss=True, **env)
    a.loops, a.hangs = "the actor never stays up" in a.err, "a call never finished" in a.err
    if a.code == 3 and not (a.loops or a.hangs): raise AssertionError(a.err[-300:])
    a.told = {l.split()[1]: " ".join(l.split()[2:]) or ("unanswered" if l.startswith("un") else "answered") for l in a.heard}  # the last word that each caller heard
    a.stops = a.log.count("stopped")
    return a


def written(a): return [w for w, in a.rows("SELECT what FROM log ORDER BY id")]


def at_the_write(a, calls, nth, how, **env):
    """The fault hits the nth statement of the program itself, not one of the server's."""
    for n in range(1, 60):
        a.clean(); run(a, calls, FAIL=f"statement:{n}:{how}", **env)
        faults = [l for l in a.log if l.startswith("fault")]
        if not faults: raise AssertionError("the program's statement was never hit")
        nth -= "INTO log" in faults[0]
        if not nth: return a


NUMBERED = {"NUMBERED": 1}
BAD = "\udcff"  # one byte, 0xff, which is no text

# Each story returns "wrong" for what the page tells, "right" for what should happen, or anything else with what was seen.


@story("right")
def an_error_text_that_is_not_utf8_after_a_write(a, **env):
    run(a, "cut:1", **env)
    if a.loops and a.stops > 40: return "wrong"
    return "right" if not a.stops and not a.loops and a.told.get("1") not in (None, "answered", "call.unknown", "wall.unknown") else (a.stops, a.told)


@story("right")
def an_error_text_that_is_not_utf8_with_a_number(a): return an_error_text_that_is_not_utf8_after_a_write(a, **NUMBERED)


@story("right")
def an_error_text_that_is_not_utf8_before_any_write(a):
    run(a, "cut0:1")
    return "wrong" if a.hangs and not a.told else "right" if a.told.get("1") not in (None, "answered") and not a.hangs else a.told


@story("right")
def a_number_that_is_not_utf8_and_a_neighbour(a):
    run(a, f"wait:3000,wait:{BAD}1", **NUMBERED)
    return "wrong" if a.told.get("3000") == "call.unknown" else "right" if a.told.get("3000") == "answered" and a.told["\ufffd1"] == "call.bad_number" else a.told


@story("right")
def seven_numbers_that_are_not_utf8(a):
    run(a, ",".join(f"wait:{BAD}{i},quiet:" for i in range(7)), **NUMBERED)
    return "wrong" if a.stops == 1 else "right" if not a.stops else a.stops


@story("wrong")
def the_answer_to_a_begin_is_lost(a):
    run(a, "wait:100", FAIL="begin:1:never")
    return "wrong" if a.hangs and not a.told else "right" if a.told else a.log


@story("wrong")
def the_answer_about_the_job_is_lost(a):
    run(a, "wait:100,wait:200,wait:300", FAIL="job:1:never")
    return "wrong" if a.hangs and not a.told else "right" if len(a.told) == 3 else a.told


@story("right")
def a_numbered_call_ends_inside_a_begin_sent_as_text(a):
    run(a, "hold:900,early0:#1", NUMBERED="some", DURABLE=None)
    rows = a.rows("SELECT count(*) FROM _calls WHERE number = '#1' AND state IN (1, 2)")[0][0]
    return "wrong" if a.told.get("#1") == "answered" and not rows else "right" if rows or a.told.get("#1") != "answered" else a.told


@story("right")
def the_storage_asks_for_a_pause_seven_times_with_a_number(a):
    run(a, "wait:300", FAIL="begin:1:slow:7", **NUMBERED)
    first = next(l for l in a.log if l.startswith("heard_at")) if a.stops else ""
    return "wrong" if a.stops == 1 and first == "heard_at 0" else "right" if not a.stops else (a.stops, first)


@story("right")
def the_storage_asks_for_a_pause_and_the_server_leaves(a):
    """With a number there is no limit on asking again, but the time to leave is one."""
    seen = set()
    for n in range(37, 62, 5):
        a.clean(); run(a, "wait:100,wait:200", FAIL="begin:1:slow:400", LEAVE=n, **NUMBERED)
        seen.add("cut" if "cut" in a.log else "left" if a.code == 0 and any(l.startswith("left") for l in a.log) else a.code)
    return "wrong" if "cut" in seen else "right" if seen == {"left"} else seen


@story("right")
def the_storage_asks_for_a_pause_at_the_first_write(a):
    at_the_write(a, "wait:100", 1, "slow")
    return "wrong" if a.told["100"] == "wall.not_saved" and not written(a) else "right" if written(a) == ["before", "after"] else a.told


@story("right")
def a_page_that_cannot_be_read_is_the_programs_mistake(a, **env):
    at_the_write(a, "wait:100", 2, "old", **env)
    return "wrong" if a.told["100"] == "answered" and written(a) == ["before"] else "right" if written(a) == ["before", "after"] else (a.told, written(a))


@story("right")
def a_page_that_cannot_be_read_with_a_number(a): return a_page_that_cannot_be_read_is_the_programs_mistake(a, **NUMBERED)


@story("right")
def a_transaction_that_always_expires(a):
    run(a, "wait:100", FAIL="commit:2:expired:0", FROZEN_JOIN_END=0)
    return "wrong" if a.loops else "right" if not a.stops else a.stops


@story("right")
def the_engine_refuses_this_server(a):
    run(a, "", REJECTED=1)
    says = "serving 1 actor types" in a.err
    return "wrong" if a.code == 0 and says else "right" if a.code and not says else (a.code, says)


@story("wrong")
def rivet_does_not_let_the_actor_stop(a):
    run(a, "wait:100,quiet:,wait:200,quiet:,wait:300", FAIL="begin:1:before:7", NOSTOP=1, **NUMBERED)
    return "wrong" if set(a.told.values()) == {"call.unknown"} and not a.stops else "right" if a.stops or a.told.get("300") == "answered" else a.told


@story("right")
def one_refused_table_ends_the_start(a):
    run(a, "wait:100", FAIL="table:1:slow")
    return "wrong" if "a migration failed" in a.err else "right"


# An answer that comes late or never, and a limit on it (docs/answer-limit-judged.md): what holds with a limit of about 120 s.
LIMIT = 150_000  # ms by which every caller has to be told something
ONCE = ["before", "after"]


def told_in_time(a, number, data=ONCE):
    at = {l.split()[1]: int(m.split()[1]) for l, m in zip(a.log, a.log[1:]) if m.startswith("heard_at")}
    late = [n for n in a.told if at.get(n, 0) > LIMIT]
    untold = set(a.told.values()) <= {"wall.unknown", "call.unknown", "unanswered"}
    if sorted(written(a)) != sorted(data) and (written(a) or not untold): return written(a)  # a write that is there twice, or not at all although a caller heard "answered"
    if a.stops > 1 or a.loops or a.code not in (0, 3): return (a.code, a.stops)
    return "wrong" if late or a.hangs else "right" if len(a.told) == number and "answered" in a.told.values() or untold else a.told


def until(a, sign, calls, moments, **env):
    """Runs with the event `env` names ("END" or "LEAVE") at one moment after the other, until the log shows the sign."""
    what = env.pop("at")
    for n in moments:
        a.clean(); run(a, calls, **{what: n}, **env)
        if any(sign in l for l in a.log): return a
    raise AssertionError(f"never seen: {sign}")


@story("wrong")
def a_commit_whose_answer_is_five_minutes_late(a, **env):
    run(a, "wait:100", FAIL="commit:1:late", **env); assert any(l.startswith("late answer") for l in a.log)
    return told_in_time(a, 1)


@story("wrong")
def a_commit_whose_answer_is_late_with_a_number(a): return a_commit_whose_answer_is_five_minutes_late(a, **NUMBERED)


@story("wrong")
def a_commit_that_is_carried_out_five_minutes_late(a, **env):
    run(a, "wait:100", FAIL="commit:1:held", **env)
    return told_in_time(a, 1)


@story("wrong")
def a_commit_that_is_carried_out_late_with_a_number(a): return a_commit_that_is_carried_out_five_minutes_late(a, **NUMBERED)


@story("wrong")
def a_first_statement_whose_answer_is_late(a):
    """A call that has saved nothing: its write is there, and nobody may do it again."""
    at_the_write(a, "wait:100", 1, "late", DURABLE=None)
    return told_in_time(a, 1, ONCE if a.told.get("100") == "answered" else ONCE[:1])


@story("wrong")
def a_begin_whose_answer_is_late(a):
    run(a, "wait:100,wait:200", FAIL="begin:1:late")
    n = written(a)
    if n.count("before") > 2 or n.count("after") > 2: return n
    return told_in_time(a, 2, n)


@story("wrong")
def the_job_is_deleted_five_minutes_late(a):
    """The next call may start only when it is sure of a job, also if the DELETE still comes."""
    run(a, "wait:7000,pass:30000,wait:400000,pass:200000,wait:400001", FAIL="unjob:1:held")
    if "a job is deleted under an open call" in a.log: return "a call without a job"
    at = {l.split()[1]: int(m.split()[1]) for l, m in zip(a.log, a.log[1:]) if m.startswith("heard_at")}
    if a.told.get("400000") == "answered" and at["400000"] > 430000 + LIMIT: return "wrong"
    return "right" if a.told.get("400001") == "answered" and written(a).count("after") == written(a).count("before") else a.told


@story("right")
def a_late_answer_to_a_life_that_is_over(a, **env):
    until(a, "to an earlier life", "wait:100", range(36, 60), at="END", FAIL="commit:1:late", **env)
    return "right" if a.code == 0 and written(a) == ONCE else (a.code, written(a), a.err[-300:])


@story("right")
def a_late_answer_to_a_life_that_is_over_with_a_number(a): return a_late_answer_to_a_life_that_is_over(a, **NUMBERED)


@story("wrong")
def sixty_four_answers_that_never_come(a):
    """They take all places of the actor, and a call that has nothing to do with them waits for ever."""
    run(a, ",".join(f"waits:{3000 + i}" for i in range(64)) + ",pass:200000,wait:200", FAIL="wait:1:never:64")
    return "wrong" if a.hangs and "200" not in a.told else "right" if a.told.get("200") == "answered" else a.told.get("200")


@story("wrong")
def a_server_that_leaves_while_an_answer_is_missing(a, **env):
    until(a, "fault commit", "wait:100", range(36, 60), at="LEAVE", FAIL="commit:1:never", **env)
    return "wrong" if "cut" in a.log else "right" if a.code == 0 and any(l.startswith("left") for l in a.log) else (a.code, a.log)


@story("wrong")
def a_server_that_leaves_while_an_answer_is_missing_with_a_number(a): return a_server_that_leaves_while_an_answer_is_missing(a, **NUMBERED)


def nothing_is_left(a):
    """The new life says that the old one is over: whoever waited there is told, and what it held is given back."""
    return a.err.count("the actor has started again") == 2 and any(l.startswith("kept 0 actors 0 regions 0 transactions") for l in a.log)


@story("right")
def the_end_of_the_actor_is_not_reported(a, **env):
    """Its calls must not go on here in a life that is over, beside the new one."""
    until(a, "unanswered 101000", "wait:100000,wait:101000", range(56, 80), at="END", NOEND=1, **env)
    tries = sum(l.startswith("after_end") and "reply" not in l for l in a.log)
    if sorted(written(a)) != sorted(ONCE * 2): return written(a)
    return "wrong" if tries else "right" if env or nothing_is_left(a) else (a.log, a.err[-300:])


@story("right")
def the_end_of_the_actor_is_not_reported_with_a_number(a): return the_end_of_the_actor_is_not_reported(a, **NUMBERED)


@story("right")
def a_new_life_starts_beside_a_busy_one(a):
    """No fault: the actor is told to stop, one of its calls may finish for longer than Rivet waits, and the end is never told."""
    until(a, "the end is not reported", "wait:40000,wait:100000", range(36, 60), at="STOP", FROZEN_FINISH_MS=60000); assert "cut" in a.log
    if sorted(written(a)) != sorted(ONCE * 2): return written(a)
    return "wrong" if sum(l.startswith("after_end") and "reply" not in l for l in a.log) else "right" if nothing_is_left(a) else (a.log, a.err[-300:])


@story("right")
def a_late_answer_to_a_life_beside_the_new_one(a, **env):
    """The commit is answered when its call has long gone on in the new life."""
    until(a, "to an earlier life", "wait:100,wait:100000", range(36, 60), at="STOP", FAIL="commit:1:late", LATE_MS=40000, **env); assert "the end is not reported" in a.log
    tries = [l for l in a.log if l.startswith("after_end") and "reply" not in l]
    return "right" if a.code == 0 and sorted(written(a)) == sorted(ONCE * 2) and not tries else (a.code, written(a), tries, a.err[-300:])


@story("right")
def a_late_answer_to_a_life_beside_the_new_one_with_a_number(a): return a_late_answer_to_a_life_beside_the_new_one(a, **NUMBERED)


@story("right")
def what_the_stand_in_takes_for_a_text(a):
    """Its rule has to be the one of Rust, where Rivet's library checks."""
    for raw in (b"7", b"7\xc3\xa9", b"7\xe2\x82\xac", b"7\xf0\x9f\x98\x80", b"7\xed\x9f\xbf", b"7\xf4\x8f\xbf\xbf", b"7\xc3", b"7\xc0\x80", b"7\xe0\x80\x80", b"7\xed\xa0\x80", b"7\xf4\x90\x80\x80", b"7\xf0\x80\x80\x80", b"7\x80", b"7\xe2\x82", b"7\xf8\x88\x80\x80\x80"):
        try: raw.decode(); good = True
        except UnicodeDecodeError: good = False
        a.clean(); run(a, "input:" + os.fsdecode(raw), **NUMBERED)
        if ("not UTF-8" in a.log or "call.bad_number" in a.told.values()) == good: return f"{raw} was taken for {'broken' if good else 'good'}"
    return "right"


def one(s):
    name, f, today = s
    with tempfile.TemporaryDirectory() as folder:
        try: seen = f(Actor(folder))
        except Exception as e: seen = f"{type(e).__name__}: {e}"
    print(f"{'ok ' if seen == today else 'BAD'} {name}: {seen}" + f", noted as {today}" * (seen != today), flush=True)
    return seen == today


def main(stories):
    chosen = [s for s in stories if not sys.argv[1:] or any(w in s[0] for w in sys.argv[1:])]
    if not chosen: sys.exit("no such story")
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", 4))) as pool: done = list(pool.map(one, chosen))
    print(f"{sum(done)} of {len(done)} as noted"); sys.exit(not all(done))


if __name__ == "__main__": main(STORIES)
