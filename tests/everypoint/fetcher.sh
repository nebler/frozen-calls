#!/usr/bin/env bash
# fetcher.sh: builds build/images/fetcher*.elf (real Blood actor for runtime_features.py).
# Builds default 128 KB heap (fetcher.elf), GIVE_BACK=1 128 KB heap (fetcher-back.elf),
# and build-time 512 KB heap + 128 KB stack (fetcher-512k.elf).
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
if [ "${1:-}" != link ]; then
    BLOOD_BIN=${BLOOD_BIN:-}
    if [ -z "$BLOOD_BIN" ] && [ -x "$HOME/.blood/toolchains/v0.0.23/blood" ]; then
        BLOOD_BIN="$HOME/.blood/toolchains/v0.0.23"
    fi
    export PATH="${BLOOD_BIN:+$BLOOD_BIN:}$HOME/.blood/bin:$PATH"
    export BLOOD_TOOLCHAIN=local BLOOD_TOOLCHAIN_AUTO=0 BLOOD_JOBS="${BLOOD_JOBS:-2}"
    KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/fetcher-kit; mkdir -p "$W/wall" build/images build/obj
    [ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: run ./setup.sh, or set KIT"; exit 1; }
    rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
    patch -s -d "$W" -p1 <patches/inside-kit.patch
    rsync -a --delete packages/inside tests/everypoint/actor/fetcher tests/everypoint/actor/fetcher-inside "$W/wall/"
    (cd "$W" && blood build fetcher-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$ROOT/build/obj/fetcher.a")
    rm -rf "$W"
fi
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
FREE="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
zig cc $FREE -c runner/boot.S -o "$T/boot.o"
zig cc $FREE -c runner/kernel.c -o "$T/kernel0.o"
zig cc $FREE -DGIVE_BACK -c runner/kernel.c -o "$T/kernel1.o"
link_img() { # NAME KERNEL HEAP STACK
    local name=$1 kern=$2 heap=$3 stack=$4
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=STACK=$stack --defsym=HEAP=$heap --gc-sections "$T/boot.o" "$kern" build/obj/fetcher.a -o "build/images/$name.elf"
    "$NM" "build/images/$name.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "build/images/$name.elf.map"
}
link_img fetcher      "$T/kernel0.o" 0x20000 0x10000
link_img fetcher-back "$T/kernel1.o" 0x20000 0x10000
link_img fetcher-512k "$T/kernel0.o" 0x80000 0x20000
echo "built build/images/fetcher{,-back,-512k}.elf"
