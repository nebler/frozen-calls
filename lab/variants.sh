#!/usr/bin/env bash
# Three builds of the waiter, for deploys (tests/real/run.py 'deploy-*'): A as it is, B and C with another word in the text that `order`
# answers with, C also with more memory, so that nothing lies where it was. The answer says which build ended a call.
#   lab/variants.sh WAITER.a FOLDER [BRIDGE.c]    all three are linked again from this library (build/obj/waiter.a) and this checkout's kernel.
#       BRIDGE.c: the adapter of a program that offers frames (docs/frames.md); it is not in this repository
set -euo pipefail
cd "$(dirname "$0")/.."
LIB=$1 OUT=$2 BRIDGE=${3:-}; T=build/lab/obj; mkdir -p "$OUT" $T
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
F="-target aarch64-freestanding-none"
zig cc $F -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w -c runner/kernel.c -o $T/kernel.o & zig cc $F -c runner/boot.S -o $T/boot.o; wait
[ ! "$BRIDGE" ] || zig cc $F -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w -Irunner -c "$BRIDGE" -o $T/bridge.o
link() { ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=$1 --gc-sections $T/boot.o $T/kernel.o ${BRIDGE:+$T/bridge.o} "$LIB" -o $T/$2.elf; }
link 0x20000 a; link 0x40000 c
python3 - $T/a.elf $T/c.elf "$OUT" <<'P'
import sys
a, c, out = sys.argv[1:]; word = b" was number "
for src, name, new in ((a, "a", word), (a, "b", b" wasB number"), (c, "c", b" wasC number")):
    b = open(src, "rb").read(); assert b.count(word) == 1 and len(new) == len(word), (name, b.count(word))
    open(f"{out}/{name}.elf", "wb").write(b.replace(word, new))
P
for i in a b c; do "$NM" "$OUT/$i.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$OUT/$i.elf.map"; done
