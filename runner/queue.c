#include <stdlib.h>
#include "queue.h"
// Calls that wait for their turn, first come first served.
static struct call *head, *tail;
void ready(struct call *k) {
    k->queued = 1;
    k->next = 0;
    if (tail)
        tail->next = k;
    else
        head = k;
    tail = k;
}
struct call *next_ready(void) {
    struct call *k = head;
    if (k && !(head = k->next))
        tail = 0;
    if (k)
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
}
void not_later(struct call *r) {
    size_t i = r->slot - 1;
    struct call *k = heap[--nheap];
    r->slot = 0;
    if (r == k)
        return;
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
}
struct call *due(u time) {
    if (!nheap || heap[0]->wake > time)
        return 0;
    struct call *k = heap[0];
    not_later(k);
    return k;
}
u next_due(void) {
    return nheap ? heap[0]->wake : ~0ull;
}
