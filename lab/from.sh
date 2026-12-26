# For lab/planned.sh and lab/rollback.sh: servers and the program from other commits than this checkout. Sourced, with D (this checkout), S (where the servers go), X (a folder for a commit's files) set.
#   on a Mac:             FC_BUILD=folder/with/the/kit
#   on Linux for ARM64:   RIVET=librivetkit_ffi.a [RIVET_H=rivetkit.h]. The program runs behind the process wall, which is a test wall
# Without a Git folder, build/COMMIT.tar (git archive COMMIT) takes its place.
[ "$(uname -s)" = Linux ] && LINUX=1 || LINUX=
: "${FC_BUILD:=$D/build}"; export FC_BUILD; mkdir -p "$S"
source_() { if [ -e "$D/build/$1.tar" ]; then cat "$D/build/$1.tar"; else git -C "$D" archive "$1"; fi; }
take() {    # the files of a commit, with this checkout's lab
    rm -rf "$X"; mkdir -p "$X"; source_ "$1" | tar -x -C "$X"; cp -R "$D/lab/." "$X/lab/"; cd "$X"; mkdir -p build/lab/obj
    [ -n "$LINUX" ] || return 0
    cp -R "$D/tools/server/." tools/server/    # its copy of the sources has no tests/everypoint; `standin` needs it
    python3 - <<'Q'
f = "tools/server/build.sh"; s = open(f).read(); a = "R=$T/runner\n"; assert s.count(a) == 1
open(f, "w").write(s.replace(a, a + 'mkdir -p "$T/tests/everypoint"; cp tests/everypoint/planned.[ch] "$T/tests/everypoint/" 2>/dev/null || true\n'))
Q
}
make_() {    # name
    if grep -qs RESTS runner/ahead.h && [[ "${LAB_FLAGS:-}" != *LAB_JOIN_WAIT* ]]; then LAB_FLAGS="${LAB_FLAGS:-} -DLAB_JOIN_WAIT"; export LAB_FLAGS; fi
    if [ -n "$LINUX" ]; then LAB=1 CC="clang ${LAB_FLAGS:-}" OUT=$S/$1 tools/server/build.sh; else LAB_BIN=$S/$1 lab/build.sh; fi
}
later_() {    # what a planned call of the test program does: write, wait 3 s, write
python3 - <<'Q'
f = "tests/everypoint/guest.c"; s = open(f).read(); a = '} else if (is(act, alen, "wait")) {'; assert s.count(a) == 1    # what a planned call does: write, wait, write
open(f, "w").write(s.replace(a, '} else if (is(act, alen, "wait") || is(act, alen, "later")) {').replace("        note(\"before\", 0);\n        if (wait_(v * 1000000))\n            note_error();\n        note(\"after\", 0);", "        note(\"before\", 0);\n        if (wait_((*act == 'l' ? 3000 : v) * 1000000))\n            note_error();\n        note(\"after\", 0);"))
assert open(f).read().count("*act == 'l' ? 3000") == 1
Q
}
probe() {    # the test program of the taken commit
    local T=build/lab/obj F="-target aarch64-freestanding-none -O2 -ffreestanding -fno-stack-protector -fno-sanitize=all -w" NM
    if [ -n "$LINUX" ]; then
        clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w -DBUILD=1 -c tests/everypoint/guest.c -o $T/guest1.o
        HEAP=0x60000 tools/server/image.sh $T/guest1.o "$S/probe.elf"; return
    fi
    zig cc $F -c runner/kernel.c -o $T/kernel.o; zig cc -target aarch64-freestanding-none -c runner/boot.S -o $T/boot.o; zig cc $F -DBUILD=1 -c tests/everypoint/guest.c -o $T/guest1.o
    ld.lld -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x60000 --gc-sections $T/boot.o $T/kernel.o $T/guest1.o -o "$S/probe.elf"
    NM=$(command -v llvm-nm || ls /opt/homebrew/opt/llvm*/bin/llvm-nm | head -1)
    "$NM" "$S/probe.elf" | awk '$3=="__rw"{b=$1}$3=="__ram_end"{c=$1}END{print "40200000",b,c}' > "$S/probe.elf.map"
}
