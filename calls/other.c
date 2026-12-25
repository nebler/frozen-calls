#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cbor.h"
#include "other.h"
#include "walls/sha256.h"
#define FORMAT (0x4e5a5246ull | 1000ull << 32) // the letters of runner/row.c, and a format that it calls "format": somebody else's
#define EVENT (0x4e5a5246ull | 1001ull << 32)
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
// {"frozen_ask": "..."}, the last argument of an event
enum { MARK = 14 };
static const char mark[MARK + 1] = "\xa1\x6a" "frozen_ask" "\x78\x44";
bool event_make(struct buf *out, rk_str name, rk_str args, const char *number) {
    const uint8_t *p = B(args);
    if (!name.len || !args.len || p[0] >> 5 != 4 || cbor_skip(p, args.len, 0) != args.len || (p[0] & 31) > 26) return false;
    size_t more = (p[0] & 31) < 24 ? 0 : 1u << ((p[0] & 31) - 24), n = more ? 0 : p[0] & 31, size = 1;
    for (size_t i = 1; i <= more; i++) n = n << 8 | p[i];
    uint8_t head[5] = {0x80 | ++n};
    if (n > 23) for (head[0] = 0x9a; size < 5; size++) head[size] = n >> 8 * (4 - size); // always the long form: there is only one
    out->n = 0, txt(out, name.ptr, name.len), num(out, size + args.len - 1 - more + MARK + CHILD);
    raw(out, head, size), raw(out, p + 1 + more, args.len - 1 - more), raw(out, mark, MARK), raw(out, number, CHILD);
    return true;
}
void event_write(struct buf *out, const char *number, const struct buf *request, const struct buf *place) {
    out->n = 0, num(out, EVENT), txt(out, number, CHILD), raw(out, request->p, request->n), raw(out, place->p, place->n);
}
bool event_is(const struct buf *row) {
    struct rd r = {row->p, 0, row->n};
    return row->n >= 8 && rn(&r) == EVENT;
}
bool event_read(const struct buf *row, struct event_ *x) {
    struct rd r = {row->p, 8, row->n};
    if (!event_is(row)) return false;
    x->number = rt_(&r), x->name = rt_(&r), x->args = rt_(&r);
    if (x->number.len != CHILD || !x->name.len || x->args.len < MARK + CHILD + 1 || r.at >= row->n) return false;
    x->place = (struct buf){row->p + r.at, row->n - r.at};
    const char *end = x->args.ptr + x->args.len - CHILD;
    return !memcmp(end, x->number.ptr, CHILD) && !memcmp(end - MARK, mark, MARK) && cbor_skip(B(x->args), x->args.len, 0) == x->args.len;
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
void request_body(struct buf *b, const struct request *q, rk_str child, rk_str id, rk_str call) {
    raw(b, "\x82", 1), raw(b, q->args.ptr, q->args.len), raw(b, "\xa4", 1);
    cbor_word(b, "frozen_call"), cbor_text(b, child.ptr, child.len), cbor_word(b, "frozen_reply"), cbor_word(b, "value");
    cbor_word(b, "frozen_from"), cbor_text(b, id.ptr, id.len), cbor_word(b, "frozen_for"), cbor_text(b, call.ptr, call.len);
}
void failure(struct buf *b, const char *g, const char *c, const char *m) { b->n = 0, num(b, 1), txt(b, g, strlen(g)), txt(b, c, strlen(c)), txt(b, m, strlen(m)); }
int reply_read(const uint8_t *p, size_t n, struct buf *out) {
    static const char *final[] = {"failed", "damaged", "conflict", "gone", "refused", "too_large", "cancelled"};
    rk_str word, value, part[3];
    out->n = 0;
    if (!n || cbor_skip(p, n, 0) != n) return 0; // a broken reply says nothing
    if (!cbor_field(p, n, "frozen_call", &value) || !cbor_text_at(B(value), value.len, &word)) return 0;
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
