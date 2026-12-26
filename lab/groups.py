"""What does Rivet do with a transaction that stays open? lab/groups.c does the steps, this program says which ones, and disturbs it. No runner, no Blood.

usage: LAB_GROUPS=server lab/groups.py [NAME]...      the cases below, * works; LAB_PORT, RIVET_ENGINE, LAB_ROOM (cases at once, 4)
Each case has its own pool, actor and server process; the engine is shared. It prints every step with what the server heard, and nothing here is a verdict. Notes in build/lab/runs/groups-*
"""
import collections, asyncio, fnmatch, json, os, signal, statistics, subprocess, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab

GROUPS = os.path.abspath(os.environ.get("LAB_GROUPS", lab.ROOT + "/build/lab/groups"))
MiB = 1 << 20
row = lambda n: f"INSERT INTO rows VALUES ({n})"
ONE = f"INSERT INTO big WITH RECURSIVE a (n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM a WHERE n < 140) SELECT randomblob({MiB}) FROM a"    # one statement of 140 MiB
ROWS = "r SELECT group_concat(n, ' ') FROM rows"


class Server:
    def __init__(self, case, name, port, **env):
        self.log = f"{case.folder}/{case.name}.{name}.log"
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("RIVET", "LAB_"))}
        self.p = subprocess.Popen([GROUPS], env=clean | dict(RIVET_ENDPOINT=f"http://127.0.0.1:{port}", RIVET_TOKEN=lab.TOKEN, RIVET_POOL=case.name) | env, stdout=open(self.log, "w"), stderr=subprocess.STDOUT)
    def lines(self, **match): return [x for x in (json.loads(l) for l in open(self.log, errors="replace") if l.startswith("{") and l.endswith("}\n")) if all(x[k] == v for k, v in match.items())]
    async def until(self, limit, **match):
        end = time.time() + limit
        while time.time() < end:
            if x := self.lines(**match): return x[0]
            await asyncio.sleep(0.02)
        return None
    async def ready(self):
        for _ in range(300):
            if "ready" in open(self.log).read(): return self
            if self.p.poll() is not None: raise RuntimeError(open(self.log).read()[-500:])
            await asyncio.sleep(0.1)
        raise RuntimeError("the server did not come")
    def story(self, job):
        for x in self.lines(job=job):
            if x["what"] == "end": continue
            yield f"    {job}: {x['what'][:70]:70} {x['ms']:8.0f} ms  " + (f"{x['error'] or 'status ' + str(x['status'])}: {x['text'][:300]} {x['more'][:300]} " if x["status"] else "ok ") + x["rows"][:200]


class Case:
    def __init__(self, folder, engine, name): self.folder, self.engine, self.name, self.h, self.wires, self.servers, self.asked, self.n, self.out = folder, engine, name, self, [], [], [], 0, []
    def write(self, *a, **k): pass    # lab.Wire tells its story here
    def say(self, *text): self.out.append("    " + " ".join(map(str, text)))
    async def server(self, name="a", delay=0, wire=False, **env):
        port = self.engine.port
        if delay or wire: self.wire = await lab.Wire().start(self, port); self.wire.delay = delay; port = self.wire.port
        s = Server(self, name, port, **env); self.servers.append(s); return await s.ready()
    def ask(self, job, *steps, key="k"):
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.name}-{key}", "rvt-pool": self.name})
        async def go():
            try: return await lab.http(self.engine.port, "POST", f"/gateway/groups/action/do?{q}", {"args": [";".join((job,) + steps)]}, 170)
            except (OSError, asyncio.TimeoutError) as e: return 0, type(e).__name__
        t = asyncio.create_task(go()); self.asked.append(t); return t
    async def do(self, s, job, *steps, limit=120, key="k", quiet=False):
        self.ask(job, *steps, key=key)
        if not await s.until(limit, job=job, what="end"): self.say(f"{job}: did not end in {limit} s")
        if not quiet: self.out += s.story(job)
    async def until_there(self, s, limit=60):    # the actor is at this server
        t = time.time()
        while time.time() - t < limit and not s.lines(job="hello", what="end"): self.ask("hello", "wait 1"); await asyncio.sleep(2)
    async def look(self, s, job="then", key="k"): await self.do(s, job, ROWS, "begin 0", "x " + row(900 + self.n), "commit", ROWS, key=key); self.n += 1    # does the actor go on?
    def down(self):
        for t in self.asked: t.cancel()
        for s in self.servers:
            if s.p.poll() is None: s.p.kill(); s.p.wait()
        for w in self.wires: w.close()


