#!/usr/bin/env bash
# run.sh: the lockdown proof of ../LOCKDOWN-PROOF.md, on Linux for ARM64 with systemd. Then four copies of the wall with one
# harmless hole each, which it must notice. run.sh build: compiles only.
# It is started by root, because only root may make these surroundings here. Root does nothing but compile and ask systemd
# for them: the test itself is an ordinary user from its first instruction and refuses to run if any part is missing.
set -euo pipefail
echo "NOT RUN: corrected after the second reading, not compiled or read since. See ../LOCKDOWN-PROOF.md"; exit 77 # take this out when both are done
cd "$(dirname "$0")/../../.."; L=tests/conformance/lockdown; W=runner/walls/process.c
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "NOT RUN: this wall is for Linux on ARM64"; exit 77; }
# The unknown numbers in calls.h must lie above this kernel's table.
last=$(sed -n 's/^#define __NR_syscalls \([0-9]*\)$/\1/p' /usr/include/asm-generic/unistd.h)
[ -n "$last" ] && [ "$last" -lt 1000 ] || { echo "NOT RUN: the end of the kernel's table of calls is not known"; exit 77; }
T=$(mktemp -d); N=""; trap 'ours && kill "$N"; rm -rf "$T"' EXIT; chmod 755 "$T"
ours() { [ -n "$N" ] && [ "$(cat /proc/$N/comm 2>/dev/null)" = sleep ] && [ "$(awk '{print $4}' /proc/$N/stat 2>/dev/null)" = $$ ]; } # still the helper started here
swap() { # FILE OLD NEW: replaces a text that must be there exactly once
    python3 - "$@" <<'P'
import sys
f, old, new = sys.argv[1:]; s = open(f).read()
if s.count(old) != 1: sys.exit(f"cannot plant: {old[:50]!r} is there {s.count(old)} times")
open(f, "w").write(s.replace(old, new))
P
}
for hole in none errno getpid files memory; do cp $W "$T/$hole.c"; done
# 1. The filter answers with an error instead of ending the child. No call gets through.
swap "$T/errno.c" "SECCOMP_RET_KILL_PROCESS);" "SECCOMP_RET_ERRNO | EPERM);"
# 2. The filter lets one question through: getpid. Everything else ends the child as before.
swap "$T/getpid.c" "struct sock_filter rule = BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS);" \
    "struct sock_filter rule[4] = {BPF_STMT(BPF_LD | BPF_W | BPF_ABS, 0), BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_getpid, 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS)};"
swap "$T/getpid.c" "struct sock_fprog prog = {1," "struct sock_fprog prog = {4,"
swap "$T/getpid.c" ".skip 32" ".skip 48"
# 3. The host's files stay open in the child: its folder, an empty file, and the guest's own memory.
swap "$T/files.c" "    if (syscall(SYS_close_range, 0, ~0u, 0)) _exit(95);" ""
# 4. The host's memory stays mapped in the child, as a copy. The wall's own look at that is off, so that this test has to see it.
swap "$T/memory.c" '"mov x0,#0; mov x1,x19; mov x8,#215; svc #0; cbnz x0,1f\n"' '""'
swap "$T/memory.c" '"mov x0,x20; sub x1,x21,x20; mov x8,#215; svc #0; cbnz x0,1f\n"' '""'
swap "$T/memory.c" "only_the_guest(p, pid) && " ""
for hole in none errno getpid files memory; do
    clang -static-pie -fPIE -O2 -Wall -Wno-unused-function -Irunner/walls -I$L -DWALL="\"$T/$hole.c\"" $L/lockdown.c -o "$T/lockdown-$hole"
