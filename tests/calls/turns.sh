#!/usr/bin/env bash
# turns.sh: build/bin/calls-turns, the server of calls/build.sh that gives every actor `one_at_a_time`, whatever its program says. Then
#   TURNS=1 SERVER=build/bin/calls-turns tests/calls/run.py MODE...     judges beside everything else that no two calls are open at once.
# Without SERVER, TURNS=1 is the control: the server that lets them overlap must go wrong.
set -euo pipefail
cd "$(dirname "$0")/../.."
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cp -R runner calls "$T"; mkdir "$T/tests"; ln -s "$PWD/tests/everypoint" "$PWD/tests/seal" "$T/tests/" 2>/dev/null || true
grep -q 't->turns = rn(&r) != 0;' "$T/runner/server.c"
sed -i.old 's/t->turns = rn(&r) != 0;/rn(\&r), t->turns = 1;/' "$T/runner/server.c"
SRC=$T OUT=${OUT:-build/bin/calls-turns} calls/build.sh