async def steps(c, *steps):
    s = await c.server(); await c.do(s, "a", *steps); await c.look(s)

async def doubt(c, lost):    # what a commit says of which nobody knows whether it happened. `lost`: the request, or the answer
    s = await c.server(wire=True); c.ask("a", "begin 0", "x " + row(1), "wait 1500", "commit", ROWS, "wait 1000", ROWS); await s.until(20, job="a", step=2); await asyncio.sleep(0.5)
    if lost == "request": c.wire.cut()
    else: c.wire.mute = True
    await s.until(20, job="a", step=3); await asyncio.sleep(1)
    for t in list(c.wire.tasks): t.cancel()
    c.wire.mute = False; c.wire.heal(); await s.until(90, job="a", what="end"); c.out += s.story("a"); await c.look(s)

async def limit(c, *after):    # 2 s, nobody ends it; others wait for it from 0.5 s on, and new ones come later
    s = await c.server(); c.ask("a", "begin 2000", "x " + row(1), "wait 4000", *after, ROWS); await asyncio.sleep(0.7)
    c.ask("waits", "r " + row(100)); c.ask("waits-to-begin", "begin 0", "x " + row(101), "commit"); c.ask("five", "par 5 INSERT INTO beats VALUES (1)")
    await s.until(20, job="a", step=1); await asyncio.sleep(2.5); c.ask("later", "r " + row(102))
    await s.until(30, job="a", what="end"); await asyncio.sleep(1)
    for j in ("a", "waits", "waits-to-begin", "five", "later"): c.out += s.story(j)
    await c.look(s)

async def edge(c, delay=0.05):    # the commit leaves shortly before the limit, on a slow way: is what it says true?
    s = await c.server(delay=delay); await c.do(s, "warm", ROWS, quiet=True)
    for i, ms in enumerate((1400, 1600, 1700, 1750, 1800, 1850, 1900, 1950, 1980, 2000)):
        await c.do(s, f"e{ms}", "begin 2000", "x " + row(i), f"wait {ms}", "commit", f"r SELECT count(*) FROM rows WHERE n = {i}", quiet=True)
        b, x, w, k, r = s.lines(job=f"e{ms}")[:5]; c.say(f"commit sent {w['at'] - b['at']:.0f} ms after the transaction was open: {k['error'] or 'ok'} after {k['ms']:.0f} ms, rows there: {r['rows'] or r['error']}")
    await c.look(s)

async def crowd(c, hold, n):
    s = await c.server(); c.ask("a", "begin 0", "x " + row(1), f"wait {hold}", "commit"); await s.until(20, job="a", step=2)
    await c.do(s, "crowd", f"par {n} INSERT INTO beats VALUES (1)", "r SELECT count(*) FROM beats"); c.out += s.story("a")

async def job(c, hold, groups):    # the repeating job, every 5 s, beside one group after the other
    s = await c.server(); await c.do(s, "a", "cron 5000"); await s.until(15, job="beat")
    await c.do(s, "g", *(["begin 0", "x INSERT INTO beats VALUES (0)", f"wait {hold}", "commit", "wait 20"] if hold else ["wait 1000"]) * groups, quiet=True, limit=100); await asyncio.sleep(6)
    f = [x["at"] for x in s.lines(job="beat", what="fires")]; w = [round(x["ms"]) for x in s.lines(job="beat", what="write")]; bad = [x for x in s.lines() if x["status"]]
    c.say(f"{groups} groups of {hold} ms: the job came {len(f)} times, from one to the next {[round(b - a) for a, b in zip(f, f[1:])]} ms; its own write took {w} ms; failures {[(x['job'], x['what'], x['error']) for x in bad]}")

