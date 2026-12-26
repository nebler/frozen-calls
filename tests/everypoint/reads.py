#!/usr/bin/env python3
"""What does FROZEN_SKIP_READS=1 save on Rivet's engine? (docs/skip-reads.md) Three rounds of "read, write, wait 150 ms", and the answer.

usage: reads.py SERVER PROBE.elf [--rounds N] [--joined] [--pin one] [--quick]
Two engines of its own, one for each value of the setting, take turns. Each cell reads the engine's own counters
before and after, once hardly anything is written any more. The repeating job fires every 10 minutes, so not during a cell.
--joined: with FROZEN_JOIN_WAIT=1 in both. The shorter ending is on in both. RIVET_ENGINE names the engine, LAB_PORT its first port.
At the end every line that the calls wrote is read back: it has to say how many lines there were before it.
Needs build/lab/knock, the caller in C: clang -O2 lab/knock.c -o build/lab/knock
"""
import argparse, asyncio, json, os, statistics, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT + "/lab")
import commits, lab


async def lines(rig, key):
    code, b = await lab.http(rig.engine.port, "POST", f"/gateway/probe/action/told?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={key}&rvt-pool=commits", {"args": ["1"]}, 60)
    if code != 200: raise RuntimeError(f"{key}: {code} {str(b)[:300]}")
    return b["output"].split(",")


def frames(rig): return round(sum(v for k, v in commits.counters(rig.engine.port).items() if k.startswith("depot_log_shard_disk_frames_total")))


async def quiet(rig):
    """Waits until the engine writes hardly anything: what one cell leaves behind is not part of the next. It is never silent, because it
    notes that its server is alive. At most 15 s. Returns its count of writes."""
    last = frames(rig)
    for _ in range(7):
        await asyncio.sleep(2); now = frames(rig)
        if now - last <= 4: return now
        last = now
    print(f"{rig.name} does not get quiet", flush=True)
    return last


async def main():
    p = argparse.ArgumentParser(); p.add_argument("server"); p.add_argument("probe"); p.add_argument("--rounds", type=int, default=6); p.add_argument("--joined", action="store_true"); p.add_argument("--pin", default=""); p.add_argument("--quick", action="store_true")
    o = p.parse_args(); folder = f"{ROOT}/build/lab/runs/reads-{time.strftime('%m%dT%H%M%S')}-{os.getpid()}"; os.makedirs(folder)
    print("results in", folder, "engine", lab.sha(lab.ENGINE), "server", lab.sha(o.server), "waits joined", o.joined, "load", os.getloadavg(), flush=True)
    rigs, sums, calls = [], {}, {}
    try:
        for skip in (0, 1):
            r = commits.Rig(folder, f"skip-{skip}", int(os.environ.get("LAB_PORT", 27520)) + 10 * skip, {}, o.pin, [os.path.abspath(o.server), os.path.abspath(o.probe)],
                            DURABLE="1", FROZEN_KEY="", FROZEN_EFFECTS="1", FROZEN_JOIN_END="1", FROZEN_JOIN_WAIT=str(int(o.joined)), FROZEN_SKIP_READS=str(skip), FROZEN_WAKE_MS="600000"); rigs.append(r); await r.up()
        out = open(folder + "/cells.jsonl", "w")
        # First all cells with one call at a time: afterwards 64 actors have things to write that belong to none of them.
        for width, count, n in [(w, c, n) for w, c in ((1, 2 if o.quick else 12), (64, 1 if o.quick else 4)) for n in range(o.rounds)]:
            for r in rigs[::1 if n % 2 else -1]:
                a = await quiet(r); x = r.knock(width, count, "kept", what="probe:looks", arg="150"); b = await quiet(r)
                x |= dict(variant=r.name, round=n, frames=b - a)
                out.write(json.dumps(x) + "\n"); out.flush(); s = sums.setdefault((width, r.name), []); s.append(x)
                for k in range(width): calls[r.name, k] = calls.get((r.name, k), 0) + count
        for (width, name), xs in sorted(sums.items()):
            n = sum(x["asked"] for x in xs); mean = lambda f: sum(x[f] * x["asked"] for x in xs) / n
            print(f"{name} {width:3} at once: {n} calls, {sum(x['bad'] for x in xs)} bad, commits {sum(x['frames'] for x in xs) / n:.2f} (rounds {[round(x['frames'] / x['asked'], 2) for x in xs]}), mean {mean('mean_us') / 1000:.1f} ms (rounds {[round(x['mean_us'] / 1000) for x in xs]}, median {statistics.median(x['mean_us'] for x in xs) / 1000:.1f}), "
                  f"{n / sum(x['seconds'] for x in xs):.2f} calls/s (median {statistics.median(x['asked'] / x['seconds'] for x in xs):.2f}), cpu engine {mean('engine_cpu_us') / 1000:.2f} server {mean('server_cpu_us') / 1000:.2f} ms", flush=True)
        wrong = 0
        for r in rigs:
            for k in range(64):
                got = await lines(r, f"w{k}"); want = ["round 1", "round 2", "round 3"] + [f"saw {i}" for i in range(3, 3 + 3 * calls[r.name, k])]
                if got != want: wrong += 1; print(f"WRONG {r.name} w{k}: {got[:12]}, {len(got)} lines, not {len(want)}")
        print("lines read back:", "all right" if not wrong else f"{wrong} actors wrong", "load at the end", os.getloadavg())
        return bool(wrong or any(x["bad"] for xs in sums.values() for x in xs))
    finally:
        for r in rigs: r.down()


if __name__ == "__main__": sys.exit(asyncio.run(main()))
