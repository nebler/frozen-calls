#!/bin/bash
# Checks every model in every order of events, and every planted mistake. One command:
#   BLOOD_VERIFY=<folder of Blood's pkg/verify, version 0.0.23> model/run.sh [part...]
# With --list it only names the parts. A part is MODEL, or MODEL:TEXT for the tests whose name contains TEXT (TEXT+TEXT: one of both). Two parts run at the same time (JOBS=1 for one).
# WRAP=<command> puts a command in front of every part, for a machine with a job limiter.
# Without BLOOD_VERIFY it uses model/pkg/verify, or the copy that setup.sh leaves in build/.
set -uo pipefail
cd "$(dirname "$0")"; here=$PWD
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}" BLOOD_NO_VERDICT_CACHE=1
ulimit -c 0
if [ "${1:-}" = --part ]; then
    # Parts have stores of their own, so that they do not wait for each other.
    m=${2%%:*} kind=${2#*:}
    if [ "$kind" = "$m" ]; then set --; else IFS=+ read -ra kinds <<<"$kind"; set --; for k in "${kinds[@]}"; do set -- "$@" -k "$k"; done; fi
    # A store is 30 to 50 MB and saves about 6 s in the next run. It goes when the part ends; KEEP_STORES=1 keeps it.
    store=".blood/$m-${kind// /_}"
    [ -n "${KEEP_STORES:-}" ] || trap 'rm -rf -- "$here/$store"' EXIT
    # GNU time also tells the peak of memory. macOS has another `time` without -f.
    run=(blood --db "$store" test "$m/${m}_tests.blood" "$@" --show-output --timeout 240)
    if [ -z "${PLAIN_TIME:-}" ] && /usr/bin/env time -f %e true >/dev/null 2>&1; then
        /usr/bin/env time -f "$m $kind: %es wall, %MkB peak" "${run[@]}"
    else
        TIMEFORMAT="$m $kind: %Rs wall,"
        time "${run[@]}"
    fi
    exit
fi
# The slow parts come first, so that two of them run side by side.
list=; [ "${1:-}" != --list ] || { list=1; shift; }
[ $# -gt 0 ] || set -- "handover:only our life" "handover:only the storage" "handover:short notice" handover:planted \
    table:proof table:planted "handover:planned move" "handover:same machine" "handover:refused only" "handover:reply is lost" "handover:a machine that hangs" first:proof first:planted \
    sleep:proof sleep:planted between:proof between:planted deploy:proof deploy:planted images:slow images:proof images:planted tables:proof tables:planted wake:proof wake:planted store:proof store:planted frames:proof frames:planted seal:proof seal:planted effects:proof effects:planted notice:proof notice:planted due:proof due:planted later:proof later:planted ending:proof ending:planted savings:proof savings:planted group:proof group:planted limit:proof limit:planted
[ -z "$list" ] || { printf '%s\n' "$@"; exit; }
if [ -n "${BLOOD_VERIFY:-}" ] && [ -e pkg/verify ] && ! diff -qr -x .blood "$BLOOD_VERIFY" pkg/verify >/dev/null; then
    echo "model/pkg/verify differs from BLOOD_VERIFY. Move the old copy aside before running the models." >&2
    exit 2
fi
if [ ! -e pkg/verify ]; then
    from="${BLOOD_VERIFY:-../build/inside/pkg/verify}"
    [ -f "$from/package.blood" ] || { echo "no verify package at $from; set BLOOD_VERIFY" >&2; exit 2; }
    mkdir -p pkg
    cp -R "$from" pkg/verify
fi
echo "blood: $(blood --version)"
mkdir -p .blood
printf '%s\n' "$@" | xargs -P "${JOBS:-2}" -I{} bash -c '
    if '"${WRAP:-}"' "$1/run.sh" --part "$2" >"$1/.blood/$2.log" 2>&1; then r=ok; else r=FAILED; fi
    [ $r = ok ] || cut -c1-300 "$1/.blood/$2.log"
    grep -E "^[a-z]+/.*blood:[0-9]+: |executed=|wall," "$1/.blood/$2.log" | sed "s/^[^ ]*blood:[0-9]*: /  /"
    echo "$r $2"; [ $r = ok ]' _ "$here" {}
