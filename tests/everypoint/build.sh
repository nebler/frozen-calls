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
rm -f build/obj/{boot,kernel,guest*}.o build/bin/{everypoint,everypoint-checked,rowtest,steptest,queuetest}
FREE="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
image() { # NAME HEAP OBJECT
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=$2 --gc-sections build/obj/boot.o build/obj/kernel.o "$3" -o "build/images/$1.elf"
    "$NM" "build/images/$1.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "build/images/$1.elf.map"
}
mac() { # NAME FLAGS... : a program with the right to start computers
    local name=$1; shift
    clang -w "$@" -Irunner -I"$KIT" -lsqlite3 -framework Hypervisor -o "build/bin/$name"
    codesign -s - --entitlements runner/ent.plist -f "build/bin/$name" 2>/dev/null
}
zig cc $FREE -c runner/kernel.c -o build/obj/kernel.o &
zig cc $FREE -c runner/boot.S -o build/obj/boot.o &
for b in 1 2 3; do zig cc $FREE -DBUILD=$b -c tests/everypoint/guest.c -o build/obj/guest$b.o & done
wait
image probe 0x60000 build/obj/guest1.o   # build A of the test actor
image probe-b 0x60000 build/obj/guest2.o # the same actor, two deploys later: other local variables, other replies
image probe-c 0x80000 build/obj/guest3.o # and with more memory
# The actors are only linked again here. Compiling them is the work of build.sh in the root.
[ ! -e build/obj/waiter.a ] || image waiter 0x20000 build/obj/waiter.a
for o in boot kernel guest1 guest2 guest3; do [ -e build/obj/$o.o ]; done
# The real server, all of it; only its clock and Rivet are stand-ins. wall.c keeps the real clock, for its turns.
mac everypoint -O2 -Dserver_time=sim_clock tests/everypoint/rivet.c $(cat runner/server.files) &
mac everypoint-checked -O1 -g -fsanitize=address -Dserver_time=sim_clock tests/everypoint/rivet.c $(cat runner/server.files) &
clang -w -Irunner tests/everypoint/steptest.c runner/step.c -o build/bin/steptest &
clang -w -g -fsanitize=address,undefined -Irunner -I"$KIT" tests/everypoint/queuetest.c runner/queue.c -o build/bin/queuetest &
mac rowtest -O1 -g -fsanitize=address,undefined tests/everypoint/rowtest.c runner/wall.c runner/row.c &
wait
[ -e build/bin/everypoint ] && [ -e build/bin/everypoint-checked ] && [ -e build/bin/rowtest ]
