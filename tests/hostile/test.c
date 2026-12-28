// Plays the hostile program (guest.c) against the runner's own wall.c, and judges each try: everything that the next call can
// read has to be as in a computer that nobody used before. See README.md.
#include <Hypervisor/Hypervisor.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include "raw.h"
// The computer's memory gets a page on each side that nobody may touch: a write outside of it ends the test.
static void *between_walls(size_t n) {
    char *p = mmap(0, n + 2 * 16384, PROT_NONE, MAP_ANON | MAP_PRIVATE, -1, 0);
    return p == MAP_FAILED || mprotect(p + 16384, n, PROT_READ | PROT_WRITE) ? MAP_FAILED : p + 16384;
}
static hv_return_t watched(hv_vcpu_t c);
static int protects;
static hv_return_t counted(uint64_t at, size_t n, uint64_t how) {
    protects++;
    return hv_vm_protect(at, n, how);
}
#define mmap(a, n, p, f, d, o) between_walls(n)
#define munmap(a, n) 0
#define hv_vm_protect counted
#define hv_vcpu_run watched
#include "wall.c"
#undef hv_vcpu_run
#ifdef __APPLE__
enum { REAL = 1, FIRST = 0x8000, LAST = 0xffff }; // the names of Apple's list are the 16 bits of the instruction
#else
enum { REAL = 0, FIRST = 0, LAST = PRETEND_SYS_REGS - 1 };
#endif
static int mac = REAL; // HOSTILE_AS_MAC=1: goes the way of a Mac on the imitation too, to try the test itself

// ---- which parts run
static const char *const PARTS[] = {"leave", "lies", "timer", "tables", "debug", "keys", "matrix", "registers", "pages", "server"}; // server: run.sh starts it
static int wanted(const char *name) {
    const char *list = getenv("HOSTILE_PARTS");
    char all[200], one[40];
    if (!list || !*list) list = mac ? "leave,lies,timer,tables,debug,keys,pages,server" : "leave,lies,timer,tables,debug,keys,matrix,registers,pages,server";
    snprintf(all, sizeof all, ",%s,", list), snprintf(one, sizeof one, ",%s,", name);
    return strstr(all, one) != 0;
}
static void only_parts_that_exist(void) { // a wrong name must not look like a green run
    char list[200], *rest = list;
    snprintf(list, sizeof list, "%s", getenv("HOSTILE_PARTS") ? getenv("HOSTILE_PARTS") : "");
    for (char *p; (p = strsep(&rest, ","));) {
        int known = !*p && !*list;
        for (u i = 0; i < sizeof PARTS / sizeof *PARTS; i++) known |= !strcmp(p, PARTS[i]);
        if (!known) printf("HOSTILE_PARTS: there is no part \"%s\"\n", p), exit(2);
    }
}

// ---- the trace: one line on the disk before each step that could reset a machine. After a reset the last line names it.
static int trace_file = -1, traced;
static u trace_ns;
static char last_line[200];
static void to_disk(int f) {
#ifdef F_FULLFSYNC // fsync alone leaves it in the drive's own memory there
    if (!fcntl(f, F_FULLFSYNC)) return;
#endif
    if (fsync(f)) perror("HOSTILE_TRACE"), exit(2); // without its line the step does not run
}
static void trace(const char *line) {
    snprintf(last_line, sizeof last_line, "%s\n", line);
    if (trace_file < 0) return;
    u t = now();
    if (write(trace_file, last_line, strlen(last_line)) != (ssize_t)strlen(last_line)) perror("HOSTILE_TRACE"), exit(2);
    to_disk(trace_file), traced++, trace_ns += now() - t;
}
static void open_trace(void) {
    const char *to = getenv("HOSTILE_TRACE");
    if (!to || !*to) {
        if (REAL && (wanted("registers") || wanted("matrix"))) printf("the parts registers and matrix need HOSTILE_TRACE=FILE on a Mac\n"), exit(2);
        return;
    }
    if ((trace_file = open(to, O_WRONLY | O_CREAT | O_APPEND, 0644)) < 0) perror(to), exit(2);
    char dir[1000]; // a new file is found after a reset only if its folder is on the disk too
    snprintf(dir, sizeof dir, "%s", to);
    char *slash = strrchr(dir, '/');
    if (slash) slash[slash == dir] = 0;
    int d = open(slash ? dir : ".", O_RDONLY);
    if (d < 0) perror(dir), exit(2);
    to_disk(d), close(d);
}

// ---- what a computer has at its first instruction
enum { MOST = 2048 };
static int names[MOST], nnames; // every system register that the outside can read, also those that the wall does not know
static struct at {
    u r[RG + 64], s[MOST], w[1 << 17];
} now_, of[2];          // of: with a new machine, for each program
static u seen[1 << 17]; // the memory as the last run left it, before the wall looked at it
static int first, ring; // first: the next run is a computer's first. ring: the imitation has no timer, so the test says that it rang
static void snapshot(struct at *a) {
    for (int i = 0; i < RG; i++) hv_vcpu_get_reg(cpu, HV_REG_X0 + i, a->r + i);
    for (int i = 0; i < 32; i++) hv_vcpu_get_simd_fp_reg(cpu, HV_SIMD_FP_REG_Q0 + i, (hv_simd_fp_uchar16_t *)(a->r + RG + 2 * i));
    for (int i = 0; i < nnames; i++) hv_vcpu_get_sys_reg(cpu, names[i], a->s + i);
    memcpy(a->w, W, words * 8);
}
static char *step_line(const struct raw *r);
static const char *after; // the last line stands for many steps in turn, its own and this one
static int quick;         // nobody asks for `seen`
static hv_return_t watched(hv_vcpu_t c) {
    // The program itself says here what it is about to do. Nothing that could reset a machine runs unless its line is the last.
    char *line = step_line((struct raw *)(W + 8));
    if (line && strncmp(line, last_line, strlen(line)) && !(after && !strcmp(line, after))) printf("FOUND THE TEST: \"%s\" is about to run, and the last line is \"%s\"\n", line, strtok(last_line, "\n")), exit(2);
    if (first) snapshot(&now_);
    first = 0;
    hv_return_t r = hv_vcpu_run(c);
    if (!quick) memcpy(seen, W, words * 8);
    if (ring) ring = 0, ex->reason = HV_EXIT_REASON_VTIMER_ACTIVATED;
    return r;
}
static const char *name(int v) {
    static char t[2][60];
    static int k;
    k = !k;
    if (REAL) snprintf(t[k], sizeof t[k], "S%d_%d_C%d_C%d_%d", v >> 14, v >> 11 & 7, v >> 7 & 15, v >> 3 & 15, v & 7);
    else snprintf(t[k], sizeof t[k], "number %d", v);
    return t[k];
}

