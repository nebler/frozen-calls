#!/usr/bin/env python3
"""Scenarios on Rivet's real engine, side by side, each with its own pool. See lab/README.md.

usage: run.py [SCENARIO]...     all of them without a name; * and ? stand for anything; !NAME leaves out; needs lab/build.sh first
       run.py --judge FOLDER    judges the histories of an earlier run again
"""
import re, asyncio, collections, fnmatch, hashlib, json, os, random, signal, subprocess, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + "/lab")
from lab import ROOT, Engine, Kept, Lab, Server, Wire, http, now
import judge, lab, planned
import notice, keeper    # tools/keeper


def waking(how):
    """The settings of a server. None: as it ships, with its own repeating job every 60 s. `own:ms`: the same, more often. `own-early`
    and `own-late`: with a mistake planted in it. `off`: without it. Anything else: without it, and the lab's way of waking (lab/shim.c)."""
    if not how: return {}
    way, _, ms = how.partition(":")
    if way == "own-stored": return {"FROZEN_WAKE_MS": ms} | safe("server")
    if way.startswith("own"): return {"FROZEN_WAKE_MS": ms} | ({"LAB_OWN_WAKE": way[4:]} if way[4:] else {})
    return {"LAB_OWN_WAKE": "off"} | ({"LAB_WAKE": how} if way != "off" else {})


def safe(how): return {"FROZEN_ALARM_STORED": "1"} if how == "server" else {"LAB_SAFE": how} if how else {}    # who waits until the engine has the alarm


def job_ms(how): return int(how.partition(":")[2]) if how else 60000


# ---- does a saved call continue when nobody visits?  (contract C9)
def wake(how=None, visit=None, watch=32, gap=None, n=4):
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, expect=["a call continued by another life" if gap == "after_commit:1:kill" else "a stop during a call"], guard_gone=how and how.startswith("own:"))
        more = waking(how)
        a = await Server(l, "A", **more, **({"LAB_HOLD": gap} if gap else {})).ready()
        async def caller(i, k):
            await asyncio.sleep((0.12 if gap.startswith("armed") else 0.03) * i if gap else 0)    # so that the moment finds the calls at different places
            await l.order(k, f"o-{k}", 2500)
        jobs = [asyncio.create_task(caller(*x)) for x in enumerate(keys)]
        if gap: await asyncio.to_thread(a.p.wait, 20)    # it kills itself at the chosen moment, before it can do more
        else:
            for k in keys:
                if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError("no order reached its wait")
                if how and how[:3] not in ("raw", "off") and not await l.h.until("arm_confirmed", 15, key=f'["{l.name}-{k}"]'): raise RuntimeError("the alarm was not confirmed")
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
        await l.collect(keys, job_ms(how) if how and how.startswith("own:") else 0)
    return go


# ---- is the old owner shut out?  (actor A2)
def owner(hold, move="wait", takeover=True, after=14, hung=2):
    """A holds still just before (or after) a commit. B takes the actor over and finishes the call. Then A goes on.
    Without B the actor returns to A: with `hung` longer than Rivet waits, as a new life in the same process as the old one."""
    async def go(l):
        stuck = hold.endswith("stuck")
        l.plan(end_s=after - 1, expect=["pause"] + (["a call continued by another life"] if takeover or hung > 2 else []), **({"old_reads": True} if takeover else {}))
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
        else: await asyncio.sleep(hung)
        a.fault("go" if stuck else "heal")
        if hung > 2: await l.visit("k", 90)
        await asyncio.sleep(after)
        await job
        await l.collect(["k"])
    return go


def split(how_long=None):
    """The network between A and the engine is cut while A waits. A goes on and commits into nothing. B takes over. Then it heals."""
    async def go(l):
        l.plan(end_s=10, expect=["split"] + ([] if how_long else ["a call continued by another life"]))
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


def reply_first(hold="before_end:1:stuck"):
    """A is stopped at the end of a call, before that end is stored, or when it is stored and before the caller has its answer.
    The first server of this repository had answered by then: A5, an answer that was not yet true."""
    async def go(l):
        l.plan(end_s=20, strict=["A5"], expect=["a stop during a call"] if hold.startswith("before_end") else [])
        a = await Server(l, "A", LAB_HOLD=hold, **waking("own:5000")).ready()
        job = asyncio.create_task(l.order("k", "o-1", 500, limit=10))
        if not await l.h.until("fault", 15, server="A"): raise RuntimeError("A never reached the end of the call")
        l.h.write("note", text="the caller had its answer before the end was stored" if await l.h.until("heard", 3) else "no answer yet")
        a.fault("stop")
        await Server(l, "A2", **waking("own:5000")).ready()
        await job
        await asyncio.sleep(25)
        l.h.write("watch_over", keys=["k"], visited=None)
        await l.collect(["k"])
    return go


def stale_remove(how, b_wakes="own:5000"):
    """A has no saved call left and stands still just before it removes its job. B takes the actor over, saves a call of its own and
    has set the job again. Then A goes on and removes. Does B's job survive? The proof: B is killed, and its call must go on in C
    without a visit. With `own-early` B removes its own job by mistake, and the call must be stranded (the control)."""
    async def go(l):
        l.plan(end_s=30, expect=["pause", "a stop during a call"] + (["a call continued by another life"] if b_wakes == "own:5000" else []))
        a = await Server(l, "A", **waking("own:5000"), LAB_HOLD=f"before_remove:1:{how}").ready()
        if how == "stuck": await asyncio.gather(*(l.visit(f"load{i}") for i in range(8)))
        await l.order("k", "o-1", 300)
        f = await l.h.until("fault", 15, server="A")
        if not f: raise RuntimeError("A never came to the removal")
        b = await Server(l, "B", **waking(b_wakes)).ready()
        if how == "stuck":
            await asyncio.sleep(3)
            l.h.write("reschedule", answer=await http(l.engine.port, "POST", f"/actors/{f['actor']}/reschedule?namespace=default", {}))
        await l.visit("k", 90)
        late = asyncio.create_task(l.order("k", "o-2", 25000, limit=60))
        if not await l.h.until("waiting", 20, call="o-2", server="B"): raise RuntimeError("B never saved its call")
        if b_wakes != "own:5000":
            await l.order("k", "o-3", 300)
            await l.h.until("job_removed", 10, server="B")
        a.fault("go" if how == "stuck" else "heal")
        if not await l.h.until("job_removed", 20, server="A"): raise RuntimeError("A's removal was never answered")
        await asyncio.sleep(3)
        l.h.write("jobs", rows=await l.sql("k", "SELECT event_id, interval_ms FROM _rivet_schedule_events"))
        a.fault("stop")
        b.fault("stop")
        await Server(l, "C", **waking("own:5000")).ready()
        await asyncio.sleep(35)
        l.h.write("watch_over", keys=["k"], visited=None)
        await late
        await l.collect(["k"])
    return go


def false_failure(seconds):
    """A is paused just before the last commit, loses its actor, and comes back. It cannot know how the call ends, and the call goes
    on in another life. The first server of this repository said "failed" here: A5, and A7 if that got through to the caller."""
    async def go(l):
        l.plan(end_s=20, strict=["A5"], expect=["pause"])
        a = await Server(l, "A", LAB_HOLD="before_commit:2:stop").ready()
        job = asyncio.create_task(l.order("k", "o-1", 500, limit=60))
        if not await l.h.until("fault", 15, server="A"): raise RuntimeError("A never reached the point")
        await Server(l, "B").ready()
        await asyncio.sleep(seconds)
        a.fault("heal")
        await job
        await l.visit("k", 90)
        await asyncio.sleep(21)
        await l.collect(["k"])
    return go


def refused(move=True):
    """The engine's own answer to an old owner. A's last commit is held back on the wire, so that nothing in A can stop it.
    B takes the actor over and finishes the call; then the engine gets A's commit. Without the move it must be accepted."""
    async def go(l):
        l.plan(end_s=0, expect=["a call continued by another life"] if move else [], **({"old_reads": True} if move else {}))
        w = await Wire().start(l, l.engine.port, catch=b"#o-1#|1")    # the journal's copy of the last write, inside the database page
        await Server(l, "A", port=w.port, LAB_PROBE="1").ready()
        if move: await asyncio.gather(*(l.visit(f"load{i}") for i in range(8)))
        job = asyncio.create_task(l.order("k", "o-1", 500, limit=60))
        if not await l.h.until("caught", 15): raise RuntimeError("the commit was not seen on the wire")
        if move:
            actor = next(x["actor"] for x in l.h.lines() if x["event"] == "accepting")
            await Server(l, "B").ready()
            await asyncio.sleep(3)
            l.h.write("reschedule", answer=await http(l.engine.port, "POST", f"/actors/{actor}/reschedule?namespace=default", {}))
            await l.visit("k", 90)
            if not await l.h.until("ended", 20, server="B"): raise RuntimeError("B did not finish the call")
        else: await asyncio.sleep(1)
        w.let_go()
        await asyncio.sleep(5)
        await job
        await l.collect(["k"])
    return go


# ---- a server is told to leave (rules A15 to A17)
def leave(then=None, n=10, after=25, **how):
    """SIGTERM while calls wait, run and arrive. `then`: a second fault half a second later. No visits: what continues, continues by itself."""
    async def go(l):
        dice, keys = random.Random(5), [f"k{i}" for i in range(n)]
        l.plan(end_s=after - 2, limit_s=8, expect=["a planned move", "A15", "A16"] if how else [])
        a = await Server(l, "A", **how).ready()
        async def caller(k):
            for i in range(4):    # waits of 0.2 to 1.2 s, and one of 12 s, so that at any moment some calls run and some wait
                await l.order(k, f"o-{k}-{i}", 12000 if i == 2 and k in keys[:3] else int(dice.uniform(200, 1200)), limit=25)
        jobs = [asyncio.create_task(caller(k)) for k in keys]
        for k in keys: await l.h.until("ended", 15, key=f'["{l.name}-{k}"]')
        await Server(l, "B").ready()
        await asyncio.sleep(1)
        a.fault("drain")
        if then: await asyncio.sleep(0.5); a.fault(then)
        out = asyncio.create_task(a.gone(after))
        await asyncio.gather(*jobs)
        await asyncio.sleep(after)
        l.h.write("watch_over", keys=keys, visited=None)
        if then == "pause": a.fault("heal")
        await out
        await l.collect(keys)
    return go


# ---- anything at any moment
def anything(seed, n=8, watch=45):
    """Three faults of three kinds at moments drawn from the seed, on servers whose job comes every 5 s, while orders arrive. Nobody visits."""
    async def go(l):
        dice, keys = random.Random(seed), [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 10, seed=seed, guard_gone=True)
        w = await Wire().start(l, l.engine.port)
        servers = [await Server(l, "A", port=w.port, **waking("own:5000")).ready()]
        async def caller(k):
            for i in range(3):
                await asyncio.sleep(dice.uniform(0, 1.5))
                await l.order(k, f"o-{k}-{i}", int(dice.uniform(150, 3000)), limit=12)
        jobs = [asyncio.create_task(caller(k)) for k in keys]
        kinds = dice.sample(["stop", "pause", "split"], 3)
        for i, kind in enumerate(kinds):
            await asyncio.sleep(dice.uniform(0.2, 2.5))
            s = servers[-1]
            if kind != "stop": servers.append(await Server(l, f"S{i}", **waking("own:5000")).ready())    # somebody else is there
            if kind == "split": w.cut()
            else: s.fault(kind)
            if kind == "stop": servers.append(await Server(l, f"S{i}", **waking("own:5000")).ready())
            else:
                await asyncio.sleep(dice.choice([1, 4, 9, 14]) + dice.uniform(0, 1))    # shorter and longer than the engine's 7 s
                w.heal() if kind == "split" else s.fault("heal")
        await asyncio.gather(*jobs)
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await l.collect(keys, 5000)
    return go


def second_stop(n, how):
    """A dies while calls wait. B takes the actors over by itself and is stopped the moment the n-th `woke` is stored, before it has
    read a saved call. C comes. Nobody visits."""
    async def go(l):
        keys = [f"k{i}" for i in range(4)]
        l.plan(end_s=55, expect=["a call continued by another life"], guard_gone=True)
        a = await Server(l, "A", **waking("own:5000")).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 2500)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError("no order reached its wait")
        a.fault("stop")
        b = await Server(l, "B", LAB_HOLD=f"woke:{n}:{how}", **waking("own:5000")).ready()
        if not await l.h.until("fault", 45, server="B", point="woke"): raise RuntimeError("B never took an actor over")
        await Server(l, "C", **waking("own:5000")).ready()
        if how == "stop": await asyncio.sleep(35); b.fault("heal")    # B comes back when C has long finished
        await asyncio.sleep(57 if how == "kill" else 25)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys, 5000)
    return go


# ---- clocks that are wrong
def clocks(first_ms, wait_ms, visit, watch):
    """The clock of the first server is wrong by `first_ms`, the engine's and the second server's are right. How long does a wait of
    `wait_ms` take, and when does the job bring the actor back? This measures; the judge only looks at the rest."""
    async def go(l):
        l.plan(end_s=watch - 2, expect=["a stop during a call"])
        w = await Wire().start(l, l.engine.port)
        a = await Server(l, "A", port=w.port, LAB_CLOCK=str(first_ms), **waking("own:5000")).ready()
        job = asyncio.create_task(l.order("k", "o-1", wait_ms, limit=20))
        if not await l.h.until("waiting", 15, call="o-1"): raise RuntimeError("the order never waited")
        before = w.passed; await asyncio.sleep(4)
        l.h.write("traffic", bytes=w.passed - before, seconds=4)
        a.fault("stop")
        await Server(l, "A2", **waking("own:5000")).ready()
        if visit: await l.visit("k", 90)
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=["k"], visited=None)
        await job
        await l.collect(["k"])
    return go


def engine_time():
    """Which time of the engine reaches a server? On the wire, and in the answer to an ordinary request."""
    async def go(l):
        l.plan(end_s=0)
        w = await Wire().start(l, l.engine.port, hear=True)
        await Server(l, "A", port=w.port).ready()
        await l.order("k", "o-1", 8000)
        for path in ("/health", "/metadata"):
            r, out = await asyncio.open_connection("127.0.0.1", l.engine.port)
            out.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\nAuthorization: Bearer {lab.TOKEN}\r\n\r\n".encode())
            l.h.write("http_head", path=path, text=(await r.read()).decode(errors="replace")[:700]); out.close()
        code, b = await http(l.engine.port, "GET", "/actors?namespace=default&name=waiter&limit=1")
        l.h.write("actors_answer", value=b)
        await l.collect(["k"])
    return go


def awake(how=None):
    """Nothing fails. The alarm comes due while the actor is still busy waiting."""
    async def go(l):
        await Server(l, "A", **waking(how)).ready()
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
        l.plan(end_s=5, expect=["a call continued by another life"])
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 2500)) for k in keys]
        for k in keys: await l.h.until("waiting", 15, call=f"o-{k}")
        await Server(l, "B").ready()
        a.fault(what)
        await asyncio.sleep(late)
        await asyncio.gather(*(l.visit(k, 100, 2) for k in keys))
        await asyncio.gather(*jobs)
        await asyncio.sleep(5)
        await l.collect(keys)
    return go


# ---- where do the seconds go after a kill?  (lab/steps.py makes the table)
def steps(i, tell=False, other=True):
    """One actor with a saved call, and a caller that asks for stored state all the time. Its server is killed. `other`: a second server is
    connected already; without it a new one is started at once. `tell`: the engine is told that the process has ended (tools/keeper/notice.py)."""
    async def go(l):
        l.plan(end_s=0, expect=["a call continued by another life"])
        a = await Server(l, "A").ready()
        name = (await a.envoy())["nodes"][0]["key"]
        l.h.write("envoy", envoy=name)
        while not await ask(l): await asyncio.sleep(0.1)    # so that the actor is on A
        if other: await Server(l, "B").ready()
        await asyncio.sleep(1 + 0.4 * i)    # not all at the same moment
        job = asyncio.create_task(l.order("k", "o-1", 250))    # over by the time another server has it
        if not await l.h.until("waiting", 15, call="o-1"): raise RuntimeError("the order never waited")
        a.fault("stop")
        if tell:
            await notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN)
            l.h.write("told")
        if not other: Server(l, "B")
        while not await ask(l): await asyncio.sleep(0.02)
        await job
        if not await l.h.until("ended", 20, server="B"): raise RuntimeError("the call did not continue")
        await l.collect(["k"])
    return go


def told_wrongly(hold):
    """The notice is wrong: A lives, and has not even noticed anything. It waits in a call, or is held at a point. Its connection is gone, and it
    connects again by itself. Whoever asks first after that decides: B takes the actor over, or A has it still. Is the call done once?"""
    async def go(l):
        l.plan(end_s=10, expect=[])
        a = await Server(l, "A", LAB_PROBE="1", **({"LAB_HOLD": hold} if hold else {})).ready()
        name = (await a.envoy())["nodes"][0]["key"]
        while not await ask(l): await asyncio.sleep(0.1)
        await Server(l, "B").ready()
        job = asyncio.create_task(l.order("k", "o-1", 3000, limit=60))
        if not await (l.h.until("fault", 15, server="A") if hold else l.h.until("waiting", 15, call="o-1")): raise RuntimeError("A never came there")
        await notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN)
        l.h.write("told", wrongly=True)
        await l.visit("k", 60)
        if hold: a.fault("go")
        await job
        early = hold and hold.startswith("before_commit:1")    # nothing is saved, so the call was never accepted
        if early: await l.order("k", "o-2", 500, limit=30)    # the caller heard "unknown" and asks for something else
        if not await l.h.until("ended", 40): raise RuntimeError("nobody finished the call")
        await asyncio.sleep(12)
        l.h.write("facts", ended_on=[x["server"] for x in l.h.lines() if x["event"] == "ended"], taken_over=any(x["event"] == "starting" and x["server"] == "B" for x in l.h.lines()))
        await l.collect(["k"])
    return go


async def ask(l):
    try: code, b = await l.action("k", "lab_sql", "SQL:SELECT count(*) FROM started;;", 60)
    except (asyncio.TimeoutError, OSError) as e: code, b = 0, type(e).__name__
    ok = isinstance(b, dict) and "output" in b
    l.h.write("state" if ok else "no_state", http=code, value=b)
    return ok


# ---- the parent of a server that tells the engine when it has died (tools/keeper)
def kept(i, others=0, told=True, both=False, image=None, **settings):
    """The server of a keeper is killed while a call waits. How long until a caller has stored state again? `others`: so many more servers with
    keepers of their own in the pool. `both`: the keeper is killed together with its server, so nobody tells anything, and a new keeper is
    started at once. `told`: the call must be back within 5 s; otherwise the engine must have waited its own time."""
    async def go(l):
        l.plan(end_s=0, expect=["a call continued by another life"], reads="FROZEN_FRAMES" in settings)
        a = Kept(l, "A", image=image, **settings)
        first = await a.up()
        while not await ask(l): await asyncio.sleep(0.1)    # so that the actor is on A
        more = [Kept(l, f"B{'abcdef'[j]}", image=image, **settings) for j in range(others)]
        for b in more: await b.up()
        await asyncio.sleep(1 + 0.37 * (i % 10))    # not all at the same moment
        job = asyncio.create_task(l.order("k", "o-1", 2000, limit=90))
        if not await l.h.until("waiting", 15, call="o-1"): raise RuntimeError("the order never waited")
        at = now()
        a.kill(first, keeper=both)
        if both: a.orphans(); a = Kept(l, "C", image=image, **settings); await a.up()
        while not await ask(l): await asyncio.sleep(0.02)
        state = now()
        await job
        await l.h.until("ended", 20)
        ended = [x for x in l.h.lines() if x["event"] == "ended" and x["server"] != first]
        if not ended: raise RuntimeError("the call did not continue")
        said = l.servers[0].said()
        l.h.write("kept", state_ms=round((state - at) / 1e6), ended_ms=round((ended[0]["mono_ns"] - at) / 1e6), said=said)
        if both and any("told" in x for x in said): raise RuntimeError("a dead keeper has spoken")
        if told != (state - at < 5e9): raise RuntimeError(f"state after {(state - at) / 1e9:.1f} s; the keeper said {said}")
        await l.collect(["k"])
    return go


def keeper_dies(i):
    """The keeper alone is killed, its server lives. A call that waits there must go on as if nothing had happened. A new keeper starts a server of
    its own beside the first one; when that dies, the new keeper must tell its name and not that of the first server, which nobody watches
    any more. Then the first server is killed: nothing is told, and the engine waits its own time."""
    async def go(l):
        l.plan(end_s=0, expect=["a call continued by another life"])
        a = Kept(l, "A")
        first = await a.up()
        while not await ask(l): await asyncio.sleep(0.1)
        job = asyncio.create_task(l.order("k", "o-1", 3000, limit=30))
        if not await l.h.until("waiting", 15, call="o-1"): raise RuntimeError("the order never waited")
        await asyncio.sleep(0.1 * i)
        a.p.kill(); a.p.wait(); l.h.write("keeper_killed")
        await job
        starts = [x["server"] for x in l.h.lines() if x["event"] == "starting" and x["key"].endswith('-k"]')]
        if not await l.h.until("ended", 5, server=first) or starts != [first]: raise RuntimeError(f"the death of the keeper was felt: {starts}")
        nodes = lambda: http(l.engine.port, "GET", f"/pools/{l.name}/nodes?namespace=default")
        old = {x["key"] for x in (await nodes())[1]["nodes"]}
        c = Kept(l, "C"); mine = await c.up(); await asyncio.sleep(1.5)
        c.kill(mine); await c.up(2); await asyncio.sleep(2)
        still, said = {x["key"] for x in (await nodes())[1]["nodes"]}, c.said()
        told = [x.split()[4] for x in said if x.startswith("told the engine that ")]
        l.h.write("facts", told=len(told), the_first_server_was_told=bool(old & set(told)), it_is_still_there=old <= still, said=said)
        if len(told) != 1 or old & set(told) or not old <= still: raise RuntimeError(f"the new keeper told {told}, the first server is {old}")
        job = asyncio.create_task(l.order("k", "o-2", 2000, limit=90))
        if not await l.h.until("waiting", 15, call="o-2", server=first): raise RuntimeError("the second order is not on the first server")
        at = now()
        a.kill(first)
        while not await ask(l): await asyncio.sleep(0.05)
        l.h.write("facts", state_ms=round((now() - at) / 1e6))
        if now() - at < 30e9: raise RuntimeError("somebody told the engine")
        await job
        await ends(l, 2, 20)
        await asyncio.sleep(1)
        await l.collect(["k"])
    return go


def kept_leaves():
    """The keeper is asked to end while calls run and wait. It passes that on, the server leaves in good order, and nothing is told."""
    async def go(l):
        l.plan(end_s=20, limit_s=8, expect=["a planned move"])
        a = Kept(l, "A"); await a.up()
        keys = [f"k{i}" for i in range(4)]
        await asyncio.gather(*(l.visit(k) for k in keys))
        b = Kept(l, "B"); await b.up()
        await asyncio.sleep(1)
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 6000, limit=60)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError("an order never waited")
        l.h.write("fault", fault="drain", server=await a.up())
        a.p.send_signal(signal.SIGTERM)
        code = await asyncio.to_thread(a.p.wait, 60)
        await asyncio.sleep(12)
        await asyncio.gather(*(l.visit(k) for k in keys)); await asyncio.gather(*jobs)
        await asyncio.sleep(8)
        l.h.write("kept", code=code, said=a.said())
        if code or not any("nothing to tell" in x for x in a.said()) or any(x.startswith("told") for x in a.said()): raise RuntimeError(f"the keeper ended with {code} and said {a.said()}")
        await l.collect(keys)
    return go


def told_often(n=3):
    """Several notices for one dead server at the same time."""
    async def go(l):
        l.plan(end_s=0, expect=["a call continued by another life"])
        a = await Server(l, "A").ready()
        name = (await a.envoy())["nodes"][0]["key"]
        while not await ask(l): await asyncio.sleep(0.1)
        await Server(l, "B").ready()
        job = asyncio.create_task(l.order("k", "o-1", 250, limit=60))
        if not await l.h.until("waiting", 15, call="o-1"): raise RuntimeError("the order never waited")
        at = now()
        a.fault("stop")
        got = await asyncio.gather(*(notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN) for _ in range(n)), return_exceptions=True)
        while not await ask(l): await asyncio.sleep(0.02)
        l.h.write("facts", state_ms=round((now() - at) / 1e6), notices=[type(x).__name__ if x else "taken" for x in got])
        await job
        if not await l.h.until("ended", 20, server="B"): raise RuntimeError("the call did not continue")
        await notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN)    # once more, long after
        await asyncio.sleep(2)
        await l.collect(["k"])
    return go


def told_quiet(other, n=6):
    """The notice is wrong and nobody asks for the actors of the living server. `other`: a second server is there. Do its waiting calls still end?
    And does the living server get new actors afterwards?"""
    async def go(l):
        l.plan(end_s=2, expect=[])
        a = await Server(l, "A", FROZEN_WAKE_MS="5000").ready()
        name = (await a.envoy())["nodes"][0]["key"]
        keys = [f"k{i}" for i in range(n)]
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 3000 + 1500 * i, limit=8)) for i, k in enumerate(keys)]
        for k in keys:
            if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError("an order never waited")
        if other: await Server(l, "B", FROZEN_WAKE_MS="5000").ready()
        await notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN)
        l.h.write("told", wrongly=True)
        await asyncio.sleep(45)
        l.h.write("watch_over", keys=keys, visited=None)
        ended = collections.Counter(x["server"] for x in l.h.lines() if x["event"] == "ended")
        await asyncio.gather(*jobs)
        new = [f"n{i}" for i in range(8)]
        await asyncio.gather(*(l.visit(k, 30) for k in new))
        l.h.write("facts", ended_on=ended, new_actors_on=collections.Counter(x["server"] for x in l.h.lines() if x["event"] == "starting" and "-n" in x["key"]),
                  names=[x["key"] == name for x in (await a.envoy())["nodes"]], living=a.p.poll() is None)
        await asyncio.gather(*(l.visit(k) for k in keys)); await asyncio.sleep(3)
        await l.collect(keys)
    return go


async def ends(l, n, limit):
    """Waits until n ends of calls are stored. A line `ended` does not say whose end it is."""
    until = time.time() + limit
    while sum(x["event"] == "ended" for x in l.h.lines()) < n:
        if time.time() > until: return False
        await asyncio.sleep(0.05)
    return True


def back(how):
    """A lives and was said to be dead; B has its actor. Then B dies or leaves, and the engine gives the actor to A again, which still has the
    old one in memory. "waiting": an order waits on A all the time, and its row has moved to B and back. "stuck": A stands just before a commit of
    an order that B has finished, and goes on when the actor is A's again. "leaves": as "waiting", but B leaves in good order."""
    async def go(l):
        l.plan(end_s=0, expect=["a call continued by another life"])
        a = await Server(l, "A", FROZEN_WAKE_MS="60000", **({"LAB_HOLD": "before_commit:2:stuck"} if how == "stuck" else {})).ready()
        name = (await a.envoy())["nodes"][0]["key"]
        while not await ask(l): await asyncio.sleep(0.1)
        b = await Server(l, "B", FROZEN_WAKE_MS="60000").ready()
        name_b = next(x["key"] for x in (await b.envoy())["nodes"] if x["key"] != name)
        one = asyncio.create_task(l.order("k", "o-1", 25000 if how != "stuck" else 500, limit=50))
        if not await l.h.until("fault" if how == "stuck" else "waiting", 15, server="A"): raise RuntimeError("A never came there")
        await asyncio.sleep(0.2)
        await notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN); l.h.write("told", wrongly=True)
        await l.visit("k", 60)
        on = lambda: [x["server"] for x in l.h.lines() if x["event"] == "starting" and x["key"].endswith('-k"]')]
        if on() != ["A", "B"]: raise RuntimeError(f"B did not take over: {on()}")
        if how == "stuck" and not await l.h.until("ended", 20, server="B"): raise RuntimeError("B did not finish the order")
        await l.order("k", "o-2", 500, limit=30)
        in_memory = not any(x["event"] in ("actor_ended", "actor_aborted") and x["server"] == "A" for x in l.h.lines())
        if how == "leaves": b.fault("drain"); await b.gone(40)
        else: b.fault("stop"); await notice.gone(l.engine.port, name_b, a.pool, token=lab.TOKEN); l.h.write("told", wrongly=False)
        three = asyncio.create_task(l.order("k", "o-3", 500, limit=60))
        if how == "stuck":
            await asyncio.sleep(1.5)
            a.fault("go")
        await three
        await one
        if not await ends(l, 3, 40): await l.order("k", "o-4", 500, limit=60)    # o-3 met the change of servers and was never accepted
        await asyncio.sleep(4)
        x = l.h.lines()
        l.h.write("facts", starts=on(), still_in_memory=in_memory, ended_on=[e["server"] for e in x if e["event"] == "ended"], refused_on_A=sum(e["event"] == "refused" and e["server"] == "A" for e in x),
                  loaded_again=[e.get("rows", 0) for e in x if e["event"].startswith("loaded") and e["server"] == "A" and e["key"].endswith('-k"]')], heard=[str(e["value"])[:60] for e in x if e["event"] == "heard"])
        if on() != ["A", "B", "A"]: raise RuntimeError(f"the actor did not come back to A: {on()}")
        await l.collect(["k"])
    return go


def late_clear():
    """A removes the job of its actor, and the message "no alarm any more" stays on the way. A is said to be dead, B has the actor and a call that waits, and its own alarm. Then A connects
    again and Rivet sends the old message once more. B is killed at once, before its next beat. Nobody asks. Does the engine still have B's alarm?"""
    async def go(l):
        l.plan(end_s=62, expect=["a call continued by another life"], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        a = await Server(l, "A", port=w.port, FROZEN_WAKE_MS="5000").ready()
        name = (await a.envoy())["nodes"][0]["key"]
        w.hold_clear = True
        one = asyncio.create_task(l.order("k", "o-1", 500))
        x = await l.h.until("starting", 15, server="A")
        w.clears.append(x["actor"].encode())
        await one
        if not await l.h.until("stalled", 15): raise RuntimeError("no such message was seen")
        b = await Server(l, "B", FROZEN_WAKE_MS="25000").ready()
        w.open.clear()    # A cannot come back yet
        await notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN); l.h.write("told", wrongly=True)
        w.snap(); w.stalled = None; w.hold_clear = False
        two = asyncio.create_task(l.order("k", "o-2", 40000, limit=20))
        if not await l.h.until("waiting", 20, server="B", call="o-2"): raise RuntimeError("the order does not wait on B")
        await asyncio.sleep(1)
        w.open.set()
        if not await l.h.until("clear_passes", 15): raise RuntimeError("A did not say it again")
        await asyncio.sleep(0.5)
        b.fault("stop"); at = now()
        await asyncio.sleep(65)
        l.h.write("watch_over", keys=["k"], visited=None)
        x = [e for e in l.h.lines() if e["mono_ns"] > at and e["event"] == "starting"]
        l.h.write("facts", started_by_itself=[(e["server"], round((e["mono_ns"] - at) / 1e9, 1)) for e in x])
        await two
        await l.collect(["k"])
    return go


