// The guest in Apple's hypervisor. One machine per process (a rule of Apple's interface), used by the thread that opened it.
#include "machine.h"
#include "../forget.h"
#include <Hypervisor/Hypervisor.h>
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
// Processor state that belongs to the machine and not to a call: read once after the guest started, written before
// every turn, never saved.
static const hv_sys_reg_t SYS[] = {
    HV_SYS_REG_ELR_EL1,   HV_SYS_REG_SPSR_EL1,   HV_SYS_REG_VBAR_EL1,       HV_SYS_REG_TTBR0_EL1,   HV_SYS_REG_TTBR1_EL1,
    HV_SYS_REG_TCR_EL1,   HV_SYS_REG_MAIR_EL1,   HV_SYS_REG_SCTLR_EL1,      HV_SYS_REG_TPIDR_EL1,   HV_SYS_REG_TPIDRRO_EL0,
    HV_SYS_REG_CPACR_EL1, HV_SYS_REG_SP_EL0,     HV_SYS_REG_ESR_EL1,        HV_SYS_REG_FAR_EL1,     HV_SYS_REG_PAR_EL1,
    HV_SYS_REG_AFSR0_EL1, HV_SYS_REG_AFSR1_EL1,  HV_SYS_REG_CONTEXTIDR_EL1, HV_SYS_REG_AMAIR_EL1,   HV_SYS_REG_CNTKCTL_EL1,
    HV_SYS_REG_CSSELR_EL1, HV_SYS_REG_CNTV_CTL_EL0, HV_SYS_REG_CNTV_CVAL_EL0, KEYS};
