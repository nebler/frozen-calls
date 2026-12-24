#!/usr/bin/env bash
# build.sh [PATCH]...: the server under test (runner/server.c and wall.c) with the stand-in for Rivet of tests/everypoint.
# Patches go into a copy; without any, the files are built as they are. On a Mac this runs in Apple's hypervisor, on Linux
# for ARM64 in the locked-down process, through the pretend hypervisor of tests/conformance. Needs clang and SQLite's
# library. Writes $OUT (default build/bin/everypoint).
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT=${OUT:-build/bin/everypoint}; mkdir -p build/include "$(dirname "$OUT")"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cp -R runner "$T/runner"; R=$T/runner
for p; do patch -s -d "$T" -p1 <"$p"; done
# One public file of Rivet's kit, at the commit setup.sh uses. A kit that is there already is used instead.
H=build/include/rivetkit.h; K=build/rivet/rivetkit-blood/rivet/native/rivetkit.h
[ ! -e "$K" ] || cp "$K" $H
[ -e $H ] || curl -sSfL --max-time 60 -o $H "https://raw.githubusercontent.com/rivet-dev/rivet/$(sed -n 's/^COMMIT=//p' setup.sh)/rivetkit-blood/rivet/native/rivetkit.h"
echo "5b916432c0ef1a3c2ab708a8d3d4ee707302b6e00366519e7718b9ac9103a48f  $H" | shasum -a 256 -c - >/dev/null || { echo "rivetkit.h is not the expected file"; exit 1; }
C="clang -O2 -w -I$R -Ibuild/include"
if [ "$(uname -s)" = Darwin ]; then
    $C -Dclock_gettime_nsec_np=sim_clock -c "$R/server.c" -o "$T/server.o"
    $C tests/everypoint/rivet.c "$T/server.o" "$R/wall.c" -lsqlite3 -framework Hypervisor -o "$OUT"
    codesign -s - --entitlements "$R/ent.plist" -f "$OUT" 2>/dev/null
else
    P=tests/conformance/pretend-apple; C="$C -std=gnu11 -D_GNU_SOURCE"
    clang -O2 -w -D_GNU_SOURCE -I$P -c $P/pretend.c -o "$T/pretend.o" # apart: the runner's elf.h must not hide the system's
    $C -include tools/server/linux.h -Dclock_gettime_nsec_np=sim_clock -c "$R/server.c" -o "$T/server.o"
    $C -Itools/server/include -c tests/everypoint/rivet.c -o "$T/rivet.o"
    $C -I$P -c "$R/wall.c" -o "$T/wall.o"
    L=$(ls /usr/lib/*/libsqlite3.so /usr/lib/*/libsqlite3.so.0 2>/dev/null | head -1 || true); [ -n "$L" ] || { echo "SQLite's library is missing"; exit 1; }
    clang "$T"/{pretend,server,rivet,wall}.o "$L" -pthread -o "$OUT"
fi
echo "built $OUT${*:+ with $*}"
