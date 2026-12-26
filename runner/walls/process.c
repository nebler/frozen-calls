// The guest as plain code in a child process of its own, for Linux on ARM64 without a hypervisor.
//
// The child holds two pieces of memory and nothing else: the guest's code (read, run) and its data (read, write). Its
// program, libraries, stack, open files and the kernel's helper page are gone before the guest's first instruction, and
// every system call kills it. It cannot answer signals either, because nothing in it handles them: the host watches it
// with ptrace and sees each trap from outside. The guest's "hvc" is an illegal instruction here and arrives that way.
//
// Behind that filter lies a second layer, for the case that it is not there or fails: no rights, a user of its own if the
// host is root, namespaces of its own where the system gives them, no files, network or signals outward (Landlock), and
// limits of 0. docs/process-wall.md says what each part is for, what was tried against it, and what it cannot do.
//
// Part of this wall is the Linux kernel: memory faults, illegal instructions, timer ticks and ptrace.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "machine.h"
#include <elf.h>
#include <errno.h>
#include <linux/capability.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/ptrace.h>
#include <sys/resource.h>
#include <sys/rseq.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <sys/user.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
struct proc {
    struct image im;
    int fd;
    char *mem;
    size_t all;
    _Atomic pid_t pid; // 0: no child
    pthread_mutex_t lock; // a kick must never reach a process number that was given back
    clockid_t clock;
    int how;        // the signal that a guest's last fault ended with: SIGSYS is a system call
    uint64_t where; // and for a memory fault its address
};
// Runs in the child, from the guest's own code memory, as the last thing before the guest: gives back all other memory,
// then forbids every system call. x0 = start, x1 = end of the guest, x2 = the end of all addresses, x3 = the filter.
__asm__(".pushsection .rodata\n.balign 8\n.globl frozen_seal_begin,frozen_seal_end,frozen_seal_filter\n"
        "frozen_seal_begin:\n"
        "mov x19,x0; mov x20,x1; mov x21,x2; mov x22,x3\n"
        "mov x0,#0; mov x1,x19; mov x8,#215; svc #0; cbnz x0,1f\n"           // munmap below
        "mov x0,x20; sub x1,x21,x20; mov x8,#215; svc #0; cbnz x0,1f\n"       // munmap above
        "mov x0,#1; mov x1,#0; mov x2,x22; mov x8,#277; svc #0; cbnz x0,1f\n" // seccomp(SET_MODE_FILTER)
        "brk #1\n1: brk #2\n"
        ".balign 8\nfrozen_seal_filter: .skip 32\nfrozen_seal_end:\n.popsection");