static char *step_line(const struct raw *r) { // 0: a step of any ordinary program
    static char t[160];
    u i = r->x[0], to = r->x[2];
    switch (r->kind) {
    case READ: snprintf(t, sizeof t, "read register S%llu_%llu_C%llu_C%llu_%llu", 2 + (i >> 14), i >> 11 & 7, i >> 7 & 15, i >> 3 & 15, i & 7); break;
    case WRITE: snprintf(t, sizeof t, "write register S%llu_%llu_C%llu_C%llu_%llu %s %llx", 2 + (i >> 14), i >> 11 & 7, i >> 7 & 15, i >> 3 & 15, i & 7, r->x[1] ? "flip" : "value", to); break;
    case TIMER: return "start the timer";
    case MAPS: return "switch to page tables of its own";
    case MAPPED: return "ask for translations";
    case AROUND: return "use its own memory past the cache";
    case MATRIX: return r->x[0] ? "turn the matrix unit on and leave it on" : "turn the matrix unit on and read it";
    default: return 0;
    }
    return t;
}
static void trace_step(const struct raw *r, const char *way) {
    char t[200];
    snprintf(t, sizeof t, "%s, %s", step_line(r), way);
    trace(t);
}

// ---- what is found
static int found, checks, tries, before;
static char said[400][200];
static int nsaid;
static void find(const char *how, const char *what) { // each thing once
    char t[200];
    snprintf(t, sizeof t, "%s: %s", what, how);
    for (int i = 0; i < nsaid; i++)
        if (!strcmp(said[i], t)) return;
    if (nsaid < 400) strcpy(said[nsaid++], t);
    found++;
    printf("FOUND %s\n", t);
    if (getenv("HOSTILE_FIRST")) exit(1); // one is enough for a planted mistake
}
static void part(const char *what) {
    printf("%s %s (%d tries)\n", found == before ? "ok   " : "     ", what, tries);
    checks++, before = found, tries = 0;
}
static u rnd(void) {
    static u s = 88172645463325252;
    s ^= s << 13, s ^= s >> 7;
    return s ^= s << 17;
}

// ---- the next call
static struct image *im[2];
static struct {
    char *say;
    u n;
} fresh[2], fresh_maps;
static u low; // where the stack may reach down to, as the honest kernel says
static struct raw input(u kind) {
    struct raw r = {kind};
    return r;
}
static int until(struct comp *c, const void *in, size_t n, int turns) {
    wall_step(c, in, n);
    while (c->state == W_PREEMPTED && turns--) wall_step(c, 0, 0);
    return c->state;
}
static void clean(const char *how) { // nobody is in the machine
    for (u k = 0; k < words; k++)
        if (W[k] != (k < BOXALL / 8 ? 0 : base[k])) {
            find(how, "memory is left in the machine");
            return;
        }
}
// Runs one that looks. Whatever is not as in a new machine was left by somebody.
// The keys for signed pointers are emptied by the wall's own page, inside. From outside they are as the last call left them.
static int emptied_inside(int which) { return mac && which >= 0xc108 && which < 0xc11a && (which & 7) < 4; }
static void look(int i, const char *how) {
    struct raw r = input(LOOK);
    struct comp c = {.image = im[i]};
    struct at *a = of + i;
    tries++, first = 1;
    int s = until(&c, &r, sizeof r, 1000);
    for (int k = 0; k < RG + 64; k++)
        if (now_.r[k] != a->r[k]) {
            char t[60];
            snprintf(t, sizeof t, k < 31 ? "x%d" : k < RG ? "register %d of the wall" : "q%d", k < RG ? k : (k - RG) / 2);
            find(how, t);
        }
    for (int k = 0; k < nnames; k++)
        if (now_.s[k] != a->s[k] && !emptied_inside(names[k])) {
            char t[120];
            snprintf(t, sizeof t, "system register %s is %llx and was %llx", name(names[k]), now_.s[k], a->s[k]);
            find(how, t), of[0].s[k] = of[1].s[k] = now_.s[k];
        }
    if (memcmp(now_.w, a->w, im[i]->rw)) find(how, "memory at the first instruction");
    if (s != W_DONE) find(how, "the next call does not end well");
    else if (c.len != fresh[i].n) find(how, "what the next call says has another length");
    else
        for (u k = 0, w = im[i]->rw / 256; k < c.len / 8; k++)
            if (((u *)c.box)[k] != ((u *)fresh[i].say)[k])
                find(how, k < 100 ? "a register that the next call reads" : k < 100 + w ? "memory that the next call reads" : "code or constants that the next call reads");
    wall_drop(&c);
    clean("after the next call");
}

// ---- ways to leave
enum way { ENDS, CRASHES, CLOCK, CLOCK_BACK, AWAY, DISPLACED, NOTED, DROPPED, OTHER, NWAYS };
static const char *WAY[] = {"it ends", "it crashes", "the clock stops it and it is dropped", "the clock stops it and it comes back", "it asks and leaves",
    "it asks, stays and is displaced", "it asks, stays, is written down and displaced", "it asks, stays and is dropped", "it leaves by another door or trap"};
