#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cbor.h"
#include "other.h"
#include "seal.h"
#include "walls/sha256.h"
#define FORMAT (0x4e5a5246ull | 1000ull << 32) // the letters of runner/row.c, and a format that it calls "format": somebody else's
#define T(b) ((rk_str){(b).p, (b).n})
static const uint8_t *B(rk_str s) { return (const uint8_t *)s.ptr; }
const char *request_read(rk_str b, struct request *q) {
    struct rd r = {b.ptr, 0, b.len};
    *q = (struct request){.deadline_ms = -1};
    rk_str name = rt_(&r);
    u parts = rn(&r);
    if (parts > 128) return "a key can have at most 128 parts";
    for (u i = 0; i < parts; i++) rt_(&r);
    rk_str id = rt_(&r);
    rn(&r);
    q->whom = (rk_str){b.ptr, r.at}, q->action = rt_(&r), q->args = rt_(&r);
    if (!name.len || !q->action.len || name.len > 200 || id.len > 200 || q->action.len > 200) return "the request names no actor or no action";
    if (*q->action.ptr == '_') return "an action whose name begins with _ is for the server only";
    if (!q->args.len || cbor_skip(B(q->args), q->args.len, 0) != q->args.len) return "the input is no value";
    if (r.at + 8 > b.len) return "the request is cut off"; // or the missing count would be read as 0
    for (u n = rn(&r); n--;) {
        rk_str head = rt_(&r), value = rt_(&r);
        if (!cbor_is(head, "frozen-deadline-ms")) return "only the header frozen-deadline-ms can be given";
        q->deadline_ms = 0;
        for (size_t i = 0; i < value.len; i++) {
            if (value.ptr[i] < '0' || value.ptr[i] > '9' || value.len > 12) return "frozen-deadline-ms has to be a number";
            q->deadline_ms = q->deadline_ms * 10 + value.ptr[i] - '0';
        }
        if (!q->deadline_ms) return "frozen-deadline-ms has to be a number above 0";
    }
    return r.at != b.len ? "the request is cut off" : 0;
}
void asked_write(struct buf *out, rk_str child, rk_str request, const struct buf *place) {
    out->n = 0, num(out, FORMAT), txt(out, child.ptr, child.len), txt(out, request.ptr, request.len), raw(out, place->p, place->n);
}
bool asked_is(const struct buf *row) {
    struct rd r = {row->p, 0, row->n};
    return row->n >= 8 && rn(&r) == FORMAT;
}
bool asked_read(const struct buf *row, struct asked *x) {
    struct rd r = {row->p, 8, row->n};
    struct request q;
    if (!asked_is(row)) return false;
    x->child = rt_(&r), x->request = rt_(&r);
    if (x->child.len != CHILD || r.at >= row->n) return false;
    x->place = (struct buf){row->p + r.at, row->n - r.at};
    return !request_read(x->request, &q);
}
static void hexed(const uint8_t *p, char *out) { for (int i = 0; i < 32; i++) sprintf(out + 2 * i, "%02x", p[i]); }
void child_number(const struct owner *o, const char *call, int64_t step, char out[CHILD + 1]) {
    struct buf b = {0};
    uint8_t h[32];
    raw(&b, o, sizeof *o), txt(&b, call, strlen(call)), num(&b, step);
    sha256(b.p, b.n, h), free(b.p);
    memcpy(out, ASKED, 4), hexed(h, out + 4);
}
void request_input(const struct request *q, char out[65]) {
    struct buf b = {0};
    uint8_t h[32];
    txt(&b, q->action.ptr, q->action.len), raw(&b, q->args.ptr, q->args.len);
    sha256(b.p, b.n, h), hexed(h, out), free(b.p);
}
static void cbor_word(struct buf *b, const char *s) { cbor_text(b, s, strlen(s)); }
static void sealed(struct buf *b, const char *what, const struct owner *o, rk_str text) {
    struct buf s = {0};
    seal_words(&s, what, o, text, 0), cbor_text(b, s.p, s.n), free(s.p);
}
void request_args(struct buf *b, const struct request *q, rk_str child, const struct owner *o) {
    char both[CHILD + 1 + 65];
    memcpy(both, child.ptr, CHILD), both[CHILD] = ' ', request_input(q, both + CHILD + 1);
    raw(b, "\x82", 1), raw(b, q->args.ptr, q->args.len), raw(b, "\xa3", 1);
    cbor_word(b, "frozen_call"), cbor_text(b, child.ptr, child.len), cbor_word(b, "frozen_reply"), cbor_word(b, "value");
    cbor_word(b, "frozen_seal"), sealed(b, "ask", o, S(both));
}
void thanks_args(struct buf *b, rk_str child, const struct owner *o) {
    raw(b, "\x82", 1), cbor_text(b, child.ptr, child.len), sealed(b, "thanks", o, child);
}
void failure(struct buf *b, const char *g, const char *c, const char *m) { b->n = 0, num(b, 1), txt(b, g, strlen(g)), txt(b, c, strlen(c)), txt(b, m, strlen(m)); }
int reply_read(const uint8_t *p, size_t n, struct buf *out) {
    static const char *final[] = {"failed", "damaged", "conflict", "gone", "refused", "too_large", "cancelled"};
    rk_str word, value, part[3];
    out->n = 0;
    if (!n || cbor_skip(p, n, 0) != n) return 0; // a broken reply says nothing
    if (!cbor_field(p, n, "frozen_call", &value) || !cbor_text_at(B(value), value.len, &word)) {
        failure(out, "call", "not_kept", "the other actor's server keeps no calls: the request ran, and may have run more than once");
        return 2;
    }
    if (cbor_is(word, "answered")) {
        if (!cbor_field(p, n, "value", &value)) return 0;
        if (value.len + 16 > WALL_BOX) { failure(out, "wall", "too_large", "the other actor's answer has more than 65456 bytes"); return 2; }
        num(out, 0), txt(out, value.ptr, value.len);
        return 1;
    }
    for (int i = 0; i < 7; i++) if (cbor_is(word, final[i])) {
        num(out, 1);
        for (int j = 0; j < 3; j++) {
            if (!cbor_field(p, n, (const char *[]){"group", "code", "message"}[j], &value) || !cbor_text_at(B(value), value.len, part + j)) return 0;
            txt(out, part[j].ptr, part[j].len);
        }
        if (out->n > WALL_BOX) failure(out, "wall", "too_large", "the other actor's error has more than 65472 bytes");
        return 2;
    }
    return 0;
}
void to_text(struct buf *out, rk_str b) {
    out->n = 0, room(out, 2 * b.len + 1);
    for (size_t i = 0; i < b.len; i++) sprintf(out->p + 2 * i, "%02x", (uint8_t)b.ptr[i]);
    out->n = 2 * b.len, out->p[out->n] = 0;
}
bool from_text(struct buf *out, const char *s) {
    unsigned x;
    out->n = 0;
    for (; s[0] && s[1] && sscanf(s, "%2x", &x) == 1; s += 2) raw(out, &(uint8_t){x}, 1);
    return !*s;
}
