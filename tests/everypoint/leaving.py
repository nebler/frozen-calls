#!/usr/bin/env python3
"""On a real engine: a server is told to stop while calls wait. How soon do they go on elsewhere, with nobody visiting?

usage: leaving.py [SERVER [ACTORS]]     needs an engine on port 6420 (start-engine.sh) and build/bin/SERVER
One order per actor, with a wait of 15 s. A second server starts, then the first gets SIGTERM. Exits with 1 unless the
first ends by itself with 0, the second has all calls within 10 s, and every order started and finished once.
"""
import re, sys, threading, time
import unvisited as u

u.WAIT = 15000; actors = u.actors


def number(log, what): return max([int(n) for n in re.findall(rf"(\d+) {what}", open(log).read())] or [0])


one, two = "build/logs/leaving-1.log", "build/logs/leaving-2.log"
with open(one, "wb") as f, open(two, "wb") as g:
    p = u.start(f); q = None; time.sleep(3)
    try:
        for a in range(actors): threading.Thread(target=u.order, args=(a,), daemon=True).start()
        time.sleep(1.5); q = u.start(g); time.sleep(4); t = time.time(); p.terminate()
        code = p.wait(60); gone = time.time() - t
        while time.time() < t + 60 and number(two, "continued") < actors: time.sleep(0.2)
        there = time.time() - t
        while time.time() < t + 60 and number(two, "done") < actors: time.sleep(0.2)
        totals = [u.call(a, "check")["output"] for a in range(actors)]
    finally:
        for s in (p, q):
            if s and s.poll() is None: s.kill()
sums = {k: sum(t[k] for t in totals) for k in ("started", "finished", "twice")}; handed = number(one, "calls handed on")
good = code == 0 and handed == actors and there < 10 and sums == {"started": actors, "finished": actors, "twice": 0}
print(f"{'ok ' if good else 'BAD'} the first server handed on {handed} of {actors} calls and ended with {code} after {gone:.1f} s; the second had them all after {there:.1f} s. Then: {sums}")
sys.exit(not good)
