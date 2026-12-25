#!/usr/bin/env python3
"""Kills the server at every moment it can be interrupted, starts it again, kills it once more, and checks the database.

usage: run.py [--freeze] [normal|notx|nosave|retry]...
Exits with 1 if `normal` has a wrong story, if a control finds nothing, or if `retry` finds other faults than reference.json.
The number of moments is not compared: it changes with every request the server makes.
STEP=n takes every n-th second kill, WORKERS=n runs n stories at a time.
  normal  saved calls as they are
  notx    broken on purpose: a write and its save are not one transaction (the check must notice)
  nosave  without saved calls (the check must notice)
  retry   a caller that got no answer sends the same order again, as callers do
"""
import collections, json, os, shutil, sqlite3, subprocess, sys, tempfile, time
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
    if PLANT == "blind": return []
    db = sqlite3.connect(folder + "/db")
    try: return judged(folder, db)
    finally: db.close() # thousands of stories run in one process


def judged(folder, db):
    out = []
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
    steps = q("SELECT id, step, total FROM steps ORDER BY id"); total = PLANT == "total"; story = ""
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


def expected_state(folder, first, mode):
    """The first run of a story, killed at `first`. It is the same for every second kill, so it is done once and copied."""
    os.makedirs(folder); run(folder, first, mode, CALLS)


def story(before, second, mode):
    with tempfile.TemporaryDirectory() as f:
        f += "/s"; shutil.copytree(before, f)
        again = lambda: [c for c in CALLS if c.split(":")[1] not in answered(f)] if mode == "retry" else []
        if second: run(f, second, mode, again())
        run(f, 0, mode, again())
        return problems(f)


def measure(mode, pool, base):
    """Runs all stories of one mode and returns what happened, without judging it."""
    t = time.time(); f = f"{base}/{mode}-0"
    expected_state(f, 0, mode); n = moments(f); p = problems(f)
    assert not p, p
    # The second kill comes at every moment of the restart; the restart is never longer than the first run.
    firsts = range(1, n + 1); seconds = [0] if mode in ("nosave", "retry") else range(0, n + 1, STEP)
    begun = {a: pool.submit(expected_state, f"{base}/{mode}-{a}", a, mode) for a in firsts}
    for b in begun.values(): b.result()
    jobs = [(a, b) for a in firsts for b in seconds]
    found = list(pool.map(lambda j: (j, story(f"{base}/{mode}-{j[0]}", j[1], mode)), jobs))
    bad = [(j, p) for j, p in found if p]; kinds = collections.Counter(x for _, p in bad for x in p)
    text = f"{mode}: {n} moments, {len(jobs)} stories (kill, restart{', kill again, restart' if len(seconds) > 1 else ''}), {len(bad)} went wrong {dict(kinds)} in {time.time() - t:.0f} s"
    return dict(moments=n, stories=len(jobs), wrong=len(bad), kinds=dict(sorted(kinds.items()))), "\n".join([text] + [f"    {j} {p}" for j, p in bad[:3]])


def verdict(mode, got, reference):
    """Why this mode's result is not acceptable, or nothing. Only `normal` may be clean; the others must find their fault."""
    if got["stories"] < got["moments"] or not got["moments"]: return "stories are missing"
    if mode == "normal": return "stories went wrong" if got["wrong"] else None
    if not got["wrong"]: return "found nothing, but this mode is broken on purpose" if mode != "retry" else "the known fault is gone: if it is fixed, move retry to the modes that must be clean"
    # Repeating a request is a known fault, not a control. It may not change unnoticed, in either direction.
    known = reference.get("retry") or {}
    if mode == "retry" and any(got[x] != known.get(x) for x in ("wrong", "kinds")): return f"differs from reference.json: {reference.get('retry')}. If that is intended, record it with --freeze"


def main(modes, freeze):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reference.json")
    reference = json.load(open(path)) if os.path.exists(path) else {}
    with tempfile.TemporaryDirectory() as base, ThreadPoolExecutor(WORKERS) as pool, ThreadPoolExecutor(len(modes)) as each:
        results = list(each.map(lambda m: measure(m, pool, base), modes))
    failed = False
    for mode, (got, text) in zip(modes, results):
        print(text)
        # The number of second kills depends on STEP; modes with one kill are the same for every STEP.
        if freeze: reference[mode if mode in ("nosave", "retry") else f"{mode} STEP={STEP}"] = got
        why = verdict(mode, got, reference)
        if why: failed = True; print(f"FAILED {mode}: {why}")
    if freeze: open(path, "w").write(json.dumps(reference, indent=1, sort_keys=True) + "\n")
    print("FAILED" if failed else "passed")
    return failed


STEP = int(os.environ.get("STEP", 1))
WORKERS = int(os.environ.get("WORKERS", 6))
PLANT = os.environ.get("PLANT")  # a fault in this test itself, for test_run.py: "total" or "blind"
if __name__ == "__main__":
    args = sys.argv[1:]; freeze = "--freeze" in args
    sys.exit(main([a for a in args if a != "--freeze"] or ["normal"], freeze))
