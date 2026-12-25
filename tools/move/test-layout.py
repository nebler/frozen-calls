#!/usr/bin/env python3
"""Tests of frame.py: test-layout.py CODE.ll LAYOUT.json. It must stop when the code and the layout differ, and at a layout
that could carry an address. A program with the same layout and other code must get another number."""
import json, os, re, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(1, os.path.dirname(here)); import atmost; atmost.programs(2000)    # a limit that refuses
code, raw = open(sys.argv[1]).read(), open(sys.argv[2]).read()
failed = 0


def run(ll, js):
    with tempfile.TemporaryDirectory() as t:
        open(t + "/c.ll", "w").write(ll), open(t + "/l.json", "w").write(js)
        r = subprocess.run([sys.executable, here + "/frame.py", "check", t + "/c.ll", t + "/l.json"], capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr


def ok(good, what, out=""):
    global failed
    failed += not good
    print("ok  " if good else "FAIL", what, "" if good else out)


def other(change):
    d = json.loads(raw)
    change(d, d["functions"][d["root"]][0])
    return json.dumps(d, sort_keys=True, separators=(",", ":")) + "\n"


code_, numbers, err = run(code, raw)
ok(code_ == 0, "the code does what the layout says", err)
layouts = {
    "a field that is an address": lambda d, s: s["fields"][0].update(type="ptr", members=[]),
    "an address inside a record": lambda d, s: s["fields"][0].update(type="x", members=[{"offset": 0, "size": 8, "type": "ptr"}]),
    "a field that owns something": lambda d, s: s["fields"][0].update(ownership="noncopy"),
    "a type nobody knows": lambda d, s: s["fields"][0].update(type="thing", members=[]),
    "a field at another place": lambda d, s: s["fields"][0].update(offset=s["fields"][0]["offset"] + 8),
    "a field too many": lambda d, s: (s["fields"].append(dict(s["fields"][0], offset=s["size"], size=8, type="u64")), s.update(size=s["size"] + 8)),
    "another size": lambda d, s: s.update(size=s["size"] + 8),
    "another alignment": lambda d, s: s.update(alignment=16),
    "another position": lambda d, s: s.update(position=9),
    "another next function": lambda d, s: s.update(resume_callee="@other"),
    "another byte order": lambda d, s: d.update(byte_order="big"),
    "another format": lambda d, s: d.update(format=2),
    "a header of another form": lambda d, s: d["header"][1].update(size=4),
    "a root that is not there": lambda d, s: d.update(root="@other"),
}
for what, change in layouts.items():
    c, out, err = run(code, other(change))
    ok(c != 0 and "Traceback" not in err, "refused, the layout has " + what, out + err)
c, out, err = run(code, raw.replace(",", ", "))
ok(c != 0 and "one form" in err, "refused, the same layout written in another way", out + err)
c, out, err = run(code, raw[:-20])
ok(c != 0 and "Traceback" not in err, "refused, a layout cut short", out + err)
moved = re.sub(r"(%cts_dst_\d+_0 = getelementptr inbounds i8, ptr %cts_fr_\d+, i64 )8", r"\g<1>12", code)
assert moved != code
c, out, err = run(moved, raw)
ok(c != 0 and "different fields" in err, "refused, code that saves a field where it does not read it", out + err)
for what, old, new in (("another system", "target triple = ", "target triple = \"x\" ;"), ("another processor model", '"target-cpu"="', '"target-cpu"="x')):
    c, out, err = run(code.replace(old, new), raw)
    ok(c == 0 and out == numbers, "the same numbers for " + what, out + err)
c, out, err = run(re.sub(r" = add (nuw )?i64 (%r_\d+), ", r" = sub i64 \2, ", code, count=1), raw)
ok(c == 0 and out.splitlines()[0] == numbers.splitlines()[0] and out != numbers, "the same layout and other code: only the number of the code differs", out + err)
print("failed:", failed)
sys.exit(failed != 0)
