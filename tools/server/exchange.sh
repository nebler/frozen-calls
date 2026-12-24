#!/usr/bin/env bash
# exchange.sh FOLDER: this machine's part of moving actors' databases between machines. FOLDER holds waiter.elf, other.elf
# (another build of it) and their .map files, and the files the other machine wrote. Builds the server, writes this
# machine's stopped databases to FOLDER/<system>.tar unless they are there, and continues those of every other machine.
set -euo pipefail
F=$(cd "$1" && pwd); cd "$(dirname "$0")/../.."; P=tools/server/patches; ME=$(uname -s); bad=0
OUT=build/bin/server-move tools/server/build.sh $P/first-turn.patch $P/park-registers.patch
[ -e "$F/$ME.tar" ] || python3 tools/server/move.py save "$F/waiter.elf" "$F/$ME.tar"
for t in "$F"/*.tar; do
    [ "$t" != "$F/$ME.tar" ] || continue
    echo "from $(basename "$t" .tar):"
    python3 tools/server/move.py continue "$F/waiter.elf" "$t" || bad=1
    python3 tools/server/move.py refuse "$F/other.elf" "$F/waiter.elf" "$t" || bad=1
done
exit $bad
