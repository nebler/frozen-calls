#!/usr/bin/env python3
"""Tests of the checks inside a frame payload, and of what they cannot see: test-frame.py PROVIDER PROGRAM.
Every damaged payload gets a correct label and checksum, as a faulty or dishonest maker would give it."""
import os, struct, subprocess, sys, tempfile
import move

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(1, os.path.dirname(here)); import atmost; atmost.programs(2000)    # a limit that refuses
provider, program = sys.argv[1:3]
failed = 0
HEAD = 36


def run(*a, **env):
    r = subprocess.run([sys.executable, here + "/move.py", *a], capture_output=True, text=True, env={**os.environ, **env})
    return r.returncode, r.stdout + r.stderr


def ok(good, what, out=""):
    global failed
    failed += not good
    print("ok  " if good else "FAIL", what)
    if not good:
        print(out)


def put(p, at, form, v):
    b = bytearray(p)
    struct.pack_into(form, b, at, v)
    return bytes(b)


with tempfile.TemporaryDirectory() as t:
    f, x = t + "/calls", t + "/x"
    code, out = run("export", provider, program, "8", f)
    ok(code == 0, "export 8 calls", out)
    calls = move.load(f)
    label, p = move.read(calls[1])  # call 1 waits for the second time
    _, other = move.read(calls[5])  # another call at the same wait
    wall = b"frame/no wall" not in label["maker"]

    def with_payload(q):
        move.store(x, [calls[0], move.seal(label, 1, q), calls[2]])

    first, last = (struct.unpack_from("<Q", p, at)[0] for at in (HEAD + 8, len(p) - 8))
    count, size, asked = struct.unpack_from("<I", p)[0], len(p) - HEAD, struct.unpack_from("<Q", p, 16)[0]
    damaged = [
        ("cut_short", p[:20]), ("frame_count", put(p, 0, "<I", count + 1)), ("request", put(p, 4, "<I", 9)), ("function", put(p, 24, "<Q", 77)),
        ("frame_length", p + b"\0" * 8), ("frame_length", put(p + b"\0" * 16, 32, "<I", size + 16)), ("frame_length", put(p[:-8], 32, "<I", size - 8)), ("position", put(p, HEAD, "<H", 999)),
        ("padding", put(p, HEAD + 2, "<H", 8)), ("unused_bytes", put(p, HEAD + 4, "<I", 1)),
    ]
    for name, q in damaged:
        with_payload(q)
        code, out = run("import", provider, program, x)
        ok(code == 1 and f"right=2 wrong=0 lost=0 refused={name}:1 " in out, f"refused by name: {name}, its neighbours continue", out)
        if name != "cut_short":  # the one check without which the others could not read
            code, out = run("import", provider, program, x, MOVE_PLANTED_FAULT=name)
            ok("MOVE import" in out and f"refused={name}:1" not in out, f"  and this test notices when the check for {name} is gone", out)
            if name == "position":
                want = "right=2 wrong=1 lost=0" in out if wall else "lost=" in out and "lost=0" not in out
                ok(want, "  such a frame ends " + ("alone, in its wall" if wall else "the whole process, without a wall"), out)

    # What no check of one frame can see. The checksum was made again, so it agrees.
    unseen = [("a changed first value", put(p, HEAD + 8, "<Q", first + 1), 1), ("a changed last value", put(p, len(p) - 8, "<Q", last - 1), 1),
              ("another open request", put(p, 16, "<Q", asked + 5), 1), ("the frame of another call", other, 1)]
    for what, q, _ in unseen:
        with_payload(q)
        code, out = run("import", provider, program, x)
        ok("right=2 wrong=1 lost=0 refused=0" in out, f"not seen by any check, only by its wrong answer: {what}", out)

    # With a key that the changer does not have, each of them is refused before it runs.
    for n in "ab":
        with open(f"{t}/key-{n}", "wb") as k:
            k.write(os.urandom(32))
    a, b = ({"MOVE_KEY": f"{t}/key-{n}"} for n in "ab")
    code, out = run("export", provider, program, "8", f, **a)
    ok(code == 0 and run("import", provider, program, f, **a)[0] == 0, "sealed with a key: all continue where the key is", out)
    ok("refused=seal:8" in run("import", provider, program, f, **b)[1], "another key: all refused, seal")
    ok("refused=seal:8" in run("import", provider, program, f)[1], "no key here: all refused, seal")
    keyed = move.load(f)
    for what, q, _ in unseen:
        i = move.LABEL.size
        changed = keyed[1][:i] + q + keyed[1][-move.SEAL:]                     # the old seal kept
        again = move.seal(label, 1, q)                                          # a checksum made again, without a key
        move.store(x, [keyed[0], changed, again, keyed[2]])
        code, out = run("import", provider, program, x, **a)
        ok("right=2 wrong=0 lost=0 refused=seal:2" in out, f"refused with a key: {what}", out)
    moved = keyed[1][:148] + struct.pack("<Q", 5) + keyed[1][156:]
    move.store(x, [keyed[0], moved, keyed[2]])
    ok("right=2 wrong=0 lost=0 refused=seal:1" in run("import", provider, program, x, **a)[1], "refused with a key: a frame put under another call's number")
print("failed:", failed)
sys.exit(failed != 0)
