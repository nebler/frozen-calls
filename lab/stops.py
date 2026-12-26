"""Can one call, or many at once, stop an actor? And does what the server does not offer say so? Questions to the server as it is, without the lab in it:

  orphan-*   a saved call inserts a child without a parent, and the database checks that only at COMMIT (DEFERRABLE INITIALLY DEFERRED)
  queue-*    N saved calls of one actor at the same time, on an engine that is far away (every message DELAY ms later) or silent for a moment (CUT s).
             Rivet lets 128 requests of an actor wait and refuses the next one
  orphan-old* the owner sleeps during the call's wait and tries the refused commit after the actor has moved. Nobody may hear of it
  speed-N    calls for each second with N callers at once, two servers in turns (LAB_SPEED=name=server,name=server); run it alone, LAB_ROOM=1
  doors-*    an actor in Blood reaches for everything of Rivet's kit that the server does not offer; `wrong` names each answer that is not wall.not_offered, no_plans or no_transactions.
             doors-planted must find some. lab/doors.sh builds the server and the images; LAB_DOORS is their folder

usage: LAB_BIN=server LAB_IMAGE=doubt.elf lab/stops.py [NAME]...      LAB_BIN is a server without lab/shim.c (tools/server/build.sh with RIVET=). Notes in build/lab/runs/stops-*
Each case has its own pool, server process and log. Beside it: does the actor still serve others? It prints what was seen; nothing here is a verdict about right or wrong.
"""
import asyncio, collections, fnmatch, json, os, resource, signal, subprocess, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab

STOP = "the actor stops and its"    # both sentences of the server: a failing commit, and one whose fate it cannot learn


class Case:
    def __init__(self, folder, engine, name):
        self.server, self.image, self.actor = lab.SERVER, lab.IMAGE, "waiter"; self.pool = self.log_name = name; self.folder, self.engine, self.name, self.h, self.wires, self.t0 = folder, engine, name, self, [], time.time(); self.notes = open(f"{folder}/{name}.jsonl", "a")
    def write(self, event, **f): self.notes.write(json.dumps(dict(s=round(time.time() - self.t0, 3), event=event, **f)) + "\n"); self.notes.flush()

    async def up(self, delay=0, nodes=1, **more):
        self.wire = await lab.Wire().start(self, self.engine.port); self.wire.delay = delay
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RIVET", "LAB_", "FROZEN_"))} | dict(DURABLE="1", RIVET_ENDPOINT=f"http://127.0.0.1:{self.wire.port}", RIVET_TOKEN=lab.TOKEN, RIVET_POOL=self.pool, FROZEN_KEY=lab.KEY, FROZEN_WAKE_MS="5000") | more
        self.log = f"{self.folder}/{self.log_name}.log"; self.p = subprocess.Popen([self.server, self.image], env={k: v for k, v in env.items() if v is not None}, cwd=self.folder, stdout=open(self.log, "w"), stderr=subprocess.STDOUT)
        for _ in range(300):
            _, b = await lab.http(self.engine.port, "GET", f"/pools/{self.pool}/nodes?namespace=default")
            if isinstance(b, dict) and len(b.get("nodes") or []) >= nodes: return
            if self.p.poll() is not None: raise RuntimeError(open(self.log).read()[-500:])
            await asyncio.sleep(0.1)
        raise RuntimeError("the server did not come")

    async def ask(self, action, arg=None, number=None, limit=60):
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": self.name, "rvt-pool": self.pool}); t = time.time()
        try: code, b = await lab.http(self.engine.port, "POST", f"/gateway/{self.actor}/action/{action}?{q}", {"args": ([arg] if arg is not None else []) + ([{"frozen_call": number, "frozen_reply": "value"}] if number else [])}, limit)
        except (OSError, asyncio.TimeoutError) as e: code, b = 0, type(e).__name__
        said = b["output"] if isinstance(b, dict) and "output" in b else b.get("code") if isinstance(b, dict) else b
        self.write("asked", action=action, number=number, http=code, said=said, took_ms=round(1000 * (time.time() - t))); return said

    def stops(self): return open(self.log, errors="replace").read().count(STOP)
    async def totals(self, tries=40):
        for _ in range(tries):
            t = await self.ask("check", limit=10)
            if isinstance(t, dict) and "started" in t: return t
            await asyncio.sleep(0.5)
        return "the actor does not answer"
    def down(self):
        if hasattr(self, "p"): self.p.kill(); self.p.wait()
        for w in self.wires: w.close()


