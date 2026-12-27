#include "example.h"
#include "clock.h"
#include "life.h"
#include "settings.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
// Nothing of this is saved or reaches a computer: rows and their limits are the same with and without it. An example
// belongs to one actor and to one program. The first call that waits gives its own list for it, so nothing is copied
// for a call that stays alone; it takes the list back if nobody else uses it.
enum { MOST = 65536 }; // bytes of a list of changes; a longer one stays as it is
struct example {
    struct example *next;
    const u *fresh;     // of its program
    struct call *maker; // whose list it is, while that call waits
    uint32_t refs, n;   // refs: the calls that are packed against it, also its maker
    struct chg *c;
};
struct packed {
    struct example *of;
    uint32_t n, len; // so many changes the list has, and so many bytes `diff`
    u sum;           // of the list
    uint8_t diff[];  // for each word that is different: how far from the last one, which of its bytes, and these bytes
};
static u value(const struct chg *c) {
    return c->v0 | (u)c->v1 << 32;
}
static u add(u sum, u i, u v) {
    return ((sum ^ i) * 1099511628211ull ^ v) * 0x9e3779b97f4a7c15ull ^ sum >> 29;
}
static void charge(struct actor *a, const struct example *x, int sign) {
    long n = sign * (long)(sizeof *x + x->n * sizeof *x->c);
    a->bytes += n;
    count.frozen_bytes += n;
}
long example_holds(const struct call *k) {
    return k->packed ? (long)sizeof *k->packed + k->packed->len : 0;
}
// The sum of a list, or 0 if it is not exactly what the wall writes: rising places in the memory of the computer, each
// with a value that a fresh one does not have. Only such a list comes back the same.
static u exact(const struct comp *c, const u *fresh) {
    u sum = 1;
    if (!wall_fits(c->image, c->c, c->n))
        return 0;
    for (uint32_t i = 0; i < c->n; i++) {
        if (value(c->c + i) == fresh[c->c[i].i])
            return 0;
        sum = add(sum, c->c[i].i, value(c->c + i));
    }
    return sum ? sum : 1;
}
// Writes what makes the list different from the example. Returns the length, or `most` when it would not be less.
static uint32_t compare(const struct comp *c, const struct example *x, const u *fresh, uint8_t *out, uint32_t most) {
    uint32_t n = 0, last = 0, i = 0, j = 0;
    while (i < c->n || j < x->n) {
        uint32_t at = j == x->n || i < c->n && c->c[i].i < x->c[j].i ? c->c[i].i : x->c[j].i;
        u is = i < c->n && c->c[i].i == at ? value(c->c + i++) : fresh[at];
        u was = j < x->n && x->c[j].i == at ? value(x->c + j++) : fresh[at];
        if (is == was)
            continue;
        if (n + 5 + 1 + 8 >= most)
            return most;
        uint32_t far = at - last;
        last = at;
        for (; far > 127; far >>= 7)
            out[n++] = far | 128;
        out[n++] = far;
        uint8_t *which = out + n++;
        *which = 0;
        for (int b = 0; b < 8; b++)
            if ((is ^ was) >> 8 * b & 255)
                *which |= 1 << b, out[n++] = is >> 8 * b;
    }
    return n;
}
// The list again. Every number in `p` is checked. Returns 0 if it is not what was packed.
static struct chg *expand(const struct packed *p, u words) {
    const struct example *x = p->of;
    const u *fresh = x->fresh;
    struct chg *c = malloc(p->n * sizeof *c + 1);
    uint32_t n = 0, j = 0, at = 0, i = 0;
    u sum = 1, v;
    for (int more = 1; more;) {
        uint32_t next = words;
        u far = 0;
        if (i < p->len) {
            for (int s = 0;; s += 7) {
                if (i >= p->len || s > 28)
                    goto bad;
                far |= (u)(p->diff[i] & 127) << s;
                if (p->diff[i++] < 128)
                    break;
            }
            if (!far || far >= words - at)
                goto bad;
            next = at += far;
        } else
            more = 0;
        for (; j < x->n && x->c[j].i < next; j++) {
            if (n == p->n)
                goto bad;
            c[n++] = x->c[j];
            sum = add(sum, x->c[j].i, value(x->c + j));
        }
        if (!more)
            break;
        v = j < x->n && x->c[j].i == next ? value(x->c + j++) : fresh[next];
        if (i >= p->len)
            goto bad;
        uint8_t which = p->diff[i++];
        for (int b = 0; b < 8; b++)
            if (which >> b & 1) {
                if (i >= p->len)
                    goto bad;
                v = v & ~(255ull << 8 * b) | (u)p->diff[i++] << 8 * b;
            }
        if (v == fresh[next])
            continue;
        if (n == p->n)
            goto bad;
        c[n++] = (struct chg){next, (uint32_t)v, (uint32_t)(v >> 32)};
        sum = add(sum, next, v);
    }
    if (n == p->n && (sum ? sum : 1) == p->sum)
        return c;
bad:
    free(c);
    return 0;
}
#ifdef server_time // the tests damage what a call is packed to
__attribute__((weak)) void test_packed(void *bytes, size_t n) {}
#else
#define test_packed(...)
#endif
static void unlink_(struct actor *a, struct example *x) {
    struct example **p = &a->examples;
    while (*p != x)
        p = &(*p)->next;
    *p = x->next;
    a->nexamples--;
}
// The call has its own list again, and the example is gone. Only for its maker, and when nobody else uses it.
static void give_back(struct call *k) {
    struct example *x = k->packed->of;
    k->c.c = x->c;
    k->c.n = k->c.cap = x->n;
    charge(k->a, x, -1);
    unlink_(k->a, x);
    free(x);
    free(k->packed);
    k->packed = 0;
}
void example_drop(struct call *k) {
    struct packed *p = k->packed;
    if (!p)
        return;
    struct example *x = p->of;
    k->packed = 0;
    free(p);
    if (x->maker == k)
        x->maker = 0;
    if (--x->refs)
        return;
    charge(k->a, x, -1);
    unlink_(k->a, x);
    free(x->c);
    free(x);
}
static void attach(struct call *k, struct example *x, u sum, const uint8_t *diff, uint32_t len) {
    struct packed *p = k->packed = malloc(sizeof *p + len);
    *p = (struct packed){x, k->c.n, len, sum};
    memcpy(p->diff, diff, len);
    x->refs++;
    k->c.c = 0;
    k->c.n = k->c.cap = 0;
}
void example_pack(struct call *k) {
    static uint8_t diff[MOST], best[MOST];
    struct comp *c = &k->c;
    struct actor *a = k->a;
    uint32_t today = c->n * sizeof *c->c, len = today / 4 * 3;
    u words;
    if (!set.examples || !c->n || c->state != W_DOOR || c->frame || c->late || k->again || today > MOST ||
        k->wake < wallclock() + SHORT_WAIT)
        return;
    const u *fresh = wall_fresh(c->image, &words);
    u sum = exact(c, fresh);
    if (!sum)
        return;
    struct example **found = 0, *x;
    for (struct example **p = &a->examples; *p && len > today / 4; p = &(*p)->next) // that is good enough
        if ((*p)->fresh == fresh) {
            uint32_t n = compare(c, *p, fresh, diff, len);
            if (n < len)
                found = p, len = n, memcpy(best, diff, n);
        }
    if (found) {
        x = *found; // to the front: the next one is probably like it, too
        *found = x->next;
        x->next = a->examples;
        a->examples = x;
        free(c->c);
        attach(k, x, sum, best, len);
    } else {
        if (a->nexamples >= (int)set.examples) { // the one that was of no use for longest, if only its maker holds it
            struct example *old = 0;
            for (x = a->examples; x; x = x->next)
                if (x->refs == 1 && x->maker)
                    old = x;
            if (!old)
                return;
            struct call *maker = old->maker;
            give_back(maker);
            frozen(maker, 1);
        }
        x = malloc(sizeof *x);
        *x = (struct example){a->examples, fresh, k, 0, c->n, realloc(c->c, today)};
        a->examples = x;
        a->nexamples++;
        charge(a, x, 1);
        attach(k, x, sum, 0, 0);
    }
    frozen(k, 1);
}
void example_unpack(struct call *k) {
    struct packed *p = k->packed;
    u words;
    if (!p)
        return;
    if (p->of->refs == 1 && p->of->maker == k)
        give_back(k);
    else {
        wall_fresh(k->c.image, &words);
        test_packed(p->diff, p->len);
        k->c.c = expand(p, words);
        if (!k->c.c) {
            fprintf(stderr, "one: the memory of a waiting call is damaged in this server\n");
            if (k->kept) // its table would save what is here. The row is right, and the next server goes on from it
                _exit(1);
            k->c.state = W_BROKEN;
        } else
            k->c.n = k->c.cap = p->n;
        example_drop(k);
    }
    frozen(k, 1);
}
