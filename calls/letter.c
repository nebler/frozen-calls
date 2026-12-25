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
static void utf8(struct buf *b, unsigned c) {
    uint8_t x[4];
    int n = c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
    for (int i = n - 1; i > 0; i--, c >>= 6) x[i] = 0x80 | (c & 63);
    x[0] = n == 1 ? c : (0xf00 >> n & 0xff) | c, raw(b, x, n);
}
static unsigned four(const char *p) { unsigned x = 0; char s[5] = {p[0], p[1], p[2], p[3]}; sscanf(s, "%4x", &x); return x; }
void letter_own(rk_str name, rk_str j, uint8_t out[16]) { // the key is a JSON array of texts and numbers
    struct buf parts = {0}, one = {0}, all = {0};
    u n = 0;
    for (size_t i = 1; i < j.len && j.ptr[i] != ']';) {
        char c = j.ptr[i];
        if (c == ',' || c == ' ') { i++; continue; }
        one.n = 0, n++;
        if (c != '"') { for (; i < j.len && !strchr(",] ", j.ptr[i]); i++) raw(&one, j.ptr + i, 1); }
        else {
            for (i++; i < j.len && j.ptr[i] != '"'; i++) {
                if (j.ptr[i] != '\\' || i + 1 >= j.len) { raw(&one, j.ptr + i, 1); continue; }
                const char *e = strchr("b\bf\fn\nr\rt\t", j.ptr[++i]);
                if (j.ptr[i] == 'u' && i + 4 < j.len) {
                    unsigned x = four(j.ptr + i + 1);
                    i += 4;
                    if (x >> 10 == 0x36 && i + 6 < j.len && j.ptr[i + 1] == '\\') x = 0x10000 + ((x & 1023) << 10) + (four(j.ptr + i + 3) & 1023), i += 6;
                    utf8(&one, x);
                } else raw(&one, e ? e + 1 : j.ptr + i, 1);
            }
            i++;
        }
        txt(&parts, one.p, one.n);
    }
    txt(&all, name.ptr, name.len), num(&all, n), raw(&all, parts.p, parts.n), half(all.p, all.n, out);
    free(parts.p), free(one.p), free(all.p);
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
