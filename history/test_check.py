#!/usr/bin/env python3
"""The judge is judged: one good story passes, stories with one fault each are broken by exactly the right rule, and a
story with missing lines, a missing writer or an unreached moment does not count."""
import copy
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import check
import history as H

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1_000_000_000


# One line of a story: (writer or server, event, actor, call, other fields). `n` names a line so that a fault can change it.
def line(who, event, actor=None, call=None, n=None, **f):
    return dict(f, who=who, event=event, actor=actor, call=call, n=n)


def commit(server, event, actor, call, n=None, **f):
    """A commit as three writers' lines: the server before, the journal, the server after."""
    parent = {k: f[k] for k in ("parent_call",) if k in f}
    return [line(server, "accepting" if event == "accepted" else "saving", actor, call, life=f["life"], step=f["step"], **parent),
            line("journal", event, actor, call, n=n and "J " + n, **f),
            line(server, event, actor, call, n=n and "S " + n, **f)]


def woke(server, actor, life, build="b1", wall_ns=0):
    f = dict(life=life, build=build, wall_ns=wall_ns)
    return [line("journal", "woke", actor, **f), line(server, "woke", actor, n="woke %s %d" % (actor, life), **f)]


def outward():
    """Actor `d`: c6 schedules a call and asks the service `mail`. s5 stops after sending. s6 sends again, `mail` drops the repeat.
    Then a broadcast, which one of two clients sees. The scheduled call runs when it is due."""
    one, two = dict(life=1, build="b1"), dict(life=2, build="b1")
    row = dict(effect="due:c6.1", kind="schedule", to="d", input_hash="i61", due_ns=50 * S)
    ask, tell = dict(effect="c6#2", to="mail", input_hash="m2"), dict(effect="c6#4", to="d", input_hash="m4")
    return sum([
        woke("s5", "d", 1), [line("driver", "sent", "d", "c6", attempt=1, input_hash="i6")],
        commit("s5", "accepted", "d", "c6", step=0, input_hash="i6", **one),
        [line("journal", "effect", "d", "c6", step=1, n="row", **row, **one)],
        commit("s5", "saved", "d", "c6", step=1, value_hash="v61", n="save c6", **one),
        commit("s5", "effect", "d", "c6", step=2, kind="request", n="ask", **ask, **one),
        [line("s5", "sending", "d", "c6", life=1, n="send 1", **ask),
         line("receiver:mail", "performed", "d", effect="c6#2", input_hash="m2", n="mail"), line("driver", "stop", server="s5")],
        woke("s6", "d", 2),
        [line("s6", "loaded", "d", "c6", step=2, **two), line("s6", "sending", "d", "c6", life=2, n="send 2", **ask)],
        commit("s6", "effect_done", "d", "c6", step=3, effect="c6#2", n="asked", **two),
        commit("s6", "effect", "d", "c6", step=4, kind="broadcast", n="tell", **tell, **two),
        [line("s6", "sending", "d", "c6", life=2, n="send 3", **tell),
         line("receiver:client 1", "performed", "d", effect="c6#4", input_hash="m4", n="client 1"),
         line("journal", "effect_done", "d", "c6", step=5, effect="c6#4", n="told", **two)],
        commit("s6", "ended", "d", "c6", step=5, value_hash="r6", n="end c6", **two),
        [line("s6", "replied", "d", "c6", attempt=1, value_hash="r6", life=2), line("driver", "heard", "d", "c6", attempt=1, value_hash="r6")],
        commit("s6", "accepted", "d", "due:c6.1", step=0, input_hash="i61", wall_ns=50 * S, n="begin", **two),
        commit("s6", "ended", "d", "due:c6.1", step=1, value_hash="r61", n="end due", **two),
    ], [])


