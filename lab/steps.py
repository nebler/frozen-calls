#!/usr/bin/env python3
"""Where the time goes between a kill and the first answer from stored state. usage: steps.py FOLDER... (of runs of steps-*)
For each step the middle value and the largest, in ms, over all kills of a row."""
import collections, datetime, glob, json, re, statistics, sys

STEPS = "noticed told gave_up given open read ended state".split()
print("| Row | Kills | " + " | ".join(("engine has asked the dead server to stop", "told", "engine gives the server up", "given to a server, which starts the actor", "database open", "saved call read", "saved call finished", "**caller has stored state**")) + " |")
print("|---|---|" + "---|" * len(STEPS))
rows = collections.defaultdict(list)
for folder in sys.argv[1:]:
    waited = []    # (when the engine stopped waiting for a dead server's answer, how long it had waited), both in ns
    clock = lambda l: datetime.datetime.fromisoformat(re.search(r"ts=(\S+?)Z", l)[1][:26]).replace(tzinfo=datetime.timezone.utc).timestamp() * 1e9
    gone = {}    # server name at the engine -> when the engine ended the actor's life, wall clock in ms
    for p in glob.glob(folder + "/engine*/engine.log"):
        for l in open(p, errors="replace"):
            if "ending the epoch without" in l:
                gone.setdefault(re.search(r"envoy_key=(\S+)", l)[1], clock(l))
            if "stop went unacknowledged" in l: waited.append((clock(l), int(re.search(r"waited_ms=(\d+)", l)[1]) * 1e6))
    for p in sorted(glob.glob(folder + "/steps-*.jsonl")):
        L = [json.loads(l) for l in open(p)]
        if any(l["event"] == "broken_run" for l in L): print("broken:", p, file=sys.stderr); continue
        t0 = next(l for l in L if l["event"] == "fault")
        first = lambda e, **m: next((l["mono_ns"] for l in L if l["event"] == e and l["mono_ns"] > t0["mono_ns"] and all(l.get(k) == v for k, v in m.items())), None)
        key = next(l["envoy"] for l in L if l["event"] == "envoy")
        at = dict(told=first("told"), gave_up=gone[key] - t0["wall_ns"] + t0["mono_ns"] if key in gone else None, given=first("starting", server="B"), open=first("woke", server="B"),
                  read=first("loaded", server="B"), ended=first("ended", server="B"), state=first("state"))
        mine = next(((t - t0["wall_ns"] + t0["mono_ns"], w) for t, w in sorted(waited, reverse=True) if at["given"] and t - t0["wall_ns"] + t0["mono_ns"] < at["given"]), None)
        if not at["gave_up"] and mine: at.update(gave_up=mine[0], noticed=mine[0] - mine[1])    # that line does not name the server: the last one before the start
        rows[re.search(r"steps-(.*)-\d+\.jsonl", p)[1]].append({k: v and (v - t0["mono_ns"]) / 1e6 for k, v in at.items()})
for n, r in rows.items():
    cell = lambda k: (lambda v: f"{statistics.median(v):,.0f} ({max(v):,.0f})" + (f" of {len(v)}" if len(v) != len(r) else "") if v else "")([x[k] for x in r if x.get(k) is not None])
    print(f"| {n} | {len(r)} | " + " | ".join(map(cell, STEPS)) + " |")
