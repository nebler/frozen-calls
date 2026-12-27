// Who runs next (runner/queue.c), alone: no actor waits longer than one turn of every other actor.
#include <stdio.h>
#include <stdlib.h>
#include "queue.h"
struct call *example_pack(struct call *k) { return k; }
struct call *example_unpack(struct call *k) { return k; }
enum { ACTORS = 5, MOST = 100 };
static struct actor actor[ACTORS];
static struct call calls[ACTORS][MOST];
static int wrong;
#define MUST(x, ...)                                                                                                   \
    if (!(x) && ++wrong < 9)                                                                                           \
    printf(__VA_ARGS__), puts("")
int main(void) {
    static const int many[ACTORS] = {100, 1, 3, 0, 40}; // calls of each actor that always want to compute
    int served[ACTORS] = {0}, since[ACTORS] = {0}, next[ACTORS] = {0}, all = 0;
    for (int a = 0; a < ACTORS; a++)
        for (int i = 0; i < many[a]; i++, all++)
            calls[a][i].a = actor + a, ready(&calls[a][i]);
    for (int turn = 0; turn < 4000; turn++) {
        struct call *k = next_ready();
        MUST(k && !k->queued, "turn %d: nobody, or still marked as queued", turn);
        if (!k)
            break;
        int a = k->a - actor, i = k - calls[a];
        MUST(i == next[a], "actor %d: call %d before call %d", a, i, next[a]);
        next[a] = (i + 1) % many[a];
        for (int b = 0; b < ACTORS; b++)
            if (many[b] && b != a)
                MUST(++since[b] <= ACTORS, "actor %d waited %d turns", b, since[b]);
        since[a] = 0, served[a]++;
        ready(k);
    }
    int got = 0;
    while (any_ready() && got <= all)
        got += next_ready() != 0;
    MUST(got == all && !next_ready(), "%d of %d calls were left in the queue", got, all);
    // A call that comes back after the queue was empty is found.
    ready(&calls[1][0]);
    MUST(next_ready() == &calls[1][0] && !any_ready(), "lost after the queue was empty");
    // The line of one actor: in order, and whoever leaves it from any place is not in it any more.
    for (int i = 0; i < 6; i++)
        hold_back(&calls[0][i]);
    not_held_back(&calls[0][0]), not_held_back(&calls[0][3]), not_held_back(&calls[0][5]), hold_back(&calls[0][0]);
    static const int left[] = {1, 2, 4, 0};
    for (int i = 0; i < 4; i++)
        MUST(held_back(actor) == &calls[0][left[i]], "the line: not call %d", left[i]);
    MUST(!held_back(actor) && !calls[0][4].in_wait, "the line is not empty");
    printf("turns %d %d %d %d, %d wrong\n", served[0], served[1], served[2], served[4], wrong);
    return wrong != 0;
}