def good():
    """Actor `a`: c1 saves, waits, moves from server s1 to s2 and answers. c2 fails. c3 asks actor `b` (c3.1). s1 comes back
    late and is refused. `x` is a copy of `a` made while c1 waited. c9 has a damaged row and ends with that reason. c8 was saved by a build that is gone."""
    one, two = dict(life=1, build="b1"), dict(life=2, build="b1")
    old = dict(life=1, build="b0")
    return sum([
        woke("s0", "o", 1, "b0"),
        [line("driver", "sent", "o", "c8", attempt=1, input_hash="i8")],
        commit("s0", "accepted", "o", "c8", step=0, input_hash="i8", **old),
        commit("s0", "saved", "o", "c8", step=1, value_hash="v8", **old),
        [line("s0", "emptied", "o", life=1, n="empty o"), line("driver", "stop", server="s0"), line("driver", "deploy", fault="b0 to b1"),
         line("driver", "gave_up", "o", "c8", attempt=1)],
        outward(),
        woke("s1", "a", 1), woke("s1", "b", 1),
        [line("driver", "sent", "a", "c1", attempt=1, input_hash="i1"), line("driver", "sent", "a", "c9", attempt=1, input_hash="i9")],
        commit("s1", "accepted", "a", "c1", step=0, input_hash="i1", n="accept c1", **one),
        commit("s1", "saved", "a", "c1", step=1, value_hash="v11", n="save c1", **one),
        commit("s1", "waiting", "a", "c1", step=2, wall_ns=10 * S, n="wait c1", due_ns=15 * S, elapsed_ns=3 * S, **one),
        commit("s1", "accepted", "a", "c9", step=0, input_hash="i9", **one),
        [line("driver", "damaged", "a", "c9"), line("driver", "fork", "x", fault="copy of a"), line("driver", "pause", server="s1")],
        woke("s3", "x", 1),
        woke("s2", "a", 2),
        [line("s2", "refused_row", "a", "c9", n="refused c9", life=2, build="b1", fault="checksum")],
        commit("s2", "ended", "a", "c9", step=1, fault="damaged", n="end c9", **two),
        [line("s2", "loaded", "a", "c1", step=2, **two),
         line("driver", "gave_up", "a", "c1", attempt=1), line("driver", "gave_up", "a", "c9", attempt=1),
         line("driver", "heal", server="s1"),
         line("s1", "saving", "a", "c1", life=1, step=3), line("s1", "fenced", "a", "c1", life=1, step=3)],
        commit("s2", "due", "a", "c1", step=3, wall_ns=15 * S, elapsed_ns=8 * S, n="due c1", **two),
        commit("s2", "saved", "a", "c1", step=4, value_hash="v14", n="save2 c1", elapsed_ns=9 * S, **two),
        [line("driver", "sent", "a", "c1", attempt=2, input_hash="i1"), line("driver", "sent", "a", "c1", attempt=3, input_hash="other")],
        [line("s2", "replied", "a", "c1", attempt=3, fault="conflict", life=2),
         line("driver", "heard", "a", "c1", attempt=3, fault="conflict", n="conflict c1")],
        commit("s2", "ended", "a", "c1", step=5, value_hash="r1", n="end c1", **two),
        [line("s2", "replied", "a", "c1", attempt=2, value_hash="r1", n="reply c1", life=2),
         line("driver", "heard", "a", "c1", attempt=2, value_hash="r1", n="heard c1")],
        [line("driver", "sent", "a", "c2", attempt=1, input_hash="i2")],
        commit("s2", "accepted", "a", "c2", step=0, input_hash="i2", **two),
        commit("s2", "saved", "a", "c2", step=1, value_hash="v21", **two),
        [line("s2", "trapped", "a", "c2", life=2, fault="divide by zero")],
        commit("s2", "ended", "a", "c2", step=2, fault="divide by zero", n="end c2", **two),
        [line("s2", "replied", "a", "c2", attempt=1, fault="divide by zero", life=2),
         line("driver", "heard", "a", "c2", attempt=1, fault="divide by zero", n="heard c2")],
        [line("driver", "sent", "a", "c3", attempt=1, input_hash="i3")],
        commit("s2", "accepted", "a", "c3", step=0, input_hash="i3", **two),
        commit("s2", "outgoing", "a", "c3.1", step=1, parent_call="c3", input_hash="i31", **two),
        commit("s1", "accepted", "b", "c3.1", step=0, parent_call="c3", input_hash="i31", **one),
        commit("s1", "ended", "b", "c3.1", step=1, value_hash="r31", **one),
        commit("s2", "incoming", "a", "c3.1", step=2, parent_call="c3", value_hash="r31", n="incoming", **two),
        commit("s2", "ended", "a", "c3", step=3, value_hash="r3", n="end c3", **two),
        [line("s2", "replied", "a", "c3", attempt=1, value_hash="r3", life=2),
         line("driver", "heard", "a", "c3", attempt=1, value_hash="r3")],
        [line("driver", "sent", "b", "c4", attempt=1, input_hash="i4")],
        commit("s1", "accepted", "b", "c4", step=0, input_hash="i4", tables=1, n="accept c4", **one),
        [line("driver", "sent", "b", "c4", attempt=2)],
        commit("s1", "ended", "b", "c4", step=1, fault="cancelled", successor="c4+", tables=1, n="end c4", **one),
        commit("s1", "accepted", "b", "c4+", step=0, input_hash="i4", restart_of="c4", tables=1, n="again c4", **one),
        [line("s1", "replied", "b", "c4", attempt=2, fault="cancelled", life=1),
         line("driver", "heard", "b", "c4", attempt=2, fault="cancelled"), line("driver", "gave_up", "b", "c4", attempt=1)],
        commit("s1", "ended", "b", "c4+", step=1, value_hash="r4", tables=1, n="end c4+", **one),
    ], [])


