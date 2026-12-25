#!/usr/bin/env bash
# Run from demo/ with absolute photo and uninterrupted hatch control paths.
# Arguments after the paths wrap one pair per turn on a shared machine.
set -euo pipefail
photo=$1 control=$2
shift 2
for i in 1 2 3; do
    "$@" bash -ec '
        cd still-here
        for flag in "" --keeper; do
            ./proof still-here "$1" --auto --wait-ms 45000 $flag
        done' dots "$photo"
done
for seed in {101..110}; do
    "$@" bash -ec '
        cd one-line
        for flag in "" --keeper; do
            ./proof one-line "$1" --auto --against "$2" --seed "$3" $flag
        done' line "$photo" "$control" "$seed"
done
