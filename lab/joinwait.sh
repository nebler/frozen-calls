#!/usr/bin/env bash
# The servers for the scenarios `joinwait-*` of tests/real/run.py: the commit of a write also holds the call's place at the wait after it (docs/join-wait.md).
# usage: [settings of lab/from.sh] lab/joinwait.sh COMMIT
#   build/lab/servers/joinwait: server, probe.elf, and servers with a mistake:
#   planted-skip    a call that is read back does not wait: the time in its row is forgotten
#   planted-early   the wait counts from the write and not from the reply to its commit
#   stored          with RIVET_STORED=librivetkit_ffi.a: `server` with a library that has lab/patches/rivet-alarm-stored.patch
# The third mistake, the repeating job removed while a call waits, is a setting of the lab: LAB_OWN_WAKE=waits
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/joinwait X=$PWD/build/lab/src-joinwait; . lab/from.sh
take "$1"; rm -rf "$X.good"; mkdir "$X.good"; cp -R runner calls "$X.good/"
make_ server
plant() {    # name, file, text, other text
    python3 - "${@:2}" <<'Q'
import sys
f, a, b = sys.argv[1:]; s = open(f).read(); assert s.count(a) == 1, (f, a, s.count(a)); open(f, "w").write(s.replace(a, b))
Q
    make_ "$1"; cp -R "$X.good/." .
}
plant planted-skip runner/store.c 'k->due = v[1].integer;' 'k->due = 0;'
plant planted-early runner/dispatch.c $'    if (k->due < due)\n        k->due = due;\n' ''
# with Rivet's library that can say when the engine has an actor's alarm (lab/patches/rivet-alarm-stored.patch), for FROZEN_ALARM_STORED=1
if [ -n "${RIVET_STORED:-}" ]; then (RIVET=$RIVET_STORED RIVET_H=$(dirname "$RIVET_STORED")/rivetkit.h; export RIVET RIVET_H; make_ stored); fi
later_
probe
cd "$D"; rm -rf "$X" "$X.good"
