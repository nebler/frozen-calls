#!/usr/bin/env bash
# looper.sh: builds build/images/looper.elf, an actor in Blood that works in a long loop (actor/looper), for memory.py.
# KIT=folder is Rivet's Blood kit at the commit of setup.sh (default build/rivet/rivetkit-blood). It is copied, not changed.
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}"; ulimit -c 0
KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/looper-kit; mkdir -p "$W/wall" build/images build/obj
[ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: run ./setup.sh, or set KIT"; exit 1; }
rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
patch -s -d "$W" -p1 <patches/inside-kit.patch
rsync -a --delete packages/inside tests/everypoint/actor/looper tests/everypoint/actor/looper-inside "$W/wall/"
(cd "$W" && blood build looper-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$ROOT/build/obj/looper.a")
tools/server/image.sh build/obj/looper.a build/images/looper.elf
# The same with a count in it (count.c), and the program that plays the server for one call
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; O="$T/kernel.o $T/boot.o"
clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w -Irunner -c tests/everypoint/count.c -o "$T/kernel.o"
clang --target=aarch64-none-elf -c runner/boot.S -o "$T/boot.o"
ld.lld -z norelro -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 --gc-sections $O build/obj/looper.a -o build/images/looper-count.elf
nm build/images/looper-count.elf | awk '$3 == "__rw" { b = $1 } $3 == "__ram_end" { c = $1 } END { print "40200000", b, c }' >build/images/looper-count.elf.map
nm build/images/looper-count.elf | awk '$3 == "counted" { print $1 }' >build/images/looper-count.at
clang -O2 -w -Irunner tests/everypoint/looptest.c -framework Hypervisor -o build/bin/looptest
codesign -s - --entitlements runner/ent.plist -f build/bin/looptest 2>/dev/null
echo "built build/images/looper.elf, looper-count.elf and build/bin/looptest"
