# Proof for the locked-down Linux process: design

**Status (2026-12-24): approved, written in `lockdown/`, never run.** A second reader found the call list harmless and the launcher not ready. The files were corrected after that, but the corrected version has not been compiled or read by anybody else. Compiling the copies with holes was refused to the second reader by the server's permission mode, so the work stopped there. `lockdown/run.sh` refuses to start until both are done.

What the reading changed:
- The launcher would have left two entries in the machine's own root folder, because systemd drops a temporary root when it also protects the system. The test now gets a root folder of its own.
- A child ended by the wall made this kind of system start its crash reporter, as root and outside every limit; a core limit of 0 does not stop that, only 1 does. This was a fault of the wall itself and is fixed in `runner/walls/process.c`.
- The page of the host was made after the child, so reading it proved nothing.
- For ten calls the kernel itself answers `EPERM` to an ordinary user. They do not show that the outer filter is there, and the output names them.

Where the program differs from the design below: root starts the launcher, because only root can make these surroundings here (the test itself is an ordinary user from its first instruction). In the copy with open files, the guest's own memory file is open too. In the copy with the host's memory, the wall's own look at the child's memory is switched off as well.

It replaces an earlier design that was not safe: that one ran as root and removed protections from copies of the wall, so a guest's system calls could really have happened on a shared machine.

**Rule for every part: the test must be harmless even if the protection it tests is missing.** No step relies on the wall to keep the machine safe.

## 1. Where it runs
- Never as root. The program refuses to start if its user or any capability is privileged, before it opens a wall.
- One host process, started by a small launcher in new user, mount, network, process and IPC namespaces. Inside, its user is an ordinary one without capabilities, and that is also an unprivileged user outside.
- No network: the new network namespace has no interface that is up.
- The file system is read-only, except one empty temporary folder with a size limit. No device files, no `/proc` of the machine, only that of the new process namespace.
- Limits set before anything else: number of processes, memory, open files, file size, computing time. A time limit outside kills the whole process namespace.
- An outer system-call filter, set by the launcher and separate from the wall's, inherited by the host and its child. It answers dangerous calls with a fixed error (`EPERM`) and never lets them through: reboot, kexec, module loading, mount and unmount, swap, clock setting, keyrings, bpf, perf, new namespaces, unlink, rename, sockets, and signals or ptrace to anything outside. The wall itself needs ptrace and a kill of its own child; these stay allowed, and the process namespace makes sure there is nobody else to reach.
- If any of these cannot be set up, the test ends as "not run". It never goes on without them.

## 2. System calls without effect
- An explicit list, one line per call: number, name, arguments, the error expected if the call gets through. **A call that is not in the list is not tried.** Numbers the kernel does not know are tried only in a fixed range that was checked against this kernel's table.
- Arguments are chosen to fail before anything happens: pointers to unmapped addresses, file number -1, impossible flags or sizes. Expected are `EFAULT`, `EBADF`, `EINVAL` or `ENOSYS`.
- Calls that have an effect whatever their arguments are, or for which no failing arguments are known, are **not tried** and are listed as such: among them exit, fork and clone, sync, vhangup, sched_yield, pause, setsid, reboot. For the pure questions such as getpid, "got through" shows as a number; they change nothing.
- No kill, tkill, tgkill or ptrace is tried with a real process number, and never -1, 0 or a negative number, which mean many processes. They are tried with a signal number that does not exist.
- First the list itself is tested **without a wall**: an ordinary small program in the same surroundings makes each call and must get the expected error. An entry that gives anything else is removed before a guest ever makes it. This step already shows that the list is harmless.

## 3. Memory
- Reads and writes go only to addresses of the test's own host process: a variable, its stack, a mapped page, its library, the kernel's helper page. Written targets are pages made for this purpose. If the guest got through, it would change only its own copy or that page.
- Signals: the test sends harmless ones only to the child it started, checked by process number and start time just before.
- Two ends are tested, both inside the new process namespace: the child is killed, and the host is killed to see that the child ends with it.

## 4. Does the proof notice a hole?
Changed copies of the wall are used **only for holes that stay harmless in these surroundings**:

| Hole | Why it is harmless |
|---|---|
| The wall's filter answers with an error instead of ending the child | No call gets through |
| The wall's filter lets exactly one question through (`getpid`) | It changes nothing |
| The host's files stay open in the child | Only the temporary folder and an empty file are open |
| The host's memory stays mapped in the child | It is a copy, and holds nothing secret |

There is **no** copy with the whole filter removed. The outer filter of section 1 is in place in every case.

## 5. What it then proves
- For each listed call: made by a guest, it ended the child and did not return to the guest. The filter has a single rule, "end the process", for every number, so the list samples that rule and does not have to be complete.
- The child holds two pieces of memory and no open file, seen from outside.
- A guest that reads or writes addresses of its host, or loses its host, ends alone.
- The test notices the four holes above.

## 6. What it cannot prove
- That calls outside the list are blocked. For them there is only the filter's single rule, to be read, and the kernel's word that it is installed (`Seccomp: 2`). The number of the calls not tried is printed with each result.
- That a call with *working* arguments is blocked. The filter does not look at arguments, but this is an argument, not a test.
- Anything about faults in the kernel itself, in ptrace, or about timing and shared caches.
- That the wall holds against somebody who attacks it. That needs an outside review.
- What happens on another kernel, or when the server itself runs as root: the test runs without rights, so it says nothing about a host with rights.

## 7. Before it may run
1. The owner approves this design.
2. Somebody other than its author reads the list and the launcher.
3. First run in a throwaway virtual machine if one is available, only then on a shared server.
