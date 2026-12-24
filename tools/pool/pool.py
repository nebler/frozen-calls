#!/usr/bin/env python3
"""One pool, one Rivet engine, servers on two machines: a call saved on one continues on the other.

usage: pool.py [-e ENGINE_PORT] [-p PORT] [-o FOLDER] [SCENARIO]...     waits for two machines (agent.py), then runs all or some
       pool.py --judge FOLDER...     judges the histories of earlier runs again

Every scenario runs in both directions. X has the actors and is lost, Y is there already.
  wait    X is stopped while every call waits. Rivet starts the actors on Y, the calls continue there.
  commit  X stops itself when Rivet confirms its 7th commit, before the server hears of it.
  there-and-back   X is stopped, Y goes on, a new server starts on X, Y is stopped in the next wait.
  pause   X stands still, Y takes over and finishes, then X goes on. Nothing X does may count.
  alone   as `wait`, but nobody asks the actors anything afterwards: the servers' own job (every 10 s here) must wake them.
  calm    nobody is stopped. Also gives the values the others are compared with."""
import argparse, asyncio, collections, hashlib, json, os, subprocess, sys, time, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT + "/history", ROOT + "/lab"]
sys.dont_write_bytecode = True
import check, history as H
from lab import http
WAIT = 6000                    # ms an order waits between its two writes
END = 60                       # s after the last fault in which every call must end
KNOWN = set()                  # rules that today's server is known to break
hashed = lambda v: hashlib.sha256(json.dumps(v).encode()).hexdigest()[:16]


