#!/usr/bin/env bash
# run.sh [ROUNDS]: the same C counter behind the wall and in Wasmtime, one after the other in each round. Not a part of any check:
# it downloads Wasmtime's C library (v52.0.1, 30 MB) into build/wasmtime and installs nothing. After ./build.sh and tests/computer/build.sh.
set -euo pipefail
cd "$(dirname "$0")/../../.."
H=tests/computer/wasm W=build/wasmtime D=build/computer
if [ ! -e $W/lib/libwasmtime.a ]; then
    mkdir -p $W
    curl -fsSL --retry 2 https://github.com/bytecodealliance/wasmtime/releases/download/v52.0.1/wasmtime-v52.0.1-aarch64-macos-c-api.tar.xz -o $W/lib.tar.xz
    echo "225fea0c00601820a3e6a61a6cc1ad7556c48c4aaab18058901470aaf2524fbf  $W/lib.tar.xz" | shasum -a 256 -c - >/dev/null
    tar xf $W/lib.tar.xz -C $W --strip-components=1 && rm $W/lib.tar.xz
fi
C="-O3 -ffreestanding -fno-stack-protector -fno-sanitize=all -w"
zig cc -target wasm32-freestanding $C -nostdlib -c $H/counter.c -o $D/counter-wasm.o
# 320 KiB of memory, about what the computer has with its 272
wasm-ld --no-entry --export=run --export-memory --allow-undefined --initial-memory=327680 --max-memory=327680 -z stack-size=16384 $D/counter-wasm.o -o $D/counter.wasm
clang -O3 -mcpu=native -w -I$W/include $H/wasmtime.c $W/lib/libwasmtime.a -framework Security -framework CoreFoundation -o build/bin/wasmtime-counter
zig cc -target aarch64-freestanding-none $C -c $H/counter.c -o $D/counter-wall.o
ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 --gc-sections build/obj/boot.o build/obj/kernel.o $D/counter-wall.o -o $D/counter-c.elf
"$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)" $D/counter-c.elf | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > $D/counter-c.elf.map
for i in $(seq "${1:-5}"); do
    echo "load $(sysctl -n vm.loadavg | awk '{print $2}')"
    echo "  wall, the counter in C:       $(build/bin/cost increment $D/counter-c.elf 10000)"
    echo "  Wasmtime, the counter in C:   $(build/bin/wasmtime-counter $D/counter.wasm 10000)"
    echo "  wall, the counter in Blood:   $(build/bin/cost increment $D/waiter.elf 10000)"
done
