#!/usr/bin/env bash
# guests.sh [NAME...]: on Linux, the programs in Blood that build.sh makes on a Mac: counter, waiter and all, with their images. Run it as
#   tools/blood.sh tools/server/guests.sh
# KIT=folder is Rivet's Blood kit at the commit of setup.sh with patches/rivet-kit.patch in it (default build/rivet/rivetkit-blood). It is copied, not changed.
# No Rust library is needed for this: the servers of the tests run against stand-ins.
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
export BLOOD_JOBS="${BLOOD_JOBS:-2}"; ulimit -c 0
KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/inside; mkdir -p "$W" build/images build/obj
[ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: see setup.sh, or set KIT"; exit 1; }
grep -q '"0.0.23"' "$KIT/workspace.blood" || { echo "the kit at $KIT is for another Blood: it needs this checkout's patches/rivet-kit.patch"; exit 1; }
blood --version | grep -q "^blood 0.0.23 " || { echo "run it with tools/blood.sh"; exit 1; }
rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
patch -s -d "$W" -p1 <patches/inside-kit.patch
mkdir -p "$W/wall"; rsync -a --delete --exclude .blood packages/ "$W/wall/"
for n in ${*:-counter waiter all waiter-small}; do
    heap=0x20000 opt=${GUEST_OPT:-}; [ "$n" != all ] || heap=0x40000; [ "$n" != waiter-small ] || heap=0x8000 opt=z # as in build.sh
    for h in ${HEAPS:-}; do [ "${h%%=*}" != "$n" ] || heap=${h#*=}; done
    (cd "$W" && blood build "${n%-small}-inside" --release ${opt:+--opt "$opt"} --emit staticlib --target aarch64-unknown-linux-musl -o "$ROOT/build/obj/$n.a")
    HEAP=$heap tools/server/image.sh "build/obj/$n.a" "build/images/$n.elf"
done
