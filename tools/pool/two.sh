#!/usr/bin/env bash
# two.sh FOLDER [ROUNDS]: this machine's side of the test with two machines, in one command that can be left waiting. It waits for
# the other machine (there: VIA=this-machine IMAGE=waiter.elf tools/pool/machine.sh NAME), and only then starts Rivet's engine, this
# machine's agent and the driver. First with an engine that gives up a silent server after 7 s, then after 40 s, Rivet's default.
# ROUNDS (default 20) of all scenarios in both directions each, a few rounds at a time. The other machine keeps running.
# IMAGE=waiter.elf   the program, the same file on both machines       NAME=linux   this machine's name in the results
# HEAVY="command"    is put before the parts that need the machine, for example a queue
# PART=5             rounds at a time      DEADLINES="7 40"      SCENARIOS="wait leave"   only these
# LOCAL=1            a rehearsal: the second machine is this one too
# Everything stays in FOLDER. It stops what it started and nothing else.
set -euo pipefail
[ $# -ge 1 ] || { sed -n '2,10s/^# //p' "$0"; exit 1; }
O=$(mkdir -p "$1" && cd "$1" && pwd); ROUNDS=${2:-20}; cd "$(dirname "$0")/../.."; ulimit -c 0
export IMAGE=${IMAGE:-$PWD/build/move/waiter.elf} ENGINE=${ENGINE:-$O/engine}; NAMES=${NAME:-linux}; [ -z "${LOCAL:-}" ] || NAMES="$NAMES ${NAMES}b"
count() { if [ -f "$O/deadline-$T/rounds" ]; then wc -l <"$O/deadline-$T/rounds"; else echo 0; fi; }

[ -x build/bin/server-journal ] && [ -f "$IMAGE" ] || { echo "needs build/bin/server-journal and IMAGE (README.md)"; exit 1; }
bad=0
for T in ${DEADLINES:-7 40}; do
    left=$ROUNDS; tries=0
    while [ "$left" -gt 0 ] && [ $tries -lt $((ROUNDS + 5)) ]; do
        n=$((left < ${PART:-5} ? left : ${PART:-5})); tries=$((tries + 1))
        [ -n "${LOCAL:-}" ] || { echo "$(date +%T) waiting for the other machine"; python3 tools/pool/pool.py --wait -m 1; }
        echo "$(date +%T) deadline $T s, $left rounds to go"
        before=$(count)
        # shellcheck disable=SC2086
        ${HEAVY:-} "$PWD/tools/pool/with-engine.sh" "$O" "$T" "$NAMES" python3 "$PWD/tools/pool/pool.py" -o "$O/deadline-$T" -n "$n" --deadline "$T" ${SCENARIOS:-} || true
        left=$((left - $(count) + before))
    done
    [ "$left" -le 0 ] || bad=1
done
for T in ${DEADLINES:-7 40}; do echo; echo "The engine gives up a silent server after $T s:"; python3 tools/pool/pool.py --sum "$O/deadline-$T/results.jsonl" || bad=1; done
exit $bad