def replayed():
    """A notice comes again when its name is in use. Rivet gives every process a new random name, so the only way to that is a server that was
    alive when it was said to be dead: it has connected again under its name and has new actors, and then the old notice arrives once more."""
    async def go(l):
        l.plan(end_s=5, expect=["a call continued by another life"])
        a = await Server(l, "A").ready()
        name = (await a.envoy())["nodes"][0]["key"]
        while not await ask(l): await asyncio.sleep(0.1)
        job = asyncio.create_task(l.order("k", "o-k", 3000, limit=90))
        if not await l.h.until("waiting", 15, call="o-k"): raise RuntimeError("the order never waited")
        tell = lambda: notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN)
        await tell(); l.h.write("told", wrongly=True)
        for _ in range(40):
            nodes = (await a.envoy())["nodes"]
            if [x for x in nodes if x["key"] == name and x["connected"]]: break
            await asyncio.sleep(0.5)
        l.h.write("back_in_use", nodes=nodes)
        keys = [f"n{i}" for i in range(4)]
        await asyncio.gather(*(l.visit(k, 60) for k in keys))
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 3000, limit=90)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 30, call=f"o-{k}"): raise RuntimeError("a later order never waited")
        await Server(l, "B").ready()
        await tell(); l.h.write("told", wrongly=True, again=True)
        await asyncio.gather(*(l.visit(k, 60) for k in ["k"] + keys))
        await asyncio.gather(job, *jobs)
        await asyncio.sleep(15)
        l.h.write("facts", in_use_again=bool(nodes), new_actors_on=sorted({x["server"] for x in l.h.lines() if x["event"] == "starting" and '-n' in x["key"]}))
        await l.collect(["k"] + keys)
    return go


# ---- promises that only the stand-in had shown: P8, P14, P11, P6 of docs/contract.md. Servers and program: lab/promises.sh
PROMISES_ = f"{ROOT}/build/lab/servers/promises"
class Asker:
    """Callers of the test program `probe`, whose writes are lines of the table `log`."""
    def __init__(self, l): self.l = l
    def server(self, name, binary="server", **more): return Server(self.l, name, image=f"{PROMISES_}/probe.elf", binary=f"{PROMISES_}/{binary}", **more).ready()
    async def __call__(self, key, number, action, value, numbered=True, limit=30):
        """One request. Every write of the call has the number of the call only in the journal, so each key gets one call of a kind."""
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.l.name}-{key}", "rvt-pool": self.l.name})
        args = [f"{value}#{number}#"] + ([{"frozen_call": number, "frozen_reply": "value"}] if numbered else [])
        at = time.time()
        try: said = (await http(self.l.engine.port, "POST", f"/gateway/probe/action/{action}?{q}", {"args": args}, limit))[1]
        except (asyncio.TimeoutError, OSError) as e: said = type(e).__name__
        self.l.h.write("answer", key=key, call=number, action=action, ms=round((time.time() - at) * 1000), value=said)
        return said
    async def until(self, key, number, action, value, words=("answered", "failed", "gone"), limit=60):
        """The same number again until there is an outcome."""
        end = time.time() + limit
        while True:
            said = await self(key, number, action, value)
            word = said["output"].get("frozen_call") if isinstance(said, dict) and isinstance(said.get("output"), dict) else None
            if word in words or time.time() > end: return word, said
            await asyncio.sleep(0.5)
    async def wrote(self, key): return [r[0] for r in await self.l.sql(key, "SELECT what FROM log ORDER BY id", "probe")]
    async def rows(self, key):
        """number -> state, step, why it failed"""
        return {r[0]: r[1:] for r in await self.l.sql(key, "SELECT number, state, step, fault_group || '.' || fault_code FROM _calls", "probe")}
    async def bytes(self, key, table, which, col):
        """One value, in pieces: the action `lab_sql` cuts every value after 1,000 letters."""
        got = ""
        while True:
            piece = (await self.l.sql(key, f"SELECT substr(hex({col}), {len(got) + 1}, 800) FROM {table} WHERE {which}", "probe"))[0][0]; got += piece
            if len(piece) < 800: return bytes.fromhex(got)
    def log(self, name): return open(f"{self.l.folder}/{self.l.name}.{name}.log", errors="replace").read()


def too_long(numbered, loops=1, slowest=500, **more):
    """P8. A call writes a line and then computes without end. Meanwhile two others ask again and again: one the same actor, one another actor of this server.
    The call has to end with a recorded failure and its line has to stay. Then the server is killed, and the next one must know the same.
    `loops`: so many actors of this one server compute without end at the same time. `slowest`: the longest a neighbour may wait, in ms."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False); ask, bad, took = Asker(l), [], {"k": [], "o": []}
        a = await ask.server("A", **more)
        for k in took: await ask(k, f"w-{k}", "input", 1, False)
        for i in range(1, loops): await ask(f"x{i}", f"w-x{i}", "input", 1, False)
        at = time.time(); others = [asyncio.create_task(ask(f"x{i}", "c", "loop", 1, numbered, limit=40)) for i in range(1, loops)]; job = asyncio.create_task(ask("k", "c", "loop", 1, numbered, limit=40 if loops > 1 else 12))
        async def neighbour(k):
            while not job.done():
                t = time.time(); said = await ask(k, f"i-{k}", "input", 1, False)
                if not job.done(): took[k].append(round((time.time() - t) * 1000))
                if not isinstance(said, dict) or "output" not in said: bad.append(f"A8 a neighbour on {k} heard {str(said)[:80]}")
                await asyncio.sleep(0.03)
        await asyncio.gather(*(neighbour(k) for k in took)); said = await job; ended = round(time.time() - at, 2)
        for x in await asyncio.gather(*others):
            if "actor_crashed" not in str(x): bad.append(f"A8 another loop's caller heard {str(x)[:120]}")
        if "actor_crashed" not in str(said): bad.append(f"A8 the caller heard {str(said)[:120]}")
        for k, t in took.items():
            if len(t) < 5 or max(t) > slowest: bad.append(f"A8 while it computed, the actor {k} answered {len(t)} times, the slowest after {max(t, default=None)} ms")
        record = lambda: l.sql("k", "SELECT code, message FROM _frozen_failed", "probe")
        failed = (await ask.rows("k")).get("c") if numbered else await record()
        if not failed or "actor_crashed" not in str(failed): bad.append(f"A8 no recorded failure: {failed}")
        if numbered and (await ask.until("k", "c", "loop", 1, limit=5))[0] != "failed": bad.append("A6 the same number again did not get the failure")
        a.fault("stop"); await ask.server("B", **more)
        again = await ask.until("k", "c", "loop", 1, limit=30) if numbered else None
        if numbered and (again[0] != "failed" or "actor_crashed" not in str(again[1])): bad.append(f"A6 the next server says {str(again)[:120]}")
        after = (await ask.rows("k")).get("c") if numbered else await record()
        if after != failed: bad.append(f"A8 the record was {failed} and is {after}")
        if await ask.wrote("k") != ["before"]: bad.append(f"A3 the call wrote {await ask.wrote('k')}")
        l.h.write("facts", ended_after_s=ended, heard=str(said)[:200], record=failed, neighbour_ms={k: dict(answers=len(t), middle=sorted(t)[len(t) // 2], slowest=max(t)) for k, t in took.items() if t})
        l.h.write("numbered", accepted=1, stranded=0, bad=bad)
    return go


def damaged(keyed, binary="server", cuts=False):
    """P14. In each of several actors two calls wait: one is damaged in the database while its server lives and is then killed, the other is left alone. The next server has to refuse and
    report the damaged one, never run it on, end the other as if nothing were, and take new calls. A seal of a key that nobody has here is no damage: that call stays, and runs once the
    seal is back. `owner`, `build`: that column of an open line of `_calls` is emptied. `binary`: what the second server is.
    `cuts`: a saved place is cut to 60 bytes, to its half, by its seal and by one byte, or is one byte longer. `plain-*`: before that it is made into a row without a seal, as a server without
    a key writes it. Such a row stays when it is complete (`plain`), and ends when it is cut."""
    more = dict(FROZEN_KEY=K1 if keyed else "")    # without this the lab gives every server a key
    ways = ["tiny", "short", "end", "last", "long", "key", "plain", "plain-short", "plain-last"] if cuts else ["byte", "short", "seal", "owner", "build"] + (["key"] if keyed else [])
    away = ("key-n", "key-u", *(["plain-u"] if cuts else [])) if keyed else ()    # `away`: refused, and it stays
    kinds = lambda way: "n" if way in ("owner", "build") else "u" if way.startswith("plain") else "nu"    # n: the damaged call has a number, u: it has none
    cut = {"tiny": lambda b: b[:60], "short": lambda b: b[:len(b) // 2], "end": lambda b: b[:-40], "last": lambda b: b[:-1], "long": lambda b: b + b"\0"}
    def plain(b):    # format 5 of runner/row.c, with the sum of row_sum() in the place of the seal
        b = b[:4] + b"\5" + b[5:-40]; h, most = len(b), 2 ** 64 - 1
        for i in range(0, len(b) - 7, 8): h = (h ^ int.from_bytes(b[i:i + 8], "little")) * 0x9e3779b97f4a7c15 & most; h ^= h >> 32
        h = (h ^ int.from_bytes(b[len(b) & ~7:], "little")) * 0x9e3779b97f4a7c15 & most
        return b + (h ^ h >> 32).to_bytes(8, "little")
    def harm(way, b):
        if way.startswith("plain"): b = plain(b); return cut[way[6:]](b) if way[6:] else b
        i, seal = len(b) // 2, len(b) - (40 if keyed else 8)
        if way == "byte": i = min(i, seal - 1); return b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]
        if way in cut: return cut[way](b)
        if way == "seal": return b[:-1] + bytes([b[-1] ^ 1])
        return b[:seal] + bytes(x ^ 255 for x in b[seal:seal + 8]) + b[seal + 8:]
    async def go(l):
        l.plan(end_s=0, guard_gone=False); ask, bad, was, facts = Asker(l), [], {}, {}
        a = await ask.server("A", **more)
        keys = [f"{way}-{kind}" for way in ways for kind in kinds(way)]
        jobs = [asyncio.create_task(ask(k, "d", "wait", 20000, k[-1] == "n")) for k in keys]
        table = lambda k: ("_calls", "number = 'd'") if k[-1] == "n" else ("_frozen", "id = (SELECT min(id) FROM _frozen)")
        for k in keys:    # each call is saved with its wait before the next one comes
            while not (await l.sql(k, f"SELECT count(*) FROM {table(k)[0]} WHERE due > 0", "probe"))[0][0]: await asyncio.sleep(0.05)
        jobs += [asyncio.create_task(ask(k, "g", "wait", 20000, k[-1] != "n")) for k in keys]    # the good one is of the other kind, so that both tables have one
        for k in keys:
            while not (await l.sql(k, f"SELECT (SELECT count(*) FROM _calls WHERE due > 0) + (SELECT count(*) FROM _frozen)", "probe"))[0][0] >= 2: await asyncio.sleep(0.05)
        for k in keys:
            t, which = table(k); way = k[:-2]
            col = "computer" if k[-1] == "u" else "seal" if way in ("seal", "key") else way if way in ("owner", "build") else "place"
            b = await ask.bytes(k, t, which, col); was[k] = (t, which, col, b)
            if way in ("owner", "build"): new = b""
            elif col == "seal": new = b[:-1] + bytes([b[-1] ^ 1]) if way == "seal" else bytes(x ^ 255 for x in b[:8]) + b[8:]
            elif col == "place": i = len(b) // 2; new = cut[way](b) if way in cut else b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]
            else: new = harm(way, b)
            await l.sql(k, f"UPDATE {t} SET {col} = {'X' * (col != 'build')}'{new.hex()}' WHERE {which}", "probe")
            if await ask.bytes(k, t, which, col) != new: bad.append(f"lab: {k} was not damaged")
        a.fault("stop"); died = time.time(); b = await ask.server("B", binary, **more)
        async def visit(k):    # somebody asks for each actor
            while b.p.poll() is None:
                try: return await l.sql(k, "SELECT 1", "probe")
                except RuntimeError: pass
        async def visits(): await asyncio.gather(*jobs); await asyncio.gather(*map(visit, keys))
        come = asyncio.create_task(visits())    # a request to a dead server can wait for minutes, so its end is watched for beside them
        while b.p.poll() is None and (time.time() < died + 45 or not come.done()): await asyncio.sleep(0.2)
        come.cancel(); await asyncio.gather(come, *(jobs if b.p.poll() is not None else []), return_exceptions=True)
        if b.p.poll() is not None:    # nobody is left to be asked
            l.h.write("facts", ended_with=b.p.returncode); return l.h.write("numbered", accepted=2 * len(keys), stranded=0, bad=[*bad, f"A14 the server has ended with {b.p.returncode}"])
        log = ask.log("B")
        for k in keys:
            way, n = k[:-2], k[-1] == "n"; wrote = await ask.wrote(k)
            t, which, col, old = was[k]
            stays = k in away
            if (wrote.count("before"), wrote.count("after")) != (2, 1): bad.append(f"A14 {k}: {wrote.count('before')} calls began and {wrote.count('after')} went on; only the good one may")
            if n: word, said = await ask.until(k, "d", "wait", 20000, limit=3); record = (await ask.rows(k)).get("d")
            else: word, said, record = None, None, await l.sql(k, "SELECT code, message FROM _frozen_failed", "probe")
            facts[k] = dict(record=record, heard=word or str(said)[:60])
            if stays:
                if n and (word in ("answered", "failed", "gone") or record[0] in (1, 2, 3)) or not n and record: bad.append(f"A14 {k}: a call that this server cannot judge has ended: {record}, {word}")
            elif "damaged" not in str(record) or n and word != "failed": bad.append(f"A14 {k}: no recorded failure: {record}, the caller hears {word}")
            elif not n and cuts and binary == "server" and record[0][1] != ("too_short" if way == "tiny" else "length"): bad.append(f"A14 {k}: another reason: {record}")
            if "answered" not in str((await ask.until(k, "x", "wait", 100, limit=20))[0]): bad.append(f"A14 {k}: the actor takes no new call")
        words = collections.Counter(re.sub(r"[(]number .*|[(]\d+ so far.*", "", x).strip() for x in log.splitlines() if "refused" in x)
        if b.p.poll() is not None: bad.append("A14 the server has ended")
        for word, least in [("damaged", sum(k[-1] == "n" and k not in away for k in keys))] + ([("other_key", 2)] if keyed else []) + ([("no_seal", 1), ("length", 6)] if cuts else []):
            if binary == "server" and sum(c for w, c in words.items() if word in w) < least: bad.append(f"A14 the log does not name each: {dict(words)}")
        if keyed and binary == "server":    # the seal comes back, and with it the call
            for k in away:
                t, which, col, old = was[k]; await l.sql(k, f"UPDATE {t} SET {col} = X'{old.hex()}' WHERE {which}", "probe")
            b.fault("stop"); await ask.server("C", **more)
            for k in away:
                end = time.time() + 40
                while (await ask.wrote(k)).count("after") < 3 and time.time() < end: await asyncio.sleep(0.5)
                if (await ask.wrote(k)).count("after") != 3: bad.append(f"A1 {k}: with its own bytes again the call did not go on: {await ask.wrote(k)}")
        l.h.write("facts", damaged=facts, log=dict(words))
        l.h.write("numbered", accepted=2 * len(keys), stranded=0, bad=bad)
    go.limit = 240
    return go


HIDES = {"number-empty": "number = ''", "number-blob": "number = CAST(number AS BLOB)", "step-text": "step = 'abc'", "due-0": "due = 0", "owner-cut": "owner = substr(owner, 1, 16)",
         "owner-changed": "owner = CAST(substr(owner, 1, 31) || CASE WHEN substr(owner, 32) = x'5a' THEN x'a5' ELSE x'5a' END AS BLOB)", "none": "due = due"}
def hidden(keyed, binary="server"):
    """P14. A damaged value in the table of numbered calls must not hide its call or hold up others. Every actor has four calls: an open one with a number and one without, a planned one, and the one that is
    damaged, which is open or planned itself. The server is killed and the next one gets one request for each actor. The damaged call has to end as damaged, the other three once, and the actor takes new calls.
    A planned call whose step is no number is read as step 0, which is what it was: it may run, once. `none`: nothing is damaged, and all four end."""
    more = dict(FROZEN_KEY=K1 if keyed else "", FROZEN_PLANS="1")
    keys = [f"{v}-{w}" for v in HIDES for w in ("open", "planned") if not (v == "due-0" and w == "open")]
    async def go(l):
        l.plan(end_s=0, guard_gone=False); ask, bad, facts, row, jobs = Asker(l), [], {}, {}, []; a = await ask.server("A", **more); sql = lambda k, q: l.sql(k, q, "probe")
        async def ready(k):
            if k.endswith("open"): jobs.append(asyncio.create_task(ask(k, "d", "wait", 40000)))
            else: await ask(k, "p1", "soon", 40000, False)
            jobs.extend(asyncio.create_task(ask(k, n, "wait", 40000, n == "g")) for n in "gu"); await ask(k, "p2", "soon", 42000, False)
            while (await sql(k, "SELECT (SELECT count(*) FROM _calls WHERE due > 0) + (SELECT count(*) FROM _frozen WHERE due > 0)"))[0][0] < 4: await asyncio.sleep(0.1)
            row[k] = (await sql(k, "SELECT rowid FROM _calls WHERE " + ("number = 'd'" if k.endswith("open") else "state = 4 ORDER BY due LIMIT 1")))[0][0]
            v = k.rpartition("-")[0]; value = lambda: sql(k, f"SELECT typeof({v.split('-')[0]}) || hex({v.split('-')[0]}) FROM _calls WHERE rowid = {row[k]}") if v != "none" else asyncio.sleep(0, row[k])
            old = await value(); await sql(k, f"UPDATE _calls SET {HIDES[v]} WHERE rowid = {row[k]}")
            if v != "none" and await value() == old: bad.append(f"lab: {k} was not damaged")
        await asyncio.gather(*map(ready, keys)); early = [k for k in keys if (await ask.wrote(k)).count("after")]
        a.fault("stop"); b = await ask.server("B", binary, **more); born = time.time()
        if early: bad.append(f"lab: a call went on before the fault: {early}")
        async def judge(k):
            v, w = k.rsplit("-", 1); may = v == "none" or v == "step-text" and w == "planned"; fact = facts[k] = {}
            async def look():
                try: return (await asyncio.wait_for(sql(k, f"SELECT state, fault_group || '.' || fault_code, (SELECT count(*) FROM _calls WHERE state NOT IN (1, 2, 3)) + (SELECT count(*) FROM _frozen) FROM _calls WHERE rowid = {row[k]}"), 15))[0]
                except (RuntimeError, asyncio.TimeoutError): return
            await look(); end = born + 100
            while True:
                r = await look()
                if r: fact.update(damaged_call=r[:2], still_open=r[2])
                if r and not r[2] or time.time() > end or b.p.poll() is not None: break
                await asyncio.sleep(2)
            fact["after_s"] = round(time.time() - born)
            try: wrote = await asyncio.wait_for(ask.wrote(k), 15)
            except (RuntimeError, asyncio.TimeoutError): wrote = None
            ran = fact.get("damaged_call", [0])[0] == 1; opened = w == "open"
            want = (4, 4) if ran else (3 + opened, 3); got = fact["lines"] = wrote and (wrote.count("before"), wrote.count("after"))
            if not fact.get("damaged_call"): bad.append(f"A14 {k}: the actor does not answer")
            elif fact["damaged_call"] != [2, "call.damaged"] and not (may and ran): bad.append(f"A14 {k}: the damaged call is {fact['damaged_call']}")
            if fact.get("still_open", 1): bad.append(f"A14 {k}: {fact.get('still_open')} calls of its actor are still open after {fact['after_s']} s")
            if got != want: bad.append(f"A14 {k}: the calls of its actor wrote {got}, not {want}")
            fact["new_call"] = (await ask.until(k, "x", "wait", 100, limit=10))[0]
            if fact["new_call"] != "answered": bad.append(f"A14 {k}: the actor takes no new call")
            if opened and not v.startswith("number") and v != "none":
                fact["heard"] = (await ask.until(k, "d", "wait", 40000, limit=3))[0]
                if fact["heard"] != "failed": bad.append(f"A14 {k}: its caller hears {fact['heard']}")
        await asyncio.gather(*map(judge, keys))
        if b.p.poll() is not None: bad.append(f"A14 the server has ended with {b.p.returncode}")
        words = collections.Counter(re.sub(r"saved call .* refused", "saved call refused", re.sub(r"[(]number .*|[(]\d+ so far.*", "", x)).strip() for x in ask.log("B").splitlines() if "refused" in x or "the actor stops" in x)
        l.h.write("facts", hidden=facts, log=dict(words)); await asyncio.gather(*jobs); l.h.write("numbered", accepted=4 * len(keys), stranded=0, bad=bad)
    go.limit = 320
    return go


def elapsed(shift_ms=0, binary="server", back=False):
    """P11. Two calls, with and without a number, read their own clock and the time of day around each of eight waits of 1.5 s. Their server is killed, and later the next one, so they stand
    still twice. `shift_ms`: the clock of the second server is wrong by so much, that of the third is right. A call
    that waits goes on only when the clock of the next server is past its time, so it never sees the time of day go back. With `back` the second server is therefore killed right after a write of
    the call without a number, between two waits: that call goes on at once, on a clock that is behind the one before."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False); ask, bad, facts = Asker(l), [], {}
        a = await ask.server("A"); jobs = [asyncio.create_task(ask(k, "c", "clock", 1500, k == "n", limit=150)) for k in "nu"]
        count = lambda x: sum(w[:2] == "E " for w in x)
        async def reached(n):
            end = time.time() + 100
            while min([count(await ask.wrote(k)) for k in "nu"]) < n:
                if time.time() > end: raise RuntimeError(f"the calls did not come to reading {n}")
                await asyncio.sleep(0.2)
        await reached(3); a.fault("stop"); b = await ask.server("B", binary, **({"LAB_CLOCK": str(shift_ms)} if shift_ms else {}), **({"LAB_HOLD": "after_commit:5:kill"} if back else {}))
        if back: await asyncio.to_thread(b.p.wait, 60)
        else: await reached(6); b.fault("stop")
        await ask.server("C", binary)
        await reached(9); await asyncio.gather(*jobs)
        for k in "nu":
            w = await ask.wrote(k); own = [int(x[2:]) for x in w if x[:2] == "E "]; day = [int(x[2:]) for x in w if x[:2] == "W "]
            steps = [round((y - x) / 1e9, 2) for x, y in zip(own, own[1:])]
            facts[k] = dict(own_steps_s=steps, day_steps_s=[round((y - x) / 1e9, 2) for x, y in zip(day, day[1:])])
            if len(own) != 9 or len(day) != 8: bad.append(f"A3 {k}: {len(own)} and {len(day)} readings, not 9 and 8")
            if back and k == "u" and min(facts[k]["day_steps_s"]) >= 0: bad.append("lab: the time of day never went back")
            if min(steps) < 0: bad.append(f"A11 {k}: its own clock went back: {steps}")
            if not shift_ms and binary == "server" and max(steps) < 5: bad.append(f"lab: {k} never stood still: {steps}")
        l.h.write("facts", shift_ms=shift_ms, clocks=facts); l.h.write("numbered", accepted=2, stranded=0, bad=bad)
    go.limit = 240
    return go


def week(days, binary="server"):
    """P6. A call with a number has ended. The next server's clock is set so many days ahead (nothing waits for that time). The same number comes again: until 7 days it gets its answer, after them it
    is refused as gone. Nothing may run again, also after one more start. A new number runs."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False); ask, bad, late = Asker(l), [], dict(LAB_CLOCK=str(round(days * 86400000)))
        a = await ask.server("A")
        first = await ask.until("k", "c", "wait", 100); await ask("k", "f", "fail", 1)
        a.fault("stop"); said = {}; want = "gone" if days > 7 else "answered"
        for name in "BC":
            s = await ask.server(name, binary, **late); heard = []
            for i in range(3): heard.append((await ask.until("k", "c", "wait", 100))[0]); await asyncio.sleep(1)
            said[name] = heard + [(await ask.until("k", "f", "fail", 1))[0], (await ask.until("k", f"new-{name}", "wait", 100))[0]]
            if name == "B": s.fault("stop")
        rows, wrote = await ask.rows("k"), await ask.wrote("k")
        if first[0] != "answered": bad.append(f"lab: at first it heard {first}")
        for name, h in said.items():
            if h != [want] * 3 + ["gone" if days > 7 else "failed", "answered"]: bad.append(f"A6 on {name}: {h}")
        if wrote.count("after") != 3 or wrote.count("before") != 4: bad.append(f"A3 something ran again: {wrote}")    # c, two new ones, and `fail`, which writes only before
        l.h.write("facts", days=days, said=said, rows=rows, wrote=wrote); l.h.write("numbered", accepted=4, stranded=0, bad=bad)
    go.limit = 200
    return go


def reads(writer, end, taken=False):
    """Can a plain SELECT see another call's write that is not committed yet (A3)? Something writes one line of the table `log`, its commit is held back on the wire, and meanwhile reads outside a
    transaction reach the same actor. What counts is what the server A hears, not what the caller hears.
    `writer`: call (the first write of a call of the test program, with its saved place), plain (one INSERT outside a transaction), tx (a transaction that has stood open for a second before),
              manual (wrong on purpose: BEGIN as a plain statement, which Rivet does not take for a transaction)
    `end`: kept (the commit goes on after 3 s), moved (another server has taken the actor over before it goes on), split (A is cut off, the engine gives the actor to B, then A is back and its commit arrives), hung (it goes on after 45 s, when Rivet has given up on it), broken (the connection breaks), killed (the server dies); of an open transaction also
           rolled (taken back) and left (the server dies, no commit was sent)
    `taken`: A has taken the actor over from a dead server, and these are the first requests it gets."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False); ask, bad, text = Asker(l), [], "before" if writer == "call" else "w-held-1"
        w = await Wire().start(l, l.engine.port, catch=lambda b: b"mark-zz" in b and text.encode() in b)    # both lines are in one page of `log`; a saved place alone has the text, too
        sql = lambda q: l.sql("k", q, "probe")
        if taken: old = await ask.server("O")
        else: a = await Server(l, "A", port=w.port, image=f"{PROMISES_}/probe.elf", binary=f"{PROMISES_}/server").ready()
        for i in range(3): await sql(f"INSERT INTO log (what) VALUES ('mark-zz-{i}')")
        if taken: old.fault("stop"); a = await Server(l, "A", port=w.port, image=f"{PROMISES_}/probe.elf", binary=f"{PROMISES_}/server").ready()
        n, tasks, act = 0, [], lambda name, arg, limit=40: l.action("k", name, arg, limit, actor="probe")
        async def quiet(job):
            try: return await job
            except (asyncio.TimeoutError, OSError): pass
        def read():
            nonlocal n; n += 1; tasks.append(asyncio.create_task(quiet(act("lab_sql", f"SQL:SELECT 'r{n}', group_concat(what) FROM log;;"))))
        async def some(secs):
            until = time.time() + secs
            while time.time() < until: read(); await asyncio.sleep(0.2)
        insert = f"INSERT INTO log (what) VALUES ('{text}')"
        if writer == "call": tasks.append(asyncio.create_task(quiet(ask("k", "c", "wait", 1000, False))))
        elif writer == "plain": tasks.append(asyncio.create_task(quiet(act("lab_sql", f"SQL:{insert};;"))))
        elif writer == "tx": tasks.append(asyncio.create_task(quiet(act("lab_tx", f"SQL:{insert};;" + {"rolled": "rollback", "left": ""}.get(end, "commit")))))
        else: await sql("BEGIN"); await sql(insert)
        if taken: read(); read()
        if writer == "tx":
            if not await l.h.until("tx_open", 30, server="A"): raise RuntimeError("no transaction was opened")
            await some(1)    # after that the server ends it
        if writer != "manual" and end not in ("rolled", "left") and not await l.h.until("caught", 30): raise RuntimeError("the commit was not seen on the wire")
        b = None
        if end == "moved":
            await some(1); b = await ask.server("B"); await some(1)
            actor = next(x["actor"] for x in l.h.lines() if x["event"] == "read_asked")
            l.h.write("reschedule", answer=await http(l.engine.port, "POST", f"/actors/{actor}/reschedule?namespace=default", {}))    # A lets the actor go only when it has given up on its commit, after 30 s
            for _ in range(25):
                read()
                if await l.h.until("read_told", 3, server="B"): break
            else: raise RuntimeError("B did not get the actor")
            await some(2)
        elif end == "split":    # A's reads still wait when B has the actor
            await some(1); w.cut(); b = await ask.server("B")
            for _ in range(20):
                read()
                if await l.h.until("read_told", 2, server="B"): break
            else: raise RuntimeError("B did not get the actor")
            await some(2)
        elif end == "hung": await some(45)
        elif end != "rolled": await some(3)
        over = l.h.write("hold_over", end=end)["mono_ns"]
        if end == "rolled": over = (await l.h.until("tx_ended", 20))["mono_ns"]
        if end == "split": w.heal()
        if end in ("kept", "moved", "split", "hung") and writer != "manual": w.let_go()
        elif end == "broken": w.caught[1].close()
        elif end in ("killed", "left"): a.fault("stop"); b = await ask.server("B")
        elif writer == "manual": await sql("ROLLBACK")
        if end != "killed": await some(2)
        await asyncio.gather(*tasks)
        there = [r[0] for r in await sql("SELECT what FROM log")]; stays = text in there
        lines = l.h.lines(); told = [x for x in lines if x["event"] == "read_told" and (x["server"] == "A" or b and writer != "call")]    # B goes on with the call and writes the line itself
        saw = lambda x: text in x["told"]
        for x in told:
            if saw(x) and (x["mono_ns"] < over or not stays or end in ("moved", "split", "hung", "killed", "left", "rolled")): bad.append(f"A3 {x['server']} read a line whose commit had not come through: {x['told'][:80]}")
        kinds = lambda x: dict(collections.Counter("error" if "error" in y["told"] else "the line" if saw(y) else "without it" for y in x)); on = [x for x in lines if x["event"] == "read_told"]; asked = sum(x["event"] == "read_asked" and x["server"] == "A" and x["mono_ns"] < over for x in lines)
        waited = asked - sum(not saw(x) and "error" not in x["told"] and x["server"] == "A" and x["mono_ns"] < over for x in on)
        if waited < 2 and writer != "manual": bad.append(f"lab: only {waited} reads waited on A while the write was open")
        if (end == "kept" and writer != "manual") != stays and end != "broken" and writer != "call": bad.append(f"lab: is the line there at the end? {stays}")
        l.h.write("facts", writer=writer, end=end, taken=taken, asked_meanwhile=asked, told_meanwhile=kinds(x for x in on if x["server"] == "A" and x["mono_ns"] <= over), told_later=kinds(x for x in on if x["server"] == "A" and x["mono_ns"] > over),
            told_on_B=kinds(x for x in on if x["server"] == "B"), at_the_end=stays)
        l.h.write("numbered", accepted=1, stranded=0, bad=bad)
    go.limit = 240
    return go


