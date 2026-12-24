#!/usr/bin/env python3
"""Judges histories against the assertions of docs/contract.md that today's runner can be judged by: A1, A3, A4, A5, A7, A9, R2.

usage: check.py HISTORY.jsonl...            prints pass, broken or "does not count" for each, and exits with 1 unless all pass
       check.py --planted HISTORY.jsonl     damages a passing history in ten or eleven ways and demands that each is noticed
Not judged, because the runner has no call numbers and records no outcomes yet: A2, A6, A8, A10 to A14.
"""
import collections, copy, json, sys

# What must have happened, or the run proves nothing. (event, field=value...)
REACHED = {
    "awake": [("saved", dict(server="A")), ("watch_over", {})],
    "wake": [("fault", {}), ("saved", dict(server="A")), ("watch_over", {})],
    "owner-paused": [("fault", dict(fault="stop", point=True)), ("released", dict(server="A"))],
    "owner-stuck": [("fault", dict(fault="stuck")), ("released", dict(server="A"))],
    "owner-split": [("fault", dict(fault="split")), ("save_unknown", dict(server="A"))],
    "takeover": [("fault", {}), ("woke", dict(server="B"))], "default-takeover": [("fault", {}), ("woke", dict(server="B"))],
}


def has(L, event, want):
    return any(l["event"] == event and all((k in l) if v is True else l.get(k) == v for k, v in want.items()) for l in L)


def judge(L):
    """Returns (problems, reasons why the run does not count)."""
    bad, void = [], []
    name = L[0]["run"]
    for l in L:
        if l["event"] == "broken_run": void.append(l["why"])
    for prefix, moments in REACHED.items():
        if name.startswith(prefix):
            void += [f"never reached: {e} {w}" for e, w in moments if not has(L, e, w)]
    if name.startswith("owner") and "short" not in name:
        if not has(L, "woke", dict(server="B")): void.append("never reached: B takes over")
        # the old owner must really have asked for its commit, or nothing was refused
        if name in ("owner-paused", "owner-stuck"):
            t = next((l["mono_ns"] for l in L if l["event"] == "released"), 0)
            if not any(l["event"] in ("saved", "save_unknown") and l.get("server") == "A" and l["mono_ns"] > t for l in L):
                void.append("never reached: the answer to the old owner's commit")
    finals = {l["key"]: l["tables"] for l in L if l["event"] == "final"}
    if not name.count("takeover") and not finals: void.append("no final database")

    commits = collections.defaultdict(list)
    for l in L:
        if l["event"] == "commit": commits[l["key"]].append(l)
    for key, t in finals.items():
        J = sorted(commits[key], key=lambda l: l["pos"])
        if any(not isinstance(v, list) for v in t.values()): void.append(f"{key}: a table could not be read"); continue
        steps, rows = collections.defaultdict(list), collections.defaultdict(list)
        for j in J:
            if j["row"] == "-1": bad.append(f"A9 {key}: a write of the old owner {j['server']} is in the database")
            else: rows[j["row"]].append(j)
        for row, js in rows.items():
            if js[0]["call"] != "visit": steps[js[0]["call"]] += [j["step"] for j in js]
        for a, b in zip(J, J[1:]):
            if b["life"] < a["life"]: bad.append(f"A9 {key}: {b['server']} (life {b['life']}) committed after life {a['life']}")
        # A3, A4: an order is started once (step 1) and finished once (step 2), and both agree
        started = collections.Counter(n.strip("#") for _, n in t["started"])
        done = collections.Counter(n.strip("#") for _, n, _ in t["finished"])
        ids = {i: n for i, n in t["started"]}
        for c in set(steps) | set(started) | set(done):
            s = steps.get(c, [])
            if s != list(range(1, len(s) + 1)): bad.append(f"A4 {key}: steps of {c} are {s}")
            if started[c] != (len(s) >= 1) or done[c] != (len(s) >= 2):
                bad.append(f"A3 {key}: {c} has {len(s)} steps in the journal, but {started[c]} rows started and {done[c]} finished")
        for _, n, first in t["finished"]:
            if ids.get(first) != n: bad.append(f"A4 {key}: finished {n} remembers row {first}, which is {ids.get(first)}")
        if t["frozen"]: bad.append(f"A1 {key}: {len(t['frozen'])} saved calls are still not finished, even after a visit")
        # R2: what Rivet confirmed is there
        there = {(j["row"], j["server"]): 0 for j in J}
        for j in J: there[j["row"], j["server"]] += 1
        told = collections.Counter((l["row"], l["life"]) for l in L if l["event"] == "saved" and l["key"].find(f"-{key}\"") > 0)
        for (row, life), n in told.items():
            if there.get((row, life), 0) < n: bad.append(f"R2 {key}: Rivet confirmed {n} commits of row {row} by {life}, the journal has {there.get((row, life), 0)}")
        # A5, A7: what callers heard
        fin = {n.strip("#"): i for i, n, _ in t["finished"]}
        for l in L:
            if l["event"] == "heard" and l["key"] == key and l.get("ok") and fin.get(l["call"]) != l["value"]["asked"]:
                bad.append(f"A5 {key}: the caller of {l['call']} heard {l['value']}, the database has {fin.get(l['call'])}")
    # A1: finished before anybody visited
    over = next((l for l in L if l["event"] == "watch_over"), None)
    if over:
        # An order is finished by its second commit. Only the journal proves it: a server says "ended" even when its database
        # is closed, and one that is killed right after a commit cannot say "saved".
        J = [l for l in L if l["event"] == "commit" and l["call"] not in ("visit", "probe") and l["at_ms"] * 1e6 < over["wall_ns"]]
        rows = collections.Counter(l["row"] for l in J)
        left = [r for r, n in rows.items() if n < 2]
        if not rows: void.append("never reached: a saved call")
        if left: bad.append(f"A1: {len(left)} of {len(rows)} saved calls did not finish" + ("" if over["visited"] == "same" else " without a visit"))
    return bad, void