async def sleep(c, *first):    # the actor may sleep after 2 s without work; the group is open for 8
    s = await c.server(SLEEP_MS="2000"); c.ask("a", *first, "begin 0", "x " + row(1), "wait 8000", "x " + row(2), "commit", ROWS)
    b = await s.until(20, job="a", step=len(first) + 1); await s.until(40, job="a", what="end"); c.out += s.story("a"); await asyncio.sleep(6)
    c.say("the actor, seconds after the group was opened:", [(x["what"], round((x["at"] - b["at"]) / 1000, 1)) for x in s.lines(job="actor")]); await c.look(s)

async def leave(c, open_, by_itself=False):    # SIGTERM: how long until it is empty?
    a = await c.server("a"); c.ask("a", *((["begin 0", "x " + row(1), "x " + row(2)] if open_ else ["r " + row(1)]) + (["wait 1500", "rollback"] if by_itself else ["wait 100000"] * open_))); await a.until(20, job="a", step=3 if open_ else 1)
    b = await c.server("b"); a.p.send_signal(signal.SIGTERM); left = await a.until(100, job="server", what="has left"); t = a.lines(job="server", what="is told to leave")[0]["at"]
    c.say("seconds after it was told to leave:", [(x["what"], round((x["at"] - t) / 1000, 2)) for x in a.lines() if x["at"] >= t and x["job"] != "a" and x["what"] != "is told to leave"], "" if left else "NOT EMPTY after 100 s"); c.out += a.story("a")
    await c.look(b)

async def old(c, what):    # asleep after two of three statements, the actor moves, it goes on
    a = await c.server("a"); c.ask("a", "begin 0", "x " + row(1), "x " + row(2), "wait 1500", what, "commit", "rollback", ROWS); await a.until(20, job="a", step=3); await asyncio.sleep(0.3)
    a.p.send_signal(signal.SIGSTOP); b = await c.server("b"); t = time.time()
    try:
        while time.time() - t < 60 and not b.lines(job="new", what="end"): c.ask("new", "r " + row(50), ROWS); await asyncio.sleep(3)
        c.say(f"the actor is at the new owner after {time.time() - t:.0f} s"); c.out += list(b.story("new"))[:2]
    finally: a.p.send_signal(signal.SIGCONT)
    await a.until(30, job="a", what="end"); c.out += a.story("a"); c.say("the old one's actor:", [x["what"] for x in a.lines(job="actor")]); await c.look(b)

async def broken(c, cut, *after):    # every connection to the engine breaks in the middle of a group; `cut`: s until a new one is possible
    s = await c.server(wire=True); c.ask("a", "begin 0", "x " + row(1), "x " + row(2), "wait 1000", *after, ROWS); await s.until(20, job="a", step=3); await asyncio.sleep(0.3)
    if cut: c.wire.cut()
    for t in list(c.wire.tasks): t.cancel()
    if cut: await asyncio.sleep(cut); c.wire.heal()
    if not await s.until(60, job="a", what="end"): c.say("a: did not end in 60 s")
    c.out += s.story("a"); c.say("the actor:", [x["what"] for x in s.lines(job="actor")]); await c.look(s)

async def new(c, *steps, times=10):    # the first action of a new actor; the server dies right after it
    seen = []
    for i in range(times):
        a = await c.server(f"a{i}"); c.ask("a", *steps, "die", key=f"k{i}"); await asyncio.to_thread(a.p.wait, 60)
        told = [x["error"] or "ok" for x in a.lines(job="a") if x["what"] == "commit"]; seen.append([told, a])
    b = await c.server("b")
    async def one(i):
        t = time.time()
        while time.time() - t < 60 and not b.lines(job=f"l{i}", what="end"): c.ask(f"l{i}", ROWS, key=f"k{i}"); await asyncio.sleep(4)
        x = b.lines(job=f"l{i}"); return x[0]["rows"].strip() or x[0]["error"] or "none" if x else "no answer"
    got = await asyncio.gather(*map(one, range(times)))
    c.say(f"{times} new actors: the commits said {[x[0] for x in seen]}, rows at the next server {got}; tables made again there: {len(b.lines(job='actor', what='is created'))} times")

