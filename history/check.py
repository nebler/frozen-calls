#!/usr/bin/env python3
"""The one judge of all runs. check.py FOLDER...  Exit code: 0 all pass, 1 one is broken, 3 one does not count.

`judge` takes a history, the final database and the values of an undisturbed run, and applies A1 to A22 of
docs/contract.md. A run passes only if every moment it promised to reach was reached."""
import sys
from collections import Counter, defaultdict

import history as H

RULES = ["A%d" % i for i in range(1, 23)]


class Verdict:
    def __init__(self):
        self.broken, self.why, self.checked, self.moments = [], [], Counter(), set()

    @property
    def word(self):
        return "broken" if self.broken else "does not count" if self.why else "pass"

    @property
    def rules(self):
        return sorted({b[0] for b in self.broken}, key=RULES.index)

    def text(self, most=5):
        out = [self.word]
        for rule, call, message, lines in self.broken[:most]:
            out.append("  %s  call %s: %s" % (rule, call, message))
            out += ["        " + show(line) for line in lines[:6]]
        if len(self.broken) > most:
            out.append("  and %d more" % (len(self.broken) - most))
        out += ["  " + w for w in self.why]
        out.append("  checked: " + (" ".join("%s:%d" % (r, self.checked[r]) for r in RULES if self.checked[r]) or "nothing"))
        return "\n".join(out)


def show(line):
    return "%s#%s %s" % (H.source(line), line["seq"], " ".join(
        "%s=%s" % (k, line[k]) for k in ("event", "life", "build", "call", "attempt", "step", "parent_call", "input_hash",
                                         "value_hash", "fault", "effect", "kind", "to") if line.get(k) is not None))


def outcome(line):
    return (line.get("value_hash"), line.get("fault"))


def owner_of_step(line):
    """A step of `outgoing` and `incoming` belongs to the call that asks, not to the call that is asked for."""
    return line.get("parent_call") if line["event"] in ("outgoing", "incoming") else line.get("call")


def one_commit(x, after):
    """An `effect` or `effect_done` line right before a line of the same call, step and life belongs to that commit."""
    return x["event"] in ("effect", "effect_done") and after is not None and (x["step"], x["life"]) == (after["step"], after["life"])


def judge(head, lines, final, undisturbed):
    v = Verdict()
    try:
        H.validate(head, lines)
    except H.Malformed as e:
        v.why.append(str(e))
        return v
    try:
        Judge(v, head, lines, final, undisturbed).run()
    except (KeyError, TypeError, AttributeError) as e:
        v.broken = []
        v.why.append("a line or a file lacks what the checker needs: %s %s" % (type(e).__name__, e))
    return v


