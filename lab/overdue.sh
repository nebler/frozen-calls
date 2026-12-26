#!/usr/bin/env bash
# The servers for the scenarios `overdue-*` of tests/real/run.py: a planned call whose time the server has forgotten (docs/overdue.md).
# usage: [settings of lab/from.sh] lab/overdue.sh COMMIT
#   build/lab/servers/overdue: server, probe.elf, and servers with a mistake:
#   forgets        a plan in a last write whose commit was in doubt is forgotten: the fix 4ebd52d taken out. The repeating job has to bring it back
#   forgets-both   the same, and the job does not pass on what it finds: the state before
#   deaf           `forgets`, and the job does not ask while no plan is known
#   late           what is planned while the rows that are due are read is not kept
#   twice          an old answer to that read is used (guard 2 taken out)
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/overdue X=$PWD/build/lab/src-overdue; . lab/from.sh
take "$1"; rm -rf "$X.good"; mkdir "$X.good"; cp -R runner calls "$X.good/"
make_ server
plant() {    # name, then file, text, other text, once or more
    local name=$1; shift
    python3 - "$@" <<'Q'
import sys
v = sys.argv[1:]
for f, a, b in zip(v[::3], v[1::3], v[2::3]):
    s = open(f).read(); assert s.count(a) == 1, (f, a, s.count(a)); open(f, "w").write(s.replace(a, b))
Q
    make_ "$name"; cp -R "$X.good/." .
}
F=(runner/dispatch.c ' || k->at == AT_READ_BACK && x.act == DO_END)' ')')
plant forgets "${F[@]}"
plant forgets-both "${F[@]}" runner/plan.c 'planned_saved(k->a, k->due);' ';'
plant deaf "${F[@]}" runner/dispatch.c '(a->plans || set.plans)' 'a->plans'
plant late calls/calls.c 't->first = t->added;' 't->first = 0;'
plant twice calls/calls.c 'if (t->begun != t->asked) { planned_look(a); return; }' ''
later_
probe
cd "$D"; rm -rf "$X" "$X.good"