async def speed(c, delay, times=15):
    s = await c.server(delay=delay / 1000); await c.do(s, "warm", "x", "r CREATE TABLE place (id INTEGER PRIMARY KEY, body BLOB)", "r INSERT INTO place VALUES (1, zeroblob(4096))", quiet=True)
    save, ins, n = "x UPDATE place SET body = randomblob(4096) WHERE id = 1", "x INSERT INTO beats VALUES (1)", 0
    kinds = {"ten statements in one group, one save": ["begin 0"] + [ins] * 10 + [save, "commit"], "ten statements, each with its save": ["begin 0", ins, save, "commit"] * 10, "ten statements, not saved": ["r INSERT INTO beats VALUES (1)"] * 10}
    took = {k: [] for k in kinds}; hears = {k: [] for k in kinds}
    for i in range(times):
        for k, x in kinds.items():
            n += 1; c.ask(f"n{n}", *["r SELECT 1", "wait 1"] * 100); await s.until(20, job=f"n{n}", step=3); await c.do(s, f"g{n}", *x, quiet=True)    # a neighbour that reads all the time
            end = s.lines(job=f"g{n}", what="end")[0]; took[k].append(end["ms"]); hears[k] += [y["ms"] for y in s.lines(job=f"n{n}", what="r SELECT 1") if end["at"] - end["ms"] < y["at"] and y["at"] - y["ms"] < end["at"]]
            await s.until(60, job=f"n{n}", what="end")
    bad = [x for x in s.lines() if x["status"] and x["job"] != "warm"]
    for k in kinds: h = sorted(hears[k]); c.say(f"{k:38} {len(took[k])} calls, middle {statistics.median(took[k]):6.1f} ms (from {min(took[k]):.1f} to {max(took[k]):.1f}); a neighbour's read: middle {h[len(h) // 2]:.1f}, longest {h[-1]:.1f} ms ({len(h)})")
    c.say("failures:", len(bad), "| the engine's messages are", delay, "ms later in each direction")


