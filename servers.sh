#!/usr/bin/env bash
# usage: servers.sh NAME... : runs build/bin/NAME in a pool of the same name and starts it again whenever it stops.
# "one" and "durable" are build/bin/server without and with saved calls. Ctrl+C stops everything.
cd "$(dirname "$0")"; ulimit -c 0; mkdir -p build/logs
export RIVET_ENDPOINT=http://127.0.0.1:6420 RIVET_TOKEN=default
stop() { trap - EXIT INT TERM; for j in $(jobs -p); do c=$(pgrep -P "$j"); kill "$j" $c 2>/dev/null; k="$k $c"; done; sleep 2; kill -9 $k 2>/dev/null; exit; }
trap stop EXIT INT TERM
for p in "$@"; do
    (while true; do
        case $p in
            one) RIVET_POOL=$p ./build/bin/server ;;
            durable) DURABLE=1 RIVET_POOL=$p ./build/bin/server ;;
            *) RIVET_POOL=$p "./build/bin/$p" ;;
        esac
        echo "== $p stopped with $?"; sleep 0.2
    done >> "build/logs/$p.log" 2>&1) &
done
wait