class Judge:
    def __init__(self, v, head, lines, final, undisturbed):
        self.v, self.head, self.lines, self.undisturbed = v, head, lines, undisturbed.get("calls", {})
        self.damaged = {(x["namespace"], x["actor"], x["call"]) for x in lines if x["event"] == "damaged"}
        self.moves = undisturbed.get("moves", [])
        self.all_final = final
        self.builds, self.lives = set(final["builds"]), final.get("lives_with", {})
        self.final = {(a["namespace"], a["actor"]): a for a in final["actors"]}
        self.driver = [x for x in lines if x["writer"] == "driver"]
        self.servers, self.journal = defaultdict(list), defaultdict(list)
        for x in lines:
            if x["writer"] == "server":
                self.servers[x["server"]].append(x)
            elif x["writer"] == "journal":
                self.journal[x["namespace"], x["actor"]].append(x)
        # One entry per call that this actor's own database accepted: its journal lines.
        self.calls = {}
        for where, rows in self.journal.items():
            for x in rows:
                if x["event"] == "accepted":
                    self.calls.setdefault(where + (x["call"],), [])
            for x in rows:
                key = where + (owner_of_step(x),)
                if key in self.calls:
                    self.calls[key].append(x)
        self.ends = {key: [x for x in rows if x["event"] == "ended"] for key, rows in self.calls.items()}
        self.copies = {(x["namespace"], x["actor"]) for x in self.driver if x["event"] == "fork"}
        self.sent = {}
        for x in self.driver:
            if x["event"] == "sent":
                self.sent[x["namespace"], x["actor"], x["call"], x["attempt"]] = x
        self.dues = defaultdict(list)
        for x in lines:
            if x["writer"] == "server" and x["event"] == "due":
                self.dues[x["namespace"], x["actor"], x["call"], x["step"]].append(x)
        self.effects, self.sendings, self.performed = {}, {}, {}  # A22 fills them
        self.stopped = {x["server"] for x in self.driver if x["event"] == "stop"}

    def bad(self, rule, call, message, *lines):
        self.v.broken.append((rule, call, message, [x for x in lines if x]))

    def run(self):
        for rule in RULES:
            getattr(self, rule)()
        self.reached()

    def image(self, rows):
        """The image that has the call now: the one that accepted it, or the last one that took it over."""
        return [x for x in rows if x["event"] in ("accepted", "taken_over")][-1].get("build")

    def listed(self, where, call):
        return next((c for c in self.final.get(where, {"calls": []})["calls"] if c["call"] == call), None)

    def A1(self):
        faults = [x["mono_ns"] for x in self.driver if x["event"] in H.FAULTS]
        waited = max(self.driver[-1]["mono_ns"], self.head.get("ended_ns", 0)) - max(faults) if faults else None
        for (ns, actor, call), rows in self.calls.items():
            if self.image(rows) not in self.builds:
                continue  # A12 says what must happen to these
            self.v.checked["A1"] += 1
            if self.ends[ns, actor, call]:
                continue
            if waited is not None and waited < self.head["end_ns"]:
                self.v.why.append("call %s has no outcome, but the run ended %d ns after the last fault, before the set time"
                                  % (call, waited))
            else:
                self.bad("A1", call, "accepted and never ended", rows[0], rows[-1])

    def A2(self):
        for (ns, actor, call), rows in self.calls.items():
            self.v.checked["A2"] += 1
            accepted = [x for x in rows if x["event"] == "accepted"]
            ends = self.ends[ns, actor, call]
            if len(accepted) > 1:
                self.bad("A2", call, "the same number was accepted twice", *accepted)
            if len(ends) > 1:
                self.bad("A2", call, "two outcomes", *ends)
            row = self.listed((ns, actor), call)
            if any(x["event"] == "forgotten" for x in rows):
                if not ends:
                    self.bad("A2", call, "forgotten before it had an outcome", *rows[-2:])
                if row and row["ended"]:
                    self.bad("A2", call, "forgotten, and still kept", rows[-1])
            elif ends and (row is None or not row["ended"] or (row.get("value_hash"), row.get("fault")) != outcome(ends[0])):
                self.bad("A2", call, "the kept outcome is not the committed one: %s" % row, ends[0])

    def A3(self):
        for where, rows in self.journal.items():
            want = Counter((x["call"], x["step"], x.get("value_hash")) for x in rows if x["event"] == "saved")
            have = Counter((d["call"], d["step"], d["value_hash"]) for d in self.final.get(where, {"data": []})["data"])
            self.v.checked["A3"] += len(want)
            own = {c for ns, a, c in self.calls if (ns, a) == where}
            if where in self.copies:  # what a copy inherited is not in its own journal
                inherited = {(x["call"], x["step"], x.get("value_hash")) for w, r in self.journal.items() if w != where
                             for x in r if x["event"] == "saved"}
                for item, n in list(have.items()):
                    if item[0] not in own and item in inherited and n == 1 and item not in want:
                        del have[item]
            for item in sorted((want - have).keys(), key=str):
                self.bad("A3", item[0], "step %s is in the journal and not in the data" % item[1],
                         *[x for x in rows if x.get("call") == item[0] and x["step"] == item[1]])
            for item in sorted((have - want).keys(), key=str):
                self.bad("A3", item[0], "step %s is in the data %d times, in the journal %d times" % (item[1], have[item], want[item]),
                         *[x for x in rows if x.get("call") == item[0] and x["step"] == item[1]])
        committed = {(w, x["event"], x["call"], x["step"], x["life"], outcome(x)) for w, r in self.journal.items() for x in r
                     if x["event"] in ("accepted", "saved", "ended")}
        for rows in self.servers.values():
            for x in rows:
                if x["event"] in ("accepted", "saved", "ended"):
                    if ((x["namespace"], x["actor"]), x["event"], x["call"], x["step"], x["life"], outcome(x)) not in committed:
                        self.bad("A3", x["call"], "a server was told that this commit happened, the journal does not have it", x)

    def A4(self):
        for (ns, actor, call), rows in self.calls.items():
            steps = [x["step"] for x, after in zip(rows, rows[1:] + [None]) if x["event"] != "accepted" and not one_commit(x, after)]
            self.v.checked["A4"] += len(steps)
            if len([x for x in rows if x["event"] == "accepted"]) == 1 and steps != list(range(1, len(steps) + 1)):
                self.bad("A4", call, "the steps are %s" % steps, *rows)
                continue
            plain, taken = self.undisturbed.get(call), 0
            if plain:
                for x in rows:
                    taken += x["event"] == "taken_over"  # a step of the call, but none of its program
                    if self.other_reply(x):
                        break  # it goes on with another reply than in an undisturbed run, so its values may differ
                    want = plain["steps"].get(str(x["step"] - taken))
                    if x["event"] == "saved" and want is not None and want != x.get("value_hash"):
                        self.bad("A4", call, "step %s of an undisturbed run has the value %s" % (x["step"], want), x)

    def other_reply(self, x):
        """The asker recorded something else than an undisturbed run: damaged, cancelled or too late. A10 judges whether it may."""
        plain = self.undisturbed.get(x["call"], {}).get("outcome")
        return x["event"] == "incoming" and plain is not None and outcome(x) != tuple(plain)

    def expected_end(self, key, rows, end):
        """Can this outcome differ from an undisturbed run?"""
        return end.get("fault") == "cancelled" or (end.get("fault") == "damaged" and key in self.damaged) or any(self.other_reply(x) for x in rows)

    def A5(self):
        for x in self.driver:
            if x["event"] == "heard" and not x.get("fault"):
                self.v.checked["A5"] += 1
                ends = self.ends.get((x["namespace"], x["actor"], x["call"]), [])
                if outcome(x) not in [outcome(e) for e in ends]:
                    self.bad("A5", x["call"], "a caller heard an answer that is not the committed one", x, *ends)
        for rows in self.servers.values():
            known = set()
            for x in rows:
                key = (x.get("namespace"), x.get("actor"), x.get("call"), outcome(x))
                if x["event"] in ("ended", "loaded"):
                    known.add(key)
                elif x["event"] == "replied" and x.get("fault") not in H.TURNED_AWAY + ("gone",):
                    if x.get("fault") and outcome(x) not in [outcome(e) for e in self.ends.get(key[:3], [])]:
                        continue  # A7 judges a failure that nobody recorded
                    self.v.checked["A5"] += 1
                    if key not in known:
                        self.bad("A5", x["call"], "the reply left before this server knew that the outcome was committed", x,
                                 *[y for y in rows if y.get("call") == x["call"] and y["event"] in ("saving", "ended")])

    def A6(self):
        first, heard = {}, {}
        for (ns, actor, call), rows in self.calls.items():
            first[ns, actor, call] = rows[0].get("input_hash")
        for x in self.driver:
            if x["event"] != "heard":
                continue
            key = (x["namespace"], x["actor"], x["call"])
            asked = self.sent[key + (x["attempt"],)]
            if key not in first:
                continue
            self.v.checked["A6"] += 1
            known = first[key] is not None and asked.get("input_hash") is not None  # a cancel names no input
            if known and asked["input_hash"] != first[key]:
                # Whether the input is another one cannot be read from a damaged row. `damaged` is an error too, and it is the outcome.
                if x.get("fault") not in ("conflict", "refused") and not (x.get("fault") == "damaged" and key in self.damaged):
                    self.bad("A6", x["call"], "another input under the same number did not get an error", asked, x)
            elif x.get("fault") == "conflict":
                self.bad("A6", x["call"], "the same input was called another input", asked, x)
            elif x.get("fault") not in H.TURNED_AWAY + ("gone",):
                if outcome(heard.setdefault(key, x)) != outcome(x):
                    self.bad("A6", x["call"], "two callers heard different outcomes", heard[key], x)

    def A7(self):
        for x in [x for rows in self.servers.values() for x in rows]:  # also if the caller had left by then
            if x["event"] != "replied" or not x.get("fault") or x["fault"] in H.TURNED_AWAY + ("gone",):
                continue
            self.v.checked["A7"] += 1
            if outcome(x) in [outcome(e) for e in self.ends.get((x["namespace"], x["actor"], x["call"]), [])]:
                continue
            self.bad("A7", x["call"], "a server told a failure that is not recorded: this is \"unknown\"", x,
                     *self.ends.get((x["namespace"], x["actor"], x["call"]), []))
        for x in self.driver:
            if x["event"] == "heard" and x.get("fault") == "gone":
                self.v.checked["A7"] += 1
                rows = self.calls.get((x["namespace"], x["actor"], x["call"]), [])
                if not any(r["event"] == "forgotten" for r in rows):
                    self.bad("A7", x["call"], "a caller heard that the outcome is gone, and it is not", x)
            elif x["event"] == "heard" and x.get("fault") and x["fault"] not in H.TURNED_AWAY:
                self.v.checked["A7"] += 1
                ends = self.ends.get((x["namespace"], x["actor"], x["call"]), [])
                if outcome(x) not in [outcome(e) for e in ends]:
                    self.bad("A7", x["call"], "a caller heard a failure that is not recorded", x, *ends)

    def A8(self):
        failed = [e[0] for e in self.ends.values() if e and not e[0].get("value_hash")]
        for x in failed:
            self.v.checked["A8"] += 1
            if not x.get("fault"):
                self.bad("A8", x["call"], "it failed and no reason is recorded", x)
        for (ns, actor, call), ends in self.ends.items():
            plain = self.undisturbed.get(call, {}).get("outcome")
            if ends and plain and outcome(ends[0]) != tuple(plain) and not self.expected_end((ns, actor, call), self.calls[ns, actor, call], ends[0]):
                # Without a failure nearby, a wrong answer is a wrong local variable.
                others = [x for x in failed if x["call"] != call]
                self.bad("A8" if others else "A4", call, "an undisturbed run ends with %s" % plain, ends[0], *others[:1])

    def A9(self):
        for where, rows in self.journal.items():
            top = None
            for x in rows:
                self.v.checked["A9"] += 1
                if top and x["life"] < top["life"]:
                    self.bad("A9", x.get("call"), "life %s committed after life %s" % (x["life"], top["life"]), top, x)
                top = x if not top or x["life"] > top["life"] else top
        lives = {}
        for name, rows in self.servers.items():
            for x in rows:
                if x["event"] == "woke":
                    other = lives.setdefault((x["namespace"], x["actor"], x["life"]), x)
                    if other is not x:
                        self.bad("A9", None, "two starts of one actor have the same life", other, x)

    def A10(self):
        accepted, requests = defaultdict(list), defaultdict(list)
        for where, rows in self.journal.items():
            for x in rows:
                if x["event"] == "accepted" and x.get("parent_call"):
                    accepted[x["call"]].append((where, x))
                if x["event"] == "outgoing":
                    requests[x["call"]].append(x)
        for call in set(accepted) | set(requests):
            self.v.checked["A10"] += 1
            if len(accepted[call]) > 1:
                self.bad("A10", call, "one request was accepted %d times" % len(accepted[call]), *[x for _, x in accepted[call]])
            if len(requests[call]) != 1:
                self.bad("A10", call, "the sender recorded this request %d times" % len(requests[call]),
                         *(requests[call] + [x for _, x in accepted[call]]))
            for _, x in accepted[call]:
                for y in requests[call]:
                    if x.get("input_hash") != y.get("input_hash"):
                        self.bad("A10", call, "the receiver works on another input than the sender saved", y, x)
        for rows in self.journal.values():
            for x in rows:
                if x["event"] == "incoming" and x.get("fault") == "deadline" and any(y.get("due_ns") for y in requests[x["call"]]):
                    continue  # the asker's own outcome; A11 looks at the time
                if x["event"] == "incoming":
                    ends = [e for where, a in accepted[x["call"]] for e in self.ends[where + (a["call"],)]]
                    if outcome(x) not in [outcome(e) for e in ends]:
                        self.bad("A10", x["call"], "the sender recorded a reply that is not the outcome at the receiver", x, *ends)

    def A11(self):
        for (ns, actor, call), every in self.calls.items():
            rows = [x for x in every if x["event"] != "taken_over"]  # the wait and the deadline go along, with their time
            for a, b in zip(rows, rows[1:]):
                if a["event"] != "waiting" or "due_ns" not in a:
                    continue  # a writer that does not know the time: not counted as checked
                self.v.checked["A11"] += 1
                # The next commit and the server's own `due` lines, each on the clock of the server that wrote it.
                rung = [x for step in range(a["step"], b["step"]) for x in self.dues.get((ns, actor, call, step), [])]
                for x in ([b] if b.get("fault") not in ("cancelled", "damaged") else []) + rung:
                    if x["wall_ns"] < a["due_ns"]:
                        self.bad("A11", call, "a wait ended %d ns before its time" % (a["due_ns"] - x["wall_ns"]), a, x)
            for a, b in zip(rows, rows[1:]):
                if a["event"] == "outgoing" and b["event"] == "incoming" and b.get("fault") == "deadline" and a.get("due_ns"):
                    self.v.checked["A11"] += 1
                    if b["wall_ns"] < a["due_ns"]:
                        self.bad("A11", call, "a deadline passed %d ns before its time" % (a["due_ns"] - b["wall_ns"]), a, b)
            most = None
            for x in every:
                if x.get("elapsed_ns") is not None:
                    self.v.checked["A11"] += 1
                    if most and x["elapsed_ns"] < most["elapsed_ns"]:
                        self.bad("A11", call, "elapsed time fell from %d to %d ns" % (most["elapsed_ns"], x["elapsed_ns"]), most, x)
                    most = x if not most or x["elapsed_ns"] > most["elapsed_ns"] else most

    def A12(self):
        for rows in self.journal.values():
            closed = {}
            for x in rows:
                if x["event"] == "closed":
                    closed[x["build"]] = x
                elif x["event"] in ("accepted", "taken_over") and x.get("build") in closed:
                    self.bad("A12", x["call"], "it got build %s, which this actor has closed" % x["build"], closed[x["build"]], x)
        for (ns, actor, call), rows in self.calls.items():
            self.v.checked["A12"] += 1
            build = rows[0].get("build")
            for x in rows[1:]:
                if x["event"] == "taken_over":
                    if build not in self.all_final.get("takes", {}).get(x["build"], ()):
                        self.bad("A12", call, "build %s took the call over from build %s, and nobody declared that" % (x["build"], build), rows[0], x)
                    build = x["build"]
                    continue
                # A call whose build is gone can be ended by hand, from any build.
                if x.get("build") != build and not (x["event"] == "ended" and x.get("fault") == "cancelled"):
                    self.bad("A12", call, "saved by build %s, continued by build %s" % (build, x.get("build")), rows[0], x)
                    break
            if build not in self.builds and not self.ends[ns, actor, call] and not self.listed((ns, actor), call):
                self.bad("A12", call, "its build is gone and the call is not listed", rows[0])

    def A13(self):
        for where in self.copies:
            self.v.checked["A13"] += 1
            if "/".join(where) in self.head.get("forks_continue", []):
                continue
            for x in self.journal.get(where, []):
                call = owner_of_step(x)
                if call and where + (call,) not in self.calls and any(k[2] == call for k in self.calls):
                    self.bad("A13", call, "a call of the original went on in the copy", x)

    def A14(self):
        for ns, actor, call in self.damaged:
            self.v.checked["A14"] += 1
            reports = [(name, x) for name, rows in self.servers.items() for x in rows
                       if x["event"] == "refused_row" and (x["namespace"], x["actor"], x["call"]) == (ns, actor, call)]
            if not reports:
                self.bad("A14", call, "the damaged row was not reported")
                continue
            for life, n in Counter(x["life"] for _, x in reports).items():
                if n > 1:
                    self.bad("A14", call, "%d reports in one life" % n, *[x for _, x in reports])
            for name, x in reports:
                if self.servers[name][-1] is x and name not in self.stopped:
                    self.bad("A14", call, "the server went silent after the damaged row, and nobody stopped it", x)
            row = self.listed((ns, actor), call)
            lives = min(x["life"] for _, x in reports)
            for x in self.calls.get((ns, actor, call), []):
                if x["life"] >= lives and x["event"] not in ("accepted", "forgotten") and not (x["event"] == "ended" and x.get("fault")):
                    self.bad("A14", call, "the damaged call went on", x)
            for x in self.ends.get((ns, actor, call), []):
                if x["life"] >= lives and x.get("fault") not in ("damaged", "cancelled"):
                    self.bad("A14", call, "the damaged call ended with the reason %s" % x.get("fault"), x)
            if row is None:
                self.bad("A14", call, "the damaged row is gone", *[x for _, x in reports])

    # Moving on purpose. `moves` holds what the driver saw, on its own clock: told to leave, heard "empty", next start elsewhere.
    def A15(self):
        for name, rows in self.servers.items():
            empty = {}
            for x in rows:
                where = (x.get("namespace"), x.get("actor"))
                if x["event"] == "emptied":
                    self.v.checked["A15"] += 1
                    empty.setdefault(where, x)
                elif x["event"] == "woke":
                    empty.pop(where, None)  # it was started here again, for example after sleeping
                elif where in empty:
                    self.bad("A15", x.get("call"), "%s said it is empty of %s and still acts" % (name, x["actor"]), empty[where], x)
                    break

    def A16(self):
        for t in self.moves:
            if "next_ns" in t:
                self.v.checked["A16"] += 1
                if t["next_ns"] < min(t.get(k, float("inf")) for k in ("empty_ns", "stopped_ns", "lost_ns")):
                    self.bad("A16", None, "%s started elsewhere before %s was empty, stopped or lost" % (t["actor"], t["server"]))

    def A17(self):
        for t in self.moves:
            if not t.get("disturbed"):
                self.v.checked["A17"] += 1
                end = min([t[k] for k in ("empty_ns", "stopped_ns", "lost_ns") if k in t] or [float("inf")])
                if end - t["told_ns"] > t["limit_ns"]:
                    self.bad("A17", None, "%s needed %s ns to give up %s, the limit is %d" % (t["server"], end - t["told_ns"], t["actor"], t["limit_ns"]))

    def A18(self):
        """No commit of a call on tables that its image cannot use."""
        for (ns, actor, call), rows in self.calls.items():
            for x in rows:
                if "tables" not in x or x["event"] == "forgotten" or x.get("fault") in ("cancelled", "damaged"):
                    continue
                self.v.checked["A18"] += 1
                if x["tables"] not in self.lives[x["build"]]:
                    self.bad("A18", call, "build %s cannot use tables %s" % (x["build"], x["tables"]), x)
                    break

    def A19(self):
        """A call that was started again has one successor, made in the commit that ended it."""
        for where, rows in self.journal.items():
            for i, x in enumerate(rows):
                if x.get("successor"):
                    self.v.checked["A19"] += 1
                    after = rows[i + 1] if i + 1 < len(rows) else {}
                    if x["event"] != "ended" or x.get("fault") != "cancelled" or (after.get("event"), after.get("call"), after.get("restart_of"), after.get("life")) != (
                            "accepted", x["successor"], x["call"], x["life"]):
                        self.bad("A19", x["call"], "started again, but its successor was not made in the same commit", x, after)
                elif x.get("restart_of"):
                    before = rows[i - 1] if i else {}
                    if before.get("successor") != x["call"] or before.get("call") != x["restart_of"]:
                        self.bad("A19", x["restart_of"], "a successor of a call that this commit did not end", x)

    def A20(self):
        """An answer for another actor goes when the asker is over. Whoever made the history has measured this: the lines do not show it."""
        if "answers_left" in self.all_final:
            asked = {x["call"] for rows in self.journal.values() for x in rows if x["event"] == "accepted" and x.get("parent_call")}
            self.v.checked["A20"] += len(asked)
            for call in self.all_final["answers_left"]:
                self.bad("A20", call, "its asker is long over, and the answer is still kept")

    def A21(self):
        """An actor is started only on a machine that can continue all its open calls."""
        cannot, memory = set(self.all_final.get("frame_machines", ())), set(self.all_final.get("memory_calls", ()))
        if not cannot:
            return
        for where, rows in self.journal.items():
            open_calls = set()
            started = {x["life"]: x["server"] for rows_ in self.servers.values() for x in rows_ if x["event"] == "woke" and (x["namespace"], x["actor"]) == where}
            for i, x in enumerate(rows):
                server = x.get("server") or started.get(x["life"])
                if x["event"] == "woke":
                    self.v.checked["A21"] += 1
                    if server in cannot and open_calls:
                        self.bad("A21", sorted(open_calls)[0], "its actor was started on a machine that cannot continue it", x)
                elif x["event"] == "accepted" and x["call"] in memory:
                    after = rows[i + 1] if i + 1 < len(rows) else {}
                    if (after.get("event"), after.get("call"), after.get("fault")) == ("ended", x["call"], "cancelled"):
                        continue  # cancelled before anybody asked: the row is over from the start
                    open_calls.add(x["call"])
                    if server in cannot:
                        self.bad("A21", x["call"], "accepted on a machine that cannot continue it", x)
                elif x["event"] == "ended":
                    open_calls.discard(x["call"])

    def A22(self):
        """Every outward request has one number, saved before it is first sent, and is always sent alike. A scheduled call is a row
        of the caller's commit: it is accepted once, when it is due."""
        saved, done, sendings, performed, told = {}, {}, defaultdict(list), defaultdict(list), {}
        for where, rows in self.journal.items():
            for x in rows:
                if x["event"] in ("effect", "effect_done"):
                    key, there = where + (x["effect"],), saved if x["event"] == "effect" else done
                    if key in there:
                        self.bad("A22", x["call"], "two commits have %s for the number %s" % (x["event"], x["effect"]), there[key], x)
                    there.setdefault(key, x)
        for rows in self.servers.values():
            for x in rows:
                if x["event"] == "sending":
                    sendings[x["namespace"], x["actor"], x["effect"]].append(x)
                elif x["event"] in ("effect", "effect_done"):
                    told.setdefault((x["event"], x["namespace"], x["actor"], x["effect"], x["life"]), x)
                elif x["event"] == "ended":
                    told.setdefault(("ended", x["namespace"], x["actor"], x["call"], x["life"]), x)
        for x in self.lines:
            if x["writer"] == "receiver":
                performed[x["namespace"], x["actor"], x["effect"]].append(x)
        self.effects, self.sendings, self.performed = saved, sendings, performed

        def before(x, end, name):
            """Was this attempt made before that commit? One life is one server, so its own lines have an order."""
            line = told.get((end["event"],) + name + (end["life"],))
            return x["life"] < end["life"] or x["life"] == end["life"] and (line is None or x["seq"] < line["seq"])

        for key in list(sendings) + [k for k in performed if k not in sendings]:
            if key not in saved or saved[key]["kind"] == "schedule":
                x = (sendings[key] or performed[key])[0]
                self.bad("A22", x.get("call"), "%s went out, and no commit has this number for an outward request" % key[2], x)
        keeps = self.all_final.get("keeps_numbers")
        for key, x in saved.items():
            self.v.checked["A22"] += 1
            call, number, tries, end = x["call"], x["effect"], sendings[key], done.get(key)
            if x["kind"] == "schedule":
                self.scheduled(key, x)
                continue
            if x["kind"] not in ("broadcast", "request"):
                self.v.why.append("%s has the unknown kind %s" % (number, x["kind"]))
            for y in tries:
                if (y["to"], y["input_hash"], y["call"]) != (x["to"], x["input_hash"], call):
                    self.bad("A22", call, "%s was sent with another content or receiver than was saved" % number, x, y)
                knew = told.get(("effect",) + key + (y["life"],))
                if y["life"] < x["life"] or y["life"] == x["life"] and (knew is None or y["seq"] < knew["seq"]):
                    self.bad("A22", call, "%s was sent before the server knew that it is saved" % number, x, y)
                if end and not before(y, end, key) and y["life"] >= end["life"]:
                    self.bad("A22", call, "%s was sent again after the commit that ends it" % number, end, y)
            over = next((e for e in self.ends.get(key[:2] + (call,), []) if e.get("fault") not in ("cancelled", "damaged")), None)
            for last, name in ((end, key), (over, key[:2] + (call,))):
                if last and not any(before(y, last, name) for y in tries):
                    self.bad("A22", call, "%s was never sent before %s" % (number, "it was recorded as done" if last is end else "the call ended"), x, last)
                    break
                if last and x["kind"] == "request" and not performed[key]:
                    self.bad("A22", call, "%s is over, and its receiver never did it" % number, x, last)
                    break
            times = Counter(y["receiver"] for y in performed[key])
            for y in performed[key]:
                if y["input_hash"] != x["input_hash"]:
                    self.bad("A22", call, "%s did %s with another content than was saved" % (y["receiver"], number), x, y)
            for receiver, n in times.items():
                if keeps is None or receiver not in keeps:
                    self.v.why.append("final.json does not say whether %s keeps numbers" % receiver)
                elif keeps[receiver] and n > 1:
                    self.bad("A22", call, "%s keeps numbers and did %s %d times" % (receiver, number, n), *[y for y in performed[key] if y["receiver"] == receiver])
        for (ns, actor, call), rows in self.calls.items():
            self.all_saved(call, rows)
            if call.startswith("due:") and (ns, actor, call) not in saved and "%s/%s" % (ns, actor) not in self.head.get("forks_continue", []):
                self.bad("A22", call, "a scheduled call began, and no commit scheduled it", rows[0])

    def all_saved(self, call, rows):
        """A request that was lost before it had a row leaves no line. Only the test knows that its program made one at this step."""
        want, have, taken = self.undisturbed.get(call, {}).get("effects", {}), defaultdict(set), 0
        for x in rows if want else ():
            if x["event"] == "effect":
                have[x["step"]].add(x["effect"])
        for x in rows if want else ():
            taken += x["event"] == "taken_over"
            if self.other_reply(x) or x.get("fault") in ("cancelled", "damaged"):
                break
            lost = set(want.get(str(x["step"] - taken), ())) - have[x["step"]]
            if lost and x["event"] not in ("effect", "taken_over"):
                self.bad("A22", call, "step %s was committed without %s, which it asks for" % (x["step"], " ".join(sorted(lost))), x)

    def scheduled(self, key, x):
        rows, number = self.calls.get(key, []), x["effect"]
        for a, after in zip(rows, rows[1:] + [{}]):
            if a["event"] != "accepted":
                continue
            if a.get("input_hash") != x["input_hash"]:
                self.bad("A22", number, "the scheduled call began with another input than was saved", x, a)
            if (after.get("event"), after.get("fault"), after.get("life")) == ("ended", "cancelled", a["life"]):
                continue  # cancelled before its time: the row is over without a start
            self.v.checked["A11"] += 1
            if a["wall_ns"] < x["due_ns"]:
                self.bad("A11", number, "a scheduled call began %d ns before its time" % (x["due_ns"] - a["wall_ns"]), x, a)
        if rows or key in self.damaged or x["build"] not in self.builds:
            return
        now = self.head.get("ended_wall_ns")
        if now is None:
            self.v.why.append("%s never began, and the first line has no ended_wall_ns to say whether it was due" % number)
        elif now >= x["due_ns"] + self.head["end_ns"]:
            self.bad("A22", number, "the scheduled call never began, %d ns after its time" % (now - x["due_ns"]), x)
        elif now >= x["due_ns"]:
            self.v.why.append("%s was due and had not begun when the run ended, before the set time" % number)

    def reached(self):
        m = self.v.moments
        if not self.calls:
            self.v.why.append("no call was accepted")
        for x in self.driver:
            if x["event"] in ("fork", "deploy", "pause", "split", "drain"):
                m.add(x["event"])
            if x["event"] == "damaged":
                m.add("a damaged row")
            if x["event"] == "image_deleted":
                m.add("an old image deleted")
            if x.get("fault") == "gone":
                m.add("a caller too late for the outcome")
            if x.get("fault") == "conflict":
                m.add("another input under a used number")
        for rows in self.journal.values():
            tables, open_calls = {x["tables"] for x in rows if "tables" in x}, {}
            if len(tables) > 1:
                m.add("an actor's tables changed")
            for x in rows:
                if x.get("restart_of"):
                    m.add("a call started again")
                if x["event"] == "accepted":
                    open_calls[x["call"]] = x["build"]
                    if len(set(open_calls.values())) > 1:
                        m.add("calls of two images open in one actor")
                elif x["event"] == "ended":
                    open_calls.pop(x["call"], None)
        repeats = Counter((k[:3], x.get("input_hash")) for k, x in self.sent.items())
        if any(n > 1 for n in repeats.values()):
            m.add("a repeated call")
        if any("empty_ns" in t for t in self.moves):
            m.add("a planned move")
        if any("stopped_ns" in t and t["stopped_ns"] < t.get("empty_ns", float("inf")) for t in self.moves):
            m.add("a machine gone before its drain ended")
        told = {x.get("server") for x in self.driver if x["event"] == "drain"}
        if any(x["event"] == "emptied" and name not in told for name, rows in self.servers.items() for x in rows):
            m.add("an actor slept")
        steps = {(w, owner_of_step(x), x["step"], x["life"]) for w, r in self.journal.items() for x in r if x["event"] not in ("woke", "closed")}
        for name, rows in self.servers.items():
            open_ends, unfinished = set(), set()
            for x in rows:
                key = (x.get("actor"), x.get("call"))
                if x["event"] == "ended":
                    open_ends.add(key)
                    unfinished.discard(key)
                elif x["event"] == "replied":
                    open_ends.discard(key)
                elif x["event"] in ("accepted", "saved", "waiting"):
                    unfinished.add(key)
                elif x["event"] == "fenced":
                    m.add("a stale commit refused")
                elif x["event"] == "save_unknown":
                    did = ((x["namespace"], x["actor"]), owner_of_step(x), x["step"], x["life"]) in steps
                    m.add("a lost reply to a commit that happened" if did else "a lost reply to a commit that did not happen")
                elif x["event"] == "refused_row":
                    m.add("a damaged row refused")
            if name in self.stopped:
                if open_ends:
                    m.add("a stop between commit and reply")
                if unfinished:
                    m.add("a stop during a call")
        # Whoever asks after the faults have ended only fetches what is there.
        healed = min([x["seq"] for x in self.driver if x["event"] == "heal"] or [float("inf")])
        waiting_for = defaultdict(int)
        for x in self.driver:
            if x["event"] == "heard" and self.sent[x["namespace"], x["actor"], x["call"], x["attempt"]]["seq"] < healed:
                waiting_for[x["namespace"], x["actor"], x["call"]] += 1
        for key, rows in self.calls.items():
            if len({x["life"] for x in rows}) > 1:
                m.add("a call continued by another life")
                if any(a["event"] == "waiting" and a["life"] != b["life"] for a, b in zip(rows, rows[1:])):
                    m.add("a wait that ended in another life")
            if self.ends[key] and not waiting_for[key]:
                m.add("a call finished that nobody heard")
            if self.ends[key] and self.ends[key][0].get("fault"):
                m.add("a cancelled call" if self.ends[key][0]["fault"] == "cancelled" else "a failed call")
            if any(x["event"] == "incoming" for x in rows):
                m.add("a call between actors")
                for x in rows:
                    if x["event"] == "incoming" and x.get("fault") in ("damaged", "deadline"):
                        m.add("an asker heard: " + x["fault"])
                if any(a["event"] == "outgoing" and a["life"] != b["life"] for a, b in zip(rows, rows[1:])):
                    m.add("a reply that reached another life")
            if any(x["event"] == "forgotten" for x in rows):
                m.add("an outcome forgotten")
            if any(x["event"] == "taken_over" for x in rows):
                m.add("a call taken over")
                if any(a["event"] == "outgoing" and b["event"] == "taken_over" for a, b in zip(rows, rows[1:])):
                    m.add("a call taken over while it asked")
                if any(a["event"] == "waiting" and b["event"] == "taken_over" for a, b in zip(rows, rows[1:])):
                    m.add("a call taken over while it waited")
                if rows[0]["build"] not in self.builds and self.ends[key]:
                    m.add("a call that outlived its image")
            if self.image(rows) not in self.builds and not self.ends[key]:
                m.add("a call left without its build")
        for key, x in self.effects.items():
            tries, seen = self.sendings[key], Counter(y["receiver"] for y in self.performed[key])
            if len({y["life"] for y in tries}) > 1:
                m.add("a %s sent by two lives" % x["kind"])
            if tries and not seen:
                m.add("a %s that nobody saw" % x["kind"])
            if any(n > 1 for n in seen.values()):
                m.add("a %s seen twice" % x["kind"])
            if x["kind"] == "schedule" and key in self.calls and self.ends[key]:
                begun = self.calls[key][0]
                if len(self.calls[key]) == 2 and self.ends[key][0].get("fault") == "cancelled":
                    m.add("a scheduled call cancelled")
                else:
                    m.add("a scheduled call that ran")
                    if begun["life"] != x["life"]:
                        m.add("a scheduled call that began in another life")
        for want in self.head.get("expect", []):
            if want in RULES:
                if not self.v.checked[want]:
                    self.v.why.append("%s had nothing to check" % want)
            elif want not in m:
                self.v.why.append("never reached: %s" % want)


def main(folders):
    codes = {"pass": 0, "broken": 1, "does not count": 3}
    worst = []
    for folder in folders:
        try:
            verdict = judge(*H.read(folder))
        except H.Malformed as e:
            verdict = Verdict()
            verdict.why.append(str(e))
        print("%s: %s" % (folder, verdict.text()))
        worst.append(codes[verdict.word])
    return 1 if 1 in worst else max(worst)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