class Run:
    def __init__(self, t, name, x, y):
        self.t, self.name, self.x, self.y, self.lines, self.seq = t, name, x, y, [], 0
        self.pool = f"{name}-{x.name}-{t.stamp}".lower()  # Rivet takes no capital letters, and its library then retries without a word
        self.count = collections.Counter(); self.servers = {}; self.ids = {}; self.news = asyncio.Event()

    def write(self, event, **f):
        self.seq += 1
        self.lines.append(dict(run=self.pool, seed=1, writer="driver", seq=self.seq, mono_ns=time.monotonic_ns(), wall_ns=time.time_ns(), event=event, **f))

    async def start(self, machine, **env):
        self.count[machine] += 1; s = f"{self.pool}-{machine.name}{self.count[machine]}"
        self.servers[s] = machine; self.t.runs[s] = self
        machine.tell(start=s, engine=self.t.engine, env=dict(env, POOL_RUN=self.pool, POOL_SEED=1, RIVET_POOL=self.pool))
        await self.until(f"{s} registered", lambda: s in self.t.ready or s in self.t.gone, 180)
        if s not in self.t.ready: raise RuntimeError(f"{s} stopped before it registered")
        return s

    def do(self, what, server):
        self.write({"stop": "stop", "pause": "pause", "heal": "heal"}[what], server=server); self.servers[server].tell(do=what, server=server)

    async def until(self, what, test, limit=60):
        end = time.time() + limit
        while not test():
            if time.time() > end: raise RuntimeError(f"never happened: {what}")
            self.news.clear()
            try: await asyncio.wait_for(self.news.wait(), 0.5)
            except asyncio.TimeoutError: pass

    def seen(self, event, call, server=None):
        return any(l["event"] == event and l.get("call") == call and server in (None, l.get("server")) for l in self.lines)

    async def action(self, key, action, arg, limit):
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.pool}-{key}", "rvt-pool": self.pool})
        return await http(self.t.engine, "POST", f"/gateway/waiter/action/{action}?{q}", {"args": [] if arg is None else [arg]}, limit)

    async def call(self, key, action, again=""):
        """A caller who asks once. The server has no call numbers yet, so asking twice would be two calls."""
        n = f"{action}-{key}{again}"; f = dict(namespace="default", actor=key, call=n, attempt=1)
        self.write("sent", input_hash=hashed([action, n, WAIT]), **f)
        try:
            code, b = await self.action(key, action, {"text": f"#{n}#", "wait_ms": WAIT}, 90)
            if isinstance(b, dict) and "output" in b: return self.write("heard", value_hash=f"{b['output']['text']}|{b['output']['asked']}", **f)
        except (asyncio.TimeoutError, OSError): pass
        self.write("gave_up", **f)  # any error: the caller does not know

    async def visit(self, key, limit=90):
        """An actor of a lost server starts again when somebody asks it something."""
        end = time.time() + limit
        while time.time() < end:
            try:
                code, b = await self.action(key, "check", None, 5)
                if isinstance(b, dict) and "output" in b: return
            except (asyncio.TimeoutError, OSError): pass
            await asyncio.sleep(0.3)
        raise RuntimeError(f"{key} did not come back in {limit} s")

    async def read(self, key, q):
        for _ in range(40):
            try:
                code, b = await self.action(key, "pool_read", "SQL:" + q + ";;", 10)
                if isinstance(b, dict) and b.get("output") not in (None, "null"): return json.loads(b["output"])
            except (asyncio.TimeoutError, OSError): pass
            await asyncio.sleep(0.25)
        raise RuntimeError(f"cannot read {key}")

    async def all_ended(self, keys, limit=END):
        """No saved call left in any database. The servers' own lines are not enough: a stopped server may have ended a call without a word."""
        end = time.time() + limit
        for key in keys:
            while await self.read(key, "SELECT id FROM _frozen"):
                if time.time() > end: return  # the judge will say which call has no outcome
                await asyncio.sleep(0.3)

    async def collect(self, keys):
        self.ended = time.monotonic_ns(); final = []; journal = []
        for key in keys:
            t = {n: await self.read(key, f"SELECT * FROM {n} ORDER BY 1") for n in ("_journal", "started", "finished", "steps")}
            left = await self.read(key, "SELECT id FROM _frozen"); rows = t["_journal"]
            number = {r[2]: r[3] for r in rows if r[3]}
            value = {n: ["|".join(map(str, [n] + r)) for r in t[n]] for n in ("started", "finished", "steps")}
            calls, data, seq = {}, [], 0
            for pos, event, row, _, step, life, server, build, v, due, ms in rows:
                call = number.get(row)
                if event != "woke" and not call: continue  # a visit
                seq += 1; l = dict(run=self.pool, seed=1, writer="journal", seq=seq, mono_ns=ms * 10**6, wall_ns=ms * 10**6, event=event, namespace="default", actor=key,
                                   life=life, server=server, build=build)
                if call: l |= dict(call=call, step=step)
                if v: l["value_hash"] = v
                if event == "waiting": l["due_ns"] = due  # what the server saved
                if event == "accepted": calls[call] = dict(call=call, build=build, ended=False)
                if event == "ended":
                    # The server keeps no outcome. What it must have been follows from the last row of the call.
                    l["value_hash"] = self.outcome(call, t); calls[call] |= dict(ended=True, value_hash=l["value_hash"])
                journal.append(l)
            for vs in value.values(): data += vs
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
        total, story = 0, ""
        for i, n, step, before in t["steps"]:
            if n == name: total += i * (step + 1); story += f" {total}"
        f = [r for r in t["finished"] if r[1] == story]
        return f"{story}|{f[0][0]}" if len(f) == 1 else None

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
        journal, final = await self.collect(keys)
        for l in self.lines:
            if l["writer"] == "server" and l.get("actor") in self.names: l["actor"] = self.names[l["actor"]]
        keep = [{k: v for k, v in l.items() if k in H.FIELDS} for l in self.lines + journal]
        head = H.header(keep, self.pool, 1, self.t.versions, expect, END * 10**9); head["ended_ns"] = self.ended
        folder = f"{self.t.out}/{self.name}-{self.x.name}-to-{self.y.name}"
        json.dump(self.takeovers(), open(self.t.out + "/" + os.path.basename(folder) + ".times", "w")) if os.path.isdir(self.t.out) else None
        H.write(folder, head, keep, dict(builds=sorted({l["build"] for l in journal if l["event"] == "woke"}), actors=final), dict(calls=undisturbed))
        return folder

    def takeovers(self):
        """For every stop or pause: seconds until each actor woke on another server, and the first later step of its call there.
        All on the driver's clock: when it stopped the server, when the line reached it."""
        out = []
        for f in self.lines:
            if f["writer"] != "driver" or f["event"] not in ("stop", "pause"): continue
            had = {l["actor"] for l in self.lines if l["event"] == "woke" and l.get("server") == f["server"] and l["at"] < f["mono_ns"]}
            for a in had:
                later = [l for l in self.lines if l.get("actor") == a and l["writer"] == "server" and l["server"] != f["server"] and l["at"] > f["mono_ns"]]
                woke = [l["at"] for l in later if l["event"] == "woke"]; went = [l["at"] for l in later if l["event"] in ("saved", "ended")]
                if woke: out.append(dict(after=f["event"], actor=a, woke_s=(woke[0] - f["mono_ns"]) / 1e9, went_on_s=(went[0] - f["mono_ns"]) / 1e9 if went else None))
        return out

    @property
    def names(self):
        return {v: k for k, v in self.ids.items()}


