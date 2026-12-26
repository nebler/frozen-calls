"""Can one call, or many at once, stop an actor? And does what the server does not offer say so? Questions to the server as it is, without the lab in it:

  orphan-*   a saved call inserts a child without a parent, and the database checks that only at COMMIT (DEFERRABLE INITIALLY DEFERRED)
  queue-*    N saved calls of one actor at the same time, on an engine that is far away (every message DELAY ms later) or silent for a moment (CUT s).
             Rivet lets 128 requests of an actor wait and refuses the next one
  orphan-old* the owner sleeps during the call's wait and tries the refused commit after the actor has moved. Nobody may hear of it
  orphan-held* the same, but stopped between the statement and its commit: then the old owner does hear the refusal. Needs LAB_HELD, the server with lab/shim.c
  speed-N    calls for each second with N callers at once, two servers in turns (LAB_SPEED=name=server,name=server); run it alone, LAB_ROOM=1
  burst-N    N callers at once, each once, two or more servers in turns (LAB_SPEED): seconds until the last answer, and the engine's log records for each call. -far: 25 ms away. LAB_ROOM=1
  info-*     Context.info() of the kit for hard keys, before and after a wait, and at another server after a kill. LAB_INFO: the server; LAB_OLDER: one from before it (info-older); LAB_IMAGE: lab/info.blood
  text-*     a program fails with a text that is not UTF-8, after a write or before any; and a caller's number that is not UTF-8 (docs/rivet-errors.md, stories 1 to 3).
             LAB_IMAGE: the test program `probe` of tests/everypoint/guest.c
  doors-*    an actor in Blood reaches for everything of Rivet's kit that the server does not offer; `wrong` names each answer that is not wall.not_offered, no_plans or no_transactions.
             doors-planted must find some. lab/doors.sh builds the server and the images; LAB_DOORS is their folder

usage: LAB_BIN=server LAB_IMAGE=doubt.elf lab/stops.py [NAME]...      LAB_BIN is a server without lab/shim.c (tools/server/build.sh with RIVET=). Notes in build/lab/runs/stops-*
Each case has its own pool, server process and log. Beside it: does the actor still serve others? It prints what was seen; nothing here is a verdict about right or wrong.
"""
import asyncio, collections, fnmatch, json, os, re, resource, signal, subprocess, sys, time, urllib.parse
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

    async def ask(self, action, arg=None, number=None, limit=60, key=None):    # `key`: its parts
        key = [self.name] if key is None else key
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-pool": self.pool} | ({"rvt-key": ",".join(p.replace("\\", "\\\\").replace(",", "\\,") or "\\0" for p in key)} if key else {})); t = time.time()
        try: code, b = await lab.http(self.engine.port, "POST", f"/gateway/{self.actor}/action/{action}?{q}", {"args": ([arg] if arg is not None else []) + ([{"frozen_call": number, "frozen_reply": "value"}] if number else [])}, limit)
        except (OSError, asyncio.TimeoutError) as e: code, b = 0, type(e).__name__
        said = b["output"] if isinstance(b, dict) and "output" in b else b.get("code") if isinstance(b, dict) else b
        self.write("asked", action=action, number=number, http=code, said=said, took_ms=round(1000 * (time.time() - t))); return said

    def most(self): return max(map(int, re.findall(r'most at once (\d+)', open(self.log, errors='replace').read())), default=0)    # calls open at once in the server, by its own log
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