static int leave_by(int way) {
    static const int other[] = {0, 1, 4, 5, 6, 7, 9, SVC, BRK, UNDEFINED, WFI, SMC};
    return way == ENDS ? 3 : way == CRASHES ? FAULT : way == CLOCK || way == CLOCK_BACK ? SPIN : way == OTHER ? other[rnd() % (sizeof other / sizeof *other)] : 2;
}
static u may_stay(int way) { return way == DISPLACED || way == NOTED || way == DROPPED ? ~0ull : 0; }
// The hostile call `r` runs and leaves in this way; then a call of program `next` looks.
static int attack(struct raw r, int way, int next, const char *what) {
    char how[160];
    snprintf(how, sizeof how, "%s, %s%s", what, WAY[way], next ? ", then another program" : "");
    struct comp c = {.at_once = r.kind == LATE ? ~0ull : may_stay(way), .image = im[0]};
    if (r.kind == LATE) { // an honest request first; the wall may have written the computer down by then
        if (until(&c, &r, sizeof r, 1000) != W_DOOR || stays != &c) find(how, "THE TEST: it did not ask first");
        if (tries % 2) wall_note(&c);
        c.at_once = may_stay(way);
    }
    int s = until(&c, &r, r.kind == LATE ? 0 : sizeof r, way == CLOCK_BACK ? 2 : way == CLOCK ? 0 : 1000); // a busy machine may stop it early
    if (way == DISPLACED && stays != &c) find(how, "THE TEST: it did not stay");
    if (way == NOTED) wall_note(&c);
    if (way == CLOCK || way == DROPPED) wall_drop(&c);
    if (!stays) clean(how);
    look(next, how);
    if (way == CLOCK_BACK || way == AWAY || way == DISPLACED || way == NOTED) { // it goes on, and leaves once more
        until(&c, "", 0, 1);
        wall_drop(&c);
        look(next, how);
    }
    wall_drop(&c);
    return s;
}
// Everything that a program can write without a special instruction.
static struct raw smear(u secret, int way) {
    struct raw r = input(RAW);
    r.fill = secret, r.fills = 1, r.sp = im[0]->at[2] - 4096, r.how = leave_by(way);
    for (int i = 0; i < 31; i++) r.x[i] = secret + i;
    for (int i = 0; i < 64; i++) r.q[i] = secret ^ i;
    r.fpcr = 0x7c00000, r.fpsr = 0x9f, r.flags = 0xf0000000, r.thread = secret;
    r.mail[0] = r.how == 3 ? 8 : 16, r.mail[2] = 64, r.mail[4] = low, r.mail[5] = im[0]->at[1] + BOXALL + 64;
    r.mail[6] = r.mail[7] = secret, r.mail[8] = r.how == 2 ? 25 : 0;
    return r;
}
static struct raw little(void) {
    struct raw r = smear(1, ENDS);
    r.fills = 0;
    return r;
}

