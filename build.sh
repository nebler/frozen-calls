#!/usr/bin/env bash
# Builds the computers (build/images) and the programs that run them (build/bin). Run ./setup.sh first.
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$PWD; KIT=$ROOT/build/rivet/rivetkit-blood; INSIDE=$ROOT/build/inside; IMG=$ROOT/build/images; BIN=$ROOT/build/bin
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}"
for t in blood zig ld.lld clang codesign; do command -v $t >/dev/null || { echo "missing: $t"; exit 1; }; done
case "$(zig version)" in
    0.16.* | 0.17.*) ;;
    *) [ "${ANY_ZIG:-}" = 1 ] || { echo "Zig $(zig version) is not known to work here, 0.16 and 0.17 are. ANY_ZIG=1 builds anyway."; exit 1; } ;;
esac
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm 2>/dev/null | head -1 || true)
[ -n "$NM" ] || { echo "missing: llvm-nm"; exit 1; }
[ -e "$KIT/rivet/lib/librivetkit_ffi.a" ] || { echo "run ./setup.sh first"; exit 1; }
mkdir -p "$IMG" "$BIN" build/logs build/obj

# The kit is used twice: once as it is, for programs on the Mac, and once without its C parts, for inside a computer.
rsync -a --delete --exclude .blood packages/ "$KIT/wall/"
cp runner/wall.c runner/wall.h runner/elf.h runner/forget.h "$KIT/wall/outside/"
rsync -a --delete --exclude .blood --exclude /rivet/lib "$KIT/" "$INSIDE/"
patch -s -d "$INSIDE" -p1 < patches/inside-kit.patch

quiet() { local log=build/logs/build-$1.log; shift; "$@" > "$ROOT/$log" 2>&1 || { tail -30 "$ROOT/$log"; exit 1; }; }
sign() { codesign -s - --entitlements runner/ent.plist -f "$1" 2>/dev/null; }

# usage: image PACKAGE NAME HEAP [OPT] : builds one computer
# GUEST_OPT=z builds the programs for size, and 1, 2, 3 or s as blood's --opt says (default: as --release does).
# GUEST_HEAP=512K (or 0x80000 / 524288 / 1M) sets a larger default heap; GUEST_STACK=128K sets the guest stack size (default 64K).
# HEAPS="waiter=0x8000 counter=512K" gives those programs another heap than the one below (runner/README.md, "Smaller computers").
# FROZEN_PROFILE=durable enables GIVE_BACK=1 by default unless GIVE_BACK is explicitly set.
# Every image that is built otherwise is another program: keep the old one for its saved calls, as for any deploy.
parse_bytes() {
    case "$1" in
        0x[0-9a-fA-F]*) echo "$1" ;;
        *[Kk]) echo $(( ${1%[Kk]} * 1024 )) ;;
        *[Mm]) echo $(( ${1%[Mm]} * 1048576 )) ;;
        *[0-9]) echo "$1" ;;
        *) echo "not a byte size: $1" >&2; exit 1 ;;
    esac
}
GUEST_OPT=${GUEST_OPT:-} HEAPS=${HEAPS:-} GUEST_HEAP=${GUEST_HEAP:-} GUEST_STACK=${GUEST_STACK:-0x10000}
GUEST_STACK=$(parse_bytes "$GUEST_STACK")
for h in $HEAPS; do [[ $h =~ ^[a-zA-Z0-9_-]+=(0x[0-9a-fA-F]+|[0-9]+[KkMm]?)$ ]] || { echo "HEAPS: not a program and its bytes: $h"; exit 1; }; done
if [ "${FROZEN_PROFILE:-}" = durable ] && [ -z "${GIVE_BACK+x}" ]; then GIVE_BACK=1; fi
# GUEST_SYMBOLS=1 keeps what tools/inside/inside.py needs to show a waiting call, in build/debug/<image number>/ (tools/inside/README.md).
GUEST_SYMBOLS=${GUEST_SYMBOLS:-0} DEBUG=$ROOT/build/debug
case "$GUEST_SYMBOLS" in
    0) ;;
    1)
        for t in objcopy objdump dwarfdump symbolizer; do [ -x "$(dirname "$NM")/llvm-$t" ] || { echo "missing: llvm-$t, which GUEST_SYMBOLS=1 needs beside $NM"; exit 1; }; done
        clang -O2 -w -Irunner tools/inside/start.c runner/wall.c -framework Hypervisor -o "$BIN/start"
        sign "$BIN/start"
        ;;
    *) echo "GUEST_SYMBOLS: 0 or 1, not $GUEST_SYMBOLS"; exit 1 ;;
