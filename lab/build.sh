#!/usr/bin/env bash
# Builds build/lab/server: runner/server.c, unchanged, with lab/shim.c between it and Rivet.
# FC_BUILD=folder points at a checkout's build folder that already holds the kit (rivet/) and the images.
set -euo pipefail
cd "$(dirname "$0")/.."
B=${FC_BUILD:-$PWD/build}; KIT=$B/rivet/rivetkit-blood
[ -e "$KIT/rivet/lib/librivetkit_ffi.a" ] || { echo "no kit in $B: run ./setup.sh, or set FC_BUILD"; exit 1; }
mkdir -p build/lab
I=(-O2 -mcpu=native -w -Irunner -Ilab -I"$KIT/rivet/native")
clang "${I[@]}" -include lab/shim.h -c runner/server.c -o build/lab/server.o
clang "${I[@]}" -c lab/shim.c -o build/lab/shim.o
clang -O2 -w build/lab/server.o build/lab/shim.o runner/wall.c "$KIT/rivet/lib/librivetkit_ffi.a" -framework Hypervisor \
    -framework CoreFoundation -framework Security -framework SystemConfiguration -o build/lab/server
codesign -s - --entitlements runner/ent.plist -f build/lab/server 2>/dev/null
echo "built build/lab/server"