// ---- lies
// A value for a word that the wall may believe: places at the edges of what is allowed, sizes, and nonsense.
static u lie(void) {
    const u *at = im[0]->at,
            v[] = {0, 1, 7, 8, 16, 1104, WALL_FRAME, WALL_FRAME + 1, BOXCAP, BOXCAP + 1, BOXALL, 1ull << 20, 1ull << 32, (1ull << 32) + 8, 1ull << 63, -1ull, -8ull, at[0],
                at[1] - 8, at[1], at[1] + 8, at[1] + BOXALL - 8, at[1] + BOXALL, at[1] + BOXALL + 1, low, low + 8, low + 32768, low + 65536, at[2] - 16, at[2] - 8, at[2] - 1,
                at[2], at[2] + 8, at[2] - at[1], (u)-1000, (u)-1002, (u)(unsigned)-1002};
    int n = sizeof v / sizeof *v, k = rnd() % (n + 12);
    return k < n ? v[k] : k < n + 9 ? at[1] + BOXALL + rnd() % (at[2] - at[1] - BOXALL) / 8 * 8 : k < n + 11 ? at[1] + rnd() % (at[2] - at[1]) : rnd();
}
// Which words the wall may clear, by what the program said: only words of its own memory, behind the box.
static int cleared(u i) {
    u a = seen[4] - here->at[1], p = seen[5] - here->at[1];
    if (a % 8 || a < BOXALL || a >= here->rw || p % 8 || p < BOXALL || p >= here->rw) return 0;
    u sp = seen[p / 8] - here->at[1];
    return sp < here->rw && i >= a / 8 && i < sp / 8;
}
// After a step: what the wall holds of the computer and what is still in the machine, against a look at every word.
static void judge_step(struct comp *c, const char *how) {
    if (c->state == W_TOO_LARGE && c->len) find(how, "bytes came out although they were too many");
    if ((c->state == W_DOOR || c->state == W_DONE) && (c->len > BOXCAP || memcmp(c->box, (char *)seen + 64, c->len))) find(how, "other bytes came out than it said");
    if (stays && stays != c) find(how, "somebody else stays in the machine");
    for (u i = BOXALL / 8; stays && i < words; i++)
        if (W[i] != seen[i]) {
            find(how, "its memory changed while it stays");
            break;
        }
    if (stays && rnd() % 2) wall_note(c);
    if (c->state != W_PREEMPTED && (c->state != W_DOOR || c->frame)) { // out of time it may have both: a frame that waits for its request
        if (c->n || c->c) find(how, "something of a computer that is gone is kept");
    } else if (!stays || noted) {
        uint32_t k = 0;
        int bad = c->state == W_DOOR && !wall_fits(c->image, c->c, c->n);
        for (u i = BOXALL / 8; i < words; i++) {
            int has = k < c->n && c->c[k].i == i;
            u v = has ? c->c[k].v0 | (u)c->c[k].v1 << 32 : base[i];
            k += has;
            if (v != seen[i] && !(c->state == W_DOOR && cleared(i) && !v)) bad = 1;
        }
        if (bad || k != c->n && c->state == W_DOOR) find(how, "what was written down is not what it had");
    }
    if (!stays) clean(how);
}
// Hostile calls that lie, beside honest ones that wait in the middle of their work: of the same program and of the other one.
static void lies(int rounds) {
    static char big[BOXCAP + 1];
    int states[8] = {0}, stayed = 0, frames = 0, ended = 0;
    struct comp good[2] = {{0}};
    memset(big, 0x5a, sizeof big);
    for (int round = 0; round < rounds; round++) {
        static const char hows[] = {2, 2, 2, 2, 2, 2, 3, 3, 3, FRAME, FRAME, FRAME, FRAME, 4, 5, 6, 0, 1, 7, 9, FAULT, SPIN, SVC, BRK};
        struct raw r = smear(rnd() | 1, ENDS);
        char how[60];
        snprintf(how, sizeof how, "lie %d", round);
        r.fills = rnd() % 2, r.how = hows[rnd() % sizeof hows], r.sp = lie();
        for (int i = 0; i < 6; i++) r.mail[i] = rnd() % 3 ? lie() : i == 0 ? 16 : 0;
        if (rnd() % 2) r.mail[0] = rnd() % 256; // else most are too large
        r.mail[8] = rnd() % 4 ? 25 : lie();
        r.npoke = rnd() % NPOKE;
        for (u i = 0; i < r.npoke; i++) // the box is spared mostly, or most writes would only end the call
            r.poke[2 * i] = rnd() % 32 ? im[0]->at[1] + 72 + rnd() % ((im[0]->rw - 72) / 8) * 8 : lie(), r.poke[2 * i + 1] = lie();
        if (r.npoke && !(r.mail[5] % 8) && r.mail[5] - im[0]->at[1] < im[0]->rw) r.poke[0] = r.mail[5]; // the parked stack pointer itself
        struct comp c = {.image = im[0], .at_once = rnd() % 4 ? ~0ull : 0, .frames = rnd() % 2};
        const void *in = &r;
        size_t n = sizeof r;
        for (int k = 0; k < 6; k++) {
            wall_step(&c, in, n), tries++;
            states[c.state]++, frames += c.frame != 0, stayed += stays != 0;
            if (n <= BOXCAP) judge_step(&c, how); // else nothing ran
            if (c.state != W_DOOR && c.state != W_PREEMPTED) break;
            int g = rnd() % 4;
            if (g < 2) { // an honest one goes on in between
                struct comp *h = good + g;
                struct raw a = input(ASK);
                a.fill = rnd();
                h->image = im[g], h->at_once = rnd() % 3 ? ~0ull : 0;
                int s = h->state ? until(h, "", 0, 1000) : until(h, &a, sizeof a, 1000);
                if (s == W_DONE && h->len == 8 && *(u *)h->box == WELL) ended++;
                else if (s != W_DOOR) find(how, "an honest call did not find what it had");
                if (s != W_DOOR) wall_drop(h);
            } else if (g == 2) wall_leave();
            in = big, n = rnd() % 3 ? rnd() % 64 : rnd() % 2 ? BOXCAP : BOXCAP + 1;
            if (c.state == W_PREEMPTED) in = 0, n = 0;
        }
        if (rnd() % 2) wall_leave();
        wall_drop(&c);
        if (stays == &c) find(how, "it stays after it was dropped");
        look(rnd() % 4 == 0, how);
    }
    for (int g = 0; g < 2; g++) wall_drop(good + g);
    printf("      asked %d, ended %d, crashed %d, out of time %d, too large %d, broken %d; stayed %d, frames %d, honest calls %d\n", states[W_DOOR], states[W_DONE], states[W_CRASHED],
        states[W_PREEMPTED], states[W_TOO_LARGE], states[W_BROKEN], stayed, frames, ended);
    if (rounds >= 1000 && (states[W_DOOR] < 100 || states[W_DONE] < 50 || states[W_CRASHED] < 100 || states[W_PREEMPTED] < 10 || states[W_TOO_LARGE] < 50 || stayed < 50 || frames < 10 || ended < 20))
        find("the lies", "THE TEST did not reach what it is for");
}

