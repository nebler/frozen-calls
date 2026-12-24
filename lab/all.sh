#!/usr/bin/env bash
# Builds the server and runs the scenarios (all, or the ones named).
set -e; cd "$(dirname "$0")/.."; lab/build.sh; exec python3 tests/real/run.py "$@"
