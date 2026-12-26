#!/usr/bin/env bash
# Can several checkouts build at the same time with one cache of Blood's compiler (tools/blood.sh, FROZEN_BLOOD_CACHE)?
# usage: lab/bloodcache.sh COMMIT FOLDER [CHECKOUTS [ROUNDS]]     needs build/kit.tar (lab/compilers.sh) and COMMIT in Git or build/COMMIT.tar
# Each checkout is a Git repository of its own with a waiter that has another word in it. First each builds alone with an empty cache of its own: that is what is right.
# Then, each round: all at once with one empty cache; all again, edited back and forth, with the full one; and all at once while two of them are killed on the way, and then built again. Every library has to be the right one, byte for byte.
set -euo pipefail
cd "$(dirname "$0")/.."; D=$PWD; C=$1 T=$2 N=${3:-4} R=${4:-3}; mkdir -p "$T"; T=$(cd "$T" && pwd -P); bad=0
src() { if [ -e "$D/build/$C.tar" ]; then cat "$D/build/$C.tar"; else git -C "$D" archive "$C"; fi; }
word() { sed "s/ was number / wa$2$1 number /" "$T/first" >"$T/$1/build/inside/wall/waiter/waiter.blood"; }
for i in $(seq $N); do
    K=$T/$i; mkdir -p "$K/build/rivet"; src | tar -x -C "$K"; (cd "$K"; git init -q; cp -R "$D/build/blood23/build/blood-0.0.23" build/
    tar -xf "$D/build/kit.tar" -C build/rivet; patch -s -d build/rivet -p1 <patches/rivet-kit.patch
    cp -R packages build/rivet/rivetkit-blood/wall; cp runner/wall.c runner/wall.h runner/elf.h build/rivet/rivetkit-blood/wall/outside/; cp -R build/rivet/rivetkit-blood build/inside; patch -s -d build/inside -p1 <patches/inside-kit.patch)
done
cp "$D/packages/waiter/waiter.blood" "$T/first"
build() { cd "$T/$1/build/inside"; FROZEN_BLOOD_CACHE=$2 BLOOD_JOBS=1 ../../tools/blood.sh blood build waiter-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$T/$1/$3.a" >"$T/$1/$3.log" 2>&1; }
same() { for i in $(seq $N); do cmp -s "$T/$i/$2.a" "$T/$i/$1.a" || { bad=$((bad + 1)); echo "WRONG: $3, checkout $i: $(tail -1 "$T/$i/$1.log" | cut -c1-300)"; }; rm -f "$T/$i/$1.a"; done; }
fresh() { for i in $(seq $N); do rm -rf "$T/$i/build/inside/.blood"; done; }
all() { for i in $(seq $N); do (build $i "$1" $2) & done; wait || true; }
for w in A B; do for i in $(seq $N); do word $i $w; rm -rf "$T/$i/build/inside/.blood"; (build $i "$T/own$i$w" right$w) || { tail -3 "$T/$i/right$w.log"; exit 1; }; rm -rf "$T/own$i$w"; done; done
[ "$(cat "$T"/*/rightA.a "$T"/*/rightB.a | wc -c)" -gt 1000000 ] && ! cmp -s "$T/1/rightA.a" "$T/2/rightA.a" && ! cmp -s "$T/1/rightA.a" "$T/1/rightB.a" || { echo "the control is no control"; exit 1; }
for r in $(seq $R); do
    S=$T/shared$r
    for i in $(seq $N); do word $i A; done; fresh; all "$S" x; same x rightA "round $r, empty cache"
    for i in $(seq $N); do word $i B; done; all "$S" x; same x rightB "round $r, edited"
    for i in $(seq $N); do word $i A; done; fresh; all "$S" x; same x rightA "round $r, back, full cache"
    rm -rf "$S"; fresh
    for i in $(seq $N); do (build $i "$S" x) & done; sleep 0.$((r * 3 % 10))
    for i in 1 2; do pkill -9 -f "$T/$i/build/blood" || true; pkill -9 -f "$T/$i/x.a" || true; done; wait || true
    fresh; all "$S" x; same x rightA "round $r, after two were killed"; rm -rf "$S"
done
echo "$N checkouts, $R rounds: $((N * R * 4)) builds compared, $bad wrong"; for i in $(seq $N); do rm -rf "${T:?}/$i"; done
[ $bad = 0 ]
