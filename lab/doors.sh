#!/usr/bin/env bash
# For `doors-*` of lab/stops.py: the actor of tests/everypoint/nosy.sh, which reaches for everything of Rivet's kit that this server does not offer, with one more action `told` that gives back what it wrote.
# usage: KIT=folder/rivetkit-blood [PATCHED=1: with patches/rivet-kit.patch already in it] [RIVET=librivetkit_ffi.a] lab/doors.sh COMMIT      (Linux for ARM64; build/COMMIT.tar may take the place of Git)
# Makes build/lab/doors/: server (without lab/shim.c), nosy.elf, nosy-planted.elf (the kit's own silent answers)
set -euo pipefail
cd "$(dirname "$0")/.."; D=$PWD OUT=$PWD/build/lab/doors X=$PWD/build/lab/src-doors; mkdir -p "$OUT"; KIT=$(cd "$KIT" && pwd)
rm -rf "$X"; mkdir -p "$X"; if [ -e "build/$1.tar" ]; then cat "build/$1.tar"; else git archive "$1"; fi | tar -x -C "$X"; cd "$X"
python3 - <<'Q'
f = "tests/everypoint/actor/nosy/nosy.blood"; s = open(f).read()
for a, b in (("    fn pry(input: Question) -> u64 fails { rivet.Error };\n", "    fn told() -> Told fails { rivet.Error };\n"), ("pub layer NosyLive", None), ("        8\n    }\n", '    fn told() -> Told fails { rivet.Error } { rivet.sql"SELECT group_concat(what, char(10)) AS text FROM log".one()? }\n')):
    assert s.count(a) == 1, a
    s = s.replace(a, a + b if b else "@derive(std.Json)\npub struct Told { pub text: str }\n\n" + a)
open(f, "w").write(s)
Q
mkdir -p build; [ ! -d "$D/build/blood-0.0.23" ] || ln -s "$D/build/blood-0.0.23" build/; tools/blood.sh install
mkdir -p build/kit; cp -R "$KIT" build/kit/; [ -n "${PATCHED:-}" ] || patch -s -d build/kit -p1 <patches/rivet-kit.patch; KIT=$PWD/build/kit/rivetkit-blood    # as setup.sh does
KIT=$KIT tools/blood.sh tests/everypoint/nosy.sh; KIT=$KIT tools/blood.sh tests/everypoint/nosy.sh planted
cp build/images/nosy.elf* build/images/nosy-planted.elf* "$OUT/"; OUT=$OUT/server tools/server/build.sh
cd "$D"; [ -n "${KEEP:-}" ] || rm -rf "$X"; ls -l "$OUT"