async def held(c, numbered=False):
    """The owner is stopped with the refused statement in its open transaction, just before the commit. The actor moves, and the missing parent comes. Then the old one sends its commit: its SQLite
    refuses it, from old data, and that refusal must not get out. LAB_HELD: the same server with lab/shim.c."""
    lines = f"{c.folder}/{c.name}.lab"; more = lambda name: dict(LAB_LOG=lines, LAB_SERVER=name, LAB_RUN=c.name, LAB_GO=c.folder + "/go", LAB_ALL="1")
    c.server = os.path.abspath(os.environ["LAB_HELD"]); await c.up(**more("A"), LAB_HOLD="row_sent:3:stop" if numbered else "before_commit:2:stop"); a, alog = c.p, c.log
    asked = asyncio.create_task(c.ask("orphan", dict(text="x", wait_ms=0), "x" if numbered else None, 90))
    for _ in range(100):
        if '"stop"' in open(lines).read(): break
        await asyncio.sleep(0.1)
    else: raise RuntimeError("the server did not reach its second commit")
    b = Case(c.folder, c.engine, c.name); b.log_name, b.server = c.name + "-new", c.server; t = time.time()
    try:
        await b.up(nodes=2, **more("B"))
        while time.time() - t < 70 and not (isinstance(x := await b.ask("adopt", limit=8), dict) and "text" in x): await asyncio.sleep(0.3)
        moved = round(time.time() - t); await asyncio.sleep(10); before = await b.totals()
    finally: a.send_signal(signal.SIGCONT)
    await asyncio.sleep(10); log = open(alog, errors="replace").read()
    try: said = await asyncio.wait_for(asked, 30)
    except asyncio.TimeoutError: said = "no answer yet"
    r = dict(moved_after_s=moved, caller=said, the_old_one_heard_the_refusal=log.count("FOREIGN KEY constraint failed"), said_not_committed="not_committed" in open(f"{c.folder}/{c.name}.jsonl").read(), totals_before_it_woke=before, totals=await b.totals(), stops_old=log.count(STOP), stops_new=b.stops())
    if numbered: r["asked_again"] = await b.ask("orphan", dict(text="x", wait_ms=0), "x", 30)
    b.down(); return r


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
async def speed(c, n, rounds=int(os.environ.get("LAB_ROUNDS", 6)), seconds=3, saved="1", numbered=False):
    """Calls for each second with n callers at once on one actor, each asks again as soon as it has its answer. The servers take turns."""
    if len(SPEED) < 2: return dict(did_not_run="LAB_SPEED names no two servers")
    cases, got = [], {}
    try:
        for name, path in SPEED:
            k = Case(c.folder, c.engine, f"{c.name}-{name}"); k.server = os.path.abspath(path); cases.append(k); got[name] = []; await k.up(DURABLE=saved); await k.totals()
        for i in range(rounds):
            for (name, _), k in (lambda x: x[i // 2 % len(x):] + x[:i // 2 % len(x)])(list(zip(SPEED, cases)))[::1 if i % 2 else -1]:
                end, done, bad = time.time() + seconds, 0, 0
                async def caller(j):
                    nonlocal done, bad
                    m = 0
                    while time.time() < end:
                        m += 1; id = f"r{i}-{j}-{m}"; x = await k.ask("order", dict(text=id, wait_ms=0), id if numbered else None, 30)
                        if isinstance(x, dict) and ("text" in x or x.get("frozen_call") == "answered"): done += 1
                        else: bad += 1
                t = time.time(); await asyncio.gather(*(caller(j) for j in range(n))); got[name].append([round(done / (time.time() - t), 1), bad])
        return {name: dict(calls_each_second=[x[0] for x in v], middle=sorted(x[0] for x in v)[len(v) // 2], bad=sum(x[1] for x in v), stops=k.stops(), most_open=k.most()) for (name, v), k in zip(got.items(), cases)}
    finally:
        for k in cases: k.down()


async def burst(c, n, rounds=5, delay=0, saved="1", watch=100):
    """n callers at once on one actor, each asks once and waits a second in between; round after round, the servers in turns."""
    from commits import counters
    if len(SPEED) < 2: return dict(did_not_run="LAB_SPEED names no two servers")
    records = lambda: sum(v for k, v in counters(c.engine.port).items() if k.startswith("depot_log_shard_disk_frames_total"))
    cases, got = [], {}
    try:
        for name, path in SPEED:
            k = Case(c.folder, c.engine, f"{c.name}-{name}"); k.server = os.path.abspath(path); cases.append(k); got[name] = []; await k.up(delay / 1000, DURABLE=saved); await k.totals()
        for i in range(rounds):
            for (name, _), k in list(zip(SPEED, cases))[::1 if i % 2 else -1]:
                before, t, took = records(), time.time(), []
                async def caller(j):
                    x = await k.ask("order", dict(text=f"r{i}-{j}", wait_ms=1000), None, watch)
                    if isinstance(x, dict) and "text" in x: took.append(time.time() - t)
                await asyncio.gather(*(caller(j) for j in range(n))); took.sort()
                got[name].append([round(took[-1], 2) if took else None, round(took[len(took) // 2], 2) if took else None, n - len(took), round((records() - before) / n, 2)])
        r = {}
        for (name, v), k in zip(got.items(), cases):
            t = await k.totals(); middle = lambda at: sorted(x[at] for x in v if x[at] is not None)[len([x for x in v if x[at] is not None]) // 2] if any(x[at] is not None for x in v) else None
            r[name] = dict(last_answer_s=[x[0] for x in v], middle_last=middle(0), middle_half=middle(1), records_a_call=middle(3), not_answered=sum(x[2] for x in v), stops=k.stops(), most_open=k.most(), totals=t)
        return r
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



KEYS = {"plain": ["plain"], "parts": ["a", "b", "c"], "quotes": ["say \"hi\"", "it's", "`x`"], "slashes": ["back\\slash\\", "a/b", "c,d", "\\0x"], "empty part": ["", "x", ""], "brackets": ["]", "[1,2]", "{\"a\":1}"],
    "control": ["line\nbreak", "tab\tand\rreturn", "bell\x07 one\x01 del\x7f back\x08 feed\x0c"], "letters": ["Z\u00fcrich", "\u65e5\u672c\u8a9e", "\U0001f600 and \U0001f1e9\U0001f1ea", "e\u0301", "\u2028\ufeff"], "looks like code": ["\\u0041", "\\n", "null", "true", "42", "4.0"],
    "long": ["x" * 1015], "long and wide": ["\U0001f600" * 250], "many parts": [str(i) for i in range(200)], "spaces": [" ", "  a  "], "no key": []}

async def info(c, saved="1", numbered=False, move=False, server=None):
    """A program asks who it is, before and after a wait of 12 s, for each of KEYS. With `move` its server is killed in between and another one goes on."""
    c.server = os.path.abspath(server or os.environ.get("LAB_INFO", c.server)); await c.up(DURABLE=saved, RIVET_REGION="here"); a = c.p; wait = 12000 if move else 300
    key = lambda k: [c.name] + KEYS[k] if k not in ("long", "long and wide", "no key") else KEYS[k]    # the cases share an engine; those three have their own actors in the first case that asks
    use = [k for k in KEYS if c.name in ("info-saved", "info-number-moved") or k not in ("long", "long and wide", "no key")]; use = [k for k in use if not (c.name == "info-number-moved" and k in ("long", "long and wide", "no key"))]
    say = {k: dict(text=f"call {i}", wait_ms=wait) for i, k in enumerate(use)}
    asked = [asyncio.create_task(c.ask("who", say[k], f"n-{i}" if numbered else None, 100, key(k))) for i, k in enumerate(use)]; on = c
    if move:
        await asyncio.sleep(5); a.kill(); a.wait(); on = Case(c.folder, c.engine, c.name); on.log_name, on.server = c.name + "-new", c.server; await on.up(DURABLE=saved, RIVET_REGION="there")
    else: await asyncio.gather(*asked)
    wrong, right, errors = [], 0, collections.Counter()
    try:
        ids = {}
        for k in use:
            for _ in range(60):
                rows = []
                while isinstance(got := await on.ask("seen", len(rows), limit=10, key=key(k)), dict) and got.get("rows"): rows += got["rows"]
                turns = [[x["text"] for x in rows if x["turn"] == t and x["n"] >= 0] for t in (1, 2)]
                if any(x["turn"] == 2 for x in rows) and rows[-1]["n"] in (-1, len(key(k)) + 2): break
                await asyncio.sleep(1)
            errors.update(x["text"].split(" ")[0] for x in rows if x["n"] < 0)
            _, b = await lab.http(c.engine.port, "GET", "/actors?" + urllib.parse.urlencode(dict(namespace="default", name="waiter", key="/".join(p.replace("\\", "\\\\").replace("/", "\\/") or "\\0" for p in key(k)) or "/")))
            ids[k] = [x["actor_id"] for x in b.get("actors", [])] if isinstance(b, dict) else [str(b)[:80]]
            should = [ids[k][0] if ids[k] else "?", "waiter", ""] + key(k); again = len([x for x in rows if x["n"] in (0, -1)])
            if turns == [should, should] and again == 2: right += 1
            else: wrong.append(f"{k}: {again} answers, {str(turns)[:260]} and not {str(should)[:130]}")
    finally:
        for t in asked: t.cancel()
        if on is not c: on.down()
    return dict(keys=len(use), right=right, wrong=wrong[:4], wrong_in_all=len(wrong), errors=dict(errors), moved=move)


CASES = {**{f"orphan-{n}": (orphan, a) for n, a in dict(row=dict(action="orphan"), first=dict(action="first"), **{"first-number": dict(action="first", numbered=True)}, number=dict(action="orphan", numbered=True), unsaved=dict(action="orphan", saved=None), strict=dict(action="strict"), big=dict(action="big"), **{"big-number": dict(action="big", numbered=True)}).items()},    # big: over 128 MiB
    "orphan-row-backtrace": (orphan, dict(action="orphan", RUST_BACKTRACE="1")), "orphan-number-backtrace": (orphan, dict(action="orphan", numbered=True, RUST_BACKTRACE="1")),    # then Rivet's text about the refusal ends with a backtrace
    "orphan-held": (held, {}), "orphan-held-number": (held, dict(numbered=True)), "orphan-old": (old, {}), "orphan-old-number": (old, dict(numbered=True)), "orphan-old-unsaved": (old, dict(saved=None)),
    **{f"queue-{n}": (queue, a) for n, a in {"100": dict(n=100), "200": dict(n=200), "1000": dict(n=1000), "100-cut3": dict(n=100, cut=3), "200-cut1": dict(n=200, cut=1), "200-cut3": dict(n=200, cut=3), "100-far": dict(n=100, delay=25), "129-far": dict(n=129, delay=25), "200-far": dict(n=200, delay=25),
        "200-far-number": dict(n=200, delay=25, numbered=True), "200-cut3-number": dict(n=200, cut=3, numbered=True), "200-far-unsaved": dict(n=200, delay=25, saved=None), "129": dict(n=129), "1000-far": dict(n=1000, delay=25, watch=280),
        "129-number": dict(n=129, numbered=True), "200-number": dict(n=200, numbered=True), "1000-number": dict(n=1000, numbered=True), "129-far-number": dict(n=129, delay=25, numbered=True), "1000-far-number": dict(n=1000, delay=25, numbered=True, watch=280)}.items()},
    **{f"speed-{n}{w}": (speed, dict(n=n) | a) for w, a in {"": {}, "-number": dict(numbered=True), "-unsaved": dict(saved=None)}.items() for n in (1, 16, 64)},
    **{f"burst-{n}{w}": (burst, dict(n=n) | a) for w, a in {"": {}, "-far": dict(delay=25, rounds=3)}.items() for n in (100, 128)},
    "info-saved": (info, {}), "info-unsaved": (info, dict(saved=None)), "info-number": (info, dict(numbered=True)), "info-saved-moved": (info, dict(move=True)), "info-number-moved": (info, dict(move=True, numbered=True)),
    "info-older": (info, dict(server=os.environ.get("LAB_OLDER", "?"))),    # a server from before Context.info: every answer has to be wall.not_offered, and none is right
    **{f"doors-{n}": (doors, a) for n, a in dict(saved={}, unsaved=dict(saved=None), number=dict(numbered=True), planted=dict(image="nosy-planted")).items()}}



async def text(c, action, numbered=False, watch=25, waiting=1):
    """`action` fails with a text whose last letter is cut in two. Another call waits beside it, and new ones come."""
    c.actor = "probe"; await c.up(); await c.ask("wait", "1", limit=30); n = lambda x: x if numbered else None
    beside = asyncio.create_task(c.ask("wait", "6000", n("beside"), 90)); more = [asyncio.create_task(c.ask("wait", "8000", n(f"beside-{i}"), 90)) for i in range(1, waiting)]; await asyncio.sleep(0.5); t = time.time()
    bad = asyncio.create_task(c.ask(action, "1", n("bad"), 75)); others = []
    while time.time() - t < watch: await asyncio.sleep(3); others.append(await c.ask("wait", "10", n(f"new-{len(others)}"), 15))
    stops = c.stops(); await asyncio.sleep(5)
    said = await bad; r = dict(stops=stops, stops_in_5_more_s=c.stops() - stops, the_bad_call=said, told_after_s=round(time.time() - t, 1), beside=await beside, new_calls=dict(collections.Counter(str(o)[:70] for o in others)))
    if more: r["more_beside"] = [await m for m in more]
    if numbered: r["asked_again"] = await c.ask(action, "1", "bad", 20)
    log = open(c.log, errors="replace").read(); r["log"] = [l[:160] for l in log.splitlines() if STOP in l][:2]; return r


def raw(c, encoding, number, arg=b"3000"):
    """One action whose arguments are bytes of our own: the text `arg` and the number, which need not be a text."""
    import http.client
    word = lambda b: bytes([0x60 + len(b)] if len(b) < 24 else [0x78, len(b)]) + b
    args = b"\x82" + word(arg) + b"\xa2" + word(b"frozen_call") + word(number) + word(b"frozen_reply") + word(b"value")
    body = b"\x04\x00" + bytes([len(args)]) + args if encoding == "bare" else b"\xa1" + word(b"args") + args; assert len(args) < 128
    q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-pool": c.pool, "rvt-key": c.name})
    h = http.client.HTTPConnection("127.0.0.1", c.engine.port, timeout=40); t = time.time()
    try:
        h.request("POST", f"/gateway/probe/action/wait?{q}", body, {"x-rivet-token": lab.TOKEN, "Authorization": "Bearer " + lab.TOKEN, "x-rivet-encoding": encoding, "Content-Type": "application/octet-stream"})
        a = h.getresponse(); code, b = a.status, a.read()
    except OSError as e: code, b = 0, type(e).__name__.encode()
    said = "".join(chr(x) if 32 <= x < 127 else "." for x in b)[:200]; c.write("asked", number=repr(number), encoding=encoding, http=code, said=said, took_ms=round(1000 * (time.time() - t))); return [code, said]


async def number(c, bads=1, encoding="bare"):
    """A call with a good number waits; then others come whose number is not a text. Does that one hear of it, does the actor stop?"""
    c.actor = "probe"; await c.up(); await c.ask("wait", "1", "first", 30)
    good = await asyncio.to_thread(raw, c, encoding, b"good", b"10"); beside = asyncio.create_task(c.ask("wait", "5000", "beside", 60)); await asyncio.sleep(1.5); before = c.stops()
    bad = [await asyncio.to_thread(raw, c, encoding, b"\xff%d" % i, b"10") for i in range(bads)]
    early = await beside if beside.done() else "still waits"; await asyncio.sleep(1); after = await c.ask("wait", "10", "after", 20)
    r = dict(a_good_number_this_way=good, bad=bad[:2], beside_right_after=early, beside=await beside, a_new_call=after, stops=c.stops() - before)
    await asyncio.sleep(4); r["beside_asked_again"] = await c.ask("wait", "5000", "beside", 30); return r


CASES |= {"text-after": (text, dict(action="cut")), "text-after-number": (text, dict(action="cut", numbered=True)), "text-after-number-2": (text, dict(action="cut", numbered=True, waiting=2)), "text-before": (text, dict(action="cut0")), "text-before-number": (text, dict(action="cut0", numbered=True)),
    "text-good": (text, dict(action="fail")), "text-good-number": (text, dict(action="fail", numbered=True)),    # the same with a text that is one: no stop
    "text-number": (number, {}), "text-number-7": (number, dict(bads=7)), "text-number-cbor": (number, dict(encoding="cbor"))}


async def main():
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]; resource.setrlimit(resource.RLIMIT_NOFILE, (hard if 0 < hard < 60000 else 60000, hard))    # 1000 callers, each through a wire
    names = [n for n in CASES if any(fnmatch.fnmatch(n, a) for a in sys.argv[1:] or ["*"])]
    if not names: sys.exit("no such case")
    folder = f"{lab.ROOT}/build/lab/runs/stops-{time.strftime('%m%dT%H%M%S')}-{os.getpid()}"; os.makedirs(folder)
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
