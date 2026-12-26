#!/usr/bin/env bash
# The servers for the scenarios `ending-*` of tests/real/run.py and for `lab/commits.py --only ending`: the last write of a call can hold its end (docs/ending.md).
# usage: [settings of lab/from.sh] lab/ending.sh COMMIT
#   build/lab/servers/ending: server, planted-early (takes a call for ended that still has a write to do), planted-kept (tells the end and keeps the row), planted-plan (a plan in a last write whose commit was in doubt is forgotten: the fix 4ebd52d taken out), plain (without the lab in it, to measure; only on a Mac), probe.elf
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/ending X=$PWD/build/lab/src-ending; . lab/from.sh; KIT=$FC_BUILD/rivet/rivetkit-blood/rivet
take "$1"
make_ server
[ -n "$LINUX" ] || clang -O3 -mcpu=native -w $(cat runner/server.files) -Irunner -I"$KIT/native" "$KIT/lib/librivetkit_ffi.a" -framework Hypervisor -framework CoreFoundation -framework Security -framework SystemConfiguration -o "$S/plain"
[ -n "$LINUX" ] || codesign -s - --entitlements runner/ent.plist -f "$S/plain" 2>/dev/null
plant() {    # name, file, text, other text
    cp "$2" good; python3 - "$2" "$3" "$4" <<'Q'
import sys
f, a, b = sys.argv[1:]; s = open(f).read(); assert s.count(a) == 1, (f, a, s.count(a)); open(f, "w").write(s.replace(a, b))
Q
    make_ $1; mv good "$2"
}
SAY='ends = 1'; ! grep -q 'found = ENDS' runner/ahead.c || SAY='found = ENDS'    # since docs/join-wait.md
plant planted-early runner/ahead.c 'if (c.state != W_DOOR || first != 27)' "if (c.state == W_DOOR && first == 26) k->end.n = 0, k->end_wait = wait, $SAY; if (c.state != W_DOOR || first != 27)"
KEEP='s = save(k, 1);'; grep -q 'save(struct call \*k, const struct comp' runner/store.c && KEEP='s = save(k, &k->c, 1);'    # since docs/join-wait.md
plant planted-kept runner/store.c 's = rk_sql_tx_execute(rt, k->tx, GONE, &id, 1, (u)k, 0);' "$KEEP"
# since docs/overdue.md the repeating job brings such a plan back (lab/overdue.sh looks at that), so that way is taken out too
cp runner/plan.c plan.good; python3 -c 'f = "runner/plan.c"; s = open(f).read(); a = "planned_saved(k->a, k->due);"; assert s.count(a) < 2; open(f, "w").write(s.replace(a, ";"))'
plant planted-plan runner/dispatch.c ' || k->at == AT_READ_BACK && x.act == DO_END)' ')'
mv plan.good runner/plan.c
later_
probe
cd "$D"; rm -rf "$X"
