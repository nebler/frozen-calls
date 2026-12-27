# The Linux process wall: what holds a guest

**State: locked down and tested against 18 ways out on one Linux server. No outside security review. Not for code you do not trust: that needs a hypervisor, and a wall with KVM is not built yet.** Each of the 18 was stopped. A second team of this project read the wall and tried to get past it; what it found is below. That shows that the parts named here work. It does not show that somebody who attacks the wall would fail.

The wall (`runner/walls/process.c`) runs a guest as plain code in a child process, on Linux for ARM64, for machines without a hypervisor. Labels: **ran** here, **read** in the source or the manual, **inferred**.

## What is locked

**First layer: the child has nothing, and may ask for nothing.**

| Part | How |
|---|---|
| Memory | Two pieces and no more: code (read, run) and data (read, write). The host's program, libraries, stack and the kernel's helper page are unmapped before the guest's first instruction. |
| System calls | None. The allow-list is empty: a seccomp filter with one rule ends the process at any call. |
| Files | Every open file is closed. |
| Computing time | A tick for each millisecond the guest computes; the host ends its turn. |
| The host | Watches it with ptrace. If the host dies, so does the child. |

**Second layer: for the case that the filter is missing or fails.**

| Part | How | Needs |
|---|---|---|
| User | If the host is root, each child becomes a user of its own that nobody else is, without groups | a host that is root; else the child is the host's own user |
| Rights | No capability in any set, and no way to new ones (`no_new_privs`) | nothing |
| Namespaces | Own mounts, network, IPC, host name and cgroup view | a host that is root, or a system that gives user namespaces with rights |
| Landlock | No file access, no TCP, no signal and no abstract socket to anybody outside, without exceptions | a kernel with Landlock; each part from its version on |
| Limits | 0 processes, 0 open files, 0 bytes of files, locked memory and message queues; memory limited to the guest's own size; core dumps exactly 1, because at 0 some systems start a crash reporter as root | nothing |
| Code | No memory can be made executable afterwards (`PR_SET_MDWE`) | kernel 6.3 |

Before the guest runs, the host reads from outside that the child holds exactly its two pieces of memory, has no capability, is not root, and has one filter more than the host itself. If not, the wall does not open. Landlock, namespaces and the ban on new code depend on the system; if one is missing, the wall opens without it and does not say so.

## What each attempt met

**ran**: `tests/conformance/lockdown/run.sh`, 26 December 2026, Linux 7.0 on ARM64, one server. The host is an ordinary user. The guest (`guest.c`) tries each way once, in a fresh child. The host says how the child ended, and looks for itself whether there is a file, a connection or a signal.

- **Filter out**: a copy of the wall whose filter lets every call through. The second layer is alone.
- **Limits out too**: only rights, Landlock and "no new code" are left of it.
- **Both layers out**: no filter and no second layer.

| Attempt | The wall as it is | Filter out | Limits out too | Both layers out |
|---|---|---|---|---|
| Create a file | ended at its first system call | too many open files | permission denied | **gets out** |
| Read a file of the host | ended | too many open files | permission denied | **gets out** |
| Read `/proc`, the host's memory map | ended | too many open files | not there | **gets out** |
| Read the host's memory with a system call | ended | not permitted | not permitted | **gets out** |
| Connect to 127.0.0.1 | ended | too many open files | permission denied | **gets out** |
| Send a packet to 192.0.2.1 | ended | too many open files | network unreachable (1) | network unreachable (1) |
| Start a process | ended | no more processes | **gets out** | **gets out** |
| Send a signal to the host | ended | not permitted | not permitted | **gets out** |
| Map memory to write and run | ended | permission denied | permission denied | **gets out** |
| Get 8 MB more memory | ended | no memory | **gets out** | **gets out** |
| Change a limit of the host | ended | **gets out** | **gets out** | **gets out** |
| Leave the host less of the processor | ended | **gets out** | **gets out** | **gets out** |
| Make shared memory (System V) | ended | **gets out** | **gets out** | **gets out** |
| Read the host's memory by its address | memory fault there | the same | the same | the same (2) |
| Write behind its own memory | memory fault there | the same | the same | the same |
| Change its own code | memory fault there | the same | the same | the same (3) |
| Run its data as code | memory fault there | the same | the same | the same (3) |
| Compute without end | its turn of 50 ms ended after 50 ms | the same | the same | the same (4) |

