#!/usr/bin/env python3
"""One pool, one Rivet engine, servers on two machines: a call saved on one continues on the other.

usage: pool.py [-e ENGINE_PORT] [-p PORT] [-o FOLDER] [-n ROUNDS] [--deadline SECONDS] [--frames] [SCENARIO]...
              waits for two machines (agent.py), then runs all scenarios or some, ROUNDS times. Every round starts new pools. A
              round in which a machine went away does not count and is repeated.
       pool.py --judge FOLDER...     judges the histories of earlier runs again
       pool.py --sum FILE...         one table from the results.jsonl of several runs
       pool.py --wait [-p PORT] [-m N]   only waits until N machines (default 2) have been there

Every scenario runs in both directions. X has the actors and is lost, Y is there already. After that nobody asks the actors
anything until every call has ended: the servers' own job must wake them. A call that ends only after a visit is stranded.
  wait    X is stopped while every order waits. Rivet starts the actors on Y, the calls continue there.
  commit  X stops itself when Rivet confirms its 7th commit, before the server hears of it.
  there-and-back   X is stopped, Y goes on, a new server starts on X, Y is stopped in the next wait.
  pause   X stands still, Y takes over and finishes, then X goes on. Nothing X does may count.
  paused-commit    X stands still just before it sends its 8th commit. When it goes on, that commit fails. It may not say that the
          call failed: the call has gone on elsewhere.
  leave   X is told to leave (SIGTERM) while calls wait, others run and new ones arrive. Rules A16 and A17, and A15 for each
          actor of which X says that it is empty; the table shows how many those are.
  calm    nobody is stopped. Also gives the values the others are compared with.

--frames: the actor has one action, `split`, whose waits a compiler has split (docs/frames.md). It writes, waits, writes and waits
again, and then writes the sum. The servers save it as frames, or as memory with FROZEN_FRAMES=0 here, whatever is set on the machines. The table shows how
many saved calls went on elsewhere, of which kind, and how large they were. Such an actor is not in this repository.

--deadline: after how long the engine gives up a silent server (engine.sh, LOST). With 7 s, the short setting of the tests, the
servers' job runs every 10 s. With 40 s, Rivet's default, everything has its default, also the job.
--numbers: every call has a number of its caller (calls/README.md), and the callers use calls/client.mjs: who gets no answer asks
again with the same number until it has one; every second one stops after 8 s and then only fetches the answer (caller.mjs)."""
import argparse, asyncio, collections, hashlib, json, os, statistics, subprocess, sys, time, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT + "/history", ROOT + "/lab"]
sys.dont_write_bytecode = True
import check, history as H
import lab
from lab import http
lab.TOKEN = "default"          # the engine here is start-engine.sh's, not one of the lab's own
WAIT = 6000                    # ms an order waits between its two writes
SCENARIOS = ["calm", "wait", "commit", "there-and-back", "pause", "paused-commit", "leave"]
FIRST = {"first": 1, "first-third": 3, "first-sixth": 6}  # only by name: every actor is new, so each of the first six commits is an actor's first save
# What Rivet or the server answers when they do not know how a call ends, and when nothing of it ran.
UNKNOWN = {"request_outcome_unknown", "shutdown_timeout", "remote_indeterminate_result", "request_timeout", "unknown"}
TURNED_AWAY = {"actor_stopped_while_waiting", "not_saved"}
MONO = time.time_ns() - time.monotonic_ns()
KNOWN = set()                  # rules that today's server is known to break
hashed = lambda v: hashlib.sha256(json.dumps(v).encode()).hexdigest()[:16]