def reads_new(n=25):
    """The same for actors that are new. Rivet confirms what a new actor writes at its start before it is stored. No commit of theirs ever reaches the engine; then the server dies."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False); bad, tasks = [], []; w = await Wire().start(l, l.engine.port, catch=b"CREATE TABLE"); w.every = True
        a = await Server(l, "A", LAB_READ_WOKE="1", port=w.port, image=f"{PROMISES_}/probe.elf", binary=f"{PROMISES_}/server").ready()
        async def act(k, name, arg):
            try: await l.action(k, name, arg, 15, actor="probe")
            except (asyncio.TimeoutError, OSError): pass
        for i in range(n):
            tasks.append(asyncio.create_task(act(f"n{i}", "lab_sql", "SQL:INSERT INTO log (what) VALUES ('w-held-1');;") if i % 2 else act(f"n{i}", "wait", "20000#c#")))    # every other one is a call of the test program
            tasks += [asyncio.create_task(act(f"n{i}", "lab_sql", f"SQL:SELECT 'r{j}', (SELECT group_concat(what) FROM log), (SELECT count(*) FROM _journal);;")) for j in range(6)]
            await asyncio.sleep(0.05)
        await asyncio.sleep(6); a.fault("stop"); await asyncio.gather(*tasks); await Asker(l).server("B")
        there = [await l.sql(f"n{i}", "SELECT count(*) FROM log", "probe") for i in range(n)]
        lines = l.h.lines(); on = [x for x in lines if x["event"] == "read_told" and x["server"] == "A"]
        asked = [x for x in lines if x["event"] == "read_asked" and x["server"] == "A"]; saw = [x for x in on if "w-held-1" in x["told"] or "before" in x["told"]]
        woke = [x for x in on if '"woke"' in x["told"]]; on = [x for x in on if x not in woke] + woke
        if any(r != [[0]] for r in there): bad.append(f"lab: something was stored: {there}")
        if saw: bad.append(f"A3 {len(saw)} reads saw a line that was never stored")
        l.h.write("facts", actors=n, actors_asked=len({x["actor"] for x in asked}), asked=len(asked), told=len(on) - len(woke), read_at_the_start=dict(collections.Counter(x["told"] for x in woke)), saw=len(saw), examples=[x["told"][:100] for x in on[:4]], held=sum(x["event"] == "caught" for x in lines), saves_confirmed_though_not_stored=sum(x["event"] == "saved" for x in lines))
        l.h.write("numbered", accepted=n, stranded=0, bad=bad)
    go.limit = 200
    return go


def reads_big(parts):
    """The same with a commit that is refused while its server and the engine are well: one transaction with too much in it. The table had one line before."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False); await Asker(l).server("A"); act = lambda name, arg: l.action("k", name, arg, 100, actor="probe"); tasks = []
        await act("lab_put", "PUT:10,1;;"); put = asyncio.create_task(act("lab_put", f"PUT:700000,{parts};;")); i = 0
        while not put.done() and i < 90: i += 1; tasks.append(asyncio.create_task(act("lab_sql", f"SQL:SELECT 'r{i}', count(*) FROM _big;;"))); await asyncio.sleep(0.2)
        said = str((await put)[1])[:400]; await asyncio.gather(*tasks); after = (await l.sql("k", "SELECT count(*) FROM _big", "probe"))[0][0]
        told = collections.Counter(x["told"].partition(",")[2] for x in l.h.lines() if x["event"] == "read_told")
        bad = [f"A3 a read saw {k} lines"  for k in told if after == 1 and str(parts) in k]
        if after != 1: bad.append(f"lab: it was not refused: {after} lines")
        l.h.write("facts", mib=round(parts * 0.7e6 / 2**20, 1), said=said, reads=dict(told), after=after); l.h.write("numbered", accepted=1, stranded=0, bad=bad)
    go.limit = 200
    return go


def once_each(asked):
    """What a handler gets through `onceEach` of calls/client.mjs, if these events arrive one after the other: a list of their arguments."""
    js = f"import {{ onceEach }} from {json.dumps(ROOT + '/calls/client.mjs')}; const got = []; const f = onceEach((...a) => got.push(a)); for (const a of JSON.parse(process.argv[1])) f(...a); console.log(JSON.stringify(got))"
    return json.loads(subprocess.run(["node", "--input-type=module", "-e", js, json.dumps(asked)], capture_output=True, text=True, check=True).stdout)


def outward_wrongly(hold, numbers=False, late=False):
    """The notice is wrong while a call sends something outside. Rivet's counter writes, sends an event to its client and asks for a scheduled job.
    Its server lives and is held just before it sends (`after_commit`) or just after (`before_end`). B takes the actor over and goes on with
    the call, then the old server goes on, too. What does the client see, and how many jobs are there? `numbers`: with FROZEN_EFFECTS=1, and what
    a handler behind `onceEach` gets of it. `late`: B sends only when the client is connected again, so that it gets both."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        more = dict(LAB_ALSO="at", LAB_ALSO_MS="600000", LAB_ALL="1", **({"FROZEN_EFFECTS": "1"} if numbers else {}))
        a = await Server(l, "A", **more, LAB_HOLD=hold).ready()
        name = (await a.envoy())["nodes"][0]["key"]
        view = asyncio.create_task(l.viewer("k", "countChanged", "counter"))
        try:
            if not await l.h.until("viewing", 20): raise RuntimeError("the client did not get in")
            b = await Server(l, "B", **more, **({"LAB_HOLD": "before_send:1:stuck"} if late else {})).ready()
            await asyncio.sleep(0.5)
            job = asyncio.create_task(l.action("k", "increment", {"amount": 1}, 60, actor="counter"))
            if not await l.h.until("fault", 15, server="A"): raise RuntimeError("A never came there")
            await asyncio.sleep(0.5)
            await notice.gone(l.engine.port, name, a.pool, token=lab.TOKEN)
            l.h.write("told", wrongly=True)
            if late:
                if not await l.h.until("fault", 20, server="B"): raise RuntimeError("B never came to its sending")
                end = time.time() + 20
                while sum(x["event"] == "viewing" for x in l.h.lines()) < 2:
                    if time.time() > end: raise RuntimeError("the client did not come back")
                    await asyncio.sleep(0.05)
                await asyncio.sleep(0.5); b.fault("go")
            taken = bool(await l.h.until("ended", 8, server="B"))    # or A has connected again before anybody asked, and has the actor still
            await asyncio.sleep(1)
            a.fault("go")
            try: heard = await job
            except (asyncio.TimeoutError, OSError) as e: heard = type(e).__name__
            await asyncio.sleep(8)
            n, value = (await l.sql("k", "SELECT (SELECT COUNT(*) FROM _rivet_schedule_events WHERE action = 'lab_fire'), (SELECT value FROM counter)", "counter"))[0]
        finally: view.cancel()
        count = lambda e, **m: sum(x["event"] == e and all(x[k] == v for k, v in m.items()) for x in l.h.lines())
        l.h.write("facts", taken_over=taken, sent_by_A=count("broadcast", server="A"), sent_by_B=count("broadcast", server="B"), events_seen=count("seen"), jobs=n, count=value, caller=str(heard)[:200])
        bad = [] if value == 1 else [f"A3 the counter says {value}"]
        if numbers:
            seen = [e["value"]["args"] for e in l.h.lines() if e["event"] == "seen"]; once = once_each(seen)
            sent = {(e["ask"], e["args"]) for e in l.h.lines() if e["event"] == "broadcast"}
            l.h.write("facts", seen=seen, once=once, numbers_sent=len({n for n, _ in sent}))
            if len(sent) != 1 or not all(n for n, _ in sent): bad.append(f"A22 the two servers sent {len(sent)} different events")
            if late and len(seen) != 2: bad.append(f"lab: the client got {len(seen)} events, not both")
            if len(once) != min(1, len(seen)): bad.append(f"A22 of {len(seen)} events the handler behind onceEach got {len(once)}")
            if not taken or not count("broadcast", server="A") or not count("broadcast", server="B"): bad.append("lab: not both servers sent")
        l.h.write("numbered", accepted=1, stranded=0, bad=bad)
    return go


# ---- requests that leave the actor: events and scheduled jobs
def outward(also, kill=True, events=1, jobs=2, sends=2):
    """Rivet's counter: a write, an event for its clients, and with it a scheduled job (`also`: how, see LAB_ALSO). The server is killed when
    both have arrived and the call's end is not yet stored; with `kill` "before" it dies when the write is stored and nothing has been sent.
    How often was the event sent, how many has a client seen, and how many jobs are there? The call goes on as soon as the actor starts, and
    the client gets in some 10 ms later: it misses what is sent then."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        more = dict(LAB_ALSO=also, LAB_ALSO_MS="600000", LAB_ALL="1")
        a = await Server(l, "A", **more, **({"LAB_HOLD": "after_commit:1:kill" if kill == "before" else "before_end:1:stuck"} if kill else {})).ready()
        view = asyncio.create_task(l.viewer("k", "countChanged", "counter"))
        try:
            if not await l.h.until("viewing", 20): raise RuntimeError("the client did not get in")
            await asyncio.sleep(0.5)
            job = asyncio.create_task(l.action("k", "increment", {"amount": 1}, 20, actor="counter"))
            if kill == "before": await asyncio.to_thread(a.p.wait, 20)
            elif not await l.h.until("seen", 10): raise RuntimeError("no event")
            await asyncio.sleep(1)    # Rivet's own threads store the job; the server's, which would say so, may be held
            if kill:
                if kill != "before": a.fault("stop")
                await Server(l, "A2", **more).ready()
                if not await l.h.until("ended", 40, server="A2"): raise RuntimeError("the call did not continue")    # the client's return starts the actor
            await job
            await asyncio.sleep(2)
            n, value = (await l.sql("k", "SELECT (SELECT COUNT(*) FROM _rivet_schedule_events WHERE action = 'lab_fire'), (SELECT value FROM counter)", "counter"))[0]
        finally: view.cancel()
        seen = sum(x["event"] == "seen" for x in l.h.lines())
        sent = sum(x["event"] == "broadcast" for x in l.h.lines())
        l.h.write("facts", events_sent=sent, events_seen=seen, jobs=n, count=value)
        l.h.write("numbered", accepted=1, stranded=0, bad=[] if (sent, seen, n, value) == (sends, events, jobs, 1) else [f"A7 {sent} events sent, {seen} seen, {n} jobs, count {value}"])
    return go


def effects(hold=None, on="1", late=False, frames=None, numbered=False):
    """The same counter with FROZEN_EFFECTS=1: every event has a number and is saved before it is sent. A client that wants all events is connected;
    three writes, one after the other, and the server is killed at `hold`. `late`: the next server stops just before it sends again, until the
    client is back, so that the client gets both attempts. `numbered`: each write is a call with a number of its caller, who asks again until it has the answer. How often did each number go out, from whom, and what has the client received?"""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        more = dict(FROZEN_EFFECTS=on, LAB_ALL="1", FROZEN_WAKE_MS="5000")
        a = await Server(l, "A", **more, **({"LAB_HOLD": hold} if hold else {})).ready()
        view = asyncio.create_task(l.viewer("k", "countChanged", "counter"))
        answers = []
        views = lambda: sum(x["event"] == "viewing" for x in l.h.lines())
        try:
            if not await l.h.until("viewing", 20): raise RuntimeError("the client did not get in")
            await asyncio.sleep(0.5)
            async def writes():
                for i in range(3):
                    if numbered:    # the same number again until there is an answer
                        for attempt in range(40):
                            try: said = await l.action("k", "increment", {"amount": 1}, 20, actor="counter", number=f"w-{i}")
                            except (asyncio.TimeoutError, OSError) as e: said = type(e).__name__
                            l.h.write("answer", key="k", call=f"w-{i}", value=str(said)[:200], attempt=attempt + 1)
                            if "answered" in str(said): break
                            await asyncio.sleep(0.5)
                        answers.append(str(said)); continue
                    try: l.h.write("answer", key="k", call=f"w-{i}", value=str(await l.action("k", "increment", {"amount": 1}, 20, actor="counter"))[:200])
                    except (asyncio.TimeoutError, OSError) as e: l.h.write("answer", key="k", call=f"w-{i}", value=type(e).__name__)
                    if a.p.poll() is not None: return
            job = asyncio.create_task(writes())
            if hold:
                if late:    # the client has the first attempt before the server dies
                    if not await l.h.until("fault", 20, server="A") or not await l.h.until("seen", 5, n=int(hold.split(":")[1])): raise RuntimeError("the client did not get the first attempt")
                    a.fault("stop")
                await asyncio.to_thread(a.p.wait, 20)
                b = await Server(l, "A2", **more, **({"LAB_HOLD": "before_send:1:stuck"} if late else {})).ready()
                end = time.time() + 40
                while views() < 2:
                    if time.time() > end: raise RuntimeError("the client did not come back")
                    await asyncio.sleep(0.05)
                await asyncio.sleep(0.5)
                if late and not await l.h.until("fault", 5, server="A2", point="before_send"): raise RuntimeError("the second server sent nothing")
                if late: b.fault("go")
            await job
            await asyncio.sleep(4)
            value = (await l.sql("k", "SELECT COALESCE(MAX(value), 0) FROM counter", "counter"))[0][0]    # killed before the first commit: no row, unless the writer went on
            left = (await l.sql("k", "SELECT COUNT(*) FROM _frozen", "counter"))[0][0]
            calls = await l.sql("k", "SELECT number, state FROM _calls ORDER BY number", "counter") if numbered else []
        finally: view.cancel()
        x = l.h.lines()
        sent = [(e["ask"], e["args"], e["server"]) for e in x if e["event"] == "broadcast"]
        seen = [json.dumps(e["value"]["args"], sort_keys=True) for e in x if e["event"] == "seen"]
        asks_ = lambda t: json.loads(t)[-1].get("frozen_ask", "")
        count = {n[-6:] or "none": dict(sent=collections.Counter(z for m, _, z in sent if m == n), seen=sum(asks_(t) == n for t in seen)) for n in dict.fromkeys(m for m, _, _ in sent)}
        l.h.write("facts", hold=hold, value=value, numbers=count, seen=[json.loads(t) for t in seen], left=left, calls=calls, answers=answers, once=len(once_each([json.loads(t) for t in seen])))
        bad = []
        if len({m for m, _, _ in sent if m}) != value: bad.append(f"A22 {value} writes and {len({m for m, _, _ in sent if m})} numbers")
        if len({(m, c) for m, c, _ in sent}) != len({m for m, _, _ in sent}): bad.append("A22 one number with other bytes")
        if {asks_(t) for t in seen} - {m for m, _, _ in sent if m} or "" in {asks_(t) for t in seen}: bad.append("A22 the client got an event without a number")
        if not hold and [count[n]["seen"] for n in count] != [1] * 3: bad.append(f"A22 without a fault the client saw {count}")
        if late and max(c["seen"] for c in count.values()) != 2: bad.append("lab: the client did not get both attempts")
        if len(once_each([json.loads(t) for t in seen])) != len({asks_(t) for t in seen}): bad.append("A22 a handler behind onceEach got an event twice, or missed one that came")
        if numbered and ([c[1] for c in calls] != [1] * 3 or value != 3 or [("answered" in x) for x in answers] != [True] * 3): bad.append(f"A2 three calls with a number: the counter says {value}, rows {calls}, answers {answers}")
        if left: bad.append("A1 a call is left")
        l.h.write("numbered", accepted=3 if not hold else value, stranded=left, bad=bad)
    return go


def fires(how, early=False, runs=0, n=8):
    """Eight actors with a scheduled job each. The server is killed when Rivet has handed all eight jobs over and none is done (`early`: before
    they are due). Another server starts, somebody visits every actor, 20 s pass. How many jobs were done, and how many are still there?"""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys = [f"k{i}" for i in range(n)]
        a = await Server(l, "A", LAB_FIRE="lose").ready()
        for k in keys: await l.sql(k, "CREATE TABLE IF NOT EXISTS _fires (id INTEGER PRIMARY KEY, wall INTEGER)")
        await asyncio.gather(*(l.action(k, "lab_plan", f"PLAN:5000,{how};;") for k in keys))
        async def all_of(event):
            for k in keys:
                if not await l.h.until(event, 15, key=f'["{l.name}-{k}"]'): raise RuntimeError(f"no {event} for {k}")
        await all_of("job_stored")
        if early: await asyncio.sleep(1)
        else: await all_of("fired")
        if early and await l.h.until("fired", 0): raise RuntimeError("too late")
        a.fault("stop")
        await Server(l, "A2").ready()
        await asyncio.gather(*(l.visit(k, 100, 5) for k in keys))
        await asyncio.sleep(20)
        got = [await l.sql(k, "SELECT (SELECT COUNT(*) FROM _fires), (SELECT COUNT(*) FROM _rivet_schedule_events WHERE action = 'lab_fire')") for k in keys]
        done, left = sum(g[0][0] > 0 for g in got), sum(g[0][1] for g in got)
        for k in keys[:1]:    # somebody outside asks for the same action: does Rivet call that a scheduled one?
            await l.action(k, "lab_fire", {"kind": "at", "id": "x", "scheduledAt": 1, "firedAt": 2})
        said = [x["has"] for x in l.h.lines() if x["event"] == "fired"][-1]
        l.h.write("facts", actors=n, done=done, still_there=left, outside_is_scheduled=said)
        l.h.write("numbered", accepted=n, stranded=0, bad=[] if done == runs and not said else [f"A7 {done} of {n} jobs done, {left} still there, a request from outside is scheduled: {said}"])
    return go


async def every(l, key, *ms):
    """Sets the job "beat" to these periods, one right after the other. Returns when that began and ended (ms, wall clock) and the job's row: its next time and its period."""
    at = time.time() * 1000
    code, b = await l.action(key, "lab_every", f"EVERY:{','.join(map(str, ms))};;")
    end = time.time() * 1000
    row = await l.sql(key, "SELECT trigger_at, interval_ms FROM _rivet_schedule_events WHERE action = 'lab_fire'")
    return at, end, b.get("output") if isinstance(b, dict) else b, row[0] if len(row) == 1 else row


async def beats_on(l, keys, **more):
    a = await Server(l, "A", LAB_OWN_WAKE="off", **more).ready()    # the server's own job would beat in between
    for k in keys: await l.sql(k, "CREATE TABLE IF NOT EXISTS _fires (id INTEGER PRIMARY KEY, wall INTEGER)")
    return a


def every_table(n=5):
    """An awake actor sets its repeating job again: with the same period, with others, and with ones that are too short. When does the job come next?"""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys, bad = [f"k{i}" for i in range(n)], []
        await beats_on(l, keys)
        async def one(k):
            def want(what, ok, *seen):
                l.h.write("facts", key=k, what=what, ok=bool(ok), seen=[str(x) for x in seen])
                if not ok: bad.append(f"T {k}: {what}: {seen}")
            fresh = lambda r, ms: r[2] == "stored" and r[3][1] == ms and r[0] + ms <= r[3][0] + 1 and r[3][0] <= r[1] + ms + 1
            first = await every(l, k, 60000); want("a new job counts from now", fresh(first, 60000), first)
            await asyncio.sleep(3)
            r = await every(l, k, 60000); want("the same period keeps the next time", r[3] == first[3], first, r)
            r = await every(l, k, 20000); want("a shorter one counts from now", fresh(r, 20000), r)
            await asyncio.sleep(3)
            r = await every(l, k, 60000); want("a longer one counts from now", fresh(r, 60000), r)
            await asyncio.sleep(3)
            before = r[3]; r = await every(l, k, 60001); want("one millisecond is another period", fresh(r, 60001), before, r)
            before = r[3]
            for ms in (4999, 1, 0, -5000):
                r = await every(l, k, ms); want(f"{ms} is refused and the job stays", r[2] == "refused" and r[3] == before, r)
            r = await every(l, k, 5000); want("5000 is taken", fresh(r, 5000), r)
            due = r[3][0]
            await asyncio.sleep(7)
            again = await every(l, k, 5000); want("after a beat: old time and one period, also when it is set again", again[3] == [due + 5000, 5000], due, again)
            await asyncio.sleep(max(0, due + 10000 - time.time() * 1000) / 1000 + 1)
            fired = [x[0] / 1e6 for x in await l.sql(k, "SELECT wall FROM _fires ORDER BY id")]
            want("it beats at these times", len(fired) >= 3 and all(0 <= t - (due + 5000 * i) < 1500 for i, t in enumerate(fired[:3])), [round(t - due) for t in fired])
        await asyncio.gather(*(one(k) for k in keys))
        l.h.write("numbered", accepted=n, stranded=0, bad=bad)
    return go


def every_burst(n=10):
    """Two settings right after each other, the second sent before the first is answered. How often does the last one count? Rivet promises no order: seen 19 of 20. A fact, so it always passes."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys = [f"k{i}" for i in range(2 * n)]
        await beats_on(l, keys)
        got = await asyncio.gather(*(every(l, k, *((60000, 20000) if i % 2 else (20000, 60000))) for i, k in enumerate(keys)))
        last = sum(r[3][1] == (20000 if i % 2 else 60000) for i, r in enumerate(got))
        l.h.write("facts", actors=len(keys), the_last_one_counts=last)
        l.h.write("numbered", accepted=len(keys), stranded=0, bad=[])
    return go


def every_often(ms, beats, n=3):
    """The job is set again every 2 s for 32 s, with the periods `ms` in turn. How often does it beat?"""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys = [f"k{i}" for i in range(n)]
        await beats_on(l, keys)
        async def one(k):
            start = time.time()
            for i in range(16):
                await every(l, k, ms[i % len(ms)]); await asyncio.sleep(max(0, start + 2 * (i + 1) - time.time()))
            return (await l.sql(k, "SELECT COUNT(*) FROM _fires"))[0][0]
        got = await asyncio.gather(*(one(k) for k in keys))
        l.h.write("facts", periods=ms, beats=got)
        l.h.write("numbered", accepted=n, stranded=0, bad=[] if set(got) == {beats} else [f"T beats {got}, expected {beats}"])
    return go


def every_killed(ms, due, gap=0, n=8, limit=80):
    """The job is set to the periods `ms`, `gap` seconds apart; 2 s after the last the server is killed, another one is there, and nobody asks. The engine has to start
    the actors `due` seconds after the first setting: it knows only the alarm that Rivet's library sent."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys = [f"k{i}" for i in range(n)]
        a = await beats_on(l, keys)
        at = time.time()
        for i, x in enumerate(ms):
            if i: await asyncio.sleep(max(0, at + gap * i - time.time()))
            rows = await asyncio.gather(*(every(l, k, x) for k in keys))
        await asyncio.sleep(2)
        a.fault("stop")
        await Server(l, "A2", LAB_OWN_WAKE="off").ready()
        up = lambda: {x["key"]: x["wall_ns"] / 1e9 - at for x in l.h.lines() if x["event"] == "starting" and x["server"] == "A2"}
        while len(up()) < n and time.time() < at + limit: await asyncio.sleep(0.2)
        got = sorted(round(t, 1) for t in up().values())
        l.h.write("facts", periods=ms, due_s=due, row_due_s=sorted(round(r[3][0] / 1000 - at, 1) for r in rows), started_s=got)
        l.h.write("numbered", accepted=n, stranded=n - len(got), bad=[] if len(got) == n and all(due - 0.5 <= t <= due + 6 for t in got) else [f"T started after {got} s, due {due}"])
    return go


# ---- calls that are planned for later, from the save to their one run (FROZEN_PLANS with the table of calls/). The image is tests/everypoint/guest.c with one more word: its action `later`
#      writes "before" and "after" into the table `log`, so a call that ran twice is seen there. build/lab/servers/later: server, probe.elf
TIMED = f"{ROOT}/build/lab/servers/timed"    # lab/planned.sh
WAITS = {"steps": {"1": planned.hashed(["before"]), "3": planned.hashed(["after"])}}    # what a planned call saves: it writes, waits, writes


def timed(ms=9000, numbered=False, hold=None, stop=None, sleep=False, back=None, binary="server", other=None, times=1, n=4, over=30, late=25, awake=1, action="soon", nothing=False, at=None, open_ms=0, open_after=False, **more):
    """Each of `n` actors plans `times` calls for `ms` from now, and nobody asks for the actors again. Judged by history/check.py (lab/planned.py) and by how late each call began.
    `hold`: the first server dies there and a second one goes on. `stop`: it dies so many seconds after the first call's time (or before, if negative). `sleep`: only when all actors sleep.
    `other`: what the second server is, `back`: after so many seconds it dies too, and the first kind comes back. `nothing`: it dies before its first save, so no call may be there; "maybe": while that save is on its way, so there is the whole call or nothing. `at`: the folder with the servers. `late`: the most seconds after its time if a server died, else `awake`.
    `open_ms`: every actor also has another call that waits so long; it comes first, or with `open_after` when the others are planned."""
    TIMED = at or globals()["TIMED"]
    async def go(l):
        l.plan(end_s=20, planned_steps=WAITS["steps"], expect=[] if other or nothing or action != "soon" or "planted" in binary else ["a scheduled call that began in another life" if sleep or stop is not None and stop < 0 else "a scheduled call that ran"])
        keys, bad = [f"k{i}" for i in range(n)], []
        def s(name, kind=binary, **x): return Server(l, name, image=f"{TIMED}/probe.elf", binary=f"{TIMED}/{kind}", **{"FROZEN_PLANS": "1"} | more | x).ready()
        a = await s("A", **({"LAB_HOLD": hold} if hold else {}))
        q = lambda k: urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{l.name}-{k}", "rvt-pool": l.name})
        for k in keys: await asyncio.gather(*[l.sql(k, "SELECT 1", actor="probe")])
        TRIGGERS = "SELECT name FROM sqlite_master WHERE name LIKE '_lab_%' ORDER BY name"
        async def record(k):    # the first write of a new actor can be refused when the machine is busy: it is noted and sent again
            for r in planned.RECORD:
                for again in range(5):
                    said = await l.sql(k, r, actor="probe")
                    if not isinstance(said, dict): break
                    l.h.write("setup_refused", key=k, attempt=again + 1, what=r[:60], said=str(said)[:300]); await asyncio.sleep(0.5)
            if len(there := await l.sql(k, TRIGGERS, actor="probe")) != 4: bad.append(f"C {k}: the lab's triggers after the setup: {there}")
        await asyncio.gather(*(record(k) for k in keys))
        async def ask(k, i):
            number = f"n-{k}-{i}"
            args = [f"{ms}#{number}#"] + ([{"frozen_call": number, "frozen_reply": "value"}] if numbered else [])
            for again in range(2 if numbered and not hold and action == "soon" else 1):    # the same number twice plans once
                l.h.write("asks", key=k, call=number, attempt=again + 1, input=args)
                try: said = (await http(l.engine.port, "POST", f"/gateway/probe/action/{action}?{q(k)}", {"args": args}, 20))[1]
                except (asyncio.TimeoutError, OSError) as e: said = None
                l.h.write("asked", key=k, call=number, attempt=again + 1, value=said)
        others = []
        async def open_one():
            for k in keys: others.append(asyncio.create_task(http(l.engine.port, "POST", f"/gateway/probe/action/wait?{q(k)}", {"args": [f"{open_ms}#w-{k}#"]}, open_ms / 1000 + 60)))
            while sum(x["event"] == "waiting" for x in l.h.lines()) < n: await asyncio.sleep(0.2)
        if open_ms and not open_after: await open_one()
        start = time.time()
        callers = [asyncio.create_task(ask(k, i)) for i in range(times) for k in keys] if action != "soon" else []    # these answer only when their wait is over
        if not callers:
            for i in range(times): await asyncio.gather(*(ask(k, i) for k in keys))
        if open_ms and open_after: await open_one()
        if sleep:
            asleep = lambda: {x["key"] for x in l.h.lines() if x["event"] == "actor_ended" and x.get("reason") == "sleep"}
            while len(asleep()) < n and time.time() < start + ms / 1000 - 12: await asyncio.sleep(0.5)
            l.h.write("facts", asleep=len(asleep()), before_due_s=round(start + ms / 1000 - time.time(), 1))
            if len(asleep()) < n: bad.append(f"C only {len(asleep())} of {n} actors sleep")
        if stop is not None: await asyncio.sleep(max(0, start + ms / 1000 + stop - time.time()))
        if hold:
            try: await asyncio.to_thread(a.p.wait, 40 if ms < 30000 else 60)
            except subprocess.TimeoutExpired: bad.append(f"C the point {hold} was not reached")
        elif sleep or stop is not None: a.fault("stop")
        died = time.time()
        if hold or sleep or stop is not None:
            b = await s("B", other[0] if other else binary, **(other[1] if other else {}))
            if back: await asyncio.sleep(back); b.fault("stop"); died = time.time(); await s("C")
        await asyncio.sleep(max(0, max(start + ms / 1000, died if back else 0) + over - time.time()))
        await asyncio.gather(*callers); await asyncio.gather(*others, return_exceptions=True)    # a server that dies takes the answer of the open call with it; its writes count
        l.h.write("watch_over", keys=keys, visited=None)
        began, wrote_ = [], times + bool(open_ms)
        for k in keys:
            if len(there := await l.sql(k, TRIGGERS, actor="probe")) != 4 and not any(w.startswith(f"C {k}: the lab's") for w in bad): bad.append(f"A3 {k}: confirmed triggers are gone: {there}")
            t = planned.tables(await l.sql(k, planned.READ, actor="probe"))
            l.h.write("planned_tables", key=k, tables=t)
            due = {j[3]: j[8] for j in t["journal"] if j[1] == "effect"}    # the row's own time is gone once the call has begun
            began += [round((j[9] - due[j[3]]) / 1e9, 2) for j in t["journal"] if j[1] == "row accepted" and j[3] in due]
            wrote = [w for _, w in t["log"]]
            if (wrote.count("before"), wrote.count("after")) != ((0, 0) if nothing and not t["calls"] else (wrote_, wrote_)) or nothing is True and (t["calls"] or wrote): bad.append(f"A3 {k}: the planned calls wrote {[w for w in wrote if w in ('before', 'after')]}")    # the program's own words, not the lab's journal
            bad += [f"A8 {k}: {r[0][:12]} ended as {r[6]}" for r in t["calls"] if r[1] == 2]
        if "LAB_LOSE" in more and not hold:    # each actor's plan was in such a commit, the server asked for the row, and with a joined end there is none
            lost, back_ = [[x for x in l.h.lines() if x["event"] == e] for e in ("reply_lost", "read_back")]
            if len(lost) != n or {x["joined"] for x in lost} != {more["FROZEN_JOIN_END"] == "1"} or len(back_) < n: bad.append(f"C {len(lost)} replies were lost and {len(back_)} rows read back, of {n}: {lost[:1]}")
        most = late if hold or sleep or stop is not None else awake
        l.h.write("facts", planned=n * times, began=len(began), began_after_due_s=sorted(began), limit_s=most)
        if began and max(began) > most: bad.append(f"T a planned call began {max(began)} s after its time")
        l.h.write("own_checks", bad=bad)
    go.limit = ms / 1000 + over + (back or 0) + 140
    return go


