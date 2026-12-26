#include <stdlib.h>
#include "ahead.h"
#include "life.h"
#include "queue.h"
#include "../calls/calls.h"
rk_runtime *rt;
struct counters count;
static struct actor *tab[1 << 16];
struct actor **find(u h) {
    struct actor **a = &tab[(h * 11400714819323198485ull) >> 48];
    while (*a && (*a)->h != h)
        a = &(*a)->next;
    return a;
}
static long holds(const struct comp *c) {
    return c->n * 12l + c->len + c->nframe + c->nlate;
}
// Counts the memory of a call while it is frozen.
void frozen(struct call *k, int yes) {
    long n = yes ? holds(&k->c) + holds(&k->ahead) + (long)sizeof *k : 0;
    count.frozen_bytes += n - k->counted;
    k->a->bytes += n - k->counted;
    k->counted = n;
    if (count.frozen_bytes > count.peak_bytes)
        count.peak_bytes = count.frozen_bytes;
}
// Counts the calls that hold nothing here but their place in the queue: all of it is in their row too.
void rests(struct call *k, int yes) {
    k->a->resting += yes - k->resting;
    k->resting = yes;
}
void leaves(struct actor *a, u id, u image) {
    if (a->waiting == a->room)
        a->left = realloc(a->left, (a->room = a->room * 2 + 8) * sizeof *a->left);
    a->left[a->waiting++] = (struct left){id, image};
}
// Lets go of the actor itself once it has ended and nothing here uses it.
void actor_gone(struct actor *a) {
    if (a->ended && !a->calls && !a->busy) {
        struct actor **p = find(a->h);
        *p = a->next;
        count.uneven += a->bytes != 0;
        rk_actor_ctx_release(rt, a->h, 0);
        free(a->info.p);
        free(a->left);
        free(a->was);
        free(a->table);
        free(a->watching);
        free(a);
    }
}
struct call *newcall(struct actor *a, u reply) {
    struct call *k = calloc(1, sizeof *k);
    k->a = a;
    k->reply = reply;
    k->mig = ~0ull;
    k->sister = a->all;
    k->me = &a->all;
    if (a->all)
        a->all->me = &k->sister;
    a->all = k;
    a->calls++;
    if (++count.live > count.peak)
        count.peak = count.live;
    return k;
}
// Lets go of a call. This sends nothing for it and changes nothing that is saved.
void drop(struct call *k) {
    frozen(k, 0);
    rests(k, 0);
    if (k->slot)
        not_later(k);
    if (k->in_wait)
        not_held_back(k);
    if (k->sent || k->queued) { // still on its way somewhere; let go when it comes back
        k->dead = 1;
        return;
    }
    if (k->tx)
        rk_sql_tx_release(rt, k->tx, 0);
    if (k->awake)
        rk_region_end(rt, k->awake, 0);
    if (k->inv)
        rk_actor_ctx_release(rt, k->inv, 0);
    if (k->cancel)
        rk_cancel_token_release(rt, k->cancel, 0);
    *k->me = k->sister;
    if (k->sister)
        k->sister->me = k->me;
    k->a->calls--;
    actor_gone(k->a);
    wall_drop(&k->c);
    ahead_drop(k);
    free(k->pend.p);
    free(k->end.p);
    free(k);
    count.live--;
}