def final():
    def row(call, build="b1", **f):
        return dict({"call": call, "build": build, "ended": bool(f)}, **f)

    def actor(name, data, calls):
        return {"namespace": "n", "actor": name, "data": [dict(call=c, step=s, value_hash=v) for c, s, v in data], "calls": calls}
    return {"builds": ["b1"], "lives_with": {"b1": [1]}, "answers_left": [], "frame_machines": ["s7"], "memory_calls": ["c1"], "keeps_numbers": {"mail": True, "client 1": False}, "actors": [
        actor("a", [("c1", 1, "v11"), ("c1", 4, "v14"), ("c2", 1, "v21")],
              [row("c1", value_hash="r1"), row("c2", fault="divide by zero"), row("c3", value_hash="r3"), row("c9", fault="damaged")]),
        actor("b", [], [row("c3.1", value_hash="r31"), row("c4", fault="cancelled"), row("c4+", value_hash="r4")]),
        actor("x", [("c1", 1, "v11")], [row("c1")]),
        actor("o", [("c8", 1, "v8")], [row("c8", build="b0")]),
        actor("d", [("c6", 1, "v61")], [row("c6", value_hash="r6"), row("due:c6.1", value_hash="r61")])]}


UNDISTURBED = {"moves": [{"server": "s0", "namespace": "n", "actor": "o", "told_ns": 1, "limit_ns": 10, "empty_ns": 5,
                          "next_ns": 6}], "calls": {
    "c1": {"steps": {"1": "v11", "4": "v14"}, "outcome": ["r1", None]},
    "c3": {"steps": {}, "outcome": ["r3", None]},
    "c6": {"steps": {"1": "v61"}, "outcome": ["r6", None], "effects": {"1": ["due:c6.1"], "2": ["c6#2"], "4": ["c6#4"]}}}}


def build(story, expect=(), last=100 * S):
    r = H.Recorder("test", 1)
    for i, x in enumerate(story):
        f = {k: v for k, v in x.items() if k not in ("who", "n", "event")}
        if x["who"] == "driver":
            f["mono_ns"] = i + (last if i == len(story) - 1 else 0)
        who, _, name = x["who"].partition(":")
        if who not in ("driver", "journal"):
            f["receiver" if name else "server"] = name or who
        if f.get("actor"):
            f["namespace"] = "n"
        r.add(who if name or who in ("driver", "journal") else "server", x["event"], **f)
    return H.header(r.lines, "test", 1, {"checker": "test"}, expect, end_ns=50 * S, ended_wall_ns=200 * S), r.lines


def find(story, name):
    return next(i for i, x in enumerate(story) if x["n"] == name)


def without(story, *names):
    return [x for x in story if x["n"] not in names]