CASES = {
    "1-refused": (steps, "r PRAGMA foreign_keys", "begin 0", "x " + row(1), "x INSERT INTO child VALUES (9)", "commit", ROWS, "r SELECT count(*) FROM child", "rollback"),
    "1-alone": (steps, "r INSERT INTO child VALUES (9)", "r SELECT count(*) FROM child"),
    "1-doubt-request": (doubt, "request"), "1-doubt-answer": (doubt, "answer"),
    "2-or-rollback": (steps, "begin 0", "x " + row(1), "x " + row(2), "x INSERT OR ROLLBACK INTO rows VALUES (1)", "x " + row(3), "commit", "rollback", ROWS),
    "2-trigger": (steps, "begin 0", "x " + row(1), "x INSERT INTO t VALUES (666)", "x " + row(3), "x " + row(4), "commit", "rollback", ROWS),
    "2-trigger-then-rollback": (steps, "begin 0", "x " + row(1), "x INSERT INTO t VALUES (666)", "x " + row(3), "rollback", ROWS),
    "2-plain": (steps, "begin 0", "x " + row(1), "x " + row(1), "x " + row(3), "commit", ROWS),
    "3-over-commit": (steps, "begin 0", "x " + row(1), f"many 140 {MiB}", "x SELECT count(*) FROM big", "commit", "rollback", ROWS, "r SELECT count(*) FROM big"),
    "3-over-rollback": (steps, "begin 0", "x " + row(1), f"many 140 {MiB}", "rollback", ROWS, "r SELECT count(*) FROM big"),
    "3-over-small": (steps, "begin 0", "x " + row(1), "many 9000 16000", "x SELECT count(*) FROM big", "commit", "rollback", ROWS, "r SELECT count(*) FROM big"),
    "3-over-one": (steps, "begin 0", "x " + row(1), "x " + ONE, "commit", ROWS, "r SELECT count(*) FROM big"),
    "3-over-alone": (steps, "r " + ONE, "r SELECT count(*) FROM big"),
    "3-under": (steps, "begin 0", "x " + row(1), f"many 100 {MiB}", "commit", ROWS, "r SELECT count(*) FROM big"),
    "4-limit-statement": (limit, "x " + row(2), "commit"), "4-limit-commit": (limit, "commit"), "4-limit-rollback": (limit, "rollback"), "4-limit-release": (limit, "release"), "4-edge": (edge,),
    "5-1s-100": (crowd, 1000, 100), "5-1s-200": (crowd, 1000, 200), "5-3s-200": (crowd, 3000, 200),
    "6-job-none": (job, 0, 30), "6-job-1s": (job, 1000, 30), "6-job-12s": (job, 12000, 2), "6-sleep-in-the-call": (sleep,), "6-sleep-after-the-answer": (sleep, "reply"),
    "7-leave-open": (leave, True), "7-leave-rolls-back": (leave, True, True), "7-leave-none": (leave, False),
    **{f"8-old-{n}": (old, w) for n, w in {"write": "x " + row(3), "read": "x SELECT count(*) FROM rows", "read-outside": "r SELECT count(*) FROM rows", "commit": "commit", "rollback": "rollback", "refused": "x INSERT INTO child VALUES (9)"}.items()},
    "9-broken-statement": (broken, 0, "x " + row(3), "commit"), "9-broken-commit": (broken, 0, "commit"), "9-broken-rollback": (broken, 0, "rollback"), "9-broken-3s": (broken, 3, "x " + row(3), "commit"),
    "10-new-commit": (new, "begin 0", "x " + row(1), "x " + row(2), "commit"), "10-new-open": (new, "begin 0", "x " + row(1), "x " + row(2)),
    "11-speed-near": (speed, 0), "11-speed-far": (speed, 5),
}


READ = "SELECT count(*), sum(length(hex(body))) FROM big"    # 8 MB, and none of it is in the memory of a server that has just started
async def page(c, how, way="r", wait=0):
    """A statement reads pages from the engine, and that fails in the middle. What does it hear?"""
    a = await c.server("a"); await c.do(a, "fill", "begin 0", "many 400 20000", "commit", quiet=True); a.p.kill(); a.p.wait(); await asyncio.sleep(wait)
    if how in ("gone", "blink"): c.engine.restart(); await c.engine.healthy()
    b = await c.server("b", delay=0.02, wire=True); tx = way == "x"
    await c.until_there(b)
    c.ask("b", *(["begin 0", "x " + row(1)] if tx else []), "wait 1500", f"{way} {READ}", *(["wait 3000"] if how == "blink" else []), f"{way} " + row(2), *(["commit", "rollback"] if tx else []), ROWS); objects = c.engine.folder + "/depot/objects"
    if how == "old":
        await asyncio.sleep(1); b.p.send_signal(signal.SIGSTOP); n = await c.server("n"); t = time.time()
        try:
            while time.time() - t < 60 and not n.lines(job="new", what="end"): c.ask("new", "r " + row(50), ROWS); await asyncio.sleep(3)
            c.say(f"the actor is at the new owner after {time.time() - t:.0f} s")
        finally: b.p.send_signal(signal.SIGCONT)
    elif how in ("gone", "blink"): os.rename(objects, objects + "-away"); os.makedirs(objects)
    await b.until(30, job="b", what="wait 1500"); await asyncio.sleep(0.15)
    if how in ("snap", "cut"):
        if how == "cut": c.wire.cut()
        for t in list(c.wire.tasks): t.cancel()
        if how == "cut": await asyncio.sleep(5); c.wire.heal()
    elif how == "mute": c.wire.mute = True; await b.until(45, job="b", what=f"{way} {READ}"); c.wire.mute = False; [t.cancel() for t in list(c.wire.tasks)]
    elif how == "engine": c.engine.p.kill(); c.engine.p.wait(); c.engine.restart(); await c.engine.healthy()
    if how == "blink": await b.until(60, job="b", what=f"{way} {READ}")    # back as soon as the statement has failed
    else: ended = await b.until(100, job="b", what="end")
    if how in ("gone", "blink"): os.rmdir(objects) if not os.listdir(objects) else os.rename(objects, objects + "-new"); os.rename(objects + "-away", objects)
    if how == "blink": ended = await b.until(40, job="b", what="end")
    c.out += b.story("b"); c.say("" if ended else "b: did not end in 100 s", "the actor:", [(x["what"], round(x["at"] - b.lines(job="b", what="wait 1500")[0]["at"])) for x in b.lines(job="actor")], "ms after the read began")
    await c.do(n if how == "old" else b, "then", "r " + READ, ROWS, limit=30)

