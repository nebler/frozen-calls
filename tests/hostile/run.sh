#!/usr/bin/env bash
# run.sh [RUNNER_DIR]: a hostile program against a runner's wall (default: runner/). README.md says what it tries.
# On a Mac in Apple's hypervisor, one process, pages not locked; on Linux against the imitation, once more with locked pages.
# Then the whole server (server.py), if it is built. Exit 1 if something was found that README.md does not say.
# ROUNDS=n: so many lies (1500). SANITIZE=1: with the address and undefined-behaviour checkers.
# HOSTILE_PARTS=a,b: only these of leave, lies, timer, tables, debug, keys, matrix, registers, pages, server. On a Mac matrix and registers run
# only if they are named, and need HOSTILE_TRACE=FILE. HOSTILE_REGISTERS=from-to: a slice of the sweep. See README.md.
# run.sh faults: the same with mistakes planted in the wall. Each must be found. On a Mac only what the imitation cannot show.
set -euo pipefail
H=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = fault ]; then # one of them: FILE and what sed does to it
    C=$(mktemp -d); trap 'rm -rf "${C:?}"' EXIT; cp -R "$H/../../runner" "$C/runner"; sed -i.old "$3" "$C/runner/$2"
    ! cmp -s "$C/runner/$2" "$C/runner/$2.old" || { echo "MISSED nothing was planted in $2 ($3)"; exit 1; }
    PARTS=leave,lies,timer,tables,debug,keys,matrix,pages; [ "$(uname -s)" != Darwin ] || PARTS=tables,debug,keys # what the imitation cannot show
    if ROUNDS=${ROUNDS:-400} HOSTILE_FIRST=1 HOSTILE_PARTS=$PARTS "$H/run.sh" "$C/runner" >"$C/log" 2>&1; then echo "MISSED $2 ($3)"; exit 1; fi
    ! grep -q "error:" "$C/log" || { echo "MISSED it does not build: $2 ($3)"; exit 1; }
    echo "red    $2 $3: $(grep "^FOUND" "$C/log" | head -1 || true)$(grep "^FOUND" "$C/log" >/dev/null || tail -1 "$C/log")"; exit
fi
if [ "${1:-}" = faults ] && [ "$(uname -s)" = Darwin ]; then # one after the other, each in a machine of its own
    while IFS= read -r f; do "$H/run.sh" fault "${f%% *}" "${f#* }"; done <<'EOF'
forget.h s/code\[n++\] = TLBI_VMALLE1IS/code[n++] = ISB/
wall.c s/ || forget();/ || 1;/
wall.c s/sctlr & ~1ull/sctlr/
wall.c s/OK(no_debug_registers(cpu));//
forget.h s/i < 10; i++/i < 9; i++/
wall.c s/, *NEWER}/}/
EOF
    exit
fi
if [ "${1:-}" = faults ]; then
    S=$(mktemp -d); trap 'rm -rf "${S:?}"' EXIT # the whole server: a length that a program names is believed
    (cd "$H/../.."; cp runner/codec.c "$S/a.c"; sed 's/if (k > r->n - r->at)/if (0)/' "$S/a.c" >"$S/b.c"; ! diff -u --label a/runner/codec.c --label b/runner/codec.c "$S/a.c" "$S/b.c" >"$S/patch"
        CC="gcc -g -fsanitize=address" OUT="$S/server" tools/server/build.sh "$S/patch" >/dev/null)
    code=0; SERVER="$S/server" python3 "$H/server.py" 10 >"$S/log" || code=$?
    [ "$code" = 1 ] && echo "red    codec.c, the server: $(grep ^FOUND "$S/log" | head -1)" || echo "MISSED codec.c, the server ($code)"
    # The test itself: a register is written without a line in the trace. It has to stop before that.
    mkdir "$S/tests"; cp -R "$H" "$S/tests/hostile"; cp -R "$H/../../runner" "$S/runner"; ln -s "$(cd "$H/../conformance" && pwd)" "$S/tests/conformance"
    sed -i.old 's/WAY\[way\]), trace_step(&r, how);/WAY[way]), kind == WRITE ? (void)0 : trace_step(\&r, how);/' "$S/tests/hostile/test.c"; code=0
    HOSTILE_PARTS=registers "$S/tests/hostile/run.sh" >"$S/log" 2>&1 || code=$?
    [ "$code" = 2 ] && grep -q '^FOUND THE TEST: "write register' "$S/log" && echo "red    test.c: $(grep "^FOUND" "$S/log" | head -1)" || echo "MISSED test.c, a write without its line ($code)"
    cat <<'EOF' | while IFS= read -r f; do printf '%s\0' "${f%% *}" "${f#* }"; done | xargs -0 -n 2 -P "${JOBS:-2}" "$H/run.sh" fault