def verdict(path):
    L = [json.loads(l) for l in open(path)]
    bad, void = judge(L)
    return ("does not count" if void else "broken" if bad else "pass"), void + bad


def times(path):
    """Seconds from the fault to the first start of each actor on a server that was started later."""
    L = [json.loads(l) for l in open(path)]
    f = next((l for l in L if l["event"] == "fault"), None)
    return sorted((l["mono_ns"] - f["mono_ns"]) / 1e9 for l in L if f and l["event"] == "woke" and l["server"] != "A" and "other" not in l["key"])


def planted(L):
    """Each damage is a mistake the runner or Rivet could make. The history must be one that passes, with one order at least."""
    def find(D, e, **w): return next(l for l in D if l["event"] == e and all(l.get(k) == v for k, v in w.items()))
    def drop_commit(D): D.remove(find(D, "commit", step=2))
    def twice(D): f = find(D, "final")["tables"]["finished"]; f.append([f[-1][0] + 1] + f[-1][1:])
    def lost_write(D): find(D, "final")["tables"]["finished"].pop()
    def wrong_memory(D): find(D, "final")["tables"]["finished"][0][2] += 7
    def stale_write(D): c = copy.deepcopy(find(D, "commit")); c.update(row="-1", call="probe", pos=99); D.append(c)
    def old_life(D): c = find(D, "commit", step=2); c["life"] = find(D, "commit", step=1)["life"] - 1
    def left(D): find(D, "final")["tables"]["frozen"].append([1, 2])
    def lie(D): D.append(dict(find(D, "sent"), event="heard", ok=True, value={"text": "", "asked": 99}))
    def forgot(D): j = find(D, "commit", step=2); D.append(dict(find(D, "saved"), row=j["row"], life="B/0/9"))
    def silent(D): D[:] = [l for l in D if not (l["event"] in ("released", "ended", "watch_over"))]
    def only_ended(D): find(D, "commit", step=2)["at_ms"] = find(D, "watch_over")["wall_ns"] // 10**6 + 5
    ok = True
    for f in ((only_ended,) if has(L, "watch_over", {}) else ()) + (drop_commit, twice, lost_write, wrong_memory, stale_write, old_life, left, lie, forgot, silent):
        D = copy.deepcopy(L); f(D); bad, void = judge(D)
        ok &= bool(bad or void)
        print(f"  planted {f.__name__:13} {'noticed: ' + (bad + void)[0] if bad or void else 'NOT NOTICED'}")
    return ok


def main():
    args = [a for a in sys.argv[1:] if a != "--planted"]; fine = True
    for p in args:
        L = [json.loads(l) for l in open(p)]
        bad, void = judge(L)
        print(f"{L[0]['run']:24} " + ("does not count" if void else "broken" if bad else "pass"))
        for x in void + bad: print("    " + x)
        fine &= not (bad or void)
        if "--planted" in sys.argv: fine = planted(L) and fine
    sys.exit(0 if fine else 1)

if __name__ == "__main__": main()