def stages(steps, how="stop", secs=42, wait=50, n=3, tail=45, held=(), older=None):
    """One kind of server after another, as in a deploy: each has (binary, settings). In each stage every actor gets one call with a number and one without, that wait `wait` s and so end in the next stage,
    and, if the server can plan, a planned call for then. All have to run exactly once by the end. `how`: the server before is killed (stop) or leaves in good order (drain).
    `held`: stages in which a call that is open already may stand still; the log has to name it. A call that begins there has to go on.
    `older`: the build that meets rows it cannot judge (lab/rollback.sh). Then every stage also has two short calls, which have to end where they began, and two calls that are saved as frames.
    On an older server every call that was open when it came either ends or is named in the log, and a row that is named is the same byte for byte at the end of the stage."""
    TIMED = f"{ROOT}/build/lab/servers/{'rollback' if older else 'timed'}"
    async def go(l):
        l.plan(end_s=20, planned_steps=WAITS["steps"], guard_gone=False)
        keys, bad, before, asks_ = [f"k{i}" for i in range(n)], [], None, []
        want = dict.fromkeys(keys, 0)
        async def ask(k, number, action, args, limit=wait + 40):
            q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{l.name}-{k}", "rvt-pool": l.name})
            l.h.write("asks", key=k, call=number, attempt=1, input=args)
            try: said = (await http(l.engine.port, "POST", f"/gateway/probe/action/{action}?{q}", {"args": args}, limit))[1]
            except (asyncio.TimeoutError, OSError) as e: said = None
            l.h.write("asked", key=k, call=number, attempt=1, value=said)
        servers, still = [], {}
        async def rows(k):    # what the rows are, by the number that the log gives them
            a = await l.sql(k, "SELECT number, state, step, due, ended, life, length(place), hex(seal) FROM _calls", actor="probe")
            b = await l.sql(k, "SELECT id, due, length(computer), hex(substr(computer, -40)) FROM _frozen", actor="probe")
            return {str(x[0]): x[1:] for x in a + b}
        for i, (binary, more) in enumerate(steps):
            start, name = time.time(), "ABCDEF"[i]
            s = Server(l, name, image=f"{TIMED}/probe.elf", binary=f"{TIMED}/{binary}", RIVET_ENVOY_VERSION=str(i + 1), **more)
            if how == "stop" and before: before.fault("stop")
            await s.ready()
            if how == "drain" and before: before.fault("drain"); await before.gone(30)
            for k in keys:
                await l.sql(k, "SELECT 1", actor="probe")    # the actor is on this server now
                if not i:
                    for r in planned.RECORD: await l.sql(k, r, actor="probe")
            on = {x["key"].strip('[]"').rpartition("-")[2]: x["server"] for x in l.h.lines() if x["event"] == "starting"}
            if any(on.get(k) != name for k in keys): bad.append(f"C stage {name}: the actors are on {on}")
            if binary == older: still[name] = [{k: await rows(k) for k in keys}]
            for k in keys:
                if older:
                    for c, action, args in (("s", "wait", ["5000#s-%s-%d#", True]), ("v", "wait", ["5000#v-%s-%d#"]), ("f", "hand", ["0#f-%s-%d#"]), ("g", "hand", ["0#g-%s-%d#", True])):
                        args = [args[0] % (k, i)] + [{"frozen_call": f"{c}-{k}-{i}", "frozen_reply": "value"} for _ in args[1:]]
                        asks_.append(asyncio.create_task(ask(k, f"{c}-{k}-{i}", action, args)))
                    want[k] += 2
                asks_.append(asyncio.create_task(ask(k, f"n-{k}-{i}", "wait", [f"{wait}000#n-{k}-{i}#", {"frozen_call": f"n-{k}-{i}", "frozen_reply": "value"}])))
                asks_.append(asyncio.create_task(ask(k, f"u-{k}-{i}", "wait", [f"{wait}000#u-{k}-{i}#"]))); want[k] += 2
                if binary not in ("old", "older", "before"): asks_.append(asyncio.create_task(ask(k, f"p-{k}-{i}", "soon", [f"{wait}000#p-{k}-{i}#", {"frozen_call": f"p-{k}-{i}", "frozen_reply": "value"}]))); want[k] += 1
            before = s; servers.append(s)
            await asyncio.sleep(max(0, start + (secs if i < len(steps) - 1 else secs + tail) - time.time()))
            if binary == older: still[name].append({k: await rows(k) for k in keys})
        await asyncio.gather(*asks_)
        l.h.write("watch_over", keys=keys, visited=None)
        for k in keys:
            t = planned.tables(await l.sql(k, planned.READ, actor="probe")); l.h.write("planned_tables", key=k, tables=t)
            wrote = [w for _, w in t["log"]]
            if (wrote.count("before"), wrote.count("after")) != (want[k], want[k]): bad.append(f"A3 {k}: {wrote.count('before')} calls began and {wrote.count('after')} went on, of {want[k]}")
            bad += [f"A8 {k}: {r[0][:12]} ended as {r[6]}" for r in t["calls"] if r[1] == 2]
            j, life = t["journal"], {}    # in which stage did each call end?
            ended = [(x[3] or names.get(x[2]), x[6][0]) for names in [{x[2]: x[3] for x in j if x[1] == "accepted"}] for x in j if x[1] in ("ended", "row ended")]
            l.h.write("facts", key=k, ended_on={n_[:7]: at for n_, at in ended if n_}, seals=await l.sql(k, "SELECT substr(number, 1, 7), length(seal) FROM _calls ORDER BY accepted", actor="probe"))
            if not older: continue
            hands = [w[:2] for _, w in t["log"]]
            if (hands.count("H0"), hands.count("H3")) != (2 * len(steps),) * 2: bad.append(f"A3 {k}: {hands.count('H0')} calls with frames began and {hands.count('H3')} went on, of {2 * len(steps)}")
            names = {x[2]: x[3] for x in j if x[1] == "accepted"}
            opened = {}    # where did each call come in? A planned one with the commit that plans it
            for x in j:
                if x[1] in ("accepted", "row accepted") or x[1] == "effect" and str(x[3]).startswith("due:"): opened.setdefault(x[3] or names.get(x[2]), x[6][0])
            where = {c: at for c, at in ended if c}
            for c, at in opened.items():
                if c[:2] in ("s-", "v-") and where.get(c) != at: bad.append(f"A1 the short call {c} began on {at} and ended on {where.get(c)}")
            back = {str(v): k_ for k_, v in {names[x]: x for x in names if names[x]}.items()}
            for s in servers[1:]:
                if s.name not in still: continue
                came = {c for c, at in opened.items() if ord(at) == ord(s.name) - 1 and where.get(c) != at}
                log = open(f"{l.folder}/{l.name}.{s.name}.log", errors="replace").read()
                marks = {hashlib.sha256(c.encode()).hexdigest()[:12]: c for c in opened if c}  # calls/README.md: the log never shows a number
                named = {marks.get(x, x): why for x, why in re.findall(r"one: saved call (\S+) refused: (.*)", log)} | {back[x]: why for why, x in re.findall(r"one: refused a saved call: (.*) \(number (\d+)\)", log) if x in back}
                mine = {c: named[c] for c in named if c in opened}
                l.h.write("facts", key=k, server=s.name, came=len(came), ended_there=sorted(c[:7] for c in came if where.get(c) == s.name), named={c[:7]: w[:70] for c, w in mine.items()})
                bad += [f"C {c} did not go on on {s.name}, and its log does not name it" for c in came if where.get(c) != s.name and c not in named]
                bad += [f"A8 {c} was refused on {s.name}, and it ended there" for c in mine if where.get(c) == s.name]
                first, last = (x[k] for x in still[s.name])
                ids = {c: v for v, c in back.items()}
                for c in mine:
                    row = c if c in first else ids.get(c)
                    if row in first and first[row] != last.get(row): bad.append(f"A8 the row of {c} was changed on {s.name}: {first[row]} is now {last.get(row)}")
        refused = {s.name: dict(collections.Counter(x.partition(" refused: ")[2].split(";")[0].strip() for x in open(f"{l.folder}/{l.name}.{s.name}.log", errors="replace") if " refused: " in x)) for s in servers}
        l.h.write("facts", calls=sum(want.values()), refused=refused)
        for s in servers if not older else []:
            if (s.name in held) != bool(refused[s.name]): bad.append(f"C server {s.name} {'names no call that stands still' if s.name in held else 'refused calls: ' + str(refused[s.name])}")
        l.h.write("own_checks", bad=bad)
    go.limit = len(steps) * (secs + 40) + tail + 120
    return go


# ---- what a saved call may not ask of the connection, and what RETURNING gives instead (runner/README.md, "The connection"), through Rivet's kit: lab/returning.sh
RETURNING_ = f"{ROOT}/build/lab/servers/returning"
MODES = {"saved": ("1", False), "numbered": ("1", True), "numbered-only": (None, True), "plain": (None, False)}    # DURABLE, and whether the caller gives a number
_NO = {**dict.fromkeys(("rowid", "changes", "total"), "wall.use_returning: "), **dict.fromkeys(("begin", "commit", "end", "rollback", "savepoint", "release", "undo", "keep", "point"), "wall.no_transactions: "),
       **dict.fromkeys(("keys", "defer", "query", "triggers"), "wall.no_such_setting: ")}
REFUSED = {k: "error " + v for k, v in _NO.items()} | {"version": "77", "read": "1"}
ALLOWED = dict(rowid="103", changes="3", total="2", undo="4", keep="6", point="4", keys="0", triggers="1", defer="done", version="77", read="1")    # without saving. There were 4 rows, two more are written


# ---- the commit of a write also holds the call's place at the wait after it (docs/join-wait.md). Servers: lab/joinwait.sh
JOINED = f"{ROOT}/build/lab/servers/joinwait"


def waited(l, keys, wait_ms, joins, late_ms=1500):
    """How long did each call wait? `begins` is the first thing a call does after its wait. While the server that has heard the commit goes on, not less than asked, from that reply on.
    Else not before the time in the row, and at once when it is over. For the second kind: by how much it was shorter than asked, counted from the reply, if there was one."""
    bad, live, after, short = [], [], [], []
    lines = sorted((x for x in l.h.lines() if x["writer"] == "server" and x["key"]), key=lambda x: x["mono_ns"])
    first = next((x for x in l.h.lines() if x["event"] == "fault"), {}); fault = first.get("mono_ns", 0)
    finals = {x["key"]: x["tables"]["journal"] for x in l.h.lines() if x["event"] == "final"}
    for k in keys:
        mine = [x for x in lines if json.loads(x["key"])[0] == f"{l.name}-{k}"]
        rows = [j for j in finals[k] if j[1] == "waiting"]
        if not rows:
            if any(j[1] == "accepted" for j in finals[k]): bad.append(f"A11 {k}: no wait is in the journal")
            continue    # its first write never happened
        due, w = rows[0][8], next((x for x in mine if x["event"] == "waiting"), None)
        if w and fault and w["mono_ns"] > fault and w["server"] == first["server"] and first["fault"] != "drain": w = None    # an old owner that hears of its commit after its pause
        if w and bool(w.get("joined")) != bool(joins): bad.append(f"C {k}: the wait was {'' if w.get('joined') else 'not '}in the commit of the write")
        reply = [x for x in mine if x["mono_ns"] <= (w["mono_ns"] if w else fault) and (x["event"] == "saved" or x["event"] == "loaded" and w and x["life"] == w["life"])]    # loaded: this server never had the reply, and the call asks for its wait after that
        b = next((x for x in mine if x["event"] == "begins" and x["call"] != "visit" and x["mono_ns"] > (w["mono_ns"] if w else fault)), None)
        if not b: bad.append(f"A11 {k}: nothing came after the wait"); continue
        gap = (b["wall_ns"] - reply[-1]["wall_ns"]) / 1e6 if reply else None
        lost = any(x["event"] == "reply_lost" for x in mine)
        if w and b["life"] == w["life"] and not lost:
            live.append(round(gap, 2))
            if gap < wait_ms: bad.append(f"A11 {k}: it waited {gap:.2f} ms after the reply, and {wait_ms} were asked for")
            continue
        read = [x for x in mine if x["event"] in ("loaded", "read_back") and x["mono_ns"] < b["mono_ns"]][-1]
        late = (b["wall_ns"] - max(due, read["wall_ns"])) / 1e6
        after.append([round((read["wall_ns"] - due) / 1e6), round(late, 1)])
        if b["wall_ns"] < due: bad.append(f"A11 {k}: it went on {(due - b['wall_ns']) / 1e6:.1f} ms before the time in its row")
        if late > late_ms: bad.append(f"T {k}: it went on {late:.0f} ms after its row was read and its time was over")
        if gap is not None and w and gap < wait_ms: short.append(round(wait_ms - gap, 1))
    l.h.write("facts", joins=joins, wait_ms=wait_ms, live_ms=sorted(live), read_after_due_ms_and_late_ms=sorted(after), shorter_than_asked_from_the_reply_ms=sorted(short))
    return bad


def joinwait(hold, joins, ends=0, binary="server", frame="0", wait=4000, stopped=0, n=4, delay=0, **also):
    """A call in each of `n` actors: a write, a wait, writes. The server is killed at `hold`, or while all of them wait (None), or never ("live"), or told to leave ("drain"). After `stopped` s another one goes on.
    `delay`: so many seconds more between server and engine, each way."""
    async def go(l):
        killed = hold and hold not in ("drain", "live")
        l.plan(end_s=20, expect=["a planned move"] if hold == "drain" else [] if hold else ["a call continued by another life"], guard_gone=False, reads=True)
        more = dict(FROZEN_FRAMES=frame, FROZEN_WAKE_MS="5000", LAB_BEGINS="1", FROZEN_JOIN_WAIT=str(joins), FROZEN_JOIN_END=str(ends), binary=f"{JOINED}/{binary}", image=f"{ROOT}/build/lab/{VARIANTS}/a.elf") | also
        keys = [f"k{i}" for i in range(n)]
        if delay: w = await Wire().start(l, l.engine.port); w.delay = delay; more["port"] = w.port
        a = await Server(l, "A", **more, **({"LAB_HOLD": hold} if killed else {})).ready()
        if hold == "drain": await Server(l, "B", **more).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", wait, limit=wait / 1000 + 40)) for k in keys]
        if killed: await asyncio.to_thread(a.p.wait, 30)
        else:
            for k in keys:
                if not await l.h.until("saved" if "LAB_LOSE" in also else "waiting", 25, call=f"o-{k}"): raise RuntimeError(f"{k} never waited")
            if not hold: await asyncio.sleep(0.5)
            if hold != "live": a.fault(hold or "stop")
        if hold not in ("drain", "live"):
            await asyncio.sleep(stopped)
            await Server(l, "B", **more).ready()
        over = time.time() + wait / 1000 + 35    # nobody asks for the actors: the repeating job has to
        while time.time() < over and len({x["key"] for x in l.h.lines() if x["event"] == "ended" and x["writer"] == "server"}) < n: await asyncio.sleep(0.5)
        await asyncio.sleep(6)    # a job's beat longer, for whatever might run twice
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*(l.visit(k) for k in keys)); await asyncio.sleep(2)
        await asyncio.gather(*jobs)
        await l.collect(keys)
        l.h.write("own_checks", bad=waited(l, keys, wait, joins, 1500 + 15000 * delay))
    go.limit = wait / 1000 * 2 + stopped + 170
    return go


KIT = f"{ROOT}/build/lab/compilers/{os.environ.get('LAB_KIT', '23')}/kit.elf"    # which compiler built it


def kit(hold, joins, ends=0, then=None, wait=1500, binary="server"):
    """lab/kit.blood, an ordinary program with Rivet's kit: seven writes, a wait after each but the last. Four of the waits can be in the commit of the write, two cannot (an event, the time).
    The server is killed at `hold`; the next one goes on, with the joined wait as in `then` if that is given. The rows carry the time of the machine that wrote them."""
    async def go(l):
        more = lambda j: dict(image=KIT, binary=f"{JOINED}/{binary}", FROZEN_WAKE_MS="5000", LAB_BEGINS="1", FROZEN_JOIN_WAIT=str(j), FROZEN_JOIN_END=str(ends))
        a = await Server(l, "A", **more(joins), **({"LAB_HOLD": hold} if hold else {})).ready()
        job = asyncio.create_task(l.order("k", "o-k", wait, limit=wait / 1000 * 6 + 60))
        if hold: await asyncio.to_thread(a.p.wait, 40); await Server(l, "B", **more(joins if then is None else then)).ready()
        over = time.time() + wait / 1000 * 6 + 50    # nobody asks for the actor
        ended = lambda: any(x["event"] == "ended" and x["writer"] == "server" for x in l.h.lines())
        while time.time() < over and not ended() and not (job.done() and hold == "before_commit:1:kill"): await asyncio.sleep(0.3)
        await asyncio.sleep(6)    # a beat longer, for whatever might run twice
        bad, text = [], "#o-k#"; await job; heard = [x for x in l.h.lines() if x["event"] == "heard"]
        rows = await l.sql("k", "SELECT n, name, item, sum, at FROM lines ORDER BY n"); left = await l.sql("k", "SELECT COUNT(*) FROM _frozen")
        story = " part 0=10, part 1=30, part 2=60, waited,"; total = 61 + len(text)
        right = [[1, "part 0", 0], [2, "part 1", 10], [3, "part 2", 30], [4, "packed", 60], [5, "weighed", 61], [6, "sent", total], [7, story, total]]
        none = hold == "before_commit:1:kill" and not rows
        if not none and [[r[0], r[2], r[3]] for r in rows] != right or any(r[1] != text for r in rows): bad.append(f"A8 the rows: {rows}")
        if left != [[0]]: bad.append(f"A1 {left} calls are left")
        gaps = [b[4] - a_[4] for a_, b in zip(rows, rows[1:])]
        if any(g < wait + 50 * (i == 5) - 1 for i, g in enumerate(gaps)): bad.append(f"A11 from write to write {gaps} ms, and {wait} were asked for")    # both times are cut to whole ms
        waits = [bool(x.get("joined")) for x in l.h.lines() if x["event"] == "waiting" and x["writer"] == "server" and x["key"]]
        if not hold and waits != [bool(joins) and i not in (3, 4) for i in range(6)]: bad.append(f"C in the commit of the write: {waits}")
        if not hold and (not heard or not heard[0]["ok"] or heard[0]["value"]["text"] != story + " 7 lines"): bad.append(f"A4 the caller heard {heard}")
        c = collections.Counter(x["event"] + (" joined" if x.get("joined") else "") for x in l.h.lines() if x["writer"] == "server" and x["event"] in ("saved", "waiting", "ended"))
        l.h.write("facts", hold=hold, joins=joins, ends=ends, then=then, gaps_ms=gaps, waits=waits, commits=c["saved"] + c["waiting"] + c["ended"])
        l.h.write("numbered", accepted=int(not none), bad=bad)
    go.limit = wait / 1000 * 6 + 200
    return go


def comes_back(hold, joins, ends=0, wait=20000, cut=False, frame="0"):
    """A holds still at `hold` (or is cut off from the engine while its call waits). B takes the actor over, waits for the time in the row and finishes. Then A goes on, and must not get anything done."""
    async def go(l):
        l.plan(end_s=10, expect=["split" if cut else "pause", "a call continued by another life"], reads=True)
        more = dict(FROZEN_FRAMES=frame, LAB_BEGINS="1", FROZEN_JOIN_WAIT=str(joins), FROZEN_JOIN_END=str(ends), binary=f"{JOINED}/server", image=f"{ROOT}/build/lab/{VARIANTS}/a.elf")
        w = await Wire().start(l, l.engine.port) if cut else None
        a = await Server(l, "A", LAB_PROBE="1", **more, **({"port": w.port} if cut else {"LAB_HOLD": hold})).ready()
        job = asyncio.create_task(l.order("k", "o-1", wait, limit=wait / 1000 + 60))
        if not await l.h.until("waiting" if cut else "fault", 15, server="A"): raise RuntimeError("A never reached the point")
        if cut: w.cut()
        await Server(l, "B", **more).ready()
        await l.visit("k", 90)
        if not await l.h.until("ended", wait / 1000 + 20, server="B"): raise RuntimeError("B did not finish the call")
        await asyncio.sleep(1)
        t = time.monotonic_ns()
        w.heal() if cut else a.fault("heal")
        await asyncio.sleep(14)
        await job
        await l.collect(["k"])
        lines = l.h.lines(); back = max(x["mono_ns"] for x in lines if x["event"] == "fault")
        old = collections.Counter(x["event"] for x in lines if x["writer"] == "server" and x["server"] == "A" and x["mono_ns"] > back and x["event"] in ("begins", "saving", "saved", "ended", "save_unknown", "refused", "put_to_sleep", "actor_ended"))
        l.h.write("facts", old_owner_afterwards=dict(old))
        l.h.write("own_checks", bad=waited(l, ["k"], wait, joins) + ([f"L1 the old owner got something saved: {dict(old)}"] if old["saved"] > (hold or "").startswith("after_commit") or old["ended"] else []))    # after_commit: it hears now what was committed before its pause
    go.limit = wait / 1000 * 2 + 200
    return go


COUNTING = asyncio.Lock()


def counted(joins, ends=0, numbered=False, calls=20):
    """How many commits does a call of three rounds "write, wait 150 ms" take? Counted at the border to Rivet's library, and beside it what the engine wrote. Run it alone: the engine's counters are for everybody."""
    async def go(l):
        import commits
        async with COUNTING:
            l.plan(end_s=20, guard_gone=False)
            await Server(l, "A", image=f"{JOINED}/probe.elf", binary=f"{JOINED}/server", FROZEN_JOIN_WAIT=str(joins), FROZEN_JOIN_END=str(ends), LAB_BEGINS="1").ready()
            q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{l.name}-k", "rvt-pool": l.name})
            async def one(i):
                args = [f"150#n-{i}#"] + ([{"frozen_call": f"n-{i}", "frozen_reply": "value"}] if numbered else [])
                code, b = await http(l.engine.port, "POST", f"/gateway/probe/action/rounds?{q}", {"args": args}, 30)
                if code != 200: raise RuntimeError(f"{code} {b}")
            await one("first"); await asyncio.sleep(2)
            c0, since = commits.counters(l.engine.port), time.monotonic()
            before = len(l.h.lines())
            for i in range(calls): await one(i)
            took = time.monotonic() - since; c1 = commits.counters(l.engine.port)
            mine = collections.Counter(("joined " if x.get("joined") else "") + x["event"] for x in l.h.lines()[before:] if x["writer"] == "server")
            await asyncio.sleep(took); c2 = commits.counters(l.engine.port)    # what the engine writes in the same time when nobody asks
            made = lambda a, b: round(sum(v - a.get(k, 0) for k, v in b.items() if k.startswith("depot_log_shard_disk_frames_total")), 1)
            wrote = [w for w, in await l.sql("k", "SELECT what FROM log ORDER BY rowid", actor="probe")]
            l.h.write("facts", joins=joins, ends=ends, numbered=numbered, calls=calls, events=dict(mine), commits_a_call=(mine["saved"] + mine["waiting"] + mine["ended"]) / calls, frames_a_call=made(c0, c1) / calls, idle_frames=made(c1, c2), rounds=len(wrote))
            l.h.write("numbered", accepted=1, bad=[] if len(wrote) == 3 * (calls + 1) else [f"A8 {len(wrote)} rounds were written"])
            print(l.name, {k: v for k, v in l.h.lines()[-2].items() if k in ("events", "commits_a_call", "frames_a_call", "idle_frames", "rounds")}, flush=True)
    go.limit = 400
    return go


def _asker(l, saved, numbered):
    async def ask(k, action, number, kind="", wait=0, limit=40, bare=False):
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{l.name}-{k}", "rvt-pool": l.name})
        args = [{"text": f"#{number}#", "kind": kind, "wait_ms": wait}] + ([{"frozen_call": number, "frozen_reply": "value"}] if numbered and not bare else [])
        try: b = (await http(l.engine.port, "POST", f"/gateway/waiter/action/{action}?{q}", {"args": args}, limit))[1]
        except (asyncio.TimeoutError, OSError) as e: return f"nothing: {type(e).__name__}"
        o = b.get("output") if isinstance(b, dict) else None
        if isinstance(o, dict) and "frozen_call" in o: o = o.get("value", o)
        return o["text"] if isinstance(o, dict) and "text" in o else json.dumps(o if o is not None else b)
    return ask


def connection(mode, binary="server", only=None):
    """Every kind of statement in an actor of its own, once with the error caught and once not. Beside it another call waits, and afterwards the actor takes one more."""
    saved, numbered = MODES[mode]
    async def go(l):
        bad, heard, want = [], {}, ALLOWED if mode == "plain" else REFUSED
        await Server(l, "A", image=f"{RETURNING_}/returning.elf", binary=f"{RETURNING_}/{binary}", DURABLE=saved).ready()
        ask, room = _asker(l, saved, numbered), asyncio.Semaphore(6)
        async def one(kind, action):
            k = f"{kind}-{action}"
            async with room:
                other = asyncio.create_task(ask(k, "order", f"w-{k}", wait=3000)); await asyncio.sleep(1)
                got = heard[k] = await ask(k, action, f"c-{k}", kind)
                again = await ask(k, action, f"c-{k}", kind) if numbered else None    # the same number: what is recorded
                near, later = await other, await ask(k, "order", f"z-{k}")
                said = [w for w, in await l.sql(k, "SELECT what FROM said ORDER BY id")]; goods = (await l.sql(k, "SELECT COUNT(*) FROM goods"))[0][0]
            mine, right = [w for w in said if not w.startswith("#")], want[kind]
            ok = got.startswith(right) if right.startswith("error") else got == right
            if action == "careful" and not (ok and mine == ["before", got, "after"]): bad.append(f"A8 {k}: heard {got[:150]}, wrote {mine}, wanted {right}")
            if action == "careless":
                fails, code = right.startswith("error"), right[6:].split(":")[0].partition(".")[2]
                if fails and (code not in got or mine != ["before"]) or not fails and (got != right or mine != ["before", "not reached"]): bad.append(f"A8 {k}: heard {got[:150]}, wrote {mine}, wanted {right}")
            if numbered and again != got: bad.append(f"A7 {k}: the same number again says {again[:150]}")
            if mode != "plain" and goods != 4: bad.append(f"A8 {k}: {goods} rows after a refused statement")
            if (near, later) != (f"#w-{k}#", f"#z-{k}#") or sorted(w for w in said if w.startswith("#")) != sorted(f"#{x}-{k}# {y}" for x in "wz" for y in ("before", "after")): bad.append(f"A8 {k}: the calls beside it heard {near} and {later}, wrote {said}")
        await asyncio.gather(*(one(kind, action) for kind in (only or want) for action in ("careful", "careless")))
        x = [y for y in l.h.lines() if y["event"] in ("starting", "actor_ended") and y.get("reason") != "sleep"]
        if len(x) != len(heard): bad.append(f"A8 {len(x)} starts and ends of {len(heard)} actors")
        kit = await ask("kit", "careful", "c-kit", "kit")
        l.h.write("facts", heard=heard, transaction_of_the_kit=kit); l.h.write("numbered", accepted=len(heard), bad=bad)
    go.limit = 170
    return go


def returning(mode, killed=False):
    """INSERT, UPDATE, DELETE and an upsert with RETURNING, each row as id/name/amount. `killed`: the server dies after the second one, and the next one goes on."""
    saved, numbered = MODES[mode]
    async def go(l):
        bad, ask = [], _asker(l, saved, numbered)
        new = lambda name: Server(l, name, image=f"{RETURNING_}/returning.elf", binary=f"{RETURNING_}/server", DURABLE=saved).ready()
        a = await new("A"); right = "insert 101/apple/1 102/pear/2 103/plum/3, update 101/apple/10 102/pear/20, none, delete 102/pear/20, either 103/plum/9"
        job = asyncio.create_task(ask("k", "returning", "c-k", wait=4000 if killed else 500, limit=60))
        if killed: await asyncio.sleep(2.5); a.fault("stop"); await new("B")
        got = await job
        said = []; end = time.time() + 40
        while not said and time.time() < end: said = await l.sql("k", "SELECT what FROM said"); await asyncio.sleep(0.5)
        goods = await l.sql("k", "SELECT id, name, amount FROM goods ORDER BY id")
        if said != [[right]] or not killed and got != right: bad.append(f"A8 heard {got}, wrote {said}")
        if killed and numbered and (again := await ask("k", "returning", "c-k", wait=4000)) != right: bad.append(f"A8 the same number again says {again}")
        if goods != [[100, "first", 0], [101, "apple", 10], [103, "plum", 9]]: bad.append(f"A8 the table: {goods}")
        l.h.write("facts", heard=got, wrote=said); l.h.write("numbered", accepted=1, bad=bad)
    return go


def foreign(saved, off=False):
    """A call inserts a row that breaks a foreign key. It has to fail, and nothing of it may stay. `off`: the check is switched off on the actor's connection, as a control."""
    async def go(l):
        O = f"{ROOT}/build/lab/servers/overdue"; bad, facts = [], {}
        await Server(l, "A", image=f"{O}/probe.elf", binary=f"{O}/server", DURABLE="1" if saved else None).ready()
        for k in ("plain", "numbered") if saved else ("plain",):
            q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{l.name}-{k}", "rvt-pool": l.name})
            await l.sql(k, "SELECT 1", actor="probe")
            for x in ("CREATE TABLE allowed (name TEXT PRIMARY KEY)", "DROP TABLE log",    # a line `read` refers to a name that is not there, every other line to none
                      "CREATE TABLE log (id INTEGER PRIMARY KEY, what TEXT NOT NULL, name TEXT GENERATED ALWAYS AS (CASE what WHEN 'read' THEN 'missing' END) STORED REFERENCES allowed(name))"): await l.sql(k, x, actor="probe")
            if off: await l.sql(k, "PRAGMA foreign_keys = OFF", actor="probe")
            on = await l.sql(k, "SELECT foreign_keys FROM pragma_foreign_keys", actor="probe")
            told = await http(l.engine.port, "POST", f"/gateway/probe/action/read?{q}", {"args": [f"1#f-{k}#"] + ([{"frozen_call": f"f-{k}", "frozen_reply": "value"}] if k == "numbered" else [])}, 20)
            wrote = [w for w, in await l.sql(k, "SELECT what FROM log ORDER BY id", actor="probe")]
            facts[k] = dict(on=on, wrote=wrote, answer=str(told)[:150])
            if wrote[:1] != ["before"] or len(wrote) != 2: bad.append(f"C {k}: the call wrote {wrote}")
            if "read" in wrote: bad.append(f"A8 {k}: a row that breaks a foreign key is in the table")
        l.h.write("facts", saved=saved, calls=facts); l.h.write("numbered", accepted=len(facts), bad=bad)
    return go


def first_writes(n=12):
    """`n` new actors at once, on a busy machine: each reads, then makes the lab's four triggers as its first writes. Is every write that was confirmed there afterwards, in the same life and on the next server?"""
    async def go(l):
        T = f"{ROOT}/build/lab/servers/timed"; bad, told, refused = [], {}, []
        a = await Server(l, "A", image=f"{T}/probe.elf", binary=f"{T}/server", FROZEN_PLANS="1").ready()
        look = "SELECT name FROM sqlite_master WHERE name LIKE '_lab_%'"; names = [re.search("_lab_\\w+", r)[0] for r in planned.RECORD]
        async def one(k):
            await l.sql(k, "SELECT 1", actor="probe"); told[k] = set()
            for name, r in zip(names, planned.RECORD):
                said = await l.sql(k, r, actor="probe")
                if isinstance(said, dict): refused.append([k, name, str(said)[:300]])
                else: told[k].add(name)
        async def check(when):
            for k in told:
                there = await l.sql(k, look, actor="probe")
                if isinstance(there, dict): bad.append(f"C {k}: {str(there)[:100]}"); continue
                if gone := told[k] - {x for x, in there}: bad.append(f"A3 {k}, {when}: confirmed, and not there: {sorted(gone)}")
        await asyncio.gather(*(one(f"k{i}") for i in range(n)))
        await check("in the same life"); a.fault("stop"); await Server(l, "B", image=f"{T}/probe.elf", binary=f"{T}/server", FROZEN_PLANS="1").ready(); await check("on the next server")
        l.h.write("facts", actors=len(told), confirmed=sum(map(len, told.values())), refused=refused)
        l.h.write("numbered", accepted=len(told), bad=bad)
    return go