def data(f, actor):
    return next(a for a in f["actors"] if a["actor"] == actor)["data"]


def calls(f, actor):
    return next(a for a in f["actors"] if a["actor"] == actor)["calls"]


# The faults, one for each rule. Each changes the good story in one way and must be found by exactly its own rule.
def a1(s, f, k):
    """c3 loses its outcome, and its caller hears nothing."""
    i = find(s, "J end c3") - 1
    s[i:] = [line("driver", "gave_up", "a", "c3", attempt=1)]
    calls(f, "a")[2].update(ended=False, value_hash=None)


def a2(s, f, k):
    """A second outcome is committed for c1, with the same value, so no caller can notice."""
    i = find(s, "S end c1") + 1
    s[i:i] = commit("s2", "ended", "a", "c1", step=6, value_hash="r1", life=2, build="b1")


def a3(s, f, k):
    """The write of c1's first step is in the data twice."""
    data(f, "a").insert(0, dict(call="c1", step=1, value_hash="v11"))


def a4(s, f, k):
    """After the move c1 computed with a wrong local variable."""
    for n in ("J save2 c1", "S save2 c1"):
        s[find(s, n)]["value_hash"] = "wrong"
    data(f, "a")[1]["value_hash"] = "wrong"


def a5(s, f, k):
    """The server sends c1's answer before the commit."""
    reply = s.pop(find(s, "reply c1"))
    s.insert(find(s, "J end c1"), reply)


def a6(s, f, k):
    """Another input under c1's number gets c1's answer."""
    i = find(s, "conflict c1")
    x = s.pop(i)
    del x["fault"]
    s.append(dict(x, value_hash="r1"))


def a7(s, f, k):
    """A caller is told that c1 failed, though it only was unknown."""
    i = find(s, "conflict c1")
    s[i:i] = [line("driver", "sent", "a", "c4", attempt=1, input_hash="i4"),
              line("driver", "heard", "a", "c4", attempt=1, fault="database error")]


def a8(s, f, k):
    """c2 fails and the record does not say why."""
    for n in ("J end c2", "S end c2"):
        s[find(s, n)]["fault"] = None
    i = find(s, "heard c2")
    s[i] = line("driver", "gave_up", "a", "c2", attempt=1)
    del s[i - 1]
    calls(f, "a")[1]["fault"] = None


def a9(s, f, k):
    """The stale owner s1 commits a step of a call of its own after s2 took over."""
    i = find(s, "J due c1") - 1
    s[i:i] = sum([commit("s1", e, "a", "c5", life=1, build="b1", **k) for e, k in (
        ("accepted", dict(step=0, input_hash="i5")), ("ended", dict(step=1, value_hash="r5")))], [])
    calls(f, "a").append(dict(call="c5", build="b1", ended=True, value_hash="r5"))


def a10(s, f, k):
    """The sender records another reply than the receiver's outcome."""
    for n in ("J incoming", "S incoming"):
        s[find(s, n)]["value_hash"] = "r99"


def a11(s, f, k):
    """c1's wait ends one nanosecond early."""
    for n in ("J due c1", "S due c1"):
        s[find(s, n)]["wall_ns"] = 15 * S - 1


def a12(s, f, k):
    """The call of the build that is gone disappears in silence."""
    calls(f, "o").clear()


def a13(s, f, k):
    """The copy goes on with c1."""
    i = find(s, "woke x 1") + 1
    s[i:i] = commit("s3", "due", "x", "c1", life=1, build="b1", step=3, wall_ns=15 * S)


def a14(s, f, k):
    """The damaged row is skipped without a report."""
    del s[find(s, "refused c9")]


def a15(s, f, k):
    """s0 said it is empty of `o` and then tries to save."""
    s.append(line("s0", "saving", "o", "c8", life=1, step=2))


def a16(s, f, k):
    """`o` starts elsewhere before s0 said it is empty."""
    k["moves"][0]["next_ns"] = 4


def a17(s, f, k):
    """s0 needs longer than its limit."""
    k["moves"][0].update(empty_ns=12, next_ns=13)


