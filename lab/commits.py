"""What does one save cost in Rivet's engine, and what does the way through the gateway add? (lab/commits.c, lab/knock.c)

lab/commits.py [--port 27520] [--rounds 3] [--only commits|gateway|ending] [--pin one|own] [--variants default,inflight-8,...]
Starts an engine of its own and a server that does nothing but save. Each cell reads the engine's own counters before and after. The variants take turns within a round, so that every pair of numbers
is of the same minutes. Checked: every actor's total is the number of saves that were answered (--plant asks for one save less than it counts: that must turn the run red).
--pin (Linux): `one`: engine, server and callers on one CPU; `own`: the callers get a CPU of their own.
"""
import argparse, asyncio, json, os, re, statistics, subprocess, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab

HERE = lab.ROOT + "/build/lab"
VARIANTS = {"default": {}, "inflight-1": {"STORAGE__LOG_CLIENT_INFLIGHT_PER_WORKER": 1}, "inflight-8": {"STORAGE__LOG_CLIENT_INFLIGHT_PER_WORKER": 8},
            "grow": {"STORAGE__LOG_SHARD__PREALLOCATE_SEGMENTS": "false"}, "raw": {"STORAGE__VOLUME_CLIENT__PAYLOAD_CODEC": "none"}}
MODES = {1: "one statement", 2: "begin, 2 statements, commit", 3: "the 2 statements as a batch"}


ENDING = HERE + "/servers/ending"    # lab/ending.sh. The job: three rounds of "write, wait 1 ms", saved; the call's end with a commit of its own, or in that of its last write


def cpu(pid):
    """CPU seconds a process has used."""
    if sys.platform == "linux":
        f = open(f"/proc/{pid}/stat").read().rpartition(")")[2].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    t = subprocess.run(["ps", "-o", "cputime=", "-p", str(pid)], capture_output=True, text=True).stdout.strip().split(":")
    return sum(float(x) * 60 ** i for i, x in enumerate(reversed(t)))


def counters(port):
    got = {}
    for l in urllib.request.urlopen(f"http://127.0.0.1:{port + 2}/metrics", timeout=5).read().decode().splitlines():
        if l[:1] == "#" or "_bucket" in l: continue
        name, _, value = l.rpartition(" ")
        if value not in ("NaN", "+Inf"): got[name.removeprefix("rivet_")] = float(value)
    return got


