#!/usr/bin/env python3
"""usage: show.py HISTORY.jsonl [all] : the history as a timeline, in seconds since its start. `all` includes every save."""
import json, sys
L = sorted((json.loads(l) for l in open(sys.argv[1])), key=lambda l: l["mono_ns"])
skip = {"registry", "engine", "run", "commit"} | (set() if "all" in sys.argv else {"accepting", "saving", "saved", "waiting", "armed", "sent"})
for l in L:
    if l["event"] in skip: continue
    x = {k: v for k, v in l.items() if k not in ("run", "writer", "seq", "mono_ns", "wall_ns", "event", "actor", "life", "row", "server", "group") and v not in ("", 0)}
    print(f"{(l['mono_ns'] - L[0]['mono_ns']) / 1e9:7.2f} {l.get('server', '-'):3} {l['event']:14} " + " ".join(f"{k}={v}" for k, v in x.items())[:230])
