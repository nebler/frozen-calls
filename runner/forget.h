// What a program could leave in Apple's virtual processor for the next one, beside memory and the registers that every
// wall puts back. For both walls that use Apple's hypervisor: wall.c and walls/apple.c. See docs/leftovers.md.
#pragma once
#include <Hypervisor/Hypervisor.h>
#include <libkern/OSCacheControl.h>
#include <stdint.h>
#include <string.h>
// Translations. The processor remembers them, and a program can load page tables of its own: without this the next call
// would find its memory, and its code, where the last one wanted them. Apple's framework has no function for it, so a
// few instructions of ours do it inside. They lie on a page of our own in front of each program, which no program can
// write, and they run with translation off: their address is then the place itself, whatever the processor remembers.
// The "is" is needed: the processor's memory is one for each core, and macOS moves this thread between them.
enum {
    TLBI_VMALLE1IS = 0xd508831f,
    DSB_ISH = 0xd5033b9f,
    ISB = 0xd5033fdf,
    MSR_SCTLR_X0 = 0xd5181000,
    HVC_8 = 0xd4000102,
    MOV_X0 = 0xd2800000,  // x0 = 16 bits
    KEEP_X0 = 0xf2800000, // the same, and the other bits stay
    B = 0x14000000,
    NO_KEY = 0xd518211f, // the first of ten: one half of a key for signed pointers becomes 0
    ENTER = 16,          // the word at which the way into a computer starts. In front of it: only forget, and leave
    OUR_PAGE = 16384,
    NO_TRANSLATION = 0x30d00980, // SCTLR_EL1 of a processor that has just started
};
// Forgets. The ten halves of the keys for signed pointers go too: an honest program has none, but two others could pass
// numbers in them. From inside that takes 0.03 us, from outside 0.4. A call that goes on finds them empty as well.
static inline int forget_code(uint32_t *code) {
    int n = 0;
    for (int i = 0; i < 10; i++)
        code[n++] = NO_KEY + ((i / 4) << 8 | (i % 4) << 5); // APIAKEYLO_EL1 to APGAKEYHI_EL1
    code[n++] = TLBI_VMALLE1IS, code[n++] = DSB_ISH, code[n++] = ISB;
    return n;
}
// `ours`: that page, as we see it.
static inline void forget_page(char *ours) {
    uint32_t *code = (uint32_t *)ours;
    code[forget_code(code)] = HVC_8;
    sys_icache_invalidate(ours, OUR_PAGE);
}
// Writes the way into a computer behind it: forget, turn translation on as `sctlr` says, and go to `to`. x0 is 0 again
// then. `at`: the page's address inside. Gives back where to start, with translation off.
static inline uint64_t forget_and_enter(char *ours, uint64_t at, uint64_t sctlr, uint64_t to) {
    uint32_t *code = (uint32_t *)ours + ENTER, n = forget_code(code);
    uint64_t start = at + ENTER * 4;
    for (int i = 0; i < 4; i++)
        code[n++] = (i ? KEEP_X0 : MOV_X0) | i << 21 | (uint32_t)(sctlr >> 16 * i & 0xffff) << 5;
    code[n++] = MSR_SCTLR_X0, code[n++] = ISB, code[n++] = MOV_X0;
    code[n] = B | (uint32_t)((to - (start + n * 4)) / 4 & 0x3ffffff);
    sys_icache_invalidate(ours, OUR_PAGE);
    return start;
}
// Only forgets, for a computer that does not start on our page. All registers but four stay. 1 = done
static inline int forget_now(hv_vcpu_t cpu, hv_vcpu_exit_t *ex, uint64_t at, hv_return_t (*run)(hv_vcpu_t)) {
    hv_return_t r = hv_vcpu_set_reg(cpu, HV_REG_PC, at);
    r |= hv_vcpu_set_reg(cpu, HV_REG_CPSR, 0x3c5);
    r |= hv_vcpu_set_sys_reg(cpu, HV_SYS_REG_SCTLR_EL1, NO_TRANSLATION);
    r |= hv_vcpu_set_sys_reg(cpu, HV_SYS_REG_CNTV_CTL_EL0, 0); // or the last program's timer could ring here
    for (int i = 0; !r && i < 1000; i++) { // a stop that was meant for an earlier turn may come first
        r = run(cpu);
        if (!r && ex->reason == HV_EXIT_REASON_EXCEPTION)
            return ex->exception.syndrome >> 26 == 0x16 && (ex->exception.syndrome & 0xffff) == 8;
    }
    return 0;
}
// Breakpoints, watchpoints and their control: an honest program never touches them. One that does leaves the computer,
// and has crashed. So nothing gets into them, and nothing has to be put back.
static inline hv_return_t no_debug_registers(hv_vcpu_t cpu) {
    return hv_vcpu_set_trap_debug_reg_accesses(cpu, true);
}
// Registers that change nothing for an honest program, but could carry numbers from one call to the next. The outside
// puts them back. Known to macOS 15.2 and later: TPIDR2_EL0, SCXTNUM_EL0, SCXTNUM_EL1. As numbers, so that an older SDK
// can build this. An older macOS refuses them by name; there nobody can put them back from here.
#ifdef __APPLE__
#define NEWER 0xde85, 0xde87, 0xc687
#else
#define NEWER HV_SYS_REG_TPIDR2_EL0, HV_SYS_REG_SCXTNUM_EL0, HV_SYS_REG_SCXTNUM_EL1
#endif