1. The test's own network has no way outward, so nothing was ever sent. That the wall would stop a packet is shown by the first two columns only.
2. Gets out in a copy that leaves the host's memory in the child.
3. Gets out in a copy with code that can be written and data that can be run.
4. In a copy whose turns do not end, it computed until the host stopped it after 2 s.

Every copy turned the test red, with exactly the expected attempts getting through.

Seen from outside, without any attempt: a copy that gives up its rights before it sets the limit for core dumps is noticed (a real mistake in the first version of the second layer), and so is one that leaves files open. A copy that keeps the host's memory, and one without a filter, do not open, also when the host has filters of its own. When the host is killed, the child is gone.

Seen from outside, under a host that is root, the child is a user of its own without groups or capabilities, in five namespaces of its own. No attempt is made there: **attempts are only made as an ordinary user, in surroundings where getting out does no harm** (`run.sh` says which). At most 64 processes, 256 MB, one core and 60 s hold for each run.

## What the second team found

- **Nothing gets past the wall as it is.** The filter lets no call through, and there is no list of exceptions to search.
- **Repaired: the look at the filter could be satisfied by another one.** A host in a service with filters of its own hands them to the child. A copy without our filter opened there. Now the child must have exactly one more than the host.
- **The second layer does not hold everything when the host is an ordinary user.** The child is then the same user, and nothing in Linux keeps it from changing the host's limits or its share of the processor; with a limit it could end the host. Shared memory of System V needs no file either. A host that is root gives each child another user and an IPC namespace, which should stop all three (inferred: no attempt is made there). So for an ordinary host the filter is the one thing that counts.
- **What a guest can learn without asking (ran):** the machine's counter, which runs since the start of the machine and is a fine clock, and the processor's type. No filter sees that. The counter cannot simply be switched off: the guest's own C library part uses it for the time.
- **A guest that computes almost only inside the kernel** (an instruction that the kernel has to play for it, without end), and one that only waits for interrupts: their turns of 50 ms ended after 52 and 54 ms.

## What could not be locked or shown

- **State that Linux keeps for a process and this wall does not know.** One child runs many calls of the same program, one after the other. The wall sets every register that a call has. On processors with SME there is more (its matrix, and one register for threads), which would stay for the next call. Not tried: the server here has neither SVE nor SME (read).
- **Two hosts that are root in different containers** can give the same number to their children's users. The two children could then reach each other if the filter fails (inferred).
- **A limit on computing time that the host has** goes to the child as well. When it is used up, the child ends, and the wall with it (read).
- **Keyrings:** the test's surroundings forbid the call themselves, so nothing was shown about it.

- **Namespaces for a host without rights.** The system here gives an ordinary user a user namespace without rights in it, so the child stays in the host's namespaces. The rest of the second layer holds.
- **A user of its own for a host without rights.** Only root can give one. The child is then the host's own user, and Landlock and the limits stand between them.
- **A process namespace.** The child sees the numbers of other processes if both the filter and Landlock are gone. It would need another way of starting the child.
- **UDP is not covered by Landlock here.** Without the filter and the limit on open files, only the own network namespace holds it, and only a host that is root gives one.
- **Starting processes and taking memory** are held by the filter and the limits alone.
- **The surroundings of the test hide something.** They forbid new namespaces and a few dangerous calls themselves. So the second layer was tried without namespaces of its own.
- **Not tried:** other calls than these, 32-bit calls, faults in the kernel, ptrace or seccomp, what can be learned from time and shared caches, and more than one guest against the same host.

**The wall is as strong as the Linux kernel beneath it.** A guest runs directly on that kernel's processor. Memory faults, illegal instructions, ticks and ptrace are handled there on its behalf, filter or not.

## What a real deployment would add

1. **A hypervisor** (KVM): the guest then meets a small machine and not a whole kernel. This wall stays for tests, or as a second skin around the hypervisor's own process.
2. **A review** of the wall by somebody who attacks such things for a living.
3. A host that is not root, in a service of its own with its own network, files, memory and process limits, as `run.sh` makes them for the test.
4. One host process for guests that must not learn from each other, and processor cores that they do not share.
5. Kernel updates, and an alarm for every guest that ends with a system call: a correct guest never makes one.

## Run it again

```
tests/conformance/lockdown/run.sh         # about a minute; root asks systemd for the surroundings, nothing else
tests/conformance/lockdown/run.sh build   # compiles only
tests/conformance/suite/run.sh            # the wall still does its work: 59 cases
```