CASES |= {f"page-{n}{'-inside' * (w == 'x')}": (page, n, w) + ((15,) if n in ("gone", "blink") else ()) for n in ("read", "snap", "cut", "mute", "old", "engine", "gone", "blink") for w in "rx"}    # -engine, -gone and -blink hurt the engine: run each alone



async def hang(c, what, stop=False, hold=100, lost=False):
    """The connection to the engine is held (nothing passes, nobody is told, it is not closed) while a request is under way; or only that one request is `lost` and all else passes. When is it answered?
    `stop`: 3 s later the actor is asked to end. When does its end come, and what about the answer? LAB_LOST=default: the engine's own limits, 40 s, instead of our short ones."""
    if what == "read":
        a = await c.server("a"); await c.do(a, "fill", "begin 0", "many 100 20000", "commit", quiet=True); a.p.kill(); a.p.wait()
    port = c.engine.port; c.wire = await lab.Wire().start(c, port, frames=lost); b = Server(c, "b", c.wire.port); c.servers.append(b); await b.ready(); await c.until_there(b, 100)
    first = [] if what in ("read", "write", "cron") else ["begin 0", "x " + row(1)]
    one = {"read": "r " + READ, "write": "r " + row(2), "commit": "commit", "inside": "x " + row(3), "begin": "commit", "cron": "cron 5000"}[what]
    if what == "cron": await c.do(b, "before", "cron 6000", quiet=True)
    _, x = await lab.http(port, "GET", "/actors?" + urllib.parse.urlencode(dict(namespace="default", name="groups", key=f"{c.name}-k"))); me = x["actors"][0]["actor_id"].encode()
    c.ask("h", *first, "wait 2000", one, ROWS); await b.until(20, job="h", step=len(first)) if first else await asyncio.sleep(0.5)
    if what == "begin": c.ask("behind", "wait 2200", "begin 0", "x " + row(4), "commit")
    if stop: c.ask("s", "wait 5000", "stop"); c.ask("after-stop", "wait 7000", "r " + row(5))
    else: c.ask("at-35", "wait 35000", "r " + row(6)); c.ask("at-70", "wait 70000", "r " + row(7))
    await asyncio.sleep(1.2); t = time.time() * 1000
    if lost: c.wire.catch = lambda body: me in body
    else: c.wire.cut()
    jobs = ["h"] + ["behind"] * (what == "begin") + (["s", "after-stop"] if stop else ["at-35", "at-70"]); end = time.time() + hold + 45; healed = False
    while time.time() < end and not (all(b.lines(job=j, what="end") for j in jobs) and (not stop or b.lines(job="actor", what="has ended")) and healed):
        await asyncio.sleep(0.2)
        if not healed and time.time() * 1000 - t > hold * 1000: healed = True; c.wire.heal()
        if lost and not stop and all(b.lines(job=j, what="end") for j in jobs): break
    c.say(f"seconds after {'the request was lost' if lost else f'the connection was held, for {hold} s'}")
    for x in sorted((x for x in b.lines() if x["at"] > t and x["job"] in jobs + ["actor", "server"] and not x["what"].startswith("wait") and x["what"] != "end"), key=lambda x: x["at"]):
        c.say(f"{(x['at'] - t) / 1000:7.1f}  {x['job']:10} {x['what'][:52]:52} waited {x['ms'] / 1000:5.1f} s  {(x['error'] or 'status ' + str(x['status'])) + ' ' + x['more'][-90:] if x['status'] else 'ok'} {x['rows'][:60]}")
    c.say("never ended:", [j for j in jobs if not b.lines(job=j, what="end")]); 
    if not healed: c.wire.heal()
    c.say("at this server the actor", [(x["what"], round((x["at"] - t) / 1000, 1)) for x in b.lines(job="actor")]); b.p.kill(); b.p.wait(); n = await c.server("n"); await c.until_there(n); await c.do(n, "then", ROWS, limit=20)    # the truth