extern const char frozen_seal_begin[], frozen_seal_end[], frozen_seal_filter[];
// The second layer, in the child, by direct system calls only. What takes no rights must work, or the child ends. Namespaces and Landlock
// depend on the system: without them the first layer and the rest of this one stand alone.
enum { OWN_USER = 0x70000000 }; // a user for each child that nobody else is: this and its process number
static void layers(void) {
    int root = !geteuid();
    int spaces = CLONE_NEWNET | CLONE_NEWIPC | CLONE_NEWUTS | CLONE_NEWNS | CLONE_NEWCGROUP;
    // An ordinary user gets them only inside a user namespace. Where that comes without rights, it is not worth having.
    if (root || !unshare(CLONE_NEWUSER)) unshare(spaces);
    for (int k = 0; k < 64; k++) prctl(PR_CAPBSET_DROP, k, 0, 0, 0);
    if (root) {
        uid_t me = OWN_USER + getpid();
        if (syscall(SYS_setgroups, 0, 0) || syscall(SYS_setresgid, me, me, me) || syscall(SYS_setresuid, me, me, me)) _exit(80);
    }
    struct __user_cap_header_struct h = {_LINUX_CAPABILITY_VERSION_3, 0};
    struct __user_cap_data_struct none[2] = {{0}};
    if (syscall(SYS_capset, &h, none)) _exit(81);
    if (prctl(PR_SET_DUMPABLE, 1, 0, 0, 0)) _exit(82); // a change of user hides /proc/PID/maps from a host without rights, which reads it below
}
static void no_way_out(void) { // after PR_SET_NO_NEW_PRIVS
    long abi = syscall(SYS_landlock_create_ruleset, 0, 0, LANDLOCK_CREATE_RULESET_VERSION);
    if (abi < 1) return;
    // Everything that this kernel's Landlock can forbid, and not one exception.
    struct landlock_ruleset_attr all = {.handled_access_fs = (1ull << (abi >= 5 ? 16 : abi >= 3 ? 15 : abi == 2 ? 14 : 13)) - 1};
    if (abi >= 4) all.handled_access_net = LANDLOCK_ACCESS_NET_BIND_TCP | LANDLOCK_ACCESS_NET_CONNECT_TCP;
    if (abi >= 6) all.scoped = LANDLOCK_SCOPE_ABSTRACT_UNIX_SOCKET | LANDLOCK_SCOPE_SIGNAL;
    int fd = syscall(SYS_landlock_create_ruleset, &all, sizeof all, 0);
    if (fd < 0 || syscall(SYS_landlock_restrict_self, fd, abi >= 7 ? LANDLOCK_RESTRICT_SELF_LOG_SAME_EXEC_OFF : 0)) _exit(83);
}
static void limits(size_t memory) {
    const struct { int what; rlim_t most; } to[] = {{RLIMIT_NPROC, 0}, {RLIMIT_FSIZE, 0}, {RLIMIT_MEMLOCK, 0}, {RLIMIT_MSGQUEUE, 0}, {RLIMIT_NOFILE, 0}, {RLIMIT_AS, memory}};
    for (unsigned k = 0; k < sizeof to / sizeof *to; k++) {
        struct rlimit r = {to[k].most, to[k].most};
        if (setrlimit(to[k].what, &r)) _exit(84);
    }
}
static void child(struct proc *p, pid_t parent) {
    // Only direct system calls from here: other threads of the host may have held locks at the fork.
    volatile char stack[16384]; // it may not grow any more once the memory is limited
    for (unsigned k = 0; k < sizeof stack; k += 1024) stack[k] = 0;
    // No core dump, and no helper for one either: where the system hands core dumps to a program, a limit of 0 still starts
    // that program, as root and outside every limit of ours. Only exactly 1 stops it. Without rights, 0 cannot be raised to 1,
    // so this comes before they are given up.
    struct rlimit one = {1, 1}, none = {0, 0};
    if (setrlimit(RLIMIT_CORE, &one)) setrlimit(RLIMIT_CORE, &none);
    layers();
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(90);
    setpgid(0, 0); // a Ctrl-C in the terminal is not for the guest
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) _exit(91);
    no_way_out();
    // The kernel writes into this record of the C library whenever it switches threads. Its memory goes away.
    char *rs = (char *)__builtin_thread_pointer() + __rseq_offset;
    int gone = 0;
    if (__rseq_size) {
        for (unsigned k = 32; k <= 512 && !gone; k++) gone = !syscall(SYS_rseq, rs, k, RSEQ_FLAG_UNREGISTER, RSEQ_SIG);
        if (!gone) _exit(92);
    }
    size_t code = p->im.data - p->im.base;
    void *at = (void *)p->im.base;
    if (mmap(at, code, PROT_READ | PROT_EXEC, MAP_SHARED | MAP_FIXED_NOREPLACE, p->fd, 0) != at) _exit(93);
    if (mmap((char *)at + code, p->all - code, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_FIXED_NOREPLACE, p->fd, code) != (char *)at + code) _exit(94);
    if (syscall(SYS_close_range, 0, ~0u, 0)) _exit(95);
    limits(p->all);
    prctl(PR_SET_MDWE, PR_MDWE_REFUSE_EXEC_GAIN, 0, 0, 0); // no memory becomes code from now on; kernels before 6.3 do not know it
    sigset_t all;
    sigemptyset(&all);
    sigprocmask(SIG_SETMASK, &all, 0);
    if (ptrace(PTRACE_TRACEME, 0, 0, 0)) _exit(97);
    syscall(SYS_kill, getpid(), SIGSTOP);
    // A tick for each millisecond the guest computes, so that the host can end its turn without a thread of its own.
    // Only once the host watches: a tick before that would end this process.
    struct itimerval tick = {{0, 1000}, {0, 1000}};
    if (setitimer(ITIMER_VIRTUAL, &tick, 0)) _exit(96);
    ((void (*)(uint64_t, uint64_t, uint64_t, uint64_t))p->im.entry)(p->im.base, p->im.end, 1ull << 48,
                                                                    p->im.entry + (frozen_seal_filter - frozen_seal_begin));
    _exit(98);
}
static int stopped(pid_t pid, int *st) {
    pid_t r;
    while ((r = waitpid(pid, st, __WALL)) < 0 && errno == EINTR) {}
    return r == pid;
}
static void kill_child(pid_t pid) {
    int st;
    kill(pid, SIGKILL);
    while (stopped(pid, &st) && !WIFEXITED(st) && !WIFSIGNALED(st)) {}
}
static void end_child(struct proc *p) {
    pid_t pid = p->pid;
    if (!pid) return;
    pthread_mutex_lock(&p->lock);
    p->pid = 0;
    kill_child(pid);
    pthread_mutex_unlock(&p->lock);
}
// The child must hold exactly the guest's memory. Read from outside, after the child sealed itself.
static int only_the_guest(struct proc *p, pid_t pid) {
    char f[64], l[512];
    snprintf(f, 64, "/proc/%d/maps", pid);
    FILE *o = fopen(f, "r");
    int n = 0, ok = 1;
    if (!o) return 0;
    while (fgets(l, sizeof l, o)) {
        unsigned long a, b;
        char q[8];
        ok &= n < 2 && sscanf(l, "%lx-%lx %7s", &a, &b, q) == 3 && a == (n ? p->im.data : p->im.base) && b == (n ? p->im.end : p->im.data) &&
              !strcmp(q, n ? "rw-s" : "r-xs");
        n++;
    }
    fclose(o);
    return ok && n == 2;
}
// How many filters a process has, or -1.
static long filters(const char *status) {
    char l[256];
    long n = -1;
    FILE *o = fopen(status, "r");
    if (!o) return -1;
    while (fgets(l, sizeof l, o)) sscanf(l, "Seccomp_filters: %ld", &n);
    fclose(o);
    return n;
}
// And no rights: read from outside as well. A line that is missing counts as a right. A host in a service often has filters of its own, and the
// child inherits them: only one more than the host has is ours.
static int no_rights(pid_t pid) {
    char f[64], l[256];
    snprintf(f, 64, "/proc/%d/status", pid);
    FILE *o = fopen(f, "r");
    unsigned long long uid[4] = {0}, v;
    int seen = 0;
    if (!o) return 0;
    while (fgets(l, sizeof l, o)) {
        if (sscanf(l, "Uid: %llu %llu %llu %llu", uid, uid + 1, uid + 2, uid + 3) == 4) seen |= uid[0] && uid[1] && uid[2] && uid[3] ? 1 : 0;
        if (sscanf(l, "CapPrm: %llx", &v) == 1 && !v) seen |= 2;
        if (sscanf(l, "CapEff: %llx", &v) == 1 && !v) seen |= 4;
        if (sscanf(l, "NoNewPrivs: %llu", &v) == 1 && v == 1) seen |= 8;
        if (sscanf(l, "Seccomp: %llu", &v) == 1 && v == 2) seen |= 16;
    }
    fclose(o);
    long host = filters("/proc/thread-self/status");
    return seen == 31 && host >= 0 && filters(f) == host + 1;
}
static int new_child(struct proc *p, char err[256]) {
    size_t k = frozen_seal_end - frozen_seal_begin;
    char old[256];
    if (k > sizeof old || k > p->im.data - p->im.base) return -1;
    memcpy(old, p->mem, k);
    // The filter: one rule, "kill the process", whatever the call.
    struct sock_filter rule = BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS);
    uint64_t f = p->im.entry + (frozen_seal_filter - frozen_seal_begin) + 16;
    struct sock_fprog prog = {1, (void *)f};
    char *q = p->mem + (frozen_seal_filter - frozen_seal_begin);
    memcpy(p->mem, frozen_seal_begin, k);
    memcpy(q, &prog, sizeof prog);
    memcpy(q + 16, &rule, sizeof rule);
    __builtin___clear_cache(p->mem, p->mem + k);
    pid_t me = getpid(), pid = fork();
    if (!pid) child(p, me);
    int st = 0, ok = 0;
    if (pid > 0) {
        ok = stopped(pid, &st) && WIFSTOPPED(st) && WSTOPSIG(st) == SIGSTOP && !ptrace(PTRACE_SETOPTIONS, pid, 0, PTRACE_O_EXITKILL);
        while (ok) {
            ok = !ptrace(PTRACE_CONT, pid, 0, 0) && stopped(pid, &st) && WIFSTOPPED(st);
            if (ok && WSTOPSIG(st) != SIGVTALRM) break; // a tick may come first
        }
        struct user_regs_struct g;
        struct iovec v = {&g, sizeof g};
        ok = ok && WSTOPSIG(st) == SIGTRAP && !ptrace(PTRACE_GETREGSET, pid, NT_PRSTATUS, &v) && *(uint32_t *)(p->mem + (g.pc - p->im.base)) == 0xd4200020 &&
             only_the_guest(p, pid) && no_rights(pid) && !clock_getcpuclockid(pid, &p->clock);
    }
    memcpy(p->mem, old, k);
    __builtin___clear_cache(p->mem, p->mem + k);
    if (ok) { // known to p_kick only now: until it is locked down, a signal would end it. A stop is seen at its first tick.
        p->pid = pid;
        return 0;
    }
    if (err) snprintf(err, 256, "cannot lock down a child process (status %x)", st);
    if (pid > 0) kill_child(pid);
    return -1;
}
static void p_close(void *m) {
    struct proc *p = m;
    end_child(p);
    if (p->mem) munmap(p->mem, p->all);
    if (p->fd >= 0) close(p->fd);
    pthread_mutex_destroy(&p->lock);
    free(p);
}
static void *p_open(const struct image *im, char **mem, char err[256]) {
    struct proc *p = calloc(1, sizeof *p);
    if (!p) return 0;
    pthread_mutex_init(&p->lock, 0);
    p->im = *im;
    p->all = im->end - im->base;
    p->fd = memfd_create("guest", MFD_CLOEXEC);
    if (p->fd < 0 || ftruncate(p->fd, p->all) || (p->mem = mmap(0, p->all, PROT_READ | PROT_WRITE, MAP_SHARED, p->fd, 0)) == MAP_FAILED) {
        snprintf(err, 256, "no memory for the guest: %s", strerror(errno));
        p->mem = 0;
        p_close(p);
        return 0;
    }
    memcpy(p->mem, im->start, p->all);
    if (new_child(p, err)) {
        p_close(p);
        return 0;
    }
    *mem = p->mem;
    return p;
}
static int set(pid_t pid, const struct regs *r) {
    struct user_regs_struct g;
    struct user_fpsimd_struct q;
    uint64_t t = r->thread;
    memset(&g, 0, sizeof g);
    memset(&q, 0, sizeof q);
    memcpy(g.regs, r->x, sizeof r->x);
    g.sp = r->sp;
    g.pc = r->pc;
    g.pstate = r->flags & 0xf0000000;
    memcpy(q.vregs, r->v, 512);
    q.fpsr = r->fpsr;
    q.fpcr = r->fpcr;
    struct iovec a = {&g, sizeof g}, b = {&q, sizeof q}, c = {&t, 8};
    return ptrace(PTRACE_SETREGSET, pid, NT_PRSTATUS, &a) || ptrace(PTRACE_SETREGSET, pid, NT_PRFPREG, &b) || ptrace(PTRACE_SETREGSET, pid, NT_ARM_TLS, &c);
}
static int get(pid_t pid, struct regs *r) {
    struct user_regs_struct g;
    struct user_fpsimd_struct q;
    uint64_t t[2];
    struct iovec a = {&g, sizeof g}, b = {&q, sizeof q}, c = {t, 8};
    if (ptrace(PTRACE_GETREGSET, pid, NT_PRSTATUS, &a) || ptrace(PTRACE_GETREGSET, pid, NT_PRFPREG, &b) || ptrace(PTRACE_GETREGSET, pid, NT_ARM_TLS, &c)) return -1;
    memcpy(r->x, g.regs, sizeof r->x);
    r->sp = g.sp;
    r->pc = g.pc;
    r->flags = g.pstate & 0xf0000000;
    r->thread = t[0];
    r->fpcr = q.fpcr;
    r->fpsr = q.fpsr;
    memcpy(r->v, q.vregs, 512);
    return 0;
}
static uint64_t ns(clockid_t c) {
    struct timespec t;
    clock_gettime(c, &t);
    return t.tv_sec * 1000000000ull + t.tv_nsec;
}
static int p_run(void *m, struct regs *r, int starting, uint64_t turn, const int *stop, uint64_t *cpu) {
    struct proc *p = m;
    if (!p->pid && new_child(p, 0)) return M_HOST;
    pid_t pid = p->pid;
    uint64_t t0 = ns(p->clock);
    *cpu = 0;
    if (set(pid, r)) return end_child(p), M_HOST;
    for (;;) {
        int st;
        if (ptrace(PTRACE_CONT, pid, 0, 0) || !stopped(pid, &st)) return end_child(p), M_HOST;
        if (!WIFSTOPPED(st)) { // a system call ended it
            pthread_mutex_lock(&p->lock);
            p->pid = 0;
            pthread_mutex_unlock(&p->lock);
            p->how = WIFSIGNALED(st) ? WTERMSIG(st) : 0, p->where = 0;
            // SIGSYS is the guest's own doing. Any other end came from outside, for example a lack of memory.
            return WIFSIGNALED(st) && WTERMSIG(st) == SIGSYS ? M_FAULT : M_HOST;
        }
        int s = WSTOPSIG(st);
        if (s == SIGILL) {
            p->how = s, p->where = 0;
            if (get(pid, r)) return end_child(p), M_HOST;
            uint64_t at = r->pc - p->im.base;
            uint32_t in = r->pc % 4 || at > p->im.data - p->im.base - 4 ? 0 : *(uint32_t *)(p->mem + at);
            if ((in & 0xffe0001f) == 0xd4000002) { // hvc
                r->pc += 4;
                *cpu = ns(p->clock) - t0;
                return in >> 5 & 0xffff;
            }
            if (starting && (in & 0xffc00000) == 0xd5000000) { // msr, mrs, tlbi: this wall has no such processor state
                r->pc += 4;
                if ((in & 0x00200000) && (in & 31) != 31) r->x[in & 31] = 0;
                if (set(pid, r)) return end_child(p), M_HOST;
                continue;
            }
            return end_child(p), M_FAULT;
        }
        if (s == SIGSEGV || s == SIGBUS || s == SIGTRAP || s == SIGFPE) {
            siginfo_t i;
            if (ptrace(PTRACE_GETSIGINFO, pid, 0, &i)) return end_child(p), M_HOST;
            p->how = s, p->where = (uint64_t)i.si_addr;
            if (i.si_code > 0) return get(pid, r), end_child(p), M_FAULT; // si_code <= 0: sent by someone else, not a fault
        }
        // A tick, a kick, or a signal from somebody else: none of them reaches the guest.
        if (__atomic_load_n(stop, __ATOMIC_SEQ_CST) || (turn && ns(p->clock) - t0 >= turn)) {
            if (get(pid, r)) return end_child(p), M_HOST;
            *cpu = ns(p->clock) - t0;
            return M_TURN;
        }
    }
}
static void p_kick(void *m) {
    struct proc *p = m;
    pthread_mutex_lock(&p->lock);
    if (p->pid) kill(p->pid, SIGUSR1);
    pthread_mutex_unlock(&p->lock);
}
const struct machine_ops machine = {"process", p_open, p_run, p_kick, p_close};
