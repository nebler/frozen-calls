#!/usr/bin/env python3
"""What a numbered call costs its server must not grow with the number of calls that its actor holds. Every call comes to one actor, waits
there until all are there, and ends. Counted are the branches that the server's own code takes, not time: so the answer is the same on a
busy machine, and a loop over all calls shows although each round of it is short.
usage: cost.py [planted]   planted: the same with one loop at a time put back; each must be noticed.   FEW, MANY: how many calls"""
import os, re, shutil, sqlite3, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run import ROOT, IMAGE, cbor
FEW, MANY = int(os.environ.get("FEW", 200)), int(os.environ.get("MANY", 1600)); MOST = 1.5
C, D = "calls/calls.c", "calls/decide.c"
MISTAKES = {  # each is a loop over all that the actor holds. The lists keep their members either way
    "a call is looked for from the first one on": [("calls/names.h", "    return name_same(l->slot[h & (l->slots - 1)].first, h, text);", "    struct name *n = l->first;\n    while (n && (n->hash != h || strcmp(n->text, text))) n = n->next;\n    return n;")],
    "the table stays as small as it began": [("calls/names.h", "l->slots ? 2 * l->slots : 8", "l->slots ? l->slots : 8")],
    "every request goes through all that are held": [(D, "ask_alarm(d), accept(d, PAIR(d->held.last));", "ask_alarm(d), accept_held(d);")],
    "every request counts the open calls": [(D, "    int64_t n = d->open + d->calls_held;", "    int64_t n = d->calls_held;\n    for (struct name *i = d->rows.first; i; i = i->next) n += ENTRY(i)->mine && !over(ENTRY(i));")],
    "whether a call is open is asked of each": [(D, "if (d->open > (decide_ends_damaged ? 0 : d->damaged)) return;", "bool any = false;\n    for (struct name *i = d->rows.first; i; i = i->next) any |= ENTRY(i)->mine && !over(ENTRY(i));\n    if (any) return;")],
    "every event looks at all calls for those that are over": [(C, "        struct names gone_ = {0};\n", "        struct names gone_ = {0};\n        for (struct name *i = t->kept.first; i; i = i->next) look_at(t, KEPT(i));\n")],
    "every event goes through all who want a call to end": [(C, "    struct table *t = a->table;\n    while (t->ends.n &&", "    struct table *t = a->table;\n    static int there;\n    for (struct name *i = t->ends.first; i; i = i->next) there += decide_find(t->d, i->text) != 0;\n    while (t->ends.n &&")],
}


def branches(server, n, kind):
    """For one call, when `n` of them are there. "started": by a server that finds all of them in the database."""
    with tempfile.TemporaryDirectory() as f:
        with open(f + "/script", "w") as o:
            for i in range(n):
                line = lambda when, how, number: o.write("\t".join([when, how, number, "1" if how == "send" else "2", "order", cbor(dict(text=str(i), wait_ms=600_000)).hex(), number]) + "\n")
                line("0", "send", f"n-{i}")
            if kind == "fetched":
                for i in range(n): line("+300000", "attach", f"n-{i}")
            if kind == "cancelled":
                for i in range(n): line("+300000", "cancel", f"n-{i}")
        env = dict(os.environ, DB=f + "/db", LOG=f + "/log", SCRIPT=f + "/script", HIST=f + "/hist", SERVER="s1", CLOCK=str(18 * 10**17), SETTLE="3000", FROZEN_ACTOR_CALLS="1000000", FROZEN_ACTOR_BYTES=str(1 << 36))
        if kind == "started":
            subprocess.run([server, IMAGE], env=dict(env, FOR="1000", **{"SETTLE": "1"}), capture_output=True, timeout=600); assert "\nbranches " in open(f + "/log").read(); [open(f + x, "w").close() for x in ("/script", "/log")]; env["CLOCK"] = str(18 * 10**17 + 5 * 10**9)
        p = subprocess.run([server, IMAGE], env=env, capture_output=True, text=True, timeout=600); log = open(f + "/log").read(); state = 2 if kind == "cancelled" else 1
        ended = sqlite3.connect(f + "/db").execute("SELECT count(*) FROM _calls WHERE state = ?", (state,)).fetchone()[0]
        if p.returncode or ended != n or not p.stderr.rstrip().endswith("0 copies left"): return f"exit {p.returncode}, {ended} of {n} ended, {p.stderr.splitlines()[-1:]}"
        return int(re.search(r"^branches (\d+)$", log, re.M)[1]) / n


def judge(source, name="", kinds=("waiting", "fetched", "cancelled", "started")):
    with tempfile.TemporaryDirectory() as f:
        if name:
            for d in ("calls", "runner"): shutil.copytree(f"{ROOT}/{d}", f"{f}/{d}")
            for file, old, new in MISTAKES[name]:
                s = open(f"{f}/{file}").read(); assert s.count(old) == 1, (name, s.count(old)); open(f"{f}/{file}", "w").write(s.replace(old, new))
        b = subprocess.run(["bash", ROOT + "/calls/build.sh"], env=dict(os.environ, COUNT="1", SRC=f if name else ROOT, OUT=f + "/server"), capture_output=True, text=True)
        if b.returncode: sys.exit("does not build: " + b.stderr[-500:])
        out = []
        for kind in kinds:
            with ThreadPoolExecutor(2) as pool: few, many = pool.map(lambda n: branches(f + "/server", n, kind), (FEW, MANY))
            fine = not isinstance(few, str) and not isinstance(many, str) and many < MOST * few
            out.append((fine, f"{kind}: " + (f"{few:.0f} branches for each of {FEW} calls, {many:.0f} for each of {MANY}" if not isinstance(few, str) and not isinstance(many, str) else f"{few}; {many}")))
            if name and not fine: break
        return out


if __name__ == "__main__":
    if sys.argv[1:] != ["planted"]:
        bad = 0
        for fine, text in judge(ROOT): bad += not fine; print("ok  " if fine else "RED ", text)
        sys.exit(bool(bad))
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool: done = list(pool.map(lambda n: (n, judge(ROOT, n)), MISTAKES))
    missed = 0
    for name, out in done:
        fine, text = out[-1]; missed += fine; print("MISSED" if fine else "red   ", f"{name}  ({text})")
    print(f"{len(done)} mistakes, {missed} missed"); sys.exit(bool(missed))
