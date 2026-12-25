#!/usr/bin/env python3
"""Steady load on a pool whose servers come and go: how many calls finish, are repeated or lost, and how long they are held up.

usage: load.py [-e ENGINE_PORT] [-p PORT] [-o FOLDER] [--deadline SECONDS] [-s SECONDS] [-n SERVERS] [-r CALLS_PER_SECOND]
               [-a ACTORS] [--every SECONDS] [--seed N]

One machine (agent.py) runs all servers. The first tenth of the time, at least 30 s, nothing happens to them: the calls of that time
say how long a call takes. Then, on average every EVERY seconds, one server is taken away: two times in three without a word
(kill -9), otherwise told to leave first (SIGTERM). A new one joins 0 to 15 s later. At least two servers stay.
After the last call nobody asks the actors anything until every call has ended. Judged like every history, by history/check.py."""
import argparse, asyncio, collections, json, os, random, statistics, sys, time, urllib.parse
sys.dont_write_bytecode = True
import pool
from pool import H, check, http


class Load(pool.Run):
    async def faults(self, a, rng, until):
        """Takes servers away and lets new ones join, until the time is over."""
        self.taken = collections.Counter(); joins = []
        async def join(after): await asyncio.sleep(after); self.up.append(await self.start(self.x)); self.taken["joined"] += 1
        while True:
            await asyncio.sleep(rng.expovariate(1 / a.every))
            if time.time() > until: break
            if len(self.up) <= 2: self.taken["put off: only two servers"] += 1; continue
            s = self.up.pop(rng.randrange(len(self.up))); how = rng.choice(["stop", "stop", "drain"])
            self.do(how, s); self.taken[{"stop": "stopped", "drain": "told to leave"}[how]] += 1
            joins.append(asyncio.create_task(join(rng.uniform(0, 15))))
        await asyncio.gather(*joins)


async def run(t, m, a):
    r = Load(t, "load", m, m); rng = random.Random(a.seed); keys = [f"a{i}" for i in range(a.a)]
    r.up = list(await asyncio.gather(*(r.start(m) for _ in range(a.n)))); await asyncio.sleep(3)
    begin = time.time(); still = max(30, a.s / 10); r.still = time.monotonic_ns() + int(still * 1e9); jobs = []
    async def faults(): await asyncio.sleep(still); await r.faults(a, rng, begin + a.s)
    f = asyncio.create_task(faults()); shown = begin
    for i in range(int(a.s * a.r)):
        await asyncio.sleep(max(0, begin + i / a.r - time.time()))
        jobs.append(asyncio.create_task(r.call(rng.choice(keys), rng.choice(["order", "tour"]), f"-{i}")))
        if f.done() and f.exception(): raise f.exception()
        if time.time() > shown + 60: shown = time.time(); print(f"{shown - begin:4.0f} s: {i + 1} calls, {sum(not j.done() for j in jobs)} open, {len(r.up)} servers, {dict(getattr(r, 'taken', {}))}", flush=True)
    await f; await asyncio.gather(*jobs); await r.quiet(); r.visited = time.time_ns()
    await r.all_ended(keys)
    for k in keys:
        q = urllib.parse.urlencode({"namespace": "default", "name": "waiter", "key": f"{r.pool}-{k}"})
        for l in (await http(t.engine, "GET", f"/actors?{q}"))[1].get("actors", []): r.ids[k] = l["actor_id"]
    used = {l["actor"] for l in r.lines if l["event"] == "sent"}
    folder = await r.finish([k for k in keys if k in used], ["A1", "A3", "A4", "A9", "A11", "A12", "a call continued by another life", "a stop during a call"], {})
    for s in r.servers: m.tell(do="stop", server=s)
    return r, folder


