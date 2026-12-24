#include <string.h>
#include "owner.h"
#include "walls/sha256.h"
static void hash(rk_str s, char out[16]) {
    uint8_t h[32];
    sha256(s.ptr, s.len, h);
    memcpy(out, h, 16);
}
// The namespace in {"endpoint":...,"namespace":"..."}, as it is written there. The text can hold a token: never print
// it. Quotes inside a value are written \", so the key cannot be found inside one.
static rk_str space_of(rk_str j) {
    static const char key[] = "\"namespace\":\"";
    enum { K = sizeof key - 1 };
    for (size_t i = 0; i + K < j.len; i++)
        if (!memcmp(j.ptr + i, key, K))
            for (size_t from = i + K, to = from; to < j.len; to += j.ptr[to] == '\\' ? 2 : 1)
                if (j.ptr[to] == '"')
                    return (rk_str){j.ptr + from, to - from};
    return (rk_str){0, 0};
}
int owner_ask(rk_runtime *rt, u ctx, struct owner *o) {
    rk_buffer *id = 0, *config = 0;
    int bad = -1;
    if (!rk_actor_ctx_actor_id(rt, ctx, &id, 0) && !rk_actor_ctx_client_config_json(rt, ctx, &config, 0)) {
        rk_bytes a = rk_buffer_bytes(id), c = rk_buffer_bytes(config);
        rk_str space = space_of((rk_str){(const char *)c.ptr, c.len});
        if (a.len && space.len) {
            hash((rk_str){(const char *)a.ptr, a.len}, o->actor);
            hash(space, o->space);
            bad = 0;
        }
    }
    if (id)
        rk_buffer_free(id);
    if (config)
        rk_buffer_free(config);
    return bad;
}