static const hv_sys_reg_t NEW[] = {NEWER};
enum { NS = sizeof SYS / sizeof *SYS, NN = sizeof NEW / sizeof *NEW };
struct apple {
    hv_vcpu_t cpu;
    hv_vcpu_exit_t *ex;
    char *mem;
    size_t all;
    uint64_t sys[NS], newer[NN], ours; // ours: where our page lies inside, in front of the guest (forget.h)
    int vm, vcpu, ticking;
    pthread_t ticker;
    _Atomic uint64_t until; // when to look whether the running turn is over; 0 = no limit or nothing runs
    _Atomic int closing;
};
static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
// Computing time of this thread, the guest's included: time in which the machine did something else does not count. Not
// hv_vcpu_get_exec_time: Apple's page says it gives nanoseconds, QEMU's code says it does not.
static uint64_t computed(void) { return clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID); }
static void *tick(void *m) {
    struct apple *a = m;
    while (!a->closing) {
        usleep(1000);
        uint64_t t = a->until;
        if (t && now() >= t) hv_vcpus_exit(&a->cpu, 1);
    }
    return 0;
}
static void a_close(void *m) {
    struct apple *a = m;
    a->closing = 1;
    if (a->ticking) pthread_join(a->ticker, 0);
    if (a->vcpu) hv_vcpu_destroy(a->cpu);
    if (a->vm) hv_vm_destroy();
    if (a->mem) munmap(a->mem - OUR_PAGE, OUR_PAGE + a->all);
    free(a);
}
static void *a_open(const struct image *im, char **mem, char err[256]) {
    struct apple *a = calloc(1, sizeof *a);
    if (!a) return 0;
    size_t code = im->data - im->base;
    a->all = im->end - im->base;
    a->ours = im->base - OUR_PAGE;
    a->mem = im->base < OUR_PAGE ? MAP_FAILED : mmap(0, OUR_PAGE + a->all, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    a->mem = a->mem == MAP_FAILED ? 0 : a->mem + OUR_PAGE;
    hv_return_t e = -1;
    if (a->mem && !(e = hv_vm_create(NULL))) {
        a->vm = 1;
        memcpy(a->mem, im->start, a->all);
        sys_icache_invalidate(a->mem, code);
        forget_page(a->mem - OUR_PAGE);
        if (!(e = hv_vcpu_create(&a->cpu, &a->ex, NULL))) a->vcpu = 1;
        if (!e) e = hv_vm_map(a->mem - OUR_PAGE, a->ours, OUR_PAGE, HV_MEMORY_EXEC); // a program that reads it has crashed
        if (!e) e = hv_vm_map(a->mem, im->base, code, HV_MEMORY_READ | HV_MEMORY_EXEC);
        if (!e) e = hv_vm_map(a->mem + code, im->data, a->all - code, HV_MEMORY_READ | HV_MEMORY_WRITE);
        if (!e) e = no_debug_registers(a->cpu);
        if (!e) a->ticking = !pthread_create(&a->ticker, 0, tick, a);
    }
    if (e || !a->ticking) {
        snprintf(err, 256, "Apple's hypervisor refused: %x", (unsigned)e);
        a_close(a);
        return 0;
    }
    *mem = a->mem;
    return a;
}
static int set(struct apple *a, const struct regs *r, int starting) {
    hv_return_t e = 0;
    for (int i = 0; i < 31; i++) e |= hv_vcpu_set_reg(a->cpu, HV_REG_X0 + i, r->x[i]);
    e |= hv_vcpu_set_reg(a->cpu, HV_REG_PC, r->pc);
    e |= hv_vcpu_set_reg(a->cpu, HV_REG_FPCR, r->fpcr);
    e |= hv_vcpu_set_reg(a->cpu, HV_REG_FPSR, r->fpsr);
    e |= hv_vcpu_set_reg(a->cpu, HV_REG_CPSR, 0x3c5 | (r->flags & 0xf0000000));
    for (int i = 0; i < 32; i++) {
        hv_simd_fp_uchar16_t q;
        memcpy(&q, r->v + 2 * i, 16);
        e |= hv_vcpu_set_simd_fp_reg(a->cpu, HV_SIMD_FP_REG_Q0 + i, q);
    }
    e |= hv_vcpu_set_sys_reg(a->cpu, HV_SYS_REG_SP_EL1, r->sp);
    e |= hv_vcpu_set_sys_reg(a->cpu, HV_SYS_REG_TPIDR_EL0, r->thread);
    for (int i = 0; i < NS && !starting; i++) e |= hv_vcpu_set_sys_reg(a->cpu, SYS[i], a->sys[i]);
    for (int i = 0; i < NN && !starting; i++) hv_vcpu_set_sys_reg(a->cpu, NEW[i], a->newer[i]);
    return e != 0;
}
static int get(struct apple *a, struct regs *r) {
    hv_return_t e = 0;
    for (int i = 0; i < 31; i++) e |= hv_vcpu_get_reg(a->cpu, HV_REG_X0 + i, r->x + i);
    e |= hv_vcpu_get_reg(a->cpu, HV_REG_PC, &r->pc);
    e |= hv_vcpu_get_reg(a->cpu, HV_REG_FPCR, &r->fpcr);
    e |= hv_vcpu_get_reg(a->cpu, HV_REG_FPSR, &r->fpsr);
    e |= hv_vcpu_get_reg(a->cpu, HV_REG_CPSR, &r->flags);
    r->flags &= 0xf0000000;
    for (int i = 0; i < 32; i++) {
        hv_simd_fp_uchar16_t q;
        e |= hv_vcpu_get_simd_fp_reg(a->cpu, HV_SIMD_FP_REG_Q0 + i, &q);
        memcpy(r->v + 2 * i, &q, 16);
    }
    e |= hv_vcpu_get_sys_reg(a->cpu, HV_SYS_REG_SP_EL1, &r->sp);
    e |= hv_vcpu_get_sys_reg(a->cpu, HV_SYS_REG_TPIDR_EL0, &r->thread);
    return e != 0;
}
static int a_run(void *m, struct regs *r, int starting, uint64_t turn, const int *stop, uint64_t *cpu) {
    struct apple *a = m;
    *cpu = 0;
    // It may start anywhere, so it always forgets first. That can swallow a stop that was meant for this turn.
    if (!forget_now(a->cpu, a->ex, a->ours, hv_vcpu_run) || set(a, r, starting)) return M_HOST;
    if (__atomic_load_n(stop, __ATOMIC_SEQ_CST)) hv_vcpus_exit(&a->cpu, 1);
    uint64_t t = computed();
    int out;
    a->until = turn ? now() + turn : 0;
    for (;;) {
        if (hv_vcpu_run(a->cpu)) {
            out = M_HOST;
            break;
        }
        if (a->ex->reason == HV_EXIT_REASON_CANCELED) {
            // It may have been meant for an earlier turn.
            uint64_t used = computed() - t;
            if (!__atomic_load_n(stop, __ATOMIC_SEQ_CST) && !(turn && used >= turn)) {
                if (turn) a->until = now() + (turn - used); // the clock is ahead of the computing: look again later
                continue;
            }
            out = M_TURN;
            break;
        }
        uint64_t s = a->ex->exception.syndrome;
        out = a->ex->reason == HV_EXIT_REASON_EXCEPTION && s >> 26 == 0x16 ? (int)(s & 0xffff) : M_FAULT;
        break;
    }
    a->until = 0;
    *cpu = computed() - t;
    if (out != M_HOST && get(a, r)) return M_HOST;
    if (starting && out == 1) {
        for (int i = 0; i < NS; i++)
            if (hv_vcpu_get_sys_reg(a->cpu, SYS[i], a->sys + i)) return M_HOST;
        for (int i = 0; i < NN; i++) hv_vcpu_get_sys_reg(a->cpu, NEW[i], a->newer + i);
    }
    return out;
}
static void a_kick(void *m) {
    struct apple *a = m;
    hv_vcpus_exit(&a->cpu, 1);
}
#ifdef PRETEND_SYS_REGS_H // tests/conformance/pretend-apple: its results must never pass for those of a Mac
#define KIND "pretend-apple"
#else
#define KIND "apple"
#endif
const struct machine_ops machine = {KIND, a_open, a_run, a_kick, a_close};
