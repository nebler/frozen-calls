#!/usr/bin/env bash
# Each process owns a fresh engine and takes a separate turn on shared machines.
set -euo pipefail
photo=$1 control=$2
shift 2
for i in {1..20}; do
    if (( i % 2 )); then src=A dst=B; else src=B dst=A; fi
    echo "Recovery $i of 20"
    "$@" ./proof one-line "$photo" --auto --against "$control" --from "$src" --to "$dst"
done