async def scenario(r, undisturbed):
    keys = [f"a{i}" for i in range(4)] + ["t0", "t1"]
    kinds = {k: "tour" if k[0] == "t" else "order" for k in keys}; number = {k: f"{kinds[k]}-{k}" for k in keys}
    expect = ["A1", "A3", "A4", "A9", "A11", "A12"]
    own = {"FROZEN_WAKE_MS": 10000} if r.name == "alone" else {}
    a = await r.start(r.x, **({"POOL_KILL": 7} if r.name == "commit" else own))
    if r.name == "calm": b = await r.start(r.y)
    jobs = [asyncio.create_task(r.call(k, kinds[k])) for k in keys]
    orders = [k for k in keys if kinds[k] == "order"]
    if r.name != "calm":
        expect += ["a call continued by another life"]
        if r.name == "commit":
            await r.until("X stopped itself", lambda: a in r.t.gone, 90); r.write("stop", server=a)
            expect += ["a stop during a call"]; b = await r.start(r.y)
        else:
            await r.until("every order waits on X", lambda: all(r.seen("waiting", number[k], a) for k in orders), 90)
            b = await r.start(r.y, **own)
            r.do("pause" if r.name == "pause" else "stop", a)
            expect += ["a wait that ended in another life"] + (["pause"] if r.name == "pause" else ["a stop during a call"])
        if r.name == "alone": await r.until("every order ended without a visit", lambda: all(r.seen("ended", number[k], b) for k in orders), 120)
        else: await asyncio.gather(*(r.visit(k) for k in keys))
        if r.name == "there-and-back":
            # Another round of calls to the same actors: saved on Y, continued by a new server on X.
            await r.all_ended(keys)
            await r.start(r.x)
            jobs += [asyncio.create_task(r.call(k, "order", "-again")) for k in orders]
            await r.until("the second calls wait on Y", lambda: all(r.seen("waiting", f"order-{k}-again", b) for k in orders), 90)
            r.do("stop", b)
            await asyncio.gather(*(r.visit(k) for k in keys))
    await r.all_ended(keys)
    if r.name == "pause": r.do("heal", a); await asyncio.sleep(8)  # what X still tries must change nothing
    await asyncio.gather(*jobs)
    for l in (await http(r.t.engine, "GET", f"/actors?namespace=default&name=waiter&limit=100"))[1].get("actors", []):
        key = l.get("key") or ""
        if key.startswith(r.pool + "-"): r.ids[key[len(r.pool) + 1:]] = l["actor_id"]
    folder = await r.finish(keys, expect, undisturbed)
    for s, m in r.servers.items(): m.tell(do="heal", server=s); m.tell(do="stop", server=s)
    return folder


class Machine:
    def __init__(self, t, hello, w): self.t, self.name, self.hello, self.w = t, hello["name"], hello, w
    def tell(self, **m): self.w.write((json.dumps(m) + "\n").encode())