def a18(s, f, k):
    """The tables are changed while an old call is open, and the old call goes on."""
    s[find(s, "J end c4+")]["tables"] = 2


def a19(s, f, k):
    """The successor is made in another commit than the one that ended the old call: a stop between them would lose it."""
    s[find(s, "J end c4")].pop("successor")


def a20(s, f, k):
    """c3 of actor `a` is long over, and actor `b` still keeps the answer to its request."""
    f["answers_left"] = ["c3.1"]


def a21(s, f, k):
    """c1 waits as a memory image, and server s2, which takes its actor over, can only continue frames."""
    f["frame_machines"], f["memory_calls"] = ["s2"], ["c1"]


def a22(s, f, k):
    """After the stop s6 computes the request again and sends other bytes under the same number."""
    s[find(s, "send 2")]["input_hash"] = "m9"


FAULTS = [a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15, a16, a17, a18, a19, a20, a21, a22]


def elapsed_falls(s, f, k):
    s[find(s, "J save2 c1")]["elapsed_ns"] = 7 * S


def forgotten_and_told_gone(s, f, k):
    """Not a fault: c3's outcome is forgotten, and a late caller hears that."""
    s += commit("s2", "forgotten", "a", "c3", life=2, build="b1", step=4)
    s += [line("driver", "sent", "a", "c3", attempt=2, input_hash="i3"), line("driver", "heard", "a", "c3", attempt=2, fault="gone")]
    calls(f, "a")[2].update(ended=False, value_hash=None)


def gone_but_kept(s, f, k):
    s += [line("driver", "sent", "a", "c3", attempt=2, input_hash="i3"), line("driver", "heard", "a", "c3", attempt=2, fault="gone")]


def other_request(s, f, k):
    """The receiver accepted another input than the sender saved."""
    next(x for x in s if x["who"] == "journal" and x["event"] == "outgoing")["input_hash"] = "i99"


def deadline(s, f, k):
    """Not a fault: c3's request had a deadline, it passed, and c3 went on with that and another answer. The late reply changes nothing."""
    for x in s:
        if x["event"] == "outgoing":
            x.update(due_ns=20 * S, wall_ns=18 * S)
        if x["event"] == "incoming":
            x.update(fault="deadline", value_hash=None, wall_ns=20 * S)
        if x["event"] in ("ended", "replied", "heard") and x.get("value_hash") == "r3":
            x["value_hash"] = "other"
    calls(f, "a")[2]["value_hash"] = "other"
    k["calls"]["c3.1"] = {"steps": {}, "outcome": ["r31", None]}


def deadline_too_early(s, f, k):
    deadline(s, f, k)
    s[find(s, "J incoming")]["wall_ns"] = 19 * S


def deadline_never_saved(s, f, k):
    deadline(s, f, k)
    for x in s:
        if x["event"] == "outgoing":
            del x["due_ns"]


def untold_failure(s, f, k):
    """A server tells the first caller, who has left, a failure. The call ended well."""
    s.insert(find(s, "reply c1"), line("s2", "replied", "a", "c1", attempt=1, fault="internal", life=2))


def damaged_other_reason(s, f, k):
    """The damaged call ended, and its record gives another reason."""
    for n in ("J end c9", "S end c9"):
        s[find(s, n)]["fault"] = "timeout"
    calls(f, "a")[3]["fault"] = "timeout"


def damaged_for_another_input(s, f, k):
    """The row of c9 cannot be read, so a caller with another input hears that. It is an error, and nothing ran."""
    s += [line("driver", "sent", "a", "c9", attempt=2, input_hash="i99"), line("driver", "heard", "a", "c9", attempt=2, fault="damaged")]


def damaged_without_damage(s, f, k):
    """The same reply for a call whose row is well."""
    s[find(s, "conflict c1")]["fault"] = "damaged"