async def orphan(c, action, saved="1", numbered=False, watch=35, **env):
    await c.up(DURABLE=saved, **env)
    await c.totals()
    beside = asyncio.create_task(c.ask("order", dict(text="beside", wait_ms=8000), "beside" if numbered else None, 90)); await asyncio.sleep(1)
    asked = asyncio.create_task(c.ask(action, dict(text="x", wait_ms=0), "x" if numbered else None, 90))
    others, end, i = [], time.time() + watch, 0
    while time.time() < end:    # new callers of the same actor
        await asyncio.sleep(4); i += 1; others.append(await c.ask("order", dict(text=f"new-{i}", wait_ms=200), f"new-{i}" if numbered else None, 20))
    before = c.stops(); t = await c.totals()
    r = dict(stops=before, in_s=watch, call=await asked if asked.done() else "no answer yet", beside=await beside if beside.done() else "no answer yet", new_calls=dict(collections.Counter(str(o)[:60] for o in others)), totals=t)
    for _ in range(30):    # does the parent help?
        if isinstance(a := await c.ask("adopt", limit=10), dict) and "text" in a: break
        await asyncio.sleep(1)
    await asyncio.sleep(12); s = c.stops(); await asyncio.sleep(8)
    return r | dict(after_the_parent_came=await c.totals(), stops_since=c.stops() - s)


async def old(c, saved="1", numbered=False):
    """The owner sleeps while the call waits. The actor moves, the missing parent comes, and the call goes on at the new owner, where nothing is wrong. Then the old one wakes and tries the same,
    and in its old data the parent is still missing: nobody may hear of that."""
    await c.up(DURABLE=saved); await c.totals(); a, alog = c.p, c.log
    asked = asyncio.create_task(c.ask("late", dict(text="x", wait_ms=4000), "x" if numbered else None, 90)); await asyncio.sleep(1.5); a.send_signal(signal.SIGSTOP)
    b = Case(c.folder, c.engine, c.name); b.log_name, b.pool = c.name + "-new", c.name
    try:
        await b.up(DURABLE=saved, nodes=2); t = time.time()
        while time.time() - t < 70 and not (isinstance(x := await b.ask("adopt", limit=8), dict) and "text" in x): await asyncio.sleep(0.5)
        moved = round(time.time() - t); await asyncio.sleep(12); before = await b.totals()
    finally: a.send_signal(signal.SIGCONT)
    await asyncio.sleep(12); log = open(alog, errors="replace").read()
    try: said = await asyncio.wait_for(asked, 30)
    except asyncio.TimeoutError: said = "no answer yet"
    r = dict(moved_after_s=moved, caller=said, the_old_one_heard_the_refusal=log.count("FOREIGN KEY constraint failed"), totals_before_it_woke=before, totals=await b.totals(), stops_old=c.stops(), stops_new=b.stops())
    if numbered: r["asked_again"] = await b.ask("late", dict(text="x", wait_ms=4000), "x", 30)
    b.down(); return r


