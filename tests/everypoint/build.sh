#!/usr/bin/env bash
# Builds what tests/everypoint needs, in seconds: no Blood, no Rust. Needs Rivet's C header, and either
# build/obj/waiter.a (left there by build.sh) or build/images/waiter.elf.
# KIT names the folder that holds rivetkit.h, if it is not where setup.sh puts it.
set -euo pipefail
cd "$(dirname "$0")/../.."
KIT=${KIT:-build/rivet/rivetkit-blood/rivet/native}
[ -e "$KIT/rivetkit.h" ] || { echo "no rivetkit.h in $KIT"; exit 1; }
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
mkdir -p build/bin build/obj build/images
rm -f build/obj/{boot,kernel,guest*,sum*,bridge}.o build/bin/{everypoint,everypoint-checked,rowtest,steptest,queuetest,querytest,exampletest,memorytest}
FREE="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
image() { # NAME HEAP OBJECT...
    local name=$1 heap=$2; shift 2
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=$heap --gc-sections build/obj/boot.o build/obj/kernel.o "$@" -o "build/images/$name.elf"
    "$NM" "build/images/$name.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "build/images/$name.elf.map"
}
mac() { # NAME FLAGS... : a program with the right to start computers
    local name=$1; shift
    clang -w "$@" -Irunner -I"$KIT" -lsqlite3 -framework Hypervisor -o "build/bin/$name"
    codesign -s - --entitlements runner/ent.plist -f "build/bin/$name" 2>/dev/null
}
zig cc $FREE $([ "${GIVE_BACK:-0}" = 0 ] || echo -DGIVE_BACK) -c runner/kernel.c -o build/obj/kernel.o &
zig cc $FREE -c runner/boot.S -o build/obj/boot.o &
for b in 1 2 3; do zig cc $FREE -DBUILD=$b -c tests/everypoint/guest.c -o build/obj/guest$b.o & done
for b in 1 2; do zig cc $FREE -DBUILD=$b -DTURNS=1 -c tests/everypoint/guest.c -o build/obj/guest-turns$b.o & done
zig cc $FREE -DTURNS=1 -DACTION_MS=4000 -c tests/everypoint/guest.c -o build/obj/guest-turns3.o &
# The tests of frames need a function that a compiler has split at its wait, in two builds with another layout. It is not in
# this repository (docs/frames.md).
FRAME_PROGRAM=${FRAME_PROGRAM:-private/frames}
rm -f build/images/{split,order}*.elf*
splits=
if [ -e "$FRAME_PROGRAM/sum.ll" ]; then
    splits="guest-split1 guest-split2 sum1 sum2"
    for b in 1 2; do zig cc $FREE -DBUILD=$b -DSPLIT -Itests/everypoint -I"$FRAME_PROGRAM" -c tests/everypoint/guest.c -o build/obj/guest-split$b.o & done
    zig cc $FREE -c "$FRAME_PROGRAM/sum.ll" -o build/obj/sum1.o &
    zig cc $FREE -c "$FRAME_PROGRAM/sum-b.ll" -o build/obj/sum2.o &
else echo "no frame program: the tests of frames will be skipped"; fi
# And an actor written in Blood, whose method `order` is a frame while it waits and memory at its other stops.
ORDER_PROGRAM=${ORDER_PROGRAM:-private/order7}
order=
if [ -e "$ORDER_PROGRAM/waiter.a" ]; then
    order=bridge
    zig cc $FREE -c "$ORDER_PROGRAM/bridge.c" -o build/obj/bridge.o &
else echo "no Blood actor with frames: its tests will be skipped"; fi
wait
rm -f build/images/gives-back; [ "${GIVE_BACK:-0}" = 0 ] || touch build/images/gives-back # for faults.py: what the waiters below are
image probe 0x60000 build/obj/guest1.o   # build A of the test actor
image probe-b 0x60000 build/obj/guest2.o # the same actor, two deploys later: other local variables, other replies
image probe-c 0x80000 build/obj/guest3.o # and with more memory
image probe-turns 0x60000 build/obj/guest-turns1.o   # A and B again, as actors whose actions take turns (turns.py)
image probe-turns-b 0x60000 build/obj/guest-turns2.o
image probe-turns-short 0x60000 build/obj/guest-turns3.o # and with 4 s for each action (turns_engine.py)
if [ "$splits" ]; then
    image split 0x60000 build/obj/guest-split1.o build/obj/sum1.o
    image split-b 0x60000 build/obj/guest-split2.o build/obj/sum2.o
fi
[ ! "$order" ] || image order 0x20000 build/obj/bridge.o "$ORDER_PROGRAM/waiter.a"
# The actors are only linked again here. Compiling them is the work of build.sh in the root.
for n in waiter waiter-small nosy nosy-planted; do [ ! -e build/obj/$n.a ] || image $n "$(cat build/obj/$n.heap 2>/dev/null || echo 0x20000)" build/obj/$n.a; done # nosy: tests/everypoint/nosy.sh
[ ! -e build/obj/looper.a ] || tests/everypoint/looper.sh link # tests/everypoint/memory.py
for o in boot kernel guest1 guest2 guest3 $splits $order; do [ -e build/obj/$o.o ]; done
# The real server, all of it; only its clock and Rivet are stand-ins. wall.c keeps the real clock, for its turns.
PLANNED='-DPLANNED="../tests/everypoint/planned.h"'
NOTE=-DNOTE_MS=100 # a server says every 60 s that its program runs, and no life lasts that long here
mac everypoint -O2 $NOTE -DALARM_STORED "$PLANNED" -Dserver_time=sim_clock tests/everypoint/rivet.c tests/everypoint/planned.c $(cat runner/server.files) &
mac everypoint-checked -O1 -g -fsanitize=address $NOTE -DALARM_STORED "$PLANNED" -Dserver_time=sim_clock tests/everypoint/rivet.c tests/everypoint/planned.c $(cat runner/server.files) &
clang -w -Irunner tests/everypoint/steptest.c runner/step.c -o build/bin/steptest &
clang -w -g -fsanitize=address,undefined -Irunner -I"$KIT" tests/everypoint/queuetest.c runner/queue.c -o build/bin/queuetest &
clang -w -g -fsanitize=address,undefined -Irunner -I"$KIT" tests/everypoint/querytest.c runner/query.c -lsqlite3 -o build/bin/querytest &
clang -w -O2 -g -fsanitize=address,undefined tests/everypoint/memorytest.c -o build/bin/memorytest &
mac exampletest -O1 -g -fsanitize=address,undefined tests/everypoint/exampletest.c runner/queue.c runner/wall.c runner/codec.c &
mac rowtest -O1 -g -fsanitize=address,undefined tests/everypoint/rowtest.c runner/wall.c runner/row.c runner/seal.c runner/walls/sha256.c &
wait
[ -e build/bin/everypoint ] && [ -e build/bin/everypoint-checked ] && [ -e build/bin/rowtest ] && [ -e build/bin/exampletest ] && [ -e build/bin/querytest ] && [ -e build/bin/memorytest ]
