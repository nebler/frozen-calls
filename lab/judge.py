#!/usr/bin/env python3
"""Judges the lab's runs: history/check.py decides; this file adds only what that checker cannot express.

usage: judge.py NOTES.jsonl...              the verdicts; exits with 1 unless all pass
       judge.py --planted NOTES.jsonl...    damages each history in many ways and demands that the shared checker notices

KNOWN are the complaints that today's runner earns in every run. They are counted and shown, never hidden, and they end when
the runner keeps the outcomes of calls that succeeded."""
import collections, copy, json, sys
import export
import check    # history/check.py; export.py put its folder on the path

KNOWN = {("A2", "the kept outcome is not the committed one: None"): "the outcome of a call that succeeded is not kept"}


def only_here(raw):
    """What the shared format cannot say. (problems, reasons why the run does not count)"""
    bad, void = [], [l["why"] for l in raw if l["event"] == "broken_run"]
    void += [f"{l['event']}: {l['message']}" for l in raw if l["event"] == "lab_failed"]
    void += [f"{l['key']}: a journal line without a life" for l in raw if l["event"] == "final" for j in l["tables"]["journal"] if j[5] is None]
    # an old owner that can still read is not shut out, even if it writes nothing
    took = [l["mono_ns"] for l in raw if l["event"] == "woke" and l["server"] == "B" and not l["status"]]
    for l in raw:
        if l["event"] in ("probe_read", "probe_write") and l["server"] == "A" and took and l["mono_ns"] > took[0] and not l["status"]:
            bad.append(("L1", None, f"the old owner could still {l['event'][6:]} the database", [])); break
    if any(l["event"] == "plan" and l.get("old_reads") for l in raw) and not any(l["event"] == "probe_read" and l["server"] == "A" and took and l["mono_ns"] > took[0] for l in raw):
        void.append("never tried: a read by the old owner after the move")
    # the race that a run about removing the guard is for
    gone, met = set(), 0
    for l in raw:
        at = (l.get("server"), l.get("key"))
        if l["event"] == "job_remove": gone.add(at)
        if l["event"] == "job_removed": gone.discard(at)
        met += l["event"] == "accepting" and at in gone
    if not met and any(l["event"] == "plan" and l.get("removing") for l in raw): void.append("never reached: an order that arrives while the job is being removed")
    # "not saved" has to be true
    for l in raw:
        if l["event"] == "heard" and not l["ok"] and isinstance(l["value"], dict) and l["value"].get("code") == "not_saved":
            if any(j[3] == l["call"] for f in raw if f["event"] == "final" for j in f["tables"]["journal"]):
                bad.append(("L3", l["call"], "the caller heard that nothing was written, and something was", []))
    # what Rivet confirmed about a call must be in the database, also if the actor was new (see startup_only in export.py)
    there = {(f["key"], j[6]) for f in raw if f["event"] == "final" for j in f["tables"]["journal"] if j[1] == "woke"}
    asked, told = {k for k, _ in there}, set()
    for l in raw:
        k = json.loads(l["key"])[0][len(raw[0]["run"]) + 1:] if l.get("writer") == "server" and l["key"] else None
        if l["event"] in ("saved", "waiting", "ended") and k in asked and (k, l["life"]) not in there and l["life"] not in told:
            told.add(l["life"]); bad.append(("L4", l["call"], f"{k}: Rivet confirmed that this was {l['event']}, and the whole life of the actor is gone", []))
    # a second end, seen by the servers themselves: this does not rest on the lab's journal, which could hide or invent one
    ends = collections.defaultdict(set)
    for l in raw:
        if l["event"] == "ended" and l.get("writer") == "server" and l["row"] != "0": ends[l["key"], l["row"]].add(l["life"])
    bad += [("L5", None, f"{k} row {r}: Rivet confirmed its end in {len(v)} lives: {', '.join(sorted(v))}", []) for (k, r), v in ends.items() if len(v) > 1]
    # an order that ended well has written its last line, also if nobody was there to hear its answer
    for l in raw:
        if l["event"] != "final" or not {"started", "finished"} <= l["tables"].keys(): continue
        t = l["tables"]; begun, done = ([r[1] for r in t[x]] for x in ("started", "finished"))
        for j in t["journal"]:
            if j[1] == "ended" and not str(j[7]).startswith("!") and f"#{j[3]}#" in begun and f"#{j[3]}#" not in done:
                bad.append(("L6", j[3], f"{l['key']}: it ended, and its last write is not there", []))
    # the repeating job must be gone at the end, when no saved call is left
    want = next((l.get("guard_gone") for l in raw if l["event"] == "plan"), None)
    for l in raw if want else []:
        if l["event"] == "final" and l["tables"].get("jobs") and not l["tables"]["frozen"]:
            bad.append(("L2", None, f"{l['key']}: the repeating job is still there, and no saved call is left", []))
    return bad, void


