#!/usr/bin/env bash
# The servers and the program for the scenarios `timed-*` and `pushed-*` of tests/real/run.py, from other commits than this checkout.
# usage: [settings of lab/from.sh] lab/planned.sh COMMIT BEFORE
#   build/lab/servers/timed: server (COMMIT), old (BEFORE, the build that a rollback goes to), standin (COMMIT with the table of planned
#   calls of tests/everypoint, which starts nothing), planted-* (see below), probe.elf
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/timed X=$PWD/build/lab/src-timed; . lab/from.sh
take "$2"; make_ old
take "$1"; make_ server
plant() {    # name, file, text, other text
    python3 - "$2" "$3" "$4" <<'Q'
import sys
f, a, b = sys.argv[1:]; s = open(f).read(); assert s.count(a) == 1, (f, a, s.count(a))
open(f + ".good", "w").write(s); open(f, "w").write(s.replace(a, b))
Q
    make_ $1; mv "$2.good" "$2"
}
plant planted-blind calls/calls.c 't->first = rows && r->sql->cells[1].kind == RK_SQL_INTEGER ? r->sql->cells[1].integer : 0' 't->first = 0'  # a start does not look for calls that are due
cp calls/calls.c calls.good    # a call starts 0.2 s before its time: the table's clock is ahead when it looks, and its timer
python3 - <<'Q'
f = "calls/calls.c"; s = open(f).read(); i = s.index("static void planned_look("); j = s.index("static void planned_came(")
b = s[i:j].replace("now = wallclock();", "now = wallclock() + 200000000;").replace("wake = t->first,", "wake = t->first - 200000000,")
assert b.count("200000000") == 2; open(f, "w").write(s[:i] + b + s[j:])
Q
make_ planted-early; mv calls.good calls/calls.c
cp runner/server.files plain.files; echo "$(cat plain.files) tests/everypoint/planned.c" > runner/server.files
export LAB_FLAGS='-DPLANNED="../tests/everypoint/planned.h"'; make_ standin; unset LAB_FLAGS; mv plain.files runner/server.files
python3 - <<'Q'
f = "tests/everypoint/guest.c"; s = open(f).read(); a = '} else if (is(act, alen, "wait")) {'; assert s.count(a) == 1    # what a planned call does: write, wait, write
open(f, "w").write(s.replace(a, '} else if (is(act, alen, "wait") || is(act, alen, "later")) {').replace("        note(\"before\", 0);\n        if (wait_(v * 1000000))\n            note_error();\n        note(\"after\", 0);", "        note(\"before\", 0);\n        if (wait_((*act == 'l' ? 3000 : v) * 1000000))\n            note_error();\n        note(\"after\", 0);"))
assert open(f).read().count("*act == 'l' ? 3000") == 1    # a planned call waits 3 s
Q
probe
cd "$D"; rm -rf "$X"