def taken_over(s, f, k):
    """Not a fault: build b2 takes c5 over while it waits, and b1 goes. The takeover is a step of the call, but none of its program."""
    old, new = dict(life=2, build="b1"), dict(life=2, build="b2")
    s += commit("s2", "accepted", "a", "c5", step=0, input_hash="i5", **old)
    s += commit("s2", "waiting", "a", "c5", step=1, wall_ns=20 * S, due_ns=30 * S, **old)
    s += commit("s2", "taken_over", "a", "c5", step=2, wall_ns=21 * S, n="take c5", **new)
    s += [line("journal", "closed", "a", life=2, build="b1", n="close b1")]
    s += commit("s2", "saved", "a", "c5", step=3, wall_ns=30 * S, value_hash="v52", n="save c5", **new)
    s += commit("s2", "ended", "a", "c5", step=4, value_hash="r5", **new)
    s += [line("driver", "sent", "a", "c5", attempt=1, input_hash="i5")]
    f["builds"], f["takes"] = ["b1", "b2"], {"b2": ["b1"]}
    calls(f, "a").append({"call": "c5", "build": "b2", "ended": True, "value_hash": "r5"})
    data(f, "a").append({"call": "c5", "step": 3, "value_hash": "v52"})
    k["calls"]["c5"] = {"steps": {"2": "v52"}, "outcome": ["r5", None]}


def taken_undeclared(s, f, k):
    taken_over(s, f, k)
    f["takes"] = {}


def taken_by_the_old_name(s, f, k):
    """The new image goes on without a takeover commit."""
    taken_over(s, f, k)
    s[find(s, "J take c5")]["build"] = "b1"
    f["takes"] = {"b1": ["b1"]}


def taken_into_closed(s, f, k):
    taken_over(s, f, k)
    s.insert(find(s, "J take c5"), line("journal", "closed", "a", life=2, build="b2"))


def taken_wait_cut_short(s, f, k):
    taken_over(s, f, k)
    s[find(s, "J save c5")]["wall_ns"] = 29 * S


def taken_value_changed(s, f, k):
    taken_over(s, f, k)
    k["calls"]["c5"]["steps"]["2"] = "other"


def effect_fault(name, change):
    def fault(s, f, k):
        change(s, f, k)
    fault.__name__ = name
    return fault


def move(s, name, before):
    x = s.pop(find(s, name))
    s.insert(find(s, before), x)


def drop(*names):
    def change(s, f, k):
        for n in names:
            del s[find(s, n)]
    return change


def put(name, **f):
    return lambda s, _, k: s[find(s, name)].update(f)


def not_begun(due_ns):
    """The scheduled call never runs. Whether that is a fault depends on its time: the run ended at 200 s, and 50 s are allowed."""
    def change(s, f, k):
        i = find(s, "J begin") - 1
        del s[i:find(s, "S end due") + 1]
        calls(f, "d").pop()
        s[find(s, "row")]["due_ns"] = due_ns
    return change


def begun_twice(s, f, k):
    i = find(s, "J begin") - 1
    s[i:i] = commit("s6", "accepted", "d", "due:c6.1", step=0, input_hash="i61", wall_ns=50 * S, life=2, build="b1")


def cancelled_before_its_time(s, f, k):
    for n in ("J begin", "S begin"):
        s[find(s, n)]["wall_ns"] = 9 * S
    # The two lines stand next to each other in the journal, whatever a server writes between them.
    for n in ("J end due", "S end due"):
        s[find(s, n)].update(value_hash=None, fault="cancelled")
    calls(f, "d")[1].update(value_hash=None, fault="cancelled")


def number_twice(s, f, k):
    """c6 gives its broadcast the number of its request."""
    for n in ("J tell", "S tell", "send 3", "client 1", "told"):
        s[find(s, n)]["effect"] = "c6#2"


def performed_again(name):
    def change(s, f, k):
        s.insert(find(s, name), dict(s[find(s, name)], n=None))
    return change


