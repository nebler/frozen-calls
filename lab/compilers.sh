#!/usr/bin/env bash
# The same programs and servers, built once with Blood 0.0.19 and once with 0.0.23, for `cross-*` of tests/real/run.py and to run every other list on either of them.
# usage: RIVET=librivetkit_ffi.a [RIVET_H=rivetkit.h] lab/compilers.sh old OLD | new NEW | variants          (Linux for ARM64: the process wall, a test wall)
#        FC_BUILD=folder/with/the/kit lab/compilers.sh ...                                                       (Mac: Apple's hypervisor)
#   The first two can run side by side; `variants` comes after both.
#   OLD: a commit from before the move to 0.0.23, built with ~/.blood. NEW: one after it, built with its own tools/blood.sh, which installs 0.0.23 under build/blood23 and nowhere else
#   build/kit.tar: `git archive cfa0e60 rivetkit-blood` of Rivet's repository, the kit without its Rust library
#   build/lab/compilers/19 and /23: server; waiter.elf; reads.elf (an order that also reads after its wait); returning.elf (lab/returning.blood); kit.elf (lab/kit.blood, for kitjoin-*); doubt.elf (lab/doubt.blood, for lab/stops.py; info.elf from lab/info.blood with LAB_GUESTS=info; LAB_GUESTS="kit doubt" builds only these); probe.elf (C, so only its kernel differs)
#   build/lab/variants-23/{a,b,c}.elf: a and c with 0.0.19, b with 0.0.23, each with its name in its answers; variants-32: the other way round
#   build/lab/variants-only23: a, b and c all with 0.0.23; build/lab/plain{19,23}/a.elf: reads.elf, in the place of the program with frames (LAB_FRAMES)
set -euo pipefail
cd "$(dirname "$0")/.."
D=$PWD OUT=$PWD/build/lab/compilers X=$PWD/build/lab/src-compilers-$1; S=$OUT; . lab/from.sh
image_() {    # library, image, memory: linked as build.sh does on a Mac, and as tools/server/image.sh does on Linux
    if [ -n "$LINUX" ]; then HEAP=$3 tools/server/image.sh "$1" "$2"; return; fi
    local T=build/lab/obj F="-target aarch64-freestanding-none" NM; NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
    zig cc $F -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w -c runner/kernel.c -o $T/kernel.o; zig cc $F -c runner/boot.S -o $T/boot.o
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=$3 --gc-sections $T/boot.o $T/kernel.o "$1" -o "$2"
    "$NM" "$2" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' >"$2.map"
}
warned() { echo "$1: $(grep -ci 'warning' "$2" || true) lines with a warning, $3"; }
one() {    # commit, version, command that runs blood
    S=$OUT/$2; mkdir -p "$S"; take "$1"; shift; local v=$1; shift
    make_ server; later_; probe
    local K=$X/build/kit; mkdir -p "$K"; tar -xf "$D/build/kit.tar" -C "$K"
    patch -s -d "$K" -p1 <patches/rivet-kit.patch
    cp -R packages "$K/rivetkit-blood/wall"; cp runner/wall.c runner/wall.h runner/elf.h "$K/rivetkit-blood/wall/outside/"
    patch -s -d "$K/rivetkit-blood" -p1 <patches/inside-kit.patch
    cp packages/waiter/waiter.blood waiter.first
    for name in ${LAB_GUESTS:-waiter reads returning kit doubt}; do
        python3 - "$name" "$K/rivetkit-blood/wall/waiter/waiter.blood" "$D/lab" <<'Q'
import sys
name, to, lab = sys.argv[1:]; s = open("waiter.first").read()
if name in ("returning", "kit", "doubt", "info"): s = open(f"{lab}/{name}.blood").read()
if name == "reads":    # lab/export.py, "reads": the third commit of an order is the number of its row, read after the wait
    a = "        let done: Row = rivet.sql\"INSERT INTO finished (name, first) VALUES (${input.text}, ${begun.n}) RETURNING id AS n\".one()?\n"; assert s.count(a) == 1
    s = s.replace(a, "        let seen: Row = rivet.sql\"SELECT id AS n FROM started WHERE id = ${begun.n}\".one()?\n" + a.replace("begun.n", "seen.n"))
open(to, "w").write(s)
Q
        local t=$(date +%s)
        (cd "$K/rivetkit-blood" && BLOOD_JOBS=2 "$@" blood build waiter-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$S/$name.a") >"$S/$name.log" 2>&1 || { tail -30 "$S/$name.log"; exit 1; }
        image_ "$S/$name.a" "$S/$name.elf" 0x20000
        warned "$v $name" "$S/$name.log" "$(($(date +%s) - t)) s, library $(wc -c <"$S/$name.a" | tr -d " ") bytes, image $(wc -c <"$S/$name.elf" | tr -d " ")"
    done
    [ ! -e "$S/waiter.a" ] || image_ "$S/waiter.a" "$S/waiter-c.elf" 0x40000
    cd "$D"; rm -rf "$X"
}
if [ "$1" = old ]; then one "$2" 19 env PATH="$HOME/.blood/bin:$PATH"; exit; fi
if [ "$1" = new ]; then
B=$D/build/blood23; mkdir -p "$B/tools"; source_ "$2" | tar -xO tools/blood.sh >"$B/tools/blood.sh"; bash "$B/tools/blood.sh" install
one "$2" 23 bash "$B/tools/blood.sh"; exit
fi
python3 - "$D/build/lab" <<'Q'
import os, shutil, sys
L = sys.argv[1]; word = b" was number "
for folder, of in (("variants-23", "19 23 19"), ("variants-32", "23 19 23"), ("variants-only23", "23 23 23"), ("variants-only19", "19 19 19")):
    os.makedirs(f"{L}/{folder}", exist_ok=True)
    for name, v, new in zip("abc", of.split(), (word, b" wasB number", b" wasC number")):
        src = f"{L}/compilers/{v}/waiter{'-c' if name == 'c' else ''}.elf"; b = open(src, "rb").read()
        assert b.count(word) == 1 and len(new) == len(word), (src, b.count(word))
        open(f"{L}/{folder}/{name}.elf", "wb").write(b.replace(word, new)); shutil.copy(src + ".map", f"{L}/{folder}/{name}.elf.map")
for v in ("19", "23"):
    os.makedirs(f"{L}/plain{v}", exist_ok=True)
    for x in (".elf", ".elf.map"): shutil.copy(f"{L}/compilers/{v}/reads{x}", f"{L}/plain{v}/a{x}")
Q
