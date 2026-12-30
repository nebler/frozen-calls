#!/usr/bin/env bash
# older.sh [COMMIT]: build/bin/everypoint-older, the server of an older commit against the stand-in of this one, for the tests of admin.py.
# The default is the last commit before FROZEN_ADMIN. Run tests/everypoint/build.sh or build.sh first.
set -euo pipefail
cd "$(dirname "$0")/../.."
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
git archive "${1:-0a4137a}" runner calls tests/everypoint | tar x -C "$T"
cp tests/everypoint/rivet.c "$T/tests/everypoint/" # the old commit's cannot write down what is sent
KIT=${KIT:-build/rivet/rivetkit-blood/rivet/native}; [ -e "$KIT/rivetkit.h" ] || KIT=build/include
clang -w -O2 -DALARM_STORED -DPLANNED="\"$T/tests/everypoint/planned.h\"" -Dserver_time=sim_clock -I"$T/runner" -I"$KIT" "$T/tests/everypoint/rivet.c" "$T/tests/everypoint/planned.c" \
    $(for f in $(cat "$T/runner/server.files"); do echo "$T/$f"; done) -lsqlite3 -framework Hypervisor -o build/bin/everypoint-older
codesign -s - --entitlements runner/ent.plist -f build/bin/everypoint-older 2>/dev/null
echo "built build/bin/everypoint-older"