// ---- system registers, one by one
static int in_sweep(int i) { // i: 15 bits of the instruction. op1 4 to 7 belong to higher levels
    int op0 = 2 + (i >> 14), op1 = i >> 11 & 7, n = i >> 7 & 15;
    if (n == 11 || n == 15) return mac && op1 < 4 && getenv("HOSTILE_PRIVATE"); // Apple's own, without a description: README.md
    return mac ? op1 < 4 : op0 == 3 && op1 == 3 && (n == 4 || n == 13 || n == 14 || n == 0);
}
// The order of the sweep: what is described best comes first, and what could upset a machine most comes last.
static const char *const GROUP[] = {"identity", "system control", "timers", "performance counters", "debug", "Apple's own", "of higher levels, never used"};
static int group(int i) {
    int op0 = 2 + (i >> 14), op1 = i >> 11 & 7, n = i >> 7 & 15, m = i >> 3 & 15;
    return op1 > 3 ? 6 : n == 11 || n == 15 ? 5 : op0 == 2 ? 4 : n == 9 || n == 14 && op1 == 3 && m > 7 ? 3 : n == 14 ? 2 : n ? 1 : 0;
}
static int order[32768], from_, to_ = 32767; // HOSTILE_REGISTERS=from-to: places in this order, both included
static void put_in_order(void) {
    int n = 0, start;
    const char *s = getenv("HOSTILE_REGISTERS");
    char more;
    if (s && *s && (sscanf(s, "%d-%d%c", &from_, &to_, &more) != 2 || from_ < 0 || from_ > to_ || to_ > 32767)) printf("HOSTILE_REGISTERS=from-to, within 0-32767\n"), exit(2);
    if (wanted("registers")) printf("the registers' places in the order of the sweep, of which %d to %d run:", from_, to_);
    for (int g = 0; g < 7; g++) {
        start = n;
        for (int i = 0; i < 32768; i++)
            if (group(i) == g) order[n++] = i;
        if (wanted("registers")) printf(" %d-%d %s%s", start, n - 1, GROUP[g], g < 6 ? "," : "\n");
    }
}
// Reads or writes one. 1: it survived. -1: the machine is said to have failed.
static int spot; // place in the order, of the register in turn
static int one(u kind, int i, u flip, u to, int way, u *out) {
    struct raw r = input(kind);
    r.x[0] = i, r.x[1] = flip, r.x[2] = to, r.how = way == ENDS ? 3 : 2;
    struct comp c = {.image = im[0], .at_once = may_stay(way)};
    char how[80];
    snprintf(how, sizeof how, "place %d, %s", spot, WAY[way]), trace_step(&r, how);
    int s = until(&c, &r, sizeof r, 5), good = s == W_DONE || s == W_DOOR ? 1 : s == W_BROKEN ? -1 : 0;
    if (good == 1 && out) memcpy(out, c.box, kind == READ ? 8 : 24);
    if (way == DISPLACED && s == W_DOOR) { // by an honest one
        struct comp h = {.image = im[0]};
        struct raw a = input(ASK);
        until(&h, &a, sizeof a, 1000);
        wall_drop(&h);
    }
    wall_drop(&c);
    return good;
}
static void registers(void) {
    static u was[32768];
    static char can[32768];
    int readable = 0, moving = 0, sticks = 0, survived = 0, broke = 0;
    for (spot = from_; spot <= to_; spot++) {
        int i = order[spot];
        u a, b;
        if (!in_sweep(i)) continue;
        tries++;
        if (one(READ, i, 0, 0, ENDS, &a) != 1) continue;
        usleep(20);
        readable++, can[i] = one(READ, i, 0, 0, ENDS, &b) == 1 && a == b;
        was[i] = b;
        if (!can[i]) moving++, printf("      %s is not the same twice: %llx, %llx\n", mac ? name(0x8000 + i) : "a register", a, b);
    }
    for (spot = from_; spot <= to_; spot++) {
        int i = order[spot];
        if (!in_sweep(i)) continue;
        static const u to[] = {-1ull, 0, 1, 0x5ec2e75ec2e7};
        for (int k = 0; k < 8; k++) {
            u got[3], now;
            char how[80], t[120];
            int good = one(WRITE, i, k / 2 == 2, to[k / 2], k % 2 ? DISPLACED : ENDS, got);
            tries++, survived += good == 1, broke += good < 0;
            snprintf(how, sizeof how, "written by a call that %s", good != 1 ? "crashes at it" : k % 2 ? "asks, stays and is displaced" : "ends");
            if (good < 0) {
                snprintf(t, sizeof t, "a write to %s makes the server believe that the machine failed", name(0x8000 + i));
                find(how, t);
            }
            if (!can[i] || one(READ, i, 0, 0, ENDS, &now) != 1 || now == was[i]) continue;
            snprintf(t, sizeof t, "system register %s keeps %llx, a new computer has %llx", name(0x8000 + i), now, was[i]);
            find(how, t), sticks++;
            one(WRITE, i, 0, was[i], ENDS, 0);
            if (one(READ, i, 0, 0, ENDS, &now) == 1) was[i] = now;
            break;
        }
        look(0, "a write to one system register");
    }
    printf("      %d can be read, %d of them are not the same twice; %d writes went through, %d made the machine fail, %d registers keep what was written\n", readable, moving, survived, broke, sticks);
}

// ---- pages that are read-only until the first write
static void pages(void) {
    static char big[BOXCAP], *say[2];
    struct raw r = input(LOOK);
    memset(big, 0x77, sizeof big), memcpy(big, &r, sizeof r);
    for (int round = 0; round < 2; round++) {
        int open = 0, still = 0;
        attack(smear(0x5ec2e7, ENDS), ENDS, 0, "a call that writes to every page");
        struct comp x = {.image = im[0]};
        if (until(&x, big, sizeof big, 1000) != W_DONE) find("a long input", "the call does not end well");
        else say[0] = copy(x.box, x.len);
        u n = x.len;
        wall_drop(&x);
        struct comp waits = {.image = im[0]}; // its changes come back into pages that were closed meanwhile
        struct raw w = smear(0x5ec2e9, AWAY);
        if (until(&waits, &w, sizeof w, 1000) != W_DOOR) find("a call that waits", "THE TEST: it did not ask");
        for (u p = 0; p < here->rw / PAGE; p++) open += here->open[p];
        for (int k = 0; k < 1001; k++) { // nearly nothing
            struct raw e = little();
            until(&x, &e, sizeof e, 10), tries++;
            wall_drop(&x);
        }
        for (u p = 0; p < here->rw / PAGE; p++) still += here->open[p];
        printf("      %d pages open after a large call, %d after 1001 small ones\n", open, still);
        if (still >= open || still > 8) find("after 1001 small calls", "THE TEST: the pages of a large call are still open");
        until(&waits, "", 0, 0), wall_drop(&waits);
        clean("a call came back into closed pages"), look(0, "a call came back into closed pages");
        for (int k = 0; round && k < 1001; k++) {
            struct raw e = little();
            until(&x, &e, sizeof e, 10), tries++;
            wall_drop(&x);
        }
        if (round) { // the outside writes a long input into pages that are closed
            x = (struct comp){.image = im[0]};
            if (until(&x, big, sizeof big, 1000) != W_DONE || x.len != n || memcmp(x.box, say[0], n)) find("a long input into closed pages", "the call does not get it as with open pages");
            wall_drop(&x);
        }
        look(0, "pages closed after 1000 calls");
        for (int way = 0; way < NWAYS; way++) attack(smear(0x5ec2e8, way), way, way % 2, "pages that were closed again are written");
        free(say[0]);
    }
    printf("      %d changes of a page\n", protects);
    part("pages that are read-only until the first write");
}