SPEED = [x.split("=") for x in os.environ.get("LAB_SPEED", "").split(",") if x]    # NAME=server,NAME=server
async def speed(c, n, rounds=6, seconds=3, saved="1", numbered=False):
    """Calls for each second with n callers at once on one actor, each asks again as soon as it has its answer. The servers take turns."""
    if len(SPEED) < 2: return dict(did_not_run="LAB_SPEED names no two servers")
    cases, got = [], {}
    try:
        for name, path in SPEED:
            k = Case(c.folder, c.engine, f"{c.name}-{name}"); k.server = os.path.abspath(path); cases.append(k); got[name] = []; await k.up(DURABLE=saved); await k.totals()
        for i in range(rounds):
            for (name, _), k in list(zip(SPEED, cases))[::1 if i % 2 else -1]:
                end, done, bad = time.time() + seconds, 0, 0
                async def caller(j):
                    nonlocal done, bad
                    m = 0
                    while time.time() < end:
                        m += 1; id = f"r{i}-{j}-{m}"; x = await k.ask("order", dict(text=id, wait_ms=0), id if numbered else None, 30)
                        if isinstance(x, dict) and ("text" in x or x.get("frozen_call") == "answered"): done += 1
                        else: bad += 1
                t = time.time(); await asyncio.gather(*(caller(j) for j in range(n))); got[name].append([round(done / (time.time() - t), 1), bad])
        return {name: dict(calls_each_second=[x[0] for x in v], middle=sorted(x[0] for x in v)[len(v) // 2], bad=sum(x[1] for x in v), stops=k.stops()) for (name, v), k in zip(got.items(), cases)}
    finally:
        for k in cases: k.down()


async def queue(c, n, delay=0, cut=0, numbered=False, saved="1", watch=50):
    await c.up(delay / 1000, DURABLE=saved); await c.totals()
    jobs = [asyncio.create_task(c.ask("order", dict(text=f"o-{i}", wait_ms=1000), f"o-{i}" if numbered else None, watch + 60)) for i in range(n)]
    if cut: await asyncio.sleep(0.1); c.wire.cut(); await asyncio.sleep(cut); c.wire.heal()
    t, end = time.time(), time.time() + watch
    await asyncio.wait(jobs, timeout=watch); took = time.time() - t; c.wire.delay = 0
    last = None
    while time.time() < end + 25:
        last = await c.totals()
        if isinstance(last, dict) and last["started"] == last["finished"]: break
        await asyncio.sleep(2)
    said = collections.Counter("answered" if isinstance(s, dict) and (s.get("text") or s.get("frozen_call") == "answered") else str(s.get("frozen_call") if isinstance(s, dict) else s) for s in (j.result() if j.done() else "no answer yet" for j in jobs))
    for j in jobs: j.cancel()
    return dict(calls=n, stops=c.stops(), callers=dict(said), last_answer_s=round(took, 1), totals=last)


NOT = dict({n: "not_offered" for n in "create_new resolve gateway_url connect events fetch fetch_stream socket stream info connections plans".split()}, transaction="no_transactions")
async def doors(c, image="nosy", numbered=False, saved="1", **more):
    d = os.environ.get("LAB_DOORS", lab.ROOT + "/build/lab/doors"); c.server, c.image, c.actor = d + "/server", f"{d}/{image}.elf", "nosy"
    await c.up(DURABLE=saved, **more); said = await c.ask("pry", dict(text="x", wait_ms=1), "x" if numbered else None)
    got = await c.ask("told"); lines = dict(l.split(": ", 1) for l in got["text"].split("\n")) if isinstance(got, dict) and "text" in got else {}
    return dict(call=said, stops=c.stops(), wrong=[f"{n}: {lines.get(n)}" for n, code in NOT.items() if not lines.get(n, "").startswith(f"wall.{code} ")] + [x for x in [f"cancelled: {lines.get('cancelled')}"] if x != "cancelled: false"] + [f"{len(lines)} lines"] * (len(lines) != 14), transaction=lines.get("transaction"))


CASES = {**{f"orphan-{n}": (orphan, a) for n, a in dict(row=dict(action="orphan"), first=dict(action="first"), **{"first-number": dict(action="first", numbered=True)}, number=dict(action="orphan", numbered=True), unsaved=dict(action="orphan", saved=None), strict=dict(action="strict")).items()},
    "orphan-row-backtrace": (orphan, dict(action="orphan", RUST_BACKTRACE="1")), "orphan-number-backtrace": (orphan, dict(action="orphan", numbered=True, RUST_BACKTRACE="1")),    # then Rivet's text about the refusal ends with a backtrace
    "orphan-old": (old, {}), "orphan-old-number": (old, dict(numbered=True)), "orphan-old-unsaved": (old, dict(saved=None)),
    **{f"queue-{n}": (queue, a) for n, a in {"100": dict(n=100), "200": dict(n=200), "1000": dict(n=1000), "100-cut3": dict(n=100, cut=3), "200-cut1": dict(n=200, cut=1), "200-cut3": dict(n=200, cut=3), "100-far": dict(n=100, delay=25), "129-far": dict(n=129, delay=25), "200-far": dict(n=200, delay=25),
        "200-far-number": dict(n=200, delay=25, numbered=True), "200-cut3-number": dict(n=200, cut=3, numbered=True), "200-far-unsaved": dict(n=200, delay=25, saved=None), "129": dict(n=129), "1000-far": dict(n=1000, delay=25, watch=280),
        "129-number": dict(n=129, numbered=True), "200-number": dict(n=200, numbered=True), "1000-number": dict(n=1000, numbered=True), "129-far-number": dict(n=129, delay=25, numbered=True), "1000-far-number": dict(n=1000, delay=25, numbered=True, watch=280)}.items()},
    **{f"speed-{n}{w}": (speed, dict(n=n) | a) for w, a in {"": {}, "-number": dict(numbered=True), "-unsaved": dict(saved=None)}.items() for n in (1, 16, 64)},
    **{f"doors-{n}": (doors, a) for n, a in dict(saved={}, unsaved=dict(saved=None), number=dict(numbered=True), planted=dict(image="nosy-planted")).items()}}


async def main():
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]; resource.setrlimit(resource.RLIMIT_NOFILE, (hard if 0 < hard < 60000 else 60000, hard))    # 1000 callers, each through a wire
    names = [n for n in CASES if any(fnmatch.fnmatch(n, a) for a in sys.argv[1:] or ["*"])]
    if not names: sys.exit("no such case")
    folder = f"{lab.ROOT}/build/lab/runs/stops-{time.strftime('%m%dT%H%M%S')}"; os.makedirs(folder)
    print("notes in", folder, "engine", lab.sha(lab.ENGINE), "server", lab.sha(lab.SERVER), "image", lab.sha(lab.IMAGE), flush=True)
    e = lab.Engine(folder, int(os.environ.get("LAB_PORT", 27420)), node_lost_threshold=7000, actor_stop_threshold=7000); await e.start()
    room = asyncio.Semaphore(int(os.environ.get("LAB_ROOM", 5)))
    async def one(n):
        go, args = CASES[n]
        async with room:
            c = Case(folder, e, n)
            try: r = await go(c, **args)
            except Exception as x: r = dict(did_not_run=f"{type(x).__name__}: {x}"[:300])
            finally: c.down()
            c.write("result", **r); print(n, json.dumps(r), flush=True)
    try: await asyncio.gather(*map(one, names))
    finally: e.stop()

if __name__ == "__main__": asyncio.run(main())
