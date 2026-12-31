#!/usr/bin/env bash
# stuck.sh: builds the actor of inside.py (actor/stuck) twice, as --opt 0 and 3, with its debug files: build/images/stuck-0.elf and
# stuck-3.elf, and build/stuck/debug/<image number>/. stuck.sh other: stuck-other.elf, the same with one number changed, without them.
# GIVE_BACK=1 as for build.sh. KIT=folder is Rivet's Blood kit, as for nosy.sh. Run ./build.sh first.
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}"; ulimit -c 0
KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/nosy-kit OUT=$ROOT/build/stuck; mkdir -p "$W/wall" "$OUT" build/images
[ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: run ./setup.sh, or set KIT"; exit 1; }
rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
patch -s -d "$W" -p1 <patches/inside-kit.patch
rsync -a --delete packages/inside tests/everypoint/actor/stuck tests/everypoint/actor/stuck-inside "$W/wall/"
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1); COPY=$(dirname "$NM")/llvm-objcopy
FREE="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
GIVE=; [ "${GIVE_BACK:-0}" = 0 ] || GIVE=-DGIVE_BACK
zig cc $FREE $GIVE -c runner/kernel.c -o "$OUT/kernel.o"; zig cc $FREE -c runner/boot.S -o "$OUT/boot.o"
clang -O2 -w -Irunner tools/inside/start.c runner/wall.c -framework Hypervisor -o "$OUT/start"
codesign -s - --entitlements runner/ent.plist -f "$OUT/start" 2>/dev/null
image() { # NAME OPT
    (cd "$W" && blood build stuck-inside --release --symbols --opt "$2" --emit staticlib --target aarch64-unknown-linux-musl -o "$OUT/stuck.a")
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x40000 --gc-sections "$OUT/boot.o" "$OUT/kernel.o" "$OUT/stuck.a" -o "$OUT/$1.elf"
    "$NM" "$OUT/$1.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' >"$OUT/$1.elf.map"
    "$COPY" --strip-debug "$OUT/$1.elf" "build/images/$1.elf"; cp "$OUT/$1.elf.map" "build/images/$1.elf.map"
}
if [ "${1:-}" = other ]; then
    sed 's/pause(600)/pause(601)/' tests/everypoint/actor/stuck/stuck.blood >"$W/wall/stuck/stuck.blood"
    image stuck-other 0; echo "built build/images/stuck-other.elf"; exit
fi
for o in 0 3; do
    image stuck-$o $o
    id=$(python3 tools/inside/keep.py "$OUT/stuck-$o.elf" "$OUT/debug" "$OUT/start" program stuck blood "$(blood --version | awk '{print $2}')" opt $o)
    echo "stuck-$o $id"
done
