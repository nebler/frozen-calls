#!/usr/bin/env bash
# The program and the servers for the scenarios `connection-*` and `returning-*` of tests/real/run.py.
# usage: lab/returning.sh program                                   on a Mac: lab/returning.blood with Rivet's kit, as a library: build/lab/returning.a
#        [settings of lab/from.sh] lab/returning.sh servers COMMIT  build/lab/servers/returning: server, returning.elf (from build/lab/returning.a),
#                                                                   planted-changes (lets changes() through in a saved call)
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$1" = program ]; then
    export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS=2; ulimit -c 0
    B=$PWD/build/lab/returning-kit; mkdir -p "$B"
    rsync -a --exclude .blood --exclude /rivet/lib "${FC_BUILD:-build}/inside/" "$B/"
    rsync -a packages/ "$B/wall/"; cp lab/returning.blood "$B/wall/waiter/waiter.blood"
    cd "$B"; blood build waiter-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o ../returning.a; exit
fi
D=$PWD S=$PWD/build/lab/servers/returning X=$PWD/build/lab/src-returning; . lab/from.sh
take "$2"; make_ server
python3 - <<'Q'
f = "runner/store.c"; s = open(f).read(); a = "query_refused(q, &code, why)) {"; assert s.count(a) == 1
open(f, "w").write(s.replace(a, 'query_refused(q, &code, why) && strncmp(why, "changes()", 9)) {'))
Q
make_ planted-changes
[ -z "$LINUX" ] || tools/server/image.sh "$D/build/lab/returning.a" "$S/returning.elf"
cd "$D"; rm -rf "$X"
