#!/usr/bin/env bash
# machine.sh NAME [HOST:PORT]: builds the server with the journal and offers this machine to pool.py (default 127.0.0.1:7610).
# IMAGE=waiter.elf is the program, the same file on both machines, with its .map beside it.
# RIVET=librivetkit_ffi.a is Rivet's library for this machine (default: the one setup.sh made).
# VIA=ssh-name: the engine and pool.py run on that machine. This keeps a tunnel to its ports 7640 and 7610 open.
# Start it at any time and leave it running: it waits for the driver, and after a test for the next one. Ctrl+C ends it.
set -euo pipefail
[ $# -ge 1 ] || { sed -n '2,6s/^# //p' "$0"; exit 1; }
cd "$(dirname "$0")/../.."; ulimit -c 0
export RIVET=${RIVET:-build/rivet/rivetkit-blood/rivet/lib/librivetkit_ffi.a} IMAGE=${IMAGE:-$PWD/build/move/waiter.elf}
P=tools/server/patches
JOURNAL=1 OUT=build/bin/server-journal tools/server/build.sh $P/first-turn.patch $P/park-registers.patch
[ -n "${VIA:-}" ] || exec python3 tools/pool/agent.py "$@"
T="" A=""; trap 'trap - EXIT; kill $A 2>/dev/null; pkill -P "$T" 2>/dev/null; kill $T 2>/dev/null || true' EXIT; trap 'exit 1' INT TERM
(while true; do
    ssh -N -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -L 7640:127.0.0.1:7640 -L 7610:127.0.0.1:7610 "$VIA" || true
    sleep 5
done) & T=$!
python3 tools/pool/agent.py "$@" & A=$!
wait $A
