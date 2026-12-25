#!/usr/bin/env python3
"""Tests of move.py on one machine: test.py PROVIDER PROGRAM [COUNT]. Every mismatch must be refused under its own name,
and with that one check taken out the same test must fail."""
import os, struct, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import move

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(1, os.path.dirname(here)); import atmost; atmost.programs(2000)    # a limit that refuses
provider, program = sys.argv[1:3]
count = sys.argv[3] if len(sys.argv) > 3 else "50"
failed = 0


def run(*a, planted=None):
    env = dict(os.environ, **({"MOVE_PLANTED_FAULT": planted} if planted else {}))
    r = subprocess.run([sys.executable, here + "/move.py", *a], capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def ok(good, what, out=""):
    global failed
    failed += not good
    print("ok  " if good else "FAIL", what)
    if not good:
        print(out)


with tempfile.TemporaryDirectory() as t:
    f = t + "/calls"
    code, out = run("export", provider, program, count, f)
    ok(code == 0, f"export {count} calls", out)
    code, out = run("import", provider, program, f)
    ok(code == 0 and f"right={count} wrong=0 lost=0 refused=0" in out, "all continue in a new process", out)
    good = move.load(f)
    d, payload = move.read(good[1])

    def relabel(p=payload, **change):
        return move.seal({**d, **change}, change.get("number", 1), p)

    flip = bytes([d["program"][0] ^ 1]) + d["program"][1:]
    bad = {  # one call changed in one way, sealed again where a dishonest or foreign maker would have
        "not_a_saved_call": b"FRZY" + good[1][4:],
        "envelope_format": good[1][:4] + struct.pack("<H", 2) + good[1][6:],
        "length": good[1][:-1],
        "checksum": good[1][:200] + bytes([good[1][200] ^ 1]) + good[1][201:],
        "seal": good[1][:13] + b"\1" + good[1][14:],
        "payload_kind": relabel(kind=99),
        "payload_format": relabel(payload_format=d["payload_format"] + 1),
        "processor_family": relabel(family=2),
        "processor_features": relabel(features=d["features"] | 0x8000),
        "build": relabel(program=flip),
        "start_state": relabel(start=flip),
    }
    assert set(bad) == set(move.REFUSALS)

    def one(item):
        name, b = item
        p = f"{t}/{name}"
        move.store(p, [good[0], b, good[2]])
        a = run("import", provider, program, p)
        by_label = name in move.REFUSALS[5:]
        return name, a, run("import", provider, program, p, planted=name) if by_label else None

    with ThreadPoolExecutor(2) as pool:
        for name, (code, out), planted in pool.map(one, bad.items()):
            ok(code == 1 and f"right=2 wrong=0 lost=0 refused={name}:1 " in out, f"refused by name: {name}, its neighbours continue", out)
            if planted:
                ok(f"refused={name}:1" not in planted[1], f"  and this test notices when the check for {name} is gone", planted[1])
    for what, calls in (("the same call twice", [good[1], good[1]]), ("an empty payload", [relabel(b"")]), ("a payload cut short", [relabel(payload[:-3])])):
        move.store(t + "/x", calls)
        code, out = run("import", provider, program, t + "/x")
        ok(code == 1 and "Traceback" not in out, f"not accepted: {what}", out)
    whole = open(f, "rb").read()
    for what, b in (("a file cut short", whole[:-5]), ("bytes after the end", whole + b"x"), ("no file of calls", b"hello, world")):
        open(t + "/x", "wb").write(b)
        code, out = run("import", provider, program, t + "/x")
        ok(code == 1 and "Traceback" not in out, f"not accepted: {what}", out)
print("failed:", failed)
sys.exit(failed != 0)
