#!/usr/bin/env python3
"""Kills the server at every moment it can be interrupted, starts it again, kills it once more, and checks the database.

usage: run.py [--freeze] [normal|alone|notx|nosave|retry|split|split-notx|frames|frames-notx|order|order-frames|order-frames-notx|waits|order-waits|order-frames-waits|split-waits|frames-waits]...
Exits with 1 if `normal`, `alone`, `split`, `frames`, `order` or `order-frames` has a wrong story, if a control finds nothing, or if `retry` finds other faults
than reference.json. When a mode with frames and its twin without them both run, every single story must get the same verdict in both.
The number of moments is not compared: it changes with every request the server makes.
STEP=n takes every n-th second kill, WORKERS=n runs n stories at a time.
  normal  saved calls as they are
  alone   the same, but every end has a commit of its own (FROZEN_JOIN_END=0; so has `retry`, all others join it with the last write: docs/ending.md)
  notx    broken on purpose: a write and its save are not one transaction (the check must notice)
  nosave  without saved calls (the check must notice)
  retry   a caller that got no answer sends the same order again, as callers do
  split   calls of a function that a compiler has split at its waits, beside one that is not split; saved as memory
  frames  the same calls, but the split ones are saved as frames (docs/frames.md)
  waits, and any of the others with -waits   a wait after a write is saved in the commit of the write (docs/join-wait.md)
  order, order-frames   the calls of `normal` to an actor written in Blood whose `order` can be a frame while it waits
"""
import collections, json, os, shutil, sqlite3, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CALLS = ["order:a", "tour:b", "order:c"]
SPLIT_CALLS = ["split:5", "tale:200", "split:9"]
# What each of these writes, in this order. The last number of a split call is only right if no variable was lost.
LINES = {"5": ["S5 1", "S5 3", "S5 = 29"], "9": ["S9 1", "S9 3", "S9 = 33"], "200": ["A0 200", "A1 15", "A2 156"]}


def is_split(mode): return mode.split("-")[0] in ("split", "frames")
def is_order(mode): return mode.startswith("order")
def with_frames(mode): return "frames" in mode.split("-")
def twin(mode): return mode.replace("order-frames", "order") if is_order(mode) else mode.replace("frames", "split")
def image_of(mode): return "split" if is_split(mode) else "order" if is_order(mode) else os.environ.get("WAITER", "waiter")
def calls_of(mode): return SPLIT_CALLS if is_split(mode) else CALLS


def run(folder, kill, mode, calls, seed):
    env = dict(os.environ, SEED=str(seed), DB=folder + "/db", LOG=folder + "/log", KILL=str(kill), CALLS=",".join(calls))
    env.setdefault("FROZEN_JOIN_END", str(int(mode not in ("alone", "retry"))))
    if mode != "nosave": env["DURABLE"] = "1"
    if mode.endswith("notx"): env["NOTX"] = "1"
    if mode.endswith("waits"): env["FROZEN_JOIN_WAIT"] = "1"
    if is_split(mode): env["ACTOR"] = "probe"
    if is_split(mode) or is_order(mode): env["FROZEN_FRAMES"] = str(int(with_frames(mode)))
    p = subprocess.run([ROOT + "/build/bin/everypoint", f"{ROOT}/build/images/{image_of(mode)}.elf"], env=env, capture_output=True, text=True, timeout=60)
    if p.returncode not in (0, 137): raise SystemExit(f"kill {kill}, {mode}: exit {p.returncode}\n{p.stderr[-800:]}")
    return p.returncode == 137


def answered(folder):
    return {l.split(" ", 1)[1] for l in open(folder + "/log").read().splitlines() if l.startswith("ok ")}


def problems(folder, judge=None):
    """What is wrong in the actor's database after everything had time to finish."""
    if PLANT == "blind": return []
    db = sqlite3.connect(folder + "/db")
    try: return (judge or judged)(folder, db)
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


def judged_split(folder, db):
    q = lambda s: db.execute(s).fetchall()
    if not q("SELECT 1 FROM sqlite_master WHERE name = 'log'"): return ["no tables"]
    wrote = [w for w, in q("SELECT what FROM log ORDER BY id")]; ok = answered(folder); out = []
    for call, lines in LINES.items():
        kind = "the unsplit call" if call == "200" else "a split call"; got = [w for w in wrote if w.startswith(lines[0].split()[0] + " " if kind == "a split call" else "A")]
        if not got and call in ok: out.append("answered but not in the database")
        elif len(got) != len(set(got)): out.append(f"{kind} wrote twice")
        elif got and got != lines: out.append(f"{kind} stopped halfway" if got == lines[:len(got)] else f"{kind} went on with wrong variables")
    if len(set(wrote) - {l for ls in LINES.values() for l in ls}): out.append("a line that no call writes")
    if q("SELECT 1 FROM _frozen"): out.append("a frozen call was left behind")
    if q("SELECT 1 FROM sqlite_master WHERE name = '_frozen_failed'") and q("SELECT 1 FROM _frozen_failed"): out.append("a call failed")
    return sorted(set(out))