class Rig:
    def __init__(self, folder, name, port, env, pin, command=None, **more):
        self.folder, self.name, self.pin = f"{folder}/{name}", name, pin
        os.makedirs(self.folder); self.command, self.more = command, more
        self.engine = lab.Engine(self.folder, port)
        plain = self.engine.settings
        self.engine.settings = lambda f: plain(f) | {"RIVET__" + k: str(v) for k, v in env.items()}

    async def up(self):
        await self.engine.start()
        env = {k: v for k, v in os.environ.items() if not k.startswith("RIVET")} | dict(RIVET_ENDPOINT=f"http://127.0.0.1:{self.engine.port}", RIVET_TOKEN=lab.TOKEN, RIVET_POOL="commits") | self.more
        self.server = subprocess.Popen(self.command or [HERE + "/commits"], env=env, cwd=self.folder, stdout=open(self.folder + "/server.log", "w"), stderr=subprocess.STDOUT)
        if self.pin:
            for p in (self.engine.p.pid, self.server.pid): subprocess.run(["taskset", "-acp", "0", str(p)], stdout=subprocess.DEVNULL, check=True)
        for _ in range(200):
            if self.command:
                code, b = await lab.http(self.engine.port, "GET", "/pools/commits/nodes?namespace=default")
                if isinstance(b, dict) and b.get("nodes"): break
            elif "ready" in open(self.folder + "/server.log").read(): break
            if self.server.poll() is not None: raise SystemExit("the server stopped: " + open(self.folder + "/server.log").read()[-800:])
            await asyncio.sleep(0.1)
        self.totals = {}
        if self.command: self.knock(64, 1, "kept", what="probe:rounds", arg="1"); return self
        for i in range(0, 64, 4): await asyncio.gather(*(self.run(f"w{k}", 1, 1, 100, 1) for k in range(i, i + 4)))    # every actor is there and has its tables
        return self

    async def run(self, key, mode, count, size, together, plant=0):
        code, b = await lab.http(self.engine.port, "POST", f"/gateway/commits/action/run?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={key}&rvt-pool=commits", {"args": [f" {mode} {count} {size} {together}"]}, 120)
        said = b.get("output") if isinstance(b, dict) else None
        if not isinstance(said, str) or "=" not in said: raise RuntimeError(f"{key}: {code} {str(b)[:300]}")
        steps, _, end = said.partition("=")
        self.totals[key] = self.totals.get(key, 0) + count + plant
        if int(end.split(",")[0]) != self.totals[key]: raise RuntimeError(f"{key}: {end} saves are there, {self.totals[key]} were counted")
        return [[int(x) for x in s.split(",")] for s in steps.split(";") if s]

    async def cell(self, mode, width, count, size, plant=0):
        a, ca, t = counters(self.engine.port), (cpu(self.engine.p.pid), cpu(self.server.pid)), time.time()
        got = await asyncio.gather(*(self.run(f"w{k}", mode, count, size, width, plant) for k in range(width)))
        s, cb, b = time.time() - t, (cpu(self.engine.p.pid), cpu(self.server.pid)), counters(self.engine.port)
        d = {k: v - a.get(k, 0) for k, v in b.items() if v != a.get(k, 0)}
        rows = [r for g in got for r in g]
        whole = sorted(sum(r) for r in rows)
        g = lambda k: sum(v for n, v in d.items() if n.startswith(k))
        n = len(rows)
        mean = lambda k, w="": round(1e6 * g(f"{k}_sum{w}") / (g(f"{k}_count{w}") or 1))
        return dict(variant=self.name, mode=mode, width=width, size=size, commits=n, seconds=round(s, 2), mean_us=round(sum(whole) / n), middle_us=whole[n // 2], nine_of_ten_us=whole[n * 9 // 10],
                    steps_us=[round(sum(r[i] for r in rows) / n) for i in range(len(rows[0]))], engine_cpu_us=round(1e6 * (cb[0] - ca[0]) / n), server_cpu_us=round(1e6 * (cb[1] - ca[1]) / n),
                    syncs=round(g("depot_log_shard_disk_syncs_total")), batches=round(g("depot_log_shard_disk_batches_total")), frames=round(g("depot_log_shard_disk_frames_total")),
                    sync_us=mean("depot_log_shard_disk_write_seconds", '{phase="sync"'), write_us=mean("depot_log_shard_disk_write_seconds", '{phase="write"'), all=d)

    def knock(self, width, count, how, mode=0, path=None, what="commits", arg=None):
        a = (cpu(self.engine.p.pid), cpu(self.server.pid))
        cmd = [HERE + "/knock", str(self.engine.port), lab.TOKEN, "commits", what, str(width), str(count), how, arg or f" {mode} 1 100 1"] + ([path] if path else [])
        if self.pin: cmd = ["taskset", "-c", "0" if self.pin == "one" else "1"] + cmd
        r = json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=170, check=True).stdout)
        b, n = (cpu(self.engine.p.pid), cpu(self.server.pid)), width * count
        if mode and not path:
            for k in range(width): self.totals[f"w{k}"] = self.totals.get(f"w{k}", 0) + count
        return dict(callers="C", width=width, how=how, what=path or arg and what or MODES.get(mode, "nothing"), engine_cpu_us=round(1e6 * (b[0] - a[0]) / n), server_cpu_us=round(1e6 * (b[1] - a[1]) / n)) | r

    async def python(self, width, count):
        """The same request from one Python process, as the measuring programs do it: how much of the time is the caller's own?"""
        took, t0, c0 = [], time.time(), time.process_time()
        async def one(k):
            for _ in range(count):
                t = time.perf_counter()
                code, b = await lab.http(self.engine.port, "POST", f"/gateway/commits/action/run?rvt-namespace=default&rvt-method=getOrCreate&rvt-key=w{k}&rvt-pool=commits", {"args": [" 0 1 100 1"]}, 60)
                assert code == 200, b
                took.append(1e6 * (time.perf_counter() - t))
        await asyncio.gather(*(one(k) for k in range(width)))
        took.sort(); n = len(took)
        return dict(callers="Python", width=width, how="new", what="nothing", asked=n, bad=0, mean_us=round(sum(took) / n), middle_us=round(took[n // 2]), nine_of_ten_us=round(took[n * 9 // 10]), most_us=round(took[-1]), seconds=round(time.time() - t0, 3),
                    own_cpu_us_each=round(1e6 * (time.process_time() - c0) / n, 1))

    def down(self):
        if getattr(self, "server", None): self.server.kill(); self.server.wait()
        if hasattr(self.engine, "p"): self.engine.stop()


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=int(os.environ.get("LAB_PORT", 27520))); p.add_argument("--rounds", type=int, default=3); p.add_argument("--only", default=""); p.add_argument("--pin", default="")
    p.add_argument("--variants", default="default"); p.add_argument("--step", type=int, default=10); p.add_argument("--plant", action="store_true"); p.add_argument("--quick", action="store_true")
    o = p.parse_args()
    folder = f"{HERE}/runs/commits-{time.strftime('%m%dT%H%M%S')}-{os.getpid()}"; os.makedirs(folder)
    print("results in", folder, "engine", lab.sha(lab.ENGINE), "server", lab.sha(HERE + "/commits"), "load", os.getloadavg(), flush=True)
    out = open(folder + "/cells.jsonl", "w")
    def keep(r): out.write(json.dumps(r) + "\n"); out.flush(); return r
    rigs, few = [], 10 if o.quick else 1
    try:
        if o.only == "ending":
            for k, (v, i) in enumerate((v, i) for v in o.variants.split(",") for i in (0, 1)): r = Rig(folder, f"{v}-join-{i}", o.port + o.step * k, VARIANTS[v], o.pin, [ENDING + "/plain", ENDING + "/probe.elf"], DURABLE="1", FROZEN_KEY="", FROZEN_JOIN_END=str(i)); rigs.append(r); await r.up()
            for n in range(o.rounds):
                for r in rigs[::1 if n % 2 else -1]:
                    for width, count in ((1, 100), (64, 10)):
                        a = counters(r.engine.port); x = r.knock(width, count // few, "kept", what="probe:rounds", arg="1"); b = counters(r.engine.port)
                        g = lambda k: round(sum(v - a.get(m, 0) for m, v in b.items() if m.startswith(k)))
                        x = keep(x | dict(variant=r.name, round=n, syncs=g("depot_log_shard_disk_syncs_total"), frames=g("depot_log_shard_disk_frames_total"), all={k: v - a.get(k, 0) for k, v in b.items() if v != a.get(k, 0)}))
                        print(f"{r.name} {width:3} at once: {x['asked']:4} calls, {x['bad']} bad, mean {x['mean_us']:6} middle {x['middle_us']:6} nine of ten {x['nine_of_ten_us']:6} us, frames for each call {x['frames'] / x['asked']:.2f} syncs {x['syncs'] / x['asked']:.2f}, cpu engine {x['engine_cpu_us']} server {x['server_cpu_us']} us", flush=True)
            return
        for i, v in enumerate(o.variants.split(",")): r = Rig(folder, v, o.port + o.step * i, VARIANTS[v], o.pin); rigs.append(r); await r.up()
        if o.plant:
            try: await rigs[0].cell(1, 1, 5, 100, plant=1)
            except RuntimeError as e: print("planted, and found:", e); return
            raise SystemExit("BAD: the planted miscount was not found")
        for n in range(o.rounds):
            for r in rigs:
                if o.only != "gateway":
                    a, t = counters(r.engine.port), time.time(); await asyncio.sleep(2); b = counters(r.engine.port)
                    keep(dict(idle=r.name, seconds=time.time() - t, all={k: v - a.get(k, 0) for k, v in b.items() if v != a.get(k, 0)}))
                    for mode, width, count, size in ((1, 1, 200, 100), (3, 1, 200, 5000), (2, 1, 200, 5000), (1, 8, 50, 100), (1, 64, 20, 100), (3, 64, 20, 5000), (2, 64, 20, 5000)):
                        x = keep(await r.cell(mode, width, max(2, count // few), size) | dict(round=n))
                        print(f"{x['variant']:11} {MODES[mode]:28} {size:5} B {width:3} at once: {x['commits']:5} commits, mean {x['mean_us']:6} middle {x['middle_us']:6} us, steps {str(x['steps_us']):28} syncs {x['syncs']:5} batches {x['batches']:5} frames {x['frames']:5}"
                              f" sync {x['sync_us']:5} write {x['write_us']:4} us, cpu engine {x['engine_cpu_us']:5} server {x['server_cpu_us']:5} us", flush=True)
                if o.only != "commits":
                    for width, count in ((1, 400), (64, 30)):
                        for x in [r.knock(width, max(2, count // few), h, path=q) for q in ("/health", None) for h in ("kept", "new")] + [await r.python(width, max(2, count // few))]:
                            keep(x | dict(round=n, variant=r.name))
                            print(f"{r.name:11} {x['callers']:6} {x['what']:8} {x['how']:4} {width:3} at once: {x['asked']:5} asked, {x['bad']} bad, mean {x['mean_us']:6} middle {x['middle_us']:6} us, own cpu {x['own_cpu_us_each']:6} engine {x.get('engine_cpu_us', '')} server {x.get('server_cpu_us', '')} us", flush=True)
        for r in rigs: keep(dict(last=r.name, all=counters(r.engine.port)))
        print("load at the end", os.getloadavg())
    finally:
        for r in rigs: r.down()

if __name__ == "__main__": asyncio.run(main())
