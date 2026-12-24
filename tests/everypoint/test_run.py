#!/usr/bin/env python3
"""Tests the test: run.py must fail when a story goes wrong, and when a control that must go wrong does not."""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
# name, modes, planted fault, must it pass?
CASES = [
    ("clean", ["normal"], {}, True),
    ("a wrong total is expected", ["normal"], {"PLANT": "total"}, False),
    ("a control that finds nothing", ["notx"], {"PLANT": "blind"}, False),
    ("the controls find their fault", ["notx", "nosave"], {}, True),
    ("retry, the known fault, as recorded", ["retry"], {}, True),
    ("retry suddenly looks fine", ["retry"], {"PLANT": "blind"}, False),
]


def one(case):
    name, modes, plant, want = case
    p = subprocess.run([sys.executable, HERE + "/run.py", *modes], env=dict(os.environ, STEP="27", WORKERS="2", **plant), capture_output=True, text=True)
    ok = (p.returncode == 0) == want
    print(f"{'ok ' if ok else 'BAD'} {name}: exit {p.returncode}" + ("" if ok else "\n" + p.stdout + p.stderr))
    return ok


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool: sys.exit(not all(list(pool.map(one, CASES))))
