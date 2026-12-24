#!/usr/bin/env bash
# everypoint.sh LIB.a: what tests/everypoint/build.sh builds on a Mac, for Linux: the images waiter (from Blood's library
# LIB.a) and probe, the server against the stand-in, the same with the address checker, and the tests of rows and steps.
set -euo pipefail
LIB=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); cd "$(dirname "$0")/../.."; mkdir -p build/images build/bin
P=tests/conformance/pretend-apple; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
FREE="clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w"
tools/server/image.sh "$LIB" build/images/waiter.elf
$FREE -c tests/everypoint/guest.c -o "$T/guest.o"; HEAP=0x60000 tools/server/image.sh "$T/guest.o" build/images/probe.elf
tools/server/header.sh # before the jobs below, which all need it
tools/server/build.sh &
CC="gcc -g -fsanitize=address" OUT=build/bin/everypoint-checked tools/server/build.sh &
gcc -O1 -w -Irunner tests/everypoint/steptest.c runner/step.c -o build/bin/steptest
gcc -w -g -fsanitize=address,undefined -Irunner -Ibuild/include tests/everypoint/queuetest.c runner/queue.c -o build/bin/queuetest
G="gcc -O1 -g -w -std=gnu11 -D_GNU_SOURCE -fsanitize=address,undefined"
$G -I$P -c $P/pretend.c -o "$T/pretend.o"
$G -I$P -Irunner -Ibuild/include tests/everypoint/rowtest.c runner/wall.c runner/row.c "$T/pretend.o" -pthread -o build/bin/rowtest
for j in $(jobs -p); do wait "$j"; done
echo "built the tests"