def saved_kinds(folder):
    """How many calls lie in this database as memory, and how many as frames. The word at 4 holds the format, then the kind."""
    db = sqlite3.connect(folder + "/db")
    try: return collections.Counter(["memory", "frame"][int.from_bytes(row[6:8], "little")] for row, in db.execute("SELECT computer FROM _frozen"))
    except sqlite3.OperationalError: return collections.Counter() # killed before there was a table
    finally: db.close()


def moments(folder):
    return int([l for l in open(folder + "/log").read().splitlines() if l.startswith("moments")][-1].split()[1])


def expected_state(folder, first, mode):
    """The first run of a story, killed at `first`. It is the same for every second kill, so it is done once and copied."""
    os.makedirs(folder); run(folder, first, mode, calls_of(mode), first * 10)


def story(before, first, second, mode):
    with tempfile.TemporaryDirectory() as f:
        f += "/s"; shutil.copytree(before, f)
        again = lambda: [c for c in calls_of(mode) if c.split(":")[1] not in answered(f)] if mode == "retry" else []
        if second: run(f, second, mode, again(), first * 10 + 1)
        run(f, 0, mode, again(), first * 10 + 2)
        return problems(f, judge_of(mode))


def judge_of(mode): return judged_split if is_split(mode) else judged


def measure(mode, pool, base):
    """Runs all stories of one mode and returns what happened, without judging it."""
    t = time.time(); f = f"{base}/{mode}-0"
    expected_state(f, 0, mode); n = moments(f); p = problems(f, judge_of(mode))
    assert not p, p
    # The second kill comes at every moment of the restart; the restart is never longer than the first run.
    firsts = range(1, n + 1); seconds = [0] if mode in ("nosave", "retry") else range(0, n + 1, STEP)
    begun = {a: pool.submit(expected_state, f"{base}/{mode}-{a}", a, mode) for a in firsts}
    for b in begun.values(): b.result()
    jobs = [(a, b) for a in firsts for b in seconds]
    found = list(pool.map(lambda j: (j, story(f"{base}/{mode}-{j[0]}", *j, mode)), jobs))
    bad = [(j, p) for j, p in found if p]; kinds = collections.Counter(x for _, p in bad for x in p)
    text = f"{mode}: {n} moments, {len(jobs)} stories (kill, restart{', kill again, restart' if len(seconds) > 1 else ''}), {len(bad)} went wrong {dict(kinds)} in {time.time() - t:.0f} s"
    if is_split(mode) or is_order(mode):
        saved = sum((saved_kinds(f"{base}/{mode}-{a}") for a in firsts), collections.Counter()); text += f"; saved at the first kill: {saved['frame']} frames, {saved['memory']} memories"
        STORIES[mode] = dict(found), saved
    return dict(moments=n, stories=len(jobs), wrong=len(bad), kinds=dict(sorted(kinds.items()))), "\n".join([text] + [f"    {j} {p}" for j, p in bad[:3]])


def verdict(mode, got, reference):
    """Why this mode's result is not acceptable, or nothing. Only `normal` may be clean; the others must find their fault."""
    if got["stories"] < got["moments"] or not got["moments"]: return "stories are missing"
    if is_split(mode) or is_order(mode):
        found, saved = STORIES[mode]
        if not saved["memory"]: return "no call was saved as memory"
        if with_frames(mode) != bool(saved["frame"]): return "no call was saved as a frame" if with_frames(mode) else "a frame was saved though nobody asked for it"
        other = STORIES.get(twin(mode)) if with_frames(mode) else None
        if other and other[0] != found: return f"{sum(other[0].get(j) != p for j, p in found.items())} stories end otherwise than with memories"
    if mode.removesuffix("-waits") in ("normal", "alone", "waits", "split", "frames", "order", "order-frames"): return "stories went wrong" if got["wrong"] else None
    if not got["wrong"]: return "found nothing, but this mode is broken on purpose" if mode != "retry" else "the known fault is gone: if it is fixed, move retry to the modes that must be clean"
    # Repeating a request is a known fault, not a control. It may not change unnoticed, in either direction.
    known = reference.get("retry") or {}
    if mode == "retry" and any(got[x] != known.get(x) for x in ("wrong", "kinds")): return f"differs from reference.json: {reference.get('retry')}. If that is intended, record it with --freeze"


def main(modes, freeze):
    skipped = [m for m in modes if not image_of(m).startswith("waiter") and not os.path.exists(f"{ROOT}/build/images/{image_of(m)}.elf")]
    for m in skipped: print(f"{m}: skipped: no frame program")
    modes = [m for m in modes if m not in skipped]
    if not modes: print("nothing ran"); return False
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
    print("FAILED" if failed else "passed" + f", {len(skipped)} skipped" * bool(skipped))
    return failed


STEP = int(os.environ.get("STEP", 1))
WORKERS = int(os.environ.get("WORKERS", 6))
STORIES = {}  # of the split modes: the verdict on every story, and what was saved
PLANT = os.environ.get("PLANT")  # a fault in this test itself, for test_run.py: "total" or "blind"
if __name__ == "__main__":
    args = sys.argv[1:]; freeze = "--freeze" in args
    sys.exit(main([a for a in args if a != "--freeze"] or ["normal"], freeze))