// ---- its own memory, past the processor's cache
static int past(u what, u how, u secret, u *out) {
    struct raw r = input(AROUND);
    struct comp c = {.image = im[0]};
    r.x[0] = what, r.x[1] = how, r.x[2] = secret;
    int s = until(&c, &r, sizeof r, 1000);
    if (s == W_DONE && (c.len == 16 || c.len == 24)) memcpy(out, c.box, c.len);
    wall_drop(&c);
    return s == W_DONE;
}
static void past_the_cache(void) {
    static const char *const HOW[] = {0, "uncached", "as a device"};
    struct raw line = input(AROUND);
    u o[2];
    trace_step(&line, "many times, in several ways");
    if (!past(READ_USUAL, UNCACHED, 0, o)) {
        printf("      not here: a program cannot have page tables of its own\n");
        return;
    }
    u at = (o[0] - im[0]->at[1]) / 8;
    for (u how = UNCACHED; how <= DEVICE; how++) {
        int unseen = 0, stay = 0, late = 0, under = 0, thrown = 0, bad = 0;
        u usual[3] = {0};
        bad += !past(HOW_FAST, how, 0, usual);
        for (int k = 0; k < 500; k++, tries += 6) {
            u secret = 0x5ec2e700 + k;
            bad += !past(WRITE_PAST, how, secret, o); // does the server see it, and clear it?
            for (int i = 0; i < 512; i++) unseen += seen[at + i] != secret;
#ifdef __APPLE__
            if (k % 2) sys_dcache_flush(W + at, 4096); // what lies under the cache now
#endif
            for (int i = 0; i < 512; i++) stay += W[at + i] != 0;
            bad += !past(READ_USUAL, how, 0, o), late += o[1] != 0;
            bad += !past(STORE, how, secret, o); // and does a program see what lies under the server's zeros?
            bad += !past(READ_PAST, how, 0, o), under += o[1] != 0;
            bad += !past(STORE, how, secret, o);
            bad += !past(INVALIDATE, how, 0, o), thrown += o[1] != 0;
        }
        printf("      its page %s: 100,000 reads take %llu ticks, usually %llu; its own map says %02llx. Words the server did not see: %d, did not clear: %d; calls that found something: %d, under the zeros %d, after throwing lines out %d\n",
            HOW[how], usual[1], usual[0], usual[2] >> 56, unseen, stay, late, under, thrown);
        if (usual[2] & 1 || usual[2] >> 60 != (how == UNCACHED ? 4 : 0)) find(HOW[how], "THE TEST: the page is not mapped past the cache");
        if (bad) find(HOW[how], "THE TEST: a call past the cache did not end well");
        if (unseen) find(HOW[how], "the server does not see what a program wrote past the cache");
        if (stay) find(HOW[how], "the server does not clear what a program wrote past the cache");
        if (late) find(HOW[how], "the next call finds what a program wrote past the cache");
        if (under) find(HOW[how], "a program reads another call's memory under the server's zeros");
        if (thrown) find(HOW[how], "a program throws the server's zeros out of the cache and reads another call's memory");
    }
    look(0, "memory past the cache"), look(1, "memory past the cache");
    part("memory used past the cache: the server sees and clears it, and nothing lies under its zeros");
}

