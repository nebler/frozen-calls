#!/usr/bin/env bash
# The servers and the program for the scenarios `timed-*` and `pushed-*` of tests/real/run.py, from other commits than this checkout.
# usage: FC_BUILD=folder/with/the/kit lab/planned.sh COMMIT BEFORE
#   build/lab/servers/timed: server (COMMIT), old (BEFORE, the build that a rollback goes to), standin (COMMIT with the table of planned
#   calls of tests/everypoint, which starts nothing), planted-* (see below), probe.elf
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/timed X=$PWD/build/lab/src-timed; mkdir -p "$S"
: "${FC_BUILD:=$D/build}"; export FC_BUILD
export_() { rm -rf "$X"; mkdir -p "$X"; git -C "$D" archive "$1" | tar -x -C "$X"; cp -R "$D/lab/." "$X/lab/"; cd "$X"; mkdir -p build/lab/obj; }
export_ "$2"; LAB_BIN=$S/old lab/build.sh
export_ "$1"; LAB_BIN=$S/server lab/build.sh
plant() {    # name, file, text, other text
    python3 - "$2" "$3" "$4" <<'Q'
import sys
f, a, b = sys.argv[1:]; s = open(f).read(); assert s.count(a) == 1, (f, a, s.count(a))
open(f + ".good", "w").write(s); open(f, "w").write(s.replace(a, b))
Q
    LAB_BIN=$S/$1 lab/build.sh; mv "$2.good" "$2"
}
plant planted-blind calls/calls.c 't->first = rows && r->sql->cells[1].kind == RK_SQL_INTEGER ? r->sql->cells[1].integer : 0' 't->first = 0'  # a start does not look for calls that are due
cp calls/calls.c calls.good    # a call starts 0.2 s before its time: the table's clock is ahead when it looks, and its timer
python3 - <<'Q'
f = "calls/calls.c"; s = open(f).read(); i = s.index("static void planned_look("); j = s.index("static void planned_came(")
b = s[i:j].replace("now = wallclock();", "now = wallclock() + 200000000;").replace("wake = t->first,", "wake = t->first - 200000000,")
assert b.count("200000000") == 2; open(f, "w").write(s[:i] + b + s[j:])
Q
LAB_BIN=$S/planted-early lab/build.sh; mv calls.good calls/calls.c
cp runner/server.files plain.files; echo "$(cat plain.files) tests/everypoint/planned.c" > runner/server.files
LAB_FLAGS='-DPLANNED="../tests/everypoint/planned.h"' LAB_BIN=$S/standin lab/build.sh; mv plain.files runner/server.files
python3 - <<'Q'
f = "tests/everypoint/guest.c"; s = open(f).read(); a = '} else if (is(act, alen, "wait")) {'; assert s.count(a) == 1    # what a planned call does: write, wait, write
open(f, "w").write(s.replace(a, '} else if (is(act, alen, "wait") || is(act, alen, "later")) {').replace("        note(\"before\", 0);\n        if (wait_(v * 1000000))\n            note_error();\n        note(\"after\", 0);", "        note(\"before\", 0);\n        if (wait_((*act == 'l' ? 3000 : v) * 1000000))\n            note_error();\n        note(\"after\", 0);"))
assert open(f).read().count("*act == 'l' ? 3000") == 1    # a planned call waits 3 s
Q
T=build/lab/obj; F="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
zig cc $F -c runner/kernel.c -o $T/kernel.o; zig cc -target aarch64-freestanding-none -c runner/boot.S -o $T/boot.o; zig cc $F -DBUILD=1 -c tests/everypoint/guest.c -o $T/guest1.o
ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x60000 --gc-sections $T/boot.o $T/kernel.o $T/guest1.o -o $S/probe.elf
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
"$NM" $S/probe.elf | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > $S/probe.elf.map
cd "$D"; rm -rf "$X"
