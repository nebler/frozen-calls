#!/usr/bin/env python3
"""A strict reader of the server's saved calls, row format 4, written from ROW4.md alone.

    row4.py print FILE WORDS     one row, judged as its own actor and build would; WORDS of data memory (0x8000...)"""
import sys
from struct import unpack_from


def judge(b, space, actor, build, number, due, words, most_cpu):
    if len(b) < 8: return "too_short"
    if b[:4] != b"FRZN" or b[4:8] != b"\4\0\0\0": return "format"
    if len(b) < 112: return "too_short"
    if b[8:24] != space: return "other_namespace"
    if b[24:40] != actor: return "other_actor"
    if b[40:48] != build: return "other_build"
    num, when, answered, cpu, clock, clock_at, n = unpack_from("<7Q", b, 48)
    if (num, when) != (number, due): return "number"
    if answered > 1: return "stage"
    if cpu > most_cpu: return "cpu"
    if clock >= 1 << 63 or clock_at >= 1 << 63: return "clock"
    if n * 12 > len(b) - 112: return "changes"
    last = 8191
    for i in range(n):
        place, = unpack_from("<I", b, 104 + 12 * i)
        if not last < place < words: return "place"
        last = place
    at = 104 + 12 * n
    size, = unpack_from("<Q", b, at)
    if size != len(b) - at - 8: return "length"
    if not answered: return "answer" if size else "ok"
    return "ok" if 8 <= size <= 65472 and unpack_from("<Q", b, at + 8)[0] < 2 else "answer"


def own(b):
    """What the row says about itself: the arguments with which its own server would read it."""
    return b[8:24], b[24:40], b[40:48], *unpack_from("<2Q", b, 48)


def main(a):
    if len(a) != 3 or a[0] != "print": sys.exit(__doc__)
    b = open(a[1], "rb").read(); v = judge(b, *own(b), int(a[2], 0), 1 << 63) if len(b) >= 112 else "too_short"
    print(v)
    if v != "ok": return 1
    f = unpack_from("<7Q", b, 48); at = 104 + 12 * f[6]
    for name, x in zip(("namespace", "actor", "build"), own(b)): print(f"{name:10} {x.hex()}")
    for name, x in zip(("number", "due", "answered", "cpu_ns", "clock", "clock_at", "changes"), f): print(f"{name:10} {x}")
    for i in range(f[6]): print(f"{'word':10} {unpack_from('<I', b, 104 + 12 * i)[0]} {unpack_from('<Q', b, 108 + 12 * i)[0]:016x}")
    print(f"{'answer':10} {b[at + 8:].hex()}")


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