def answered_late(how, binary="server", n=4):
    """The answer to the read of planned rows that are due comes late (LAB_LATE). `plan`: while it is on its way another call is planned, for 0.8 s later. `end`: a call that it shows as waiting has ended meanwhile.
    If the server starts that one again, its first save is refused and the table of calls is closed until the next beat of the job. The other call, which was due, then waits too."""
    O = f"{ROOT}/build/lab/servers/overdue"
    async def go(l):
        l.plan(end_s=20, planned_steps=WAITS["steps"], expect=[])
        keys, bad = [f"k{i}" for i in range(n)], []
        await Server(l, "A", image=f"{O}/probe.elf", binary=f"{O}/{binary}", FROZEN_PLANS="1", LAB_LATE=how).ready()
        for k in keys:
            await l.sql(k, "SELECT 1", actor="probe")
            for r in planned.RECORD: await l.sql(k, r, actor="probe")
        q = lambda k: urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{l.name}-{k}", "rvt-pool": l.name})
        async def ask(k, number, action, ms, limit):
            l.h.write("asks", key=k, call=number, attempt=1, input=[f"{ms}#{number}#"])
            try: said = (await http(l.engine.port, "POST", f"/gateway/probe/action/{action}?{q(k)}", {"args": [f"{ms}#{number}#"]}, limit))[1]
            except (asyncio.TimeoutError, OSError): said = None
            l.h.write("asked", key=k, call=number, attempt=1, value=said)
        async def one(k):
            other = asyncio.create_task(ask(k, f"w-{k}", "wait", 45000, 90))    # it stays open, so that no end of a call makes the server look again
            await asyncio.sleep(1)
            await ask(k, f"p-{k}", "soon", 3000, 20)
            sign, end = {"plan": "due_held", "end": "begin_held"}[how], time.time() + 15
            while not any(x["event"] == sign and x["key"].strip('[]"').endswith("-" + k) for x in l.h.lines()):
                if time.time() > end: bad.append(f"C {k}: no {sign}"); break
                await asyncio.sleep(0.02)
            await ask(k, f"q-{k}", "soon", 800 if how == "plan" else 0, 20)
            await other
        await asyncio.gather(*(one(k) for k in keys)); await asyncio.sleep(5)
        l.h.write("watch_over", keys=keys, visited=None)
        x = l.h.lines(); began, after = {"first": [], "second": []}, []
        count = lambda e, k: sum(y["event"] == e and y["key"].strip('[]"').endswith("-" + k) for y in x)
        for k in keys:
            t = planned.tables(await l.sql(k, planned.READ, actor="probe")); l.h.write("planned_tables", key=k, tables=t)
            due = {j[3]: j[8] for j in t["journal"] if j[1] == "effect"}; wall = {j[3]: j[9] for j in t["journal"] if j[1] == "row accepted"}
            for name, c in zip(began, sorted(due, key=due.get)):
                if c in wall: began[name].append(round((wall[c] - due[c]) / 1e9, 2))
            told = [y["wall_ns"] for y in x if y["event"] == "due_told_late" and y["key"].strip('[]"').endswith("-" + k)]
            if told and len(wall) == 2: after.append(round((max(wall.values()) - told[0]) / 1e9, 2))
            wrote = [w for _, w in t["log"]]
            if (len(due), wrote.count("before"), wrote.count("after")) != (2, 3, 3): bad.append(f"A3 {k}: {len(due)} plans, and the calls wrote {[w for w in wrote if w in ('before', 'after')]}")
            if (count("due_held", k), count("due_told_late", k)) != (1, 1): bad.append(f"C {k}: held {count('due_held', k)}, told late {count('due_told_late', k)}")
            if count("starting", k) != 1 or count("actor_ended", k): bad.append(f"A8 {k}: the server gave the actor up; {count('starting', k)} starts")
        l.h.write("facts", planned=2 * n, began={w: sorted(v) for w, v in began.items()}, second_after_the_late_answer_s=sorted(after))
        if how == "end" and after and max(after) > 1: bad.append(f"T the other call that was due began {max(after)} s after the late answer")
        if how == "plan" and began["second"] and max(began["second"]) > 0.5: bad.append(f"T a call that was planned during the read began {max(began['second'])} s after its time")
        l.h.write("own_checks", bad=bad)
    go.limit = 200
    return go


# ---- how long does it take to give back the actors of a server that leaves?
def give_back(n, asked=False, running=0, setup=None, wait=None, to=1, far=False, **more):
    """`n` actors with one waiting call each, on a server that is told to leave; another one is there. `asked`: every actor is asked for at that moment. `running`: so many more actors
    have a call that ends in 3 s and stay until then: do the others wait for them? `to`: so many servers are there to take them; `far`: the last of them is on the machine that connects to the port LAB_FAR (lab/far.py). To be run alone on the machine. All calls are due at the same time, long after the move."""
    setup, wait = setup or 15 + n // 40, wait or 20 + n // 25    # s
    short = 3000 + 9 * max(0, n - 100)    # ms: with 1,000 actors it takes 10 s until the last one is told to leave
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        f, seen = open(l.h.path), {}    # seen: (server, event) -> actor -> time in ms
        rest, bad = "", []
        def read():
            nonlocal rest
            parts = (rest + f.read()).split("\n"); rest = parts.pop()
            for x in map(json.loads, parts):
                if x.get("key"): seen.setdefault((x.get("server"), x["event"]), {}).setdefault(x["key"].strip('[]"').rpartition("-")[2], []).append(x["wall_ns"] / 1e6)
        async def until(ok, limit):
            end = time.time() + limit
            while time.time() < end:
                read()
                if ok(): return True
                await asyncio.sleep(0.1)
            return False
        at = lambda server, event: seen.get((server, event), {}) if server != "B" else {k: v for name in there for k, v in seen.get((name, event), {}).items()}    # "B": all that take actors
        there = "B"
        keys = [f"k{i}" for i in range(n)]
        a = await Server(l, "A", **more).ready()
        due, begun, jobs = time.time() + setup + wait, time.time(), []
        for i, k in enumerate(keys):
            jobs.append(asyncio.create_task(l.order(k, f"o-{k}", int((due - time.time()) * 1000), limit=setup + wait + 40)))
            if i % 8 == 7: await until(lambda: i - len(at("A", "waiting").keys() | at("A", "actor_ended").keys()) < 16, setup)    # not faster: the engine's storage failed for 1 actor in 20 when 64 were on their way
        await until(lambda: len(at("A", "waiting").keys() | at("A", "actor_ended").keys()) == n, max(0, begun + setup - time.time()))
        keys = [k for k in keys if k in at("A", "waiting") and k not in at("A", "actor_ended")]; asked_for, n_ = n, len(keys)    # those whose storage works
        if n_ < 0.9 * n: raise RuntimeError(f"only {n_} of {n} calls wait")
        mine = lambda d: sum(k in d for k in keys)
        ready_s = time.time() - begun
        for i in range(running): jobs.append(asyncio.create_task(l.order(f"r{i}", f"o-r{i}", short, limit=60)))
        if running and not await until(lambda: sum(k[0] == "r" for k in at("A", "waiting")) == running, short / 1000 - 0.5): bad.append("T the running calls did not start in time")
        there = "BCDE"[:to]
        other = None
        if far: import far as far_; other = await far_.Far(int(os.environ["LAB_FAR"])).machine(60)
        for name in there: await (other.server(l, name, **more) if other and name == there[-1] else Server(l, name, **more)).ready()
        t0 = l.h.write("fault", fault="drain", server="A")["wall_ns"] / 1e6; a.p.send_signal(signal.SIGTERM)
        visits = [asyncio.create_task(l.visit(k, 40, 30)) for k in keys] if asked else []
        gone = asyncio.create_task(a.gone(60))
        await until(lambda: mine(at("B", "loaded")) == n_, 40)
        await gone; left_ms = time.time() * 1000 - t0
        await asyncio.gather(*visits)
        await until(lambda: mine(at("B", "ended")) == n_, max(0, due - time.time()) + 25)
        await asyncio.gather(*jobs); read()
        def sums(d, zero=t0):
            v = sorted(d.get(k, [None])[0] - zero for k in keys if k in d)
            return dict(actors=len(v), first=round(v[0]), middle=round(v[len(v) // 2]), nine_of_ten=round(v[len(v) * 9 // 10]), last=round(v[-1])) if v else None
        steps = {"told_to_leave": at("A", "actor_aborted"), "has_left": at("A", "actor_ended"), "started_there": at("B", "starting"), "call_known_there": at("B", "loaded")}
        if asked: steps["asked_and_answered"] = at(None, "visit_answered")
        l.h.write("facts", actors=n_, wanted=asked_for, running=running, asked=asked, all_waiting_after_s=round(ready_s, 1), ms_after_the_signal={w: sums(d) for w, d in steps.items()}, process_gone_ms=round(left_ms),
                  each_ms=dict(left_to_started=sums({k: [steps["started_there"][k][0] - steps["has_left"][k][0]] for k in keys if k in steps["started_there"] and k in steps["has_left"]}, 0),
                               started_to_known=sums({k: [steps["call_known_there"][k][0] - steps["started_there"][k][0]] for k in keys if k in steps["call_known_there"] and k in steps["started_there"]}, 0)),
                  ended_after_due_ms=sums(at("B", "ended"), due * 1000))
        def spacing(d):    # between one start and the next, in ms
            v = sorted(x[0] for k, x in d.items() if k in keys)
            gaps = sorted(b - a for a, b in zip(v, v[1:]))
            return dict(starts=len(v), mean=round((v[-1] - v[0]) / max(1, len(v) - 1), 1), middle=round(gaps[len(gaps) // 2], 1)) if gaps else dict(starts=len(v))
        l.h.write("facts", ms_between_starts={"all": spacing(at("B", "starting"))} | {name: spacing(seen.get((name, "starting"), {})) for name in there})
        once = sum(sum(len(at(name, "ended").get(k, [])) for name in ("A", "B")) == 1 and sum(k in seen.get((name, "ended"), {}) for name in there) <= 1 for k in keys)
        if once != n_ or mine(steps["call_known_there"]) < n_: bad.append(f"A1 {once} of {n_} calls ended once")
        late = sums(at("B", "loaded"))
        if not late or t0 + late["last"] > due * 1000: bad.append("T the last actor was there only after its call was due")
        l.h.write("numbered", accepted=n_ + running, stranded=n_ - once, bad=bad)
    return go


# ---- the server's repeating job with planned calls (FROZEN_PLANS). The table of planned calls is the stand-in of tests/everypoint, which starts none: only the job is looked at.
#      build/lab/servers/plans: server, stored (Rivet's library with the patch), planted-line (two changes of the job at a time), planted-beat (the job does not know what is planned), old (cf6064b), probe.elf, waiter.elf
PLANS = f"{ROOT}/build/lab/servers/plans"
JOB, NEXT = "SELECT trigger_at, interval_ms FROM _rivet_schedule_events WHERE action = '_frozen'", "SELECT MIN(due) / 1000000 FROM _planned WHERE due > {} * 1000000"


async def planner(l, name="A", binary="server", port=0, folder=PLANS, **more):
    s = Server(l, name, port, image=f"{folder}/probe.elf", binary=f"{folder}/{binary}", **{"FROZEN_PLANS": "1", "LAB_PLANNED": "1"} | more)
    return await s.ready()


async def probe(l, key, action, ms, limit=60):
    code, b = await l.action(key, action, str(ms), limit, actor="probe")    # the image reads digits, not CBOR numbers
    ok = isinstance(b, dict) and "output" in b
    l.h.write("probed", key=key, action=action, ms=ms, ok=ok, value=None if ok else str(b)[:200])
    return ok


def job_lines(l, key):
    """The requests that change an actor's job, in order, with how many were open at the same time at most."""
    asked, open_, most = [], collections.Counter(), 0
    for x in l.h.lines():
        if not str(x.get("key", "")).strip('[]"').endswith(f"-{key}"): continue
        who = x["server"], x.get("life")
        if x["event"] in ("job_set", "job_remove") and not x.get("status"): asked.append(x.get("ms")); open_[who] += 1; most = max(most, open_[who])
        if x["event"] in ("arm_confirmed", "arm_failed", "job_removed") and (x.get("own") or x["event"] == "job_removed"): open_[who] -= 1
    return asked, most


def unchanged_lines(l, server="A"): return open(f"{l.folder}/{l.name}.{server}.log", errors="replace").read().count("the repeating job could not be changed")


def plan_stages(n=5, **more):
    """The job's row at every stage: a call is open; none is left; a planned call waits; a call is open meanwhile; the planned call is sooner than the usual beat; its time has come; only one far away is left."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys, bad = [f"k{i}" for i in range(n)], []
        await planner(l, **more)
        async def one(k):
            sql = lambda q: l.sql(k, q, actor="probe")
            async def want(what, ok):
                at = time.time() * 1000
                job, due = await sql(JOB), (await sql(NEXT.format(int(at))))[0][0]
                fine = len(job) == 1 and ok(job[0][0], job[0][1], due, at) if ok else not job
                l.h.write("facts", key=k, what=what, ok=bool(fine), due_in_ms=due and round(due - at), job=[[round(t - at), p] for t, p in job])
                if not fine: bad.append(f"T {k}: {what}: {job}, due {due}, now {at:.0f}")
            usual = lambda t, p, due, at: p == 15000 and at - 1500 < t <= at + 15000
            at_due = lambda t, p, due, at: due and 0 <= t - due < 1500 and p >= 5000
            async def nap(ms, *looks):    # looks: (seconds after the start, what, ok)
                start = time.time(); t = asyncio.create_task(probe(l, k, "nap", ms))
                for s, what, ok in looks: await asyncio.sleep(max(0, start + s - time.time())); await want(what, ok)
                if not await t: bad.append(f"C {k}: nap was not answered")
                await asyncio.sleep(1)
            async def beat():    # until the job has come once more, and what it changes is done
                job = await sql(JOB)
                await asyncio.sleep(max(0, job[0][0] / 1000 - time.time() if job else 0) + 2)
            await nap(4000, (2, "a call is open: the usual period", usual))
            await want("it has just ended: the job stays until it comes", usual)
            await beat(); await want("no call and nothing planned: no job", None)
            if not await probe(l, k, "soon", 30000): bad.append(f"C {k}: soon was not answered")
            due = (await sql(NEXT.format(0)))[0][0] / 1000
            await want("a call has just been planned, later than a usual beat: the usual period", usual)
            await beat(); await want("the job has come once: the next time is the planned one", at_due)
            await asyncio.sleep(max(0, due - 9 - time.time()))
            await nap(14000, (2, "a call is open and the planned one is sooner than a usual beat: the job comes at its time", at_due),
                      (11.5, "its time has come, the call is still open: the job comes within a usual beat", lambda t, p, due, at: at - 1500 < t <= at + 15000 and 5000 <= p <= 15000))
            await beat(); await want("the planned time is over and no call is left: no job", None)
            if not await probe(l, k, "plan", 6000): bad.append(f"C {k}: plan was not answered")
            await want("two are planned: the job comes at the sooner one", at_due)
            await beat(); await want("one far away is left: the longest period", lambda t, p, due, at: p == 600000 and at < t <= at + 600000)
        await asyncio.gather(*(one(k) for k in keys))
        most, said = max(job_lines(l, k)[1] for k in keys), unchanged_lines(l)
        l.h.write("facts", changes_at_once=most, could_not_be_changed=said)
        if most != 1 or said: bad.append(f"L {most} changes at once, {said} lines about a job that could not be changed")
        l.h.write("numbered", accepted=n, stranded=0, bad=bad)
    return go


def plan_killed(stage, n=8, binary="server", **more):
    """The server dies at a stage, another one is there, nobody asks: when does the engine start the actors? It knows only the alarm that it was sent."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys = [f"k{i}" for i in range(n)]
        more_ = dict(more) | ({"FROZEN_WAKE_MS": "40000"} if stage == "sooner" else {})    # so that only the planned call can be the reason to start in time
        a, due = await planner(l, binary=binary, **more_), {}
        async def one(k):
            if stage in ("open", "sooner"): asyncio.create_task(probe(l, k, "nap", 90000, 5)).add_done_callback(lambda t: t.exception()); await asyncio.sleep(0.5)
            if stage in ("waits", "sooner"): await probe(l, k, "soon", dict(waits=40000, sooner=14000)[stage])
            for _ in range(80 if stage == "waits" else 0):    # until the job has come once and has been set to the planned time
                if (await l.sql(k, JOB, actor="probe"))[0][1] != 15000: break
                await asyncio.sleep(0.3)
        await asyncio.gather(*(one(k) for k in keys)); await asyncio.sleep(1.5)
        async def look(k):
            job = await l.sql(k, JOB, actor="probe"); p = await l.sql(k, NEXT.format(0), actor="probe")
            due[k] = (p[0][0] if stage != "open" else job[0][0]) / 1000
            l.h.write("facts", key=k, job=job, due=p[0][0])
        await asyncio.gather(*(look(k) for k in keys))
        a.fault("stop"); dead = time.time()
        await planner(l, "A2", binary, **more_)
        def late():
            r = {}
            for x in l.h.lines():
                if x["event"] == "starting" and x["server"] == "A2":
                    for k in keys:
                        if x["key"].strip('[]"').endswith(f"-{k}"): r.setdefault(k, round(x["wall_ns"] / 1e9 - due[k], 1))
            return r
        while len(late()) < n and time.time() < max(due.values()) + 40: await asyncio.sleep(0.3)
        got = sorted(late().values())
        l.h.write("facts", stage=stage, started_after_due_s=got, due_after_death_s=round(min(due.values()) - dead, 1))
        l.h.write("numbered", accepted=n, stranded=n - len(got), bad=[] if len(got) == n and all(-0.5 <= t <= 6 for t in got) else [f"T started {got} s after the time that counts"])
    return go


def plan_busy(seed, n=10, binary="server", delay=0.04, busy=35, **more):
    """A slow engine and many calls that begin, plan and end close together: never two changes of the job at once, and the last one asked for is the one that is there."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False, seed=seed)
        w = await Wire().start(l, l.engine.port)
        keys, bad, calls = [f"k{i}" for i in range(n)], [], collections.Counter()
        await planner(l, binary=binary, port=w.port, **more)
        for k in keys: await l.sql(k, JOB, actor="probe")
        w.delay = delay
        end = time.time() + busy
        async def caller(k, i):
            r = random.Random(f"{seed}{k}{i}")
            while time.time() < end:
                ok = await probe(l, k, *(("soon", r.randint(6000, 20000)) if r.random() < 0.5 else ("nap", r.randint(0, 300))))
                calls[ok] += 1
                await asyncio.sleep(r.choice((0, 0, 0.1, 0.5, 1.5)))
        await asyncio.gather(*(caller(k, i) for k in keys for i in range(2)))
        await asyncio.gather(*(probe(l, k, "soon", 25000) for k in keys))
        w.delay = 0
        await asyncio.sleep(4)
        total, twice, wrong, late = 0, 0, 0, []    # late: from the time of a planned call to the first beat after it, when a table that starts them only at a beat would start it
        for k in keys:
            at = time.time() * 1000
            asked = [0]
            while asked != (now_ := job_lines(l, k)[0]):    # nothing may change while the row is read
                asked = now_; at = time.time() * 1000
                job, due = await l.sql(k, JOB, actor="probe"), (await l.sql(k, NEXT.format(int(at)), actor="probe"))[0][0]
                await asyncio.sleep(0.3)
            most = job_lines(l, k)[1]
            beats = sorted(x["wall_ns"] / 1e6 for x in l.h.lines() if x["event"] == "tick" and x["key"].strip('[]"').endswith(f"-{k}"))
            for (d,) in await l.sql(k, "SELECT due / 1000000 FROM _planned", actor="probe"): late += [b - d for b in beats if b >= d][:1]
            total += len(asked); twice += most > 1
            if most > 1: bad.append(f"L {k}: {most} changes of the job at once")
            if [p for _, p in job] != ([] if asked[-1] is None else asked[-1:]) or due and not job: wrong += 1; bad.append(f"L {k}: the job is {job}, the last one asked for was {asked[-1:]}")
            # 5 s is the shortest period, and it counts from now
            elif due and job and job[0][0] > due + 6000: wrong += 1; bad.append(f"L {k}: the job comes {job[0][0] - due} ms after the planned call")
        l.h.write("facts", calls=calls[True], failed_calls=calls[False], changes=total, actors_with_two_at_once=twice, wrong_job=wrong, could_not_be_changed=unchanged_lines(l),
                  beat_after_due_ms=dict(planned=len(late), middle=round(sorted(late)[len(late) // 2]), most=round(max(late)), over_5500=sum(x > 5500 for x in late)) if late else None)
        if calls[False] or not total: bad.append(f"C {calls[False]} calls failed, {total} changes")
        l.h.write("numbered", accepted=calls[True], stranded=0, bad=bad)
    return go


def plan_pushed(times=3, **more):
    """One call is planned in 8 s. Others are planned at bad moments: 3 s before the next one is due (a period under 5 s cannot be, so the beat goes past it) and 0.7 s after that. Does the job still come for the first?"""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys, late, bad = [f"k{i}" for i in range(5)], [], []
        await planner(l, **more)
        async def one(k):
            dues = lambda: l.sql(k, "SELECT due / 1000000 FROM _planned ORDER BY rowid", actor="probe")
            nap = asyncio.create_task(probe(l, k, "nap", 60000, 90)); await asyncio.sleep(1)
            await probe(l, k, "soon", 8000)
            first = due = (await dues())[-1][0] / 1000
            for _ in range(times):
                await asyncio.sleep(max(0, due - 3 - time.time())); await probe(l, k, "soon", 90000)
                await asyncio.sleep(max(0, due + 0.7 - time.time())); await probe(l, k, "soon", 9000)
                due = (await dues())[-1][0] / 1000
            await asyncio.sleep(max(0, due + 7 - time.time()))
            beats = [x["wall_ns"] / 1e9 - first for x in l.h.lines() if x["event"] == "tick" and x["key"].strip('[]"').endswith(f"-{k}")]
            late.append(round(min([b for b in beats if b >= 0], default=999), 1))
            l.h.write("facts", key=k, asked=job_lines(l, k)[0], beats_after_the_first_due_s=[round(b, 1) for b in beats])
            nap.cancel()
        await asyncio.gather(*(one(k) for k in keys))
        l.h.write("facts", first_beat_after_due_s=sorted(late), times=times)
        l.h.write("numbered", accepted=len(keys), stranded=0, bad=[f"T the job came {sorted(late)} s after the first planned time, at most 5 s is allowed"] if max(late) > 5.5 else [])
    return go


def plan_refused(first, count, ms=30000, n=4, **more):
    """Rivet refuses changes `first` and on of the job (a period of 1 s). The log says so, the calls are answered, and the job is right again without help, before the planned time."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys, bad = [f"k{i}" for i in range(n)], []
        await planner(l, LAB_JOB_BAD=f"{first}:{count}", **more)
        async def one(k):
            sql = lambda q: l.sql(k, q, actor="probe")
            if not await probe(l, k, "soon", ms): bad.append(f"C {k}: not answered")
            await asyncio.sleep(1)
            soon = await sql(JOB); due = (await sql(NEXT.format(0)))[0][0]
            seen = lambda j: [[round(t - due), p] for t, p in j]
            if len(soon) != 1: bad.append(f"T {k}: no job is there: {soon}")
            last = soon
            until = due / 1000 - 1
            while time.time() < until and not (len(last) == 1 and 0 <= last[0][0] - due < 1500): await asyncio.sleep(0.5); last = await sql(JOB)
            ok = len(last) == 1 and 0 <= last[0][0] - due < 1500
            l.h.write("facts", key=k, first_job=seen(soon), last_job=seen(last), asked=job_lines(l, k)[0])
            if not ok: bad.append(f"T {k}: the job never came to the planned time: {seen(last)}")
        await asyncio.gather(*(one(k) for k in keys))
        refused, said = sum(x["event"] == "arm_failed" or x["event"] == "job_set" and bool(x.get("status")) for x in l.h.lines()), unchanged_lines(l)
        l.h.write("facts", refused=refused, lines_in_the_log=said)
        if refused != n * count or said != refused: bad.append(f"T {refused} refused, expected {n * count}; the log says it {said} times")
        l.h.write("numbered", accepted=n, stranded=0, bad=bad)
    return go


def outside(binary="server", n=5, **more):
    """A caller from outside uses the name of the repeating job, with a call open and with none. It is an action that the program does not have, and nothing else happens."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        keys, bad = [f"k{i}" for i in range(n)], []
        await Server(l, "A", image=f"{PLANS}/waiter.elf", binary=f"{PLANS}/{binary}", **more).ready()
        async def one(k, i):
            job = lambda: l.sql(k, JOB)
            async def ask(when):
                before = await job(); code, b = await l.action(k, "_frozen"); known = await l.action(k, "no_such_name"); after = await job()
                l.h.write("facts", key=k, when=when, http=code, said=b, another_unknown_name=known[1], job_stays=before == after)
                strip = lambda x: str(x).replace("no_such_name", "_frozen")
                if not (code >= 400 and "output" not in b and [code, strip(b)] == [known[0], strip(known[1])]): bad.append(f"T {k}: {when}: {code} {str(b)[:120]}")
                return before, after
            await ask("no call")
            t = asyncio.create_task(l.order(k, i, 5000)); await asyncio.sleep(1.5)
            for _ in range(2):
                before, after = await ask("a call waits")
                if len(before) != 1 or before != after: bad.append(f"T {k}: the job was {before}, is {after}")
            await t
        await asyncio.gather(*(one(k, i) for i, k in enumerate(keys)))
        heard = sum(x["event"] == "heard" and x["ok"] for x in l.h.lines())
        if heard != n: bad.append(f"T {heard} of {n} calls answered")
        l.h.write("numbered", accepted=n, stranded=0, bad=bad)
    return go


# ---- the server's own repeating job, there while any saved call exists (lab/wake-up.md); `own` in the settings, `guard` in the names
def overlap(how, hold=None, seed=1, n=24, watch=32, around=(-0.02, 0.05)):
    """Two orders on each actor. The job removes itself at the first beat after the first order has ended, and the second order arrives
    about then. The server is killed at `hold`, or at a moment drawn from the seed."""
    async def go(l):
        dice, keys = random.Random(seed), [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, seed=seed, expect=[] if hold else ["a stop during a call"], guard_gone="keep" not in how, removing=bool(hold) and "remove" in hold)
        a = await Server(l, "A", **waking(how), **({"LAB_HOLD": hold} if hold else {})).ready()
        async def two(k):
            first = asyncio.create_task(l.order(k, f"o-{k}-1", 500))
            if how.startswith("own-early"):    # the job goes with the first order, while the second one waits
                await l.h.until("waiting", 15, call=f"o-{k}-1")
                await asyncio.sleep(0.2)
            else:
                x = await l.h.until("arm_confirmed", 15, key=f'["{l.name}-{k}"]')
                if not x: return await first    # the server was killed before this actor had started
                await asyncio.sleep(job_ms(how) / 1000 - (now() - x["mono_ns"]) / 1e9 + dice.uniform(*around))
            await asyncio.gather(first, l.order(k, f"o-{k}-2", 1500))
        jobs = [asyncio.create_task(two(k)) for k in keys]
        if hold: await asyncio.to_thread(a.p.wait, 30)
        else:
            if how.startswith("own-early"):
                for _ in range(400):
                    if sum(x["event"] == "job_removed" for x in l.h.lines()) >= n / 2: break
                    await asyncio.sleep(0.05)
            elif not await l.h.until("tick", 30): raise RuntimeError("the job never came")
            await asyncio.sleep(dice.uniform(0, 0.9))
            a.fault("stop")
        a2 = await Server(l, "A2", **waking(how)).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys, job_ms(how))
    return go


def alarm_slept(lose=True, n=8, quiet=45, watch=75, **more):
    """With the settings that ship: an order, then silence until the actor sleeps (30 s), then a second order whose new alarm, if it
    needs one, is lost. The server is killed while that order waits. Does the engine still hold the alarm of the first one?"""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, expect=["a stop during a call"], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        w.within = 65000
        a = await Server(l, "A", port=w.port, **more).ready()
        await asyncio.gather(*(l.order(k, f"o-{k}-1", 500) for k in keys))
        await asyncio.sleep(quiet)
        for k in keys:
            if not await l.h.until("actor_ended", 30, key=f'["{l.name}-{k}"]', reason="sleep"): raise RuntimeError("an actor did not sleep")
        w.lose = lose
        jobs = [asyncio.create_task(l.order(k, f"o-{k}-2", 2500)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 40, call=f"o-{k}-2"): raise RuntimeError("no order reached its wait")
        await asyncio.sleep(0.5)
        l.h.write("alarms_lost", count=w.lost)
        a.fault("stop")
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    go.limit = quiet + watch + 120
    return go


def slept_kill(at, stored, n=8, watch=40):
    """Actors that have had a call, have removed their job and have slept. Then new calls, and the server is killed at one of their saves. Nothing is lost on purpose."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, expect=["a stop during a call"], guard_gone=False)
        more = dict(FROZEN_WAKE_MS="5000", FROZEN_SLEEP_REMOVES_JOB="1", **({"FROZEN_ALARM_STORED": "1"} if stored else {}))
        a = await Server(l, "A", LAB_HOLD=f"{at}:kill", **more).ready()
        await asyncio.gather(*(l.order(k, f"o-{k}-1", 500) for k in keys))
        for k in keys:
            if not await l.h.until("actor_ended", 60, key=f'["{l.name}-{k}"]', reason="sleep"): raise RuntimeError("an actor did not sleep")
        jobs = [asyncio.create_task(l.order(k, f"o-{k}-2", 2500)) for k in keys]
        await asyncio.to_thread(a.p.wait, 20)
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def safe_first(how, at, n=8, watch=40):
    """New actors, whose first alarm the engine may not have, and the server kills itself the moment the `at`-th save is confirmed. With
    `watcher` the actors have no alarm of their own at all, and the watcher dies with them."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, expect=[] if "wrong" in how or "late" in how else ["a call continued by another life"], guard_gone=False)
        more = safe(how) | (dict(LAB_OWN_WAKE="off", LAB_WAKE="cronfirst:5000") if how.startswith("watcher") else {"FROZEN_WAKE_MS": "5000"})
        a = await Server(l, "A", **more, LAB_HOLD=f"after_commit:{at}:kill").ready()
        if how.startswith("watcher"): await l.sql("watch", "CREATE TABLE _watch (key TEXT PRIMARY KEY, seq INTEGER)"); await asyncio.sleep(6)
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 2500)) for k in keys]
        await asyncio.to_thread(a.p.wait, 20)
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def passed(seed, wait, n=24, watch=26):
    """New actors, all at once. The server kills itself at a confirmed save. The alarm of that actor has left the server before the save did, but
    does the engine have it? With `wait` the step waited until the engine said so."""
    async def go(l):
        dice, keys = random.Random(seed), [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, seed=seed, expect=["a call continued by another life"], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        more = {"FROZEN_WAKE_MS": "5000"} | safe("stored" if wait is True else wait)
        a = await Server(l, "A", port=w.port, **more, LAB_HOLD=f"after_commit:{dice.randint(1, n)}:kill").ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 2500)) for k in keys]
        await asyncio.to_thread(a.p.wait, 20)
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def safe_busy(how, seed, n=8, watch=30):
    """Orders come and go for 20 s on every actor, so that each registers or sets its job many times, and the server is killed in between."""
    async def go(l):
        dice, keys = random.Random(seed), [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, seed=seed, expect=["a stop during a call"], guard_gone=False)
        more = safe(how) | (dict(LAB_OWN_WAKE="off", LAB_WAKE="cronfirst:5000") if how.startswith("watcher") else {"FROZEN_WAKE_MS": "5000"})
        a = await Server(l, "A", **more).ready()
        if how.startswith("watcher"): await l.sql("watch", "CREATE TABLE _watch (key TEXT PRIMARY KEY, seq INTEGER)")
        async def caller(k):
            for i in range(12):
                await asyncio.sleep(dice.uniform(0, 2.5))
                if a.p.poll() is not None: return
                await l.order(k, f"o-{k}-{i}", int(dice.uniform(100, 1500)), limit=6)
        jobs = [asyncio.create_task(caller(k)) for k in keys]
        await asyncio.sleep(dice.uniform(11, 18))
        a.fault("stop")
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def safe_lost(n=8, how="stored", later=False):
    """The alarm never arrives. Then nothing may be saved, so nothing can be stranded, and the callers hear that. `later`: the actors have had a
    call and removed their job, and it is the new alarm that is lost."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=0, guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        more = {"FROZEN_WAKE_MS": "5000"} | safe(how)
        w.lose = not later
        a = await Server(l, "A", port=w.port, **more).ready()
        if later:
            await asyncio.gather(*(l.order(k, f"o-{k}-first", 500) for k in keys))
            for k in keys:
                if not await l.h.until("job_removed", 15, key=f'["{l.name}-{k}"]'): raise RuntimeError("a job was not removed")
            await asyncio.sleep(0.5); w.lose = True
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 2500, limit=25)) for k in keys]
        await asyncio.sleep(4)
        if w.lost < n: raise RuntimeError(f"{w.lost} alarms were lost")
        if any(x["event"] in ("saving", "saved", "waiting") and x.get("call") in {f"o-{k}" for k in keys} for x in l.h.lines()): raise RuntimeError("a call was saved without an alarm in the engine")
        a.fault("stop")
        await Server(l, "A2", **more).ready()
        await asyncio.gather(*(l.order(k, f"o-{k}-again", 500) for k in keys))    # now the alarms arrive, and the actors work
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def stored_beat(how, n=6):
    """Calls wait over several beats of their actors' jobs. A beat uses an alarm up and sets the next one: that message and everything the
    server says after it is held on the way, and the server is killed."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=45, expect=["a call continued by another life"], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        more = {"FROZEN_WAKE_MS": "5000"} | safe(how)
        a = await Server(l, "A", port=w.port, **more).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 14000)) for k in keys]
        for k in keys:
            if not await l.h.until("tick", 20, key=f'["{l.name}-{k}"]'): raise RuntimeError("the job never came")
        w.stall = lambda body: True
        if not await l.h.until("stalled", 12): raise RuntimeError("no alarm was held")
        await asyncio.sleep(1)
        a.fault("stop")
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(47)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def unanswered(answers=True, n=6):
    """The engine starts an actor at its alarm. The actor is awake, its job beats, and both messages of that beat are lost: the next alarm and
    the answer to this one. The server is killed. Does the engine repeat the alarm that nobody answered? The control: only the next alarm is
    lost, so the engine believes that all is done and has nothing left."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=34, expect=["a stop during a call"], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        a = await Server(l, "A", port=w.port, FROZEN_WAKE_MS="5000").ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 20000)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError("no order reached its wait")
        await asyncio.sleep(1)
        w.lose, w.lose_answers = True, answers
        for _ in range(200):
            if len({x["key"] for x in l.h.lines() if x["event"] == "tick"}) == n: break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.5)
        if w.lost < n or answers and w.answers < n: raise RuntimeError(f"{w.lost} alarms and {w.answers} answers were lost")
        a.fault("stop")
        await Server(l, "A2", FROZEN_WAKE_MS="5000").ready()
        await asyncio.sleep(36)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def told_time(clock):
    """The engine's time as the patched library hands it to a server whose own clock is wrong by `clock` ms."""
    async def go(l):
        l.plan(end_s=0)
        await Server(l, "A", LAB_ENGINE_TIME="1", LAB_CLOCK=str(clock)).ready()
        await l.order("k", "o-1", 9000)
        t = [x for x in l.h.lines() if x["event"] == "engine_clock"]
        if len(t) < 10 or max(abs(x["own_off_ms"] - clock) for x in t) > 5: raise RuntimeError(f"{len(t)} readings; the server's clock was not wrong as planned")
        if max(abs(x["off_ms"]) for x in t) > 50: raise RuntimeError(f"the engine's time was wrong: {[x['off_ms'] for x in t][:8]}")
        await l.collect(["k"])
    return go


def alarm_use(gaps=(5, 20, 40), n=3, last=125):
    """No fault. Orders at a steady pace, settings that ship. How many of them find no job and have to set a new one, which is the
    moment when a kill can strand them? Counted from the history: an order after a `job_removed`, or an actor's first."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        await Server(l, "A").ready()
        async def steady(k, gap):
            for i in range(int(last / gap)):
                await asyncio.gather(l.order(k, f"o-{k}-{i}", 500), asyncio.sleep(gap))
        keys = [(f"g{g}-{i}", g) for g in gaps for i in range(n)]
        await asyncio.gather(*(steady(*x) for x in keys))
        await l.collect([k for k, _ in keys])
    return go


def alarm_lost(how, lose=True, n=8, first=False):
    """The same gap as in `overlap`, without luck. The first orders are done and every job is removed. Then the messages that tell the
    engine of a new alarm are lost on the way, second orders are saved, and the server is killed while they wait. `first`: the actors
    are new, and it is their first alarm that is lost."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=30, expect=["a stop during a call"], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        a = await Server(l, "A", port=w.port, **waking(how)).ready()
        if not first: await asyncio.gather(*(l.order(k, f"o-{k}-1", 500) for k in keys))
        for k in keys if not first else []:
            if not await l.h.until("job_removed", 15, key=f'["{l.name}-{k}"]'): raise RuntimeError("a job was not removed")
        await asyncio.sleep(0.5)
        w.lose = lose
        jobs = [asyncio.create_task(l.order(k, f"o-{k}-2", 2500)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 40, call=f"o-{k}-2"): raise RuntimeError("no order reached its wait")
        await asyncio.sleep(0.5)    # far longer than the message needs
        if w.lost != (n if lose else 0): raise RuntimeError(f"{w.lost} alarms were lost")
        a.fault("stop")
        await Server(l, "A2", **waking(how)).ready()
        await asyncio.sleep(32)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys, job_ms(how))
    return go


def numbered(lose="new", first=True, watcher=True, n=8, watch=50, quiet=0, hold=None):
    """`alarm_lost` and `alarm_slept` with numbered calls and the server's own watcher (FROZEN_WATCHER). The watcher's alarm arrives; those of
    the actors are lost once the first orders are over (`first`: the actors are new). The server is killed while all calls wait, or by `hold`."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=watch - 2, expect=[], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        w.within = 65000
        more = {"FROZEN_WATCHER": str(int(watcher))} | ({} if quiet else {"FROZEN_WAKE_MS": "5000"})
        a = await Server(l, "A", port=w.port, **more, **({"LAB_HOLD": hold} if hold else {})).ready()
        if watcher:
            at = now()
            await l.numbered("warm", "w-1", 100, limit=70)
            l.h.write("warm", took_s=round((now() - at) / 1e9, 1))
            up = await l.h.until("starting", 5, key=f'["{l.name}"]')
            if not up or not await l.h.until("watcher_ready", 5): raise RuntimeError("the watcher is not ready")
            w.spare = [up["actor"].encode()]
        if not first:
            await asyncio.gather(*(l.numbered(k, f"o-{k}-1", 500) for k in keys))
            for k in keys if not quiet else []:
                if not await l.h.until("job_removed", 25, key=f'["{l.name}-{k}"]'): raise RuntimeError("a job was not removed")
        await asyncio.sleep(quiet or 0.5)
        for k in keys if quiet else []:
            if not await l.h.until("actor_ended", 30, key=f'["{l.name}-{k}"]', reason="sleep"): raise RuntimeError("an actor did not sleep")
        w.lose = bool(lose)
        jobs = [asyncio.create_task(l.numbered(k, f"o-{k}-2", 2500)) for k in keys]
        if hold: await asyncio.to_thread(a.p.wait, 20)
        else:
            end = time.time() + 15
            while len({x["call"] for x in l.h.lines() if x["event"] == "row" and x["due_ns"] and x["call"].endswith("-2")}) < n:
                if time.time() > end: raise RuntimeError("no order reached its wait")
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.5)
            a.fault("stop")
        l.h.write("alarms_lost", count=w.lost)
        if lose and not quiet and w.lost < n: raise RuntimeError(f"{w.lost} alarms were lost")
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await asyncio.sleep(3)
        await l.judge_numbered(keys)
        if watcher: l.h.write("watcher_rows", rows=await watcher_sql(l, "SELECT whom, nr, due FROM _watch"), self=await watcher_sql(l, "SELECT life, last, ready FROM _watch_self"))
    return go


def numbered_leave(n=10, after=25, watcher=False):
    """`leave` with numbered calls, whose callers ask again with their number until they have an outcome, as calls/client.mjs does."""
    async def go(l):
        dice, keys = random.Random(5), [f"k{i}" for i in range(n)]
        l.plan(end_s=after - 2, expect=[], guard_gone=False)
        a = await Server(l, "A", FROZEN_WATCHER=str(int(watcher))).ready()
        async def caller(k):
            for i in range(4): await l.numbered(k, f"o-{k}-{i}", 12000 if i == 2 and k in keys[:3] else int(dice.uniform(200, 1200)), limit=25, again=60)
        jobs = [asyncio.create_task(caller(k)) for k in keys]
        for k in keys: await l.h.until("heard", 45, key=k, ok=True)
        await Server(l, "B", FROZEN_WATCHER=str(int(watcher))).ready()
        await asyncio.sleep(1)
        a.fault("drain")
        await a.gone(after)
        await asyncio.gather(*jobs)
        l.h.write("watch_over", keys=keys, visited=None)
        await l.judge_numbered(keys, answered=True)
    return go


def numbered_pause(seconds, n=6):
    """The server stands still for `seconds` while numbered calls wait, another one takes over after 7 s, and the first one goes on. Its callers
    may hear "unknown" from it, never an outcome that is not the recorded one, and asking again gives that one."""
    async def go(l):
        keys = [f"k{i}" for i in range(n)]
        l.plan(end_s=0, expect=[], guard_gone=False)
        a = await Server(l, "A", FROZEN_WAKE_MS="5000").ready()
        jobs = [asyncio.create_task(l.numbered(k, f"o-{k}", 2500, limit=15, again=75)) for k in keys]
        for k in keys:
            if not await l.h.until("row", 15, call=f"o-{k}"): raise RuntimeError("no order was accepted")
        await asyncio.sleep(1)
        a.fault("pause")
        await Server(l, "B", FROZEN_WAKE_MS="5000").ready()
        await asyncio.sleep(seconds)
        a.fault("heal")
        await asyncio.gather(*jobs)
        l.h.write("watch_over", keys=keys, visited=None)
        await l.judge_numbered(keys, answered=True)
    return go


def deploy(how="drain", store=True, version=4, n=4, wait=25000, watch=60, images="variants", servers=None, **also):
    """Build A, then B, then C, then B again (a rollback), each on a server of its own. Every server gets orders that wait 25 s, and has to go (`how`)
    when the next one is there. All go on, on the last server, each in its own build. `version`: of the rollback; the engine gives actors to the
    highest version that is connected. Without a `store` the servers cannot get each other's images. `servers`: the server for the images a, b and c."""
    async def go(l):
        l.plan(end_s=watch - 2, limit_s=8, expect=["a planned move" if how == "drain" else "a stop during a call"], guard_gone=False, reads="FROZEN_FRAMES" in also)
        more = also | {"FROZEN_WAKE_MS": "5000"} | ({"FROZEN_IMAGES": f"{l.folder}/{l.name}.images"} if store else {})
        words, jobs, old = {}, [], None
        for build, image, v, word in (("A", "a", 1, " was number "), ("B", "b", 2, " wasB number"), ("C", "c", 3, " wasC number"), ("D", "b", version, " wasB number")):
            s = await Server(l, build, image=f"{ROOT}/build/lab/{images}/{image}.elf", RIVET_ENVOY_VERSION=str(v), **more, **({"binary": servers[image]} if servers else {})).ready()
            await asyncio.sleep(1.5)
            mine = {f"o-{build}{i}": f"{build}{i}" for i in range(n)}
            if build == "D" and version < 3: word = " wasC number"    # the engine still prefers C
            words |= dict.fromkeys(mine, word)
            jobs += [asyncio.create_task(l.order(k, c, wait)) for c, k in mine.items()]
            for c in mine:
                if not await l.h.until("waiting", 15, call=c): raise RuntimeError(f"{c} did not reach its wait")
            l.h.write("placed", build=build, on=sorted({x["server"] for x in l.h.lines() if x["event"] == "waiting" and x["call"] in mine}))
            if old:
                old.fault(how)
                if how == "drain": await old.gone(20)
            old = s
        l.h.write("builds", words=words)
        keys = [f"{b}{i}" for b in "ABCD" for i in range(n)]
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def numbered_deploy(how="drain", store=True, n=4, wait=20000, watch=45, images="variants-abc", servers=None):
    """Build A, then B, then C, and callers with call numbers who ask again until they have an outcome. Each server gets orders that wait 20 s and
    has to go when the next one is there. Every call ends once, and its caller hears the answer of the build that accepted it."""
    async def go(l):
        l.plan(end_s=0, expect=[], guard_gone=False)
        more = {"FROZEN_WAKE_MS": "5000"} | ({"FROZEN_IMAGES": f"{l.folder}/{l.name}.images"} if store else {})
        words, jobs, old = {}, [], None
        for v, (build, word) in enumerate((("A", " was number "), ("B", " wasB number"), ("C", " wasC number")), 1):
            s = await Server(l, build, image=f"{ROOT}/build/lab/{images}/{build.lower()}.elf", RIVET_ENVOY_VERSION=str(v), **more, **({"binary": servers[build.lower()]} if servers else {})).ready()
            await asyncio.sleep(1.5)
            mine = {f"o-{build}{i}": f"{build}{i}" for i in range(n)}
            words |= dict.fromkeys(mine, word)
            jobs += [asyncio.create_task(l.numbered(k, c, wait, again=watch)) for c, k in mine.items()]
            end = time.time() + 15
            while {x["call"] for x in l.h.lines() if x["event"] == "row" and x["due_ns"] and x["server"] == build} != set(mine):
                if time.time() > end: raise RuntimeError(f"the calls of {build} did not reach their wait there")
                await asyncio.sleep(0.05)
            if old:
                old.fault(how)
                if how == "drain": await old.gone(20)
            old = s
        await asyncio.sleep(watch)
        keys = [f"{b}{i}" for b in "ABC" for i in range(n)]
        l.h.write("watch_over", keys=keys, visited=True)
        await asyncio.gather(*jobs)
        await l.judge_numbered(keys, answered=True)
        said = {x["call"]: str(x["value"]) for x in l.h.lines() if x["event"] == "heard" and x["ok"]}
        wrong = [f"A4 {c}: not the answer of its build: {said.get(c, 'none')[:120]}" for c, w in words.items() if w not in said.get(c, "")]
        l.h.write("facts", own_build=len(words) - len(wrong), calls=len(words))
        if wrong: l.h.write("numbered", accepted=len(words), stranded=0, bad=wrong)
    return go


# ---- calls that are saved by a program from one compiler and continued beside a program from the other one. Programs and servers: lab/compilers.sh
CROSS = f"{ROOT}/build/lab/compilers"


def crossed(first, then, kept, numbered=False, n=4, wait=15000, away=25):
    """Calls of a program built with Blood 0.0.`first` wait, and their server is killed. The next server and its program are built with 0.0.`then`. With `kept` it finds the first program's image in the folder
    and goes on with the calls. Without, it has to leave them alone, byte for byte, name each in its log and serve new calls; the first build comes back after `away` s and ends them."""
    async def go(l):
        l.plan(end_s=20, expect=["a call continued by another life"], guard_gone=False)
        bad, keys = [], [f"k{i}" for i in range(n)]
        folder = {v: f"{l.folder}/{l.name}.images{'' if kept else v}" for v in (first, then)}
        def s(name, v, version): return Server(l, name, image=f"{CROSS}/{v}/waiter.elf", binary=f"{CROSS}/{v}/server", FROZEN_IMAGES=folder[v], FROZEN_WAKE_MS="5000", RIVET_ENVOY_VERSION=str(version)).ready()
        a = await s("A", first, 1)
        call = (lambda k, c, w: l.numbered(k, c, w, limit=15, again=150)) if numbered else (lambda k, c, w: l.order(k, c, w, limit=wait / 1000 + 60))
        jobs = [asyncio.create_task(call(k, f"o-{k}", wait)) for k in keys]
        for k in keys:
            if numbered:
                end = time.time() + 15
                while not any(x["event"] == "row" and x["due_ns"] and x["call"] == f"o-{k}" for x in l.h.lines()):
                    if time.time() > end: raise RuntimeError(f"{k} never waited")
                    await asyncio.sleep(0.05)
            elif not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError(f"{k} never waited")
        table = ("SELECT number, state, step, due, length(place), hex(place), hex(seal) FROM _calls WHERE number LIKE 'o-%'" if numbered else "SELECT id, due, length(computer), hex(computer) FROM _frozen WHERE id = (SELECT MIN(id) FROM _frozen)")
        rows = lambda: asyncio.gather(*(l.sql(k, table) for k in keys))
        await asyncio.sleep(0.5); was = await rows()
        size = sorted({x[0][4 if numbered else 2] for x in was if x})
        a.fault("stop"); b = await s("B", then, 2)
        facts = dict(saved_by=first, met_by=then, kept=kept, numbered=numbered, row_bytes=size)
        if kept: await asyncio.sleep(wait / 1000 + 25)
        else:
            await asyncio.sleep(away)
            now = await rows()    # this asks for the actors, so they are on B
            if now != was: bad.append(f"A8 rows were changed by the build that does not know their program: {sum(x != y for x, y in zip(was, now))} of {n}")
            if not numbered:    # another call of the same actor, on the new build
                for k in keys:
                    await l.order(k, f"z-{k}", 300)
                    if not any(x["event"] == "heard" and x["call"] == f"z-{k}" and x["ok"] for x in l.h.lines()): bad.append(f"A8 {k}: a new call was not served beside the one that stands still")
            await asyncio.sleep(6)
            log = open(f"{l.folder}/{l.name}.B.log", errors="replace").read(); said = collections.Counter(re.findall(r"one: (?:refused a saved call: (\w+)|saved call \S+ refused: (\w+))", log))
            facts["log_of_the_next_build"] = {"".join(k): v for k, v in said.items()}; facts["first_line"] = next((x[:200] for x in log.splitlines() if "refused" in x), None)
            if not log.count("refused") >= n: bad.append(f"C the log names {log.count('refused')} calls, and {n} stand still")
            if len(set(re.findall(r"saved call (\S+) refused" if numbered else r"refused a saved call: other_build", log))) < (n if numbered else 1): bad.append("C the log does not name each call, or not why")
            b.fault("stop"); await s("C", first, 3); await asyncio.sleep(30)
        l.h.write("facts", **facts)
        l.h.write("watch_over", keys=keys, visited=None)
        if not numbered: await asyncio.gather(*(l.visit(k) for k in keys)); await asyncio.sleep(2)
        await asyncio.gather(*jobs)
        if numbered:
            await l.judge_numbered(keys, answered=True)
            if bad: l.h.write("numbered", accepted=n, stranded=0, bad=bad)
        else: await l.collect(keys); l.h.write("own_checks", bad=bad)
    go.limit = wait / 1000 + 260
    return go


def kinds_of(rows): return sorted({r[0] for r in rows})    # 05000100: a frame; 05000000: memory; with a seal 06... (docs/frames.md)


VARIANTS = os.environ.get("LAB_FRAMES", "variants-frames")    # the folder in build/lab with three images that offer frames


def frames(hold, frames="1", n=4, wait=4000, **also):
    """Calls that are saved as frames while they wait. The server is killed at `hold`, or while all of them wait; another server with the same
    build is there and has to finish them. Nobody asks. The rows are looked at in both servers. "drain": it is told to leave instead."""
    async def go(l):
        early = hold and hold.partition(":")[0] in ("before_commit", "after_commit", "before_reply", "before_end")    # perhaps before any call was saved
        l.plan(end_s=20, expect=["a planned move"] if hold == "drain" else [] if early else ["a call continued by another life"], guard_gone=False, reads=True)
        more = dict(FROZEN_FRAMES=frames, FROZEN_WAKE_MS="5000") | also
        image, keys = f"{ROOT}/build/lab/{VARIANTS}/a.elf", [f"k{i}" for i in range(n)]
        a = await Server(l, "A", image=image, **more, **({"LAB_HOLD": hold} if hold and hold != "drain" else {})).ready()
        if hold == "drain": b = await Server(l, "B", image=image, **more).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", wait if hold != "drain" else 15000)) for k in keys]
        if hold and hold != "drain": await asyncio.to_thread(a.p.wait, 30)
        else:
            for k in keys:
                if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError(f"{k} never waited")
            seen = kinds_of([r for k in keys for r in await l.sql(k, "SELECT hex(substr(computer, 5, 4)) FROM _frozen")])
            l.h.write("kinds", seen=seen)
            if [x[2:] for x in seen] != ["000100" if frames == "1" else "000000"]: raise RuntimeError(f"rows of the kinds {seen}")
            a.fault(hold or "stop")
        if hold != "drain": await Server(l, "B", image=image, **more).ready()
        await asyncio.sleep(35)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*(l.visit(k) for k in keys)); await asyncio.sleep(3)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


def frames_other(n=4):
    """Frames of build A meet build B, which has no store of images. B must say whose they are and leave them. A comes back and finishes them."""
    async def go(l):
        l.plan(end_s=20, expect=["a stop during a call"], guard_gone=False, reads=True)
        more, keys = dict(FROZEN_FRAMES="1", FROZEN_WAKE_MS="5000"), [f"k{i}" for i in range(n)]
        image = lambda x: f"{ROOT}/build/lab/{VARIANTS}/{x}.elf"
        a = await Server(l, "A", image=image("a"), **more).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 4000)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError(f"{k} never waited")
        rows = lambda: [l.sql(k, "SELECT hex(computer) FROM _frozen") for k in keys]
        before = await asyncio.gather(*rows())
        if [x[2:] for x in kinds_of([[r[0][8:16]] for q in before for r in q])] != ["000100"]: raise RuntimeError("they are no frames")
        a.fault("stop")
        b = await Server(l, "B", image=image("b"), RIVET_ENVOY_VERSION="2", **more).ready()
        await asyncio.gather(*(l.visit(k, 60) for k in keys))
        await asyncio.sleep(10)
        after = await asyncio.gather(*rows())
        said = [x.strip() for x in open(f"{l.folder}/{l.name}.B.log") if "build" in x or "image" in x]
        l.h.write("facts", untouched=before == after, said=said[-3:])
        if before != after: raise RuntimeError("build B changed the rows")
        b.fault("stop")
        await Server(l, "A2", image=image("a"), RIVET_ENVOY_VERSION="3", **more).ready()
        await asyncio.sleep(35)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        await l.collect(keys)
    return go


