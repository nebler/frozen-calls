#!/usr/bin/env python3
"""Scenarios on Rivet's real engine, side by side, each with its own pool. See lab/README.md.

usage: run.py [SCENARIO]...     all of them without a name; needs lab/build.sh first
       run.py --judge FOLDER    judges the histories of an earlier run again
"""
import asyncio, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + "/lab")
from lab import ROOT, Engine, Lab, Server, Wire, http
import check


# ---- does a saved call continue when nobody visits?  (contract C9)
def wake(how=None, visit=None, watch=32, gap=None):
    async def go(l):
        keys = [f"k{i}" for i in range(4)]
        more = {"LAB_WAKE": how} if how else {}
        a = await Server(l, "A", **more, **({"LAB_HOLD": gap} if gap else {})).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 2500)) for k in keys]
        if gap: await asyncio.to_thread(a.p.wait, 20)    # it kills itself at the fourth such moment, before it can do more
        else:
            for k in keys:
                if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError("no order reached its wait")
                if how and how[:3] != "raw" and not await l.h.until("arm_confirmed", 15, key=f'["{l.name}-{k}"]'): raise RuntimeError("the alarm was not confirmed")
            await asyncio.sleep(0.5)    # an alarm needs a moment more to reach the engine, see wake-schedule-now
            a.fault("stop")
        await asyncio.gather(*jobs)
        await Server(l, "A2", **more).ready()
        if visit == "same": await asyncio.gather(*(l.visit(k) for k in keys))
        if visit == "other": await l.visit("other")
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=visit)
        await asyncio.gather(*(l.visit(k) for k in keys))
        await asyncio.sleep(3.5 if gap else 1)    # after a gap the order's wait of 2.5 s starts again
        await l.collect(keys)
    return go


# ---- is the old owner shut out?  (actor A2)
def owner(hold, move="wait", takeover=True, after=14):
    """A holds still just before (or after) a commit. B takes the actor over and finishes the call. Then A goes on."""
    async def go(l):
        stuck = hold.endswith("stuck")
        a = await Server(l, "A", LAB_HOLD=hold, LAB_PROBE="1").ready()
        if move == "reschedule": await asyncio.gather(*(l.visit(f"load{i}") for i in range(8)))    # so that B looks emptier
        job = asyncio.create_task(l.order("k", "o-1", 500, limit=60))
        f = await l.h.until("fault", 15, server="A")
        if not f: raise RuntimeError("A never reached the point")
        if takeover:
            await Server(l, "B").ready()
            if move == "reschedule":
                await asyncio.sleep(3)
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


def split(how_long=None):
    """The network between A and the engine is cut while A waits. A goes on and commits into nothing. B takes over. Then it heals."""
    async def go(l):
        w = await Wire().start(l, l.engine.port)
        a = await Server(l, "A", port=w.port, LAB_PROBE="1").ready()
        job = asyncio.create_task(l.order("k", "o-1", 2000, limit=60))
        if not await l.h.until("waiting", 15, call="o-1"): raise RuntimeError("the order never waited")
        w.cut()
        if how_long: await asyncio.sleep(how_long)
        else:
            await Server(l, "B").ready()
            await l.visit("k", 90)
            await l.h.until("ended", 10, server="B")
        w.heal()
        await asyncio.sleep(12)
        await job
        await l.collect(["k"])
    return go


def awake(how=None):
    """Nothing fails. The alarm comes due while the actor is still busy waiting."""
    async def go(l):
        await Server(l, "A", **({"LAB_WAKE": how} if how else {})).ready()
        await l.order("k", "o-1", 30000, limit=50)
        await asyncio.sleep(3)
        l.h.write("watch_over", keys=["k"], visited=None)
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
ACK = dict(alarm_ack_timeout_ms=10000)
# name: (engine settings, scenario, what the judge must say)
SCENARIOS = {
    "wake-none": (FAST, wake(), "A1"), "wake-visited": (FAST, wake(visit="same", watch=5), "pass"),
    "wake-neighbour": (FAST, wake(visit="other"), "A1"), "wake-raw": (FAST, wake("raw:5000"), "pass"),
    "wake-clobber": (FAST, wake("clobber:5000"), "A1"), "wake-schedule": (FAST, wake("schedule:5000"), "pass"),
    "wake-cron": (FAST, wake("cron:5000"), "pass"), "wake-gap": (FAST, wake("schedule:5000", gap="after_commit:4:kill"), "A1"),
    "wake-gap-cronfirst": (FAST, wake("cronfirst:5000", gap="after_commit:4:kill"), "pass"),
    "default-wake-schedule": ({}, wake("schedule:5000", watch=75), "pass"), "awake-raw": (ACK, awake("raw:3000"), "A1"),
    "awake-none": (ACK, awake(), "pass"), "awake-cron": (ACK, awake("cron:5000"), "pass"),
    **{f"wake-schedule-now{i}": (FAST, wake("schedule:5000", gap="armed:4:kill"), "any") for i in range(3)},    # a race: either may happen
    "owner-paused": (FAST, owner("before_commit:2:stop"), "pass"), "owner-paused-short": (FAST, owner("before_commit:2:stop", takeover=False, after=5), "pass"),
    "owner-paused-after": (FAST, owner("after_commit:1:stop"), "pass"),
    "owner-stuck": (FAST, owner("before_commit:2:stuck", "reschedule"), "pass"), "owner-stuck-short": (FAST, owner("before_commit:2:stuck", takeover=False, after=5), "pass"),
    "owner-split": (FAST, split(), "pass"), "owner-short-split": (FAST, split(4), "pass"),
    "takeover-stop": (FAST, takeover("stop"), "pass"), "takeover-pause": (FAST, takeover("pause"), "pass"), "takeover-late": (FAST, takeover("stop", 20), "pass"),
    "default-takeover-stop": ({}, takeover("stop"), "pass"), "default-takeover-pause": ({}, takeover("pause"), "pass"),
}


def report(folder, names):
    fine = True
    for n in names:
        said, why = check.verdict(f"{folder}/{n}.jsonl")
        want = SCENARIOS[n][2]
        ok = said == want or want == "any" and all(w.startswith("A1") for w in why) or (said == "broken" and all(w.startswith(want) for w in why))
        fine &= ok
        t = check.times(f"{folder}/{n}.jsonl")
        print(f"{'ok ' if ok else 'BAD'} {n:24} {said:15} expected {want:5}" + (f" fault to start elsewhere {t[0]:.1f} to {t[-1]:.1f} s" if t else ""))
        if not ok: print("      " + "\n      ".join(why[:6]))
    sys.exit(0 if fine else 1)


async def main():
    names = sys.argv[1:] or list(SCENARIOS)
    folder = f"{ROOT}/build/lab/runs/{time.strftime('%m%dT%H%M%S')}"
    engines = []
    for i, s in enumerate((FAST, {}, ACK)):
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
    report(folder, names)

if __name__ == "__main__":
    if sys.argv[1:2] == ["--judge"]: report(sys.argv[2], [n for n in SCENARIOS if os.path.exists(f"{sys.argv[2]}/{n}.jsonl")])
    asyncio.run(main())