done
echo "built the test and four copies with a hole"
[ "${1:-}" != build ] || exit 0
[ "$(id -u)" = 0 ] || { echo "NOT RUN: only root can make the surroundings"; exit 77; }
# A network namespace where nothing is up. It lives as long as this sleeping process.
unshare --net sleep 900 & N=$!
for _ in $(seq 50); do [ "$(readlink /proc/$N/ns/net)" != "$(readlink /proc/self/ns/net)" ] && break; sleep 0.1; done
NS=(); for n in user mnt net pid ipc; do NS+=("$(readlink /proc/self/ns/$n)"); done
# The root the test sees: an empty folder of ours. Every place where systemd mounts something is made in here first, so that
# nothing is ever made in the machine's own root.
mkdir -p "$T"/root/{work,dev,proc,sys,run,tmp,var/tmp}; touch "$T/root/lockdown"
inside() { # PROGRAM: runs it in its surroundings
    ours || { echo "NOT RUN: the helper with the empty network is gone"; return 77; }
    systemd-run --quiet --wait --pipe --collect --service-type=exec \
        -p DynamicUser=yes -p SupplementaryGroups= -p CapabilityBoundingSet= -p AmbientCapabilities= -p NoNewPrivileges=yes \
        -p PrivateUsers=yes -p PrivatePIDs=yes -p PrivateIPC=yes -p PrivateMounts=yes -p NetworkNamespacePath=/proc/$N/ns/net \
        -p RootDirectory="$T/root" -p BindReadOnlyPaths="$1:/lockdown" -p TemporaryFileSystem="/work:size=1M,mode=1777" \
        -p MountAPIVFS=yes -p ProcSubset=pid -p ProtectProc=invisible -p PrivateDevices=yes -p InaccessiblePaths=/dev -p ReadOnlyPaths="/run /sys /tmp /var/tmp" \
        -p LimitAS=1G -p LimitCPU=60 -p LimitNOFILE=64 -p LimitFSIZE=1M -p LimitCORE=1 -p LimitNPROC=64 \
        -p TasksMax=16 -p MemoryMax=256M -p MemorySwapMax=0 -p CPUQuota=100% -p RuntimeMaxSec=60 -p TimeoutStopSec=2 -p KillMode=control-group \
        -p SystemCallArchitectures=native -p RestrictNamespaces=yes -p SystemCallErrorNumber=EPERM \
        -p SystemCallFilter="~@reboot @module @mount @swap @clock @keyring @network-io" \
        -p SystemCallFilter="~bpf perf_event_open unshare setns unlinkat renameat renameat2 sethostname setdomainname acct syslog" \
        -p SystemCallFilter="~userfaultfd io_uring_setup io_uring_enter io_uring_register process_vm_readv process_vm_writev pidfd_send_signal" \
        /lockdown "${NS[@]}" </dev/null 2>&1
}
bad=0
echo "== the wall as it is"; inside "$T/lockdown-none" >"$T/log" && rc=0 || rc=$?; cat "$T/log"
[ $rc = 0 ] || { echo "LOCKDOWN stopped: $rc"; exit $rc; }
tried=$(sed -n 's/^system calls by a guest: \([0-9]*\) tried.*/\1/p' "$T/log")
echo "calls of this kernel that are not tried: about $((last - tried + 8)) of $last"
hole() { # NAME WHAT MUST BE SEEN: exactly these lines with HOLE, and a count of calls that came back
    local got rc=0
    inside "$T/lockdown-$1" >"$T/log" || rc=$?
    got="$(grep -c '^HOLE' "$T/log" || true) $(sed -n 's/^LOCKDOWN.* returned=\([0-9]*\) .*/\1/p' "$T/log")"
    if [ $rc = 1 ] && [ "$got" = "$2" ] && grep -q "^HOLE $3" "$T/log"; then echo "ok   hole $1 noticed: $(grep '^HOLE' "$T/log" | head -1)"
    else echo "BAD  hole $1: exit $rc, holes and calls that came back: $got, expected $2"; cat "$T/log"; bad=1; fi
}
echo "== copies with a hole"
hole errno "1 $tried" "every listed call"
hole getpid "1 1" "every listed call"
hole files "1 0" "the child has no open file"
hole memory "7 0" "the child holds two pieces"
[ $bad = 0 ] && echo "LOCKDOWN PROOF passed" || { echo "LOCKDOWN PROOF failed"; exit 1; }
