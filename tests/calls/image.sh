#!/usr/bin/env bash
# image.sh: builds build/images/calls.elf, the program of tests/calls: the waiter, an actor whose calls fail and one that asks others (tests/calls/actor).
# KIT=folder is Rivet's Blood kit at the commit of setup.sh (default build/rivet/rivetkit-blood). It is copied, not changed.
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}"; ulimit -c 0
KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/calls-kit; mkdir -p "$W" build/images build/obj
[ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: run ./setup.sh, or set KIT"; exit 1; }
rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
patch -s -d "$W" -p1 <patches/inside-kit.patch
mkdir -p "$W/wall"; rsync -a --delete packages/inside packages/waiter tests/calls/actor/careless tests/calls/actor/buyer tests/calls/actor/calls-inside "$W/wall/"
(cd "$W" && blood build calls-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$ROOT/build/obj/calls.a")
tools/server/image.sh build/obj/calls.a build/images/calls.elf
clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w -DBUILD=1 -c tests/everypoint/guest.c -o build/obj/guest1.o # and the test actor of tests/everypoint
HEAP=0x60000 tools/server/image.sh build/obj/guest1.o build/images/probe.elf
OPT=-O1 tools/server/image.sh build/obj/calls.a build/images/calls-other.elf # another build of the same program
echo "built build/images/calls.elf"
