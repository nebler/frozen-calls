#include <stdlib.h>
#include <string.h>
#include "admin.h"
#include "ahead.h"
#include "example.h"
#include "http.h"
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
static struct actor *ids[1 << 16];
struct actor **life_of(rk_str id) {
    u h = 0;
    for (size_t i = 0; i < id.len; i++)
        h = (h ^ (uint8_t)id.ptr[i]) * 11400714819323198485ull;
    struct actor **a = &ids[h >> 48];
    while (*a && ((*a)->id.n != id.len || memcmp((*a)->id.p, id.ptr, id.len)))
        a = &(*a)->twin;
    return a;
}
static long holds(const struct comp *c) {
    return c->n * 12l + c->len + c->nframe + c->nlate;
}
static struct call *here;
void lingers(struct call *k) {
    here = k;
}
void displace(void) {
    if (here)
        frozen(here, 1);
}
// Counts the memory of a call while it is frozen.
void frozen(struct call *k, int yes) {
    if (here == k)
        here = 0;
    if (yes)
        wall_note(&k->c);
    long n = !yes ? 0 : k->small ? k->c.n * 12l : holds(&k->c) + holds(&k->ahead) + (long)sizeof *k;
    n += yes ? example_holds(k) : 0;
    n += yes && k->in_turn ? (long)k->pend.n : 0; // its input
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
// Lets go of an actor that has ended. An answer that Rivet still owes one of its requests may never come, so nothing
// waits for it but a small rest: Rivet has the address of the request, and an answer that is only late finds the way
// from there to here.
void actor_gone(struct actor *a) {
    if (!a->ended || a->busy)
        return;
    if (a->h) {
        struct actor **p = find(a->h);
        *p = a->next;
        p = life_of((rk_str){(char *)a->id.p, a->id.n});
        *p = a->twin;
        free(a->id.p);
        a->id = (struct buf){0};
        rk_actor_ctx_release(rt, a->h, 0);
        a->h = 0;
        free(a->info.p);
        free(a->left);
        free(a->was);
        a->info = (struct buf){0};
        a->left = a->was = 0;
        a->waiting = a->room = a->nwas = 0;
    }
    count.unanswered += (a->calls != 0) - a->owed;
    a->owed = a->calls != 0;
    if (a->calls)
        return;
    count.uneven += a->bytes != 0; // only now: a late answer still takes off what its request held
    free(a->table);
    free(a->watching);
    free(a);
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
    if (k->slot) {
        example_drop(k);
        k = not_later(k);
    }
    if (k->ender) // its end is not recorded, or nobody knows
        admin_ended(k->ender, "unknown"), k->ender = 0;
    frozen(k, 0);
    rests(k, 0);
    if (k->http)
        http_drop(k);
    if (k->in_wait)
        not_held_back(k);
    if (k->in_turn)
        turn_leave(k);
    // All of this goes now, also if an answer is still to come: it may never come.
    if (k->tx && (!k->sent || k->a->ended)) // else the transaction is taken back after the answer
        rk_sql_tx_release(rt, k->tx, 0), k->tx = 0;
    if (k->awake)
        rk_region_end(rt, k->awake, 0);
    if (k->inv)
        rk_actor_ctx_release(rt, k->inv, 0);
    if (k->cancel)
        rk_cancel_token_release(rt, k->cancel, 0);
    k->awake = k->inv = k->cancel = 0;
    wall_drop(&k->c);
    ahead_drop(k);
    free(k->pend.p);
    free(k->end.p);
    free(k->why.p);
    k->pend = k->end = k->why = (struct buf){0};
    if (k->sent || k->queued) { // still on its way somewhere; let go when it comes back
        k->dead = 1;
        return;
    }
    *k->me = k->sister;
    if (k->sister)
        k->sister->me = k->me;
    k->a->inside -= k->has_turn;
    k->a->calls--;
    actor_gone(k->a);
    free(k);
    count.live--;
}
