#!/usr/bin/env bash
# Builds build/bin/rehearse: the real server with standin.c in the place of Rivet, the network and the clock. Seconds: no Blood,
# no Rust. Only for a Mac so far. KIT names the folder that holds rivetkit.h, if it is not where setup.sh puts it.
# STANDIN, OUT: tests build one with a planted mistake. KEEP=folder keeps the server's part there for the next time.
set -euo pipefail
cd "$(dirname "$0")/../.."
[ "$(uname)" = Darwin ] || { echo "the rehearsal runs only on a Mac so far"; exit 1; }
KIT=${KIT:-build/rivet/rivetkit-blood/rivet/native}
[ -e "$KIT/rivetkit.h" ] || KIT=build/include
[ -e "$KIT/rivetkit.h" ] || { echo "no rivetkit.h: run setup.sh first"; exit 1; }
STANDIN=${STANDIN:-tools/rehearse/standin.c}
OUT=${OUT:-build/bin/rehearse}
mkdir -p "$(dirname "$OUT")"
T=$(mktemp -d)
trap 'rm -rf "${T:?}"' EXIT
O=${KEEP:-$T/server}
FLAGS="-w -O2 -Irunner -Itools/rehearse -I$KIT"
# owner.c asks Rivet, processes.c starts processes, post.c speaks HTTP: these three are not in it.
if [ ! -e "$O/done" ]; then
    mkdir -p "$O"
    for f in $(tr ' ' '\n' < runner/server.files | grep -v -x -e runner/owner.c -e runner/processes.c -e calls/post.c); do
        more=-Dserver_time=sim_clock
        [ "$f" = runner/wall.c ] && more=                                   # its turns are real time
        [ "$f" = runner/dispatch.c ] && more="$more -Dwall_step=seen_step" # it runs the calls
        clang $FLAGS $more -c "$f" -o "$O/$(echo "$f" | tr / _).o"
    done
    touch "$O/done"
fi
clang $FLAGS -c "$STANDIN" -o "$T/standin.o"
clang "$T/standin.o" "$O"/*.o -lsqlite3 -framework Hypervisor -o "$T/out"
codesign -s - --entitlements runner/ent.plist -f "$T/out" 2>/dev/null
mv "$T/out" "$OUT"