class Run:
    def __init__(self, t, name, x, y):
        self.t, self.name, self.x, self.y, self.lines, self.seq = t, name, x, y, [], 0
        self.end = t.end; self.fetched = 0; self.notes = dict(told={}, stranded=[], carried=[], errors=collections.Counter())
        self.pool = f"{name}-{x.name}-{t.stamp}".lower()  # Rivet takes no capital letters, and its library then retries without a word
        self.count = collections.Counter(); self.servers = {}; self.ids = {}; self.news = asyncio.Event()

    def write(self, event, **f):
        self.seq += 1
        self.lines.append(dict(run=self.pool, seed=1, writer="driver", seq=self.seq, mono_ns=time.monotonic_ns(), wall_ns=time.time_ns(), event=event, **f))

    async def start(self, machine, **env):
        self.count[machine] += 1; s = f"{self.pool}-{machine.name}{self.count[machine]}"
        self.servers[s] = machine; self.t.runs[s] = self
        machine.tell(start=s, engine=self.t.engine, env=dict(self.t.wake, **env, POOL_RUN=self.pool, POOL_SEED=1, RIVET_POOL=self.pool))
        await self.until(f"{s} registered", lambda: s in self.t.ready or s in self.t.gone, 180)
        if s not in self.t.ready: raise RuntimeError(f"{s} stopped before it registered")
        return s

    def do(self, what, server):
        self.write(what, server=server); self.servers[server].tell(do=what, server=server)

    async def until(self, what, test, limit=60):
        end = time.time() + limit
        while not test():
            if time.time() > end: raise RuntimeError(f"never happened: {what}")
            self.news.clear()
            try: await asyncio.wait_for(self.news.wait(), 0.5)
            except asyncio.TimeoutError: pass

    def seen(self, event, call, server=None):
        return any(l["event"] == event and l.get("call") == call and server in (None, l.get("server")) for l in self.lines)

    def url(self, key, actor="waiter"):
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.pool}-{key}", "rvt-pool": self.pool})
        return f"/gateway/{actor}/action/ACTION?{q}"

    async def action(self, key, action, arg, limit):
        return await http(self.t.engine, "POST", self.url(key).replace("ACTION", action), {"args": [] if arg is None else [arg]}, limit)

    async def call(self, key, action, again="", wait=WAIT):
        """A caller. Without numbers it asks once: asking twice would be two calls."""
        if self.t.numbers: return await self.insist(key, action, again, wait)
        n = f"{action}-{key}{again}"; f = dict(namespace="default", actor=key, call=n, attempt=1)
        self.write("sent", input_hash=hashed([action, n, wait]), **f)
        try:
            code, b = await self.action(key, action, {"text": f"#{n}#", "wait_ms": wait}, 120)
            if isinstance(b, dict) and "output" in b: return self.write("heard", value_hash=f"{b['output']['text']}|{b['output']['asked']}", **f)
            why = b.get("code") if isinstance(b, dict) else None
            if why in TURNED_AWAY: return self.write("heard", fault="refused", **f)
            if why and why not in UNKNOWN: return self.write("heard", fault=f"{b.get('group')}.{why}", **f)
        except (asyncio.TimeoutError, OSError): pass
        self.write("gave_up", **f)  # the caller does not know

    async def insist(self, key, action, again, wait):
        """The same through calls/client.mjs (caller.mjs). Every second caller fetches its answer once it has waited 8 s."""
        n = f"{action}-{key}{again}"; f = dict(namespace="default", actor=key, call=n); how = "fetch" if int(hashed(n), 16) % 2 else "call"
        async for m in self.t.caller.ask(self.url(key), action, {"text": f"#{n}#", "wait_ms": wait}, n, how, 2 * self.end):
            if "sent" in m: self.write("sent", attempt=m["sent"], **({} if m["fetch"] else dict(input_hash=hashed([action, n, wait]))), **f)
            elif "lost" in m: self.notes["errors"][m["why"]] += 1; self.write("gave_up", attempt=m["lost"], **f)
            elif "value" in m: self.notes["errors"]["answer"] += 1; self.fetched += m["fetched"]; self.write("heard", attempt=m["done"], value_hash=f"{m['value']['text']}|{m['value']['asked']}", **f)
            elif m["error"] != "CallUnknown":
                self.notes["errors"][f"{m['error']} {m['code']}"] += 1
                self.write("heard", attempt=m["done"], fault=m["code"] if m["error"] == "CallRefused" and m["code"] in ("conflict", "refused", "gone") else f"{m['group']}.{m['code']}", **f)

    async def quiet(self, limit=None):
        """Waits until every call that a server began to save has ended, and asks no actor anything. A stopped server may have
        saved or ended a call without a word; then the time runs out, and the journal says afterwards when the call ended."""
        end = time.time() + (limit or self.end)
        while time.time() < end:
            said = lambda *e: {l["call"] for l in self.lines if l["writer"] == "server" and l["event"] in e and l.get("call")}
            refused = {l["call"] for l in self.lines if l["event"] == "heard" and l.get("fault") == "refused"}
            heard = {l["call"] for l in self.lines if l["event"] == "heard"} if self.t.numbers else set()  # they hear only what is kept
            if said("saving") and said("saving", "loaded") - refused <= said("ended") | heard: return
            await asyncio.sleep(0.3)

    async def read(self, key, q):
        for _ in range(40):
            try:
                code, b = await self.action(key, "pool_read", "SQL:" + q + ";;", 10)
                if isinstance(b, dict) and b.get("output") not in (None, "null"): return json.loads(b["output"])
            except (asyncio.TimeoutError, OSError): pass
            await asyncio.sleep(0.25)
        raise RuntimeError(f"cannot read {key}")

    async def all_ended(self, keys, limit=60):
        """No saved call left in any database. The servers' own lines are not enough: a stopped server may have ended a call without a word."""
        end = time.time() + limit
        for key in keys:
            while await self.read(key, self.t.open):
                if time.time() > end: return  # the judge will say which call has no outcome
                await asyncio.sleep(0.3)

    async def collect(self, keys):
        self.ended = time.monotonic_ns(); final = []; journal = []
        for key in keys:
            t = {n: await self.read(key, f"SELECT * FROM {n} ORDER BY 1") for n in ("_journal", "started", "finished", "steps")}
            left = await self.read(key, self.t.open); rows = t["_journal"]
            if self.t.frames: self.alone_ |= {c: v for c in {r[3] for r in t["_journal"] if (r[3] or "").startswith("split-")} if (v := self.alone(c, t))}
            number = {r[2]: r[3] for r in rows if r[3]}
            value = {n: ["|".join(map(str, [n] + r)) for r in t[n]] for n in ("started", "finished", "steps")}
            calls, data, seq, last = {}, [], 0, {}
            for pos, event, row, _, step, life, server, build, v, due, ms, kind, size in rows:
                call = number.get(row)
                if event != "woke" and not call: continue  # a visit
                if call and call in last and last[call][0] != server: self.notes["carried"].append(last[call][1:])  # the saved call that another server went on with
                if kind: last[call] = (server, kind, size)
                seq += 1; l = dict(run=self.pool, seed=1, writer="journal", seq=seq, mono_ns=ms * 10**6, wall_ns=ms * 10**6, event=event, namespace="default", actor=key,
                                   life=life, server=server, build=build)
                if call: l |= dict(call=call, step=step)
                if event == "ended" and v: l |= outcome_of(v)
                elif v: l["value_hash"] = v
                if event == "waiting": l["due_ns"] = due  # what the server saved
                if event == "accepted": calls[call] = dict(call=call, build=build, ended=False)
                if event == "ended" and not v:
                    # A call without a number: the server keeps no outcome. What it must have been follows from the last row of the call.
                    l["value_hash"] = self.outcome(call, t); calls[call] |= dict(ended=True, value_hash=l["value_hash"])
                journal.append(l)
            for vs in value.values(): data += vs
            if self.t.numbers:  # the kept outcomes themselves
                for n, build, v in await self.read(key, "SELECT number, build, CASE state WHEN 1 THEN 'answer ' || hex(answer) WHEN 2 THEN 'fault ' || fault_group || '.' || fault_code END FROM _calls"):
                    if n in calls: calls[n] |= dict(ended=bool(v), **(outcome_of(v) if v else {}))
            final.append(dict(namespace="default", actor=key, data=self.place(key, data, journal), calls=list(calls.values()), saved=len(left)))
        # The time of a commit is the clock of the server that made it; the journal only has the database's clock.
        clock = {(l["server"], l.get("actor"), l.get("call"), l.get("step"), l["event"]): l["wall_ns"] for l in self.lines if l["writer"] == "server"}
        for l in journal:
            l["wall_ns"] = clock.get((l["server"], self.ids.get(l["actor"]), l.get("call"), l.get("step"), l["event"]), l["wall_ns"] + 999_999)  # known to the millisecond only: its end
        return journal, final

    @staticmethod
    def outcome(call, t):
        """The answer that belongs to what is in the tables, as the program computes it."""
        name = f"#{call}#"
        if call.startswith("order"):
            f = [r for r in t["finished"] if r[1] == name]
            return f"order {name} was number {f[0][2]}|{f[0][0]}" if len(f) == 1 else None
        if call.startswith("split"):  # the sum that the split function has to get from the replies it was given, over all its waits
            f, s = ([r for r in t[n] if r[1] == name] for n in ("finished", "steps"))
            total = sum(map(ord, call[6:])) + 1 + 2 + 3 + 3 + 4 + 5 + sum(i + 1000 * step for i, _, step, _ in s)
            return f"{name} gave {total}|{f[0][0]}" if len(f) == 1 and [r[2] for r in s] == [1, 3] else None
        total, story = 0, ""
        for i, n, step, before in t["steps"]:
            if n == name: total += i * (step + 1); story += f" {total}"
        f = [r for r in t["finished"] if r[1] == story]
        return f"{story}|{f[0][0]}" if len(f) == 1 else None

    @staticmethod
    def alone(call, t):
        """What every step of a split call must have written, given the numbers its rows got. Another call of the same actor may take a number in
        between, and the sum contains them, so a call that was alone is no measure for it."""
        name = f"#{call}#"; start = sum(map(ord, call[6:])); f, s = ([r[0] for r in t[n] if r[1] == name] for n in ("finished", "steps"))
        if len(s) != 2 or len(f) != 1: return None
        total = start + sum(s) + 4018
        return dict(steps={"1": f"steps|{s[0]}|{name}|1|{start}", "3": f"steps|{s[1]}|{name}|3|{start}", "5": f"finished|{f[0]}|{name}|{total}"}, outcome=[f"{name} gave {total}|{f[0]}", None])

    @staticmethod
    def place(key, data, journal):
        """Every row of the tables as (call, step, value). A row the journal does not know, or knows once and has twice, stays visible."""
        known = collections.defaultdict(list)
        for l in journal:
            if l["event"] == "saved" and l["actor"] == key: known[l.get("value_hash")].append((l["call"], l["step"]))
        out = []
        for v in data:
            c, s = known[v].pop(0) if known[v] else ("unknown", 0)
            out.append(dict(call=c, step=s, value_hash=v))
        return out

    async def finish(self, keys, expect, undisturbed):
        self.alone_ = {}; journal, final = await self.collect(keys); undisturbed = undisturbed | self.alone_
        for l in self.lines:
            if l["writer"] == "server" and l.get("actor") in self.names: l["actor"] = self.names[l["actor"]]
        # Calls that ended only after the visit, or never. The visit is on this machine's clock, the end on that of its server.
        ended = {(l["actor"], l["call"]): l["wall_ns"] - self.offset(l["server"])[0] for l in journal if l["event"] == "ended"}
        self.notes["stranded"] = sorted({l["call"] for l in journal if l.get("call") and ended.get((l["actor"], l["call"]), 1 << 63) > self.visited + 5 * 10**6})
        self.notes["told"] = dict(collections.Counter(l["fault"] for l in self.lines if l["event"] == "heard" and l.get("fault")))
        moves = self.moves(); self.notes["emptied"] = [sum("empty_ns" in m for m in moves), len(moves)]
        heard = {l["call"] for l in self.lines if l["event"] == "heard"}; self.notes["fetched"] = self.fetched
        self.notes["unknown"] = len({l["call"] for l in self.lines if l["event"] == "gave_up"} - heard)
        self.notes["asked_again"] = len({l["call"] for l in self.lines if l["event"] == "sent" and l["attempt"] > 1})
        # Callers who asked again have visited the actors, so nothing can be said here about calls that wait for a visit.
        if self.t.numbers: self.notes["stranded"] = []
        keep = [{k: v for k, v in l.items() if k in H.FIELDS} for l in self.lines + journal]
        head = H.header(keep, self.pool, 1, self.t.versions, expect, self.end * 10**9); head["ended_ns"] = self.ended
        folder = f"{self.t.out}/{self.t.stamp}-{self.name}-{self.x.name}-to-{self.y.name}"
        if os.path.isdir(self.t.out): json.dump(dict(self.notes, times=self.takeovers()), open(folder + ".notes", "w"))
        H.write(folder, head, keep, dict(builds=sorted({l["build"] for l in journal if l["event"] == "woke"}), actors=final), dict(calls=undisturbed, moves=moves))
        return folder

    def offset(self, server):
        """How far the clock of this server's machine is ahead of this one, and how well that is known. In ns."""
        return self.servers[server].clock if server in self.servers else (0, 0)

    def moves(self):
        """Rules A15 to A17: for each actor of a server that was told to leave, when it was told, empty, stopped, and when the
        actor started elsewhere. Times come from the machines' own clocks, set to the driver's; what is not known about them
        counts in favour of the server, so that a slow tunnel looks like no broken rule."""
        out = []
        when = lambda l: l["wall_ns"] - self.offset(l["server"])[0] - MONO
        for f in [l for l in self.lines if l["writer"] == "driver" and l["event"] == "drain"]:
            woke = [l for l in self.lines if l["writer"] == "server" and l["event"] == "woke"]; owner = {}
            for l in sorted(woke, key=when):
                if when(l) < f["mono_ns"]: owner[l["actor"]] = l["server"]
            for a in [a for a, s in owner.items() if s == f["server"]]:
                m = dict(server=f["server"], namespace="default", actor=a, told_ns=f["mono_ns"], limit_ns=int((self.t.stop + 2) * 1e9))
                e = [l for l in self.lines if l["event"] == "emptied" and l["server"] == f["server"] and l["actor"] == a]
                n = [l for l in woke if l["actor"] == a and l["server"] != f["server"] and when(l) > f["mono_ns"]]
                if n: m["next_ns"] = when(n[0])
                if e: m["empty_ns"] = when(e[0]) - self.offset(f["server"])[1] - (self.offset(n[0]["server"])[1] if n else 0)
                if f["server"] in self.t.gone: m["stopped_ns"] = self.t.gone_at[f["server"]]
                out.append(m)
        return out

    def takeovers(self):
        """For every stop or pause: seconds until each actor woke on another server, and the first later step of its call there.
        All on the driver's clock: when it stopped the server, when the line reached it."""
        out = []
        for f in self.lines:
            if f["writer"] != "driver" or f["event"] not in ("stop", "pause", "drain"): continue
            had = {l["actor"] for l in self.lines if l["event"] == "woke" and l.get("server") == f["server"] and l["at"] < f["mono_ns"]}
            for a in had:
                later = [l for l in self.lines if l.get("actor") == a and l["writer"] == "server" and l["server"] != f["server"] and l["at"] > f["mono_ns"]]
                woke = [l["at"] for l in later if l["event"] == "woke"]; went = [l["at"] for l in later if l["event"] in ("saved", "ended")]
                if woke: out.append(dict(after=f["event"], actor=a, woke_s=(woke[0] - f["mono_ns"]) / 1e9, went_on_s=(went[0] - f["mono_ns"]) / 1e9 if went else None))
        return out

    @property
    def names(self):
        return {v: k for k, v in self.ids.items()}


