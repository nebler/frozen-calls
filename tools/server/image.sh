#!/usr/bin/env bash
# image.sh LIB.a OUT.elf [PATCH]...: links a Blood library with the runner's guest side,
# patches applied to a copy.
# OPT=-O1 gives another build of the same program, GIVE_BACK=1 one that uses memory again (docs/memory.md). HEAP is the memory for the program (default 0x20000).
set -euo pipefail
LIB=$1 OUT=$2; shift 2; HERE=$(cd "$(dirname "$0")/../.." && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cp -R "$HERE/runner" "$T/runner"
for p; do patch -s -d "$T" -p1 <"$p"; done
[ "${GIVE_BACK:-0}" = 0 ] || OPT="${OPT:--O2} -DGIVE_BACK"
FREE="clang --target=aarch64-none-elf ${OPT:--O2} -ffreestanding -fno-stack-protector -w"
$FREE -c "$T/runner/kernel.c" -o "$T/kernel.o"; $FREE -c "$T/runner/boot.S" -o "$T/boot.o"
ld.lld -z norelro -T "$T/runner/link.ld" --defsym=BASE=0x40200000 --defsym=STACK=${STACK:-0x10000} --defsym=HEAP=${HEAP:-0x20000} --gc-sections "$T/boot.o" "$T/kernel.o" "$LIB" -o "$OUT"
nm "$OUT" | awk '$3 == "__rw" { b = $1 } $3 == "__ram_end" { c = $1 } END { print "40200000", b, c }' >"$OUT.map"
