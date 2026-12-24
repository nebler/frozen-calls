#!/usr/bin/env bash
# run.sh RUNNER_DIR [flags]: tests that calls saved by this runner's wall.c, kernel.c and boot.S are memory only.
# On a Mac in Apple's hypervisor; on Linux against the pretend one, which cannot show how the real one behaves.
# Without arguments: today's runner, which must fail, then a copy with tools/server/patches/park-registers.patch, which must pass.
set -euo pipefail
if [ $# = 0 ]; then
    H=$(cd "$(dirname "$0")" && pwd); C=$(mktemp -d); trap 'rm -rf "$C"' EXIT
    cp -R "$H/../../../runner" "$C/runner"; patch -s -d "$C" -p1 <"$H/../../../tools/server/patches/park-registers.patch"
    echo "today:"; if "$H/run.sh" "$H/../../../runner" -DTODAY; then echo "PARK wrong: today's runner passed"; exit 1; fi
    echo "with the patch:"; "$H/run.sh" "$C/runner"; echo "PARK as expected"; exit
fi
R=$(cd "$1" && pwd); shift
cd "$(dirname "$0")"; OUT=$(mktemp -d); trap 'rm -rf "$OUT"' EXIT
FREE="--target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w"
for f in "$R/kernel.c" "$R/boot.S" guest.c keep.S; do clang $FREE -c "$f" -o "$OUT/$(basename "$f").o"; done
ld.lld -T "$R/link.ld" --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 "$OUT"/*.o -o "$OUT/guest.elf"
NM=$(command -v llvm-nm || command -v nm)
"$NM" "$OUT/guest.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$OUT/guest.elf.map"
if [ "$(uname -s)" = Darwin ]; then
    clang -O2 -w -I"$R" "$@" test.c -framework Hypervisor -o "$OUT/test"; codesign -s - --entitlements "$R/ent.plist" -f "$OUT/test" 2>/dev/null
else
    # Apart, because the runner's own elf.h must not hide the system's here.
    clang -O2 -w -D_GNU_SOURCE -I../pretend-apple -c ../pretend-apple/pretend.c -o "$OUT/pretend.o"
    clang -O2 -w -D_GNU_SOURCE -I../pretend-apple -I"$R" "$@" test.c "$OUT/pretend.o" -pthread -o "$OUT/test"
fi
"$OUT/test" "$OUT/guest.elf"
