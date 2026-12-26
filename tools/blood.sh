#!/usr/bin/env bash
# Install in the checkout, or run one command with this checkout's compiler and verify package.
set -euo pipefail
version=0.0.23
root=$(cd "$(dirname "$0")/.." && pwd)/build/blood-$version
home=$root/home
bin=$home/.blood/bin
verify=$root/pkg/verify
# Blood 0.0.23 refuses a cache inside a git checkout. This one is kept apart from any other Blood. FROZEN_BLOOD_CACHE=folder names another place,
# and it is exported, because HOME is another one for whatever runs under this script.
export FROZEN_BLOOD_CACHE=${FROZEN_BLOOD_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/frozen-calls/blood-$version}
if [[ ${1:-} == install ]]; then
    case "$(uname -s)-$(uname -m)" in
        Darwin-arm64) platform=macos-arm64; digest=f211878a859e2c230a952092a10b07979783afc18d68ab321f4ea927c3e34355 ;;
        Linux-aarch64) platform=linux-arm64; digest=d91624e00ac7560d213b17b6e0e44bd147710971a15a4fbd6985bf6efb506d7e ;;
        *) echo "This installer supports Apple Silicon and Linux ARM64." >&2; exit 2 ;;
    esac
    if [[ ! -e $root ]]; then
        mkdir -p "$(dirname "$root")"
        stage=$(mktemp -d "$root.tmp.XXXXXX")
        trap 'rm -rf "$stage"' EXIT
        url=https://github.com/anomalyco/blood/releases/download/v$version
        curl -fsSL "$url/blood-$version-$platform.tar.gz" -o "$stage/release.tgz"
        (cd "$stage" && echo "$digest  release.tgz" | shasum -a 256 -c -)
        mkdir -p "$stage/home/.blood/bin" "$stage/home/.blood/toolchains/v$version"
        tar xzf "$stage/release.tgz" -C "$stage/home/.blood/toolchains/v$version"
        rm "$stage/release.tgz"
        ln -s "toolchains/v$version" "$stage/home/.blood/default"
        ln -s ../default/blood "$stage/home/.blood/bin/blood"
        # The binary archive omits the model checker. Take it from the same release.
        rev=f3fc22cb0beab5bef698feaf274a7d472deb61af
        curl -fsSL "https://codeload.github.com/anomalyco/blood/tar.gz/$rev" |
            tar xz -C "$stage" --strip-components=1 "blood-$rev/pkg/verify"
        test -f "$stage/pkg/verify/package.blood"
        mv "$stage" "$root"
    fi
    set -- blood --version
fi
if [[ ! -x $bin/blood || ! -f $verify/package.blood ]]; then
    echo "Run tools/blood.sh install first." >&2
    exit 2
fi
export HOME=$home PATH="$bin:$PATH" BLOOD_TOOLCHAIN=local BLOOD_TOOLCHAIN_AUTO=0
mkdir -p "$FROZEN_BLOOD_CACHE"
export BLOOD_CACHE_DIR=$FROZEN_BLOOD_CACHE BLOOD_VERIFY=$verify
unset BLOOD_DB BLOOD_TOOLCHAIN_ACTIVE BLOOD_STD_STORE
case "$("$bin/blood" --version)" in
    "blood $version "*) ;;
    *) echo "Expected Blood $version in $bin" >&2; exit 2 ;;
esac
if [[ $# == 0 ]]; then echo "Usage: tools/blood.sh install | COMMAND [ARGS...]" >&2; exit 2; fi
exec "$@"
