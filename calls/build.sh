#!/usr/bin/env bash
# build.sh: the server of runner/server.files against the stand-in of tests/calls. Writes $OUT (default build/bin/calls).
# SRC=folder takes runner/ and calls/ from there, for planted faults. STANDIN=file is another stand-in, for example
# tests/everypoint/rivet.c for the older tests. COUNT=1: the server's own code counts the branches that it takes (tests/calls/cost.py).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${OUT:-build/bin/calls}; SRC=${SRC:-.}; STANDIN=${STANDIN:-tests/calls/standin.c}; mkdir -p build/include "$(dirname "$OUT")"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
H=build/include/rivetkit.h
[ -e $H ] || cp build/rivet/rivetkit-blood/rivet/native/rivetkit.h $H 2>/dev/null || { echo "no $H: run ./setup.sh or tools/server/build.sh"; exit 1; }
FILES=$(cat "$SRC/runner/server.files"); C="clang -O2 -w -DALARM_STORED -I$SRC/runner -Ibuild/include"; [ -z "${COUNT:-}" ] && N="" || N="-fsanitize-coverage=edge,trace-pc"
if [ "$(uname -s)" = Darwin ]; then
    [ -z "$N" ] || { $C -DCOUNT -Dserver_time=sim_clock -c "$STANDIN" -o "$T/standin.o"; STANDIN=$T/standin.o; }
    $C $N -Dserver_time=sim_clock "$STANDIN" $(for f in $FILES; do echo "$SRC/$f"; done) -lsqlite3 -framework Hypervisor -o "$OUT.new"
    codesign -s - --entitlements runner/ent.plist -f "$OUT.new" 2>/dev/null; mv "$OUT.new" "$OUT"
else
    P=tests/conformance/pretend-apple; C="$C -std=gnu11 -D_GNU_SOURCE"
    clang -O2 -w -D_GNU_SOURCE -I$P -c $P/pretend.c -o "$T/pretend.o" & # apart: the runner's elf.h must not hide the system's
    $C -DCLOCK_UPTIME_RAW=CLOCK_MONOTONIC -Itools/server/include ${N:+-DCOUNT} -c "$STANDIN" -o "$T/standin.o" &
    n=0
    for f in $FILES; do
        n=$((n + 1))
        case $f in */wall.c) $C -Dserver_time=sim_clock -I$P -Icalls/linux -c "$SRC/$f" -o "$T/$n.o" & ;; *) $C $N -DCLOCK_UPTIME_RAW=CLOCK_MONOTONIC -Dserver_time=sim_clock -c "$SRC/$f" -o "$T/$n.o" & ;; esac
    done
    for j in $(jobs -p); do wait "$j"; done
    L=$(ls /usr/lib/*/libsqlite3.so /usr/lib/*/libsqlite3.so.0 2>/dev/null | head -1 || true); [ -n "$L" ] || { echo "SQLite's library is missing"; exit 1; }
    clang "$T"/*.o "$L" -pthread -o "$OUT.new"; mv "$OUT.new" "$OUT"
fi
echo "built $OUT"
