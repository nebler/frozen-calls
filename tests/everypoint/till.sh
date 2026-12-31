#!/usr/bin/env bash
# till.sh [VERSION]...: builds the actor of rehearse.py (actor/till) and what somebody could deploy next: build/images/till-<version>.elf.
# KIT=folder is Rivet's Blood kit, as for nosy.sh. Run ./build.sh first.
#   old      what runs today
#   same     another program with the same tables           more     one more table, written so that every start can repeat it
#   add      (a) ALTER TABLE ADD COLUMN                     rename   (b) a column that the old calls use has another name
#   drop     (c) that column is gone                        cents    (d) it counts cents now, and the rows are converted once
#   silent   (d) it counts cents now, and only the new code knows
#   again    converts the rows at every start, a mistake    move     the table has a new name; the old one is empty
#   gone     has no action `pay` any more                  reach    a migration that opens a file beside the database
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT=$PWD
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS="${BLOOD_JOBS:-2}"; ulimit -c 0
KIT=${KIT:-build/rivet/rivetkit-blood}; W=$ROOT/build/nosy-kit OUT=$ROOT/build/till; mkdir -p "$W/wall" "$OUT" build/images
[ -e "$KIT/workspace.blood" ] || { echo "no kit at $KIT: run ./setup.sh, or set KIT"; exit 1; }
rsync -a --delete --exclude .blood --exclude /wall --exclude /rivet/lib "$KIT/" "$W/"
patch -s -d "$W" -p1 <patches/inside-kit.patch
rsync -a --delete packages/inside tests/everypoint/actor/till tests/everypoint/actor/till-inside "$W/wall/"
SOURCE=tests/everypoint/actor/till/till.blood
more() { local all=; for q; do all="$all rivet.sql\"$q\","; done; sed "s|// MORE|$all|" "$SOURCE"; }
version() {
    case $1 in
    old) cat "$SOURCE" ;;
    same) sed 's/paid"/has paid"/' "$SOURCE" ;;
    more) more "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, text TEXT)" ;;
    add) more "ALTER TABLE accounts ADD COLUMN note TEXT" ;;
    rename) more "ALTER TABLE accounts RENAME COLUMN total TO amount" | sed 's/SET total = total/SET amount = amount/; s/RETURNING total/RETURNING amount AS total/; s/SELECT total/SELECT amount AS total/' ;;
    drop) more "ALTER TABLE accounts DROP COLUMN total" ;;
    cents) more "UPDATE accounts SET total = total * 100, unit = 'cent' WHERE unit = 'euro'" | sed 's/total + 5/total + 500/' ;;
    silent) sed 's/total + 5/total + 500/' "$SOURCE" ;;
    again) more "UPDATE accounts SET total = total * 100" | sed 's/total + 5/total + 500/' ;;
    move) more "CREATE TABLE IF NOT EXISTS tills (name TEXT PRIMARY KEY, amount INTEGER)" "INSERT OR IGNORE INTO tills SELECT name, total FROM accounts" "DROP TABLE accounts" ;;
    reach) more "ATTACH DATABASE 'reached.db' AS beside" ;;
    gone) sed 's/fn pay(/fn pay_now(/; s/\.pay(/.pay_now(/' "$SOURCE" ;;
    *) echo "no version $1" >&2; exit 1 ;;
    esac
}
for v in "${@:-old same more add rename drop cents silent again move gone reach}"; do for v in $v; do
    version "$v" >"$W/wall/till/till.blood"
    [ "$v" = old ] || ! cmp -s "$SOURCE" "$W/wall/till/till.blood" || { echo "till-$v is the same as the old one"; exit 1; }
    (cd "$W" && blood build till-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$OUT/$v.a")
    HEAP=0x40000 tools/server/image.sh "$OUT/$v.a" "build/images/till-$v.elf"
    echo "built build/images/till-$v.elf"
done; done
