#!/usr/bin/env bash
# For Blood 0.0.23, run tools/blood.sh install in this checkout.
# Downloads Rivet's Blood kit at the commit this was tested with, applies our small patch and builds Rivet's library.
# RIVETKIT_FFI=/path/to/librivetkit_ffi.a uses a library you already built and skips the long Rust build.
set -euo pipefail
cd "$(dirname "$0")"
COMMIT=cfa0e60b71921307729c703831f0da8b7ac1b2f0
R=build/rivet
if [ -e "$R/.patched" ]; then
    if ! git -C "$R" apply --reverse --check "$PWD/patches/rivet-kit.patch" 2>/dev/null; then
        echo "This kit predates Blood 0.0.23 or has local edits. Keep it and use a fresh checkout for this build." >&2
        exit 2
    fi
else
    rm -rf "$R"; mkdir -p "$R"
    git -C "$R" init -q
    git -C "$R" fetch -q --depth 1 https://github.com/rivet-dev/rivet.git "$COMMIT"
    git -C "$R" checkout -q FETCH_HEAD
    git -C "$R" apply "$PWD/patches/rivet-kit.patch"
    touch "$R/.patched"
fi
LIB=$R/rivetkit-blood/rivet/lib/librivetkit_ffi.a
mkdir -p "$(dirname "$LIB")"
if [ -n "${RIVETKIT_FFI:-}" ]; then
    cp "$RIVETKIT_FFI" "$LIB"
elif [ ! -e "$LIB" ]; then
    (cd "$R" && cargo build --release -p rivetkit-ffi)
    cp "$R/target/release/librivetkit_ffi.a" "$LIB"
fi
echo "Ready for Blood 0.0.23. Run tools/blood.sh ./build.sh after tools/blood.sh install."