def report(r, folder):
    """The table. Returns whether everything is as it should be."""
    head, lines, final, plain = H.read(folder); v = check.judge(head, lines, final, plain); lies = pool.broken_promises(lines)
    sent, end, heard, lives, steps = {}, {}, {}, collections.defaultdict(set), collections.Counter()
    for l in lines:
        c = l.get("call")
        if l["event"] == "sent": sent.setdefault(c, l)
        elif l["event"] in ("heard", "gave_up"): heard[c] = l
        elif l["writer"] == "journal" and c:
            lives[c].add(l["server"])
            if l["event"] == "ended": end[c] = l["wall_ns"] - r.offset(l["server"])[0]
            if l["event"] == "saved": steps[c, l["step"]] += 1
    kept = set(lives); done = kept & set(end); answered = {c for c, l in heard.items() if l.get("value_hash")}
    twice = {c for (c, _), n in steps.items() if n > 1}; faults = collections.Counter(l["fault"] for l in heard.values() if l.get("fault"))
    silent = set(sent) - kept - {c for c, l in heard.items() if l.get("fault")} - answered
    n = len(sent); share = lambda k: f"{k:6} of {n}  {100 * k / n:6.2f} %"
    kind = lambda c: c.split("-")[0]; took = {c: (end[c] - sent[c]["wall_ns"]) / 1e9 for c in done}
    usual = {k: statistics.median([t for c, t in took.items() if kind(c) == k and sent[c]["mono_ns"] < r.still - 10**10]) for k in ("order", "tour")}
    late = {c: took[c] - usual[kind(c)] for c in done}; calm = [d for c, d in late.items() if sent[c]["mono_ns"] < r.still - 10**10]; storm = [d for c, d in late.items() if sent[c]["mono_ns"] >= r.still - 10**10]
    def spread(d): d = sorted(max(0, x) for x in d); return "  ".join(f"{q}: {d[min(len(d) - 1, int(len(d) * p))]:.1f} s" for q, p in (("half", .5), ("90 %", .9), ("99 %", .99), ("longest", 1))) + f"  more than 1 s: {100 * sum(x > 1 for x in d) / len(d):.1f} %"
    print(f"servers: {dict(r.taken)}")
    print(f"accepted (first save) and finished          {share(len(done))}")
    print(f"  of these, continued on another server     {share(sum(len(lives[c]) > 1 for c in done))}")
    print(f"  of these, the caller got the answer       {share(len(answered & done))}")
    print(f"  of these, only after somebody asked again {share(len(r.notes['stranded']))}")
    if r.t.numbers: print(f"  the caller asked more than once           {share(r.notes['asked_again'])}, {r.fetched} of them fetched the answer\n  what callers got: {dict(r.notes['errors'])}")
    print(f"accepted and lost                           {share(len(kept - done))}")
    print(f"a saved step made twice                     {share(len(twice))}")
    print(f"never accepted, the caller was told         {share(sum(c not in kept and bool(l.get('fault')) for c, l in heard.items()))}  {dict(faults)}")
    print(f"never accepted, the caller does not know    {share(len(silent))}")
    print(f"usual time: {', '.join(f'{k} {t:.2f} s' for k, t in usual.items())}. Longer than that, from the question to the kept end:")
    print(f"  while nothing happened       {spread(calm)}\n  while servers came and went {spread(storm)}")
    for how in ("stop", "drain"):
        b = sorted(x["woke_s"] for x in r.takeovers() if x["after"] == how)
        if b: print(f"actor awake elsewhere after {how}: {b[0]:.1f} / {statistics.median(b):.1f} / {b[-1]:.1f} s ({len(b)} actors; an actor nobody needs comes later)")
    ok = not v.why and not v.rules and not lies and done == kept and not r.notes["stranded"] and not twice
    print(f"rules broken: {', '.join(v.rules) or 'none'}; refused but written: {lies or 'none'}; {folder}")
    if not ok: print(v.text()[:3000])
    print("LOAD", "passed" if ok else "FAILED"); return ok


async def main(a):
    t = pool.Test(a.e, a.o, a.deadline, a.numbers); t.stamp = t.first; os.makedirs(a.o, exist_ok=True); server = await asyncio.start_server(t.machine, "127.0.0.1", a.p, limit=1 << 20)
    end = time.time() + 60
    while not t.machines:
        if time.time() > end: sys.exit("no machine: agent.py NAME")
        await asyncio.sleep(0.2)
    m = next(iter(t.machines.values())); t.versions = dict(engine=(await http(a.e, "GET", "/metadata"))[1], deadline_s=a.deadline, settings=vars(a), machine=m.hello)
    r, folder = await run(t, m, a); ok = report(r, folder); m.tell(bye="the test is over"); await asyncio.sleep(0.5); server.close(); return ok


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for n, d in (("-e", 7640), ("-p", 7610), ("-s", 600), ("-n", 4), ("-a", 40)): p.add_argument(n, type=int, default=d)
    p.add_argument("-r", type=float, default=2); p.add_argument("--every", type=float, default=30); p.add_argument("--seed", type=int, default=1)
    p.add_argument("--numbers", action="store_true"); p.add_argument("--deadline", type=int, default=7); p.add_argument("-o", default=f"{pool.ROOT}/build/pool/load-{time.strftime('%m%dT%H%M%S')}")
    sys.exit(0 if asyncio.run(main(p.parse_args())) else 1)
