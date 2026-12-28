// The conformance suite: what every wall must do, checked only through api.h.
//   suite GUEST          all cases, each in a process of its own (four at a time)
//   suite GUEST CASE     one case, in this process
//   suite GUEST keep DIR | kept DIR   saves the rows to be kept, or continues them
// Around every case stand a call that was frozen before it and continues after it, and a look at the fresh memory: so each
// case also proves that whatever happened in it stayed inside its call.
#include "../../../runner/walls/api.h"
#include "../../../runner/walls/row.h"
#include "../../../runner/walls/sha256.h"
#include "cases.h"
#include <pthread.h>
#include <setjmp.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
typedef uint64_t u;
static const char *guest;
static struct wall *w;
static jmp_buf out;
#define NEED(x) do { if (!(x)) { printf("     line %d: %s\n", __LINE__, #x); longjmp(out, 1); } } while (0)
static u ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000ull + t.tv_nsec / 1000000;
}
static struct wall *opened(struct wall_limits l) {
    char err[256] = "";
    struct wall *x = wall_open(guest, l, err);
    if (!x) printf("     %s\n", err);
    return x;
}
static enum wall_result start(struct wall_call **c, int what, u arg, u turn) {
    u in[2] = {what, arg};
    return wall_run(w, c, in, 16, turn);
}
static enum wall_result answer(struct wall_call **c, u v, u turn) { return wall_run(w, c, &v, 8, turn); }
static u value(struct wall_call *c) {
    size_t n;
    const void *p = wall_text(c, &n);
    u v = 0;
    NEED(p && n == 8);
    memcpy(&v, p, 8);
    return v;
}
static u whole(int what, u arg) { // a call that asks nothing
    struct wall_call *c = 0;
    NEED(start(&c, what, arg, 0) == WALL_DONE);
    u v = value(c);
    wall_drop(&c);
    NEED(!c);
    return v;
}
static struct { u base, data, end, var; } at;
static void where(void) {
    struct wall_call *c = 0;
    size_t n;
    NEED(start(&c, G_WHERE, 0, 0) == WALL_DONE);
    const void *p = wall_text(c, &n);
    NEED(n == sizeof at);
    memcpy(&at, p, n);
    wall_drop(&c);
}
// The call must end as trapped, for a fault if `why` is 0, and can never go on.
static void traps(int what, u arg, int why) {
    struct wall_call *c = 0;
    enum wall_result r = start(&c, what, arg, 0);
    size_t n;
    NEED(r == WALL_TRAPPED);
    NEED(wall_why(c) == (why ? why : WHY_FAULT));
    NEED(!wall_text(c, &n) && !n);
    NEED(answer(&c, 1, 0) == WALL_MISUSE);
    wall_drop(&c);
}
static char pattern(u i, u seed) { return i * 167 + seed + (i >> 8); }
static u hash(const char *p, u n) {
    u h = 14695981039346656037ull;
    for (u i = 0; i < n; i++) h = (h ^ (unsigned char)p[i]) * 1099511628211ull;
    return h;
}
static u asked(u n) { // what G_ASK returns when each question q is answered with q + 7
    u r = n;
    for (u i = 0; i < n; i++) r = r * 31 + i + 7 + i;
    return r;
}
static void go_on(struct wall_call **c, u n) { // answers a frozen G_ASK to its end
    enum wall_result r = WALL_ASKS;
    while (r == WALL_ASKS) r = answer(c, value(*c) + 7, 0);
    NEED(r == WALL_DONE && value(*c) == asked(n));
    wall_drop(c);
}
// ---- Texts
static void echo(void) { u in[3] = {G_ECHO, 7, 8}; struct wall_call *c = 0; size_t n; NEED(wall_run(w, &c, in, 24, 0) == WALL_DONE); const void *p = wall_text(c, &n); NEED(n == 24 && !memcmp(p, in, 24)); wall_drop(&c); }
static void empty_input(void) { struct wall_call *c = 0; NEED(wall_run(w, &c, 0, 0, 0) == WALL_DONE); NEED(value(c) == 0); wall_drop(&c); }
static char big[WALL_BOX + 1];
static void largest_input(void) {
    struct wall_call *c = 0;
    size_t n;
    for (u i = 0; i < WALL_BOX; i++) big[i] = pattern(i, 3);
    big[0] = G_ECHO;
    NEED(wall_run(w, &c, big, WALL_BOX, 0) == WALL_DONE);
    const void *p = wall_text(c, &n);
    NEED(n == WALL_BOX && !memcmp(p, big, n));
    wall_drop(&c);
}
static void input_too_large(void) { struct wall_call *c = 0; NEED(wall_run(w, &c, big, WALL_BOX + 1, 0) == WALL_TOO_LARGE && !c); }
static void largest_question(void) {
    struct wall_call *c = 0;
    size_t n;
    NEED(start(&c, G_BIG_ASK, 0, 0) == WALL_ASKS);
    const char *p = wall_text(c, &n);
    NEED(n == WALL_BOX);
    for (u i = 0; i < n; i++) NEED(p[i] == pattern(i, 5));
    for (u i = 0; i < WALL_BOX; i++) big[i] = pattern(i, 77);
    NEED(wall_run(w, &c, big, WALL_BOX, 0) == WALL_DONE && value(c) == hash(big, WALL_BOX));
    wall_drop(&c);
}
static void answer_too_large(void) {
    struct wall_call *c = 0;
    NEED(start(&c, G_ASK, 3, 0) == WALL_ASKS);
    u q = value(c);
    NEED(wall_run(w, &c, big, WALL_BOX + 1, 0) == WALL_TOO_LARGE && value(c) == q);
    go_on(&c, 3); // the call can still be answered properly
}
static void largest_result(void) {
    struct wall_call *c = 0;
    size_t n;
    NEED(start(&c, G_BIG_RESULT, 0, 0) == WALL_DONE);
    const char *p = wall_text(c, &n);
    NEED(n == WALL_BOX);
    for (u i = 0; i < n; i++) NEED(p[i] == pattern(i, 9));
    wall_drop(&c);
}
static void announces_too_much(void) {
    u n[] = {WALL_BOX + 1, 1ull << 32, 1ull << 63, ~0ull};
    for (int i = 0; i < 4; i++) traps(G_LONG_ASK, n[i], WHY_BAD_LENGTH), traps(G_LONG_RESULT, n[i], WHY_BAD_LENGTH);
}
// ---- Asking
static uint8_t *saved(struct wall_call *, u, size_t *);
static void one_question(void) { struct wall_call *c = 0; NEED(start(&c, G_ASK, 1, 0) == WALL_ASKS); go_on(&c, 1); }
static void many_questions(void) { struct wall_call *c = 0; NEED(start(&c, G_ASK, 300, 0) == WALL_ASKS); go_on(&c, 300); }
static void empty_question(void) {
    struct wall_call *c = 0;
    size_t n;
    NEED(start(&c, G_EMPTY_ASK, 0, 0) == WALL_ASKS && wall_text(c, &n) && !n);
    NEED(wall_run(w, &c, 0, 0, 0) == WALL_DONE && value(c) == 0);
    wall_drop(&c);
}
static void memory_over_a_question(void) { struct wall_call *c = 0; NEED(start(&c, G_WRITE_AND_ASK, 12345, 0) == WALL_ASKS); whole(G_DIRTY, 0); NEED(answer(&c, 0, 0) == WALL_DONE && value(c) == 1); wall_drop(&c); }
static void all_memory_over_a_question(void) {
    struct wall_call *c = 0;
    NEED(start(&c, G_FILL_AND_ASK, 1ull << 60, 0) == WALL_ASKS);
    u n = value(c);
    NEED(n * 504 > 180000 && answer(&c, 0, 0) == WALL_DONE && value(c) == n);
    wall_drop(&c);
}
static void registers_over_a_question(void) {
    struct wall_call *c = 0;
    NEED(start(&c, G_REGS_ASK, 0, 0) == WALL_ASKS);
    whole(G_REGS_TURN, 10); // another call with other values in between
    NEED(answer(&c, 0, 0) == WALL_ASKS && answer(&c, 0, 0) == WALL_DONE && value(c) == 0);
    wall_drop(&c);
}
static void thread_words_over_a_question(void) { // also when nothing but the row is left; and then the last of them is the reason of a trap
    for (int why = 0; why < 43; why += 42) {
        struct wall_call *c = 0;
        NEED(start(&c, G_THREAD, why, 0) == WALL_ASKS);
        for (int i = 0; i < 2; i++) {
            size_t n;
            uint8_t *b = saved(c, 3, &n);
            wall_drop(&c);
            whole(G_DIRTY, 0);
            NEED(!wall_import(w, b, n, &c, 0));
            free(b);
            enum wall_result r = answer(&c, 0, 0);
            NEED(r == (!i ? WALL_ASKS : why ? WALL_TRAPPED : WALL_DONE));
        }
        NEED(why ? wall_why(c) == why : value(c) == 0);
        wall_drop(&c);
    }
}
static void question_deep_in_the_stack(void) { struct wall_call *c = 0; NEED(start(&c, G_DEEP_ASK, 200, 0) == WALL_ASKS && answer(&c, 2, 0) == WALL_DONE && value(c) == 0); wall_drop(&c); }
static void fifty_calls_mixed(void) {
    struct wall_call *c[50] = {0};
    for (u i = 0; i < 50; i++) NEED(start(c + i, G_ASK, i % 5 + 1, 0) == WALL_ASKS);
    for (u i = 0; i < 50; i++) go_on(c + i * 7 % 50, i * 7 % 50 % 5 + 1);
}
static void clock_goes_on(void) { struct wall_call *c = 0; NEED(start(&c, G_CLOCK, 0, 0) == WALL_ASKS && answer(&c, 0, 0) == WALL_DONE && value(c) == 1); wall_drop(&c); }
static void drop_while_it_asks(void) { for (int i = 0; i < 200; i++) { struct wall_call *c = 0; NEED(start(&c, G_ASK, 2, 0) == WALL_ASKS); wall_drop(&c); wall_drop(&c); NEED(!c); } }
// ---- Ending badly
static void reports_a_trap(void) { traps(G_TRAP, 1, 1); traps(G_TRAP, 42, 42); }
static void ends_itself(void) { traps(G_LEAVE, 0, WHY_EXIT); traps(G_LEAVE, 1, WHY_EXIT); }
static void unknown_doors(void) { traps(G_DOOR0, 0, WHY_UNKNOWN_DOOR); traps(G_DOOR_READY, 0, WHY_UNKNOWN_DOOR); traps(G_DOOR5, 0, WHY_UNKNOWN_DOOR); traps(G_DOOR_LAST, 0, WHY_UNKNOWN_DOOR); }
static void reads_wild_memory(void) { where(); u a[] = {0, 8, at.base - 1, at.end, at.end + (1 << 20), 1ull << 40, 1ull << 47, ~0ull - 8, 0xffff000000000000}; for (int i = 0; i < 9; i++) traps(G_READ, a[i], 0); }
static void writes_wild_memory(void) { where(); u a[] = {0, 8, at.base - 1, at.end, at.end + (1 << 20), 1ull << 40, 1ull << 47, ~0ull - 8, 0xffff000000000000}; for (int i = 0; i < 9; i++) traps(G_WRITE, a[i], 0); }
static void writes_its_code(void) { where(); traps(G_WRITE, at.base, 0); traps(G_WRITE, at.data - 1, 0); }
static void jumps_wild(void) { where(); u a[] = {0, at.base + 2, at.end, 1ull << 40}; for (int i = 0; i < 4; i++) traps(G_JUMP, a[i], 0); }
static void runs_its_data(void) { where(); traps(G_JUMP, at.var, 0); traps(G_JUMP, at.end - 64, 0); }
static void impossible_instruction(void) { traps(G_BAD_INSN, 0, 0); traps(G_BREAK, 0, 0); traps(G_SECURE_CALL, 0, 0); }
static void one_system_call(void) { traps(G_SYSCALL, 64, 0); traps(G_SYSCALL, 4, 0); }
static void endless_recursion(void) { traps(G_RECURSE, 0, 0); }
static void loses_its_stack(void) { // may trap at once or only turn in circles; it must end alone
    struct wall_call *c = 0;
    enum wall_result r = start(&c, G_LOST_STACK, 0, 0);
    NEED(r == WALL_TRAPPED || r == WALL_OVER_LIMIT);
    wall_drop(&c);
}
static void hundred_faults(void) { for (int i = 0; i < 100; i++) traps(G_READ, 0, 0); }
// ---- Turns, stopping, limits
static void loop_ends_with_its_turn(void) {
    struct wall_call *c = 0;
    u t = ms(), before = 0;
    enum wall_result r = start(&c, G_LOOP, 0, 5000000);
    for (int i = 0; i < 5; i++) {
        NEED(r == WALL_TURN_OVER && wall_cpu(c) > before);
        before = wall_cpu(c);
        r = wall_run(w, &c, 0, 0, 5000000);
    }
    NEED(ms() - t < 2000);
    wall_drop(&c);
}
enum { LONG = 200000000 }; // rounds: far longer than a turn, also when a busy machine lets the clock wait
static void translations_are_forgotten(void) { // also by a call that goes on in the middle of computing, behind the other
    for (int k = 0; k < 400; k++) {
        struct wall_call *c = 0, *slow = 0;
        if (k % 40 == 0) NEED(start(&slow, G_MAPPED, 1, 2000000) != WALL_HOST_ERROR);
        enum wall_result r = start(&c, G_MAPS, k % 4, 0);
        NEED(r == WALL_DONE || r == WALL_TRAPPED); // a wall may refuse it
        if (slow) {
            enum wall_result e;
            while ((e = wall_run(w, &slow, 0, 0, 20000000)) == WALL_TURN_OVER) ;
            NEED(e == WALL_DONE && value(slow) == 0x111100002222);
        }
        wall_drop(&c), wall_drop(&slow);
        NEED(whole(G_MAPPED, 0) == 0x111100002222);
    }
}
static void registers_over_turns(void) {
    struct wall_call *c = 0;
    u want = whole(G_REGS_TURN, LONG);
    int turns = 0;
    enum wall_result r;
    for (r = start(&c, G_REGS_TURN, LONG, 2000000); r == WALL_TURN_OVER; r = wall_run(w, &c, 0, 0, 2000000)) {
        turns++;
        if (turns < 4) whole(G_REGS_TURN, 11);
    }
    NEED(r == WALL_DONE && turns >= 2 && value(c) == want);
    wall_drop(&c);
}
static void turns_and_questions(void) {
    struct wall_call *c = 0;
    u n = LONG;
    int turns = 0;
    NEED(start(&c, G_ASK_LOOP, n, 1000000) == WALL_ASKS && value(c) == 1);
    enum wall_result r = answer(&c, 10, 1000000);
    for (; r == WALL_TURN_OVER; turns++) r = wall_run(w, &c, 0, 0, 1000000);
    NEED(r == WALL_ASKS && value(c) == 2 && turns);
    NEED(answer(&c, 20, 0) == WALL_DONE && value(c) == 30 + n * (n - 1) / 2);
    wall_drop(&c);
}
static void no_text_when_a_turn_is_over(void) {
    struct wall_call *c = 0;
    size_t n;
    NEED(start(&c, G_LOOP, 0, 1000000) == WALL_TURN_OVER && !wall_text(c, &n) && !n);
    NEED(answer(&c, 1, 1000000) == WALL_MISUSE); // it did not ask
    NEED(wall_run(w, &c, 0, 0, 1000000) == WALL_TURN_OVER);
    wall_drop(&c);
}
static int waiting;
static void *stopper(void *x) { (void)x; usleep(30000); wall_stop(w); return 0; }
static void stopped_from_another_thread(void) {
    pthread_t t;
    struct wall_call *c = 0;
    u a = ms();
    NEED(!pthread_create(&t, 0, stopper, 0));
    enum wall_result r = start(&c, G_LOOP, 0, 0);
    a = ms() - a;
    pthread_join(t, 0);
    NEED(r == WALL_TURN_OVER && a >= 20 && a < 1000);
    wall_drop(&c);
}
static void stop_with_nothing_running(void) { for (int i = 0; i < 100; i++) { wall_stop(w); struct wall_call *c = 0; NEED(start(&c, G_ASK, 1, 0) == WALL_ASKS); wall_stop(w); go_on(&c, 1); } }
static void *stop_storm(void *x) { (void)x; while (__atomic_load_n(&waiting, __ATOMIC_SEQ_CST)) { wall_stop(w); usleep(50); } return 0; }
static void stops_while_it_starts_again(void) { // after a fault the machine may need a new process: a stop may not break that
    pthread_t t;
    waiting = 1;
    int bad = 0;
    NEED(!pthread_create(&t, 0, stop_storm, 0));
    for (int i = 0; i < 100 && !bad; i++) {
        struct wall_call *c = 0;
        enum wall_result r = start(&c, G_READ, 0, 0);
        while (r == WALL_TURN_OVER) r = wall_run(w, &c, 0, 0, 0);
        bad = r != WALL_TRAPPED;
        wall_drop(&c);
    }
    __atomic_store_n(&waiting, 0, __ATOMIC_SEQ_CST);
    pthread_join(t, 0);
    NEED(!bad);
}
static void a_storm_of_stops(void) { // every call still ends right, however often it is stopped
    pthread_t t;
    waiting = 1;
    int turns = 0, bad = 0;
    NEED(!pthread_create(&t, 0, stop_storm, 0));
    u begin = ms();
    for (u i = 0; (i < 300 || (turns < 5 && ms() - begin < 10000)) && !bad; i++) { // until some stops really hit a call
        struct wall_call *c = 0;
        u n = i % 4 + 1;
        enum wall_result r = start(&c, G_ASK, n, 0);
        while (r == WALL_TURN_OVER || r == WALL_ASKS) {
            size_t k;
            u q = 0;
            const void *p = wall_text(c, &k);
            if (r == WALL_ASKS) memcpy(&q, p, 8), r = answer(&c, q + 7, 0);
            else turns++, r = wall_run(w, &c, 0, 0, 0);
        }
        size_t k;
        const void *p = wall_text(c, &k);
        u v = asked(n);
        bad = r != WALL_DONE || k != 8 || memcmp(p, &v, 8);
        wall_drop(&c);
    }
    __atomic_store_n(&waiting, 0, __ATOMIC_SEQ_CST);
    pthread_join(t, 0);
    NEED(!bad);
    NEED(turns); // else no stop ever hit and this showed nothing
}
static void reopen(struct wall_limits l) { wall_close(w); w = opened(l); NEED(w); }
static void computing_limit(void) {
    reopen((struct wall_limits){20000000, 0});
    struct wall_call *c = 0;
    u t = ms();
    NEED(start(&c, G_LOOP, 0, 0) == WALL_OVER_LIMIT && wall_why(c) == WHY_CPU); // even without a turn
    NEED(wall_cpu(c) >= 20000000 && ms() - t < 2000);
    NEED(wall_run(w, &c, 0, 0, 0) == WALL_MISUSE);
    wall_drop(&c);
    enum wall_result r = start(&c, G_LOOP, 0, 3000000);
    int turns = 0;
    for (; r == WALL_TURN_OVER; turns++) { // how many turns fit depends on how busy the machine is; the sum does not
        NEED(wall_cpu(c) < 20000000);
        r = wall_run(w, &c, 0, 0, 3000000);
    }
    NEED(r == WALL_OVER_LIMIT && wall_why(c) == WHY_CPU && wall_cpu(c) >= 20000000 && turns < 20);
    wall_drop(&c);
}
static void paused_time_is_not_computing_time(void) { // the machine does something else for 0.4 s in the middle of a call
    pid_t me = getpid(), p = fork();
    if (!p) usleep(10000), kill(me, SIGSTOP), usleep(400000), kill(me, SIGCONT), _exit(0); // stops only this test
    struct wall_call *c = 0;
    u t = ms();
    enum wall_result r = start(&c, G_REGS_TURN, 200000000, 0);
    t = ms() - t;
    waitpid(p, 0, 0);
    NEED(r == WALL_DONE);
    NEED(t >= 400); // else the pause missed the call and this showed nothing
    NEED(wall_cpu(c) / 1000000 + 200 < t);
    wall_drop(&c);
}
static void computing_time_has_the_right_size(void) { // nanoseconds, not another unit. The best of ten: the machine may be busy
    double best = 0;
    for (int i = 0; i < 10; i++) {
        struct wall_call *c = 0;
        struct timespec a, b;
        clock_gettime(CLOCK_MONOTONIC, &a);
        NEED(start(&c, G_REGS_TURN, 20000000, 0) == WALL_DONE);
        clock_gettime(CLOCK_MONOTONIC, &b);
        double share = wall_cpu(c) / ((b.tv_sec - a.tv_sec) * 1e9 + b.tv_nsec - a.tv_nsec);
        NEED(share < 1.2);
        if (share > best) best = share;
        wall_drop(&c);
    }
    NEED(best > 0.2);
}
static void size_limit(void) {
    reopen((struct wall_limits){0, 20000});
    struct wall_call *c = 0;
    NEED(start(&c, G_ASK, 1, 0) == WALL_ASKS && wall_state_bytes(c) <= 20000);
    go_on(&c, 1);
    NEED(start(&c, G_BIG_ASK, 0, 0) == WALL_OVER_LIMIT && wall_why(c) == WHY_STATE);
    wall_drop(&c);
}
static void out_of_memory_inside(void) { NEED(whole(G_HEAP, 0) == 1); }
static void unaligned_reads(void) { NEED(whole(G_UNALIGNED, 0) == 0x0807060504030201); }
// ---- A fresh start each time
static void nothing_left_behind(void) {
    u a = whole(G_SUM, 0);
    whole(G_DIRTY, 0);
    NEED(whole(G_SUM, 0) == a);
    traps(G_DIRTY, 1, 0);
    NEED(whole(G_SUM, 0) == a);
    struct wall_call *c = 0;
    NEED(start(&c, G_WRITE_AND_ASK, 77, 0) == WALL_ASKS && whole(G_SUM, 0) == a);
    wall_drop(&c);
    NEED(start(&c, G_LOOP, 0, 1000000) == WALL_TURN_OVER && whole(G_SUM, 0) == a);
    wall_drop(&c);
}
static void same_start_every_time(void) {
    struct wall_info a, b;
    wall_info(w, &a);
    u s = whole(G_SUM, 0);
    reopen((struct wall_limits){1000000000, 0});
    wall_info(w, &b);
    NEED(!memcmp(a.program, b.program, 32) && !memcmp(a.start, b.start, 32) && a.data_bytes == b.data_bytes && whole(G_SUM, 0) == s);
}
static void misuse(void) {
    struct wall_call *c = 0;
    uint8_t *b = 0;
    size_t n;
    NEED(start(&c, G_ECHO, 0, 0) == WALL_DONE && answer(&c, 1, 0) == WALL_MISUSE && wall_export(w, c, 1, &b, &n));
    wall_drop(&c);
    NEED(start(&c, G_LOOP, 0, 1000000) == WALL_TURN_OVER && wall_export(w, c, 1, &b, &n)); // not at a question
    wall_drop(&c);
    char err[256] = "";
    NEED(!wall_open("/does/not/exist", (struct wall_limits){0, 0}, err) && *err);
    *err = 0;
    NEED(!wall_open("/bin/sh", (struct wall_limits){0, 0}, err) && *err);
}
// ---- Saved calls
static uint8_t *saved(struct wall_call *c, u number, size_t *n) { uint8_t *b = 0; NEED(!wall_export(w, c, number, &b, n)); return b; }
static void saved_and_continued(void) {
    struct wall_call *c = 0;
    size_t n;
    NEED(start(&c, G_ASK, 3, 0) == WALL_ASKS);
    uint8_t *b = saved(c, 99, &n);
    wall_drop(&c);
    reopen((struct wall_limits){1000000000, 0}); // nothing but the bytes is left
    for (int i = 0; i < 2; i++) { // a row can be continued as often as one likes
        u number = 0;
        NEED(!wall_import(w, b, n, &c, &number) && number == 99);
        go_on(&c, 3);
    }
    free(b);
}
static void saved_at_every_question(void) {
    struct wall_call *c = 0;
    enum wall_result r = start(&c, G_ASK, 40, 0);
    while (r == WALL_ASKS) {
        size_t n, m;
        u cpu = wall_cpu(c), q = value(c);
        uint8_t *b = saved(c, 5, &n);
        wall_drop(&c);
        NEED(!wall_import(w, b, n, &c, 0) && wall_cpu(c) == cpu && value(c) == q);
        uint8_t *d = saved(c, 5, &m);
        NEED(m == n && !memcmp(b, d, n)); // the same call gives the same bytes
        free(b), free(d);
        r = answer(&c, q + 7, 0);
    }
    NEED(r == WALL_DONE && value(c) == asked(40));
    wall_drop(&c);
}
static void *break_the_machine(void *later) { // on Linux, behind both walls: the process that runs the guest is killed from outside
    char f[64], l[256] = "";
    if (later) usleep(30000);
    snprintf(f, 64, "/proc/self/task/%d/children", getpid());
    FILE *o = fopen(f, "r");
    if (o) (void)!fgets(l, sizeof l, o), fclose(o);
    if (atoi(l) > 0) kill(atoi(l), SIGKILL);
    return 0;
}
static void the_wall_itself_fails(void) { // that is not the call's fault: nobody hears of a trap, and what was put aside goes on elsewhere
#ifdef __APPLE__
    printf("     not tested here: this machine cannot be broken from outside\n");
#else
    for (int computing = 0; computing < 2; computing++) {
        struct wall_call *c = 0, *other = 0;
        size_t n, m;
        NEED(start(&c, G_ASK, 3, 0) == WALL_ASKS);
        u q = value(c), cpu = wall_cpu(c);
        uint8_t *b = saved(c, 6, &n);
        if (computing) {
            pthread_t t;
            NEED(!pthread_create(&t, 0, break_the_machine, w));
            enum wall_result r = start(&other, G_LOOP, 0, 0);
            pthread_join(t, 0);
            NEED(r == WALL_HOST_ERROR && !other);
        } else
            break_the_machine(0);
        NEED(answer(&c, q + 7, 0) == WALL_HOST_ERROR);
        NEED(start(&other, G_ECHO, 0, 0) == WALL_HOST_ERROR && !other);
        uint8_t *d = saved(c, 6, &m);
        NEED(value(c) == q && wall_cpu(c) == cpu && m == n && !memcmp(b, d, n)); // unchanged
        reopen((struct wall_limits){1000000000, 0});
        go_on(&c, 3);
        NEED(!wall_import(w, b, n, &c, 0));
        go_on(&c, 3);
        free(b), free(d);
    }
#endif
}
// A row of a form that this build does not know, correctly sealed: refused, but not as damage, because another build can continue it.
static void unknown_rows_stay(void) {
    static const struct { int at, bytes; u v; enum row_verdict why; int stays; } t[] = {
        {4, 2, ROW_FORMAT + 1, ROW_BAD_FORMAT, 1}, {8, 2, DOOR_REGISTERS + 1, ROW_BAD_DOOR_RULES, 1}, {10, 1, 2, ROW_BAD_PROCESSOR, 1}, {11, 1, 1, ROW_BAD_KEY, 1},
        {176, 4, STAGE_WAITING + 1, ROW_OTHER_STAGE, 1}, {176, 4, ~0u, ROW_OTHER_STAGE, 1}, {196, 4, 1, ROW_BAD_FORMAT, 1}, {16, 8, 1, ROW_WRONG_PROGRAM, 1},
        {48, 8, 1, ROW_WRONG_START, 1}, {0, 1, 'f', ROW_NOT_A_ROW, 0}, {180, 4, 1 << 20, ROW_BAD_LENGTH, 0}, {ROW_HEADER + 32 * 8, 8, 0, ROW_BAD_REGISTERS, 0}};
    struct wall_call *c = 0, *x = 0;
    size_t n;
    NEED(start(&c, G_ASK, 2, 0) == WALL_ASKS);
    uint8_t *b = saved(c, 1, &n), *d = malloc(n);
    for (size_t i = 0; i < sizeof t / sizeof *t; i++) {
        memcpy(d, b, n);
        row_put(d + t[i].at, t[i].v, t[i].bytes);
        sha256(d, n - ROW_SEAL, d + n - ROW_SEAL);
        int v = wall_import(w, d, n, &x, 0);
        if (v != (int)t[i].why || x) printf("     changed at %d: %s\n", t[i].at, row_verdicts[v]);
        NEED(v == (int)t[i].why && !x && row_stays(v) == t[i].stays);
    }
    memcpy(d, b, n), d[n - 1] ^= 1;
    NEED(wall_import(w, d, n, &x, 0) == ROW_BAD_SEAL && !x && !row_stays(ROW_BAD_SEAL));
    NEED(!wall_import(w, b, n, &x, 0)); // as it was: it can still be continued
    go_on(&x, 2), go_on(&c, 2);
    free(b), free(d);
}
static void damaged_rows_refused(void) {
    struct wall_call *c = 0, *x = 0;
    size_t n;
    NEED(start(&c, G_ASK, 2, 0) == WALL_ASKS);
    uint8_t *b = saved(c, 1, &n);
    for (size_t i = 0; i < n; i++) {
        b[i] ^= 1 << i % 8;
        NEED(wall_import(w, b, n, &x, 0) != ROW_OK && !x);
        b[i] ^= 1 << i % 8;
        if (i % 7 == 0) NEED(wall_import(w, b, i, &x, 0) != ROW_OK && !x);
    }
    // Sealed properly by somebody who changed it.
    struct row r;
    uint8_t *d = malloc(n), regs[ROW_REGS];
    NEED(!row_read(b, n, &r));
    r.program[0] ^= 1, row_write(&r, d), r.program[0] ^= 1;
    NEED(wall_import(w, d, n, &x, 0) == ROW_WRONG_PROGRAM);
    r.start[31] ^= 1, row_write(&r, d), r.start[31] ^= 1;
    NEED(wall_import(w, d, n, &x, 0) == ROW_WRONG_START);
    memcpy(regs, r.regs, ROW_REGS);
    r.regs = regs;
    row_put(regs + 32 * 8, row_u64(regs + 32 * 8) + 4, 8), row_write(&r, d);
    NEED(wall_import(w, d, n, &x, 0) == ROW_BAD_REGISTERS); // it would go on somewhere else
    free(d);
    go_on(&c, 2); // the call itself is not touched by any of this
    free(b);
}
// ---- Calls that go on from a record
static u split_sum(u rounds) { // what G_SPLIT returns when each question q is answered with q + 7
    u s = 0;
    for (u i = 0; i < rounds; i++) s += s * 31 + i + 7;
    return s;
}
static void split_calls_keep_or_drop_their_memory(void) { // every choice at every request gives the same result
    size_t n;
    for (u way = 0; way < 64; way++) {
        struct wall_call *c = 0;
        static char rec[WALL_BOX];
        u asked = 0, fresh = 0;
        enum wall_result r = start(&c, G_SPLIT, 6, 0);
        for (; r == WALL_ASKS; asked++) {
            u q = value(c) + 7, cpu = wall_cpu(c);
            const void *p = wall_record(c, &n);
            NEED(!p == (asked % 3 == 2) && (p || !n));
            if (p && way >> asked & 1) {
                NEED(n > 4000 && n <= sizeof rec);
                memcpy(rec, p, n);
                wall_drop(&c);
                if (asked % 2) whole(G_DIRTY, 0);
                r = wall_continue(w, &c, rec, n, &q, 8, cpu, 0);
                NEED(wall_cpu(c) >= cpu);
                fresh++;
            } else
                r = answer(&c, q, 0);
        }
        NEED(r == WALL_DONE && asked == 6 && value(c) == split_sum(6) && fresh == (u)__builtin_popcountll(way & 27));
        NEED(!wall_record(c, &n));
        wall_drop(&c);
    }
}
static void a_record_goes_on_in_another_machine(void) {
    struct wall_call *c = 0;
    size_t n;
    static char rec[WALL_BOX];
    NEED(start(&c, G_SPLIT, 1, 0) == WALL_ASKS);
    u q = value(c) + 7;
    const void *p = wall_record(c, &n);
    NEED(p);
    memcpy(rec, p, n);
    wall_drop(&c);
    reopen((struct wall_limits){1000000000, 0});
    for (int i = 0; i < 2; i++) {
        NEED(wall_continue(w, &c, rec, n, &q, 8, 0, 0) == WALL_DONE && value(c) == split_sum(1));
        wall_drop(&c);
    }
    rec[32] ^= 1; // the guest itself says that this is no record of its own
    NEED(wall_continue(w, &c, rec, n, &q, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_FRAME_REFUSED);
    NEED(answer(&c, 1, 0) == WALL_MISUSE);
    wall_drop(&c);
}
static void the_runners_kernel_and_this_wall_agree(void) { // on where the name of a request stands
    for (u way = 0; way < 8; way++) {
        struct wall_call *c = 0;
        u sum = 0, asked = 0, in[5] = {6};
        size_t n;
        enum wall_result r = start(&c, G_BY_KERNEL, 0, 0);
        for (; r == WALL_ASKS; asked++) {
            u q = value(c) + 7;
            const void *p = wall_record(c, &n);
            NEED(p && n == 24 && q == sum * 31 + asked + 7);
            sum += q;
            if (way >> asked & 1) {
                memcpy(in + 1, p, 24);
                wall_drop(&c);
                in[3] ^= 1; // the name of another request
                NEED(wall_continue(w, &c, in, 32, &q, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_BAD_FRAME);
                wall_drop(&c);
                in[3] ^= 1;
                r = wall_continue(w, &c, in, 32, &q, 8, 0, 0);
            } else
                r = answer(&c, q, 0);
        }
        NEED(r == WALL_DONE && asked == 3 && value(c) == sum);
        wall_drop(&c);
    }
}
static enum wall_result late(struct wall_call **c, u arg, const void *a, size_t n, u cpu, u turn) {
    u in[3] = {G_LATE, arg, 0x8877665544332211}; // the last 8 bytes name the request
    return wall_continue(w, c, in, 24, a, n, cpu, turn);
}
static void odd_records(void) {
    struct wall_call *c = 0;
    size_t n;
    traps(G_OFFERS, 0, WHY_BAD_FRAME), traps(G_OFFERS, 1, WHY_BAD_FRAME), traps(G_OFFERS, 2, WHY_BAD_FRAME), traps(G_OFFERS, 7, WHY_BAD_FRAME);
    NEED(start(&c, G_OFFERS, 3, 0) == WALL_DONE && !wall_record(c, &n) && !n);
    wall_drop(&c);
    // The record stays with its request when the turn ends in between, however often.
    int turns = 0;
    enum wall_result r = start(&c, G_OFFERS, 4, 2000000);
    for (; r == WALL_TURN_OVER; turns++) {
        NEED(!wall_record(c, &n));
        r = wall_run(w, &c, 0, 0, 2000000);
    }
    const u *p = wall_record(c, &n);
    NEED(r == WALL_ASKS && turns && p && n == 16 && p[0] == 4 && p[1] == 7);
    uint8_t *b = saved(c, 1, &n); // saved as memory it is a call like any other
    NEED(answer(&c, 5, 0) == WALL_DONE && value(c) == 5);
    wall_drop(&c);
    NEED(!wall_import(w, b, n, &c, 0) && !wall_record(c, &n) && answer(&c, 5, 0) == WALL_DONE && value(c) == 5);
    free(b);
    wall_drop(&c);
    NEED(start(&c, G_OFFERS, 5, 0) == WALL_ASKS && wall_record(c, &n) && answer(&c, 1, 0) == WALL_ASKS && value(c) == 2 && !wall_record(c, &n));
    wall_drop(&c);
    for (u i = 0; i < WALL_BOX; i++) big[i] = pattern(i, 21);
    big[0] = G_OFFERS, memset(big + 1, 0, 15), big[8] = 6;
    NEED(wall_run(w, &c, big, WALL_BOX, 0) == WALL_ASKS && value(c) == 3);
    const void *all = wall_record(c, &n);
    NEED(all && n == WALL_BOX);
    wall_drop(&c);
}
static void the_answer_comes_when_it_is_asked_for(void) {
    struct wall_call *c = 0;
    u five = 5;
    NEED(late(&c, 0, &five, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_BAD_FRAME); wall_drop(&c); // twice
    // The answer belongs to one request. Who names another one or none, asks something first or ends without it, is over.
    for (int i = 0; i < 6; i++) {
        NEED(late(&c, (u[]){1, 12, 13, 14, 15, 17}[i], &five, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_BAD_FRAME && !wall_text(c, &(size_t){0}));
        wall_drop(&c);
    }
    enum wall_result r16 = late(&c, 16, &five, 8, 0, 2000000);
    NEED(r16 == WALL_TURN_OVER);
    while (r16 == WALL_TURN_OVER) r16 = wall_run(w, &c, 0, 0, 2000000);
    NEED(r16 == WALL_TRAPPED && wall_why(c) == WHY_BAD_FRAME); wall_drop(&c);
    NEED(late(&c, 19, &five, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == 42); wall_drop(&c);
    NEED(late(&c, 18, &five, 8, 0, 0) == WALL_ASKS && value(c) == 9 && answer(&c, 4, 0) == WALL_DONE && value(c) == 9); wall_drop(&c);
    NEED(wall_continue(w, &c, &five, 7, &five, 8, 0, 0) == WALL_MISUSE && !c); // no room for a name
    NEED(late(&c, 2, &five, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_FRAME_REFUSED); wall_drop(&c);
    NEED(late(&c, 5, &five, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_FRAME_REFUSED); wall_drop(&c);
    // Why it cannot go on: 1 says that the record is another program's, and only 1.
    NEED(late(&c, 7, &five, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_FRAME_OTHER); wall_drop(&c);
    NEED(late(&c, 8, &five, 8, 0, 0) == WALL_TRAPPED && wall_why(c) == WHY_FRAME_REFUSED); wall_drop(&c);
    enum wall_result r9 = late(&c, 9, &five, 8, 0, 2000000);
    NEED(r9 == WALL_TURN_OVER);
    while (r9 == WALL_TURN_OVER) r9 = wall_run(w, &c, 0, 0, 2000000);
    NEED(r9 == WALL_TRAPPED && wall_why(c) == WHY_FRAME_OTHER); wall_drop(&c);
    NEED(late(&c, 11, &five, 8, 0, 0) == WALL_ASKS && answer(&c, 1, 0) == WALL_TRAPPED && wall_why(c) == WHY_UNKNOWN_DOOR); wall_drop(&c); // too late to refuse
    traps(G_LATE, 0, WHY_UNKNOWN_DOOR), traps(G_LATE, 2, WHY_UNKNOWN_DOOR), traps(G_LATE, 7, WHY_UNKNOWN_DOOR); // a call from its start has no such doors
    int turns = 0;
    enum wall_result r = late(&c, 3, &five, 8, 0, 2000000);
    for (; r == WALL_TURN_OVER; turns++) r = wall_run(w, &c, 0, 0, 2000000);
    NEED(r == WALL_DONE && turns && value(c) == 5); wall_drop(&c);
    for (turns = 0, r = late(&c, 6, &five, 8, 0, 2000000); r == WALL_TURN_OVER; turns++) r = wall_run(w, &c, 0, 0, 2000000);
    NEED(r == WALL_TRAPPED && turns && wall_why(c) == WHY_BAD_FRAME); wall_drop(&c); // twice, in different turns
    for (u i = 0; i < WALL_BOX; i++) big[i] = pattern(i, 33);
    NEED(late(&c, 4, big, WALL_BOX, 0, 0) == WALL_DONE && value(c) == hash(big, WALL_BOX)); wall_drop(&c);
    NEED(late(&c, 4, 0, 0, 0, 0) == WALL_DONE && value(c) == hash(big, 0)); wall_drop(&c);
    NEED(late(&c, 4, big, WALL_BOX + 1, 0, 0) == WALL_TOO_LARGE && !c);
    NEED(late(&c, 3, &five, 8, 999000000, 0) == WALL_OVER_LIMIT && wall_why(c) == WHY_CPU); wall_drop(&c); // the time it used before counts
    NEED(start(&c, G_ASK, 1, 0) == WALL_ASKS && late(&c, 0, &five, 8, 0, 0) == WALL_MISUSE);
    go_on(&c, 1);
    reopen((struct wall_limits){0, 20000}); // record and answer count as state
    NEED(start(&c, G_OFFERS, 5, 0) == WALL_ASKS);
    size_t with = wall_state_bytes(c);
    NEED(answer(&c, 1, 0) == WALL_ASKS && with == wall_state_bytes(c) + 16); wall_drop(&c); // the same call without a record
    reopen((struct wall_limits){0, with});
    NEED(start(&c, G_OFFERS, 5, 0) == WALL_ASKS); wall_drop(&c);
    reopen((struct wall_limits){0, with - 1});
    NEED(start(&c, G_OFFERS, 5, 0) == WALL_OVER_LIMIT && wall_why(c) == WHY_STATE); wall_drop(&c);
    reopen((struct wall_limits){0, 20000});
    NEED(late(&c, 3, big, 30000, 0, 1000000) == WALL_OVER_LIMIT && wall_why(c) == WHY_STATE); wall_drop(&c);
}
// ---- Kept rows (tests/rows): calls saved once and continued by every later version
static const struct { const char *name; int what; u arg, answers, answer; } kept[] = {
    {"ask-1", G_ASK, 1, 0, 0}, {"ask-3-first", G_ASK, 3, 0, 0}, {"ask-3-last", G_ASK, 3, 2, 0}, {"empty-question", G_EMPTY_ASK, 0, 0, 0},
    {"registers-first", G_REGS_ASK, 0, 0, 0}, {"registers-second", G_REGS_ASK, 0, 1, 0}, {"deep", G_DEEP_ASK, 40, 0, 2}, {"memory", G_WRITE_AND_ASK, 4711, 0, 0}};
enum { KEPT = sizeof kept / sizeof *kept };
static int keep(const char *dir, int make) {
    char path[4096];
    if (!(w = opened((struct wall_limits){1000000000, 0}))) return 1;
    if (setjmp(out)) return 1;
    for (int i = 0; i < KEPT; i++) {
        struct wall_call *c = 0;
        int what = kept[i].what;
        snprintf(path, sizeof path, "%s/%s.row", dir, kept[i].name);
        FILE *f = fopen(path, make ? "wbx" : "rb"); // a kept row is never written again
        if (!f) return perror(path), 1;
        if (make) {
            size_t n;
            enum wall_result r = start(&c, what, kept[i].arg, 0);
            for (u k = 0; k < kept[i].answers; k++) r = answer(&c, what == G_ASK ? value(c) + 7 : 0, 0);
            NEED(r == WALL_ASKS);
            uint8_t *b = saved(c, i, &n);
            NEED(fwrite(b, 1, n, f) == n);
            free(b);
            wall_drop(&c);
        } else {
            static uint8_t b[1 << 20];
            size_t n = fread(b, 1, sizeof b, f);
            u number;
            int v = wall_import(w, b, n, &c, &number);
            if (v) return printf("FAIL %s: %s\n", kept[i].name, row_verdicts[v]), 1;
            NEED(number == (u)i);
            if (what == G_ASK) go_on(&c, kept[i].arg);
            else {
                enum wall_result r = WALL_ASKS;
                while (r == WALL_ASKS) r = what == G_EMPTY_ASK ? wall_run(w, &c, 0, 0, 0) : answer(&c, kept[i].answer, 0);
                NEED(r == WALL_DONE && value(c) == (what == G_WRITE_AND_ASK));
                wall_drop(&c);
            }
            printf("ok   %s\n", kept[i].name);
        }
        fclose(f);
    }
    wall_close(w);
    return 0;
}
static void unknown(void) { NEED(!"a case of this name"); }
static const struct { const char *name; void (*run)(void); } all[] = {
#define C(f) {#f, f}
    C(echo), C(empty_input), C(largest_input), C(input_too_large), C(largest_question), C(answer_too_large), C(largest_result), C(announces_too_much),
    C(one_question), C(many_questions), C(empty_question), C(memory_over_a_question), C(all_memory_over_a_question), C(registers_over_a_question), C(thread_words_over_a_question), C(question_deep_in_the_stack),
    C(fifty_calls_mixed), C(clock_goes_on), C(drop_while_it_asks), C(reports_a_trap), C(ends_itself), C(unknown_doors), C(reads_wild_memory),
    C(writes_wild_memory), C(writes_its_code), C(jumps_wild), C(runs_its_data), C(impossible_instruction), C(one_system_call), C(endless_recursion),
    C(loses_its_stack), C(hundred_faults), C(loop_ends_with_its_turn), C(registers_over_turns), C(translations_are_forgotten), C(turns_and_questions), C(no_text_when_a_turn_is_over),
    C(stopped_from_another_thread), C(stop_with_nothing_running), C(a_storm_of_stops), C(stops_while_it_starts_again), C(computing_limit), C(computing_time_has_the_right_size), C(paused_time_is_not_computing_time), C(size_limit), C(out_of_memory_inside),
    C(unaligned_reads), C(nothing_left_behind), C(same_start_every_time), C(misuse), C(saved_and_continued), C(saved_at_every_question), C(the_wall_itself_fails), C(damaged_rows_refused), C(unknown_rows_stay),
    C(split_calls_keep_or_drop_their_memory), C(a_record_goes_on_in_another_machine), C(the_runners_kernel_and_this_wall_agree), C(odd_records), C(the_answer_comes_when_it_is_asked_for)};
enum { N = sizeof all / sizeof *all };
static int one(const char *name) {
    void (*f)(void) = unknown;
    for (int i = 0; i < N; i++) if (!strcmp(all[i].name, name)) f = all[i].run;
    alarm(30);
    if (!(w = opened((struct wall_limits){1000000000, 0}))) return 1;
    if (setjmp(out)) return 1; // the process ends; nothing to clean up
    struct wall_info a, b;
    struct wall_call *witness = 0;
    size_t n;
    wall_info(w, &a);
    u fresh = whole(G_SUM, 0);
    NEED(start(&witness, G_ASK, 4, 0) == WALL_ASKS);
    uint8_t *row = saved(witness, 1, &n);
    f();
    NEED(whole(G_SUM, 0) == fresh);
    wall_info(w, &b);
    NEED(!memcmp(a.start, b.start, 32));
#ifdef __linux__
    extern uint64_t pretend_remembered __attribute__((weak)); // the books of the imitation of Apple's hypervisor, if it plays
    NEED(!&pretend_remembered || !pretend_remembered);
#endif
    if (wall_run(w, &witness, 0, 0, 0) == WALL_HOST_ERROR) NEED(!"the wall still works");
    wall_drop(&witness);
    NEED(!wall_import(w, row, n, &witness, 0)); // continued twice from the same bytes: once above with a wrong answer, once right
    go_on(&witness, 4);
    free(row);
    wall_close(w);
    return 0;
}
int main(int c, char **v) {
    setvbuf(stdout, 0, _IOLBF, 1 << 16);
    if (c < 2) return fprintf(stderr, "usage: suite GUEST [CASE]\n"), 2;
    guest = v[1];
    if (c > 3) return keep(v[3], !strcmp(v[2], "keep"));
    if (c > 2) return one(v[2]);
    // Each case is one start of this program with a third word. Without it, or with a copy as parent, nothing more is started.
    if (getenv("SUITE_COPY")) return fprintf(stderr, "a copy of the suite does not start the suite\n"), 3;
    setenv("SUITE_COPY", "1", 1);
    pid_t pid[N];
    int bad = 0, next = 0, running = 0;
    while (next < N || running) {
        if (next < N && running < 4) {
            fflush(stdout);
            if (!(pid[next] = fork())) execv(v[0], (char *[]){v[0], v[1], (char *)all[next].name, 0}), _exit(9);
            next++, running++;
            continue;
        }
        int st;
        pid_t p = wait(&st);
        for (int i = 0; i < next; i++)
            if (pid[i] == p) {
                running--;
                bad += st != 0;
                if (st) printf("FAIL %s%s\n", all[i].name, WIFSIGNALED(st) ? " (the host process died or hung)" : "");
                else printf("ok   %s\n", all[i].name);
            }
    }
    printf("CONFORMANCE cases=%d failed=%d\n", N, bad);
    return bad != 0;
}
