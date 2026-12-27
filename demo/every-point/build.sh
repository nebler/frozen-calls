#!/usr/bin/env bash
# Builds the demo into build/every-point, after ./build.sh. On Linux for ARM64: POINT=point.a names the actor's library if
# Blood or Rivet's kit is not there; the server then runs the computers behind the test wall.
set -euo pipefail
cd "$(dirname "$0")/../.."
D=demo/every-point B=$PWD/build/every-point
mkdir -p "$B"
if [ -n "${POINT:-}" ]; then [ "$POINT" -ef "$B/point.a" ] || cp "$POINT" "$B/point.a"
else
    [ -e build/inside/workspace.blood ] || { echo "run ./build.sh first"; exit 1; }
    mkdir -p "$B/inside"
    rsync -a --delete --exclude .blood --exclude /rivet/lib --exclude /wall/point --exclude /wall/point-inside build/inside/ "$B/inside/"
    mkdir -p "$B/inside/wall/point" "$B/inside/wall/point-inside"
    cp $D/point.blood $D/package.blood "$B/inside/wall/point/"
    cp $D/inside.blood "$B/inside/wall/point-inside/main.blood"; cp $D/inside-package.blood "$B/inside/wall/point-inside/package.blood"
    tools/blood.sh bash -c "cd '$B/inside' && BLOOD_JOBS=2 blood build point-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o '$B/point.a'"
fi
command -v nm >/dev/null || { echo "missing: nm"; exit 1; }
export PATH="$PATH:$(ls -d /opt/homebrew/opt/llvm*/bin 2>/dev/null | head -1 || true)"
if [ "$(uname -s)" = Darwin ]; then
    FREE="-target aarch64-freestanding-none"
    zig cc $FREE -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w -c runner/kernel.c -o "$B/kernel.o"
    zig cc $FREE -c runner/boot.S -o "$B/boot.o"
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 --gc-sections "$B/boot.o" "$B/kernel.o" "$B/point.a" -o "$B/point.elf"
    llvm-nm "$B/point.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' >"$B/point.elf.map"
else tools/server/image.sh "$B/point.a" "$B/point.elf"; fi
# The real server with the stand-in for Rivet, as tests/everypoint has it. feed.c sends the calls; watch.h counts what the
# server asks of the hypervisor.
CC="clang -include $D/watch.h -DFEED=\"../../$D/feed.c\"" OUT="$B/server" tools/server/build.sh
clang -O2 -Wall -ffp-contract=off $D/control.c -o "$B/control"