def outcome_of(v):
    """The outcome as the triggers write it: "answer HEX", the CBOR of {text, asked}, or "fault group.code"."""
    how, v = v.split(" ", 1)
    if how == "fault": return dict(fault=v)
    b = bytes.fromhex(v); i = 1; got = []
    for _ in range(4):
        kind, n = b[i] >> 5, b[i] & 31; i += 1
        if n > 23: k = 1 << (n - 24); n = int.from_bytes(b[i:i + k], "big"); i += k
        if kind == 3: got.append(b[i:i + n].decode()); i += n
        else: got.append(n)
    got = dict(zip(got[::2], got[1::2])); return dict(value_hash=f"{got['text']}|{got['asked']}")


async def scenario(r, undisturbed):
    keys = [f"a{i}" for i in range(4)] + ["t0", "t1"]
    kinds = {k: "split" if r.t.frames else "tour" if k[0] == "t" else "order" for k in keys}; number = {k: f"{kinds[k]}-{k}" for k in keys}
    orders = [k for k in keys if k[0] != "t"]
    expect = ["A1", "A3", "A4", "A9", "A11", "A12"]
    a = await r.start(r.x, **{"commit": {"POOL_KILL": 7}, **{n: {"POOL_KILL": k} for n, k in FIRST.items()}, "paused-commit": {"POOL_STOP": 8}}.get(r.name, {}))
    if r.name == "calm": b = await r.start(r.y)
    # When X leaves, half of the orders wait longer than it may stay: those have to move. X may finish the others itself.
    wait = {k: r.t.stop * 1000 + 6000 if r.name == "leave" and k in ("a0", "a1") else WAIT for k in keys}
    # These need calls that still wait when the second server has come, and that can take 9 s.
    if r.name in ("wait", "pause", "there-and-back"): wait = {k: 10000 if r.t.frames else 15000 for k in keys}  # a split call waits twice
    if r.t.frames: wait |= {"t0": 200, "t1": 200}
    jobs = [asyncio.create_task(r.call(k, kinds[k], wait=wait[k])) for k in keys]
    waits = lambda s=None, again="": all(r.seen("waiting", f"{kinds[k]}-{k}{again}", s) for k in orders)
    if r.name != "calm": expect += ["a call continued by another life"]
    if r.name == "commit" or r.name in FIRST:
        await r.until("X stopped itself", lambda: a in r.t.gone, 90); r.write("stop", server=a)
        b = await r.start(r.y)
        if r.name != "first": expect += ["a stop during a call"]  # after the very first save X had no time to say that it had one
    elif r.name == "paused-commit":
        b = await r.start(r.y)
        await r.until("X stands still at its 8th commit", lambda: sum(l["event"] == "saving" and l["server"] == a for l in r.lines if l["writer"] == "server") >= 8, 90)
        r.write("pause", server=a); expect += ["pause"]
    elif r.name != "calm":
        await r.until("every order waits on X", lambda: waits(a), 90)
        b = await r.start(r.y)
        if r.name == "leave":  # calls that run while X is told; the first tours are over, so their rows are those of a calm run
            await r.until("the first tours end", lambda: all(r.seen("ended", number[k]) for k in ("t0", "t1")), 90)
            for i in range(6): jobs += [asyncio.create_task(r.call(k, kinds[k], f"-run{i}", wait[k])) for k in ("t0", "t1")]; await asyncio.sleep(0.1)
        r.do({"pause": "pause", "leave": "drain"}.get(r.name, "stop"), a)
        expect += {"pause": ["a wait that ended in another life", "pause"], "leave": ["A16", "A17", "drain"]}.get(r.name, ["a wait that ended in another life", "a stop during a call"])
        if r.name == "leave":
            await asyncio.sleep(0.3); jobs += [asyncio.create_task(r.call(k, kinds[k], "-late", wait[k])) for k in orders]
        if r.name == "there-and-back":
            # Another round of calls to the same actors: saved on Y, continued by a new server on X.
            await r.quiet(); await r.start(r.x)
            jobs += [asyncio.create_task(r.call(k, kinds[k], "-again")) for k in orders]
            # The engine may start an actor that slept on the new server. Then its call stays there and only the others move.
            await r.until("the second calls wait", lambda: waits(again="-again"), 90)
            r.do("stop", b)
    await r.quiet()
    if "pause" in r.name: r.do("heal", a); await asyncio.sleep(8)  # what X still tries must change nothing
    await asyncio.gather(*jobs)
    if r.name == "leave": await r.quiet()  # late calls that were accepted late
    r.visited = time.time_ns()
    await r.all_ended(keys)
    for k in keys:
        q = urllib.parse.urlencode({"namespace": "default", "name": "waiter", "key": f"{r.pool}-{k}"})
        for l in (await http(r.t.engine, "GET", f"/actors?{q}"))[1].get("actors", []): r.ids[k] = l["actor_id"]
    if len(r.ids) != len(keys): raise RuntimeError("the engine does not name every actor")
    folder = await r.finish(keys, expect, undisturbed)
    for s, m in r.servers.items(): m.tell(do="heal", server=s); m.tell(do="stop", server=s)
    return folder


