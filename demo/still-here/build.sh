#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export PATH="$HOME/.blood/bin:$PATH" BLOOD_JOBS=2
ulimit -c 0
D=demo/still-here
B=$PWD/build/still
mkdir -p "$B/inside"
rsync -a --exclude .blood --exclude /rivet/lib "${FC_BUILD:-build}/inside/" "$B/inside/"
cp "$D/waiter.blood" "$B/inside/wall/waiter/"
(cd "$B/inside" && blood build waiter-inside --release --emit staticlib --target aarch64-unknown-linux-musl -o "$B/dot.a")
zig cc -target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w -c runner/kernel.c -o "$B/kernel.o"
zig cc -target aarch64-freestanding-none -c runner/boot.S -o "$B/boot.o"
ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x20000 --gc-sections "$B/boot.o" "$B/kernel.o" "$B/dot.a" -o "$B/dot.elf"
NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
"$NM" "$B/dot.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$B/dot.elf.map"
# In this private build the journal records only the salted input digest, as CBOR [bytes].
python3 - <<'PY'
from pathlib import Path
src = Path("lab/shim.c").read_text()
old = "hex(i->args, sizeof i->args, p, n);"
assert src.count(old)==1
Path("build/still/shim.c").write_text("#include <CommonCrypto/CommonDigest.h>\n"+src.replace(old, """
        unsigned char digest[35] = {0x81, 0x58, 32};
        CC_SHA256(p, n, digest + 3);
        hex(i->args, sizeof i->args, (const char *)digest, sizeof digest);"""))
PY
sed 's|lab/shim.c|build/still/shim.c|g; /^cd /d' lab/build.sh | LAB_BIN="$B/server" bash
clang -O2 "$D/image.c" -framework CoreGraphics -framework CoreFoundation -framework ImageIO -o "$B/image"
