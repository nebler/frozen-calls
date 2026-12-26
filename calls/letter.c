#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cbor.h"
#include "letter.h"
#include "seal.h"
#include "walls/sha256.h"
enum { HEAD = 33, ENVELOPE = HEAD + SEAL_BYTES };
static struct seal_keys keys;
void letter_keys(void) {
    const char *why = seal_read_keys(getenv("FROZEN_KEY"), &keys);
    if (why) fprintf(stderr, "FROZEN_KEY: %s\n", why), exit(1);
    unsetenv("FROZEN_KEY"); // nobody who is started later needs it
}
bool letter_ready(void) { return keys.n > 0; }
static void half(const void *p, size_t n, uint8_t out[16]) { uint8_t h[32]; sha256(p, n, h), memcpy(out, h, 16); }

// ---- who is meant: the hash of an ID as in owner.h, or of a name and the parts of a key, written as in post.h
void letter_to(enum post_to to, rk_str whom, uint8_t out[16]) {
    struct rd r = {whom.ptr, 0, whom.len};
    if (to == TO_ACTOR) { half(whom.ptr, whom.len, out); return; }
    rt_(&r);
    for (u n = rn(&r); n-- && r.at < r.n;) rt_(&r);
    size_t named = r.at;
    rk_str id = rt_(&r);
    id.len ? half(id.ptr, id.len, out) : half(whom.ptr, named, out);
}
void letter_own(rk_str name, rk_str key_json, uint8_t out[16]) {
    struct buf parts = {0}, all = {0};
    u n = key_parts(key_json, &parts);
    txt(&all, name.ptr, name.len), num(&all, n), raw(&all, parts.p, parts.n), half(all.p, all.n, out);
    free(parts.p), free(all.p);
}

// ---- the message
static void bytes(struct buf *b, const void *p, size_t n) { // a byte string: the same head as a text, with another kind
    size_t at = b->n;
    cbor_text(b, p, n), b->p[at] = (uint8_t)b->p[at] - 0x20;
}
static bool bytes_at(const uint8_t *p, size_t n, rk_str *out) {
    size_t all = n ? cbor_skip(p, n, 0) : 0, head = 1;
    if (!all || p[0] >> 5 != 2 || (p[0] & 31) == 31) return false;
    if ((p[0] & 31) >= 24) head += 1u << ((p[0] & 31) - 24);
    *out = (rk_str){(const char *)p + head, all - head};
    return true;
}
void letter_write(struct buf *args, struct letter *l, const struct owner *me, const char *action, const struct buf *body) {
    uint8_t e[ENVELOPE] = {1};
    u n = strlen(action);
    memcpy(l->from, me->actor, 16), arc4random_buf(l->random, 16);
    memcpy(e + 1, l->from, 16), memcpy(e + 17, l->random, 16);
    seal_make(&keys, SEAL_MESSAGE, me->space, (struct piece[]){{e, HEAD}, {l->to, 16}, {&n, 8}, {action, n}, {body->p, body->n}}, 5, e + HEAD);
    raw(args, "\x82", 1), bytes(args, body->p, body->n), bytes(args, e, ENVELOPE);
}
void letter_send(const struct owner *me, enum post_to to, rk_str whom, const char *action, struct buf *body, u after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *who, struct letter *l) {
    struct letter none;
    struct buf args = {0};
    if (!l) l = &none;
    letter_to(to, whom, l->to), letter_write(&args, l, me, action, body);
    post(to, whom, action, (const uint8_t *)args.p, args.n, after_ms, then, who);
    free(args.p), free(body->p), *body = (struct buf){0};
}
int letter_read(rk_str args, rk_str action, const struct owner *me, const uint8_t named[16], struct letter *l, rk_str *body) {
    const uint8_t *p = (const uint8_t *)args.ptr;
    rk_str e;
    size_t k = args.len > 1 && p[0] == 0x82 ? cbor_skip(p + 1, args.len - 1, 0) : 0;
    if (!k || !bytes_at(p + 1, k, body) || !bytes_at(p + 1 + k, args.len - 1 - k, &e) || e.len != ENVELOPE || e.ptr[0] != 1) return NO_LETTER;
    u n = action.len;
    memcpy(l->from, e.ptr + 1, 16), memcpy(l->random, e.ptr + 17, 16);
    for (int i = 0; i < 2; i++) {
        memcpy(l->to, i ? named : (const uint8_t *)me->actor, 16);
        if (seal_check(&keys, SEAL_MESSAGE, me->space, (struct piece[]){{e.ptr, HEAD}, {l->to, 16}, {&n, 8}, {action.ptr, n}, {body->ptr, body->len}}, 5, (const uint8_t *)e.ptr + HEAD) == SEAL_GOOD) return GOOD_LETTER;
    }
    return BAD_LETTER;
}
void letter_answer(struct buf *reply, const struct letter *l, const struct owner *me, const struct buf *body) {
    struct buf b = {0};
    uint8_t s[SEAL_BYTES];
    seal_make(&keys, SEAL_REPLY, me->space, (struct piece[]){{l->random, 16}, {l->from, 16}, {l->to, 16}, {body->p, body->n}}, 4, s);
    raw(&b, s, SEAL_BYTES), raw(&b, body->p, body->n), bytes(reply, b.p, b.n), free(b.p);
}
bool letter_answered(rk_str reply, const struct letter *l, const struct owner *me, rk_str *body) {
    rk_str b;
    if (!bytes_at((const uint8_t *)reply.ptr, reply.len, &b) || b.len < SEAL_BYTES || cbor_skip((const uint8_t *)reply.ptr, reply.len, 0) != reply.len) return false;
    *body = (rk_str){b.ptr + SEAL_BYTES, b.len - SEAL_BYTES};
    return seal_check(&keys, SEAL_REPLY, me->space, (struct piece[]){{l->random, 16}, {l->from, 16}, {l->to, 16}, {body->ptr, body->len}}, 4, (const uint8_t *)b.ptr) == SEAL_GOOD;
}
