#!/usr/bin/env python3
"""How long a call can go on in a loop, how large its row gets, and who takes its memory. Needs looper.sh.

usage: memory.py measure [ROUNDS]      the table of docs/memory.md, for each image that looper.sh has built
Each round is a statement with a text of so many bytes and the same text back, a little work and a wait; 200 bytes are kept.
The answers come from looptest.c, not from a database, so 10,000 rounds take less than a second.
"""
import os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IMAGES = ROOT + "/build/images/"
SIZES = (100, 1000, 3000, 4000, 10000, 20000)


def loop(image, action, rounds, size, counted=False):
    env = dict(os.environ, COUNTED=open(f"{IMAGES}{image}.at").read().strip()) if counted else os.environ
    p = subprocess.run([ROOT + "/build/bin/looptest", f"{IMAGES}{image}.elf", action, str(rounds), str(size)], env=env, capture_output=True, text=True, errors="replace", timeout=300)
    if p.returncode not in (0, 1): raise SystemExit(f"{image} {action} {size}: exit {p.returncode}\n{p.stdout}{p.stderr}")
    end = re.search(r"(done|out of memory) after (\d+) rounds, why (-?\d+), largest row (\d+) bytes, ([\d.]+) us", p.stdout)
    return dict(ended=end[1], rounds=int(end[2]), most=int(end[4]), us=float(end[5]), answer=p.stderr, out=p.stdout,
                rows={int(n): int(b) for n, b in re.findall(r"round (\d+): (\d+) bytes saved", p.stdout)})


def measure(rounds):
    for image in ("looper", "looper-back"):
        if not os.path.exists(f"{IMAGES}{image}.elf"): continue
        print(f"\n{image}: at most {rounds} rounds\n| text built by | bytes a round | ended | row at the wait after 1, 10, 100, 1,000 rounds | largest row | computing a round |\n|---|---|---|---|---|---|")
        jobs = [(a, s) for a in ("talk", "join") for s in SIZES]
        with ThreadPoolExecutor(4) as pool: got = list(pool.map(lambda j: loop(image, j[0], rounds, j[1]), jobs))
        for (action, size), r in zip(jobs, got):
            rows = ", ".join(f"{r['rows'][n]:,}" if n in r["rows"] else "-" for n in (1, 10, 100, 1000))
            print(f"| {dict(talk='one buffer', join='joining')[action]} | {size:,} | {r['ended']} after {r['rounds']:,} | {rows} | {r['most']:,} | {r['us']} µs |")
    for image in ("looper-count", "looper-back-count"):
        if not os.path.exists(f"{IMAGES}{image}.elf"): continue
        for size in (1000, 3500): print(f"\n{image}: who asked for memory, 10 rounds of {size:,} bytes\n" + "\n".join(l for l in loop(image, "talk", 10, size, True)["out"].splitlines() if l.startswith("  ")))


if __name__ == "__main__":
    if sys.argv[1:2] == ["measure"]: measure(int((sys.argv[2:] or [10000])[0]))
    else: sys.exit(__doc__)