class Test:
    def __init__(self, engine, out):
        self.engine, self.out, self.stamp = engine, out, time.strftime("%H%M%S")
        self.machines, self.runs, self.gone, self.ready = {}, {}, {}, set()

    async def machine(self, r, w):
        try: m = Machine(self, json.loads(await r.readline()), w)
        except (ValueError, KeyError): return w.close()
        old = self.machines.get(m.name)
        if old: old.w.close()  # it came back, perhaps through a new tunnel
        self.machines[m.name] = m; print(f"machine {m.name}: {m.hello['system']} {m.hello['machine']}", flush=True)
        async def ping():
            while True: m.tell(ping=1); await asyncio.sleep(20)
        beat = asyncio.create_task(ping())
        try:
            while line := await r.readline():
                d = json.loads(line)
                if "gone" in d: s = d["gone"]; self.gone[s] = d["code"]
                elif "ready" in d: s = d["ready"]; self.ready.add(s)
                else: s = d["line"]["server"]; self.runs[s].lines.append(dict(d["line"], at=time.monotonic_ns()))
                self.runs[s].news.set()
        except OSError: pass
        finally:
            beat.cancel()
            if self.machines.get(m.name) is m: del self.machines[m.name]; print(f"machine {m.name} is gone", flush=True)

    async def all(self, port, names):
        server = await asyncio.start_server(self.machine, "127.0.0.1", port, limit=1 << 20)
        try: ok = (await http(self.engine, "GET", "/health", limit=3))[0] == 200
        except (OSError, asyncio.TimeoutError): ok = False
        if not ok: raise SystemExit(f"no engine on port {self.engine}")
        print(f"waiting for two machines on port {port}, as long as it takes: machine.sh NAME", flush=True)
        while len(self.machines) < 2: await asyncio.sleep(0.2)
        m = sorted(self.machines.values(), key=lambda m: m.name)[:2]
        meta = (await http(self.engine, "GET", "/metadata"))[1]
        repo = subprocess.run(["git", "-C", ROOT, "describe", "--always", "--dirty"], capture_output=True, text=True).stdout.strip()
        self.versions = dict(engine=meta, repo=repo, machines={x.name: x.hello for x in m})
        folders, plain = [], {}; os.makedirs(self.out, exist_ok=True)

        async def one(name, x, y):
            r = Run(self, name, x, y)
            try: return await asyncio.wait_for(scenario(r, plain), 900)
            except Exception as e:
                print(f"NOT RUN TO ITS END {name} {x.name} to {y.name}: {type(e).__name__} {e}", flush=True)
                os.makedirs(self.out, exist_ok=True); json.dump(r.lines, open(f"{self.out}/failed-{r.pool}.json", "w"))
                for s, q in r.servers.items(): q.tell(do="heal", server=s); q.tell(do="stop", server=s)
        both = [(m[0], m[1]), (m[1], m[0])]
        for f in await asyncio.gather(*(one("calm", x, y) for x, y in both)):  # first the values of an undisturbed run
            folders.append(f)
            if f and not plain:
                _, lines, final, _ = H.read(f)
                for l in lines:
                    if l["writer"] == "journal" and l["event"] == "saved": plain.setdefault(l["call"], dict(steps={}))["steps"][str(l["step"])] = l["value_hash"]
                    if l["writer"] == "journal" and l["event"] == "ended": plain.setdefault(l["call"], dict(steps={}))["outcome"] = [l["value_hash"], None]
        folders += await asyncio.gather(*(one(n, x, y) for n in names if n != "calm" for x, y in both))
        for x in m: x.tell(bye="the test is over")
        await asyncio.sleep(0.5); server.close()
        return folders


def broken_promises(lines):
    """Calls whose caller heard "refused, nothing was written" although a commit of them is in the journal. Callers ask once here."""
    kept = {(l["actor"], l["call"]) for l in lines if l["writer"] == "journal" and l.get("call")}
    return sorted({l["call"] for l in lines if l["event"] == "replied" and l.get("fault") == "refused" and (l["actor"], l["call"]) in kept})


def judge(folders):
    fine = bool(folders)
    for f in folders:
        if not f: fine = False; continue
        head, lines, final, plain = H.read(f); v = check.judge(head, lines, final, plain)
        lives = collections.defaultdict(list)
        for l in lines:
            if l["writer"] == "journal" and l["event"] != "woke" and l["server"] not in lives[l["call"]]: lives[l["call"]].append(l["server"])
        moved = sum(len({s.rsplit("-", 1)[1].rstrip("0123456789") for s in ss}) > 1 for ss in lives.values())
        lies = broken_promises(lines)
        ok = not v.why and set(v.rules) <= KNOWN and not lies and not any(a["saved"] for a in final["actors"]); fine &= ok
        t = json.load(open(f + ".times")) if os.path.exists(f + ".times") else []
        def span(k):
            v = [x[k] for x in t if x[k]]
            return f"{min(v):.1f} to {max(v):.1f} s" if v else "never"
        if t: took = f" actor back after {span('woke_s')}, its call after {span('went_on_s')}"
        else: took = ""
        print(f"{'ok ' if ok else 'BAD'} {os.path.basename(f):32} calls={len(lives)} moved={moved} broken={','.join(v.rules) or 'nothing'}{' (known)' if ok and v.rules else ''}{took}")
        if lies: print("    refused, but written:", *lies)
        if not ok: print("   ", v.text().replace("\n", "\n    "))
    print("POOL", "passed" if fine else "FAILED"); return 0 if fine else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-e", type=int, default=7640); p.add_argument("-p", type=int, default=7610); p.add_argument("-o"); p.add_argument("--judge", action="store_true")
    p.add_argument("what", nargs="*"); a = p.parse_args()
    if a.judge: sys.exit(judge(a.what))
    names = a.what or ["calm", "wait", "commit", "there-and-back", "pause", "alone"]
    out = a.o or f"{ROOT}/build/pool/{time.strftime('%m%dT%H%M%S')}"
    sys.exit(judge(asyncio.run(Test(a.e, out).all(a.p, names))))
