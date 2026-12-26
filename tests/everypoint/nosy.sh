#!/usr/bin/env bash
# nosy.sh: builds build/images/nosy.elf, an actor in Blood that reaches for what the kit has and the wall does not (actor/nosy).
# nosy.sh planted: nosy-planted.elf, the same without the answers of packages/inside to that.
# KIT=folder is Rivet's Blood kit at the commit of setup.sh (default build/rivet/rivetkit-blood). It is copied, not changed.
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}"; ulimit -c 0
KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/nosy-kit; mkdir -p "$W/wall" build/images build/obj
[ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: run ./setup.sh, or set KIT"; exit 1; }
rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
patch -s -d "$W" -p1 <patches/inside-kit.patch
rsync -a --delete packages/inside tests/everypoint/actor/nosy tests/everypoint/actor/nosy-inside "$W/wall/"
PLANTED=${1:-}
if [ "$PLANTED" ]; then # without our answers for the rest of Actors: the kit's own do nothing, in silence
    RAW=$W/wall/inside/raw.blood; had=$(wc -l <"$RAW")
    sed -E '/^    fn (create|resolve|url|connect|subscribe|fetch|open_response|open_socket)\(actor/d' packages/inside/raw.blood >"$RAW"
    gone=$((had - $(wc -l <"$RAW"))); [ $gone = 8 ] || { echo "nothing is planted: $gone of 8 answers were taken out of raw.blood"; exit 1; }
fi
NAME=nosy${PLANTED:+-planted}
(cd "$W" && blood build nosy-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$ROOT/build/obj/$NAME.a")
tools/server/image.sh "build/obj/$NAME.a" "build/images/$NAME.elf"
[ -z "$PLANTED" ] || [ ! -e build/images/nosy.elf ] || ! cmp -s build/images/nosy.elf build/images/$NAME.elf || { echo "nothing is planted: $NAME.elf is the same as nosy.elf"; exit 1; }
echo "built build/images/$NAME.elf"
