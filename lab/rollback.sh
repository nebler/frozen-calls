#!/usr/bin/env bash
# The servers and the program for the scenarios `rule-*` of tests/real/run.py: an older build meets what a newer one has saved.
# usage: FC_BUILD=folder/with/the/kit lab/rollback.sh NEWER OLDER BEFORE
#   build/lab/servers/rollback: newer, next (NEWER, and every place it saves carries a stage that no other build knows), older, before (without the rule: the planted mistake), probe.elf
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/rollback X=$PWD/build/lab/src-rollback; mkdir -p "$S"
: "${FC_BUILD:=$D/build}"; export FC_BUILD
take() { rm -rf "$X"; mkdir -p "$X"; git -C "$D" archive "$1" | tar -x -C "$X"; cp -R "$D/lab/." "$X/lab/"; cd "$X"; mkdir -p build/lab/obj; }
take "$3"; LAB_BIN=$S/before lab/build.sh
take "$2"; LAB_BIN=$S/older lab/build.sh
take "$1"; LAB_BIN=$S/newer lab/build.sh
python3 - <<'Q'
def change(f, *pairs):
    s = open(f).read()
    for a, b in pairs: assert s.count(a) == 1, (f, a, s.count(a)); s = s.replace(a, b)
    open(f, "w").write(s)
change("runner/row.c", ("r->answered | r->effects << 8,", "r->answered | 8 | r->effects << 8,"), ("u answered = get(p + 64),", "u answered = get(p + 64) & ~8ull,"))
change("tests/everypoint/guest.c", ("        else if (h.stage == 2)\n            wait_(200000000);", "        else if (h.stage == 2)\n            wait_(50000000000);"))    # `hand`, whose places are frames, waits as long as the others
Q
LAB_BIN=$S/next lab/build.sh
T=build/lab/obj; F="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
python3 - <<'Q'
f = "tests/everypoint/guest.c"; s = open(f).read(); a = '} else if (is(act, alen, "wait")) {'; assert s.count(a) == 1    # as in lab/planned.sh
open(f, "w").write(s.replace(a, '} else if (is(act, alen, "wait") || is(act, alen, "later")) {').replace("        note(\"before\", 0);\n        if (wait_(v * 1000000))\n            note_error();\n        note(\"after\", 0);", "        note(\"before\", 0);\n        if (wait_((*act == 'l' ? 3000 : v) * 1000000))\n            note_error();\n        note(\"after\", 0);"))
assert open(f).read().count("*act == 'l' ? 3000") == 1
Q
zig cc $F -c runner/kernel.c -o $T/kernel.o; zig cc -target aarch64-freestanding-none -c runner/boot.S -o $T/boot.o; zig cc $F -DBUILD=1 -c tests/everypoint/guest.c -o $T/guest1.o
ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x60000 --gc-sections $T/boot.o $T/kernel.o $T/guest1.o -o $S/probe.elf
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
"$NM" $S/probe.elf | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > $S/probe.elf.map
cd "$D"; rm -rf "$X"
