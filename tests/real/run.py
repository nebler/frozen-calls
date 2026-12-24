#!/usr/bin/env python3
"""Scenarios on Rivet's real engine, side by side, each with its own pool. See lab/README.md.

usage: run.py [SCENARIO]...     all of them without a name; needs lab/build.sh first
"""
import asyncio, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + "/lab")
from lab import ROOT, Engine, Lab, Server


# ---- does a saved call continue when nobody visits?  (contract C9)
def wake(how=None, visit=None, watch=32):
    async def go(l):
        keys = [f"k{i}" for i in range(4)]
        more = {"LAB_WAKE": how} if how else {}
        a = await Server(l, "A", **more).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 2500)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError("no order reached its wait")
        a.fault("stop")
        await asyncio.gather(*jobs)
        await Server(l, "A2", **more).ready()
        if visit == "same": await asyncio.gather(*(l.visit(k) for k in keys))
        if visit == "other": await l.visit("other")
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=visit)
        await asyncio.gather(*(l.visit(k) for k in keys))
        await asyncio.sleep(1)
        await l.collect(keys)
    return go


# ---- is the old owner shut out?  (actor A2)
def owner(hold, move="wait", takeover=True, after=14):
    """A holds still just before (or after) a commit. B takes the actor over and finishes the call. Then A goes on."""
    async def go(l):
        stuck = hold.endswith("stuck")
        a = await Server(l, "A", LAB_HOLD=hold, LAB_PROBE="1").ready()
        job = asyncio.create_task(l.order("k", "o-1", 500, limit=60))
        f = await l.h.until("fault", 15, server="A")
        if not f: raise RuntimeError("A never reached the point")
        if takeover:
            await Server(l, "B").ready()
            if move == "reschedule":
                from lab import http
                l.h.write("reschedule", answer=await http(l.engine.port, "POST", f"/actors/{f['actor']}/reschedule?namespace=default", {}))
            await l.visit("k", 90)
            if not await l.h.until("ended", 10, server="B"): l.h.write("note", text="B did not finish the call")
            await asyncio.sleep(1)
        else: await asyncio.sleep(2)
        a.fault("go" if stuck else "heal")
        await asyncio.sleep(after)
        await job
        await l.collect(["k"])
    return go


# ---- how long until another server has the actor?
def takeover(what, late=0):
    async def go(l):
        keys = [f"k{i}" for i in range(4)]
        a = await Server(l, "A").ready()
        await asyncio.gather(*(l.visit(k) for k in keys))
        await Server(l, "B").ready()
        await asyncio.sleep(1)
        a.fault(what)
        await asyncio.sleep(late)
        await asyncio.gather(*(l.visit(k, 100, 2) for k in keys))
    return go


FAST = dict(node_lost_threshold=7000, actor_stop_threshold=7000)    # start-engine.sh uses 7000 too
SCENARIOS = {    # name: (engine settings, scenario)
    "wake-none": (FAST, wake()), "wake-visited": (FAST, wake(visit="same", watch=5)), "wake-neighbour": (FAST, wake(visit="other")),
    "wake-raw": (FAST, wake("raw:5000")), "wake-schedule": (FAST, wake("schedule:5000")), "wake-cron": (FAST, wake("cron:5000")),
    "wake-clobber": (FAST, wake("clobber:5000")),
    "owner-paused": (FAST, owner("before_commit:2:stop")), "owner-paused-short": (FAST, owner("before_commit:2:stop", takeover=False, after=5)),
    "owner-paused-after": (FAST, owner("after_commit:1:stop")),
    "owner-stuck": (FAST, owner("before_commit:2:stuck", "reschedule")), "owner-stuck-short": (FAST, owner("before_commit:2:stuck", takeover=False, after=5)),
    "takeover-stop": (FAST, takeover("stop")), "takeover-pause": (FAST, takeover("pause")), "takeover-late": (FAST, takeover("stop", 20)),
    "default-takeover-stop": ({}, takeover("stop")), "default-takeover-pause": ({}, takeover("pause")),
}


async def main():
    names = sys.argv[1:] or list(SCENARIOS)
    folder = f"{ROOT}/build/lab/runs/{time.strftime('%m%dT%H%M%S')}"
    engines = []
    for i, s in enumerate((FAST, {})):
        if any(SCENARIOS[n][0] == s for n in names):
            os.makedirs(f"{folder}/engine{i}")
            engines.append(Engine(f"{folder}/engine{i}", 27420 + 10 * i, **s))
    print("history in", folder, flush=True)
    async def one(n):
        l = Lab(folder, n, next(e for e in engines if e.pegboard == SCENARIOS[n][0]))
        try: await asyncio.wait_for(SCENARIOS[n][1](l), 170)
        except Exception as e:
            l.h.write("broken_run", why=f"{type(e).__name__}: {e}"); print(n, "did not run to its end:", type(e).__name__, e, flush=True)
        finally: l.close()
    try:
        await asyncio.gather(*(e.start() for e in engines))
        await asyncio.gather(*(one(n) for n in names))
    finally:
        for e in engines:
            if hasattr(e, "p"): e.stop()

if __name__ == "__main__": asyncio.run(main())
