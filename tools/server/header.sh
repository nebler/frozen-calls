#!/usr/bin/env bash
# Puts Rivet's C header into build/include: one public file of its kit, at the commit setup.sh uses, or the kit's own.
set -euo pipefail
cd "$(dirname "$0")/../.."; mkdir -p build/include
H=build/include/rivetkit.h; K=build/rivet/rivetkit-blood/rivet/native/rivetkit.h
[ ! -e "$K" ] || cp "$K" $H
[ -e $H ] || curl -sSfL --max-time 60 -o $H "https://raw.githubusercontent.com/rivet-dev/rivet/$(sed -n 's/^COMMIT=//p' setup.sh)/rivetkit-blood/rivet/native/rivetkit.h"
echo "5b916432c0ef1a3c2ab708a8d3d4ee707302b6e00366519e7718b9ac9103a48f  $H" | shasum -a 256 -c - >/dev/null || { echo "rivetkit.h is not the expected file"; exit 1; }