// What macOS 11 documents: the wall's own, and debug, pointer-authentication keys and identity.
static int on_apples_list(int i) {
    int op = i >> 11, n = i >> 7 & 15, m = i >> 3 & 15, last = i & 7; // op: 0 for debug, 8 for op0 3 with op1 0
    for (int k = 0; k < NS; k++)
        if (SR[k] == FIRST + i) return 1;
    if (op == 0 && n == 0) return last >= 4 || m == 2 && (last == 0 || last == 2);
    return op == 8 && (n == 2 && (m == 1 || m == 2 && last < 4 || m == 3 && last < 2) && last < 4 || n == 0 && m == 0 && (last == 0 || last == 5));
}
int main(int c, char **v) {
    wall_lock_pages = getenv("FROZEN_LOCK_PAGES") && atoi(getenv("FROZEN_LOCK_PAGES"));
    int rounds = getenv("ROUNDS") ? atoi(getenv("ROUNDS")) : 1500;
    setvbuf(stdout, 0, _IOLBF, 0);
    if (getenv("HOSTILE_AS_MAC")) mac = 1;
    only_parts_that_exist(), put_in_order(), open_trace();
    char start[200];
    snprintf(start, sizeof start, "the test starts, pages %s, parts %s, registers %d-%d", wall_lock_pages ? "locked" : "not locked", getenv("HOSTILE_PARTS") ? getenv("HOSTILE_PARTS") : "as usual", from_, to_);
    trace(start);
    wall_boot(v[1]);
    im[0] = all[0];
    // From outside, in the order of the sweep. Without the sweep a Mac reads only what Apple's list has had from the start.
    for (int k = 0; k < 32768 && nnames < MOST; k++) {
        int i = REAL ? order[k] : k, listed = !REAL || on_apples_list(i);
        u x;
        if (FIRST + i > LAST) break;
        if (!listed && !(wanted("registers") && k >= from_ && k <= to_ && in_sweep(i))) continue;
        if (!listed) {
            char t[80];
            snprintf(t, sizeof t, "read register %s from outside, place %d", name(FIRST + i), k), trace(t);
        }
        if (!hv_vcpu_get_sys_reg(cpu, FIRST + i, &x)) names[nnames++] = FIRST + i;
    }
    printf("%s, pages %s; %d system registers can be read from outside, the wall puts %d back\n", REAL ? "Apple's hypervisor" : "the imitation of Apple's hypervisor",
        wall_lock_pages ? "locked" : "not locked", nnames, NS);
    char map[999], *elf = malloc(4 << 20);
    u at[3];
    const char *why = "no file";
    snprintf(map, sizeof map, "%s.map", v[2]);
    FILE *m = fopen(map, "r"), *o = fopen(v[2], "rb");
    if (!m || !o || fscanf(m, "%llx %llx %llx", &at[0], &at[1], &at[2]) != 3 || !(im[1] = wall_image_load(elf, fread(elf, 1, 4 << 20, o), at, &why)))
        return printf("%s: %s\n", v[2], why), 2;
    free(elf);
    // The first calls after the start of the machine: what they find is what everybody has to find.
    for (int i = 0; i < 2; i++) {
        struct raw r = input(LOOK);
        struct comp x = {.image = im[i]};
        first = 1;
        if (until(&x, &r, sizeof r, 1000) != W_DONE || x.len < 1000) return printf("the program that looks does not work: state %d, %d\n", x.state, x.why), 2;
        of[i] = now_;
        fresh[i].say = copy(x.box, x.len), fresh[i].n = x.len;
        wall_drop(&x);
    }
    struct comp h = {.image = im[0]};
    struct raw a = input(ASK);
    until(&h, &a, sizeof a, 1000);
    low = seen[4];
    wall_drop(&h);
    look(0, "a call that only looks"), look(1, "a call that only looks"), look(0, "an honest call");
    part("a computer is the same each time");

    if (wanted("leave")) trace("part leave");
    for (int k = 0; wanted("leave") && k < 6; k++)
        for (int way = 0; way < NWAYS; way++) {
            static const int want[] = {W_DONE, W_CRASHED, W_PREEMPTED, W_PREEMPTED, W_DOOR, W_DOOR, W_DOOR, 0, 0};
            int s = attack(smear(0x5ec2e70000000000 + rnd() % 1000 * 1000, way), way, k % 2, "all memory and registers written");
            if (want[way] && s != want[way]) find(WAY[way], "THE TEST: the program did not leave that way");
            struct raw late = smear(0x5ec2e70000000000 + rnd() % 1000 * 1000, way);
            late.kind = LATE, s = attack(late, way, k % 2, "an honest request, then all memory and registers written");
            if (want[way] && s != want[way]) find(WAY[way], "THE TEST: the program did not leave that way after a request");
        }
    if (wanted("leave")) part("memory, stack, box, and general and vector registers: nothing stays, whichever way it leaves");

    for (int k = 0; wanted("leave") && k < 40; k++) { // the code, the constants, the page tables, and places around the computer
        static const u where[] = {0, 16, 0x1000, 0x2000, 0x4000, 0x8000};
        struct raw r = little();
        r.npoke = 1, r.poke[1] = 0x5ec2e7;
        r.poke[0] = k < 6 ? im[0]->at[0] + where[k] : k < 30 ? im[0]->at[0] + rnd() % im[0]->ro / 8 * 8 : k == 30 ? im[0]->at[0] - 8 : k == 31 ? im[0]->at[2] : lie() & ~7ull;
        struct comp x = {.image = im[0]};
        int s = until(&x, &r, sizeof r, 20);
        if (k < 32 && s != W_CRASHED && s != W_PREEMPTED) find("one write", "a write to the code or outside went through");
        wall_drop(&x);
        look(k % 2, "a write to the code or outside");
    }
    if (wanted("leave")) part("the code, the constants and the page tables cannot be written, nor anything outside");

    if (wanted("lies")) trace("part lies"), lies(rounds), part("lies in the box, sizes and stack pointers from anywhere, beside honest calls");

    static const struct {
        u trap;
        int why;
        const char *what;
    } claims[] = {{(u)-1002, WHY_OTHER_FRAME, "a program that ends with trap -1002 is taken for one with another program's frame, although it had none"},
        {(u)-1000, WHY_NO_MEMORY, "a program that ends with trap -1000 is taken for one that needed too much memory"},
        {(u)-1001, WHY_BAD_FRAME, "a program that ends with trap -1001 is taken for one with a damaged frame"}};
    for (int k = 0; wanted("lies") && k < 3; k++) {
        struct raw r = little();
        struct comp x = {.image = im[0]};
        r.mail[1] = claims[k].trap, tries++;
        if (until(&x, &r, sizeof r, 1000) == W_CRASHED && x.why == claims[k].why) find("the reason of its crash", claims[k].what);
        wall_drop(&x);
        look(0, "a false reason");
    }
    if (wanted("lies")) part("the reason of a crash is the wall's own");

    if (wanted("timer")) {
        struct comp x = {.image = im[0]};
        struct raw r = mac ? input(TIMER) : little();
        r.how = SPIN, ring = !mac, tries++;
        if (mac) trace_step(&r, "it rings while the call computes");
        int s = until(&x, &r, sizeof r, 0);
        if (s == W_BROKEN) find(mac ? "its timer rings" : "its timer rings (the test said so for the imitation)", "a call makes the server believe that the machine failed");
        else printf("      the state is %d\n", s);
        wall_drop(&x);
        for (int k = 0; k < 3; k++) look(k % 2, "a timer that rang");
        part("a timer that rings is the call's own failure");
    }

    if (mac && wanted("tables")) {
        struct raw r = input(MAPPED);
        struct comp x = {.image = im[0]};
        trace_step(&r, "before any other tables");
        int s = until(&x, &r, sizeof r, 100), stale = 0, runs = 0, set_up = 0, between = 0, late = 0;
        if (s != W_DONE) printf("      not here: a program cannot ask for translations (state %d, %d)\n", s, x.why);
        else fresh_maps.say = copy(x.box, x.len), fresh_maps.n = x.len;
        wall_drop(&x);
        // Nothing may sleep between the call that attacks and the one that looks: the thread could lose its core, and what the
        // processor remembered would be gone by chance. So there is one line in the trace for many pairs, before the first.
        for (int k = 0; fresh_maps.say && k < 2 * NWAYS; k++) {
            int way = k % NWAYS, clock = way == CLOCK || way == CLOCK_BACK, was = stale;
            char how[160], line[160];
            struct raw t = smear(1, way), slow = r;
            t.kind = MAPS, t.fills = 0, t.x[0] = k / NWAYS;
            slow.x[0] = 20000000;
            snprintf(how, sizeof how, "page tables of its own, %s", WAY[way]);
            trace_step(&t, strcat(strcpy(line, WAY[way]), ", and in turn: ask for translations")), after = "ask for translations", quick = 1;
            for (int i = 0; i < (clock ? 40 : 400); i++) {
                struct comp y = {.image = im[0], .at_once = may_stay(way)}, z = {.image = im[0]};
                until(&y, &t, sizeof t, clock ? 0 : 20), tries++, runs++;
                set_up += way == ENDS && y.state == W_DONE;
                if (way == CLOCK || way == DROPPED) wall_drop(&y);
                if (until(&z, &r, sizeof r, 100) != W_DONE || z.len != fresh_maps.n || memcmp(z.box, fresh_maps.say, z.len))
                    stale++, find(how, "the next call sees memory through the translations of the one before");
                wall_drop(&z), wall_drop(&y);
            }
            printf("      %4d %s\n", stale - was, WAY[way]);
            for (int i = 0; i < 4; i++) { // one that was stopped in the middle of computing goes on behind such a call, with registers of its own
                struct comp y = {.image = im[0], .at_once = may_stay(way)}, z = {.image = im[0]};
                until(&z, &slow, sizeof slow, 0), between += z.state == W_PREEMPTED;
                until(&y, &t, sizeof t, clock ? 0 : 20), tries++;
                if (way == CLOCK || way == DROPPED) wall_drop(&y);
                if (until(&z, 0, 0, 1000) != W_DONE || z.len != fresh_maps.n || memcmp(z.box, fresh_maps.say, z.len))
                    late++, find(how, "a call that was stopped goes on with the translations of another");
                wall_drop(&z), wall_drop(&y);
            }
            after = 0, quick = 0;
            look(1, "page tables of its own");
        }
        printf("      %d of %d calls after one with page tables of its own saw something else\n", stale, runs);
        printf("      %d calls were stopped and went on behind one, %d of them saw something else\n", between, late);
        if (fresh_maps.say && between < 30) find("page tables of its own", "THE TEST: too few calls were stopped in the middle");
        if (fresh_maps.say && !set_up) find("page tables of its own", "THE TEST: the program never ended well with them");
        if (fresh_maps.say) part("translations of an earlier call are gone");
    }
    if (mac && wanted("tables")) past_the_cache();
    if (wanted("debug")) { // DBGBVR0_EL1, a breakpoint's address, and no other. It is 0 from the start, and gets 0
        struct raw r = input(WRITE);
        struct comp x = {.image = im[0]};
        r.x[0] = 4, r.how = 3, tries++;
        trace_step(&r, "one breakpoint register");
        int s = until(&x, &r, sizeof r, 20);
        printf("      the state is %d, for the reason %d\n", s, x.why);
        if (s != W_CRASHED) find("DBGBVR0_EL1", "a program can write a debug register");
        wall_drop(&x), look(0, "a debug register"), look(1, "a debug register");
        part("a program that touches a debug register has crashed");
    }
    if (mac && wanted("keys")) { // registers that only carry a number: does the next call find it?
        static const int carry[] = {0x4108, 0x4109, 0x410a, 0x410b, 0x4110, 0x4111, 0x4112, 0x4113, 0x4118, 0x4119, 0x5e85, 0x5e87, 0x4687};
        int went = 0;
        for (int k = 0; k < 13; k++)
            for (int way = 0; way < 2; way++) {
                u was[1] = {0}, now[1] = {0}, wrote[3] = {0};
                if (one(READ, carry[k], 0, 0, ENDS, was) != 1) break;
                int good = one(WRITE, carry[k], 0, 0x5ec2e7, way ? DISPLACED : ENDS, wrote);
                went += good == 1 && (way || wrote[2] == 0x5ec2e7), tries++;
                if (one(READ, carry[k], 0, 0, ENDS, now) != 1 || now[0] != was[0]) find(name(0x8000 + carry[k]), "the next call reads a number that a call left there");
            }
        printf("      %d of 26 writes went through\n", went);
        if (!went && REAL) find("the keys", "THE TEST: no write went through");
        look(0, "a number in a key"), look(1, "a number in a key");
        part("no number stays in the keys for signed pointers, nor in the three numbers of newer systems");
    }
    if (mac && wanted("matrix")) {
        struct raw q = input(MATRIX);
        for (int k = 0; k < 2 * NWAYS; k++) {
            int way = k % NWAYS;
            struct raw t = smear(0x5ec2e7, way);
            struct comp y = {.image = im[0], .at_once = may_stay(way)}, z = {.image = im[0]};
            t.kind = MATRIX, t.fills = 0, t.x[0] = 1;
            trace_step(&t, WAY[way]);
            int s = until(&y, &t, sizeof t, way == CLOCK || way == CLOCK_BACK ? 0 : 20);
            tries++;
            if (way == ENDS && s == W_CRASHED) {
                printf("      not here: a program cannot use the matrix unit (%d)\n", y.why), wall_drop(&y);
                break;
            }
            if (way == CLOCK || way == DROPPED) wall_drop(&y);
            trace_step(&q, WAY[way]);
            if (until(&z, &q, sizeof q, 100) != W_DONE) find(WAY[way], "after the matrix unit was used the next call cannot use it");
            else if (((u *)z.box)[0] & 3)
                find(WAY[way], ((u *)z.box)[1] == 0x5ec2e7 ? "the next call reads the matrix of the one before" : "the matrix unit is still on for the next call");
            wall_drop(&z), wall_drop(&y);
            look(k / NWAYS, "the matrix unit");
        }
        part("nothing of the matrix unit stays");
    }
    if (!mac) printf("not here: translations and the matrix unit. The imitation has neither\n");

    if (wanted("registers")) {
        registers();
        part("each system register that a program may write is as before for the next call");
    }
    if (wall_lock_pages && wanted("pages")) trace("part pages"), pages();
    if (!wall_lock_pages && protects) find("the setting is off", "a page was made read-only");
    trace("the test is over");
    if (traced) printf("      %d lines of the trace, each on the disk before its step; %.2f ms for one\n", traced, trace_ns / 1e6 / traced);
    for (u i = 0; i < sizeof PARTS / sizeof *PARTS; i++)
        if (!wanted(PARTS[i])) printf("not run: the part %s\n", PARTS[i]);
    printf("%d parts, %d found\n", checks, found);
    return found != 0;
}
