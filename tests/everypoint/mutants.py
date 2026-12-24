#!/usr/bin/env python3
"""Puts each mistake back that was once fixed, or plants a new one, and checks that a test notices.

usage: mutants.py [NAME]...     Exits with 1 if a mistake is not noticed, or if its place in the code is gone.
Each one is built in a copy of this checkout. WORKERS=n (default 3) copies at a time.
"""
import os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
KIT = os.path.abspath(os.environ.get("KIT", ROOT + "/build/rivet/rivetkit-blood/rivet/native"))
F, R = "tests/everypoint/faults.py", "tests/everypoint/run.py"
# name, file, text, what replaces it, the test that must fail
MUTANTS = [
    ("start gives up when its turn ends", "runner/server.c", "while (d.state == W_PREEMPTED);", "while (0);", [F, "busy machine"]),
    ("no range check", "runner/row.c", "if (!wall_may_change(c.i, c.v0 | (u)c.v1 << 32))", "if (0)", [F, "every damaged"]),
    ("no range check, whole server", "runner/row.c", "if (!wall_may_change(c.i, c.v0 | (u)c.v1 << 32))", "if (0)", [F, "harms"]),
    ("range one too far", "runner/wall.c", "return i >= BOXALL / 8;", "return i >= BOXALL / 8 - 1;", [F, "every damaged"]),
    ("order not checked", "runner/row.c", "if (i && c.i <= last)", "if (0)", [F, "every damaged"]),
    ("left-over bytes accepted", "runner/row.c", "if (len != size - at - 8)", "if (len > size - at - 8)", [F, "every damaged"]),
    ("count not checked", "runner/row.c", "if (n > (size - HEAD - 8) / CHANGE)", "if (0)", [F, "every damaged"]),
    ("large input is empty", "runner/server.c", "if (in.n > WALL_BOX)", "if (in.n > WALL_BOX) in.n = 0; if (0)", [F, "input at"]),
    ("large answer of the database is empty", "runner/server.c", "if (ans.n > WALL_BOX)\n", "if (ans.n > WALL_BOX) ans.n = 0, num(&ans, 0); if (0)\n", [F, "database answer"]),
    ("large request is dropped", "runner/kernel.c", "*(volatile u *)mail.box = 1;", "return 0;", [F, "request at"]),
    ("large result looks fine", "runner/wall.c", "c->state = k < 8 || k > BOXCAP ? W_TOO_LARGE :", "c->state = 0 ? W_TOO_LARGE :", [F, "answer at the limit"]),
]


def one(m):
    name, file, old, new, how = m
    with tempfile.TemporaryDirectory() as t:
        for d in ("runner", "tests/everypoint"): shutil.copytree(f"{ROOT}/{d}", f"{t}/{d}")
        os.makedirs(t + "/build/obj"); shutil.copy(ROOT + "/build/obj/waiter.a", t + "/build/obj/")
        s = open(f"{t}/{file}").read()
        if s.count(old) != 1: print(f"BAD {name}: its place occurs {s.count(old)} times in {file}"); return False
        open(f"{t}/{file}", "w").write(s.replace(old, new))
        env = dict(os.environ, KIT=KIT, WORKERS="2", STEP="27")
        b = subprocess.run([t + "/tests/everypoint/build.sh"], env=env, capture_output=True, text=True)
        if b.returncode: print(f"BAD {name}: does not build\n{b.stderr[-500:]}"); return False
        p = subprocess.run([sys.executable, f"{t}/{how[0]}", *how[1:]], env=env, capture_output=True, text=True)
        why = [l.strip() for l in p.stdout.splitlines() if l.startswith("      ") or l.startswith("FAILED")]
        print(f"{'ok  noticed' if p.returncode else 'BAD NOT NOTICED'}: {name}" + (f" ({why[-1][:110]})" if why and p.returncode else ""), flush=True)
        return p.returncode != 0


if __name__ == "__main__":
    todo = [m for m in MUTANTS if not sys.argv[1:] or any(w in m[0] for w in sys.argv[1:])]
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", 3))) as pool: done = list(pool.map(one, todo))
    print(f"{sum(done)} of {len(done)} mistakes noticed"); sys.exit(not all(done) or not done)