OUTWARD = [effect_fault(*x[:2]) for x in (
    ("saved after it was sent", lambda s, f, k: move(s, "send 1", "J ask")),
    ("another receiver", put("send 2", to="other")),
    ("the receiver did something else", put("mail", input_hash="m9")),
    ("done twice where numbers are kept", performed_again("mail")),
    ("recorded as done and never sent", drop("send 1", "send 2")),
    ("recorded as done and nobody did it", drop("mail")),
    ("a broadcast never tried", drop("send 3", "client 1")),
    ("a broadcast sent after the end", lambda s, f, k: s.append(s.pop(find(s, "send 3")))),
    ("the call ended with an open request", lambda s, f, k: [drop("told", "send 3", "client 1")(s, f, k)]),
    ("one number for two requests", number_twice),
    ("a scheduled call with another input", put("J begin", input_hash="i9")),
    ("a scheduled call that nobody scheduled", drop("row")),
    ("a scheduled call that never got its row", lambda s, f, k: [not_begun(0)(s, f, k), s.pop(find(s, "row"))]),
    ("a scheduled call that is never begun", not_begun(100 * S)),
)]
OUTWARD_OTHER = [(effect_fault("a scheduled call too early", put("J begin", wall_ns=50 * S - 1)), ["A11"]),
                 (begun_twice, ["A2"]),
                 (effect_fault("never saved", drop("J ask", "S ask", "J asked", "S asked")), ["A4", "A22"]),
                 (effect_fault("two steps for one commit", put("J save c6", step=2)), ["A3", "A4"]),
                 (cancelled_before_its_time, []),
                 (effect_fault("not due yet", not_begun(201 * S)), []),
                 (effect_fault("a broadcast that nobody saw", drop("client 1")), []),
                 (effect_fault("a broadcast seen twice", performed_again("client 1")), [])]
MORE = [(x, ["A22"]) for x in OUTWARD] + OUTWARD_OTHER + [(taken_over, []), (taken_undeclared, ["A12"]), (taken_by_the_old_name, ["A12"]), (taken_into_closed, ["A12"]), (taken_wait_cut_short, ["A11"]), (taken_value_changed, ["A4"]),
        (damaged_for_another_input, []), (damaged_without_damage, ["A6", "A7"]), (deadline, []), (deadline_too_early, ["A11"]), (deadline_never_saved, ["A10"]), (damaged_other_reason, ["A14"]), (untold_failure, ["A7"]), (elapsed_falls, ["A11"]), (forgotten_and_told_gone, []), (gone_but_kept, ["A7"]), (other_request, ["A10"])]
MOMENTS = ["a stale commit refused", "a call continued by another life", "a wait that ended in another life", "a repeated call",
           "another input under a used number", "a failed call", "a call between actors", "fork", "deploy", "a damaged row refused",
           "a stop during a call", "pause", "a request sent by two lives", "a scheduled call that ran"]