esac
FREE="-target aarch64-freestanding-none"
# GIVE_BACK=1: memory that a call has given back is used again and is not in its row (docs/memory.md). Also other programs.
GIVE=; [ "${GIVE_BACK:-0}" = 0 ] || GIVE=-DGIVE_BACK
zig cc $FREE -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w $GIVE -c runner/kernel.c -o build/obj/kernel.o
zig cc $FREE -c runner/boot.S -o build/obj/boot.o
link() { # NAME HEAP [FLAG]
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=STACK=$GUEST_STACK --defsym=HEAP=$2 --gc-sections build/obj/boot.o build/obj/kernel.o "build/obj/$1.a" ${3:-} -o "$IMG/$1.elf"
    "$NM" "$IMG/$1.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$IMG/$1.elf.map"
}
# Keeps the program as it is, and then takes the names and lines out of the library too, because tests/everypoint/build.sh links it again.
keep_symbols() { # NAME HEAP OPT
    local full there t
    full=$(python3 tools/inside/keep.py "$IMG/$1.elf" "$DEBUG" "$BIN/start" program "$1" blood "$(blood --version | awk '{print $2}')" opt "$3")
    "$(dirname "$NM")/llvm-objcopy" --strip-debug "build/obj/$1.a"
    link "$1" "$2" --strip-debug
    t=$(mktemp -d) && there=$("$BIN/start" "$IMG/$1.elf" "$t") && rm -r "$t"
    [ "$full" = "$there" ] || { echo "$1 without its symbols is another program ($there) than with them ($full)"; exit 1; }
    echo "symbols of $1 in build/debug/$full"
}
image() {
    local heap=$3 opt=${4:-$GUEST_OPT} h symbols=
    [ "$GUEST_SYMBOLS" = 0 ] || symbols=--symbols
    [ -z "$GUEST_HEAP" ] || heap=$(parse_bytes "$GUEST_HEAP")
    for h in $HEAPS; do [ "${h%%=*}" != "$2" ] || heap=$(parse_bytes "${h#*=}"); done
    (cd "$INSIDE" && quiet "$2" blood build "$1" --release $symbols ${opt:+--opt "$opt"} --emit staticlib --target aarch64-unknown-linux-musl -o "$ROOT/build/obj/$2.a")
    link "$2" "$heap"
    [ "$GUEST_SYMBOLS" = 0 ] || keep_symbols "$2" "$heap" "${opt:-release}"
    echo "$heap" > "build/obj/$2.heap" # for whoever links it again
    echo "image $2"
}
image counter-inside counter 0x20000
image waiter-inside waiter 0x20000
image all-inside all 0x40000
image waiter-inside waiter-small 0x8000 z # for the tests: both of the above

# usage: program NAMESPACE NAME : builds one ordinary Mac program with Rivet's kit
program() { (cd "$KIT" && quiet "$2" blood build "$1" -o "$BIN/$2"); sign "$BIN/$2"; echo "program $2"; }
program waiter_plain.main waiter-plain
program counter_walled.main counter-walled
program all_plain.main all-plain
program all_walled.main all-walled
program risky_client.main risky-client

clang -O3 -mcpu=native -w runner/standalone.c runner/wall.c -framework Hypervisor -o "$BIN/standalone"
sign "$BIN/standalone"
clang -O3 -mcpu=native -w runner/hello.c runner/wall.c -framework Hypervisor -o "$BIN/hello"
sign "$BIN/hello"
clang -O3 -mcpu=native -w $(cat runner/server.files) -Irunner -I"$KIT/rivet/native" "$KIT/rivet/lib/librivetkit_ffi.a" \
    -framework Hypervisor -framework CoreFoundation -framework Security -framework SystemConfiguration \
    -o "$BIN/server" 2> build/logs/build-server.log || { cat build/logs/build-server.log; exit 1; }
sign "$BIN/server"

# An actor that reaches for what the wall does not offer, for tests/everypoint
KIT=$KIT quiet nosy tests/everypoint/nosy.sh
KIT=$KIT quiet nosy-planted tests/everypoint/nosy.sh planted

# The same server against a stand-in for Rivet, to stop it at every moment (tests/everypoint)
KIT=$KIT/rivet/native tests/everypoint/build.sh
echo "done"
