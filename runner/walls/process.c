// The guest as plain code in a child process of its own, for Linux on ARM64 without a hypervisor.
//
// The child holds two pieces of memory and nothing else: the guest's code (read, run) and its data (read, write). Its
// program, libraries, stack, open files and the kernel's helper page are gone before the guest's first instruction, and
// every system call kills it. It cannot answer signals either, because nothing in it handles them: the host watches it
// with ptrace and sees each trap from outside. The guest's "hvc" is an illegal instruction here and arrives that way.
//
// Part of this wall is the Linux kernel: memory faults, illegal instructions, timer ticks and ptrace.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "machine.h"
#include <elf.h>
#include <errno.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <pthread.h>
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
static void child(struct proc *p, pid_t parent) {
    // Only direct system calls from here: other threads of the host may have held locks at the fork.
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(90);
    setpgid(0, 0); // a Ctrl-C in the terminal is not for the guest
    // No core dump, and no helper for one either: where the system hands core dumps to a program, a limit of 0 still starts
    // that program, as root and outside every limit of ours. Only exactly 1 stops it. Without rights, 0 cannot be raised to 1.
    struct rlimit one = {1, 1}, none = {0, 0};
    if (setrlimit(RLIMIT_CORE, &one)) setrlimit(RLIMIT_CORE, &none);
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) _exit(91);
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
             only_the_guest(p, pid) && !clock_getcpuclockid(pid, &p->clock);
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
            // SIGSYS is the guest's own doing. Any other end came from outside, for example a lack of memory.
            return WIFSIGNALED(st) && WTERMSIG(st) == SIGSYS ? M_FAULT : M_HOST;
        }
        int s = WSTOPSIG(st);
        if (s == SIGILL) {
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
