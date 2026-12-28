// Runs actors, each call in a computer of its own. One VM and one processor per process, reset completely between
// computers. Several program images can be loaded; the machine sees the memory of one at a time.
#include <Hypervisor/Hypervisor.h>
#include <libkern/OSCacheControl.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include "elf.h"
#include "wall.h"
#define OK(x)                                                                                                          \
    do {                                                                                                               \
        hv_return_t r_ = (x);                                                                                          \
        if (r_) {                                                                                                      \
            fprintf(stderr, "%s failed %x line %d\n", #x, r_, __LINE__);                                               \
            exit(2);                                                                                                   \
        }                                                                                                              \
    } while (0)
// How long the processor has really worked for the computers: a busy machine does not count against a call.
static hv_vcpu_t cpu;
static u worked(void) {
    static mach_timebase_info_data_t b;
    u t = 0;
    if (!b.denom)
        mach_timebase_info(&b);
    hv_vcpu_get_exec_time(cpu, &t);
    return t * b.numer / b.denom;
}
static u now(void) {
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}
static hv_vcpu_exit_t *ex;
static const hv_sys_reg_t SR[] = {
    HV_SYS_REG_SP_EL1,    HV_SYS_REG_ELR_EL1,        HV_SYS_REG_SPSR_EL1,     HV_SYS_REG_VBAR_EL1,
    HV_SYS_REG_TTBR0_EL1, HV_SYS_REG_TTBR1_EL1,      HV_SYS_REG_TCR_EL1,      HV_SYS_REG_MAIR_EL1,
    HV_SYS_REG_SCTLR_EL1, HV_SYS_REG_TPIDR_EL0,      HV_SYS_REG_TPIDR_EL1,    HV_SYS_REG_TPIDRRO_EL0,
    HV_SYS_REG_CPACR_EL1, HV_SYS_REG_SP_EL0,         HV_SYS_REG_ESR_EL1,      HV_SYS_REG_FAR_EL1,
    HV_SYS_REG_PAR_EL1,   HV_SYS_REG_CONTEXTIDR_EL1, HV_SYS_REG_AFSR0_EL1,    HV_SYS_REG_AFSR1_EL1,
    HV_SYS_REG_AMAIR_EL1, HV_SYS_REG_CNTKCTL_EL1,    HV_SYS_REG_CNTV_CTL_EL0, HV_SYS_REG_CNTV_CVAL_EL0,
    HV_SYS_REG_CSSELR_EL1};
enum { NS = sizeof SR / sizeof *SR, RG = 35, RW = RG + 64 + NS, BOXALL = 65536, BOXCAP = WALL_BOX };
struct mail {
    u len, trap, used, no_memory;
    // the lowest address of the stack, and where the program notes how far down it is in use. 0: not said
    u low, parked;
    u pad[2];
    char box[BOXCAP];
};
enum { PC = 31, CPSR = 34, BLOCK = 128, PAGE = 16384, PW = PAGE / 8, MOST_PAGES = (4 << 20) / PAGE };
struct image {
    u id, at[3], ro, rw, words; // at: where it lies, where its data starts, where its memory ends
    char *ram; // code and data, behind a page of ours (`forget`). The data is as at the start while no computer runs
    u *base, regs[RW]; // the data and the registers of a freshly started computer
    char *empty;       // for each BLOCK words of `base`: whether all of them are zero
    // With wall_lock_pages the computers may only read a page of their memory until one of them writes there. So a page
    // that is not open is as at the start, and nobody has to look at it. Without it all of them are open. unused: how
    // many computers in a row have left an open page as it was.
    char open[MOST_PAGES];
    uint16_t unused[MOST_PAGES];
};
static struct comp *stays;              // the computer whose memory is still in place although it does not run
static int noted;                       // its changes are written down already
static u dead[2];                       // the words below its stack in use, which nobody will read again
static char differs[(1 << 19) / BLOCK]; // while `noted`: which blocks behind the box are not as at the start
static struct image **all, *here;       // all[0]: the one of wall_boot. here: the one the machine sees
static int nall;
static u regs[RW], power_on[RW], *regs0, *W, *base, words; // the last four belong to `here`
static struct chg tmp[1 << 19];
int wall_lock_pages;
u wall_image, wall_slice_ns = 5000000, wall_boot_ns, wall_heap_used;
u wall_private_bytes(void) {
    return all[0]->rw;
}
const u *wall_fresh(const struct image *im, u *n) {
    im = im ? im : all[0];
    *n = im->words;
    return im->base;
}
u wall_code_bytes(void) {
    return all[0]->ro;
}
static _Atomic u started; // when the running computer got its turn, 0 when none runs
static void *ticker(void *p) {
    for (;;) {
        usleep(wall_slice_ns < 1000000 ? 1 + wall_slice_ns / 1000 : 1000);
        u s = started;
        if (s && now() - s > wall_slice_ns)
            hv_vcpus_exit(&cpu, 1);
    }
    return 0;
}
static void rd(u *r) {
    for (int i = 0; i < RG; i++)
        hv_vcpu_get_reg(cpu, HV_REG_X0 + i, r + i);
    for (int i = 0; i < 32; i++)
        hv_vcpu_get_simd_fp_reg(cpu, HV_SIMD_FP_REG_Q0 + i, (hv_simd_fp_uchar16_t *)(r + RG + 2 * i));
    for (int i = 0; i < NS; i++)
        hv_vcpu_get_sys_reg(cpu, SR[i], r + RG + 64 + i);
}
static void wr(const u *r) {
    for (int i = 0; i < RG; i++)
        hv_vcpu_set_reg(cpu, HV_REG_X0 + i, r[i]);
    for (int i = 0; i < 32; i++) {
        hv_simd_fp_uchar16_t q;
        memcpy(&q, r + RG + 2 * i, 16);
        hv_vcpu_set_simd_fp_reg(cpu, HV_SIMD_FP_REG_Q0 + i, q);
    }
    for (int i = 0; i < NS; i++)
        hv_vcpu_set_sys_reg(cpu, SR[i], r[RG + 64 + i]);
}
#ifdef server_time // the kill test makes computers fail
__attribute__((weak)) hv_return_t test_run(hv_vcpu_t c) {
    return hv_vcpu_run(c);
}
#else
#define test_run hv_vcpu_run
#endif
static void page(struct image *im, u p, int open) {
    im->unused[p] = 0;
    im->open[p] = open || !wall_lock_pages;
    if (wall_lock_pages) // without it nothing calls hv_vm_protect
        OK(hv_vm_protect(im->at[1] + p * PAGE, PAGE, HV_MEMORY_READ | (open ? HV_MEMORY_WRITE : 0)));
}
static void write_to(u from, u to) { // the outside is about to write to these words
    for (u p = from / PW; p * PW < to; p++)
        if (!here->open[p])
            page(here, p, 1);
}
// Whether it stopped at the first write to a page. Then the page is open now, and it can go on.
static int opened(void) {
    u s = ex->exception.syndrome, a = ex->exception.physical_address - here->at[1];
    if (ex->reason != HV_EXIT_REASON_EXCEPTION || s >> 26 != 0x24 || a >= here->rw || here->open[a / PAGE])
        return 0;
    page(here, a / PAGE, 1);
    return 1;
}
// Forgetting. The processor remembers translations, and a program can load page tables of its own: without this the
// next call would find its memory, and its code, where the last one wanted them. Apple's framework has no function for
// it, so a few instructions of ours do it inside. They lie on a page of our own in front of each program, which no
// program can write, and they run with translation off: their address is then the place itself, whatever the processor
// remembers. The "is" is needed: the processor's memory is one for each core, and macOS moves this thread between them.
enum {
    TLBI_VMALLE1IS = 0xd508831f,
    DSB_ISH = 0xd5033b9f,
    ISB = 0xd5033fdf,
    MSR_SCTLR_X0 = 0xd5181000,
    HVC_8 = 0xd4000102,
    MOV_X0 = 0xd2800000,  // x0 = 16 bits
    KEEP_X0 = 0xf2800000, // the same, and the other bits stay
    B = 0x14000000,
    ENTER = 16, // the word at which the way into a computer starts. In front of it: only forget, and leave
};
static void set_sys(u *r, hv_sys_reg_t which, u v) {
    for (int i = 0; i < NS; i++)
        if (SR[i] == which)
            r[RG + 64 + i] = v;
}
static u get_sys(const u *r, hv_sys_reg_t which) {
    for (int i = 0; i < NS; i++)
        if (SR[i] == which)
            return r[RG + 64 + i];
    return 0;
}
static void our_page(struct image *im) {
    static const uint32_t only[] = {TLBI_VMALLE1IS, DSB_ISH, ISB, HVC_8};
    memcpy(im->ram - PAGE, only, sizeof only);
    sys_icache_invalidate(im->ram - PAGE, PAGE);
}
// From now on every computer of this program starts on our page: it forgets, turns translation on as the program had
// it, and goes to where the program waits. x0 is 0 again then, as all of them are.
static void enter_through_us(struct image *im) {
    uint32_t *at = (uint32_t *)(im->ram - PAGE) + ENTER, n = 0;
    u here_is = im->at[0] - PAGE + ENTER * 4, sctlr = get_sys(im->regs, HV_SYS_REG_SCTLR_EL1), to = im->regs[PC];
    at[n++] = TLBI_VMALLE1IS, at[n++] = DSB_ISH, at[n++] = ISB;
    for (int i = 0; i < 4; i++)
        at[n++] = (i ? KEEP_X0 : MOV_X0) | i << 21 | (uint32_t)(sctlr >> 16 * i & 0xffff) << 5;
    at[n++] = MSR_SCTLR_X0, at[n++] = ISB, at[n++] = MOV_X0;
    at[n] = B | (uint32_t)((to - (here_is + n * 4)) / 4 & 0x3ffffff);
    sys_icache_invalidate(im->ram - PAGE, PAGE);
    set_sys(im->regs, HV_SYS_REG_SCTLR_EL1, sctlr & ~1ull);
    im->regs[PC] = here_is;
}
// For a computer that does not start there: one that boots, and one that goes on in the middle of computing.
static int forget(void) {
    hv_return_t r = hv_vcpu_set_reg(cpu, HV_REG_PC, here->at[0] - PAGE);
    r |= hv_vcpu_set_reg(cpu, HV_REG_CPSR, 0x3c5);
    r |= hv_vcpu_set_sys_reg(cpu, HV_SYS_REG_SCTLR_EL1, 0x30d00980);
    r |= hv_vcpu_set_sys_reg(cpu, HV_SYS_REG_CNTV_CTL_EL0, 0); // or the last program's timer could ring here
    for (int i = 0; !r && i < 1000; i++) { // a stop that was meant for an earlier turn may come first
        r = test_run(cpu);
        if (!r && ex->reason == HV_EXIT_REASON_EXCEPTION)
            return ex->exception.syndrome >> 26 == 0x16 && (ex->exception.syndrome & 0xffff) == 8;
    }
    return 0;
}
enum { TIMER_RANG = -200 };
static int run(void) {
    hv_return_t r;
    started = now();
    do
        r = test_run(cpu);
    while (!r && opened());
    started = 0;
    if (r)
        return -3; // not the call's doing: it starts from memory alone, never with registers of its own
    if (ex->reason == HV_EXIT_REASON_CANCELED)
        return -1;
    if (ex->reason == HV_EXIT_REASON_VTIMER_ACTIVATED) { // only a program that set its own timer gets here: its crash
        hv_vcpu_set_vtimer_mask(cpu, 0);                 // or the next one that rings would not be heard
        return TIMER_RANG;
    }
    if (ex->reason != HV_EXIT_REASON_EXCEPTION)
        return -2;
    u s = ex->exception.syndrome;
    return s >> 26 == 0x16 ? (int)(s & 0xffff) : -100 - (int)(s >> 26);
}
static void see(struct image *im) {
    if (im == here)
        return;
    wall_leave();
    if (here) {
        OK(hv_vm_unmap(here->at[0] - PAGE, PAGE + here->ro));
        OK(hv_vm_unmap(here->at[1], here->rw));
    }
    here = im;
    if (!im)
        return;
    OK(hv_vm_map(im->ram - PAGE, im->at[0] - PAGE, PAGE + im->ro, HV_MEMORY_READ | HV_MEMORY_EXEC));
    OK(hv_vm_map(im->ram + im->ro, im->at[1], im->rw, HV_MEMORY_READ | HV_MEMORY_WRITE));
    for (u p = 0; p < im->rw / PAGE; p++)
        if (im->id && !im->open[p])
            page(im, p, 0);
    W = (u *)(im->ram + im->ro);
    base = im->base;
    regs0 = im->regs;
    words = im->words;
}
// Copies the program to where it runs. Every number in the file is checked: it may come from a store.
static const char *place(struct image *im, const char *elf, size_t n) {
    const u *at = im->at;
    Elf64_Ehdr h;
    if (at[0] % 16384 || at[1] % 16384 || at[2] % 16384 || at[0] < PAGE || at[0] >= at[1] || at[1] >= at[2] ||
        at[2] - at[1] < 2 * BOXALL || at[2] - at[0] > 64 << 20 || at[2] - at[1] > MOST_PAGES * PAGE ||
        (at[2] - at[1]) / 8 + RW > sizeof tmp / sizeof *tmp)
        return "its layout is not supported";
    if (n < sizeof h)
        return "it is not a program";
    memcpy(&h, elf, sizeof h);
    if (memcmp(elf, "\177ELF\2\1", 6) || h.e_phoff > n || h.e_phnum > (n - h.e_phoff) / sizeof(Elf64_Phdr) ||
        h.e_entry < at[0] || h.e_entry >= at[1])
        return "it is not a program";
    im->ro = at[1] - at[0];
    im->rw = at[2] - at[1];
    im->words = im->rw / 8;
    im->base = malloc(im->rw);
    im->empty = malloc(im->words / BLOCK);
    im->ram = mmap(0, PAGE + im->ro + im->rw, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    im->ram = im->ram == MAP_FAILED ? 0 : im->ram + PAGE;
    if (!im->base || !im->empty || !im->ram)
        return "there is no memory for it";
    our_page(im);
    for (int i = 0; i < h.e_phnum; i++) {
        Elf64_Phdr p;
        memcpy(&p, elf + h.e_phoff + i * sizeof p, sizeof p);
        if (p.p_type != PT_LOAD)
            continue;
        if (p.p_offset > n || p.p_filesz > n - p.p_offset || p.p_vaddr < at[0] || p.p_vaddr > at[2] ||
            p.p_filesz > at[2] - p.p_vaddr)
            return "a part of it lies outside";
        memcpy(im->ram + (p.p_vaddr - at[0]), elf + p.p_offset, p.p_filesz);
    }
    im->regs[PC] = h.e_entry;
    return 0;
}
// Whether BLOCK words are zero. The compiler tests many of them at a time.
static int none(const u *p) {
    u d = 0;
    for (int i = 0; i < BLOCK; i++)
        d |= p[i];
    return !d;
}
// Starts it once, up to the point where it waits for its first call. All its computers start from there.
static const char *warm(struct image *im) {
    static char text[100];
    memcpy(regs, power_on, sizeof regs);
    regs[PC] = im->regs[PC];
    regs[CPSR] = 0x3c5;
    set_sys(regs, HV_SYS_REG_SCTLR_EL1, 0x30d00980);
    if (!forget())
        return "the processor does not forget the programs before it";
    wr(regs);
    u t = now();
    int e;
    do // others do not wait for this turn to end
        e = run();
    while (e == -1 && now() - t < 10000000000);
    wall_boot_ns = now() - t;
    if (e != 1) {
        snprintf(text, sizeof text, "it does not start (%d, syndrome %llx, address %llx)", e, (u)ex->exception.syndrome,
                 (u)ex->exception.physical_address);
        return text;
    }
    memcpy(base, W, im->rw);
    for (u i = 0; i < words; i += BLOCK)
        im->empty[i / BLOCK] = none(base + i);
    rd(regs0);
    // The guest stops with all its registers parked in its memory. Every computer starts and continues from here.
    for (int i = 0; i < RG + 65; i++)
        if (regs0[i] && i != PC && i != CPSR)
            return "it does not park its registers";
    // These two read back the state of the hardware, not of the program.
    for (int i = 0; i < NS; i++)
        if (SR[i] == HV_SYS_REG_PAR_EL1 || SR[i] == HV_SYS_REG_CNTV_CTL_EL0)
            regs0[RG + 64 + i] = 0;
    // The program: where it lies, where it continues, and all of its memory. Equal in every kind of wall.
    u hh = 14695981039346656037ull, at[] = {im->at[0], im->at[1], im->at[2], regs0[PC]};
    for (int i = 0; i < 4; i++)
        hh = (hh ^ at[i]) * 1099511628211ull;
    for (u i = 0; i < (im->ro + im->rw) / 8; i++)
        hh = (hh ^ ((u *)im->ram)[i]) * 1099511628211ull;
    im->id = hh;
    enter_through_us(im);
    memset(W, 0, BOXALL);
    for (u p = 0; p < im->rw / PAGE; p++)
        page(im, p, 0);
    return 0;
}
struct image *wall_image_load(const void *elf, size_t n, const u at[3], const char **why) {
    struct image *im = calloc(1, sizeof *im), *before = here, *same;
    memcpy(im->at, at, sizeof im->at);
    if (!(*why = place(im, elf, n))) {
        sys_icache_invalidate(im->ram, im->ro);
        see(im);
        *why = warm(im);
    }
    same = *why ? 0 : wall_image_find(im->id);
    if (!*why && !same) {
        all = realloc(all, (nall + 1) * sizeof *all);
        return all[nall++] = im;
    }
    if (here == im)
        see(before);
    if (im->ram)
        munmap(im->ram - PAGE, PAGE + im->ro + im->rw);
    free(im->base);
    free(im->empty);
    free(im);
    return same;
}
struct image *wall_image_find(u id) {
    for (int i = 0; i < nall; i++)
        if (all[i]->id == id)
            return all[i];
    return 0;
}
u wall_image_id(const struct image *im) {
    return im ? im->id : wall_image;
}
void wall_image_place(const struct image *im, u at[3]) {
    memcpy(at, (im ? im : all[0])->at, sizeof im->at);
}
void wall_boot(const char *f) {
    OK(hv_vm_create(NULL));
    OK(hv_vcpu_create(&cpu, &ex, NULL));
    rd(power_on);
    char sym[999], *elf = 0;
    long n = 0;
    u at[3];
    FILE *o = fopen(f, "rb");
    if (!o || fseek(o, 0, SEEK_END) || (n = ftell(o)) < 0 || fseek(o, 0, SEEK_SET) || !(elf = malloc(n + 1)) ||
        fread(elf, 1, n, o) != n) {
        perror(f);
        exit(2);
    }
    fclose(o);
    snprintf(sym, 999, "%s.map", f);
    o = fopen(sym, "r");
    if (!o || fscanf(o, "%llx %llx %llx", &at[0], &at[1], &at[2]) != 3) {
        perror(sym);
        exit(2);
    }
    fclose(o);
    const char *why;
    struct image *im = wall_image_load(elf, n, at, &why);
    free(elf);
    if (!im) {
        fprintf(stderr, "%s: %s\n", f, why);
        exit(4);
    }
    wall_image = im->id;
    pthread_t th;
    pthread_create(&th, 0, ticker, 0);
}
int wall_fits(const struct image *im, const void *changes, uint32_t n) {
    u next = BOXALL / 8, end = (im ? im : all[0])->words;
    for (uint32_t i = 0; i < n; i++) {
        struct chg c;
        memcpy(&c, (const char *)changes + i * sizeof c, sizeof c);
        if (c.i < next || c.i >= end)
            return 0;
        next = (u)c.i + 1;
    }
    return 1;
}
int wall_check(const void *changes, uint32_t n) {
    return wall_fits(0, changes, n);
}
// Writes down in `c` what is different from a freshly started computer.
static void note(struct comp *c) {
    uint32_t n = 0;
    for (u i = BOXALL / 8, end; i < words; i = end) {
        end = i + BLOCK;
        differs[i / BLOCK] = 0;
        if (!here->open[i / PW] || here->empty[i / BLOCK] && none(W + i))
            continue;
        u from = i > dead[0] ? i : dead[0], to = end < dead[1] ? end : dead[1];
        if (from < to)
            memset(W + from, 0, (to - from) * 8);
        for (; i < end; i += 16) {
            u d = 0;
            for (int j = 0; j < 16; j++)
                d |= W[i + j] ^ base[i + j];
            if (!d)
                continue;
            differs[i / BLOCK] = 1;
            for (int j = 0; j < 16; j++)
                if (W[i + j] != base[i + j]) {
                    u x = W[i + j];
                    tmp[n++] = (struct chg){(uint32_t)(i + j), (uint32_t)x, (uint32_t)(x >> 32)};
                }
        }
    }
    // Only a computer stopped in the middle of computing has registers of its own. It is never saved.
    if (c->state == W_PREEMPTED) {
        rd(regs);
        for (int i = 0; i < RW; i++)
            if (regs[i] != regs0[i])
                tmp[n++] = (struct chg){(uint32_t)(words + i), (uint32_t)regs[i], (uint32_t)(regs[i] >> 32)};
    }
    if (n > c->cap || n < c->cap / 2) {
        free(c->c);
        c->cap = n;
        c->c = malloc(n * sizeof *tmp);
    }
    memcpy(c->c, tmp, n * sizeof *tmp);
    c->n = n;
}
// Puts the machine back to the freshly started one. Right after `note` it is known what is to do.
static void reset(void) {
    for (u p = 0; p < words / PW; p++) {
        if (!here->open[p])
            continue;
        int used = 0;
        for (u i = p * PW; i < (p + 1) * PW; i += BLOCK) {
            int empty = i < BOXALL / 8 || here->empty[i / BLOCK];
            if (noted && i >= BOXALL / 8 ? !differs[i / BLOCK]
                : empty                  ? none(W + i)
                                         : !memcmp(W + i, base + i, BLOCK * 8))
                continue;
            used = 1;
            if (empty)
                memset(W + i, 0, BLOCK * 8);
            else
                memcpy(W + i, base + i, BLOCK * 8);
        }
        if (used)
            here->unused[p] = 0;
        else if (++here->unused[p] == 1000) // a large call was here once
            page(here, p, 0);
    }
}
static void out(struct comp *c) {
    if (c && !noted) {
        note(c);
        noted = 1;
    }
    reset();
    noted = 0;
    dead[0] = dead[1] = 0;
}
void wall_leave(void) {
    struct comp *c = stays;
    stays = 0;
    if (c)
        out(c);
}
void wall_note(struct comp *c) {
    if (stays == c && !noted) {
        note(c);
        noted = 1;
    }
}
// What the program said about its stack when it asked. It may say anything: only words of its own memory count.
static void below_stack(const struct mail *m) {
    u low = m->low - here->at[1], at = m->parked - here->at[1], sp;
    dead[0] = dead[1] = 0;
    if (low % 8 || low < BOXALL || low >= here->rw || at % 8 || at < BOXALL || at >= here->rw)
        return;
    sp = W[at / 8] - here->at[1];
    if (sp < here->rw && sp > low)
        dead[0] = low / 8, dead[1] = sp / 8;
}
static char *copy(const void *p, size_t n) {
    char *d = malloc(n + 1);
    memcpy(d, p, n);
    return d;
}
static void forget_frame(struct comp *c) {
    free(c->frame);
    free(c->late);
    c->frame = c->late = 0;
    c->nframe = c->nlate = 0;
}
// Lets the computer run until something happens that this turn cannot settle. It may offer one frame and fetch its late
// answer once in a step: each starts its turn anew, so more would let it hold the processor.
static int run_on(struct comp *c, struct mail *m) {
    for (;;) {
        int e = run();
        if (e == 4 && !c->offered && m->len) {
            c->offered = 1;
            if (c->frames && m->len <= WALL_FRAME) {
                c->nframe = m->len;
                c->frame = copy(m->box, m->len);
            }
        } else if (c->late && (e == 5 && m->len != c->bound || e == 2 || e == 3 && !m->trap)) {
            m->len = 0; // it names another request than its frame's, or goes on without the answer: the frame is not
                        // used rightly
            return 6;
        } else if (e == 5 && c->late) {
            write_to(0, (sizeof *m - sizeof m->box + c->nlate + 7) / 8);
            memcpy(m->box, c->late, c->nlate);
            m->len = c->nlate;
            free(c->late);
            c->late = 0;
        } else
            return e;
    }
}
void wall_step(struct comp *c, const char *in, size_t n) {
    if (c->state != W_PREEMPTED && n > BOXCAP) { // nothing runs; this call is over
        wall_drop(c);
        c->state = W_TOO_LARGE;
        return;
    }
    int same = stays == c; // it goes on where it stopped: its memory is in place, and its registers are parked in there
    if (!same)
        wall_leave();
    see(c->image ? c->image : all[0]);
    stays = 0;
    noted = 0;
    dead[0] = dead[1] = 0;
    struct mail *m = (void *)W;
    if (!same) {
        memcpy(regs, regs0, sizeof regs);
        write_to(0, 1);
        for (uint32_t i = 0; i < c->n; i++) {
            u v = c->c[i].v0 | (u)c->c[i].v1 << 32, at = c->c[i].i;
            if (at >= words)
                regs[at - words] = v;
            else {
                if (!here->open[at / PW])
                    page(here, at / PW, 1);
                W[at] = v;
            }
        }
    }
    if (c->state == W_PREEMPTED) {
        write_to(0, c->len / 8);
        if (c->len)
            memcpy(W, c->box, c->len);
    } else {
        c->offered = 0;
        c->resumed = c->frame != 0;
        if (c->frame) { // a fresh computer: "go on", and the frame. The answer waits until it asks
            u go_on = 6;
            write_to(0, (sizeof *m - sizeof m->box + 8 + c->nframe + 7) / 8);
            memcpy(m->box, &go_on, 8);
            memcpy(m->box + 8, c->frame, c->nframe);
            m->len = 8 + c->nframe;
            c->bound = 0;
            if (c->nframe >= 8)
                memcpy(&c->bound, c->frame + c->nframe - 8, 8);
            forget_frame(c);
            c->late = copy(in, n);
            c->nlate = n;
        } else {
            write_to(0, (sizeof *m - sizeof m->box + n + 7) / 8);
            memcpy(m->box, in, n);
            m->len = n;
        }
    }
    free(c->box);
    c->box = 0;
    c->len = 0;
    int ready = c->state != W_PREEMPTED || forget();
    if (!same)
        wr(regs);
    u t = worked();
    int e = ready ? run_on(c, m) : -3;
    c->cpu += worked() - t;
    c->why = 0;
    if (e == -1) {
        c->state = W_PREEMPTED;
        c->box = malloc(BOXALL);
        memcpy(c->box, W, BOXALL);
        c->len = BOXALL;
        out(c);
        return;
    }
    if (e == 2 || (e == 3 && !m->trap)) {
        // Nothing at all means that it did not fit.
        u k = m->len;
        c->state = !k || k > BOXCAP ? W_TOO_LARGE : e == 2 ? W_DOOR : W_DONE;
        if (c->state == W_TOO_LARGE)
            k = 0;
        c->len = k;
        c->box = malloc(k + 1);
        memcpy(c->box, m->box, k);
        if (m->used > wall_heap_used)
            wall_heap_used = m->used;
    } else if (e == -2 || e == -3) {
        c->state = W_BROKEN;
        c->why = e;
    } else {
        // The program says what its trap is. It stays a positive number, so that none passes for a reason of ours.
        c->state = W_CRASHED;
        c->why = m->no_memory           ? WHY_NO_MEMORY
                 : e == 6 && c->resumed ? (m->len == 1 ? WHY_OTHER_FRAME : WHY_BAD_FRAME)
                 : e == 3               ? (int)(m->trap < 0x7fffffff ? m->trap : 0x7fffffff)
                                        : e;
    }
    if (c->state == W_DOOR && !c->frame) {
        forget_frame(c);
        u asks = 0;
        if (c->len >= 8)
            memcpy(&asks, c->box, 8);
        if (asks < 64 && c->at_once >> asks & 1) {
            stays = c;
            c->n = 0;
            below_stack(m);
            memset(m, 0, sizeof *m - sizeof m->box);
        } else {
            below_stack(m);
            out(c);
        }
    } else {
        out(0);
        if (c->state != W_DOOR)
            forget_frame(c);
        free(c->c);
        c->c = 0;
        c->n = c->cap = 0;
    }
}
void wall_drop(struct comp *c) {
    if (stays == c) {
        stays = 0;
        out(0);
    }
    free(c->c);
    free(c->box);
    forget_frame(c);
    memset(c, 0, sizeof *c);
}
