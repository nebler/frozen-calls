#!/usr/bin/env python3
"""On a real engine: is an actor left alone once its calls have ended, or does something start it again for nothing?

usage: resting.py [SERVER [ACTORS]]     needs an engine on port 6420 (start-engine.sh) and build/bin/SERVER
One short order per actor, then silence until its wake-up job would have fired. An actor sleeps before that, and
takes the job along (FROZEN_SLEEP_REMOVES_JOB=1; without it every actor is started once more). Exits with
1 unless every actor was started once, and answers correctly when it is asked again.
"""
import re, sys, threading, time
import unvisited as u

WAKE = 45; u.WAIT = 200; u.env.update(FROZEN_WAKE_MS=str(WAKE * 1000), FROZEN_SLEEP_REMOVES_JOB="1"); actors = u.actors
log = "build/logs/resting.log"


def life(quiet, work):
    """One life of the server: some work, then silence. Returns how many actors it started."""
    with open(log, "wb") as f:
        p = u.start(f)
        try:
            time.sleep(3); out = work(); time.sleep(quiet); p.terminate(); p.wait(60)
        finally:
            if p.poll() is None: p.kill()
    return int(re.search(r"(\d+) actor starts", open(log).read())[1]), out


def orders():
    all_ = [threading.Thread(target=u.order, args=(a,)) for a in range(actors)]
    for t in all_: t.start()
    for t in all_: t.join()


if __name__ == "__main__":
    starts, _ = life(WAKE + 12, orders)
    _, totals = life(0, lambda: [u.call(a, "check")["output"] for a in range(actors)])
    sums = {k: sum(t[k] for t in totals) for k in ("started", "finished", "twice")}
    good = starts == actors and sums == {"started": actors, "finished": actors, "twice": 0}
    print(f"{'ok ' if good else 'BAD'} {actors} actors were started {starts} times. Then: {sums}")
    sys.exit(not good)
