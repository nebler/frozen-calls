#!/usr/bin/env bash
# build.sh [PATCH]...: the server with the table of calls, against the stand-in of tests/calls. Writes $OUT (default
# build/bin/calls). runner/ stays as it is: the patches in calls/patches and any others go into a copy.
# PLAIN=1 builds today's server, without the table of calls. CALLS=folder takes the table of calls from another folder.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${OUT:-build/bin/calls}; CALLS=${CALLS:-calls}; mkdir -p build/include "$(dirname "$OUT")"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/tests/calls"; cp -R runner "$T/runner"; cp -R tests/everypoint "$T/tests/"; cp tests/calls/standin.c "$T/tests/calls/"; R=$T/runner
patch -s -d "$T" -p1 <tools/server/patches/first-turn.patch
if [ -z "${PLAIN:-}" ]; then
    cp "$CALLS"/*.c "$CALLS"/*.h "$R/"
    for p in "$CALLS"/patches/*.patch; do patch -s -d "$T" -p1 <"$p"; done
fi
for p; do patch -s -d "$T" -p1 <"$p"; done
H=build/include/rivetkit.h
[ -e $H ] || cp build/rivet/rivetkit-blood/rivet/native/rivetkit.h $H 2>/dev/null || { echo "no $H: run ./setup.sh or tools/server/build.sh"; exit 1; }
C="clang -O2 -w -I$R -Ibuild/include"
if [ "$(uname -s)" = Darwin ]; then
    $C -Dclock_gettime_nsec_np=sim_clock -c "$R/server.c" -o "$T/server.o"
    $C "$T/tests/calls/standin.c" "$T/server.o" "$R/walls/sha256.c" $([ -n "${PLAIN:-}" ] || echo "$R/decide.c") "$R/wall.c" -lsqlite3 -framework Hypervisor -o "$OUT"
    codesign -s - --entitlements "$R/ent.plist" -f "$OUT" 2>/dev/null
else
    P=tests/conformance/pretend-apple; C="$C -std=gnu11 -D_GNU_SOURCE"
    clang -O2 -w -D_GNU_SOURCE -I$P -c $P/pretend.c -o "$T/pretend.o" &
    $C -include tools/server/linux.h -Dclock_gettime_nsec_np=sim_clock -c "$R/server.c" -o "$T/server.o" &
    $C -Itools/server/include -c "$T/tests/calls/standin.c" -o "$T/rivet.o" &
    [ -n "${PLAIN:-}" ] && echo >"$T/none.c" || cp "$R/decide.c" "$T/none.c"
    $C -c "$T/none.c" -o "$T/decide.o" & $C -c "$R/walls/sha256.c" -o "$T/sha.o" & $C -I$P -c "$R/wall.c" -o "$T/wall.o" &
    for j in $(jobs -p); do wait "$j"; done
    L=$(ls /usr/lib/*/libsqlite3.so /usr/lib/*/libsqlite3.so.0 2>/dev/null | head -1 || true); [ -n "$L" ] || { echo "SQLite's library is missing"; exit 1; }
    clang "$T"/{pretend,server,rivet,sha,wall,decide}.o "$L" -pthread -o "$OUT.new"; mv "$OUT.new" "$OUT"
fi
echo "built $OUT${PLAIN:+ without the table of calls}"
