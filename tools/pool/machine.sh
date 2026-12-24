#!/usr/bin/env bash
# machine.sh NAME [HOST:PORT]: builds the server with the journal and offers this machine to pool.py (default 127.0.0.1:7610).
# IMAGE=waiter.elf is the program, the same file on both machines, with its .map beside it.
# RIVET=librivetkit_ffi.a is Rivet's library for this machine (default: the one setup.sh made).
# Rivet's engine and pool.py must both be reachable on this machine's 127.0.0.1, for example through one ssh tunnel.
set -euo pipefail
[ $# -ge 1 ] || { sed -n '2,5s/^# //p' "$0"; exit 1; }
cd "$(dirname "$0")/../.."; ulimit -c 0
export RIVET=${RIVET:-build/rivet/rivetkit-blood/rivet/lib/librivetkit_ffi.a} IMAGE=${IMAGE:-$PWD/build/move/waiter.elf}
P=tools/server/patches
JOURNAL=1 OUT=build/bin/server-journal tools/server/build.sh $P/first-turn.patch $P/park-registers.patch
exec python3 tools/pool/agent.py "$@"