OLD = os.environ.get("LAB_OLD", "")    # a server from before the frames were bound to their request (5e8fd5b), and beside it a.elf, a build of that time


async def ended_damaged(l, keys, server):
    """Each call has ended once as `wall.damaged`, `frame`; nothing of it is left, nothing was saved for it by `server`, and its last step was never done."""
    bad = []
    for k in keys:
        why = await l.sql(k, "SELECT code, message FROM _frozen_failed")
        left, done = (await l.sql(k, "SELECT (SELECT COUNT(*) FROM _frozen), (SELECT COUNT(*) FROM finished)"))[0]
        if why != [["wall.damaged", "frame"]] or left or done: bad.append(f"T {k}: recorded {why}, {left} saved, {done} finished")
    x = [x for x in l.h.lines() if x.get("server") == server]
    sent = [e["event"] for e in x if e["event"] in ("saving", "broadcast") and any(f"-{k}\"" in e["key"] for k in keys)]
    if sent: bad.append(f"T {server} went on: {sent}")
    ends = sum(e["event"] == "ended" for e in x)
    l.h.write("facts", damaged=len(keys) - len(bad), of=len(keys), ends_on_it=ends, sent=len(sent))
    if ends != len(keys): bad.append(f"T {ends} ends for {len(keys)} calls")
    return bad


def frames_before(frames="1", newer=True, n=4):
    """Calls saved by the server and the image of before the commit. A new server with a new build gets that image from the store and has to continue the calls.
    The old image fetches its answer without naming the request, so a frame has to end as damaged; saved as memory the call goes on. `newer`: False is the control, the old server."""
    async def go(l):
        dead = frames == "1" and newer
        l.plan(end_s=20, expect=["a stop during a call"], guard_gone=False, reads=True)
        more = dict(FROZEN_FRAMES=frames, FROZEN_WAKE_MS="5000", FROZEN_IMAGES=f"{l.folder}/{l.name}.images")
        keys, new = [f"k{i}" for i in range(n)], f"{ROOT}/build/lab/{VARIANTS}/a.elf"
        a = await Server(l, "A", image=OLD + "/a.elf", binary=OLD + "/server", **more).ready()
        jobs = [asyncio.create_task(l.order(k, f"o-{k}", 4000)) for k in keys]
        for k in keys:
            if not await l.h.until("waiting", 15, call=f"o-{k}"): raise RuntimeError(f"{k} never waited")
        seen = kinds_of([r for k in keys for r in await l.sql(k, "SELECT hex(substr(computer, 5, 4)) FROM _frozen")])
        l.h.write("kinds", seen=seen)
        if [x[2:] for x in seen] != ["000100" if frames == "1" else "000000"]: raise RuntimeError(f"rows of the kinds {seen}")
        a.fault("stop")
        await Server(l, "B", image=new, RIVET_ENVOY_VERSION="2", **({} if newer else {"binary": OLD + "/server"}), **more).ready()
        await asyncio.sleep(35)
        l.h.write("watch_over", keys=keys, visited=None)
        await asyncio.gather(*jobs)
        if dead:
            bad = await ended_damaged(l, keys, "B")
            await asyncio.gather(*(l.order(k, f"o-{k}-2", 500) for k in keys))    # the actor is not harmed
            fine = sum(x["event"] == "heard" and x["ok"] and x["call"].endswith("-2") for x in l.h.lines())
            if fine != n: bad.append(f"T only {fine} of {n} new calls were answered")
            l.h.write("numbered", accepted=n, stranded=0, bad=bad)
        else: await l.collect(keys)
    return go


