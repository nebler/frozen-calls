#!/usr/bin/env bash
# build.sh [PATCH]...: the server (runner/server.files) with the stand-in for Rivet of tests/everypoint. Patches go into a
# copy; without any, the files are built as they are. On a Mac this runs in Apple's hypervisor, on Linux for ARM64 in the
# locked-down process, through the pretend hypervisor of tests/conformance. Needs clang and SQLite's library.
# Writes $OUT (default build/bin/everypoint).
# RIVET=librivetkit_ffi.a: with Rivet's real library in place of the stand-in. Default $OUT is then build/bin/server.
# JOURNAL=1: with tools/pool/journal.c between the server and Rivet, which writes the history of a test.
# LAB=1, on Linux, with RIVET: with lab/shim.c between the server and Rivet, for tests/real/run.py (LAB_BIN names the result,
#   RIVET_ENGINE the engine). Default $OUT is then build/lab/server. RIVET_H=rivetkit.h: the header that belongs to that library.
#   SHIM=file: a changed copy of lab/shim.c, as a demo makes it.
# CC="gcc -fsanitize=address" builds with another compiler and its checks.
set -euo pipefail
cd "$(dirname "$0")/../.."
RIVET=${RIVET:-}; [ -z "${LAB:-}" ] || OUT=${OUT:-build/lab/server}; [ -n "$RIVET" ] && OUT=${OUT:-build/bin/server} || OUT=${OUT:-build/bin/everypoint}; mkdir -p "$(dirname "$OUT")"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
for d in runner calls; do [ ! -d "$d" ] || cp -R "$d" "$T/"; done; R=$T/runner
for p; do patch -s -d "$T" -p1 <"$p"; done
tools/server/header.sh
C="${CC:-clang} -O2 -w -Ibuild/include"; J=""; JO=""
[ -z "${JOURNAL:-}" ] || J="-include tools/pool/journal.h"
if [ -z "$RIVET" ] || { [ -n "${RIVET_H:-}" ] && grep -q rk_actor_ctx_wait_alarm_stored "$RIVET_H"; }; then C="$C -DALARM_STORED"; fi # for FROZEN_ALARM_STORED
[ ! -d calls ] || C="$C -DNUMBERS" # calls with numbers of their callers
[ -n "$RIVET" ] && CLOCK="" || CLOCK=-Dserver_time=sim_clock
if [ "$(uname -s)" = Darwin ]; then
    WALL="-framework Hypervisor"; SQL=-lsqlite3; NEEDS="-framework CoreFoundation -framework Security -framework SystemConfiguration"
else
    P=$T/tests/conformance/pretend-apple; mkdir -p "$T/tests/conformance"; cp -R tests/conformance/pretend-apple "$P" # it includes the copy of the wall
    C="$C -std=gnu11 -D_GNU_SOURCE"
    $C -I$P -c $P/pretend.c -o "$T/pretend.o" # apart: the runner's elf.h must not hide the system's
    C="$C -I$P -include Hypervisor/Hypervisor.h" # also the names of macOS that the clocks use
    WALL="$T/pretend.o -pthread"; NEEDS="-lm -ldl"
    SQL=$(ls /usr/lib/*/libsqlite3.so /usr/lib/*/libsqlite3.so.0 2>/dev/null | head -1 || true)
fi
C="$C -I$R"; [ -z "${RIVET_H:-}" ] || C="$C -I$(dirname "$RIVET_H")"
FILES=$(for f in $(cat "$R/server.files"); do echo "$T/$f"; done)
[ -z "$J" ] || { $C -c tools/pool/journal.c -o "$T/journal.o"; $C -c tools/pool/outcome.c -o "$T/outcome.o"; JO="$T/journal.o $T/outcome.o"; }
if [ -n "${LAB:-}" ]; then
    [ -n "$RIVET" ] && [ "$(uname -s)" = Linux ] || { echo "LAB=1 needs RIVET, and Linux (on a Mac: lab/build.sh)"; exit 1; }
    $C -I. -Ilab -c "${SHIM:-lab/shim.c}" -o "$T/shim.o"; $C -c tools/server/lab-clock.c -o "$T/lab-clock.o"
    J="-Ilab -include lab/shim.h"; JO="lab/peek.c $T/shim.o $T/lab-clock.o"
fi
if [ -n "$RIVET" ]; then
    $C $J $CLOCK $FILES $JO "$RIVET" $WALL $NEEDS -o "$OUT.new"
else
    [ -n "$SQL" ] || { echo "SQLite's library is missing"; exit 1; }
    [ "$(uname -s)" = Darwin ] && I="" || I=-Itools/server/include # the system's own header is better where there is one
    $C $I -c tests/everypoint/rivet.c -o "$T/rivet.o"
    mkdir -p "$T/tests/everypoint"; cp tests/everypoint/planned.[ch] "$T/tests/everypoint/"
    $C '-DPLANNED="../tests/everypoint/planned.h"' $J $CLOCK $FILES "$T/tests/everypoint/planned.c" "$T/rivet.o" $JO $WALL "$SQL" -o "$OUT.new"
fi
[ "$(uname -s)" != Darwin ] || codesign -s - --entitlements "$R/ent.plist" -f "$OUT.new" 2>/dev/null
mv "$OUT.new" "$OUT" # in one step: a test may be starting the old one
echo "built $OUT${*:+ with $*}"
