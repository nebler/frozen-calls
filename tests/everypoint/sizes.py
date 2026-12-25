#!/usr/bin/env python3
"""What one split call saves, as memory and as frames: every row it writes, in order, with the size of its parts. Needs build.sh.

usage: sizes.py [CALL]      a call of the actor `split`, usually split:5. Counts and sizes, no times.
The server is stopped at every moment. The rows found then are the ones that the call wrote; two that
differ only in the computing time used, and so in the sum, are the same save.
"""
import os, struct, sys, tempfile
sys.dont_write_bytecode = True
from faults import Actor, ROOT


def same(row): return row[:72] + row[80:-8]


def rows(call, frames):
    out = []
    with tempfile.TemporaryDirectory() as f:
        a = Actor(f); kill = 1
        while True:
            a.clean(); code = a.run(call, image="split", KILL=kill, FROZEN_FRAMES=frames, SEED=1); kill += 1
            if code != 137: return out
            if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'"):
                for row, in a.rows("SELECT computer FROM _frozen"):
                    if not out or same(out[-1]) != same(row): out.append(row)


if __name__ == "__main__":
    if not os.path.exists(ROOT + "/build/images/split.elf"): sys.exit("skipped: no frame program")
    call = sys.argv[1] if sys.argv[1:] else "split:5"; totals = []
    for frames in (0, 1):
        print(f"{call}, FROZEN_FRAMES={frames}"); all_ = rows(call, frames); totals.append(all_)
        for i, row in enumerate(all_):
            frame = row[6:8] == b"\1\0"; n, = struct.unpack_from("<Q", row, 96); state = n if frame else 12 * n
            print(f"  save {i + 1}: {len(row):5} bytes as {'a frame' if frame else 'memory '}: head 104, state {state}, answer {len(row) - 120 - state}, its length and the sum 16")
        print(f"  together {sum(map(len, all_))} bytes in {len(all_)} saves")
    split = [i for i, row in enumerate(totals[1]) if row[6:8] == b"\1\0"]
    if len(totals[0]) != len(totals[1]): sys.exit("the two kinds did not save equally often")
    print(f"the {len(split)} saves of split code alone: {sum(len(totals[0][i]) for i in split)} bytes as memory, {sum(len(totals[1][i]) for i in split)} as frames")
