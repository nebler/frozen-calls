#!/usr/bin/env python3
"""Takes one rule of calls/watch.c after another out, in a copy; tests/calls/watch.py must turn red each time.   JOBS=n (2)"""
import os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAULTS = {
    "a request keeps the number of the row that is there": ("n->whom, ++w->flight_last, n->x);", "n->whom, post_find(&w->rows, n->whom) ? post_find(&w->rows, n->whom)->nr : ++w->flight_last, n->x);"),
    "a row is removed by any number": ("if (r && r->nr == n->x) post_put(", "if (r) post_put("),
    "a visit removes the row": ("act(w, W_VISIT, 0, r->whom, r->nr); // rule 3", "act(w, W_VISIT, 0, r->whom, r->nr), r->due = INT64_MAX; // rule 3"),
    "it takes actors before its own alarm has started it": ("if (w->ready) wish(", "if (1) wish("),
    "it says stored before its commit": ("        if (n->conn) { // rule 2: a new number, also when there is a row\n", "        if (n->conn) {\n            act(w, W_STORED, n->conn, n->whom, w->flight_last + 1);\n"),
    "two commits at once": ("if (w->ticket || !w->waiting) return;", "if (!w->waiting) return;"),
    "a visit is repeated at every tick": ("r->due <= now && r->asked <= now", "r->due <= now"),
    "an old reply counts": ("if (nr <= w->gone || nr <= w->nr) return d;", ""),
    "the alarm is set before the watcher has the name": ("w->job && w->stored && !w->ok", "w->job && !w->ok"),
    "the alarm is set before the job is confirmed": ("w->job && w->stored && !w->ok", "w->stored && !w->ok"),
    "a visited actor with open calls lets itself be removed": ("if (w->nr && idle) d->remove", "if (w->nr) d->remove"),
    "a lost removal is not said again": ("if (nr == w->gone) w->gone = 0;", "if (nr <= w->gone) return d;"),
    "a late reply leaves a row for ever": ("if (w->ok) leave(w, idle, &d);", "if (w->ok) ;"),
    "a new alarm trusts the old reply": ("return w->nr = 0, w->job = w->stored = w->ok = false,", "return w->nr = 0, w->job = w->ok = false,"),
}


def one(name):
    old, new = FAULTS[name]; s = open(ROOT + "/calls/watch.c").read()
    if s.count(old) != 1: return name, False, f"its place occurs {s.count(old)} times"
    with tempfile.TemporaryDirectory() as t:
        for f in ("pipe.c", "decide.c", "decide.h", "names.h", "watch.h"): open(f"{t}/{f}", "w").write(open(f"{ROOT}/calls/{f}").read())
        open(t + "/watch.c", "w").write(s.replace(old, new))
        if subprocess.run(["cc", "-O1", "-w", "-o", t + "/p", t + "/pipe.c", t + "/decide.c"]).returncode: return name, False, "does not build"
        r = subprocess.run([sys.executable, ROOT + "/tests/calls/watch.py", "1", t + "/p"], env=dict(os.environ, JOBS="1", ONLY="dance"), capture_output=True, text=True)
        return name, r.returncode == 1 and "differ." in r.stdout + "." and "RED" in r.stdout, (r.stdout + r.stderr[-200:]).splitlines()[0][:110]


if __name__ == "__main__":
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool: got = list(pool.map(one, FAULTS))
    for name, red, what in got: print("red   " if red else "MISSED", f"{name}  ({what})")
    missed = sum(not r[1] for r in got); print(f"{len(got)} faults, {missed} missed"); sys.exit(bool(missed))