def frames_old_way(n=4):
    """A program that is linked today and fetches its answer without saying to which request. Its call ends as damaged, its caller hears that, the server goes on."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        more, keys = dict(FROZEN_FRAMES="1", FROZEN_WAKE_MS="5000"), [f"k{i}" for i in range(n)]
        a = await Server(l, "A", image=f"{ROOT}/build/lab/{VARIANTS}/oldway.elf", **more).ready()
        await asyncio.gather(*(l.order(k, f"o-{k}", 500) for k in keys))
        await asyncio.sleep(1)
        bad, x = [], l.h.lines()
        told = [str(e["value"]) for e in x if e["event"] == "heard" and not e["ok"] and "damaged" in str(e["value"])]
        if len(told) != n: bad.append(f"T {len(told)} of {n} callers heard it: {[str(e['value'])[:90] for e in x if e['event'] == 'heard']}")
        for k in keys:
            why = await l.sql(k, "SELECT code, message FROM _frozen_failed")
            left, done = (await l.sql(k, "SELECT (SELECT COUNT(*) FROM _frozen), (SELECT COUNT(*) FROM finished)"))[0]
            if why != [["wall.damaged", "frame"]] or left or done: bad.append(f"T {k}: recorded {why}, {left} saved, {done} finished")
        l.h.write("facts", heard=told[:1], server_lives=a.p.poll() is None)
        l.h.write("numbered", accepted=n, stranded=0, bad=bad)
    return go


def big():
    """How large may a value and a transaction be, and how long does it take to read one back? Measured, not judged. Cold: the actor slept and its
    server is new; colder: the engine is new as well (its memory is empty; the files may still be in the Mac's)."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        s = await Server(l, "A").ready()
        async def ask(key, what, arg="", **note):
            at = now()
            try: code, b = await l.action(key, "lab_" + what, arg, 60)
            except (asyncio.TimeoutError, OSError) as e: code, b = 0, type(e).__name__
            try: b = json.loads(b["output"])
            except Exception: b = {"code": str(b)[:200]}
            l.h.write("big", what=what, size=arg, http=code, whole_ms=round((now() - at) / 1e6, 1), **note, **b)
            return b
        MB = 1 << 20
        for size, parts in ((700000, 1), (25 * MB, 1), (8 * MB, 8), (127 * MB, 1), (128 * MB, 1)):
            k = f"s{size}x{parts}"
            await ask(k, "put", f"PUT:{size},{parts};;", mb=round(size * parts / MB, 2)); await ask(k, "get", mb=round(size * parts / MB, 2))
        keys = [f"image{i}" for i in range(8)]
        small = [f"small{i}" for i in range(8)]    # the control: what a start costs without a large value
        for k in keys: await ask(k, "put", "PUT:700000,1;;", kind="write")
        for k in small: await ask(k, "put", "PUT:100,1;;", kind="write small")
        for k in keys: await ask(k, "get", kind="warm")
        s.fault("stop"); s = await Server(l, "A2").ready(); await asyncio.sleep(9)
        for k, s1 in zip(keys, small): await ask(k, "get", kind="new server"); await ask(s1, "get", kind="new server, small"); await ask(k, "get", kind="new server, again")
        s.fault("stop")
        if [x for x in l.engine.labs if x is not l]: raise RuntimeError("run it alone: it restarts the engine")
        await asyncio.to_thread(l.engine.restart); await l.engine.healthy()
        await Server(l, "A3").ready()
        await ask("wake", "get", kind="first after the engine")
        for k, s1 in zip(keys, small): await ask(k, "get", kind="new engine"); await ask(s1, "get", kind="new engine, small")
        l.h.write("numbered", accepted=1, stranded=0, bad=[])
    return go


def steer():
    """Can an actor be bound to a kind of machine? By pool: created in the pool `x`, asked for under the pool `y`, its server killed, `y` still
    there. By name: a server that does not have an actor's name, beside one that has it."""
    async def go(l):
        l.plan(end_s=0, guard_gone=False)
        bad, where = [], lambda key: [x["server"] for x in l.h.lines() if x["event"] == "starting" and x["key"] == f'["{l.name}-{key}"]']
        async def ask(key, pool, limit=8):
            try: return str(await l.action(key, "lab_sql", "SQL:SELECT 1;;", limit, pool=pool))[:120]
            except (asyncio.TimeoutError, OSError) as e: return type(e).__name__
        x = await Server(l, "X", pool=l.name + "-x").ready(); await Server(l, "Y", pool=l.name + "-y").ready()
        keys = [f"x{i}" for i in range(6)]
        await asyncio.gather(*(ask(k, l.name + "-x") for k in keys))
        l.h.write("steer", what="created in x", on=sorted({s for k in keys for s in where(k)}))
        await asyncio.gather(*(ask(k, l.name + "-y") for k in keys))
        l.h.write("steer", what="then asked for under y, awake", on=sorted({s for k in keys for s in where(k)}))
        for k in ("s-name", "s-id"): await ask(k, l.name + "-x")
        for k in ("s-name", "s-id"):
            if not await l.h.until("actor_ended", 70, key=f'["{l.name}-{k}"]', reason="sleep"): raise RuntimeError("an actor did not sleep")
        await asyncio.sleep(1)
        me = next(l1["actor"] for l1 in l.h.lines() if l1["event"] == "starting" and l1["key"].endswith('s-id"]'))
        await ask("s-name", l.name + "-y"); await http(l.engine.port, "POST", f"/gateway/{me}/action/lab_sql", {"args": ["SQL:SELECT 1;;"]})
        l.h.write("steer", what="asleep, asked for by key under y", on=where("s-name")); l.h.write("steer", what="asleep, asked for by ID", on=where("s-id"))
        if where("s-name") != ["X", "Y"] or where("s-id") != ["X", "X"]: bad.append("A1 asleep: not as described")
        keys = [f"w{i}" for i in range(6)]    # awake when their server dies
        await asyncio.gather(*(ask(k, l.name + "-x") for k in keys))
        x.fault("stop"); at = now()
        said = await asyncio.gather(*(ask(k, l.name + "-y", 60) for k in keys))
        l.h.write("steer", what="server of x killed, asked for under y", on=sorted({s for k in keys for s in where(k)}), after_s=round((now() - at) / 1e9, 1), said=sorted(set(said)))
        if {s for k in keys for s in where(k)} != {"X"}: bad.append("A1 an actor of pool x ran in pool y")
        await Server(l, "X2", pool=l.name + "-x").ready()
        l.h.write("steer", what="a new server in x", said=await ask("w0", l.name + "-x", 40), on=where("w0"))
        await Server(l, "P", pool=l.name + "-p", LAB_ONLY="counter").ready(); await Server(l, "Q", pool=l.name + "-p").ready()
        await asyncio.sleep(1)
        keys = [f"p{i}" for i in range(16)]
        await asyncio.gather(*(ask(k, l.name + "-p") for k in keys)); on = collections.Counter(s for k in keys for s in where(k))
        l.h.write("steer", what="one pool, P does not have the name", on=on)
        if set(on) != {"Q"}: bad.append(f"A1 by name: {on}")
        await Server(l, "R", pool=l.name + "-r").ready(); await Server(l, "S", pool=l.name + "-r").ready()
        await asyncio.sleep(1)
        keys = [f"r{i}" for i in range(16)]
        await asyncio.gather(*(ask(k, l.name + "-r") for k in keys)); on = collections.Counter(s for k in keys for s in where(k))
        l.h.write("steer", what="control: both have it", on=on)
        if len(on) != 2: bad.append(f"A1 the control did not spread: {on}")
        l.h.write("numbered", accepted=1, stranded=0, bad=bad)
    return go


async def watcher_sql(l, q):
    code, b = await http(l.engine.port, "POST", f"/gateway/_frozen_watcher/action/lab_sql?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={l.name}&rvt-pool={l.name}", {"args": ["SQL:" + q + ";;"]})
    return b.get("output") if isinstance(b, dict) else b


def proof(after=None, stall=None, sent_away=False, snap=None, watch=50):
    """Is it true that the engine has the watcher's alarm once the watcher says so? A stranger's request starts the watcher. The server is
    killed `after` so many ms from the moment when its job is confirmed, or, without `after`, in the moment when "ready" is stored. Nobody
    asks any more. If "ready" is stored, the engine has to start the watcher on the next server by itself.
    `stall`: the alarm and everything that the server says after it is held on the way and gets lost with the server. 1: its first alarm. 2: the
    first has arrived and has started the watcher again, so it is used up, and the one of this second life is held.
    `sent_away`: the engine meanwhile sends the actor away by itself, which also puts it to sleep.
    `snap`: the connection breaks with what was held; the server connects again and is killed so many ms later."""
    async def go(l):
        l.plan(end_s=0, expect=[], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        me, more = f'["{l.name}"]', {"FROZEN_WATCHER": "1", "FROZEN_WAKE_MS": "5000"}
        a = await Server(l, "A", port=w.port, **more, **({"LAB_HOLD": "watcher_ready:1:kill"} if after is None else {})).ready()
        path = f"/gateway/_frozen_watcher/action/_store?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={l.name}&rvt-pool={l.name}"
        lives = lambda: [x for x in l.h.lines() if x["event"] == "starting" and x["key"] == me]
        if stall: w.stall = lambda body: len(lives()) >= stall and lives()[0]["actor"].encode() in body
        knock = asyncio.create_task(http(l.engine.port, "POST", path, {"args": ["nobody", 30000]}, 6))
        up = await l.h.until("starting", 15, key=me)
        if not up: raise RuntimeError("the watcher did not start")
        await asyncio.gather(knock, return_exceptions=True)    # answered with an error
        if not await l.h.until("arm_confirmed", 15, key=me): raise RuntimeError("the watcher did not set its job")
        if stall and not await l.h.until("stalled", 12): raise RuntimeError("no alarm was held")
        if sent_away: l.h.write("reschedule", answer=await http(l.engine.port, "POST", f"/actors/{up['actor']}/reschedule?namespace=default", {})); await asyncio.sleep(1)
        if snap is not None:
            n = len([x for x in l.h.lines() if x["event"] == "greeted"])
            w.snap()
            for _ in range(500):
                if len([x for x in l.h.lines() if x["event"] == "greeted"]) > n: break
                await asyncio.sleep(0.01)
            else: raise RuntimeError("the server did not connect again")
            await asyncio.sleep(snap / 1000)
        if after is None: await asyncio.to_thread(a.p.wait, 40)
        else: await asyncio.sleep(after / 1000); a.fault("stop")
        said = [x for x in l.h.lines() if x["event"] == "watcher_ready" and not x["status"]]
        await Server(l, "A2", **more).ready()
        await asyncio.sleep(watch)
        alone = any(x["event"] == "starting" and x["server"] == "A2" and x["key"] == me for x in l.h.lines())
        ready = json.loads(await watcher_sql(l, "SELECT ready FROM _watch_self") or "[]")
        stored = bool(said) or not alone and bool(ready and ready[0][0])    # a life that started by itself says "ready" anew, so its row proves nothing
        l.h.write("facts", ready_said=bool(said), ready_stored=ready, started_by_itself=alone, put_to_sleep=sum(x["event"] == "put_to_sleep" and x["server"] == "A" for x in l.h.lines()), held=len(w.after))
        l.h.write("numbered", accepted=1, stranded=int(stored and not alone), bad=["A1 the watcher is ready and the engine has no alarm of it"] if stored and not alone else [])
    return go


def proof_call(after, watch=30):
    """The promise as a whole: the first server is killed while the watcher gets ready, its alarm on the way. On the next server a call is
    accepted, that server is killed at once, and nobody asks. The call has to end."""
    async def go(l):
        l.plan(end_s=watch - 2, expect=[], guard_gone=False)
        w = await Wire().start(l, l.engine.port, frames=True)
        me, more = f'["{l.name}"]', {"FROZEN_WATCHER": "1", "FROZEN_WAKE_MS": "5000"}
        a = await Server(l, "A", port=w.port, **more).ready()
        w.stall = lambda body: any(x["event"] == "starting" and x["key"] == me and x["actor"].encode() in body for x in l.h.lines())
        first = asyncio.create_task(l.numbered("k0", "o-k0", 1000, limit=4))
        up = await l.h.until("starting", 15, key=me)
        if not up: raise RuntimeError("the watcher did not start")
        if not await l.h.until("arm_confirmed", 15, key=me): raise RuntimeError("the watcher did not set its job")
        await asyncio.sleep(after / 1000)
        a.fault("stop")
        b = await Server(l, "A2", **more).ready()
        call = asyncio.create_task(l.numbered("k1", "o-k1", 6000, limit=60))
        if not await l.h.until("row", 60, call="o-k1"): raise RuntimeError("the call was not accepted")
        await asyncio.sleep(0.02)
        b.fault("stop")
        await Server(l, "A3", **more).ready()
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=["k1"], visited=None)
        await asyncio.gather(first, call)
        await l.judge_numbered(["k1"])
    return go


def asks(who=None, hold=None, n=4, wait=1500, watch=45, deadline=0, on="1", needed=0):
    """Calls that ask calls of other actors: n buyers on server A, two waiters on server B, all requests over the engine's gateway. The server
    `who` is killed at `hold` (told-A, told-B: it lives, and the engine is told that it is dead); without `hold` in the moment when all requests are out ("both": both servers). A third server is there afterwards.
    Every caller hears one outcome, and every order was done once at the buyer and once at the waiter. `needed`: then the waiters are
    given another call every few seconds for so long, until every kept answer has been thanked for: does the receiver's own question bring that about? The server
    has to be built with a short NEEDED_AFTER_MS, since ten minutes are too long for a test."""
    async def go(l):
        l.plan(end_s=0, expect=[], guard_gone=False)
        more = {"FROZEN_ASKS": on, "FROZEN_WAKE_MS": "5000"}
        held = lambda x: {"LAB_HOLD": hold} if hold and who == x else {}
        buyers, waiters = [f"b{i}" for i in range(n)], ["w0", "w1"]
        a = await Server(l, "A", **more, **held("A")).ready()
        for k in buyers: await l.sql(k, "SELECT 1", actor="buyer")
        name = {x["key"] for x in (await a.envoy())["nodes"]}
        b = await Server(l, "B", **more, **held("B")).ready()
        name = {"A": name, "B": {x["key"] for x in (await b.envoy())["nodes"]} - name}
        await asyncio.sleep(3)
        for k in waiters: await l.sql(k, "SELECT 1")
        on_ = lambda k: [x["server"] for x in l.h.lines() if x["event"] == "starting" and x["key"] == f'["{l.name}-{k}"]']
        if {s for k in buyers for s in on_(k)} != {"A"} or {s for k in waiters for s in on_(k)} != {"B"}: raise RuntimeError("the actors are not where they should be")
        async def caller(k, i):
            args, end = [{"text": f"#o-{k}#", "wait_ms": wait, "key": f"{l.name}-{waiters[i % 2]}", "deadline_ms": deadline}, {"frozen_call": f"o-{k}", "frozen_reply": "value"}], time.time() + watch
            q = f"/gateway/buyer/action/buy?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={l.name}-{k}&rvt-pool={l.name}"
            l.h.write("sent", key=k, call=f"o-{k}", action="buy", input=args)
            while time.time() < end:
                try:
                    code, x = await http(l.engine.port, "POST", q, {"args": args}, 20)
                    o = x.get("output") if isinstance(x, dict) else None
                    l.h.write("heard", key=k, call=f"o-{k}", ok=isinstance(o, dict) and o.get("frozen_call") == "answered", http=code, value=x)
                    if isinstance(o, dict) and o.get("frozen_call") in ("answered", "failed"): return o
                except (asyncio.TimeoutError, OSError) as e: l.h.write("gave_up", key=k, call=f"o-{k}", why=type(e).__name__)
                await asyncio.sleep(0.3)
        jobs = [asyncio.create_task(caller(k, i)) for i, k in enumerate(buyers)]
        victims = {"A": [a], "B": [b], "both": [a, b], None: [], "told-A": [a], "told-B": [b]}[who]
        if hold: await asyncio.to_thread(victims[0].p.wait, 40)
        elif victims:
            end = time.time() + 20
            while len({x["call"] for x in l.h.lines() if x["event"] == "row" and x["server"] == "B" and x["call"].startswith("ask:") and x["due_ns"]}) < n:
                if time.time() > end: raise RuntimeError("not all orders reached their wait")
                await asyncio.sleep(0.02)
            for v in victims:
                if not who.startswith("told"): v.fault("stop"); continue
                await Server(l, "C", **more).ready()
                await notice.gone(l.engine.port, *name[who[-1]], a.pool, token=lab.TOKEN); l.h.write("told", wrongly=True)
        if victims and not who.startswith("told"): await Server(l, "C", **more).ready()
        got = await asyncio.gather(*jobs)
        await asyncio.sleep(3 if not deadline else wait / 1000 + 2)
        if needed:
            state = lambda: asyncio.gather(*(l.sql(k, "SELECT state FROM _calls WHERE number LIKE 'ask:%'") for k in waiters))
            first, at = [r[0] for q in await state() for r in q], time.time()
            while {r[0] for q in await state() for r in q} != {3} and time.time() < at + needed:    # the receiver looks when a call arrives or it starts, at most once a minute
                await asyncio.gather(*(l.numbered(k, f"poke-{k}-{round(time.time())}", 100) for k in waiters)); await asyncio.sleep(8)
            last = [r[0] for q in await state() for r in q]
            l.h.write("facts", states_before=first, states_after=last, after_s=round(time.time() - at), questions=sum(x["event"] == "asked" and x["action"] == "_needed" for x in l.h.lines()))
            if set(first) == {3}: raise RuntimeError("no answer was left without thanks")
        l.h.write("watch_over", keys=[], visited=None)
        bad, done = [], [r[0] for k in waiters for r in await l.sql(k, "SELECT name FROM finished")]
        begun = [r[0] for k in waiters for r in await l.sql(k, "SELECT name FROM started")]
        kept, places = [], []
        for k in waiters: kept += [r[0] for r in await l.sql(k, "SELECT state FROM _calls WHERE number LIKE 'ask:%'")]
        if needed and set(kept) != {"3"} and set(kept) != {3}: bad.append(f"A20 kept answers {kept}")
        for i, k in enumerate(buyers):
            one = lambda rows, x: sum(r.startswith(x) for r in rows)
            mine = [r[0] for r in await l.sql(k, "SELECT name FROM finished", actor="buyer")], [r[0] for r in await l.sql(k, "SELECT name FROM started", actor="buyer")]
            places += [r for r in await l.sql(k, "SELECT number, hex(place), hex(answer) FROM _calls", actor="buyer")]
            order, o = f"for #o-{k}#", got[i]
            said = o["value"]["text"] if o and o["frozen_call"] == "answered" else None
            want = "call.deadline" if deadline else "wall.not_offered" if on == "0" else f"order {order} was number"
            if not said: bad.append(f"A4 o-{k}: its caller never heard the outcome: {str(o)[:150]}"); continue
            if not said.startswith(want): bad.append(f"A4 o-{k}: heard {said}")
            if len(mine[0]) != 1 or mine[0][0] != f"#o-{k}#: {said}" or mine[1] != [f"#o-{k}#"]: bad.append(f"A3 o-{k}: at the buyer {mine}")
            times = 0 if on == "0" else 1
            if begun.count(order) != times or done.count(order) != times: bad.append(f"A3 o-{k}: the order was begun {begun.count(order)} and done {done.count(order)} times")
        text = json.dumps(places) + "".join(open(f"{l.folder}/{f}", errors="replace").read() for f in os.listdir(l.folder) if f.startswith(l.name + ".") and f.endswith((".log", ".jsonl")))
        for name, secret in (("token", lab.TOKEN), ("key", lab.KEY)):
            if secret in text or secret.encode().hex().upper() in text: bad.append(f"A4 the {name} is in a row or a log")
        l.h.write("facts", kept_answers=collections.Counter(map(str, kept)), attempts=sum(x["event"] == "asked" for x in l.h.lines()))
        l.h.write("numbered", accepted=n, stranded=0, bad=bad)
    return go


def route():
    """No fault to find: what the gateway does with requests from server to actor. Written down as `probe_route`, not judged."""
    async def go(l):
        l.plan(end_s=0, expect=[], guard_gone=False)
        a = await Server(l, "A", FROZEN_WATCHER="1").ready()
        async def ask(what, path, args, limit=25, token=None):
            at = now()
            try: code, b = await http(l.engine.port, "POST", path, {"args": args}, limit)
            except (asyncio.TimeoutError, OSError) as e: code, b = 0, type(e).__name__
            l.h.write("probe_route", what=what, http=code, said=str(b)[:300], ms=round((now() - at) / 1e6, 1))
        watch = lambda action: f"/gateway/_frozen_watcher/action/{action}?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={l.name}&rvt-pool={l.name}"
        await ask("the watcher, first request of all", watch("_store"), ["nobody", 30000])
        await l.numbered("k", "o-1", 100, limit=70)
        me = (await l.h.until("starting", 5, key=f'["{l.name}-k"]'))["actor"]
        await ask("an actor by ID, awake", f"/gateway/{me}/action/_visit", [1])
        await asyncio.gather(*(ask("many at once", f"/gateway/{me}/action/_visit", [i]) for i in range(1, 101)))
        if not await l.h.until("actor_ended", 75, key=f'["{l.name}-k"]', reason="sleep"): raise RuntimeError("the actor did not sleep")
        await asyncio.sleep(1)
        await ask("an actor by ID, asleep", f"/gateway/{me}/action/_visit", [1])
        await ask("an ID that nobody has", f"/gateway/{me[:4]}{'0000' if me[4:8] != '0000' else '1111'}{me[8:]}/action/_visit", [1])
        a.fault("stop")
        await ask("an actor whose server was just killed", f"/gateway/{me}/action/_visit", [1], 40)
        await Server(l, "A2", FROZEN_WATCHER="1").ready()
        await ask("the same, with a new server", f"/gateway/{me}/action/_visit", [1], 40)
        # a row whose actor is gone: is it ever dropped? And may anybody who reaches the gateway write and remove rows?
        await ask("anybody stores an actor that does not exist", watch("_store"), [me[:4] + "0000" + me[8:], 1000])
        await asyncio.sleep(26)
        l.h.write("watcher_rows", rows=await watcher_sql(l, "SELECT whom, nr FROM _watch"))
        rows = json.loads((await watcher_sql(l, "SELECT whom, nr FROM _watch")) or "[]")
        for r in rows: await ask("anybody removes a row", watch("_remove"), r)
        await asyncio.sleep(1)
        l.h.write("watcher_rows", rows=await watcher_sql(l, "SELECT whom, nr FROM _watch"))
        l.h.write("watch_over", keys=["k"], visited=None)
        await l.judge_numbered(["k"])
    return go


def idle(how, watch=100):
    """One order, nothing fails, and then nobody asks for anything. How often is the actor woken for nothing?"""
    async def go(l):
        l.plan(end_s=0, guard_gone=bool(how) and how.startswith("own:"))
        await Server(l, "A", **waking(how)).ready()
        await l.order("k", "o-1", 500)
        await asyncio.sleep(watch)
        l.h.write("watch_over", keys=["k"], visited=None)
        await l.collect(["k"], job_ms(how) if how and how.startswith("own") else 0)
    return go


def long_wait(how, wait=75):
    """A call waits a long time and its server dies early. What does the job cost until the wait ends, and how late does it end?"""
    async def go(l):
        l.plan(end_s=wait + 20, expect=["a stop during a call"], guard_gone=True)
        a = await Server(l, "A", **waking(how)).ready()
        job = asyncio.create_task(l.order("k", "o-1", wait * 1000))
        if not await l.h.until("waiting", 15, call="o-1"): raise RuntimeError("the order never waited")
        a.fault("stop")
        await Server(l, "A2", **waking(how)).ready()
        await asyncio.sleep(wait + 25)
        l.h.write("watch_over", keys=["k"], visited=None)
        await job
        await l.collect(["k"], job_ms(how))
    return go


FAST = dict(node_lost_threshold=7000, actor_stop_threshold=7000)    # start-engine.sh uses 7000 too
ACK = dict(alarm_ack_timeout_ms=10000)
LOW = dict(node_lost_threshold=1000, actor_stop_threshold=1000, node_update_ping_interval=300, node_index_flush_interval=300, actor_stop_resend_ms=200, gateway_start_poll_after_ms=100, gateway_start_poll_interval_ms=100)
QUICK = dict(actor_stop_resend_ms=200, gateway_start_poll_after_ms=100, gateway_start_poll_interval_ms=100)
PORT = int(os.environ.get("LAB_PORT", 27420))    # the lab uses 23 ports from here
# name: (engine settings, scenario, what the judge must say)
SCENARIOS = {
    "wake-none": (FAST, wake("off"), "A1"), "wake-ships": (FAST, wake(watch=75), "pass"), "wake-visited": (FAST, wake("off", visit="same", watch=5), "pass"),
    "wake-neighbour": (FAST, wake("off", visit="other"), "A1"), "wake-raw": (FAST, wake("raw:5000"), "pass"),
    "wake-clobber": (FAST, wake("clobber:5000"), "A1"), "wake-schedule": (FAST, wake("schedule:5000"), "pass"),
    "wake-cron": (FAST, wake("cron:5000"), "pass"), "wake-gap": (FAST, wake("schedule:5000", gap="after_commit:4:kill"), "A1"),
    "wake-gap-cronfirst": (FAST, wake("cronfirst:5000", gap="after_commit:4:kill"), "pass"),
    "default-wake-schedule": ({}, wake("schedule:5000", watch=75), "pass"), "awake-raw": (ACK, awake("raw:3000"), "A1"),
    "awake-none": (ACK, awake("off"), "pass"), "awake-own": (ACK, awake("own:5000"), "pass"), "awake-cron": (ACK, awake("cron:5000"), "pass"),
    **{f"wake-schedule-now{i}": (FAST, wake("schedule:5000", gap="armed:4:kill"), "any") for i in range(3)},    # a race: either may happen
    "owner-paused": (FAST, owner("before_commit:2:stop"), "pass"), "owner-paused-short": (FAST, owner("before_commit:2:stop", takeover=False, after=5), "pass"),
    "owner-paused-after": (FAST, owner("after_commit:1:stop"), "pass"),
    "owner-stuck": (FAST, owner("before_commit:2:stuck", "reschedule"), "pass"), "owner-stuck-short": (FAST, owner("before_commit:2:stuck", takeover=False, after=5), "pass"),
    "owner-split": (FAST, split(), "pass"), "owner-short-split": (FAST, split(4), "pass"),
    "guard": (FAST, wake("own:5000"), "pass"), "guard-15": (FAST, wake("own:15000", watch=45), "pass"), "guard-30": (FAST, wake("own:30000", watch=70), "pass"),
    "guard-save": (FAST, wake("own:5000", gap="after_commit:9:kill", n=16), "pass"), "guard-armed": (FAST, wake("own:5000", gap="armed:20:kill", n=24), "pass"),
    "guard-remove": (FAST, overlap("own:5000", "before_remove:6:kill"), "pass"), "guard-removed": (FAST, overlap("own:5000", "removed:6:kill"), "pass"),
    **{f"guard-random{i}": (FAST, overlap("own:5000", seed=i), "pass") for i in range(4)},
    # Rivet confirms what a new actor writes at its start before it is stored. Is that also so for its first saved call?
    **{f"first-save{i}": (FAST, wake("own:5000", gap="after_commit:1:kill"), "pass") for i in range(6)},
    # killed at the first or second save after the job was removed and set again: has the engine got the new alarm?
    **{f"again{i}": (FAST, overlap("own:5000", f"saved_again:{i % 2 + 1}:kill", seed=i), "any") for i in range(8)},
    **{f"again-keep{i}": (FAST, overlap("own-keep:5000", f"saved_again:{i % 2 + 1}:kill", seed=i), "pass") for i in range(8)},
    # the same without luck: exactly the new alarm is lost
    "alarm-lost": (FAST, alarm_lost("own:5000"), "A1"), "alarm-lost-keep": (FAST, alarm_lost("own-keep:5000"), "pass"),
    "alarm-lost-first": (FAST, alarm_lost("own:5000", first=True), "A1"), "alarm-lost-first-keep": (FAST, alarm_lost("own-keep:5000", first=True), "A1"),
    **{f"safe-watcher{i}": (FAST, safe_first("watcher", i), "pass") for i in (1, 3, 8)}, "safe-watcher-late": (FAST, safe_first("watcher-late", 1), "A1"),
    **{f"safe-watcher-busy{i}": (FAST, safe_busy("watcher", i), "pass") for i in range(4)},
    "beat-unanswered": (FAST, unanswered(), "pass"), "beat-answered": (FAST, unanswered(False), "A1"),
    "alarm-slept": (FAST, alarm_slept(), "any"), "alarm-slept-arrives": (FAST, alarm_slept(False), "pass"), "alarm-use": (FAST, alarm_use(), "pass"),
    "alarm-arrives": (FAST, alarm_lost("own:5000", lose=False), "pass"),
    "guard-early": (FAST, overlap("own-early:5000"), "A1"), "guard-late": (FAST, wake("own-late:5000", gap="after_commit:9:kill", n=16), "A1"),
    "idle-ships": (FAST, idle(None, 130), "pass"), "idle-guard": (FAST, idle("own:5000"), "pass"), "idle-cron5": (FAST, idle("cron:5000"), "pass"), "idle-cron45": (FAST, idle("cron:45000"), "pass"),
    **{f"long-{i}": (FAST, long_wait(f"own:{i}000"), "pass") for i in (5, 15, 45)},
    "reply-first": (FAST, reply_first(), "pass"), "reply-stored": (FAST, reply_first("before_reply:1:stuck"), "pass"),
    "stale-remove": (FAST, stale_remove("stop"), "pass"), "stale-remove-stuck": (FAST, stale_remove("stuck"), "pass"),
    "stale-remove-control": (FAST, stale_remove("stop", "own-early:5000"), "A1"),
    **{f"false-failure{i}": (FAST, false_failure(i), "pass") for i in (7, 10, 13)},
    "owner-back": (FAST, owner("before_commit:2:stop", takeover=False, hung=35), "pass"), "refused": (FAST, refused(), "pass"), "refused-not": (FAST, refused(False), "pass"),
    "leave": (FAST, leave(), "pass"), "leave-ships": (FAST, leave(after=75), "pass"), "leave-whole": (FAST, leave(LAB_LEAVE="whole"), "pass"),    # the first strands calls on the runner before 14f7c13, which left too early
    "leave-killed": (FAST, leave("stop", LAB_LEAVE="whole", **waking("own:5000")), "pass"), "leave-hung": (FAST, leave("pause", after=45, LAB_LEAVE="whole", **waking("own:5000")), "pass"),
    **{f"second-stop{i}": (FAST, second_stop(i, "kill"), "pass") for i in (1, 2, 3)}, "second-pause": (FAST, second_stop(1, "stop"), "pass"),
    "clock-fast": (FAST, clocks(20000, 5000, True, 40), "pass"), "clock-slow": (FAST, clocks(-20000, 60000, True, 60), "any"),
    "clock-fast-job": (FAST, clocks(40000, 5000, False, 75), "pass"), "clock-slow-job": (FAST, clocks(-40000, 30000, False, 60), "any"),
    "clock-right-job": (FAST, clocks(0, 30000, False, 60), "pass"), "engine-time": (FAST, engine_time(), "pass"),
    **{f"random{i}": (FAST, anything(i), "pass") for i in range(8)},
    "takeover-stop": (FAST, takeover("stop"), "pass"), "takeover-pause": (FAST, takeover("pause"), "pass"), "takeover-late": (FAST, takeover("stop", 20), "pass"),
    "default-takeover-stop": ({}, takeover("stop"), "pass"), "default-takeover-pause": ({}, takeover("pause"), "pass"),
}


# Numbered calls with and without the server's own watcher; needs FROZEN_WATCHER in the server and lab/post.c.
NUMBERED = {"numbered-arrives": (FAST, numbered(lose=None), "pass"), "numbered-lost-first": (FAST, numbered(), "pass"), "numbered-lost-first-off": (FAST, numbered(watcher=False), "A1"),
    "numbered-lost": (FAST, numbered(first=False), "pass"), "numbered-lost-off": (FAST, numbered(first=False, watcher=False), "A1"),
    "numbered-slept": (FAST, numbered(first=False, quiet=45), "pass"), "numbered-slept-off": (FAST, numbered(first=False, quiet=45, watcher=False), "A1"),
    **{f"numbered-kill{i}": (FAST, numbered(hold=f"row:{i}:kill", lose=None), "pass") for i in (8, 12, 20)},
    "route": (FAST, route(), "pass"),
    "numbered-leave": (FAST, numbered_leave(), "pass"), "numbered-leave-watcher": (FAST, numbered_leave(watcher=True), "pass"),
    **{f"numbered-pause{i}": (FAST, numbered_pause(i), "pass") for i in (3, 7, 13, 30)}}
# How the watcher knows that the engine has its alarm. With a server that takes "ready" for granted (lab/planted.sh) proof-stall* must say A1.
PROOF = {**{f"proof-ready{i}": (FAST, proof(), "pass") for i in range(6)}, **{f"proof-at{ms}": (FAST, proof(ms), "pass") for ms in (0, 5, 20, 60, 150, 400, 1000)},
    **{f"proof-stall{ms}": (FAST, proof(ms, 1), "pass") for ms in (0, 50, 1500)}, **{f"proof-again{ms}": (FAST, proof(ms, 2), "pass") for ms in (0, 5, 50, 1500)}, "proof-away": (FAST, proof(500, 1, True), "pass"),
    **{f"proof-snap{ms}": (FAST, proof(0, 1, True, ms), "pass") for ms in (0, 2, 5, 10, 30, 100, 300)},
    **{f"proof-call{ms}": (FAST, proof_call(ms), "pass") for ms in (0, 50, 1500)}}
# Calls that ask other actors. Needs a server with FROZEN_ASKS, libcurl and an image with a buyer (tests/calls/image.sh).
NAMED = {"A": "asker", "B": "asked", "both": "both", "told-A": "told-asker", "told-B": "told-asked"}
ASKS = {"asks": (FAST, asks(), "pass"), "asks-off": (FAST, asks(on="0"), "pass"), "asks-deadline": (FAST, asks(wait=6000, deadline=2000), "pass"),
    **{f"asks-{NAMED[who]}": (FAST, asks(who), "pass") for who in ("A", "B", "both", "told-A", "told-B")}, **{f"asks-{NAMED[who]}{i}": (FAST, asks(who), "pass") for who in ("told-A", "told-B") for i in range(3)},
    **{f"asks-{NAMED[who]}-{point.replace('_', '-')}{i}": (FAST, asks(who, f"{point}:{i}:kill"), "pass") for who, most in (("A", 20), ("B", 16)) for point in ("row_sent", "row") for i in range(1, most + 1)}}
# Images of three builds, made by lab/variants.sh. `deploy-alone` is the control.
DEPLOYS = {"deploy": (FAST, deploy(), "pass"), "deploy-killed": (FAST, deploy("stop"), "pass"), "deploy-low": (FAST, deploy(version=2), "pass"), "deploy-alone": (FAST, deploy(store=False), "A1")}
FACTS = {"big": (FAST, big(), "pass"), "steer": (FAST, steer(), "pass")}    # measured; `big` has to run alone
WRONG = {f"wrongly-told-{n}-{i}": (QUICK, told_wrongly(h), "pass") for i in range(3) for n, h in (("waiting", None), ("commit", "before_commit:2:stuck"))}
WRONG |= {f"wrongly-told-{p.replace('_', '-').replace(':', '-')}-{i}": (QUICK, told_wrongly(f"{p}:stuck"), "pass") for i in range(2) for p in
    ("before_wait:1", "waiting:1", "before_commit:1", "after_commit:1", "after_commit:2", "before_end:1", "before_reply:1")}
WRONG |= {f"wrongly-told-sending-{n}-{i}": (QUICK, outward_wrongly(h), "pass") for i in range(4) for n, h in (("before", "after_commit:1:stuck"), ("after", "before_end:1:stuck"))}
WRONG |= {f"told-quiet-{n}-{i}": (FAST, told_quiet(o), "pass") for i in range(3) for n, o in (("alone", False), ("two", True))}
KEEPER = {**{f"kept-{i}": (QUICK, kept(i), "pass") for i in range(15)}, **{f"kept-among-{i}": (QUICK, kept(i, 2), "pass") for i in range(15)},
    **{f"kept-both-{i}": (QUICK, kept(i, told=False, both=True), "pass") for i in range(3)}, "kept-leaves": (QUICK, kept_leaves(), "pass"),
    **{f"told-often-{i}": (QUICK, told_often(), "pass") for i in range(5)}, **{f"replayed-{i}": (QUICK, replayed(), "pass") for i in range(3)}}
OUTWARD = {f"outward-{n}-{i}": (FAST, s, "pass") for i in range(4) for n, s in {
    "quiet": outward("at", False, 1, 1, 1), "at": outward("at"), "named": outward("named", jobs=1), "before": outward("at", "before", 0, 1, 1)}.items()} | {
    "fires-lost": (FAST, fires("at"), "pass"), "fires-early": (FAST, fires("at", True, 8), "pass"), "fires-named": (FAST, fires("named", runs=8), "pass")}
# Needs a server with FROZEN_IMAGES for numbered calls, and lab/variants.sh WAITER.a build/lab/variants-abc
ABC = {"abc": (FAST, numbered_deploy(), "pass"), "abc-killed": (FAST, numbered_deploy("stop"), "pass"), "abc-alone": (FAST, numbered_deploy("stop", store=False), "A1+A4")}    # the last is the control: 8 of 12 calls must be stranded
# Needs a server and images with frames: lab/variants.sh WAITER.a build/lab/variants-frames BRIDGE.c
FRAMES = {**{f"frames-{hold.replace(':', '-').replace('-kill', '').replace('_', '-') if hold else 'waiting'}": (FAST, frames(hold), "pass") for hold in
        (None, "before_wait:3:kill", "waiting:1:kill", "waiting:3:kill", "before_commit:6:kill", "after_commit:6:kill", "before_end:3:kill", "drain")},
    **{f"frames-{p.replace('_', '-')}{i}": (FAST, frames(f"{p}:{i}:kill"), "pass") for p, most in (("before_commit", 12), ("after_commit", 12), ("before_wait", 4), ("waiting", 4), ("before_end", 4), ("before_reply", 4)) for i in range(5 if p == "before_commit" else 1, most + 1)},    # before the fifth commit nothing is accepted yet
    "frames-memory": (FAST, frames(None, "0"), "pass"), "frames-other": (FAST, frames_other(), "pass"),
    "frames-deploy": (FAST, deploy("stop", images=VARIANTS, FROZEN_FRAMES="1"), "pass"), "frames-alone": (FAST, deploy("stop", store=False, images=VARIANTS, FROZEN_FRAMES="1"), "A1"),
    "frames-before": (FAST, frames_before(), "pass"), "frames-before-memory": (FAST, frames_before("0"), "pass"), "frames-before-control": (FAST, frames_before(newer=False), "pass"),
    "frames-old-way": (FAST, frames_old_way(), "pass")}
# Twelve kills for each row of the table.
STEPS = {f"steps-{n}-{i}": (settings, steps(i, **more), "pass") for i in range(12) for n, settings, more in (
    ("default", {}, {}), ("7s", FAST, {}), ("low", LOW, {}), ("low-alone", LOW, dict(other=False)),
    ("told", {}, dict(tell=True)), ("told-quick", QUICK, dict(tell=True)), ("told-alone", QUICK, dict(tell=True, other=False)))}
# Only with a kit that has the patches of lab/patches; run them by name.
PATCHED = {**{f"stored-order{i}": (FAST, safe_first("stored-order", 8, 24), "pass") for i in range(3)}, "stored-order-wrong": (FAST, safe_first("stored-order-wrong", 8), "A1"),
    **{f"passed{i}": (FAST, passed(i, bool(i % 2)), "pass" if i % 2 else "any") for i in range(12)},
    **{f"safe-stored{i}": (FAST, safe_first("stored", i), "pass") for i in (1, 3, 8)}, "safe-stored-lost": (FAST, safe_lost(), "pass"),
    **{f"safe-stored-busy{i}": (FAST, safe_busy("stored", i), "pass") for i in range(4)},
    **{f"told-time{i // 1000}": (FAST, told_time(i), "A11" if i > 0 else "pass") for i in (0, 60000, -60000)},    # the server is told the right time and does not use it: its deadlines are a minute off
    "run-wake": (FAST, wake("run:5000"), "pass"), "run-wake-clear": (FAST, wake("run-clear:5000"), "A1"), "run-wake-clobber": (FAST, wake("run-clobber:5000"), "pass")}
# Needs a server of a branch with FROZEN_EFFECTS, and one with FROZEN_ALARM_STORED (lab/build.sh, LAB_FLAGS) and Rivet's patched library.
EFFECTS = {"effects": (FAST, effects(), "pass"), "effects-off": (FAST, effects("after_send:2:kill", "0"), "A22"),
    **{f"effects-{p.replace('_', '-')}{i}": (FAST, effects(f"{p}:{i}:kill"), "either" if (p, i) == ("before_commit", 1) else "pass") for p, most in (("before_commit", 3), ("after_commit", 3), ("before_send", 3), ("after_send", 3), ("before_end", 3)) for i in range(1, most + 1)},
    **{f"effects-twice{i}": (FAST, effects(f"after_send:{i}:stuck", late=True), "pass") for i in (1, 2, 3)}}
EFFECTS |= {"effects-numbered": (FAST, effects(numbered=True), "pass"), **{f"effects-numbered-{n}{i}": (FAST, effects(f"{p}:{i}:{how}", late=late, numbered=True), "pass") for n, p, how, late in    # calls that have a number of their caller
    (("before-send", "before_send", "kill", False), ("after-send", "after_send", "kill", False), ("twice", "after_send", "stuck", True)) for i in (1, 2, 3)}}
WRONG |= {f"wrongly-told-events-{n}-{i}": (QUICK, outward_wrongly(f"{p}:1:stuck", True), "pass") for i in range(4) for n, p in (("before", "before_send"), ("after", "after_send"))}    # two living owners, and the events have numbers
WRONG |= {f"wrongly-told-events-both-{i}": (QUICK, outward_wrongly("after_send:1:stuck", True, late=True), "pass") for i in range(4)}
STORED = {**{f"server-stored{i}": (FAST, safe_first("server", i), "pass") for i in range(1, 17)}, "server-stored-lost": (FAST, safe_lost(how="server"), "pass"),
    "server-stored-again": (FAST, safe_lost(how="server", later=True), "pass"), **{f"server-stored-busy{i}": (FAST, safe_busy("server", i), "pass") for i in range(6)},
    **{f"server-passed{i}": (FAST, passed(i, "server"), "pass") for i in range(8)}, **{f"server-again{i}": (FAST, overlap("own-stored:5000", f"saved_again:{i % 2 + 1}:kill", seed=i), "pass") for i in range(8)},
    **{f"server-beat{i}": (FAST, stored_beat("server"), "pass") for i in range(3)}, **{f"server-slept{'' if on else '-off'}-{p.replace('_', '-').replace(':', '')}": (FAST, slept_kill(p, on), "pass" if on else "any") for on in (True, False) for p in ("after_commit:25", "after_commit:27", "after_commit:29", "after_commit:31", "waiting:9", "waiting:10", "waiting:12", "waiting:14")},
    "server-slept-off": (FAST, alarm_slept(FROZEN_SLEEP_REMOVES_JOB="1"), "A1"), "server-beat-off": (FAST, stored_beat(None), "pass")}
WRONG |= {**{f"back-{how}-{i}": (QUICK, back(how), "pass") for how, n in (("waiting", 5), ("stuck", 5), ("leaves", 3)) for i in range(n)}, **{f"late-clear-{i}": (FAST, late_clear(), "pass") for i in range(6)}}
KEEPER |= {**{f"keeper-dies-{i}": (QUICK, keeper_dies(i), "pass") for i in range(3)}, **{f"kept-frames-{i}": (QUICK, kept(i, i % 2 * 2, image=f"{ROOT}/build/lab/{VARIANTS}/a.elf", FROZEN_FRAMES="1"), "pass") for i in range(10)}}
ASKS |= {f"needed-{n}": (FAST, s, "pass") for n, s in {"deadline": asks(wait=6000, deadline=2000, needed=130), **{f"thanks{i}": asks("A", f"row_sent:{i}:kill", needed=100) for i in (15, 16, 17, 18, 19)}}.items()}
EVERY = {"every-table": (FAST, every_table(), "pass"), "every-burst": (FAST, every_burst(), "pass"),
    "every-often-same": (FAST, every_often([10000], 3), "pass"), "every-often-other": (FAST, every_often([10000, 10001], 0), "pass"),    # the second is pushed away for ever
    "every-killed-sooner": (FAST, every_killed([60000, 25000], 28, gap=3), "pass"), "every-killed-later": (FAST, every_killed([25000, 60000], 63, gap=3), "pass"),
    "every-killed-same": (FAST, every_killed([30000, 30000], 30, gap=10), "pass"), "every-killed-once": (FAST, every_killed([60000], 60), "pass"),
    "every-planted": (FAST, every_killed([60000, 60001], 60, gap=15), "T")}    # wrong on purpose: another period does not keep the next time
ALARM = dict(binary="stored", FROZEN_ALARM_STORED="1")
PLANNED = {"plan-stages": (FAST, plan_stages(), "pass"), "plan-stages-stored": (FAST, plan_stages(**ALARM), "pass"),
    **{f"plan-killed-{s}": (FAST, plan_killed(s), "pass") for s in ("open", "waits", "sooner")}, **{f"plan-killed-{s}-stored": (FAST, plan_killed(s, **ALARM), "pass") for s in ("open", "waits", "sooner")},
    **{f"plan-busy-{i}": (FAST, plan_busy(i), "pass") for i in range(4)}, "plan-pushed-0": (FAST, plan_pushed(0), "pass"), **{f"plan-pushed-{i}": (FAST, plan_pushed(i), "T") for i in (1, 3)},    # T: a gap of cd25f6b, which c6b17f5 closes:
    **{f"pushed-{i}": (FAST, plan_pushed(i, binary="standin", folder=TIMED), "pass") for i in (0, 1, 3)},
    "plan-busy-stored": (FAST, plan_busy(9, **ALARM), "pass"),
    **{f"plan-refused-{a}-{b}": (FAST, plan_refused(a, b), "pass") for a, b in ((1, 1), (1, 3))}, "plan-refused-2-1": (FAST, plan_refused(2, 1, ms=40000), "pass"), "plan-refused-beat": (FAST, plan_refused(2, 1, ms=12000), "pass"),
    "plan-outside": (FAST, outside(), "pass"), "plan-outside-on": (FAST, outside(FROZEN_PLANS="1", LAB_PLANNED="1"), "pass"),
    "plan-planted-outside": (FAST, outside("old"), "T"), "plan-planted-stages": (FAST, plan_stages(binary="planted-beat"), "T"),
    "plan-planted-killed": (FAST, plan_killed("sooner", binary="planted-beat"), "T"), **{f"plan-planted-line-{i}": (FAST, plan_busy(i, binary="planted-line"), "L") for i in range(4)}}
GIVE = {f"give-{n}{'-asked' if q else ''}{'-mixed' if r else ''}-{i}": ({}, give_back(n, q, r), "pass") for n in (100, 1000) for i in range(3) for q, r in ((False, 0), (True, 0), (False, n // 10))}    # one at a time, with Rivet's own times
NO_KEY = {"FROZEN_KEY": ""}
TIMES = {"timed-30s": (FAST, timed(30000, n=8), "pass"), "timed-30s-numbered": (FAST, timed(30000, True, n=8), "pass"), "timed-30s-nokey": (FAST, timed(30000, n=8, **NO_KEY), "pass"),
    "timed-20min": (FAST, timed(1200000, n=8), "pass"), "timed-20min-killed": (FAST, timed(1200000, stop=-600, n=8), "pass"),
    "timed-asleep": (FAST, timed(75000, sleep=True), "pass"), "timed-asleep-numbered": (FAST, timed(75000, True, sleep=True), "pass"), "timed-asleep-nokey": (FAST, timed(75000, sleep=True, **NO_KEY), "pass"),
    **{f"timed-at-{name}{'-numbered' if q else ''}": (FAST, timed(12000, q, stop=at, n=8), "pass") for name, at in dict(before=-0.1, due=0, after30ms=0.03, after100ms=0.1, after1s=1).items() for q in (False, True)},    # the server dies as the time comes
    **{f"timed-{point.replace('_', '-')}-{i}-{r}{'-numbered' if q else ''}": (FAST, timed(9000, q, hold=f"{point}:{i}:kill", n=1, nothing=i == 1 and dict(before_commit=True, row_sent=q and "maybe").get(point, False)),
       "either" if i == 1 and q and point == "row_sent" else "does not count" if i == 1 and point == "before_commit" else "pass") for q in (False, True) for r in range(3)
       for point, last in ((("row_sent", 7), ("row", 7)) if q else (("before_commit", 3), ("after_commit", 3), ("row_sent", 3), ("row", 3))) for i in range(1, last + 1)},
    **{f"timed-armed-{r}": (FAST, timed(9000, hold="armed:2:kill", n=1), "pass") for r in range(3)},
    # back to the build before, which knows no planned calls; and to this build with the setting off
    **{f"timed-back{'-nokey' if m else ''}": (FAST, timed(30000, stop=-15, other=("old", {}), over=45, **m), "A22+A3" if m else "A8+A3") for m in ({}, NO_KEY)},
    **{f"timed-back-again{'-nokey' if m else ''}": (FAST, timed(30000, stop=-15, other=("old", {}), back=60, over=40, late=90, **m), "pass" if m else "A8+A3") for m in ({}, NO_KEY)},
    # not planned: a call with a number that waits, on the way to the build before and from it
    "timed-open-back": (FAST, timed(24000, True, stop=-12, other=("old", {}), action="wait"), "A8+A3"), "timed-open-forth": (FAST, timed(24000, True, stop=-12, binary="old", other=("server", {}), action="wait"), "A1+A3"),
    "timed-open-forth-nokey": (FAST, timed(24000, True, stop=-12, binary="old", other=("server", {}), action="wait", **NO_KEY), "pass"), "timed-open-back-nokey": (FAST, timed(24000, True, stop=-12, other=("old", {}), action="wait", **NO_KEY), "pass"),
    "timed-off": (FAST, timed(30000, stop=-15, other=("server", {"FROZEN_PLANS": "0"}), over=45), "pass"),
    "timed-many": (FAST, timed(12000, times=12, n=4), "pass"), "timed-many-numbered": (FAST, timed(12000, True, times=12, n=4), "pass"),
    "timed-planted-early": (FAST, timed(9000, binary="planted-early"), "A11"), "timed-planted-blind": (FAST, timed(9000, stop=-4, binary="planted-blind"), "A22+A3")}
GIVE |= {f"give-{n}-to{to}-{i}": ({}, give_back(n, to=to), "pass") for n in (100, 400) for to in (1, 2) for i in range(3)}    # is the time between two starts the engine's or the server's? One at a time.
GIVE |= {"give-100-far": ({}, give_back(100, to=2, far=True), "pass")}    # one receiver on another machine
K1, K2 = "5e" * 31 + "a7", "3c" * 31 + "19"
_P = {"FROZEN_PLANS": "1"}
OLD, BARE, BOTH, SEALED = ("old", {"FROZEN_KEY": ""}), ("server", {"FROZEN_KEY": ""} | _P), ("server", {"FROZEN_KEY": K1, "FROZEN_UNSEALED": "1"} | _P), ("server", {"FROZEN_KEY": K1} | _P)
key = lambda k: ("server", {"FROZEN_KEY": k} | _P)
SEALS = {f"seal-{n}-{how}": (FAST, stages(x, how, held=held), want) for how in ("stop", "drain") for n, x, held, want in (
    ("order", [OLD, BARE, BOTH, SEALED], "", "pass"),    # docs/seal.md, "Switching it on"
    ("keyed", [("old", {"FROZEN_KEY": K1}), BARE, BOTH, SEALED], "B", "pass"),    # the same, but the build before had a key already: its rows wait where there is none
    ("back", [BARE, BOTH, BARE, BOTH, SEALED], "C", "pass"),    # one step back while sealed calls are open: they wait
    ("skipped", [OLD, SEALED, BOTH, SEALED], "B", "pass"),    # straight to the key: old calls stand still until FROZEN_UNSEALED=1
    ("newkey", [key(K1), key(f"{K1},{K2}"), key(f"{K2},{K1}"), key(K2)], "", "pass"),    # "Replacing a key"
    ("early", [OLD, BARE, SEALED], "C", "A1+A3+A22"))}    # the third step without the second
_F = {"FROZEN_FRAMES": "1"}; _K = {"FROZEN_KEY": K1, "FROZEN_UNSEALED": "1"}
def rule(older, newer, how, a, b, **more): o, w = (older, a), (newer, _P | _F | b); return stages([o, w, o, w], how, older=older, **more)
RULES = {f"rule-{n}-{keys}-{how}": (FAST, rule("older", n, how, a, b), "pass") for how in ("stop", "drain") for n in ("newer", "next") for keys, a, b in (("nokey", NO_KEY, NO_KEY), ("key", _K, _K), ("newkey", NO_KEY, _K))}    # an older build that leaves alone what it cannot judge
RULES |= {f"rule-planted-{keys}": (FAST, rule("before", "newer", "stop", a, b), "A8+A3+A11") for keys, a, b in (("key", _K, _K), ("newkey", NO_KEY, _K))}    # one that does not
ENDING_ = f"{ROOT}/build/lab/servers/ending"    # lab/ending.sh: a call's last write can hold its end (docs/ending.md)
ending = lambda hold, on, binary="server", frame="0": frames(hold, frame, binary=f"{ENDING_}/{binary}", FROZEN_JOIN_END=str(on))
ENDING = {f"ending-{on}-{p.replace('_', '-')}{i}": (FAST, ending(f"{p}:{i}:kill", on), "pass") for on in (0, 1)
          for p, most in (("before_commit", 12), ("after_commit", 12), ("before_wait", 4), ("waiting", 4), ("before_end", 4), ("before_reply", 4)) for i in range(5 if p == "before_commit" else 1, most + 1)}
ENDING |= {**{f"ending-{on}": (FAST, ending(None, on), "pass") for on in (0, 1)}, **{f"ending-1-frame-{p.replace('_', '-')}{i}": (FAST, ending(f"{p}:{i}:kill", 1, frame="1"), "pass") for p in ("before_end", "after_commit") for i in (1, 4)},
    "ending-planted-early": (FAST, ending(None, 1, "planted-early"), "L6"), "ending-planted-kept": (FAST, ending(None, 1, "planted-kept"), "A1")}
PROMISES = {**{f"cpu-{n}-{i}": (FAST, too_long(x), "pass") for i in range(3) for n, x in (("number", True), ("plain", False))},
    **{f"cpu-together{m}-{i}": (FAST, too_long(True, m), "pass") for i in range(3) for m in (2, 8)}, "cpu-planted-endless": (FAST, too_long(True, FROZEN_CPU_MS="60000"), "A8+A6"), "cpu-planted-turn": (FAST, too_long(True, FROZEN_TURN_US="1000000"), "A8"),    # a limit nobody reaches; one turn of 1 s
    **{f"damaged-{n}-{i}": (FAST, damaged(k), "pass") for i in range(3) for n, k in (("key", True), ("nokey", False))}, "damaged-planted-key": (FAST, damaged(True, "planted-trust"), "A14"), "damaged-planted-nokey": (FAST, damaged(False, "planted-trust"), "A14"),
    **{f"damaged-before-{n}": (FAST, damaged(k, "before"), "A14") for n, k in (("key", True), ("nokey", False))},    # the build before the fix for a line that is cut to nothing
    **{f"damaged-hidden-{n}-{i}": (FAST, hidden(k), "pass") for i in range(3) for n, k in (("key", True), ("nokey", False))}, **{f"damaged-hiding-{n}": (FAST, hidden(k, "hiding"), "A14") for n, k in (("key", True), ("nokey", False))},    # `hiding`: the build before that fix
    **{f"cut-{i}": (FAST, damaged(True, cuts=True), "pass") for i in range(3)}, "cut-before": (FAST, damaged(True, "before", True), "A14"), "cut-planted": (FAST, damaged(True, "planted-length", True), "A14"),
    **{f"elapsed-{n}-{i}": (FAST, elapsed(ms), "pass") for i in range(3) for n, ms in (("same", 0), ("behind", -5000), ("ahead", 5000))}, **{f"elapsed-back-{i}": (FAST, elapsed(45000, back=True), "pass") for i in range(3)}, "elapsed-planted": (FAST, elapsed(0, "planted-clock"), "A11"), "elapsed-planted-back": (FAST, elapsed(45000, "planted-back", True), "A11"),
    **{f"week-{n}-{i}": (FAST, week(d), "pass") for i in range(3) for n, d in (("6days", 6), ("8days", 8))}, "week-planted": (FAST, week(8, "planted-forget"), "A6+A3")}
# Does a read outside a transaction see what is not committed? Servers: lab/promises.sh
READS = {**{f"reads-{w}-{e}{'-taken' * t}": (FAST, reads(w, e, t), "pass") for t in (0, 1) for w in ("call", "plain", "tx") for e in ("kept", "moved", "split", "hung", "broken", "killed") + (("rolled", "left") if w == "tx" else ())},
    **{f"reads-new-{i}": (FAST, reads_new(), "pass") for i in range(3)}, **{f"reads-big-{n}": (FAST, reads_big(n), "pass") for n in (195,)}, "reads-planted": (FAST, reads("manual", "kept"), "A3")}
# The last thing that a call writes is a call planned for 5 s later. Servers: lab/ending.sh, from a commit that has scheduled calls
_L = dict(ms=5000, over=25, action="lastplan", at=f"{ROOT}/build/lab/servers/ending")
LAST = {**{f"last-plan-{j}-{w}-{i}": (FAST, timed(**_L, **x, FROZEN_JOIN_END=str(j)), "pass") for j in (0, 1) for i in range(3) for w, x in (("quiet", {}), ("lost", dict(LAB_LOSE="2")), ("before", dict(hold="before_commit:2:kill", n=1)), ("after", dict(hold="after_commit:2:kill", n=1)))},
    "last-plan-planted": (FAST, timed(**_L | dict(over=90), binary="planted-plan", LAB_LOSE="2", FROZEN_JOIN_END="1"), "A22+A3")}
_O = dict(ms=5000, action="lastplan", at=f"{ROOT}/build/lab/servers/overdue", LAB_LOSE="2", FROZEN_JOIN_END="1")
_Q, _W = dict(over=40, awake=16.5), dict(over=50, awake=16.5, open_ms=50000)    # alone, or beside a call that waits. Only the repeating job looks, every 15 s
OVERDUE = {**{f"overdue-{w}-{i}": (FAST, timed(**_O | x, binary="forgets"), "pass") for i in range(3) for w, x in (("alone", _Q), ("beside", _W))},    # docs/overdue.md
    **{f"overdue-fine-{w}": (FAST, timed(**_O | x), "pass") for w, x in (("alone", _Q), ("beside", _W))},
    **{f"overdue-kill-{w}-{p.replace('_', '-')}{i}": (FAST, timed(**_O | x | dict(over=45, late=40), binary="forgets", hold=f"{p}:{i}:kill"), "pass") for w, x in (("alone", _Q), ("beside", _W)) for p in ("job", "asks_next", "told_next", "asks_due", "told_due") for i in range(1, 5 if "due" in p else 6)},
    "overdue-planted-alone": (FAST, timed(**_O | _Q, binary="forgets-both"), "A22+A3"), "overdue-planted-beside": (FAST, timed(**_O | _W, binary="forgets-both"), "A22+A3"), "overdue-planted-deaf": (FAST, timed(**_O | _W, binary="deaf"), "A22+A3"),
    **{f"overdue-late-{how}-{i}": (FAST, answered_late(how), "pass") for how in ("plan", "end") for i in range(3)}, "overdue-planted-late": (FAST, answered_late("plan", "late"), "T"), "overdue-planted-twice": (FAST, answered_late("end", "twice"), "T")}
FOREIGN = {"foreign-saved": (FAST, foreign(True), "pass"), "foreign-unsaved": (FAST, foreign(False), "pass"), "foreign-planted-saved": (FAST, foreign(True, True), "A8"), "foreign-planted-unsaved": (FAST, foreign(False, True), "A8")}
FIRST = {f"first-writes-{i}": (FAST, first_writes(), "pass") for i in range(30)}
RETURN = {**{f"connection-{m}": (FAST, connection(m), "pass") for m in MODES}, **{f"returning-{m}": (FAST, returning(m), "pass") for m in MODES}, **{f"returning-killed-{m}": (FAST, returning(m, True), "pass") for m in ("saved", "numbered")},
    **{f"connection-planted-{m}": (FAST, connection(m, "planted-changes", ("changes",)), "A8") for m in ("saved", "numbered")}}
_JW = [(j, e) for j in (0, 1) for e in (0, 1)]    # the wait in the commit of the write, the end in that of the last write
_JP = (("before_commit", 12), ("after_commit", 12), ("waiting", 4), ("wait_over", 4), ("before_reply", 4))
_WP = dict(ms=40000, over=60, open_ms=70000, at=JOINED)
JOINWAIT = {**{f"joinwait-{j}{e}-{p.replace('_', '-')}{i}": (FAST, joinwait(f"{p}:{i}:kill", j, e), "either" if p == "before_commit" and i < 5 else "pass") for j, e in _JW for p, most in _JP for i in range(1, most + 1)},
    **{f"joinwait-{j}{e}-{w}": (FAST, joinwait(h, j, e, **x), "pass") for j, e in _JW for w, h, x in (("during", None, {}), ("during-long", None, dict(wait=40000)), ("live", "live", {}), ("live-slow", "live", dict(delay=0.1)), ("during-slow", None, dict(delay=0.1, wait=40000)),
        ("move", "drain", dict(wait=20000)), ("passed", None, dict(stopped=12)), ("passed-slow", None, dict(stopped=12, delay=0.1)), ("lost", "live", dict(LAB_LOSE="1")))},
    **{f"joinwait-1{e}-frame-{w}": (FAST, joinwait(h, 1, e, frame="1", **x), "pass") for e in (0, 1) for w, h, x in (("during-long", None, dict(wait=40000)), ("move", "drain", dict(wait=20000)), ("passed", None, dict(stopped=12)), *((f"{p.replace('_', '-')}{i}", f"{p}:{i}:kill", {}) for p in ("after_commit", "waiting", "wait_over") for i in (1, 4)))},
    **{f"joinwait-{j}{e}-back-{w}": (FAST, comes_back(h, j, e, cut=c), "pass") for j, e in _JW for w, h, c in (("waiting", "waiting:1:stop", False), ("committed", "after_commit:1:stop", False), ("split", None, True))},
    **{f"joinwait-{j}{e}-beside-{w}-{o}": (FAST, timed(**_WP, **x, open_after=o == "after", FROZEN_JOIN_WAIT=str(j), FROZEN_JOIN_END=str(e)), "pass") for j, e in _JW for o in ("first", "after") for w, x in (("alive", {}), ("killed", dict(stop=-30, late=2)))},
    **{f"joinwait-{j}0-early-{p[:5]}-{i}": (FAST, joinwait(f"{p}:1:kill", j), "pass") for j in (0, 1) for p in ("after_commit", "waiting") for i in range(8)},
    **{f"joinwait-{j}0-stored-{p[:5]}-{i}": (FAST, joinwait(f"{p}:1:kill", j, 0, "stored", FROZEN_ALARM_STORED="1"), "pass") for j in (0, 1) for p in ("after_commit", "waiting") for i in range(8)},
    **{f"joinwait-planted-skip-{j}": (FAST, joinwait(None, j, 0, "planted-skip", wait=40000), "A11") for j in (0, 1)},
    "joinwait-planted-early": (FAST, joinwait("live", 1, 0, "planted-early"), "A11"), "joinwait-planted-early-slow": (FAST, joinwait("live", 1, 0, "planted-early", delay=0.1), "A11"),
    **{f"joinwait-planted-job-{j}": (FAST, timed(**_WP, stop=-30, late=2, open_after=True, FROZEN_JOIN_WAIT=str(j), LAB_OWN_WAKE="waits"), "A1+A22+A3+T+never") for j in (0, 1)}}
JOINCOUNT = {f"joincount-{j}{e}{'-number' * n}": (FAST, counted(j, e, bool(n)), "pass") for j, e in _JW for n in (0, 1)}
_KP = (("before_commit", 7), ("after_commit", 7), ("waiting", 6), ("wait_over", 6), ("before_reply", 1))    # every write and every wait there is
KITJOIN = {**{f"kitjoin-{j}{e}-{p.replace('_', '-')}{i}": (FAST, kit(f"{p}:{i}:kill", j, e), "either" if (p, i) == ("before_commit", 1) else "pass") for j, e in _JW for p, most in _KP for i in range(1, most + 1)},
    **{f"kitjoin-{j}{e}-live": (FAST, kit(None, j, e), "pass") for j, e in _JW},
    **{f"kitjoin-{j}{1 - j}-changed-{p.replace('_', '-')}{i}": (FAST, kit(f"{p}:{i}:kill", j, 0, 1 - j), "pass") for j in (0, 1) for p, i in (("after_commit", 2), ("waiting", 1), ("waiting", 3), ("wait_over", 2))},    # the next server has the other setting
    "kitjoin-planted-skip": (FAST, kit("waiting:1:kill", 1, wait=25000, binary="planted-skip"), "A11")}    # 25 s: longer than the next server takes to come
_S = lambda *v: dict(zip("abc", (f"{CROSS}/{x}/server" for x in v)))
CROSSED = {**{f"cross-{a}-{b}-{'kept' if k else 'without'}{'-number' * n}-{i}": (FAST, crossed(a, b, k, bool(n)), "pass") for a, b in (("19", "23"), ("23", "19")) for k in (True, False) for n in (0, 1) for i in range(3)},
    **{f"cross-deploy-{f}-{how}": (FAST, deploy(how, images=f"variants-{f}", servers=_S(*v)), "pass") for f, v in (("23", ("19", "23", "19")), ("32", ("23", "19", "23"))) for how in ("drain", "stop")},
    **{f"cross-deploy-{f}-{how}-number": (FAST, numbered_deploy(how, images=f"variants-{f}", servers=_S(*v)), "pass") for f, v in (("23", ("19", "23", "19")), ("32", ("23", "19", "23"))) for how in ("drain", "stop")},
    "cross-alone": (FAST, deploy(store=False, images="variants-23", servers=_S("19", "23", "19")), "A1"), "cross-alone-number": (FAST, numbered_deploy("stop", store=False, images="variants-23", servers=_S("19", "23", "19")), "A1+A4")}
ALL = CROSSED | KITJOIN | JOINWAIT | JOINCOUNT | RETURN | FIRST | FOREIGN | OVERDUE | READS | LAST | PROMISES | ENDING | RULES | SEALS | TIMES | GIVE | PLANNED | EVERY | SCENARIOS | EFFECTS | STORED | NUMBERED | PROOF | ASKS | DEPLOYS | FACTS | STEPS | OUTWARD | WRONG | KEEPER | ABC | FRAMES | PATCHED


def report(folder, names):
    fine, seen = True, collections.Counter()
    for n in names:
        said, why, known = judge.verdict(f"{folder}/{n}.jsonl")
        want = ALL[n][2]
        ok = said == want or want == "either" and (said == "pass" or why == ["no call was accepted"]) or want == "any" and all(w.startswith("A1") for w in why) or said == "broken" and {w.split()[0] for w in why} == set(want.split("+"))
        fine &= ok; seen += known; ticks = judge.wakes(f"{folder}/{n}.jsonl")
        t = judge.times(f"{folder}/{n}.jsonl")
        print(f"{'ok ' if ok else 'BAD'} {n:24} {said:15} expected {want:5}" + (f" fault to start elsewhere {t[0]:.1f} to {t[-1]:.1f} s" if t else "") + ticks)
        if not ok: print("      " + "\n      ".join(why[:6]))
    for k, c in seen.items(): print(f"known gap of today's runner, not counted above: {k}: {c} times")
    sys.exit(0 if fine else 1)


async def main():
    out = [a[1:] for a in sys.argv[1:] if a[0] == "!"]; sys.argv = [a for a in sys.argv if a[0] != "!"]    # !timed-20min*: not these
    unknown = [a for a in sys.argv[1:] if not fnmatch.filter(ALL, a)]    # a typing error must not start everything
    if unknown: sys.exit(f"no scenario is called {' or '.join(unknown)}")
    names = [n for n in dict.fromkeys(n for a in sys.argv[1:] for n in fnmatch.filter(ALL, a)) if not any(fnmatch.fnmatch(n, a) for a in out)]
    if not names: sys.exit("name the scenarios, for example 'wake-*'; 'all' would be '*'")
    folder = f"{ROOT}/build/lab/runs/{time.strftime('%m%dT%H%M%S')}"
    engines = []
    for i, s in enumerate((FAST, {}, ACK, LOW, QUICK)):
        if any(ALL[n][0] == s for n in names):
            os.makedirs(f"{folder}/engine{i}")
            engines.append(Engine(f"{folder}/engine{i}", PORT + 10 * i, **s))
    print("history in", folder, flush=True)
    room = asyncio.Semaphore(int(os.environ.get("LAB_ROOM", 30)))    # scenarios at the same time
    async def one(n):
        l = Lab(folder, n, next(e for e in engines if e.pegboard == ALL[n][0]))
        try:
            async with room: await asyncio.wait_for(ALL[n][1](l), max(170, getattr(ALL[n][1], 'limit', 0)))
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
    if sys.argv[1:2] == ["--judge"]: report(sys.argv[2], [n for n in ALL if os.path.exists(f"{sys.argv[2]}/{n}.jsonl")])
    asyncio.run(main())
