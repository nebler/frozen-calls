#!/usr/bin/env bash
# build.sh [PATCH]...: the server under test (runner/server.c and wall.c) with the stand-in for Rivet of tests/everypoint.
# Patches go into a copy; without any, the files are built as they are. On a Mac this runs in Apple's hypervisor, on Linux
# for ARM64 in the locked-down process, through the pretend hypervisor of tests/conformance. Needs clang and SQLite's
# library. Writes $OUT (default build/bin/everypoint).
# RIVET=librivetkit_ffi.a: with Rivet's real library in place of the stand-in. Default $OUT is then build/bin/server.
# JOURNAL=1: with tools/pool/journal.c between the server and Rivet, which writes the history of a test.
set -euo pipefail
cd "$(dirname "$0")/../.."
RIVET=${RIVET:-}; [ -n "$RIVET" ] && OUT=${OUT:-build/bin/server} || OUT=${OUT:-build/bin/everypoint}; mkdir -p build/include "$(dirname "$OUT")"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cp -R runner "$T/runner"; R=$T/runner
for p; do patch -s -d "$T" -p1 <"$p"; done
# One public file of Rivet's kit, at the commit setup.sh uses. A kit that is there already is used instead.
H=build/include/rivetkit.h; K=build/rivet/rivetkit-blood/rivet/native/rivetkit.h
[ ! -e "$K" ] || cp "$K" $H
[ -e $H ] || curl -sSfL --max-time 60 -o $H "https://raw.githubusercontent.com/rivet-dev/rivet/$(sed -n 's/^COMMIT=//p' setup.sh)/rivetkit-blood/rivet/native/rivetkit.h"
echo "5b916432c0ef1a3c2ab708a8d3d4ee707302b6e00366519e7718b9ac9103a48f  $H" | shasum -a 256 -c - >/dev/null || { echo "rivetkit.h is not the expected file"; exit 1; }
C="clang -O2 -w -I$R -Ibuild/include"
J=""; [ -z "${JOURNAL:-}" ] || J="-include tools/pool/journal.h"
[ -n "$RIVET" ] && CLOCK="" || CLOCK=-Dclock_gettime_nsec_np=sim_clock
if [ "$(uname -s)" = Darwin ]; then
    $C $J $CLOCK -c "$R/server.c" -o "$T/server.o"
    $C -c "$R/wall.c" -o "$T/wall.o"
    WALL="-framework Hypervisor"; SQL=-lsqlite3; NEEDS="-framework CoreFoundation -framework Security -framework SystemConfiguration"
else
    P=tests/conformance/pretend-apple; C="$C -std=gnu11 -D_GNU_SOURCE"
    clang -O2 -w -D_GNU_SOURCE -I$P -c $P/pretend.c -o "$T/pretend.o" # apart: the runner's elf.h must not hide the system's
    $C $J -include tools/server/linux.h $CLOCK ${RIVET:+-DREAL_CLOCK} -c "$R/server.c" -o "$T/server.o"
    $C -I$P -c "$R/wall.c" -o "$T/wall.o"
    WALL="$T/pretend.o -pthread"; NEEDS="-lm -ldl"
    SQL=$(ls /usr/lib/*/libsqlite3.so /usr/lib/*/libsqlite3.so.0 2>/dev/null | head -1 || true)
fi
[ -z "$J" ] || { $C -c tools/pool/journal.c -o "$T/journal.o"; J=$T/journal.o; }
if [ -n "$RIVET" ]; then
    clang "$T/server.o" "$T/wall.o" $J "$RIVET" $WALL $NEEDS -o "$OUT.new"
else
    [ -n "$SQL" ] || { echo "SQLite's library is missing"; exit 1; }
    [ "$(uname -s)" = Darwin ] && I="" || I=-Itools/server/include # the system's own header is better where there is one
    $C $I -c tests/everypoint/rivet.c -o "$T/rivet.o"
    clang "$T/server.o" "$T/wall.o" "$T/rivet.o" $J $WALL "$SQL" -o "$OUT.new"
fi
[ "$(uname -s)" != Darwin ] || codesign -s - --entitlements "$R/ent.plist" -f "$OUT.new" 2>/dev/null
mv "$OUT.new" "$OUT" # in one step: a test may be starting the old one
echo "built $OUT${*:+ with $*}"
