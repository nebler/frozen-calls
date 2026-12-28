// See Hypervisor/Hypervisor.h: Apple's functions played by the process machine.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#define machine process_machine
#include "../../../runner/walls/process.c"
#undef machine
#include "Hypervisor/Hypervisor.h"
// One process for each memory that was ever mapped as code; the machine sees the one that is mapped now.
// front: a page in front of the program that is the wall's own (runner/forget.h). The process never sees it.
static struct guest { struct image im; char *ram, *front; void *proc; int started; } guests[64], *g;
static struct regs R;
static uint64_t sysr[PRETEND_SYS_REGS];
static hv_vcpu_exit_t ex;
static int vm, maps, nguests, stop_now;
static uint64_t computed_ns;
// The processor's memory of translations. Nothing here has one, so this only keeps the books: whether the guest's own
// "forget everything, on all cores" (tlbi vmalle1is, dsb) ran, with translation off, between new registers and the next run.
static int fresh, forgot, keyless;
uint64_t pretend_remembered; // runs with new registers that nobody forgot before
uint64_t pretend_computed(void) { return computed_ns; }
hv_return_t hv_vm_create(void *c) { (void)c; return vm++ ? (vm--, 0xfae94002) : 0; }
static void end(struct guest *x) { if (x->proc) process_machine.close(x->proc); memset(x, 0, sizeof *x); }
hv_return_t hv_vm_destroy(void) { vm = maps = 0; while (nguests) end(guests + --nguests); g = 0; return 0; }
// The caller may have given the memory back and got new memory at the same address. Then the process is another program's.
static int same_memory(struct guest *x) {
    if (!x->proc) return 0;
    volatile char *here = x->ram, *there = ((struct proc *)x->proc)->mem;
    char was = *there;
    *here ^= 1;
    int same = *there != was;
    *here ^= 1;
    return same;
}
// Pages that the guest may only read. The guest here can write to all of its memory, so this finds out afterwards: after each
// run it compares every such page with what it was, says for one after the other that the guest stopped at its first write
// there, and only then what really ended the run. For the wall that is the same order as on a Mac. Not the same: when the
// guest really stops. It also ends the test when the outside wrote to such a page itself, which a Mac would not notice.
enum { PG = 16384, PGS = 256 };
static char shut[PGS], as[PGS][PG];
static int held; // a run is over, and the caller does not know yet
static hv_vcpu_exit_t over;
uint64_t pretend_protected; // how often it was asked for
static char *page_at(int p) { return g->ram + (g->im.data - g->im.base) + (size_t)p * PG; }
static int written(void) { // the first such page that is not as it was
    for (int p = 0; p < PGS; p++) if (shut[p] && memcmp(page_at(p), as[p], PG)) return p;
    return -1;
}
hv_return_t hv_vm_protect(uint64_t at, size_t n, uint64_t prot) {
    pretend_protected++;
    if (!g || maps != 2 || n != PG || at < g->im.data || at + n > g->im.end || (at - g->im.data) % PG || prot != 1 && prot != 3) return 1;
    int p = (at - g->im.data) / PG;
    if ((shut[p] = prot == 1)) memcpy(as[p], page_at(p), PG);
    return 0;
}
hv_return_t hv_vm_map(void *p, uint64_t at, size_t n, uint64_t prot) {
    static char *alone; // that page when it is mapped by itself, only to be run (runner/walls/apple.c)
    static uint64_t alone_at;
    if (!maps && prot == HV_MEMORY_EXEC && n == PG) return alone = p, alone_at = at, 0;
    if (maps > 1 || prot != (maps ? 3 : 5)) return 1;
    if (!maps) {
        char *front = 0;
        if (n > PG && *(uint32_t *)p == 0xd518211f) front = p, p = front + PG, at += PG; // it begins by emptying a key
        else if (alone && alone_at + PG == at) front = alone;
        alone = 0;
        for (g = guests; g < guests + nguests && g->ram != p; g++) ;
        if (g == guests + 64) return g = 0, 1;
        if (g == guests + nguests) nguests++;
        else if (!same_memory(g)) end(g);
        g->ram = p, g->im.base = at, g->front = front;
    } else g->im.end = at + n, g->im.data = at, memset(shut, 0, sizeof shut), held = 0;
    maps++;
    return 0;
}
hv_return_t hv_vm_unmap(uint64_t at, size_t n) { (void)at, (void)n; if (!maps) return 1; maps--; return 0; }
hv_return_t hv_vcpu_create(hv_vcpu_t *c, hv_vcpu_exit_t **e, void *q) { (void)q; *c = 0; *e = &ex; memset(&R, 0, sizeof R); memset(sysr, 0, sizeof sysr); return 0; }
hv_return_t hv_vcpu_destroy(hv_vcpu_t c) { (void)c; while (nguests) end(guests + --nguests); g = 0; return 0; }
// The instructions on the wall's own page. A process could not run them, so they are played here.
// Says 1 if they left with an hvc.
static int privileged(void) {
    while (g->front && R.pc >= g->im.base - PG && R.pc < g->im.base) {
        uint32_t in = *(uint32_t *)(g->front + (R.pc - (g->im.base - PG)));
        int half = in >> 21 & 3;
        if (in >= 0xd518211f && in <= 0xd518233f && (in & 0x1f) == 0x1f) keyless |= 1 << ((in >> 8 & 3) - 1) * 4 + (in >> 5 & 3);
        else if (in == 0xd508831f) forgot = !(sysr[HV_SYS_REG_SCTLR_EL1] & 1);
        else if (in == 0xd5033b9f) forgot += forgot == 1;
        else if (in == 0xd5033fdf || in == 0xd508871f) ; // isb; and tlbi vmalle1, which forgets on this core only
        else if (in == 0xd5181000) sysr[HV_SYS_REG_SCTLR_EL1] = R.x[0];
        else if ((in & 0xff80001f) == 0xd2800000) R.x[0] = (uint64_t)(in >> 5 & 0xffff) << 16 * half;
        else if ((in & 0xff80001f) == 0xf2800000) R.x[0] = (R.x[0] & ~(0xffffull << 16 * half)) | (uint64_t)(in >> 5 & 0xffff) << 16 * half;
        else if (in >> 26 == 5) { R.pc += (uint64_t)((int64_t)(int32_t)(in << 6) >> 4); continue; }
        else if ((in & 0xffe0001f) == 0xd4000002) {
            memset(&ex, 0, sizeof ex), ex.reason = HV_EXIT_REASON_EXCEPTION, ex.exception.syndrome = 0x16ull << 26 | 1 << 25 | (in >> 5 & 0xffff);
            return R.pc += 4, 1;
        } else return 0;
        R.pc += 4;
    }
    return 0;
}
hv_return_t hv_vcpu_run(hv_vcpu_t c) {
    (void)c;
    if (!g || maps != 2) return 4;
    if (!held && privileged()) return 0;
    if (!g->proc) {
        char err[256], *mem;
        size_t all = g->im.end - g->im.base;
        g->im.entry = R.pc;
        g->im.start = g->ram;
        if (!(g->proc = process_machine.open(&g->im, &mem, err))) return 1;
        // The same pages at the caller's address too. The machine keeps its own view: it needs it to start again after a crash.
        if (mmap(g->ram, all, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_FIXED, ((struct proc *)g->proc)->fd, 0) != g->ram) return 2;
    }
    if (held) goto say;
    if (written() >= 0) fprintf(stderr, "pretend: the outside wrote to page %d, which is read-only\n", written()), abort();
    pretend_remembered += fresh && (forgot != 2 || keyless != 1023);
    fresh = forgot = keyless = 0;
    uint64_t cpu;
    int e = process_machine.run(g->proc, &R, !g->started, 0, &stop_now, &cpu);
    computed_ns += cpu;
    if (e == M_HOST) return 3;
    if (e == M_TURN) __atomic_store_n(&stop_now, 0, __ATOMIC_SEQ_CST);
    if (e == 1) g->started = 1;
    memset(&over, 0, sizeof over);
    over.reason = e == M_TURN ? HV_EXIT_REASON_CANCELED : HV_EXIT_REASON_EXCEPTION;
    over.exception.syndrome = e >= 0 ? 0x16ull << 26 | 1 << 25 | e : 0x24ull << 26;
say:;
    int p = written();
    held = p >= 0;
    ex = over;
    if (held) ex.reason = HV_EXIT_REASON_EXCEPTION, ex.exception.syndrome = 0x24ull << 26, ex.exception.physical_address = g->im.data + (uint64_t)p * PG;
    return 0;
}
hv_return_t hv_vcpus_exit(hv_vcpu_t *c, uint32_t n) { (void)c, (void)n; __atomic_store_n(&stop_now, 1, __ATOMIC_SEQ_CST); struct guest *now = g; if (now && now->proc) process_machine.kick(now->proc); return 0; }
bool pretend_timer_masked, pretend_debug_trapped;
hv_return_t hv_vcpu_set_trap_debug_reg_accesses(hv_vcpu_t c, bool on) { (void)c; pretend_debug_trapped = on; return 0; }
hv_return_t hv_vcpu_set_vtimer_mask(hv_vcpu_t c, bool masked) { (void)c; pretend_timer_masked = masked; return 0; }
hv_return_t hv_vcpu_get_exec_time(hv_vcpu_t c, uint64_t *t) { (void)c; *t = computed_ns; return 0; }
static uint64_t *reg(hv_reg_t r) { return r < 31 ? R.x + r : r == HV_REG_PC ? &R.pc : r == HV_REG_FPCR ? &R.fpcr : r == HV_REG_FPSR ? &R.fpsr : &R.flags; }
// New registers: the caller gave up a run that had stopped at a page. On a Mac the guest would not have got any further.
static void give_up(void) {
    for (int p = 0; held && p < PGS; p++) if (shut[p]) memcpy(page_at(p), as[p], PG);
    held = 0;
}
hv_return_t hv_vcpu_set_reg(hv_vcpu_t c, hv_reg_t r, uint64_t v) { (void)c; give_up(); fresh = 1; *reg(r) = v; return 0; }
hv_return_t hv_vcpu_get_reg(hv_vcpu_t c, hv_reg_t r, uint64_t *v) { (void)c; *v = *reg(r) | (r == HV_REG_CPSR ? 0x3c5 : 0); return 0; }
static uint64_t *sreg(hv_sys_reg_t r) { return r == HV_SYS_REG_SP_EL1 ? &R.sp : r == HV_SYS_REG_TPIDR_EL0 ? &R.thread : sysr + r; }
hv_return_t hv_vcpu_set_sys_reg(hv_vcpu_t c, hv_sys_reg_t r, uint64_t v) { (void)c; *sreg(r) = v; return 0; }
hv_return_t hv_vcpu_get_sys_reg(hv_vcpu_t c, hv_sys_reg_t r, uint64_t *v) { (void)c; *v = *sreg(r); return 0; }
hv_return_t hv_vcpu_set_simd_fp_reg(hv_vcpu_t c, hv_simd_fp_reg_t r, hv_simd_fp_uchar16_t v) { (void)c; memcpy(R.v + 2 * r, &v, 16); return 0; }
hv_return_t hv_vcpu_get_simd_fp_reg(hv_vcpu_t c, hv_simd_fp_reg_t r, hv_simd_fp_uchar16_t *v) { (void)c; memcpy(v, R.v + 2 * r, 16); return 0; }
