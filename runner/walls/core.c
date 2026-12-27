// Everything about calls that is the same behind every wall: the freshly warmed guest, what a call changed in it, limits,
// and saved calls. The machine (machine.h) only runs instructions.
#include "api.h"
#include "machine.h"
#include "row.h"
#include "sha256.h"
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "saved calls are copied as little-endian words"
#endif
enum { BOX_ALL = 65536, STEP = 16 };
struct box {
    uint64_t len, trap, used, no_memory, low, parked, pad[2]; // low, parked: see wall.c, below_stack
    char text[WALL_BOX];
};
_Static_assert(sizeof(struct box) == BOX_ALL && BOX_ALL == ROW_BOX_WORDS * 8 && REG_WORDS * 8 == ROW_REGS, "layout");
struct wall {
    struct image im;
    struct wall_info info;
    struct wall_limits lim;
    void *m;
    char *mem;       // the guest's memory, from im.base
    uint64_t *data;  // its data part
    uint64_t *fresh; // the data part after warming up
    uint8_t *tmp;    // room for the largest list of changes
    size_t words;
    struct regs ready;
    int broken;
    _Atomic uint64_t turn; // odd while a turn runs
    _Atomic uint64_t stop_turn;
    int stop;
};
struct wall_call {
    int state, why;
    uint64_t cpu;
    uint8_t start[32];
    struct regs r;
    uint8_t *changes; // as in a row: (first word, count, words...)
    char *text;       // the request or result; for a call whose turn is over, the whole box
    size_t changes_n, text_n;
    char *record; // offered since the last request
    size_t record_n;
    char *late; // the answer that a guest which goes on from a record has not taken yet
    size_t late_n;
    uint64_t name; // of the request whose answer it is: the last 8 bytes of the record
    int from_record; // 1: goes on from a record; 2: and has asked for something since, so it cannot refuse the record any more
};
struct wall *wall_open(const char *file, struct wall_limits lim, char err[256]) {
    struct wall *w = calloc(1, sizeof *w);
    if (!w || image_load(file, &w->im, err)) {
        if (!w) snprintf(err, 256, "no memory");
        free(w);
        return 0;
    }
    size_t all = w->im.end - w->im.base, code = w->im.data - w->im.base, data = all - code;
    w->lim = lim;
    w->words = data / 8;
    w->info.kind = machine.kind;
    w->info.code_bytes = code;
    w->info.data_bytes = data;
    // The program number: where it lies and all its bytes before the first instruction.
    uint8_t *h = malloc(32 + all);
    w->fresh = malloc(data);
    w->tmp = malloc(data * 2);
    if (!h || !w->fresh || !w->tmp) {
        snprintf(err, 256, "no memory");
        free(h);
        goto fail;
    }
    row_put(h, w->im.entry, 8), row_put(h + 8, w->im.base, 8), row_put(h + 16, w->im.data, 8), row_put(h + 24, w->im.end, 8);
    memcpy(h + 32, w->im.start, all);
    sha256(h, 32 + all, w->info.program);
    free(h);
    if (!(w->m = machine.open(&w->im, &w->mem, err))) goto fail;
    w->data = (uint64_t *)(w->mem + code);
    w->ready.pc = w->im.entry;
    uint64_t cpu;
    int e = machine.run(w->m, &w->ready, 1, 10000000000ull, &w->stop, &cpu);
    if (e != 1) {
        snprintf(err, 256, "the guest did not start: %d at %llx", e, (unsigned long long)w->ready.pc);
        goto fail;
    }
    memcpy(w->fresh, w->data, data);
    sha256(w->mem, all, w->info.start);
    return w;
fail:
    wall_close(w);
    return 0;
}
void wall_close(struct wall *w) {
    if (!w) return;
    if (w->m) machine.close(w->m);
    free(w->im.start);
    free(w->fresh);
    free(w->tmp);
    free(w);
}
void wall_info(const struct wall *w, struct wall_info *i) { *i = w->info; }
void wall_stop(struct wall *w) {
    uint64_t t = w->turn;
    if (!(t & 1)) return;
    w->stop_turn = t;
    __atomic_store_n(&w->stop, 1, __ATOMIC_SEQ_CST);
    machine.kick(w->m);
}
// Puts the guest's memory back to the fresh one and returns the length of the list of what was different.
static size_t reset(struct wall *w) {
    size_t n = 0, open = 0, next = 0;
    for (size_t i = ROW_BOX_WORDS; i < w->words; i += STEP) {
        uint64_t d = 0;
        for (int j = 0; j < STEP; j++) d |= w->data[i + j] ^ w->fresh[i + j];
        if (!d) continue;
        for (size_t j = i; j < i + STEP; j++)
            if (w->data[j] != w->fresh[j]) {
                if (!n || j != next) {
                    open = n;
                    row_put(w->tmp + n, j, 4);
                    row_put(w->tmp + n + 4, 0, 4);
                    n += 8;
                }
                memcpy(w->tmp + n, w->data + j, 8);
                n += 8;
                next = j + 1;
                row_put(w->tmp + open + 4, row_u32(w->tmp + open + 4) + 1, 4);
            }
        memcpy(w->data + i, w->fresh + i, STEP * 8);
    }
    memset(w->data, 0, BOX_ALL);
    return n;
}
// What lies below the stack of a guest that asks: nobody reads it again, so it is not kept.
static void below_stack(struct wall *w) {
    const struct box *b = (void *)w->data;
    uint64_t size = w->words * 8, low = b->low - w->im.data, at = b->parked - w->im.data;
    if (low % 8 || low < BOX_ALL || low >= size || at % 8 || at < BOX_ALL || at >= size) return;
    uint64_t sp = w->data[at / 8] - w->im.data;
    if (sp < size && sp > low) memset((char *)w->data + low, 0, (sp - low) / 8 * 8);
}
static void apply(struct wall *w, const uint8_t *c, size_t n) {
    for (size_t at = 0; at < n;) {
        size_t s = row_u32(c + at), k = row_u32(c + at + 4);
        memcpy(w->data + s, c + at + 8, k * 8);
        at += 8 + k * 8;
    }
}
static void empty(struct wall_call *c) {
    free(c->changes);
    c->changes = 0;
    c->changes_n = 0;
}
static enum wall_result run(struct wall *w, struct wall_call **pc, const void *text, size_t n, uint64_t turn_ns);
enum wall_result wall_run(struct wall *w, struct wall_call **pc, const void *text, size_t n, uint64_t turn_ns) { return run(w, pc, text, n, turn_ns); }
enum wall_result wall_continue(struct wall *w, struct wall_call **pc, const void *text, size_t n, const void *answer, size_t answer_n, uint64_t cpu, uint64_t turn_ns) {
    if (w->broken) return WALL_HOST_ERROR;
    if (*pc) return WALL_MISUSE;
    if (n > WALL_BOX || answer_n > WALL_BOX) return WALL_TOO_LARGE;
    if (n < 8) return WALL_MISUSE;
    struct wall_call *c = calloc(1, sizeof *c);
    if (!c || !(c->late = malloc(answer_n + 1))) return free(c), WALL_HOST_ERROR;
    if (answer_n) memcpy(c->late, answer, answer_n);
    c->late_n = answer_n;
    memcpy(&c->name, (const char *)text + n - 8, 8);
    c->from_record = 1;
    c->cpu = cpu;
    enum wall_result r = run(w, &c, text, n, turn_ns);
    if (r == WALL_HOST_ERROR) wall_drop(&c);
    else *pc = c;
    return r;
}
static enum wall_result run(struct wall *w, struct wall_call **pc, const void *text, size_t n, uint64_t turn_ns) {
    struct wall_call *c = *pc;
    if (w->broken) return WALL_HOST_ERROR;
    int first = !c, fresh = !c || !c->state; // a call of wall_continue is there, but has not run
    if (!fresh && ((c->state != WALL_ASKS && c->state != WALL_TURN_OVER) || memcmp(c->start, w->info.start, 32))) return WALL_MISUSE;
    if (c && c->state == WALL_TURN_OVER && n) return WALL_MISUSE;
    if (n > WALL_BOX) return WALL_TOO_LARGE;
    struct box *b = (void *)w->data;
    if (first && !(c = calloc(1, sizeof *c))) return WALL_HOST_ERROR;
    if (fresh) {
        c->r = w->ready;
        memcpy(c->start, w->info.start, 32);
    }
    apply(w, c->changes, c->changes_n);
    if (c->state == WALL_TURN_OVER)
        memcpy(b, c->text, BOX_ALL);
    else {
        if (n) memcpy(b->text, text, n);
        b->len = n;
    }
    // A turn is never longer than the computing time this call has left.
    uint64_t left = w->lim.cpu_ns > c->cpu ? w->lim.cpu_ns - c->cpu : 1, used = 0, now = 0;
    if (w->lim.cpu_ns && (!turn_ns || left < turn_ns)) turn_ns = left;
    struct regs r = c->r;
    int e, bad = 0, took = 0;
    // The record offered so far: an earlier turn's, unless that was for a request that is answered now.
    char *record = 0;
    size_t record_n = 0;
    int offered = c->state == WALL_TURN_OVER && c->record;
    uint64_t t = ++w->turn;
    for (;; used += now) { // `used` never passes turn_ns by more than a tick, so this ends
        e = machine.run(w->m, &r, 0, !turn_ns ? 0 : used < turn_ns ? turn_ns - used : 1, &w->stop, &now);
        if (e == M_TURN && __atomic_exchange_n(&w->stop, 0, __ATOMIC_SEQ_CST) && w->stop_turn != t) continue; // a stop that was meant for an earlier turn
        if (e == 4) {
            bad = offered || !b->len || b->len > WALL_BOX;
            if (bad) break;
            if (!(record = malloc(b->len))) e = M_HOST;
            else {
                memcpy(record, b->text, record_n = b->len);
                offered = 1;
                continue;
            }
        } else if (e == 5 && c->from_record) {
            // The answer belongs to one request, and the guest has to say which one it thinks that is.
            bad = took || !c->late || b->len != c->name;
            if (bad) break;
            memcpy(b->text, c->late, b->len = c->late_n);
            took = 1;
            continue;
        }
        // It asks for something else first, or ends without the answer: it does not go on from where its record stands.
        bad = (e == 2 || (e == 3 && !b->trap)) && c->late && !took;
        break;
    }
    used += now;
    ++w->turn;
    char *keep = 0;
    size_t keep_n = 0;
    int state, why = 0;
    if (e == M_HOST) goto host;
    if (bad)
        state = WALL_TRAPPED, why = WHY_BAD_FRAME;
    else if (e == M_TURN) {
        state = WALL_TURN_OVER;
        keep_n = BOX_ALL;
    } else if (e == 2 || e == 3) {
        state = e == 2 ? WALL_ASKS : WALL_DONE;
        keep_n = b->len;
        if (e == 3 && b->trap)
            state = WALL_TRAPPED, why = b->trap < 0x7fffffff ? (int)b->trap : 0x7fffffff;
        else if (b->len > WALL_BOX)
            state = WALL_TRAPPED, why = WHY_BAD_LENGTH;
    } else if (e == 6 && c->from_record == 1)
        state = WALL_TRAPPED, why = b->len == 1 ? WHY_FRAME_OTHER : WHY_FRAME_REFUSED;
    else
        state = WALL_TRAPPED, why = e == M_FAULT || e == 9 ? WHY_FAULT : e == 7 ? WHY_EXIT : WHY_UNKNOWN_DOOR;
    if (w->lim.cpu_ns && (state == WALL_TURN_OVER || state == WALL_ASKS) && c->cpu + used >= w->lim.cpu_ns)
        state = WALL_OVER_LIMIT, why = WHY_CPU;
    if (state != WALL_TRAPPED && state != WALL_OVER_LIMIT) {
        if (!(keep = malloc(keep_n + 1))) goto host;
        memcpy(keep, state == WALL_TURN_OVER ? (char *)b : b->text, keep_n);
    } else
        keep_n = 0;
    if (state == WALL_ASKS) below_stack(w);
    size_t k = reset(w), rec = state != WALL_ASKS && state != WALL_TURN_OVER ? 0 : record ? record_n : offered ? c->record_n : 0;
    size_t late = state == WALL_TURN_OVER && c->late && !took ? c->late_n : 0;
    uint8_t *list = 0;
    if (state == WALL_ASKS || state == WALL_TURN_OVER) {
        if (w->lim.state_bytes && sizeof *c + k + keep_n + rec + late > w->lim.state_bytes) {
            state = WALL_OVER_LIMIT, why = WHY_STATE;
            free(keep);
            keep = 0, keep_n = 0;
        } else if (!(list = malloc(k + 1)))
            goto host;
        else
            memcpy(list, w->tmp, k);
    }
    empty(c);
    free(c->text);
    if (list) c->changes = list, c->changes_n = k;
    if (!list || took) free(c->late), c->late = 0, c->late_n = 0;
    if (!list || record || !offered) free(c->record), c->record = 0, c->record_n = 0;
    if (list && record) c->record = record, c->record_n = record_n, record = 0;
    free(record);
    c->text = keep;
    c->text_n = keep_n;
    c->r = r;
    c->cpu += used;
    c->state = state;
    if (c->from_record && state == WALL_ASKS) c->from_record = 2;
    c->why = why;
    *pc = c;
    return state;
host:
    w->broken = 1;
    free(keep);
    free(record);
    if (first) free(c);
    return WALL_HOST_ERROR;
}
const void *wall_text(const struct wall_call *c, size_t *n) {
    int has = c && (c->state == WALL_ASKS || c->state == WALL_DONE);
    *n = has ? c->text_n : 0;
    return has ? c->text : 0;
}
int wall_why(const struct wall_call *c) { return c ? c->why : 0; }
uint64_t wall_cpu(const struct wall_call *c) { return c ? c->cpu : 0; }
size_t wall_state_bytes(const struct wall_call *c) { return c ? sizeof *c + c->changes_n + c->text_n + c->record_n + c->late_n : 0; }
const void *wall_record(const struct wall_call *c, size_t *n) {
    int has = c && c->state == WALL_ASKS && c->record;
    *n = has ? c->record_n : 0;
    return has ? c->record : 0;
}
void wall_drop(struct wall_call **c) {
    if (!*c) return;
    empty(*c);
    free((*c)->text);
    free((*c)->record);
    free((*c)->late);
    free(*c);
    *c = 0;
}
int wall_export(const struct wall *w, const struct wall_call *c, uint64_t number, uint8_t **out, size_t *n) {
    if (!c || c->state != WALL_ASKS || memcmp(c->start, w->info.start, 32)) return -1;
    struct row r = {.data_words = w->words, .cpu_ns = c->cpu, .saves = 1, .stage = STAGE_ASKED,
                    .regs = (const uint8_t *)&c->r, .changes = c->changes, .changes_n = c->changes_n,
                    .request = (const uint8_t *)c->text, .request_n = c->text_n};
    memcpy(r.program, w->info.program, 32);
    memcpy(r.start, w->info.start, 32);
    row_put(r.call, number, 8);
    *n = row_size(&r);
    if (!(*out = malloc(*n))) return -1;
    row_write(&r, *out);
    return 0;
}
int wall_import(struct wall *w, const uint8_t *b, size_t n, struct wall_call **out, uint64_t *number) {
    struct row r;
    int v = row_read(b, n, &r);
    if (v) return v;
    if (memcmp(r.program, w->info.program, 32)) return ROW_WRONG_PROGRAM;
    if (memcmp(r.start, w->info.start, 32)) return ROW_WRONG_START;
    if (r.data_words != w->words) return ROW_BAD_LENGTH;
    for (size_t at = 0; at < r.changes_n;) {
        size_t s = row_u32(r.changes + at), k = row_u32(r.changes + at + 4);
        at += 8;
        for (; k--; s++, at += 8) // a word that did not change has no place in the list
            if (row_u64(r.changes + at) == w->fresh[s]) return ROW_BAD_CHANGES;
    }
    struct regs g;
    memcpy(&g, r.regs, sizeof g);
    // It must stand directly behind the instruction that asks, with its stack in its own memory, or with none: a guest that
    // parks its registers in memory before it asks finds its stack there.
    uint32_t door;
    if (g.pc < w->im.base + 4 || g.pc >= w->im.data || (g.sp && (g.sp < w->im.data + BOX_ALL || g.sp > w->im.end))) return ROW_BAD_REGISTERS;
    memcpy(&door, w->mem + (g.pc - 4 - w->im.base), 4);
    if (door != 0xd4000042) return ROW_BAD_REGISTERS;
    struct wall_call *c = calloc(1, sizeof *c);
    if (!c || !(c->changes = malloc(r.changes_n + 1)) || !(c->text = malloc(r.request_n + 1))) {
        wall_drop(&c);
        return ROW_NO_MEMORY;
    }
    memcpy(c->changes, r.changes, r.changes_n);
    memcpy(c->text, r.request, r.request_n);
    c->changes_n = r.changes_n;
    c->text_n = r.request_n;
    c->state = WALL_ASKS;
    c->cpu = r.cpu_ns;
    c->r = g;
    memcpy(c->start, r.start, 32);
    *out = c;
    if (number) *number = row_u64(r.call);
    return ROW_OK;
}
