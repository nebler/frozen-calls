#!/usr/bin/env bash
# run.sh: a guest that tries on purpose to get out of the Linux process wall (attempts.h), against the wall as it is, and then
# against copies of the wall with a part taken out, where the same attempts must get through and this test must notice.
# What it showed: docs/process-wall.md. `run.sh build` compiles only.
#
# HARMLESS WITHOUT A WALL. Copies with holes really let the guest out, so everything runs in surroundings of its own: an
# ordinary user without rights, a root folder made here, a network with nothing but its own 127.0.0.1, at most 64
# processes, 256 MB, one core and 60 seconds. systemd makes them, and only root may ask it to; root does nothing else but
# compile and take one look at the unchanged wall without any attempt. Without these surroundings nothing is tried (77).
# WORK: where it makes its folder (default: build/).
set -euo pipefail
cd "$(dirname "$0")/../../.."; L=tests/conformance/lockdown; W=runner/walls
[ "$(uname -s)-$(uname -m)" = Linux-aarch64 ] || { echo "NOT RUN: this wall is for Linux on ARM64"; exit 77; }
mkdir -p "${WORK:=build}"; T=$(mktemp -d "$(realpath "$WORK")/lockdown.XXXXXX"); trap 'rm -rf "$T"' EXIT; chmod 755 "$T"
FREE="--target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -mgeneral-regs-only -Wall -Wextra"
clang $FREE -c $L/guest.c -o "$T/guest.o"
ld.lld --build-id=none -T runner/link.ld --defsym=BASE=0x40200000 --defsym=HEAP=0x4000 "$T/guest.o" -o "$T/guest.elf"
HOLES="filter limits both memory code turn"; SEEN="core files unfiltered mapped" # holes that are seen from outside, without any attempt
for h in wall $SEEN $HOLES; do cp $W/process.c "$T/$h.c"; done
swap() { # COPY OLD NEW: replaces a text that must be there exactly once
    python3 - "$T/$1.c" "$2" "$3" <<'P'
import sys
f, old, new = sys.argv[1:]; s = open(f).read()
if s.count(old) != 1: sys.exit(f"cannot plant: {old[:50]!r} is there {s.count(old)} times")
open(f, "w").write(s.replace(old, new))
P
}
CHECK="only_the_guest(p, pid) && "
# 1. The filter lets every call through. The second layer is alone.
for h in filter limits both; do swap $h "SECCOMP_RET_KILL_PROCESS);" "SECCOMP_RET_ALLOW);"; done
# 2. As 1, and without the limits: what is left are the rights, Landlock and "no memory becomes code".
# 3. As 1, and without the whole second layer: nothing holds a system call any more.
for h in limits both; do swap $h "    limits(p->all);" ""; done
swap both "    layers();" ""; swap both "    no_way_out();" ""; swap both "    prctl(PR_SET_MDWE, PR_MDWE_REFUSE_EXEC_GAIN, 0, 0, 0);" ""
# 4. The host's memory stays in the child, as a copy. The wall's own look at that is off, so that this test has to see it.
swap memory '"mov x0,#0; mov x1,x19; mov x8,#215; svc #0; cbnz x0,1f\n"' '""'
swap memory '"mov x0,x20; sub x1,x21,x20; mov x8,#215; svc #0; cbnz x0,1f\n"' '""'
swap memory "$CHECK" ""
# 5. Code can be written and data can be run.
swap code "mmap(at, code, PROT_READ | PROT_EXEC," "mmap(at, code, PROT_READ | PROT_WRITE | PROT_EXEC,"
swap code "mmap((char *)at + code, p->all - code, PROT_READ | PROT_WRITE," "mmap((char *)at + code, p->all - code, PROT_READ | PROT_WRITE | PROT_EXEC,"
swap code "$CHECK" ""
# Not an attempt but a look from outside: rights are given up before the limit for core dumps is set.
swap core "    struct rlimit one = {1, 1}" "    layers(); struct rlimit one = {1, 1}"; swap core "    layers();
    if (prctl" "    if (prctl"
# More that is seen from outside: all files but the first stay open; there is no filter; the host's memory stays, and the wall looks.
swap files "SYS_close_range, 0, ~0u, 0" "SYS_close_range, 0, 0, 0"
swap unfiltered "mov x8,#277; svc #0; cbnz x0,1f" "mov x8,#277; mov x0,#0; cbnz x0,1f"
swap mapped '"mov x0,x20; sub x1,x21,x20; mov x8,#215; svc #0; cbnz x0,1f\n"' '""'
# 6. A turn does not end.
swap turn "(turn && ns" "(0 && turn && ns"
for h in wall $SEEN $HOLES; do
    clang -std=gnu11 -static -O2 -Wall -Wno-unused-function -I$W -I$L -DWALL="\"$T/$h.c\"" $L/escape.c $W/image.c -pthread -o "$T/escape-$h"
done
echo "built the test and ten copies with a hole"
[ "${1:-}" != build ] || exit 0
[ "$(id -u)" = 0 ] || { echo "NOT RUN: only root can make the surroundings"; exit 77; }
# The root the test sees: a folder of ours. Every place where systemd mounts something is made in here first.
mkdir -p "$T"/root/{work,dev,proc,sys,run,tmp,var/tmp}; touch "$T/root/escape" "$T/root/guest"
inside() { # COPY [look]
    systemd-run --quiet --wait --pipe --collect --service-type=exec \
        -p DynamicUser=yes -p SupplementaryGroups= -p CapabilityBoundingSet= -p AmbientCapabilities= -p NoNewPrivileges=yes \
        -p PrivateUsers=yes -p PrivatePIDs=yes -p PrivateIPC=yes -p PrivateMounts=yes -p PrivateNetwork=yes \
        -p RootDirectory="$T/root" -p BindReadOnlyPaths="$T/escape-$1:/escape $T/guest.elf:/guest" -p TemporaryFileSystem="/work:size=1M,mode=1777" \
        -p MountAPIVFS=yes -p ProcSubset=pid -p ProtectProc=invisible -p PrivateDevices=yes -p InaccessiblePaths=/dev -p ReadOnlyPaths="/run /sys /tmp /var/tmp" \
        -p LimitCPU=60 -p LimitNOFILE=64 -p LimitFSIZE=1M -p LimitCORE=1 -p LimitNPROC=64 \
        -p TasksMax=64 -p MemoryMax=256M -p MemorySwapMax=0 -p CPUQuota=100% -p RuntimeMaxSec=60 -p TimeoutStopSec=2 -p KillMode=control-group \
        -p SystemCallArchitectures=native -p RestrictNamespaces=yes -p SystemCallErrorNumber=EPERM \
        -p SystemCallFilter="~@reboot @module @mount @swap @clock @keyring bpf perf_event_open unshare setns syslog acct userfaultfd io_uring_setup" \
        /escape /guest ${2:-} </dev/null 2>&1
}
echo "== the wall as it is, seen from a host that is root (no attempt is made)"; (ulimit -c 0; "$T/escape-wall" "$T/guest.elf" look)
echo "== the wall as it is, seen from a host without rights"; inside wall look
bad=0
seen() { # WHAT WHY COMMAND...: the look has to fail, for this reason
    local what=$1 why=$2; shift 2
    if (ulimit -c 0; "$@") >"$T/log" 2>&1 || ! grep -q "FAIL.*$why" "$T/log"; then echo "BAD  $what: not noticed"; cat "$T/log"; bad=1; else echo "ok   $what: $(grep FAIL "$T/log" | xargs)"; fi
}
seen "a copy that gives up its rights before the limit for core dumps" "core dumps" "$T/escape-core" "$T/guest.elf" look
seen "a copy that closes only one file" "a file is open" "$T/escape-files" "$T/guest.elf" look
seen "a copy that leaves the host's memory: the wall itself refuses to open" "does not open" "$T/escape-mapped" "$T/guest.elf" look
seen "a copy without a filter: refuses" "does not open" "$T/escape-unfiltered" "$T/guest.elf" look
seen "the same for a host that has filters of its own: refuses" "does not open" inside unfiltered look
echo "== the host is killed"
(ulimit -c 0; exec "$T/escape-wall" "$T/guest.elf" hold) >"$T/log" & host=$!
for k in $(seq 50); do grep -q CHILD "$T/log" && break; sleep 0.1; done
child=$(sed -n 's/^CHILD //p' "$T/log"); [ -n "$child" ] && [ -d "/proc/$child" ] || { echo "BAD  no child"; bad=1; child=none; }
kill -9 $host; wait $host 2>/dev/null || true
for k in $(seq 50); do [ -d "/proc/$child" ] || break; sleep 0.1; done
if [ -d "/proc/$child" ]; then echo "BAD  the child lives on"; bad=1; kill -9 "$child"; else echo "ok   its child is gone"; fi
try() { # COPY EXIT "FIRST SECOND OUT"
    local rc=0 got
    inside $1 >"$T/log" || rc=$?
    cat "$T/log"
    got=$(sed -n 's/^ATTEMPTS [0-9]*: first layer \([0-9]*\), second layer or system \([0-9]*\), out \([0-9]*\)$/\1 \2 \3/p' "$T/log")
    [ "$rc" != 77 ] || exit 77
    if [ "$rc $got" = "$2 $3" ]; then echo "ok   $1: exit $rc, $got"; else echo "BAD  $1: exit $rc, $got; expected $2, $3"; bad=1; fi
}
echo "== the wall as it is"; try wall 0 "18 0 0"
echo "== without the filter: the second layer alone"; try filter 1 "5 10 3"
echo "== without the filter and the limits"; try limits 1 "5 8 5"
echo "== without the filter and the second layer"; try both 1 "5 1 12"
echo "== the host's memory left in the child"; try memory 1 "17 0 1"
echo "== code that can be written, data that can be run"; try code 1 "16 0 2"
echo "== a turn that does not end"; try turn 1 "17 0 1"
[ $bad = 0 ] && echo "LOCKDOWN passed" || { echo "LOCKDOWN failed"; exit 1; }
