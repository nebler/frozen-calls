#include <stdlib.h>
#include "example.h"
#include "queue.h"
// Actors with calls that wait for their turn. They take turns, and so do the calls of each: an actor with many busy
// calls delays another actor by one turn, not by all of them.
static struct actor *head, *tail;
static void line_up(struct actor *a) {
    a->after = 0;
    if (tail)
        tail->after = a;
    else
        head = a;
    tail = a;
}
void ready(struct call *k) {
    struct actor *a = k->a;
    k->queued = 1;
    k->next = 0;
    if (a->ready_first) {
        a->ready_last->next = k;
        a->ready_last = k;
    } else {
        a->ready_first = a->ready_last = k;
        line_up(a);
    }
}
struct call *next_ready(void) {
    struct actor *a = head;
    if (!a)
        return 0;
    if (!(head = a->after))
        tail = 0;
    struct call *k = a->ready_first;
    if ((a->ready_first = k->next))
        line_up(a);
    k->queued = 0;
    return k;
}
int any_ready(void) {
    return head != 0;
}
// Calls that wait for a time: a heap, the earliest first.
static struct call **heap;
static size_t nheap, capheap;
static void place_at(size_t i, struct call *k) {
    heap[i] = k;
    k->slot = i + 1;
}
static void hup(size_t i, struct call *k) {
    while (i && heap[(i - 1) / 2]->wake > k->wake) {
        place_at(i, heap[(i - 1) / 2]);
        i = (i - 1) / 2;
    }
    place_at(i, k);
}
void later(struct call *k) {
    if (nheap == capheap)
        heap = realloc(heap, (capheap = capheap * 2 + 64) * sizeof *heap);
    hup(nheap++, k);
    k = example_pack(k);
    heap[k->slot - 1] = k;
}
struct call *not_later(struct call *r) {
    size_t i = r->slot - 1;
    struct call *k = heap[--nheap];
    int last = r == k;
    r->slot = 0;
    r = example_unpack(r);
    if (last)
        return r;
    for (;;) {
        size_t c = 2 * i + 1;
        if (c >= nheap)
            break;
        if (c + 1 < nheap && heap[c + 1]->wake < heap[c]->wake)
            c++;
        if (heap[c]->wake >= k->wake)
            break;
        place_at(i, heap[c]);
        i = c;
    }
    hup(i, k);
    return r;
}
struct call *due(u time) {
    if (!nheap || heap[0]->wake > time)
        return 0;
    return not_later(heap[0]);
}
u next_due(void) {
    return nheap ? heap[0]->wake : ~0ull;
}
static void line_add(struct call **first, struct call **last, struct call *k) {
    k->behind = 0;
    k->before = *last;
    if (*last)
        (*last)->behind = k;
    else
        *first = k;
    *last = k;
}
static void line_leave(struct call **first, struct call **last, struct call *k) {
    if (k->before)
        k->before->behind = k->behind;
    else
        *first = k->behind;
    if (k->behind)
        k->behind->before = k->before;
    else
        *last = k->before;
}
void hold_back(struct call *k) {
    k->in_wait = 1;
    line_add(&k->a->line_first, &k->a->line_last, k);
}
void not_held_back(struct call *k) {
    k->in_wait = 0;
    line_leave(&k->a->line_first, &k->a->line_last, k);
}
struct call *held_back(struct actor *a) {
    struct call *k = a->line_first;
    if (k)
        not_held_back(k);
    return k;
}
void turn_wait(struct call *k) {
    k->in_turn = 1;
    line_add(&k->a->turn_first, &k->a->turn_last, k);
}
void turn_leave(struct call *k) {
    k->in_turn = 0;
    line_leave(&k->a->turn_first, &k->a->turn_last, k);
}
