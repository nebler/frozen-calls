#include <string.h>
#include "answer.h"
#include "effect.h"
#include "walls/sha256.h"
void effect_number(const struct owner *o, u call, u counter, char out[EFFECT_TEXT]) {
    u none = 0; // the length of the caller's number: this call has only the server's
    uint8_t h[32];
    struct sha256 s;
    sha256_start(&s);
    sha256_add(&s, o, 32);
    sha256_add(&s, &none, 8);
    sha256_add(&s, &call, 8);
    sha256_add(&s, &counter, 8);
    sha256_end(&s, h);
    memcpy(out, "ask:", 4);
    for (int i = 0; i < 64; i++)
        out[4 + i] = "0123456789abcdef"[h[i / 2] >> (i % 2 ? 0 : 4) & 15];
}
int effect_make(struct call *k, rk_str name, rk_str args) {
    const uint8_t *p = (const uint8_t *)args.ptr;
    size_t more = args.len ? p[0] & 31 : 31, n = more; // the bytes of the count after the first one
    more = more < 24 ? 0 : more < 27 ? 1 << (more - 24) : args.len;
    if (!args.len || p[0] >> 5 != 4 || more >= args.len)
        return 0;
    if (more)
        n = 0;
    for (size_t i = 1; i <= more; i++)
        n = n << 8 | p[i];
    n++;
    uint8_t head[5] = {0x80 | n}, size = 1;
    if (n >= 24) { // always the long form: it is as good, and there is only one
        head[0] = 0x9a, size = 5;
        for (int i = 0; i < 4; i++)
            head[1 + i] = n >> (24 - 8 * i);
    }
    // One more argument, the last: {"frozen_ask": "ask:..."}
    char last[14 + EFFECT_TEXT] = "\xa1\x6a"
                                  "frozen_ask"
                                  "\x78\x44";
    effect_number(&k->a->owner, k->id, ++k->effects, last + 14);
    k->pend.n = 0;
    num(&k->pend, 25);
    txt(&k->pend, name.ptr, name.len);
    num(&k->pend, size + (args.len - 1 - more) + sizeof last);
    raw(&k->pend, head, size);
    raw(&k->pend, p + 1 + more, args.len - 1 - more);
    raw(&k->pend, last, sizeof last);
    return 1;
}
void effect_send(struct call *k) {
    struct rd r = {k->pend.p, 8, k->pend.n};
    rk_str name = rt_(&r), args = rt_(&r);
    rk_error *e = 0;
    ans.n = 0;
    num(&ans, 0);
    if (rk_actor_ctx_broadcast(rt, k->a->h, name, (rk_bytes){(const uint8_t *)args.ptr, args.len}, &e))
        deny_with(e);
}
