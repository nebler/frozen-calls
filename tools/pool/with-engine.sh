#!/usr/bin/env bash
# with-engine.sh FOLDER SECONDS "NAME..." COMMAND...: runs COMMAND beside Rivet's engine (engine.sh, port 7640), which gives up a
# silent server after SECONDS, and beside one agent.py for each NAME on this machine. Then stops what it started, nothing else.
# Logs go to FOLDER. ENGINE=folder keeps the engine's program and data elsewhere.
# ENGINE_PORT=7640 (and the two after it) and POOL_PORT=7610: for a second one beside it; COMMAND needs the same as -e and -p. SERVER and IMAGE as for agent.py.
set -euo pipefail
[ $# -ge 4 ] || { sed -n '2,5s/^# //p' "$0"; exit 1; }
O=$(mkdir -p "$1" && cd "$1" && pwd); T=$2; NAMES=$3; shift 3; cd "$(dirname "$0")/../.."; ulimit -c 0
PORT=${ENGINE_PORT:-7640}; P=""; trap 'trap - EXIT; for p in $P; do kill "$p" 2>/dev/null || true; done; wait' EXIT; trap 'exit 1' INT TERM
LOST=$((T * 1000)) STOP=$((T < 40 ? 7000 : 30000)) tools/pool/engine.sh "${ENGINE:-$O/engine}" "$PORT" >>"$O/engine.log" 2>&1 & E=$!; P=$E
up=""; for _ in $(seq 120); do curl -sf -m 2 -o /dev/null "http://127.0.0.1:$PORT/health" && up=1 && break; kill -0 $E 2>/dev/null || break; sleep 1; done
[ -n "$up" ] && kill -0 $E || { echo "the engine did not start"; tail -3 "$O/engine.log"; exit 1; }
for n in $NAMES; do python3 tools/pool/agent.py "$n" "127.0.0.1:${POOL_PORT:-7610}" >>"$O/$n.log" 2>&1 & P="$! $P"; done
"$@" & C=$!; P="$C $P"; wait $C
