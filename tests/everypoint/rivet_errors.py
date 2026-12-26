#!/usr/bin/env python3
"""What the server does today with errors of Rivet that it misunderstands: the stories of docs/rivet-errors.md.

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
    a.told = {l.split()[1]: " ".join(l.split()[2:]) or "answered" for l in a.heard}  # the last word that each caller heard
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


@story("wrong")
def a_numbered_call_ends_inside_a_begin_sent_as_text(a):
    run(a, "hold:900,early0:#1", NUMBERED="some", DURABLE=None)
    rows = a.rows("SELECT count(*) FROM _calls WHERE number = '#1' AND state IN (1, 2)")[0][0]
    return "wrong" if a.told.get("#1") == "answered" and not rows else "right" if rows or a.told.get("#1") != "answered" else a.told


@story("right")
def the_storage_asks_for_a_pause_seven_times_with_a_number(a):
    run(a, "wait:300", FAIL="begin:1:slow:7", **NUMBERED)
    first = next(l for l in a.log if l.startswith("heard_at")) if a.stops else ""
    return "wrong" if a.stops == 1 and first == "heard_at 0" else "right" if not a.stops else (a.stops, first)


@story("wrong")
def the_storage_asks_for_a_pause_at_the_first_write(a):
    at_the_write(a, "wait:100", 1, "slow")
    return "wrong" if a.told["100"] == "wall.not_saved" and not written(a) else "right" if written(a) == ["before", "after"] else a.told


@story("right")
def a_page_that_cannot_be_read_is_the_programs_mistake(a, **env):
    at_the_write(a, "wait:100", 2, "old", **env)
    return "wrong" if a.told["100"] == "answered" and written(a) == ["before"] else "right" if written(a) == ["before", "after"] else (a.told, written(a))


@story("right")
def a_page_that_cannot_be_read_with_a_number(a): return a_page_that_cannot_be_read_is_the_programs_mistake(a, **NUMBERED)


@story("wrong")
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


@story("wrong")
def one_refused_table_ends_the_start(a):
    run(a, "wait:100", FAIL="table:1:slow")
    return "wrong" if "a migration failed" in a.err else "right"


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


if __name__ == "__main__":
    chosen = [s for s in STORIES if not sys.argv[1:] or any(w in s[0] for w in sys.argv[1:])]
    if not chosen: sys.exit("no such story")
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", 4))) as pool: done = list(pool.map(one, chosen))
    print(f"{sum(done)} of {len(done)} as noted"); sys.exit(not all(done))
