#!/usr/bin/env bash
# The servers and the program for the scenarios `rule-*` of tests/real/run.py: an older build meets what a newer one has saved.
# usage: [settings of lab/from.sh] lab/rollback.sh NEWER OLDER BEFORE
#   build/lab/servers/rollback: newer, next (NEWER, and every place it saves carries a stage that no other build knows), older, before (without the rule: the planted mistake), probe.elf
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/rollback X=$PWD/build/lab/src-rollback; . lab/from.sh
take "$3"; make_ before
take "$2"; make_ older
take "$1"; make_ newer
python3 - <<'Q'
def change(f, *pairs):
    s = open(f).read()
    for a, b in pairs: assert s.count(a) == 1, (f, a, s.count(a)); s = s.replace(a, b)
    open(f, "w").write(s)
change("runner/row.c", ("r->answered | r->effects << 8,", "r->answered | 8 | r->effects << 8,"), ("u answered = get(p + 64),", "u answered = get(p + 64) & ~8ull,"))
change("tests/everypoint/guest.c", ("        else if (h.stage == 2)\n            wait_(200000000);", "        else if (h.stage == 2)\n            wait_(50000000000);"),    # `hand`, whose places are frames, waits as long as the others
    ("            v = v == ASKS ? asks(1) : hand(1);\n        } else\n            v = split(0, in + 8, n - 8);\n        o = out, at = 0;\n        num(0), num(9), out[at++] = 'S', num(v);",
     "            v = v == ASKS ? asks(1) : hand(1);\n        } else\n            v = split(0, in + 8, n - 8);\n        o = out, at = 0;\n        num(0), num(9), out[at++] = 'H', num(v);"))    # 'S' and 8 bytes are no CBOR, and Rivet does not pass that on; 'H' and 8 bytes are
Q
make_ next
python3 - <<'Q'
f = "tests/everypoint/guest.c"; s = open(f).read(); a = '} else if (is(act, alen, "wait")) {'; assert s.count(a) == 1    # as in lab/planned.sh
open(f, "w").write(s.replace(a, '} else if (is(act, alen, "wait") || is(act, alen, "later")) {').replace("        note(\"before\", 0);\n        if (wait_(v * 1000000))\n            note_error();\n        note(\"after\", 0);", "        note(\"before\", 0);\n        if (wait_((*act == 'l' ? 3000 : v) * 1000000))\n            note_error();\n        note(\"after\", 0);"))
assert open(f).read().count("*act == 'l' ? 3000") == 1
Q
probe
cd "$D"; rm -rf "$X"
