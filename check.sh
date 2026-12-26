#!/bin/sh
# Everything that this repository can check about itself without a Mac or Rivet's engine. One command, before every report:
#   ./check.sh            about five minutes on a shared server
#   ./check.sh --full     for the night: more seeds, new ones every day, and the slow proofs
#   ./check.sh --list     what the parts are;   ./check.sh PART...   only these
# One line for each part, and the verdict in the last line: GREEN (exit code 0) only if every part ran and passed, RED (1), or
# NOT COMPLETE (3): nothing failed, but a part was skipped. NOT RUN (2): a setting is wrong, for example BLOOD_VERIFY.
# build-calls and build-everypoint need Rivet's C header at build/include/rivetkit.h (or where setup.sh leaves the kit). Once in each checkout:
#   tools/server/header.sh        downloads this one public file and checks its sum. No other part needs it, and the gate downloads nothing.
exec python3 "$(dirname "$0")/sim/check_all.py" "$@"
