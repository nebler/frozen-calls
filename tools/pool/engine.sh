#!/usr/bin/env bash
# engine.sh FOLDER [PORT]: Rivet's engine 3.1.4 with the settings of start-engine.sh, on PORT to PORT+2 (default 7640), only on
# 127.0.0.1. Program, data and log stay in FOLDER. Downloads the program once, from where Rivet's kit takes it, and checks it
# against Rivet's list. Stops when it gets a signal. LOST and STOP: after how many ms a silent server is lost, and how long an
# actor may take to stop (default 7000 each; Rivet's own defaults are 40000 and 30000).
set -euo pipefail
[ $# -ge 1 ] || { sed -n '2,5s/^# //p' "$0"; exit 1; }
mkdir -p "$1"; F=$(cd "$1" && pwd); PORT=${2:-7640}; cd "$(dirname "$0")/../.."
case "$(uname -s)-$(uname -m)" in
    Linux-aarch64) N=rivet-engine-aarch64-unknown-linux-musl ;;
    Darwin-arm64) N=rivet-engine-aarch64-apple-darwin ;;
    *) echo "no engine for this machine here"; exit 1 ;;
esac
U=https://releases.rivet.dev/rivet/3.1.4/engine
if [ ! -x "$F/$N" ]; then
    curl -sSf --max-time 300 -o "$F/$N.new" "$U/$N"
    curl -sSf --max-time 30 "$U/SHA256SUMS" | awk -v n="$N" '$2 == n { print $1 "  " n ".new" }' >"$F/sum"
    [ -s "$F/sum" ] && (cd "$F" && shasum -a 256 -c sum) || { echo "the engine is not the published file"; exit 1; }
    chmod +x "$F/$N.new"; mv "$F/$N.new" "$F/$N"
fi
for p in "$PORT" $((PORT + 1)) $((PORT + 2)); do
    ! (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null || { echo "port $p is in use"; exit 1; }
done
sed -e "s|^cd .*||; s/LOST_THRESHOLD=\"7000\"/LOST_THRESHOLD=\"${LOST:-7000}\"/; s|^D=.*|D='$F/data'|; s/6420/$PORT/g; s/6421/$((PORT + 1))/g; s/6430/$((PORT + 2))/g; s|build/engine/engine.log|$F/data/engine.log|" start-engine.sh >"$F/start.sh"
export RIVET_ENGINE="$F/$N" RIVET__PEGBOARD__ACTOR_STOP_THRESHOLD="${STOP:-7000}"
exec bash "$F/start.sh"
