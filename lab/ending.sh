#!/usr/bin/env bash
# The servers for the scenarios `ending-*` of tests/real/run.py and for `lab/commits.py --only ending`: the last write of a call can hold its end (docs/ending.md).
# usage: FC_BUILD=folder/with/the/kit lab/ending.sh COMMIT
#   build/lab/servers/ending: server, planted-early (takes a call for ended that still has a write to do), planted-kept (tells the end and keeps the row), plain (without the lab in it, to measure), probe.elf
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD S=$PWD/build/lab/servers/ending X=$PWD/build/lab/src-ending; mkdir -p "$S"
: "${FC_BUILD:=$D/build}"; export FC_BUILD; KIT=$FC_BUILD/rivet/rivetkit-blood/rivet
rm -rf "$X"; mkdir -p "$X"; git archive "$1" | tar -x -C "$X"; cp -R lab/. "$X/lab/"; cd "$X"; mkdir -p build/lab/obj
LAB_BIN=$S/server lab/build.sh
clang -O3 -mcpu=native -w $(cat runner/server.files) -Irunner -I"$KIT/native" "$KIT/lib/librivetkit_ffi.a" -framework Hypervisor -framework CoreFoundation -framework Security -framework SystemConfiguration -o "$S/plain"
codesign -s - --entitlements runner/ent.plist -f "$S/plain" 2>/dev/null
plant() {    # name, file, text, other text
    cp "$2" good; python3 - "$2" "$3" "$4" <<'Q'
import sys
f, a, b = sys.argv[1:]; s = open(f).read(); assert s.count(a) == 1, (f, a, s.count(a)); open(f, "w").write(s.replace(a, b))
Q
    LAB_BIN=$S/$1 lab/build.sh; mv good "$2"
}
plant planted-early runner/ahead.c 'if (c.state != W_DOOR || first != 27)' 'if (c.state == W_DOOR && first == 26) k->end.n = 0, k->end_wait = wait, ends = 1; if (c.state != W_DOOR || first != 27)'
plant planted-kept runner/store.c 's = rk_sql_tx_execute(rt, k->tx, GONE, &id, 1, (u)k, 0);' 's = save(k, 1);'
T=build/lab/obj; F="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
zig cc $F -c runner/kernel.c -o $T/kernel.o; zig cc -target aarch64-freestanding-none -c runner/boot.S -o $T/boot.o; zig cc $F -DBUILD=1 -c tests/everypoint/guest.c -o $T/guest1.o
ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x60000 --gc-sections $T/boot.o $T/kernel.o $T/guest1.o -o $S/probe.elf
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
"$NM" $S/probe.elf | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > $S/probe.elf.map
cd "$D"; rm -rf "$X"
