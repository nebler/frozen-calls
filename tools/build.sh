#!/usr/bin/env bash
# Builds the tools for this system's wall into OUT (default build/machines). Needs only clang.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${OUT:-build/machines}; mkdir -p "$OUT"
CC="clang -std=gnu11 -O2 -Wall -Wextra -D_GNU_SOURCE"
COMMON="runner/walls/core.c runner/walls/image.c runner/walls/row.c runner/walls/sha256.c"
# PRETEND=1 builds the Mac's wall against a pretend hypervisor, on Linux, to find mistakes early.
case ${PRETEND:+pretend-}$(uname -s)-$(uname -m) in
Linux-aarch64) WALL="runner/walls/process.c -pthread"; sign() { :; } ;;
pretend-Linux-aarch64) WALL="runner/walls/apple.c tests/conformance/pretend-apple/pretend.c -Itests/conformance/pretend-apple -pthread"; sign() { :; } ;;
Darwin-arm64) WALL="runner/walls/apple.c -framework Hypervisor"; sign() { codesign -s - --entitlements runner/ent.plist -f "$1" 2>/dev/null; } ;;
*) echo "no wall for this system"; exit 1 ;;
esac
$CC tools/move/provider-wall.c $COMMON $WALL -o "$OUT/provider-wall"; sign "$OUT/provider-wall"
$CC tools/move/provider-toy.c -o "$OUT/provider-toy"
# Paused Blood functions need the generated code of one and its layout, see tools/move/FRAMES.md.
[ -z "${FRAME_CODE:-}" ] || tools/move/frame.py build "$FRAME_CODE" "$FRAME_LAYOUT" "$OUT/frames"
$CC tools/row/row.c runner/walls/row.c runner/walls/sha256.c -o "$OUT/row"
echo "built in $OUT"