CASES |= {f"hang-{w}": (hang, w) for w in ("read", "write", "commit", "inside", "begin", "cron")} | {f"hang-{w}-stop": (hang, w, True) for w in ("read", "write", "commit", "inside", "begin", "cron")}
async def end(c, busy, after=25):
    """The actor is asked to end, everything is well, and an action of it is busy for so many ms. Does Rivet say that the actor has ended? When does it serve again?"""
    s = await c.server(); await c.do(s, "warm", ROWS, quiet=True)
    if busy: c.ask("busy", f"wait {busy}", ROWS); await asyncio.sleep(0.5)
    c.ask("s", "stop"); await s.until(10, job="s", what="stop"); t = s.lines(job="s", what="stop")[0]["at"]; i = 0
    while time.time() * 1000 - t < busy + 1000 * after: i += 1; c.ask(f"new-{i}", "r " + row(i)); await asyncio.sleep(2)
    for x in s.lines():
        if x["at"] >= t and (x["job"] in ("actor", "busy") and x["what"] != "end"): c.say(f"{(x['at'] - t) / 1000:7.1f}  {x['job']:8} {x['what'][:40]:40} {x['error'] or 'ok'}")
    new = [x for x in s.lines() if x["job"].startswith("new-") and x["what"].startswith("r ")]; c.say("new calls ran at", [round((x["at"] - t) / 1000, 1) for x in new if not x["status"]][:4], "...; refused:", dict(collections.Counter(x["error"] for x in new if x["status"])))
    c.say("starts", len(s.lines(job="actor", what="starts")), "ends", len(s.lines(job="actor", what="has ended")))


CASES |= {"end-idle": (end, 0), "end-busy-5s": (end, 5000), "end-busy-40s": (end, 40000)}
CASES |= {f"hang-{w}-lost{'-stop' * st}": (hang, w, st, 100, True) for w in ("read", "write", "commit") for st in (False, True)} | {"hang-write-stop-15s": (hang, "write", True, 15), "hang-write-15s": (hang, "write", False, 15)}


async def main():
    names = [n for n in CASES if any(fnmatch.fnmatch(n, a) for a in sys.argv[1:] or ["*"])]
    if not names: sys.exit("no such case")
    folder = f"{lab.ROOT}/build/lab/runs/groups-{time.strftime('%m%dT%H%M%S')}-{os.getpid()}"; os.makedirs(folder)
    print("notes in", folder, "engine", lab.sha(lab.ENGINE), "server", lab.sha(GROUPS), flush=True)
    e = lab.Engine(folder, int(os.environ.get("LAB_PORT", 27430)), **({} if os.environ.get("LAB_LOST") == "default" else dict(node_lost_threshold=7000, actor_stop_threshold=7000))); await e.start()
    room, bad = asyncio.Semaphore(int(os.environ.get("LAB_ROOM", 4))), 0
    async def one(n):
        nonlocal bad
        go, *args = CASES[n]
        async with room:
            c = Case(folder, e, n)
            try: await go(c, *args)
            except Exception as x: bad += 1; c.say(f"DID NOT RUN: {type(x).__name__}: {x}"[:400])
            finally: c.down()
            print(n + "\n" + "\n".join(c.out), flush=True)
    try: await asyncio.gather(*map(one, names))
    finally: e.stop()
    print(len(names), "cases,", bad, "did not run"); sys.exit(bool(bad))

if __name__ == "__main__": asyncio.run(main())