class Judge(unittest.TestCase):
    def test_good_story_passes_and_every_rule_had_work(self):
        v = check.judge(*build(good(), MOMENTS + check.RULES), final(), UNDISTURBED)
        self.assertEqual(v.word, "pass", v.text())

    def test_each_rule_finds_its_fault(self):
        for i, fault in enumerate(FAULTS, 1):
            with self.subTest(rule="A%d" % i, fault=fault.__doc__):
                s, f, k = good(), copy.deepcopy(final()), copy.deepcopy(UNDISTURBED)
                fault(s, f, k)
                v = check.judge(*build(s), f, k)
                self.assertEqual((v.word, v.rules), ("broken", ["A%d" % i]), v.text())
                self.assertTrue(v.broken[0][1] or i > 14, "the verdict must name the call")

    def test_more_faults(self):
        for fault, rules in MORE:
            with self.subTest(fault=fault.__name__):
                s, f, k = good(), copy.deepcopy(final()), copy.deepcopy(UNDISTURBED)
                fault(s, f, k)
                v = check.judge(*build(s), f, k)
                self.assertEqual((v.word, v.rules), ("broken" if rules else "pass", rules), v.text())

    def test_each_rule_is_needed(self):
        """With its rule switched off, each fault gets through. So no fault is found by luck."""
        for i, fault in enumerate(FAULTS, 1):
            with self.subTest(rule="A%d" % i):
                s, f, k = good(), copy.deepcopy(final()), copy.deepcopy(UNDISTURBED)
                fault(s, f, k)
                name = "A%d" % i
                saved = getattr(check.Judge, name)
                setattr(check.Judge, name, lambda self: None)
                try:
                    v = check.judge(*build(s), f, k)
                finally:
                    setattr(check.Judge, name, saved)
                self.assertEqual(v.word, "pass", v.text())

    def test_any_missing_line_does_not_count(self):
        head, lines = build(good())
        for i in range(len(lines)):
            v = check.judge(head, lines[:i] + lines[i + 1:], final(), UNDISTURBED)
            self.assertEqual(v.word, "does not count", "line %d: %s" % (i, v.text()))

    def test_a_silent_writer_does_not_count(self):
        for gone in ("driver", "server", "journal"):
            _, lines = build(good())
            rest = [x for x in lines if x["writer"] != gone]
            v = check.judge(H.header(rest, "test", 1, {"checker": "test"}), rest, final(), UNDISTURBED)
            self.assertEqual(v.word, "does not count", v.text())

    def test_a_moment_that_never_came_does_not_count(self):
        v = check.judge(*build(good(), ["a lost reply to a commit that happened"]), final(), UNDISTURBED)
        self.assertEqual(v.word, "does not count", v.text())

    def test_a_scheduled_call_that_is_just_due_does_not_count(self):
        s, f = good(), copy.deepcopy(final())
        not_begun(190 * S)(s, f, None)
        v = check.judge(*build(s), f, UNDISTURBED)
        self.assertEqual(v.word, "does not count", v.text())

    def test_nobody_says_whether_a_receiver_keeps_numbers(self):
        f = copy.deepcopy(final())
        del f["keeps_numbers"]
        self.assertEqual(check.judge(*build(good()), f, UNDISTURBED).word, "does not count")

    def test_a_run_that_ends_too_soon_does_not_count(self):
        s, f, k = good(), copy.deepcopy(final()), copy.deepcopy(UNDISTURBED)
        a1(s, f, k)
        v = check.judge(*build(s, last=0), f, UNDISTURBED)
        self.assertEqual(v.word, "does not count", v.text())

    def test_lines_outside_the_format_do_not_count(self):
        for change in ({"colour": 1}, {"event": "exploded"}, {"run": "other"}, {"writer": "nobody"}):
            head, lines = build(good())
            lines[5].update(change)
            self.assertEqual(check.judge(head, lines, final(), UNDISTURBED).word, "does not count")

    def test_files_and_exit_codes(self):
        folder = tempfile.mkdtemp()
        try:
            story, f = good(), copy.deepcopy(final())
            for want, expect in ((0, []), (3, ["split"]), (1, [])):
                if want == 1:
                    a3(story, f, None)
                head, lines = build(story, expect)
                H.write(folder, head, lines, f, UNDISTURBED)
                r = subprocess.run([sys.executable, os.path.join(HERE, "check.py"), folder], capture_output=True, text=True)
                self.assertEqual(r.returncode, want, r.stdout + r.stderr)
        finally:
            shutil.rmtree(folder)

    def test_lines_written_by_c(self):
        """The C half of the library writes lines that the checker reads."""
        folder = tempfile.mkdtemp()
        try:
            exe = os.path.join(folder, "w")
            subprocess.run([os.environ.get("CC", "cc"), "-Wall", "-Wextra", "-Werror", "-std=gnu11", "-o", exe,
                            os.path.join(HERE, "test_history.c")], check=True)
            path = os.path.join(folder, "s1.jsonl")
            subprocess.run([exe, path], check=True)
            import json
            with open(path) as f:
                rows = [json.loads(x) for x in f]
            self.assertEqual([x["event"] for x in rows], ["woke", "saving", "saved"])
            self.assertEqual(rows[2]["call"], 'c"1\\\n\x01')
            self.assertEqual([x["seq"] for x in rows], [1, 2, 3])
            self.assertEqual({k for x in rows for k in x} - set(H.FIELDS), set())
            self.assertNotIn("fault", rows[0])
            self.assertEqual([rows[2][k] for k in ("effect", "kind", "to")], ["c#2", "request", "mail"])
            self.assertEqual(rows[1]["step"], 0)
        finally:
            shutil.rmtree(folder)


if __name__ == "__main__":
    unittest.main()