class Caller:
    """caller.mjs, one process for all callers. Started with the first of them."""
    def __init__(self, engine): self.engine, self.p, self.open, self.lock = engine, None, {}, asyncio.Lock()

    async def ask(self, url, action, input_, number, how, seconds):
        async with self.lock:
            if not self.p:
                self.p = await asyncio.create_subprocess_exec("node", ROOT + "/tools/pool/caller.mjs", str(self.engine), stdin=subprocess.PIPE, stdout=subprocess.PIPE, limit=1 << 24)
                self.reader = asyncio.create_task(self.read())
        q = asyncio.Queue(); i = len(self.open); self.open[i] = q
        self.p.stdin.write((json.dumps(dict(id=i, url=url, action=action, input=input_, number=number, how=how, ms=seconds * 1000)) + "\n").encode())
        while True:
            m = await q.get()
            if m is None: raise RuntimeError("caller.mjs has ended")
            yield m
            if "done" in m: return

    async def read(self):
        while l := await self.p.stdout.readline(): m = json.loads(l); self.open[m["id"]].put_nowait(m)
        for q in self.open.values(): q.put_nowait(None)


class Machine:
    def __init__(self, t, hello, w): self.t, self.name, self.hello, self.w, self.pongs = t, hello["name"], hello, w, []
    def tell(self, **m): self.w.write((json.dumps(m) + "\n").encode())

    def pong(self, sent, wall):
        now = time.time_ns(); self.pongs = self.pongs[-29:] + [((now - sent) // 2, wall - (now + sent) // 2)]

    @property
    def clock(self): e, o = min(self.pongs); return o, e  # the quickest answer knows the time best


class Test:
    def __init__(self, engine, out, deadline=7, numbers=False, frames=False):
        self.frames, self.numbers, self.open = frames, numbers, "SELECT 1 FROM _calls WHERE state = 0" if numbers else "SELECT id FROM _frozen"
        self.engine, self.out, self.stamp, self.first = engine, out, "", time.strftime("%H%M%S"); self.caller = Caller(engine)
        self.machines, self.runs, self.gone, self.gone_at, self.ready, self.lost, self.plain = {}, {}, {}, {}, set(), 0, {}
        short = deadline < 40
        self.deadline, self.stop, self.end, self.wake = deadline, 7 if short else 30, 60 if short else 180, {"FROZEN_WAKE_MS": 10000} if short else {}
        if frames: self.wake["FROZEN_FRAMES"] = os.environ.get("FROZEN_FRAMES", "1")  # the driver decides it for both machines

    async def machine(self, r, w):
        try: m = Machine(self, json.loads(await r.readline()), w)
        except (ValueError, KeyError): return w.close()
        old = self.machines.get(m.name)
        if old: old.w.close()  # it came back, perhaps through a new tunnel
        async def ping():
            while True: m.tell(ping=time.time_ns()); await asyncio.sleep(5 if len(m.pongs) > 5 else 0.2)
        beat = asyncio.create_task(ping())
        try:
            while line := await r.readline():
                d = json.loads(line)
                if "pong" in d:
                    m.pong(d["pong"], d["wall"])
                    if len(m.pongs) == 5 and self.machines.get(m.name) is not m: self.machines[m.name] = m; print(f"machine {m.name}: {m.hello}, clock {m.clock[0] / 1e6:+.1f} ms, known to {m.clock[1] / 1e6:.1f} ms", flush=True)
                    continue
                if "gone" in d: s = d["gone"]; self.gone[s] = d["code"]; self.gone_at[s] = time.monotonic_ns()
                elif "ready" in d: s = d["ready"]; self.ready.add(s)
                else: s = d["line"]["server"]; self.runs[s].lines.append(dict(d["line"], at=time.monotonic_ns()))
                self.runs[s].news.set()
        except OSError: pass
        finally:
            beat.cancel()
            if self.machines.get(m.name) is m: del self.machines[m.name]; self.lost += 1; print(f"machine {m.name} is gone", flush=True)

    async def two(self):
        end = time.time() + 900  # not for ever: the engine and this driver hold a place among the heavy jobs
        while len(self.machines) < 2:
            if time.time() > end: raise SystemExit("no second machine for 15 minutes")
            await asyncio.sleep(0.2)
        m = sorted(self.machines.values(), key=lambda m: m.name)[:2]
        if m[0].hello["image"] != m[1].hello["image"] and not os.environ.get("OTHER_IMAGE"): raise SystemExit("the two machines have different programs (IMAGE)")
        return m

    async def one(self, name, x, y):
        r = Run(self, name, x, y)
        try: return await asyncio.wait_for(scenario(r, self.plain), 900)
        except Exception as e:
            why = f"{type(e).__name__} {e}"; print(f"NOT RUN TO ITS END {name} {x.name} to {y.name}: {why}", flush=True)
            json.dump(dict(why=why, lines=r.lines), open(f"{self.out}/failed-{r.pool}.json", "w"))
            for s, q in r.servers.items(): q.tell(do="heal", server=s); q.tell(do="stop", server=s)
            return dict(name=name, way=f"{x.name}-to-{y.name}", why=why)

    async def round(self, k, names):
        m = await self.two(); self.stamp = f"{self.first}r{k}"; lost = self.lost
        self.versions = dict(self.versions, machines={x.name: x.hello for x in m}, deadline_s=self.deadline)
        both = [(m[0], m[1]), (m[1], m[0])]
        if not self.plain:  # first the values of an undisturbed run
            calm = await asyncio.gather(*(self.one("calm", x, y) for x, y in both)); f = next((f for f in calm if isinstance(f, str)), None)
            if f:
                for l in H.read(f)[1]:
                    if l["writer"] == "journal" and l["event"] == "saved": self.plain.setdefault(l["call"], dict(steps={}))["steps"][str(l["step"])] = l["value_hash"]
                    if l["writer"] == "journal" and l["event"] == "ended": self.plain.setdefault(l["call"], dict(steps={}))["outcome"] = [l["value_hash"], None]
        else: calm = []
        got = calm + await asyncio.gather(*(self.one(n, x, y) for n in names if n != "calm" or not calm for x, y in both))
        return None if self.lost != lost else got

    async def all(self, port, names, rounds):
        server = await asyncio.start_server(self.machine, "127.0.0.1", port, limit=1 << 20)
        try: ok = (await http(self.engine, "GET", "/health", limit=3))[0] == 200
        except (OSError, asyncio.TimeoutError): ok = False
        if not ok: raise SystemExit(f"no engine on port {self.engine}")
        print(f"waiting for two machines on port {port}: machine.sh NAME", flush=True)
        repo = subprocess.run(["git", "-C", ROOT, "describe", "--always", "--dirty"], capture_output=True, text=True).stdout.strip()
        self.versions = dict(engine=(await http(self.engine, "GET", "/metadata"))[1], repo=repo)
        os.makedirs(self.out, exist_ok=True); results = []; k = tries = void = 0
        while k < rounds and tries < rounds + 10:
            tries += 1; got = await self.round(tries, names)
            if got is None: void += 1; print(f"round {tries} does not count: a machine went away", flush=True); continue
            k += 1; new = [look(f) if isinstance(f, str) else dict(f, ok=False, rules=[], moved=0) for f in got]; results += new
            with open(self.out + "/results.jsonl", "a") as f: f.writelines(json.dumps(x) + "\n" for x in new)
            with open(self.out + "/rounds", "a") as f: print(self.stamp, file=f)
            print(f"round {k} of {rounds}: {sum(x['ok'] for x in new)} of {len(new)} passed", flush=True)
        for x in self.machines.values(): x.tell(bye="the test is over")
        await asyncio.sleep(0.5); server.close()
        if void: print(f"{void} rounds did not count: a machine went away")
        summary(results); return results if k == rounds else []


def broken_promises(lines):
    """Calls whose caller heard "refused, nothing was written" although a commit of them is in the journal. Callers ask once here."""
    kept = {(l["actor"], l["call"]) for l in lines if l["writer"] == "journal" and l.get("call")}
    return sorted({l["call"] for l in lines if l["event"] in ("replied", "heard") and l.get("fault") == "refused" and (l["actor"], l["call"]) in kept})


def look(f):
    """Judges one history. Prints it if it is not as it should be."""
    head, lines, final, plain = H.read(f); v = check.judge(head, lines, final, plain); n = json.load(open(f + ".notes"))
    lives = collections.defaultdict(list)
    for l in lines:
        if l["writer"] == "journal" and l["event"] != "woke" and l["server"] not in lives[l["call"]]: lives[l["call"]].append(l["server"])
    moved = sum(len({x.rsplit("-", 1)[1].rstrip("0123456789") for x in ss}) > 1 for ss in lives.values())
    lies = broken_promises(lines); left = sum(a["saved"] for a in final["actors"]); base = os.path.basename(f).split("-", 1)[1]; name = next(x for x in SCENARIOS + sorted(FIRST, reverse=True) if base.startswith(x + "-"))
    ok = not v.why and set(v.rules) <= KNOWN and not lies and not left and not n["stranded"]
    x = dict(name=name, way=base[len(name) + 1:], ok=ok, rules=list(v.rules), void=v.why, calls=len(lives), moved=moved, stranded=n["stranded"], refused_but_written=lies, told=n["told"], unknown=n["unknown"], carried=n.get("carried", []), emptied=n["emptied"], again=n.get("asked_again", 0), fetched=n.get("fetched", 0), errors=n.get("errors", {}),
             back=[t["woke_s"] for t in n["times"]], on=[t["went_on_s"] for t in n["times"] if t["went_on_s"]], folder=os.path.basename(f))
    if not ok: print(f"BAD {base}: broken {','.join(v.rules) or 'nothing'}, stranded {n['stranded']}, refused but written {lies}, saved calls left {left}, {f}\n    " + v.text()[:1500].replace("\n", "\n    "), flush=True)
    return x


def summary(results):
    def span(v): return f"{min(v):.1f} / {statistics.median(v):.1f} / {max(v):.1f} s" if v else "-"
    print(f"{'':44}passed      calls moved stranded  actor on the other server after (least / middle / most)")
    for key in dict.fromkeys((x["name"], x["way"]) for x in results):
        r = [x for x in results if (x["name"], x["way"]) == key]; full = [x for x in r if "calls" in x]
        rules = collections.Counter(q for x in full for q in x["rules"]); told = sum((collections.Counter(x["told"]) for x in full), collections.Counter())
        print(f"{' '.join(key):44}{sum(x['ok'] for x in r):3} of {len(r):<3} {sum(x['calls'] for x in full):6}{sum(x['moved'] for x in full):6}{sum(len(x['stranded']) for x in full):9}  {span([t for x in full for t in x['back']])}"
              + (f"  said empty: {sum(x['emptied'][0] for x in full)} of {sum(x['emptied'][1] for x in full)}" if any(x["emptied"][1] for x in full) else "")
              + (f"  asked again {sum(x.get('again', 0) for x in full)}, of these fetched {sum(x['fetched'] for x in full)}, no answer in the end {sum(x['unknown'] for x in full)}" if any(x.get("again") for x in full) else "")
              + "".join(f"  {k} {len(b)}: {min(b)} to {max(b)} bytes" for k in ("frame", "memory") if (b := [size for x in full for kind, size in x.get("carried", []) if kind == k]))
              + (f"  broken: {dict(rules)}" if rules else "") + (f"  callers heard: {dict(told)}" if told else "") + (f"  not run to the end: {len(r) - len(full)}" if len(r) > len(full) else ""))


def judge(folders):
    results = [look(f) for f in folders]; summary(results); return finish(results)


def finish(results):
    fine = bool(results) and all(x["ok"] for x in results)
    print("POOL", "passed" if fine else "FAILED"); return 0 if fine else 1


async def wait(port, n):
    """Machines only say hello here; nothing is started, so this needs no engine and no place among the heavy jobs."""
    seen = {}; enough = asyncio.Event()
    async def hello(r, w):
        try: seen[json.loads(await r.readline())["name"]] = 1; print("there:", *seen, flush=True)
        except (ValueError, KeyError, OSError): pass
        w.close()
        if len(seen) >= n: enough.set()
    server = await asyncio.start_server(hello, "127.0.0.1", port); await enough.wait(); server.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-e", type=int, default=7640); p.add_argument("-p", type=int, default=7610); p.add_argument("-o"); p.add_argument("--judge", action="store_true"); p.add_argument("--sum", action="store_true")
    p.add_argument("-n", type=int, default=1); p.add_argument("--deadline", type=int, default=7); p.add_argument("--numbers", action="store_true"); p.add_argument("--frames", action="store_true"); p.add_argument("--wait", action="store_true"); p.add_argument("-m", type=int, default=2)
    p.add_argument("what", nargs="*"); a = p.parse_args()
    if a.sum: r = [json.loads(l) for f in a.what for l in open(f)]; summary(r); sys.exit(finish(r))
    if a.judge: sys.exit(judge(a.what))
    if a.wait: sys.exit(asyncio.run(wait(a.p, a.m)))
    if a.frames and a.numbers: sys.exit("a call with a number is always saved as memory")
    if set(a.what) - set(SCENARIOS) - set(FIRST): sys.exit(f"scenarios: {' '.join(SCENARIOS)}")
    out = a.o or f"{ROOT}/build/pool/{time.strftime('%m%dT%H%M%S')}"
    sys.exit(finish(asyncio.run(Test(a.e, out, a.deadline, a.numbers, a.frames).all(a.p, a.what or SCENARIOS, a.n))))
