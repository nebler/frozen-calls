#!/usr/bin/env bash
# everypoint.sh LIB.a: what tests/everypoint/build.sh builds on a Mac, for Linux: the images waiter (from Blood's library
# LIB.a) and probe (three builds), the server against the stand-in, the same with the address checker, and the tests of rows and steps.
set -euo pipefail
LIB=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); cd "$(dirname "$0")/../.."; mkdir -p build/images build/bin
P=tests/conformance/pretend-apple; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
FREE="clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w"
tools/server/image.sh "$LIB" build/images/waiter.elf
[ ! -e build/obj/waiter-small.a ] || HEAP=0x8000 tools/server/image.sh build/obj/waiter-small.a build/images/waiter-small.elf
while read -r build heap name; do # three builds of one test actor
    $FREE -DBUILD=$build -c tests/everypoint/guest.c -o "$T/guest$build.o"; HEAP=$heap tools/server/image.sh "$T/guest$build.o" build/images/$name.elf
done <<<$'1 0x60000 probe\n2 0x60000 probe-b\n3 0x80000 probe-c'
for build in 1 2; do $FREE -DTURNS=1 -DBUILD=$build -c tests/everypoint/guest.c -o "$T/turns$build.o"; done # and two whose actions take turns (turns.py)
HEAP=0x60000 tools/server/image.sh "$T/turns1.o" build/images/probe-turns.elf; HEAP=0x60000 tools/server/image.sh "$T/turns2.o" build/images/probe-turns-b.elf
# Two programs whose waits a compiler has split. They are not in this repository (docs/frames.md).
FRAME_PROGRAM=${FRAME_PROGRAM:-private/frames} ORDER_PROGRAM=${ORDER_PROGRAM:-private/order7}; rm -f build/images/{split,order}*.elf*
if [ -e "$FRAME_PROGRAM/sum.ll" ]; then
    while read -r build code name; do
        $FREE -DBUILD=$build -DSPLIT -Itests/everypoint -I"$FRAME_PROGRAM" -c tests/everypoint/guest.c -o "$T/split$build.o"; $FREE -c "$FRAME_PROGRAM/$code.ll" -o "$T/$code.o"
        ld.lld -r "$T/split$build.o" "$T/$code.o" -o "$T/both.o"; HEAP=0x60000 tools/server/image.sh "$T/both.o" build/images/$name.elf
    done <<<$'1 sum split\n2 sum-b split-b'
else echo "no frame program: the tests of frames will be skipped"; fi
if [ -e "$ORDER_PROGRAM/waiter.a" ]; then # an actor in Blood, whose `order` is a frame while it waits
    $FREE -c "$ORDER_PROGRAM/bridge.c" -o "$T/bridge.o"; cp "$ORDER_PROGRAM/waiter.a" "$T/order.a"; ar r "$T/order.a" "$T/bridge.o"; tools/server/image.sh "$T/order.a" build/images/order.elf
else echo "no Blood actor with frames: its tests will be skipped"; fi
tools/server/header.sh # before the jobs below, which all need it
tools/server/build.sh &
CC="gcc -g -fsanitize=address" OUT=build/bin/everypoint-checked tools/server/build.sh &
gcc -O1 -w -Irunner tests/everypoint/steptest.c runner/step.c -o build/bin/steptest
gcc -w -g -fsanitize=address,undefined -Irunner -Ibuild/include tests/everypoint/queuetest.c runner/queue.c -o build/bin/queuetest
gcc -w -g -std=gnu11 -D_GNU_SOURCE -fsanitize=address,undefined -Irunner -Ibuild/include -Itools/server/include tests/everypoint/querytest.c runner/query.c \
    "$(ls /usr/lib/*/libsqlite3.so /usr/lib/*/libsqlite3.so.0 2>/dev/null | head -1)" -o build/bin/querytest
G="gcc -O1 -g -w -std=gnu11 -D_GNU_SOURCE -fsanitize=address,undefined"
$G -I$P -c $P/pretend.c -o "$T/pretend.o"
$G -I$P -Irunner -Ibuild/include tests/everypoint/rowtest.c runner/wall.c runner/row.c runner/seal.c runner/walls/sha256.c "$T/pretend.o" -pthread -o build/bin/rowtest
$G -I$P -Irunner -Ibuild/include tests/everypoint/exampletest.c runner/queue.c runner/wall.c runner/codec.c "$T/pretend.o" -pthread -o build/bin/exampletest
for j in $(jobs -p); do wait "$j"; done
echo "built the tests"
