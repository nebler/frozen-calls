#!/usr/bin/env bash
# old.sh [MODE]...: the modes of tests/everypoint, unchanged, on the server with the table of calls (build/bin/calls).
# Calls without a number must be as safe as before: normal 0 wrong, and its controls still wrong.
set -euo pipefail
cd "$(dirname "$0")/../.."; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/tests/everypoint" "$T/build/bin"; cp tests/everypoint/run.py "$T/tests/everypoint/"
ln -s "$PWD/${SERVER:-build/bin/calls}" "$T/build/bin/everypoint"; ln -s "$PWD/build/images" "$T/build/images"
python3 "$T/tests/everypoint/run.py" "$@"
