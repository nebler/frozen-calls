#!/usr/bin/env bash
# A server with a mistake put in on purpose, to see whether the scenarios notice it:  lab/planted.sh NAME   writes build/lab/planted-NAME
#   ready     the watcher says that it is ready as soon as it sets its alarm       proof-stall* must say A1
#   attempt   every attempt of a request between actors has another number          asks-asker, asks-asked must say A3
# It works on a copy of the sources; the server's own files are not changed.
set -euo pipefail
cd "$(dirname "$0")/.."
T=$PWD/build/lab/planted; rm -rf "$T"; mkdir -p "$T"; cp -R runner calls lab "$T/"
case $1 in
ready) sed -i '' 's/^static void set_job(struct actor \*a) {.*/&\
    rk_sql_value v = count_(a->watching->life); u early = op_new(a, O_READY);\
    if (rk_sql_execute(rt, a->h, S("UPDATE _watch_self SET ready = 1 WHERE life = ?"), \&v, 1, early, 0)) not_sent(early);/' "$T/calls/watching.c"; F=calls/watching.c ;;
attempt) sed -i '' 's/cbor_text(b, child.ptr, child.len), cbor_word(b, "frozen_reply")/({ char other[80]; memcpy(other, child.ptr, child.len); snprintf(other + child.len - 8, 9, "%08x", arc4random()); cbor_text(b, other, child.len); }), cbor_word(b, "frozen_reply")/' "$T/calls/other.c"; F=calls/other.c ;;
*) echo "unknown: $1"; exit 1 ;;
esac
! cmp -s $F "$T/$F" || { echo "the mistake was not put in"; exit 1; }
FC_BUILD=${FC_BUILD:-$PWD/build} LAB_BIN=$PWD/build/lab/planted-$1 "$T/lab/build.sh"
rm -rf "$T"
