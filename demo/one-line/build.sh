#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS=2
ulimit -c 0
B=$PWD/build/line
mkdir -p "$B/inside"
rsync -a --exclude .blood --exclude /rivet/lib "${FC_BUILD:-build}/inside/" "$B/inside/"
cp demo/one-line/waiter.blood "$B/inside/wall/waiter/"
cp demo/one-line/package.blood "$B/inside/wall/waiter/"
(cd "$B/inside" && blood build waiter-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$B/line.a")
if [[ $(uname -s) == Linux ]]; then
    tools/server/image.sh "$B/line.a" "$B/line.elf"
else
zig cc -target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w -c runner/kernel.c -o "$B/kernel.o"
zig cc -target aarch64-freestanding-none -c runner/boot.S -o "$B/boot.o"
ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 --gc-sections "$B/boot.o" "$B/kernel.o" "$B/line.a" -o "$B/line.elf"
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
"$NM" "$B/line.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$B/line.elf.map"
fi
# The lab normally copies the CBOR payload into a short debug buffer.
# Use the same digest-only recorder as Still here, and report confirmed ink.
python3 - <<'PY'
from pathlib import Path
src = Path("lab/shim.c").read_text()
old = "hex(i->args, sizeof i->args, p, n);"
assert src.count(old)==1
src=src.replace(old, """
        unsigned char digest[35] = {0x81, 0x58, 32};
        sha256(p, n, digest + 3);
        hex(i->args, sizeof i->args, (const char *)digest, sizeof digest);""")
# Only expose the three bound integers. Notify the viewer before a planted kill.
hook='reach("after_commit", k->a, k);'
assert src.count(hook)==1
src=src.replace(hook,r'''
            long long n,x,y;
            if (sscanf(k->value, "%lld|%lld|%lld", &n,&x,&y)==3)
                say("ink", k->a, k, "\"point\":[%lld,%lld,%lld]", n,x,y);
            '''+hook)
Path("build/line/shim.c").write_text("#include \"walls/sha256.h\"\n"+src)
PY
if [[ $(uname -s) == Linux ]]; then
    SHIM="$B/shim.c" LAB=1 OUT="$B/server" tools/server/build.sh
    cp demo/one-line/image_linux.py "$B/image"
    chmod 755 "$B/image"
else
sed 's|lab/shim.c|build/line/shim.c|g; /^cd /d' lab/build.sh | LAB_BIN="$B/server" bash
clang -O2 demo/still-here/image.c -framework CoreGraphics -framework CoreFoundation -framework ImageIO -o "$B/image"
fi
