// See Hypervisor/Hypervisor.h: Apple's functions played by the process machine.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#define machine process_machine
#include "../../../runner/walls/process.c"
#undef machine
#include "Hypervisor/Hypervisor.h"
static struct image im;
static void *proc;
static char *ram[2];
static struct regs R;
static uint64_t sysr[PRETEND_SYS_REGS];
static hv_vcpu_exit_t ex;
static int vm, maps, started, stop_now;
static uint64_t computed_ns;
uint64_t pretend_computed(void) { return computed_ns; }
hv_return_t hv_vm_create(void *c) { (void)c; return vm++ ? (vm--, 0xfae94002) : 0; }
hv_return_t hv_vm_destroy(void) { vm = maps = 0; return 0; }
hv_return_t hv_vm_map(void *p, uint64_t at, size_t n, uint64_t prot) {
    if (maps > 1 || prot != (maps ? 3 : 5)) return 1;
    if (!maps) im.base = at; else im.end = at + n, im.data = at;
    ram[maps++] = p;
    return 0;
}
hv_return_t hv_vcpu_create(hv_vcpu_t *c, hv_vcpu_exit_t **e, void *q) { (void)q; *c = 0; *e = &ex; memset(&R, 0, sizeof R); memset(sysr, 0, sizeof sysr); started = 0; return 0; }
hv_return_t hv_vcpu_destroy(hv_vcpu_t c) { (void)c; if (proc) process_machine.close(proc); proc = 0; return 0; }
hv_return_t hv_vcpu_run(hv_vcpu_t c) {
    (void)c;
    if (!proc) {
        char err[256], *mem;
        size_t all = im.end - im.base;
        im.entry = R.pc;
        im.start = ram[0];
        if (!(proc = process_machine.open(&im, &mem, err))) return 1;
        // The same pages at the caller's address too. The machine keeps its own view: it needs it to start again after a crash.
        if (mmap(ram[0], all, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_FIXED, ((struct proc *)proc)->fd, 0) != ram[0]) return 2;
    }
    uint64_t cpu;
    int e = process_machine.run(proc, &R, !started, 0, &stop_now, &cpu);
    computed_ns += cpu;
    if (e == M_HOST) return 3;
    if (e == M_TURN) __atomic_store_n(&stop_now, 0, __ATOMIC_SEQ_CST);
    if (e == 1) started = 1;
    ex.reason = e == M_TURN ? HV_EXIT_REASON_CANCELED : HV_EXIT_REASON_EXCEPTION;
    ex.exception.syndrome = e >= 0 ? 0x16ull << 26 | 1 << 25 | e : 0x24ull << 26;
    return 0;
}
hv_return_t hv_vcpus_exit(hv_vcpu_t *c, uint32_t n) { (void)c, (void)n; __atomic_store_n(&stop_now, 1, __ATOMIC_SEQ_CST); if (proc) process_machine.kick(proc); return 0; }
hv_return_t hv_vcpu_get_exec_time(hv_vcpu_t c, uint64_t *t) { (void)c; *t = computed_ns; return 0; }
static uint64_t *reg(hv_reg_t r) { return r < 31 ? R.x + r : r == HV_REG_PC ? &R.pc : r == HV_REG_FPCR ? &R.fpcr : r == HV_REG_FPSR ? &R.fpsr : &R.flags; }
hv_return_t hv_vcpu_set_reg(hv_vcpu_t c, hv_reg_t r, uint64_t v) { (void)c; *reg(r) = v; return 0; }
hv_return_t hv_vcpu_get_reg(hv_vcpu_t c, hv_reg_t r, uint64_t *v) { (void)c; *v = *reg(r) | (r == HV_REG_CPSR ? 0x3c5 : 0); return 0; }
static uint64_t *sreg(hv_sys_reg_t r) { return r == HV_SYS_REG_SP_EL1 ? &R.sp : r == HV_SYS_REG_TPIDR_EL0 ? &R.thread : sysr + r; }
hv_return_t hv_vcpu_set_sys_reg(hv_vcpu_t c, hv_sys_reg_t r, uint64_t v) { (void)c; *sreg(r) = v; return 0; }
hv_return_t hv_vcpu_get_sys_reg(hv_vcpu_t c, hv_sys_reg_t r, uint64_t *v) { (void)c; *v = *sreg(r); return 0; }
hv_return_t hv_vcpu_set_simd_fp_reg(hv_vcpu_t c, hv_simd_fp_reg_t r, hv_simd_fp_uchar16_t v) { (void)c; memcpy(R.v + 2 * r, &v, 16); return 0; }
hv_return_t hv_vcpu_get_simd_fp_reg(hv_vcpu_t c, hv_simd_fp_reg_t r, hv_simd_fp_uchar16_t *v) { (void)c; memcpy(v, R.v + 2 * r, 16); return 0; }