def verdict(path):
    """(word, new complaints, known complaints by kind)"""
    raw = export.read(path)
    bad, void = only_here(raw)
    if any(l["event"] == "broken_run" for l in raw): return "does not count", void, {}
    if any(l["event"] == "planned_tables" for l in raw):    # planned calls: lab/planned.py
        import planned
        *shared, problems = planned.convert(raw)
        v = check.judge(*shared)
        nameless = {l["call"] for l in shared[1] if l["event"] == "accepted" and l["build"] == planned.OPEN}
        new, _ = split(v)
        new += [b for b in v.broken if b not in new and b[1] not in nameless]    # the outcome of a call in the server's table has to be there
        own = [w for l in raw if l["event"] == "own_checks" for w in l["bad"]]
        said = [f"{r} call {c}: {m}" for r, c, m, _ in new + problems + bad] + own
        why = void + v.why
        return "broken" if said else "does not count" if why else "pass", said + why, collections.Counter(KNOWN[b[0], b[2]] for b in v.broken if b not in new)
    for l in raw:    # numbered calls are judged by lab.py from the server's own table; check.py has nothing to look at
        if l["event"] == "numbered":
            void += [] if l["accepted"] else ["no call was accepted"]
            return "broken" if l["bad"] else "does not count" if void else "pass", l["bad"] + void, {}
    v = check.judge(*export.convert(raw))
    strict = next((l.get("strict", []) for l in raw if l["event"] == "plan"), [])
    new, known = split(v, strict)
    new += bad
    why = void + v.why
    own = [w for l in raw if l["event"] == "own_checks" for w in l["bad"]]
    return ("broken" if new or own else "does not count" if why else "pass"), [f"{r} call {c}: {m}" for r, c, m, _ in new] + own + why, known


def split(v, strict=()):
    """A gap is known only for a call that succeeded and has one end. A call with two ends keeps every complaint."""
    twice = {b[1] for b in v.broken if b[2] in ("two outcomes", "the same number was accepted twice")}
    gap = lambda b: (b[0], b[2]) in KNOWN and b[0] not in strict and b[1] not in twice and not any(l.get("fault") for l in b[3])
    return [b for b in v.broken if not gap(b)], collections.Counter(KNOWN[b[0], b[2]] for b in v.broken if gap(b))


def rules(path):
    return {w.split()[0] for w in verdict(path)[1]}


def times(path):
    """Seconds from the first fault to the first start of each actor on another server."""
    raw = export.read(path)
    f = next((l for l in raw if l["event"] == "fault"), None)
    first = {}
    for l in raw:
        if f and l["event"] == "starting" and l["server"] != "A" and l["mono_ns"] > f["mono_ns"] and "other" not in l["key"]: first.setdefault(l["key"], l["mono_ns"])
    return sorted((t - f["mono_ns"]) / 1e9 for t in first.values())


def wakes(path):
    """For runs with a wake-up: how often it fired, and how often the actor started and slept."""
    raw = export.read(path)
    end = next((l["mono_ns"] for l in raw if l["event"] in ("watch_over", "end")), 0)
    n = collections.Counter(l["event"] for l in raw if l["mono_ns"] < end)
    stop = next((l["mono_ns"] for l in raw if l["event"] == "registry" and l["server"] == "A2" and l["what"] == 2), 0)
    back = sorted((l["mono_ns"] - stop) / 1e9 for l in raw if stop and l["event"] == "starting" and l["server"] == "A2" and l["mono_ns"] < end)
    late = ""
    for l in raw:    # a call whose wait ended in another life: how long after its time did it go on?
        if l["event"] == "final" and n["tick"]:
            due = {j[2]: j[8] for j in l["tables"]["journal"] if j[1] == "waiting"}
            for j in l["tables"]["journal"]:
                if j[1] == "saved" and j[2] in due and "long" in raw[0]["run"]: late = f" went on {(j[9] - due[j[2]]) / 1e9:.1f} s after its time"
    return late + (f" ticks {n['tick']}" if n["armed"] + n["job_set"] else "") + (f" starts {n['starting']} sleeps {n['actor_ended']}" if n["tick"] else "") + (
        f" back after {back[0]:.1f} to {back[-1]:.1f} s" if back else "")


# ---- planted mistakes, made in the shared format: name -> (rule that must notice, damage)
def find(L, writer, event, **w): return next(x for x in L if x["writer"] == writer and x["event"] == event and all(x.get(k) == v for k, v in w.items()))
def renumber(head, L):
    n = collections.Counter()
    for x in L: w = export.H.source(x); n[w] += 1; x["seq"] = n[w]
    head["lines"] = dict(n)

