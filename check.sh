#!/bin/sh
# Everything that this repository can check about itself without a Mac or Rivet's engine. One command, before every report:
#   ./check.sh            under four minutes on a shared server
#   ./check.sh --full     for the night: more seeds, new ones every day, and the slow proofs
#   ./check.sh --list     what the parts are;   ./check.sh PART...   only these
# One line for each part. Exit code 0 only if every part passed, or said why it was skipped.
exec python3 "$(dirname "$0")/sim/check_all.py" "$@"
