#!/usr/bin/env bash
# looper.sh: builds build/images/looper*.elf, an actor in Blood that works in a long loop (actor/looper), for memory.py. On a Mac.
# looper.sh link: only links them again, after a change of runner/kernel.c. Needs no Blood; tests/everypoint/build.sh does it.
# KIT=folder is Rivet's Blood kit at the commit of setup.sh (default build/rivet/rivetkit-blood). It is copied, not changed.
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
if [ "${1:-}" != link ]; then
    export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}"; ulimit -c 0
    KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/looper-kit; mkdir -p "$W/wall" build/images build/obj
    [ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: run ./setup.sh, or set KIT"; exit 1; }
    rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
    patch -s -d "$W" -p1 <patches/inside-kit.patch
    rsync -a --delete packages/inside tests/everypoint/actor/looper tests/everypoint/actor/looper-inside "$W/wall/"
    (cd "$W" && blood build looper-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$ROOT/build/obj/looper.a")
fi
# As it is, and with GIVE_BACK=1; each also with a count of who asks for memory (count.c)
GIVE_BACK=0 tools/server/image.sh build/obj/looper.a build/images/looper.elf
GIVE_BACK=1 tools/server/image.sh build/obj/looper.a build/images/looper-back.elf
# The usual programs in both ways, for memory.py cost
for a in 0 1; do [ ! -e build/obj/waiter.a ] || GIVE_BACK=$a tools/server/image.sh build/obj/waiter.a build/images/waiter-give$a.elf; done
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
clang --target=aarch64-none-elf -c runner/boot.S -o "$T/boot.o"
for n in looper looper-back; do
    O=build/images/$n-count.elf; GIVE=; [ $n = looper ] || GIVE=-DGIVE_BACK
    clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w $GIVE -Irunner -c tests/everypoint/count.c -o "$T/kernel.o"
    ld.lld -z norelro -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 --gc-sections "$T/boot.o" "$T/kernel.o" build/obj/looper.a -o $O
    nm $O | awk '$3 == "__rw" { b = $1 } $3 == "__ram_end" { c = $1 } END { print "40200000", b, c }' >$O.map
    nm $O | awk '$3 == "counted" { print $1 }' >build/images/$n-count.at
done
# The program that plays the server for one call
clang -O2 -w -Irunner tests/everypoint/looptest.c -framework Hypervisor -o build/bin/looptest
codesign -s - --entitlements runner/ent.plist -f build/bin/looptest 2>/dev/null
echo "built build/images/looper*.elf and build/bin/looptest"
