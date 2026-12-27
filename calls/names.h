// A list in the order in which its members came, and by it a table of their names: finding, adding and taking one costs the same
// however many there are. Members with one name are found in their order too. A member is a struct with a `struct name` in it, and the
// name's text belongs to that struct and stays the same while it is in the list. An empty list is all zeros and holds no memory.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
struct name { const char *text; struct name *next, *prev, *later, *earlier; uint32_t hash; }; // next, prev: of all; later, earlier: in one slot of the table
struct slot { struct name *first, *last; };
struct names { struct name *first, *last; struct slot *slot; uint32_t slots, n; };
#define MEMBER(type, field, name) ((type *)names_member((name), offsetof(type, field)))
static inline void *names_member(struct name *n, size_t at) { return n ? (char *)n - at : 0; }
static inline uint32_t name_hash(const char *s) {
    uint64_t h = 0xcbf29ce484222325;
    while (*s) h = (h ^ (uint8_t)*s++) * 0x100000001b3;
    return h ^ h >> 32;
}
static inline void name_in(struct names *l, struct name *n) {
    struct slot *s = &l->slot[n->hash & (l->slots - 1)];
    n->later = 0, n->earlier = s->last;
    *(s->last ? &s->last->later : &s->first) = n, s->last = n;
}
static inline void names_add(struct names *l, struct name *n, const char *text) { // at the end
    n->text = text, n->hash = name_hash(text), n->next = 0, n->prev = l->last;
    *(l->last ? &l->last->next : &l->first) = n, l->last = n;
    if (++l->n > l->slots) { // twice as many slots, and all in again in their order
        free(l->slot), l->slots = l->slots ? 2 * l->slots : 8, l->slot = (struct slot *)calloc(l->slots, sizeof *l->slot);
        for (struct name *i = l->first; i; i = i->next) name_in(l, i);
    } else name_in(l, n);
}
static inline void names_drop(struct names *l, struct name *n) {
    struct slot *s = &l->slot[n->hash & (l->slots - 1)];
    *(n->prev ? &n->prev->next : &l->first) = n->next, *(n->next ? &n->next->prev : &l->last) = n->prev;
    *(n->earlier ? &n->earlier->later : &s->first) = n->later, *(n->later ? &n->later->earlier : &s->last) = n->earlier;
    if (!--l->n) free(l->slot), l->slot = 0, l->slots = 0;
}
static inline struct name *name_same(struct name *n, uint32_t hash, const char *text) { // from here on in the slot
    while (n && (n->hash != hash || strcmp(n->text, text))) n = n->later;
    return n;
}
static inline struct name *names_find(const struct names *l, const char *text) { // the first with this name, or 0
    if (!l->n) return 0;
    uint32_t h = name_hash(text);
    return name_same(l->slot[h & (l->slots - 1)].first, h, text);
}
static inline struct name *names_again(struct name *n) { return name_same(n->later, n->hash, n->text); } // the next with the same name
