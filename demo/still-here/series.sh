#!/usr/bin/env bash
# Run after an uninterrupted control. Optional arguments after the folder
# wrap each invocation separately, so a shared machine can release its lock.
set -euo pipefail
photo=$1 control=$2
shift 2
for i in 1 2 3; do
    echo "Recovery $i"
    "$@" ./proof still-here "$photo" --auto --against "$control"
done
