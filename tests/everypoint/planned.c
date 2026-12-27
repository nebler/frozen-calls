// Planned calls as rows of a table of their own, until the table of calls has them. They only count as started
// (`begun`, set by rivet.c) once the actor starts or the job fires after their time: the tests
// look at the rows and at the job. PLAN_SAYS=word:n: the first n requests to add a row are not sent, and this is why.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "clock.h"
#include "effect.h"
#include "planned.h"
long counted_bytes(void) { // what the server counts for its frozen calls (rivet.c, COUNTED=1)
    return count.live ? (long)count.frozen_bytes : 0;
}
// What the calls of an actor take in this process while they do not run, as the allocator has rounded it (HELD=1): the
// record, its changes, its box and answer, its place in the heap of waiting calls, and the examples they share.
#ifdef __APPLE__
#include <malloc/malloc.h>
#include "example.h"
#include "life.h"
long held_bytes(u h) {
    struct actor *a = *find(h);
    long n = 0;
    for (struct call *k = a ? a->all : 0; k; k = k->sister)
        n += sizeof k + malloc_size(k) + malloc_size(k->c.c) + malloc_size(k->packed) +
             (k->small ? 0 : malloc_size(k->c.box) + malloc_size(k->pend.p) + malloc_size(k->end.p));
    return a ? n + examples_hold(a) : 0;
}
#endif
void planned_number(const struct owner *o, const char *call, u own, u counter, char out[PLANNED_NUMBER + 1]) {
    effect_number(o, own, counter, out);
    memcpy(out, "due:", 4), out[PLANNED_NUMBER] = 0;
}
const char *planned_add(struct call *k, const struct planned *p, u user_data) {
    static char word[40];
    static int left = -1;
    if (left < 0)
        left = getenv("PLAN_SAYS") && sscanf(getenv("PLAN_SAYS"), "%39[^:]:%d", word, &left) == 2 ? left : 0;
    if (left > 0 && strcmp(word, "gone")) {
        left--;
        return word;
    }
    rk_sql_value v[5] = {{.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)p->number.ptr, p->number.len}},
                         {.kind = RK_SQL_INTEGER, .integer = p->due},
                         {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)p->action.ptr, p->action.len}},
                         {.kind = RK_SQL_BLOB, .bytes = {(const uint8_t *)p->args.ptr, p->args.len}},
                         {.kind = RK_SQL_INTEGER, .integer = left <= 0}};
    left -= left > 0;
    return rk_sql_tx_execute(rt, k->tx,
                             S("INSERT INTO _planned (number, due, action, args, sure) SELECT ?, ?, ?, ?, EXISTS "
                               "(SELECT 1 FROM _engine) WHERE ? RETURNING 1"),
                             v, 5, user_data, 0)
               ? "storage"
               : 0;
}
void planned_saved(struct actor *a, int64_t due) {}
bool planned_page(struct actor *a, int64_t after_due, rk_str after_number, int limit, u user_data) {
    rk_sql_value v = {.kind = RK_SQL_INTEGER, .integer = limit};
    return !rk_sql_execute(rt, a->h,
                           S("SELECT number, due FROM _planned WHERE begun IS NULL ORDER BY due, number LIMIT ?"), &v,
                           1, user_data, 0);
}
bool planned_cancel(struct call *k, rk_str number, u user_data) {
    return false;
}
