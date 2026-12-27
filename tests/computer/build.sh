#!/usr/bin/env bash
# Builds what tests/computer/measure.py needs, after ./build.sh: build/bin/cost, and the program `waiter` in three more kinds
# in build/computer (runner/README.md, "Smaller computers"): z (GUEST_OPT=z), small (a heap of 32 KiB) and both.
set -euo pipefail
cd "$(dirname "$0")/../.."
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
D=build/computer; mkdir -p $D
image() { # NAME HEAP PROGRAM
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=$2 --gc-sections build/obj/boot.o build/obj/kernel.o "$3" -o "$D/$1.elf"
    "$NM" "$D/$1.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$D/$1.elf.map"
}
# build.sh builds waiter-small from the same package with --opt z
image waiter 0x20000 build/obj/waiter.a
image z 0x20000 build/obj/waiter-small.a
image small 0x8000 build/obj/waiter.a
image both 0x8000 build/obj/waiter-small.a
clang -O3 -mcpu=native -w -Irunner tests/computer/cost.c -framework Hypervisor -o build/bin/cost
codesign -s - --entitlements runner/ent.plist -f build/bin/cost 2>/dev/null
