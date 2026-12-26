#!/usr/bin/env bash
# The servers and the program for the scenarios `cpu-*`, `damaged-*`, `cut-*`, `elapsed-*`, `week-*` and `reads-*` of tests/real/run.py (promises P8, P14, P11, P6 of docs/contract.md).
# usage: [settings of lab/from.sh] lab/promises.sh COMMIT [BEFORE [HIDING]]
#   build/lab/servers/promises: server; before (BEFORE, a build from before the fixes for a line cut to nothing and for a cut row: 5f941e7); hiding (HIDING, a build in which one damaged value hides a call or stops its actor: 20988bf); planted-trust (believes every sum and seal), planted-length (takes every row of another key for a cut one), planted-clock (a call that is taken over starts its own clock again), planted-back (its clock follows the time of day back),
#   planted-forget (after 7 days the number goes too, not only the answer); probe.elf, whose action `clock` writes down what it reads
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/promises X=$PWD/build/lab/src-promises; . lab/from.sh
[ -z "${2:-}" ] || { take "$2"; make_ before; }
[ -z "${3:-}" ] || { take "$3"; make_ hiding; }
take "$1"; make_ server
plant() {    # name, then file, text, other text, and so on
    local name=$1 f; shift; local all=("$@")
    python3 - "$@" <<'Q'
import os, sys
a = sys.argv[1:]
for f, x, y in zip(a[::3], a[1::3], a[2::3]):
    if not os.path.exists(f + ".good"): open(f + ".good", "w").write(open(f).read())
    s = open(f).read(); assert s.count(x) == 1, (f, x, s.count(x)); open(f, "w").write(s.replace(x, y))
Q
    make_ "$name"; for f in runner/*.good calls/*.good; do [ ! -e "$f" ] || mv "$f" "${f%.good}"; done
}
plant planted-trust runner/row.c 'if (v != SEAL_GOOD)' 'if (v == SEAL_OTHER_KEY)' runner/row.c 'else if (get(p + size) != row_sum(p, size))' 'else if (0)' \
    calls/calls.c 'return v == SEAL_GOOD;' 'return v != SEAL_OTHER_KEY;' calls/calls.c 'return seal->n == 32 && (sha256(t.p, t.n, s), !memcmp(seal->p, s, 32));' 'return 1;'
plant planted-length runner/row.c 'if (v == SEAL_OTHER_KEY && cut(p, size, &r->owner, frame, counted))' 'if (v == SEAL_OTHER_KEY)'
plant planted-clock runner/store.c 'k->clock_at = r.clock_at;' 'k->clock_at = r.clock_at, k->clock = 1;' calls/place.c 'k->clock = r.clock,' 'k->clock = 1,'
plant planted-back runner/dispatch.c 'day > k->clock_at ? day - k->clock_at : 0;' 'day - k->clock_at;'
plant planted-forget calls/calls.c 'UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "
                                   "WHERE state IN (1, 2) AND ended <= ?' 'DELETE FROM _calls WHERE state IN (1, 2) AND ended <= ?'
python3 - <<'Q'
f = "tests/everypoint/guest.c"; s = open(f).read(); i = s.index('} else if (is(act, alen, "clock")) {'); j = s.index("        v = 8;", i)
open(f, "w").write(s[:i] + '''} else if (is(act, alen, "clock")) {    // its own clock and the time of day, before and after each of eight waits
        note_number("E ", ask_clock(23));
        for (int i = 0; i < 8; i++) {
            note_number("W ", ask_clock(22));
            wait_(v * 1000000);
            note_number("E ", ask_clock(23));
        }
''' + s[j:])
Q
later_    # a planned call writes, waits 3 s and writes
probe
cd "$D"; rm -rf "$X"
