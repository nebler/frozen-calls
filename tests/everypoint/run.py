#!/usr/bin/env python3
"""Kills the server at every moment it can be interrupted, starts it again, kills it once more, and checks the database.

usage: run.py [normal|notx|nosave|retry]...
  normal  saved calls as they are
  notx    broken on purpose: a write and its save are not one transaction (the check must notice)
  nosave  without saved calls (the check must notice)
  retry   a caller that got no answer sends the same order again, as callers do
"""
import collections, os, sqlite3, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CALLS = ["order:a", "tour:b", "order:c"]


def run(folder, kill, mode, calls):
    env = dict(os.environ, DB=folder + "/db", LOG=folder + "/log", KILL=str(kill), CALLS=",".join(calls))
    if mode != "nosave": env["DURABLE"] = "1"
    if mode == "notx": env["NOTX"] = "1"
    p = subprocess.run([ROOT + "/build/bin/everypoint", ROOT + "/build/images/waiter.elf"], env=env, capture_output=True, text=True, timeout=60)
    if p.returncode not in (0, 137): raise SystemExit(f"kill {kill}, {mode}: exit {p.returncode}\n{p.stderr[-800:]}")
    return p.returncode == 137


def answered(folder):
    return {l.split(" ", 1)[1] for l in open(folder + "/log").read().splitlines() if l.startswith("ok ")}


def problems(folder):
    """What is wrong in the actor's database after everything had time to finish."""
    db = sqlite3.connect(folder + "/db"); out = []
    q = lambda s: db.execute(s).fetchall()
    if not q("SELECT 1 FROM sqlite_master WHERE name = 'steps'"): return ["no tables"]
    ok = answered(folder); started = collections.defaultdict(list)
    for i, n in q("SELECT id, name FROM started"): started[n].append(i)
    ends = collections.Counter(f for n, f in q("SELECT name, first FROM finished") if not n.startswith(" "))
    tours = collections.Counter(n for n, in q("SELECT name FROM finished") if n.startswith(" "))
    for n, ids in started.items():
        if len(ids) > 1: out.append("order started twice")
        for i in ids:
            if ends[i] == 0: out.append("order stopped halfway")
            if ends[i] > 1: out.append("order finished twice")
    for n in ("a", "c"):
        if n in ok and not started[n]: out.append("answered but not in the database")
    # The tour must have written every step once, with the totals that only its local variables knew.
    steps = q("SELECT id, step, total FROM steps ORDER BY id"); total = 0; story = ""
    if [s for _, s, _ in steps] != list(range(4))[:len(steps)]: out.append("a tour step is missing or repeated")
    else:
        for i, s, t in steps:
            if t != total: out.append("tour continued with wrong variables")
            total += i * (s + 1); story += f" {total}"
        if steps and len(steps) < 4: out.append("tour stopped halfway")
        elif steps and tours != {story: 1}: out.append("tour ended wrong")
    if "b" in ok and not steps: out.append("answered but not in the database")
    if q("SELECT 1 FROM _frozen"): out.append("a frozen call was left behind")
    return sorted(set(out))


def moments(folder):
    return int([l for l in open(folder + "/log").read().splitlines() if l.startswith("moments")][-1].split()[1])


def story(first, second, mode):
    with tempfile.TemporaryDirectory() as f:
        run(f, first, mode, CALLS)
        again = lambda: [c for c in CALLS if c.split(":")[1] not in answered(f)] if mode == "retry" else []
        if second: run(f, second, mode, again())
        run(f, 0, mode, again())
        return problems(f)


def main(mode):
    t = time.time()
    with tempfile.TemporaryDirectory() as f:
        run(f, 0, mode, CALLS); n = moments(f); p = problems(f)
        assert not p, p
    # The second kill comes at every moment of the restart; the restart is never longer than the first run.
    with ThreadPoolExecutor(6) as pool:
        firsts = range(1, n + 1); seconds = [0] if mode in ("nosave", "retry") else range(0, n + 1, STEP)
        jobs = [(a, b) for a in firsts for b in seconds]
        found = list(pool.map(lambda j: (j, story(*j, mode)), jobs))
    bad = [(j, p) for j, p in found if p]; kinds = collections.Counter(x for _, p in bad for x in p)
    print(f"{mode}: {n} moments, {len(jobs)} stories (kill, restart{', kill again, restart' if len(seconds) > 1 else ''}), {len(bad)} went wrong {dict(kinds)} in {time.time() - t:.0f} s")
    for j, p in bad[:3]: print("   ", j, p)
    return bool(bad)


STEP = int(os.environ.get("STEP", 1))
if __name__ == "__main__":
    for m in sys.argv[1:] or ["normal"]: main(m)