def p_drop_commit(h, L, f, u): L.remove(find(L, "journal", "saved", step=3))
def p_written_twice(h, L, f, u): d = f["actors"][0]["data"]; d.append(dict(d[-1]))
def p_lost_write(h, L, f, u): f["actors"][0]["data"].pop()
def p_wrong_memory(h, L, f, u):
    x = find(L, "journal", "saved", step=3)
    for y in L:
        if y["event"] == "saved" and y["call"] == x["call"] and y["step"] == 3: y["value_hash"] = "other"
    next(d for a in f["actors"] for d in a["data"] if d["call"] == x["call"] and d["step"] == 3)["value_hash"] = "other"
def p_stale_write(h, L, f, u):
    # an actor that has had a second life; in the first one nothing would be stale
    x = next(x for x in L if x["writer"] == "journal" and x["event"] == "saved" and any(y["writer"] == "journal" and y["actor"] == x["actor"] and y["life"] > x["life"] for y in L)); y = dict(x, call="probe", value_hash="p", life=x["life"])
    at = max(i for i, l in enumerate(L) if l["writer"] == "journal" and l["actor"] == x["actor"]); L.insert(at + 1, y)
    next(a for a in f["actors"] if a["actor"] == x["actor"])["data"].append(dict(call="probe", step=1, value_hash="p"))
def p_old_life(h, L, f, u): x = find(L, "journal", "saved", step=3); x["life"] = 0
def p_never_ends(h, L, f, u):
    c = find(L, "journal", "ended")["call"]; L[:] = [x for x in L if not (x["event"] in ("ended", "heard", "replied") and x.get("call") == c)]
def p_lie(h, L, f, u): s = find(L, "driver", "sent"); L.append(dict(s, event="heard", value_hash="lie")); L[-1].pop("input_hash")
def p_false_failure(h, L, f, u): s = find(L, "driver", "sent"); L.append(dict(s, event="heard", fault="sql.failed")); L[-1].pop("input_hash")
def p_forgotten_commit(h, L, f, u): s = find(L, "server", "saved"); L.append(dict(s, step=9))
def p_short_wait(h, L, f, u): find(L, "journal", "waiting")["due_ns"] += 10**12
def p_two_ends(h, L, f, u): i = L.index(find(L, "journal", "ended")); L.insert(i + 1, dict(L[i], step=L[i]["step"] + 1))
def p_same_life(h, L, f, u): s = find(L, "server", "woke"); L.append(dict(s, server="Z"))
def p_missing_lines(h, L, f, u): h["lines"][export.H.source(L[-1])] += 1
def p_silent_server(h, L, f, u): L[:] = [x for x in L if x["writer"] != "server"]
def p_unreached(h, L, f, u): h["expect"] = ["a stop between commit and reply that never was"]
PLANTED = dict(drop_commit="A3 A4", written_twice="A3", lost_write="A3", wrong_memory="A4", stale_write="A9", old_life="A9", never_ends="A1", lie="A5",
    false_failure="A7", forgotten_commit="A3", short_wait="A11", two_ends="A2", same_life="A9", missing_lines="void", silent_server="void", unreached="void")


def planted(path):
    raw, ok = export.read(path), True
    if any(l["event"] == "plan" and l.get("old_reads") for l in raw):    # in the lab's own notes: the old owner's reads work, and: it never reads
        lets = "L1" in {b[0] for b in only_here([dict(l, status=0) if l["event"] == "probe_read" else l for l in raw])[0]}
        none = any("never tried" in w for w in only_here([l for l in raw if l["event"] != "probe_read"])[1])
        ok = lets and none; print(f"  planted old_owner_reads   {'noticed by L1' if lets else 'NOT NOTICED'}\n  planted no_read_tried     {'noticed: void' if none else 'NOT NOTICED'}")
    for name, want in PLANTED.items():
        h, L, f, u = copy.deepcopy(export.convert(raw))
        try: globals()["p_" + name](h, L, f, u)
        except StopIteration: print(f"  planted {name:17} not possible in this run"); continue
        if name != "missing_lines": renumber(h, L)
        v = check.judge(h, L, f, u)
        got = {b[0] for b in split(v)[0]} or ({"void"} if v.why else set())
        good = bool(got & set(want.split()))
        ok &= good
        print(f"  planted {name:17} {'noticed by ' + ' '.join(sorted(got)) if got else 'NOT NOTICED'}{'' if good else ' EXPECTED ' + want}")
    return ok


def main():
    paths, fine = [a for a in sys.argv[1:] if a != "--planted"], True
    for p in paths:
        word, why, known = verdict(p)
        print(f"{export.read(p)[0]['run']:26} {word}" + "".join(f"   [known: {k} x{n}]" for k, n in known.items()))
        for w in why[:8]: print("    " + w)
        fine &= word == "pass"
        if "--planted" in sys.argv: fine = planted(p) and fine
    sys.exit(0 if fine else 1)

if __name__ == "__main__": main()
