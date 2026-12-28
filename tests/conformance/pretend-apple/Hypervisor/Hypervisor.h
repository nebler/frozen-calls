// NOT Apple's hypervisor. Just enough of its interface, played by process.c, to compile and run apple.c on Linux and
// find mistakes in it before it reaches a Mac. A result here says nothing about Apple's hypervisor itself.
#pragma once
#define PRETEND_SYS_REGS_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <time.h>
#define CLOCK_UPTIME_RAW CLOCK_MONOTONIC
uint64_t pretend_computed(void); // the guest computes in another process here, and on the calling thread on a Mac
static inline uint64_t clock_gettime_nsec_np(clockid_t c) {
    if (c == CLOCK_THREAD_CPUTIME_ID) return pretend_computed();
    struct timespec t;
    clock_gettime(c, &t);
    return t.tv_sec * 1000000000ull + t.tv_nsec;
}
typedef int32_t hv_return_t;
typedef uint64_t hv_vcpu_t;
typedef uint8_t hv_simd_fp_uchar16_t __attribute__((vector_size(16)));
typedef enum { HV_REG_X0, HV_REG_PC = 31, HV_REG_FPCR, HV_REG_FPSR, HV_REG_CPSR } hv_reg_t;
typedef enum { HV_SIMD_FP_REG_Q0 } hv_simd_fp_reg_t;
typedef enum {
    HV_SYS_REG_SP_EL1, HV_SYS_REG_TPIDR_EL0, HV_SYS_REG_ELR_EL1, HV_SYS_REG_SPSR_EL1, HV_SYS_REG_VBAR_EL1, HV_SYS_REG_TTBR0_EL1,
    HV_SYS_REG_TTBR1_EL1, HV_SYS_REG_TCR_EL1, HV_SYS_REG_MAIR_EL1, HV_SYS_REG_SCTLR_EL1, HV_SYS_REG_TPIDR_EL1, HV_SYS_REG_TPIDRRO_EL0,
    HV_SYS_REG_CPACR_EL1, HV_SYS_REG_SP_EL0, HV_SYS_REG_ESR_EL1, HV_SYS_REG_FAR_EL1, HV_SYS_REG_PAR_EL1, HV_SYS_REG_AFSR0_EL1,
    HV_SYS_REG_AFSR1_EL1, HV_SYS_REG_CONTEXTIDR_EL1, HV_SYS_REG_AMAIR_EL1, HV_SYS_REG_CNTKCTL_EL1, HV_SYS_REG_CSSELR_EL1,
    HV_SYS_REG_CNTV_CTL_EL0, HV_SYS_REG_CNTV_CVAL_EL0,
    HV_SYS_REG_APIAKEYLO_EL1, HV_SYS_REG_APIAKEYHI_EL1, HV_SYS_REG_APIBKEYLO_EL1, HV_SYS_REG_APIBKEYHI_EL1, HV_SYS_REG_APDAKEYLO_EL1, HV_SYS_REG_APDAKEYHI_EL1,
    HV_SYS_REG_APDBKEYLO_EL1, HV_SYS_REG_APDBKEYHI_EL1, HV_SYS_REG_APGAKEYLO_EL1, HV_SYS_REG_APGAKEYHI_EL1,
    HV_SYS_REG_TPIDR2_EL0, HV_SYS_REG_SCXTNUM_EL0, HV_SYS_REG_SCXTNUM_EL1, PRETEND_SYS_REGS
} hv_sys_reg_t;
enum { HV_MEMORY_READ = 1, HV_MEMORY_WRITE = 2, HV_MEMORY_EXEC = 4 };
enum { HV_EXIT_REASON_CANCELED, HV_EXIT_REASON_EXCEPTION, HV_EXIT_REASON_VTIMER_ACTIVATED, HV_EXIT_REASON_UNKNOWN };
typedef struct { uint32_t reason; struct { uint64_t syndrome, virtual_address, physical_address; } exception; } hv_vcpu_exit_t;
hv_return_t hv_vm_create(void *), hv_vm_destroy(void), hv_vm_map(void *, uint64_t, size_t, uint64_t), hv_vm_unmap(uint64_t, size_t), hv_vm_protect(uint64_t, size_t, uint64_t);
hv_return_t hv_vcpu_create(hv_vcpu_t *, hv_vcpu_exit_t **, void *), hv_vcpu_destroy(hv_vcpu_t), hv_vcpu_run(hv_vcpu_t);
hv_return_t hv_vcpus_exit(hv_vcpu_t *, uint32_t), hv_vcpu_get_exec_time(hv_vcpu_t, uint64_t *);
extern uint64_t pretend_remembered; // runs with new registers before which the guest did not forget all translations, or did not empty the ten halves of the keys
extern bool pretend_timer_masked; // the guest here has no timer; a test may say that it rang, which masks it as on a Mac
hv_return_t hv_vcpu_set_vtimer_mask(hv_vcpu_t, bool), hv_vcpu_set_trap_debug_reg_accesses(hv_vcpu_t, bool);
extern bool pretend_debug_trapped; // only noted: the guest here is an ordinary process, which has no such registers
hv_return_t hv_vcpu_set_reg(hv_vcpu_t, hv_reg_t, uint64_t), hv_vcpu_get_reg(hv_vcpu_t, hv_reg_t, uint64_t *);
hv_return_t hv_vcpu_set_sys_reg(hv_vcpu_t, hv_sys_reg_t, uint64_t), hv_vcpu_get_sys_reg(hv_vcpu_t, hv_sys_reg_t, uint64_t *);
hv_return_t hv_vcpu_set_simd_fp_reg(hv_vcpu_t, hv_simd_fp_reg_t, hv_simd_fp_uchar16_t);
hv_return_t hv_vcpu_get_simd_fp_reg(hv_vcpu_t, hv_simd_fp_reg_t, hv_simd_fp_uchar16_t *);
