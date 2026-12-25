#!/usr/bin/env bash
# Builds build/lab/server: the server's files (runner/server.files), unchanged, with lab/shim.c between it and Rivet.
# FC_BUILD=folder points at a checkout's build folder that already holds the kit (rivet/) and the images.
set -euo pipefail
cd "$(dirname "$0")/.."
# LAB_BIN=file is where the server goes, and where the scenarios take it from.
# RIVETKIT_FFI=file uses another build of Rivet's library, for example one with lab/patches/.
B=${FC_BUILD:-$PWD/build}; KIT=$B/rivet/rivetkit-blood
LIB=${RIVETKIT_FFI:-$KIT/rivet/lib/librivetkit_ffi.a}
[ -e "$LIB" ] || { echo "no kit in $B: run ./setup.sh, or set FC_BUILD"; exit 1; }
# LAB_FLAGS=-DALARM_STORED builds in FROZEN_ALARM_STORED; the library needs lab/patches/rivet-alarm-stored.patch then.
OUT=${LAB_BIN:-build/lab/server}; mkdir -p build/lab
I=(-O2 -mcpu=native -w -Irunner -Ilab -I"$KIT/rivet/native")
clang "${I[@]}" -c lab/shim.c -o build/lab/shim.o
clang "${I[@]}" -c lab/clock.c -o build/lab/clock.o
# lab/post.c is for a server with the watcher of calls/watching.c; one without it has no calls/post.h.
# One that brings its own way to other actors (calls/post.c, with libcurl) keeps it.
POST=; [ ! -e calls/post.h ] || grep -q calls/post.c runner/server.files || { POST=build/lab/post.o; clang "${I[@]}" -c lab/post.c -o $POST; }
clang "${I[@]}" ${LAB_FLAGS:-} -include lab/shim.h $(cat runner/server.files) lab/peek.c build/lab/clock.o build/lab/shim.o $POST "$LIB" -framework Hypervisor \
    -framework CoreFoundation -framework Security -framework SystemConfiguration -Wl,-U,_rk_actor_ctx_set_run_wake_at -Wl,-U,_rk_actor_ctx_wait_alarm_stored -Wl,-U,_rk_registry_engine_time -o "$OUT"
codesign -s - --entitlements runner/ent.plist -f "$OUT" 2>/dev/null
echo "built $OUT"