wall.c s/HV_SYS_REG_TPIDR_EL0, *//
wall.c /^static void wr/,/^}/s/i < 32/i < 31/
wall.c /^static void wr/,/^}/s/i < RG/i < RG - 2/
wall.c s/^    if (!same)$/    if (0)/
wall.c /^static void reset/,/^}/s/u p = 0;/u p = 4;/
wall.c s/ || at >= here->rw)/)/
wall.c s/ || k > BOXCAP / /
wall.c s/c->frames && m->len <= WALL_FRAME/c->frames/
wall.c /^void wall_drop/,/^}/s/out(0);//
wall.c /^void wall_leave/,/^}/s/out(c);/out(0);/
wall.c /int same = /,/wall_leave/s/wall_leave();/;/
wall.c s/dead\[1\] = sp . 8;/dead[1] = sp \/ 8 + 1;/
wall.c /^void wall_step/,/^}/s/noted = 0;//
wall.c s/if (wall_lock_pages) .*/if (1)/
wall.c s/if (!here->open\[at . PW\])/if (0)/
wall.c s/im->open\[p\] = open/im->open[p] = open \&\& p != 5/
wall.c s/differs\[i . BLOCK\] = 1;//
EOF
    exit
fi
R=$(cd "${1:-$H/../../runner}" && pwd)
cd "$H"; OUT=$(mktemp -d); trap 'rm -rf "${OUT:?}"' EXIT
mkdir "$OUT/one" "$OUT/two"
NM=$(command -v llvm-nm || command -v nm)
program() { # FOLDER HEAP FLAGS...
    local to=$OUT/$1 heap=$2 f; shift 2
    for f in "$R/kernel.c" "$R/boot.S" guest.c hostile.S; do
        clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w "$@" -c "$f" -o "$to/$(basename "$f").o"
    done
    ld.lld -T "$R/link.ld" --defsym=BASE=0x40200000 --defsym=HEAP="$heap" "$to"/*.o -o "$to/guest.elf"
    "$NM" "$to/guest.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' >"$to/guest.elf.map"
}
program one 0x20000
program two 0x40000 -DDATA
CHECK=; [ "${SANITIZE:-}" != 1 ] || CHECK="-g -fsanitize=address,undefined -fno-sanitize-recover=undefined -fno-sanitize=nonnull-attribute" # memcpy with 0 bytes and no pointer
if [ "$(uname -s)" = Darwin ]; then
    clang -O2 -w $CHECK -I"$R" -I. test.c -framework Hypervisor -o "$OUT/test"
    codesign -s - --entitlements "$R/ent.plist" -f "$OUT/test" 2>/dev/null
else
    P=../conformance/pretend-apple # apart, because the runner's own elf.h must not hide the system's here
    clang -O2 -w -D_GNU_SOURCE -I$P -c $P/pretend.c -o "$OUT/pretend.o"
    CC=clang; [ -z "$CHECK" ] || CC="gcc -std=gnu11" # clang often comes without its checkers here
    $CC -O2 -w $CHECK -D_GNU_SOURCE -I$P -I"$R" -I. test.c "$OUT/pretend.o" -pthread -o "$OUT/test"
fi
bad=0; [ "$(uname -s)" != Darwin ] || export FROZEN_LOCK_PAGES=0
"$OUT/test" "$OUT/one/guest.elf" "$OUT/two/guest.elf" || bad=$?
[ "$(uname -s)" = Darwin ] || FROZEN_LOCK_PAGES=1 "$OUT/test" "$OUT/one/guest.elf" "$OUT/two/guest.elf" || bad=$?
case ",${HOSTILE_PARTS:-server}," in *,server,*) server=1 ;; *) server= ;; esac
if [ -z "${1:-}" ] && [ -n "$server" ] && [ "$bad" != 2 ]; then
    if [ -x "$H/../../build/bin/everypoint-checked" ]; then python3 "$H/server.py" || bad=$?
    else echo "not run: server.py. It needs build/bin/everypoint-checked"; fi
fi
exit $bad
