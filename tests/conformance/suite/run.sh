#!/usr/bin/env bash
# run.sh [lies [NAME...] | kept ROWS_DIR | speed [N]]: the conformance suite against this system's wall. PRETEND=1 on Linux: the Mac's wall on a pretend
# hypervisor. `lies`: against a wall that lies about one thing at a time; every lie must be noticed.
# `speed`: what entering and leaving the wall costs (speed.c); no test.
# RUNNER: where kernel.c, boot.S and link.ld are (default: runner/). KEEP=DIR keeps the guest program there.
set -euo pipefail
cd "$(dirname "$0")/../../.."
R=${RUNNER:-runner}; S=tests/conformance/suite; OUT=$(mktemp -d); trap 'rm -rf "$OUT"' EXIT
FREE="--target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w"
for f in $R/kernel.c $R/boot.S $S/guest.c $S/regs.S; do clang $FREE -c $f -o "$OUT/$(basename $f).o"; done
ld.lld --build-id=none -T $R/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x40000 "$OUT"/{boot.S,kernel.c,guest.c,regs.S}.o -o "$OUT/guest.elf"
[ -z "${KEEP:-}" ] || cp "$OUT/guest.elf" "$KEEP/"
CC="clang -std=gnu11 -O2 -Wall -Wextra -D_GNU_SOURCE"; W=runner/walls
COMMON="$S/suite.c $W/core.c $W/image.c $W/row.c $W/sha256.c"
sign() { :; }
case ${PRETEND:+pretend-}$(uname -s)-$(uname -m) in
Linux-aarch64) M=$W/process.c; L=-pthread ;;
pretend-Linux-aarch64) M=$W/apple.c; L="tests/conformance/pretend-apple/pretend.c -Itests/conformance/pretend-apple -pthread" ;;
Darwin-arm64) M=$W/apple.c; L="-framework Hypervisor"; sign() { codesign -s - --entitlements runner/ent.plist -f "$1" 2>/dev/null; } ;;
*) echo "no wall for this system"; exit 1 ;;
esac
real() { $CC -Dmachine=real_machine ${L##*.c} -c $M -o "$OUT/real.o" 2>/dev/null || $CC -Dmachine=real_machine -Itests/conformance/pretend-apple -c $M -o "$OUT/real.o"; }
if [ "${1:-}" = speed ]; then
    real; $CC $S/speed.c ${COMMON#* } "$OUT/real.o" $L -o "$OUT/speed"; sign "$OUT/speed"; "$OUT/speed" "$OUT/guest.elf" ${2:-}; exit
fi
if [ "${1:-}" != lies ]; then # with `kept`: continue the rows that were saved long ago, with the program kept beside them
    $CC $COMMON $M $L -o "$OUT/suite"; sign "$OUT/suite"
    if [ "${1:-}" = kept ] || [ "${1:-}" = keep ]; then "$OUT/suite" "$2/guest.elf" "$1" "$2"; else "$OUT/suite" "$OUT/guest.elf"; fi
    exit
fi
real
$CC $COMMON $S/liar.c "$OUT/real.o" $L -o "$OUT/suite"; sign "$OUT/suite"
# A wall that does not hear a kick. The process wall still stops at the next tick of its child's own clock: nothing to notice there.
[ $M = $W/process.c ] && DEAF= || DEAF=deaf
bad=0
"$OUT/suite" "$OUT/guest.elf" > "$OUT/log" || { echo "FAIL: without a lie"; cat "$OUT/log"; exit 1; }
# Only the case that breaks the machine from outside sees how its failure is told. Where that case cannot run, nobody can notice these two.
UNSEEN=" "; ! grep -q "not tested here: this machine cannot be broken from outside" "$OUT/log" || UNSEEN=" host-is-fault host-is-done "
shift
[ $# -gt 0 ] || set -- x28 v9 v31-high fpcr flags thread memory leftover no-turns door fault-is-done fault-is-host host-is-fault host-is-done free-computing wrong-unit asks-for-done answer record-lost record-wrong late-lost other-name refusal-is-fault reason-lost reason-is-other $DEAF
for lie in "$@"; do
    if [[ $UNSEEN = *" $lie "* ]]; then echo "--   lie $lie: not testable here, this machine cannot be broken from outside"; continue; fi
    if LIE=$lie "$OUT/suite" "$OUT/guest.elf" > "$OUT/log" 2>&1; then echo "FAIL: nobody noticed the lie $lie"; bad=1
    else echo "ok   lie $lie noticed by $(grep -c ^FAIL "$OUT/log"): $(grep ^FAIL "$OUT/log" | head -2 | cut -c6-60 | tr '\n' ',')"; [ -z "${SHOW:-}" ] || cat "$OUT/log"; fi
done
exit $bad
