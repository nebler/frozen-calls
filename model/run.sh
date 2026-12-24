#!/bin/bash
# Checks every model in every order of events, and every planted mistake. One command:
#   BLOOD_VERIFY=<folder of Blood's pkg/verify, version 0.0.19> model/run.sh [model...]
# Without BLOOD_VERIFY it uses model/pkg/verify, or the copy that setup.sh leaves in build/.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}" BLOOD_NO_VERDICT_CACHE=1
ulimit -c 0
if [ ! -e pkg/verify ]; then
    from="${BLOOD_VERIFY:-../build/inside/pkg/verify}"
    [ -f "$from/package.blood" ] || { echo "no verify package at $from; set BLOOD_VERIFY" >&2; exit 2; }
    mkdir -p pkg
    cp -R "$from" pkg/verify
fi
echo "blood: $(blood --version)"
[ $# -gt 0 ] || set -- first
for m in "$@"; do
    echo "== model $m"
    /usr/bin/env time -f "$m: %es wall, %MkB peak" blood test "$m/${m}_tests.blood" --show-output 2>&1 || exit 1
done
