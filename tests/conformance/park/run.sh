#!/usr/bin/env bash
# run.sh [RUNNER_DIR]: tests that calls saved by a runner's wall.c, kernel.c and boot.S are memory only (default: runner/).
# On a Mac in Apple's hypervisor; on Linux against the pretend one, which cannot show how the real one behaves.
# run.sh faults: the same with a guest that leaves a register behind, and with mistakes in the wall. Each must fail.
set -euo pipefail
H=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = fault ]; then # one of them: FILE and what sed does to it
    C=$(mktemp -d); trap 'rm -rf "$C"' EXIT; cp -R "$H/../../../runner" "$C/runner"; sed -i.old "$3" "$C/runner/$2"
    ! cmp -s "$C/runner/$2" "$C/runner/$2.old" || { echo "PARK wrong: nothing was planted in $2 ($3)"; exit 1; }
    if "$H/run.sh" "$C/runner" >"$C/log" 2>&1; then echo "PARK wrong: nobody noticed the fault in $2 ($3)"; exit 1; fi
    echo "ok   fault in $2 noticed: $(grep -v "^ok" "$C/log" | head -1 | sed 's/.*guest.elf: //')"; exit
fi
if [ "${1:-}" = faults ]; then
    while IFS= read -r f; do printf '%s\0' "${f%% *}" "${f#* }"; done <<'EOF' | xargs -0 -n 2 -P 6 "$H/run.sh" fault
boot.S s/movi d.r, #0/fmov d\\r, #1.0/
wall.c s/c.i < next || c.i >= end/0/
wall.c s/i < BLOCK; i++/i < BLOCK - 1; i++/
wall.c s/here->empty\[/all[0]->empty[/
wall.c s/ && none(W + i)//
wall.c /stays = c;/,/out(c)/s/memset(m, 0, .*//
wall.c /int same = /,/wall_leave/s/wall_leave();/;/
wall.c /^void wall_step/,/^}/s/noted = 0;//
wall.c s/if (!here->open\[at . PW\])/if (0)/
wall.c s/im->open\[p\] = open/im->open[p] = open \&\& p != 5/
wall.c s/dead\[1\] = sp . 8;/dead[1] = 0;/
wall.c s/dead\[1\] = sp . 8;/dead[1] = sp \/ 8 + 9;/
wall.c /^static void note/,/^}/s/if (i % PW == 0 \&\& !here->open/if (i % PW == 0 \&\& i != 8192 \&\& here->open/
wall.c /^static void see/,/^}/s/wall_leave();//
wall.c /^void wall_drop/,/^}/s/out(0);//
wall.c /^void wall_leave/,/^}/s/out(c);/out(0);/
EOF
    exit
fi
R=$(cd "${1:-$H/../../../runner}" && pwd)
cd "$H"; OUT=$(mktemp -d); trap 'rm -rf "$OUT"' EXIT
FREE="--target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w"
for f in "$R/kernel.c" "$R/boot.S" guest.c keep.S; do clang $FREE -c "$f" -o "$OUT/$(basename "$f").o"; done
ld.lld -T "$R/link.ld" --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 "$OUT"/*.o -o "$OUT/guest.elf"
clang $FREE -DDATA -c guest.c -o "$OUT/guest.c.o" # a second program: other data, and more memory
ld.lld -T "$R/link.ld" --defsym=BASE=0x40200000 --defsym=HEAP=0x40000 "$OUT"/*.o -o "$OUT/second.elf"
NM=$(command -v llvm-nm || command -v nm)
for i in guest second; do "$NM" "$OUT/$i.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$OUT/$i.elf.map"; done
if [ "$(uname -s)" = Darwin ]; then
    clang -O2 -w -I"$R" test.c -framework Hypervisor -o "$OUT/test"; codesign -s - --entitlements "$R/ent.plist" -f "$OUT/test" 2>/dev/null
else
    # Apart, because the runner's own elf.h must not hide the system's here.
    clang -O2 -w -D_GNU_SOURCE -I../pretend-apple -c ../pretend-apple/pretend.c -o "$OUT/pretend.o"
    clang -O2 -w -D_GNU_SOURCE -I../pretend-apple -I"$R" test.c "$OUT/pretend.o" -pthread -o "$OUT/test"
fi
"$OUT/test" "$OUT/guest.elf" "$OUT/second.elf"
