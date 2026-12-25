// See post.h. libcurl does the work. It is loaded only when a setting asks for requests, so no other server needs it.
//   RIVET_ENDPOINT, RIVET_NAMESPACE, RIVET_TOKEN, RIVET_POOL   as Rivet reads them; the endpoint may be https://namespace:token@host
// Nothing here ever prints an address, a token or an answer.
#include <ctype.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cbor.h"
#include "clock.h"
#include "post.h"
#include "watching.h"
#define WEAK __attribute__((weak)) // tests bring their own
// The part of libcurl's stable interface that is used.
enum { O_WRITEDATA = 10001, O_URL = 10002, O_POSTFIELDS = 10015, O_HTTPHEADER = 10023, O_WRITEFUNCTION = 20011, O_POSTFIELDSIZE = 60, O_NOSIGNAL = 99, O_TIMEOUT_MS = 155, O_CONNECTTIMEOUT_MS = 156,
       O_PRIVATE = 10103, I_RESPONSE_CODE = 0x200002, I_PRIVATE = 0x100015, MSG_DONE = 1 };
struct curl_msg { int msg; void *easy; union { void *any; int result; } data; };
static struct {
    int (*global_init)(long), (*easy_setopt)(void *, int, ...), (*easy_getinfo)(void *, int, ...), (*multi_add)(void *, void *), (*multi_remove)(void *, void *), (*multi_perform)(void *, int *);
    void *(*easy_init)(void), (*easy_cleanup)(void *), *(*multi_init)(void), *(*slist_append)(void *, const char *), (*slist_free)(void *);
    struct curl_msg *(*multi_read)(void *, int *);
    const char *(*easy_strerror)(int);
} curl;
enum { MOST_ANSWER = 1 << 20, LONG_MS = 60000, SHORT_MS = 15000 }; // LONG: a call can run for hours. Then the same request is simply sent again
static char *endpoint, *space, *token, *pool;
static void *multi, *head;
struct letter { void *easy; struct buf url, body, answer; u at; void (*then)(void *, int, const uint8_t *, size_t); void *me; int slow; struct letter *next; };
static struct letter *letters;
static const char *load(void) {
    static const char *names[] = {"libcurl.so.4", "/usr/lib/libcurl.4.dylib", "libcurl-gnutls.so.4"};
    void *l = 0;
    for (int i = 0; i < 3 && !l; i++) l = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
    if (!l) return "libcurl is not installed";
#define GET(f, n) if (!(*(void **)&curl.f = dlsym(l, "curl_" n))) return "this libcurl is too old"
    GET(global_init, "global_init"); GET(easy_init, "easy_init"); GET(easy_setopt, "easy_setopt"); GET(easy_getinfo, "easy_getinfo"); GET(easy_cleanup, "easy_cleanup"); GET(easy_strerror, "easy_strerror");
    GET(multi_init, "multi_init"); GET(multi_add, "multi_add_handle"); GET(multi_remove, "multi_remove_handle"); GET(multi_perform, "multi_perform"); GET(multi_read, "multi_info_read");
    GET(slist_append, "slist_append"); GET(slist_free, "slist_free_all");
    return curl.global_init(3) || !(multi = curl.multi_init()) ? "libcurl does not start" : 0;
}
static char *unescaped(const char *p, size_t n) { // of a part of the endpoint; 0 if an escape is broken
    char *out = calloc(1, n + 1);
    for (size_t i = 0, k = 0; i < n; i++) {
        unsigned x = p[i];
        if (p[i] == '%') { if (i + 2 >= n || !isxdigit((unsigned char)p[i + 1]) || !isxdigit((unsigned char)p[i + 2]) || sscanf(p + i + 1, "%2x", &x) != 1) { free(out); return 0; } i += 2; }
        out[k++] = x;
    }
    return out;
}
static const char *settings(void) { // errors never repeat what they found: there can be a token in it
    const char *e = getenv("RIVET_ENDPOINT"), *s = getenv("RIVET_NAMESPACE"), *t = getenv("RIVET_TOKEN"), *p = getenv("RIVET_POOL");
    if (!e || !*e) e = "http://127.0.0.1:6420";
    const char *start = !strncmp(e, "http://", 7) ? e + 7 : !strncmp(e, "https://", 8) ? e + 8 : 0;
    if (!start || strpbrk(e, "?# \r\n\t")) return "RIVET_ENDPOINT is no http or https address";
    const char *end = start + strcspn(start, "/"), *host = start;
    for (const char *i = start; i < end; i++) if (*i == '@') host = i + 1;
    if (host > start) {
        const char *colon = memchr(start, ':', host - 1 - start), *stop = colon ? colon : host - 1;
        if ((s && *s) || (colon && t && *t)) return "RIVET_ENDPOINT has a namespace or a token in it that is also given separately";
        space = unescaped(start, stop - start);
        if (colon) token = unescaped(colon + 1, host - 1 - colon - 1);
        if (!space || (colon && !token)) return "RIVET_ENDPOINT has a broken % in it";
    }
    if (!space || !*space) space = strdup(s && *s ? s : "default");
    int local = !strncmp(host, "127.", 4) || !strncmp(host, "localhost", 9) || !strncmp(host, "[::1]", 5);
    if (!token) token = strdup(t ? t : local ? "default" : "");
    if (strpbrk(token, "\r\n")) return "RIVET_TOKEN has a line break in it";
    pool = strdup(p && *p ? p : "default");
    struct buf b = {0};
    raw(&b, e, start - e), raw(&b, host, strlen(host));
    while (b.n && b.p[b.n - 1] == '/') b.n--;
    raw(&b, "", 1), endpoint = b.p;
    return end == host ? "RIVET_ENDPOINT names no host" : 0;
}
WEAK const char *post_ready(void) {
    const char *bad = settings();
    if (!bad) bad = load();
    if (bad) return bad;
    if (*token) {
        struct buf b = {0};
        raw(&b, "x-rivet-token: ", 15), raw(&b, token, strlen(token) + 1), head = curl.slist_append(head, b.p), free(b.p);
    }
    head = curl.slist_append(curl.slist_append(curl.slist_append(head, "x-rivet-encoding: cbor"), "content-type: application/cbor"), "expect:");
    return 0;
}
static void put(struct buf *b, const char *s) { raw(b, s, strlen(s)); }
static void escaped(struct buf *b, const char *p, size_t n) {
    char x[4];
    for (size_t i = 0; i < n; i++)
        if (isalnum((unsigned char)p[i]) || memchr("-_.~", p[i], 4)) raw(b, p + i, 1);
        else snprintf(x, 4, "%%%02X", (uint8_t)p[i]), raw(b, x, 3);
}
static void key_part(struct buf *b, rk_str s) { // an empty part is \0, a backslash and a comma get a backslash
    if (!s.len) put(b, "\\0");
    for (size_t i = 0; i < s.len; i++) { if (s.ptr[i] == '\\' || s.ptr[i] == ',') put(b, "\\"); raw(b, s.ptr + i, 1); }
}
static void address(struct buf *b, enum post_to to, rk_str whom, const char *action) {
    struct rd r = {whom.ptr, 0, whom.len};
    struct buf key = {0};
    rk_str name = to == TO_ACTOR ? (rk_str){0} : rt_(&r), id = whom;
    int create = 1;
    if (to != TO_ACTOR) {
        for (u i = 0, n = rn(&r); i < n; i++) { if (i) put(&key, ","); key_part(&key, rt_(&r)); }
        id = rt_(&r), create = rn(&r) != 0;
    }
    put(b, endpoint), put(b, "/gateway/"), escaped(b, id.len ? id.ptr : name.ptr, id.len ? id.len : name.len), put(b, "/action/"), escaped(b, action, strlen(action));
    put(b, "?rvt-namespace="), escaped(b, space, strlen(space));
    if (!id.len) {
        put(b, create ? "&rvt-method=getOrCreate&rvt-pool=" : "&rvt-method=get");
        if (create) escaped(b, pool, strlen(pool)), put(b, "&rvt-crash-policy=sleep");
        if (key.n) put(b, "&rvt-key="), escaped(b, key.p, key.n);
    }
    raw(b, "", 1), free(key.p);
}
WEAK void post_watcher(struct buf *b) { txt(b, WATCHER, strlen(WATCHER)), num(b, 1), txt(b, pool, strlen(pool)), txt(b, 0, 0), num(b, 1); }
static size_t arrives(char *p, size_t one, size_t n, void *me) {
    struct letter *l = me;
    if (l->answer.n + n > MOST_ANSWER) return 0; // that ends the request
    raw(&l->answer, p, n);
    return n;
}
WEAK void post(enum post_to to, rk_str whom, const char *action, const uint8_t *args, size_t n, uint64_t after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *me) {
    struct letter *l = calloc(1, sizeof *l), **e = &letters;
    address(&l->url, to, whom, action);
    raw(&l->body, "\xa1", 1), cbor_text(&l->body, "args", 4), raw(&l->body, args, n);
    l->then = then, l->me = me, l->at = now() + after_ms * 1000000, l->slow = to == TO_NAMED && then;
    while (*e) e = &(*e)->next;
    *e = l;
}
static void finish(struct letter **at, int ok) { // takes it out of the list before anybody hears of it
    struct letter *l = *at;
    rk_str out = {0};
    *at = l->next;
    if (l->easy) curl.multi_remove(multi, l->easy), curl.easy_cleanup(l->easy);
    const uint8_t *p = (const uint8_t *)l->answer.p;
    ok = ok != 1 ? ok : cbor_skip(p, l->answer.n, 0) == l->answer.n && cbor_field(p, l->answer.n, "output", &out);
    if (l->then) l->then(l->me, ok, (const uint8_t *)out.ptr, ok > 0 ? out.len : 0);
    free(l->url.p), free(l->body.p), free(l->answer.p), free(l);
}
WEAK void post_drop(void *me) {
    for (struct letter **e = &letters; *e;) if ((*e)->then && (*e)->me == me) (*e)->then = 0, finish(e, 0); else e = &(*e)->next;
}
static void begin(struct letter *l) {
    l->easy = curl.easy_init();
    curl.easy_setopt(l->easy, O_URL, l->url.p), curl.easy_setopt(l->easy, O_HTTPHEADER, head), curl.easy_setopt(l->easy, O_POSTFIELDSIZE, (long)l->body.n), curl.easy_setopt(l->easy, O_POSTFIELDS, l->body.p);
    curl.easy_setopt(l->easy, O_WRITEFUNCTION, arrives), curl.easy_setopt(l->easy, O_WRITEDATA, l), curl.easy_setopt(l->easy, O_PRIVATE, l), curl.easy_setopt(l->easy, O_NOSIGNAL, 1l);
    curl.easy_setopt(l->easy, O_CONNECTTIMEOUT_MS, 5000l), curl.easy_setopt(l->easy, O_TIMEOUT_MS, (long)(l->slow ? LONG_MS : SHORT_MS)); // redirects are not followed: the token goes to the endpoint only
    curl.multi_add(multi, l->easy);
}
WEAK void post_run(void) {
    int n, left;
    struct curl_msg *m;
    if (!letters) return;
    for (struct letter *l = letters; l; l = l->next) if (!l->easy && l->at <= now()) begin(l);
    curl.multi_perform(multi, &n);
    while ((m = curl.multi_read(multi, &left))) {
        if (m->msg != MSG_DONE) continue;
        struct letter *l = 0, **e = &letters;
        long status = 0;
        static int told;
        int bad = m->data.result;
        curl.easy_getinfo(m->easy, I_PRIVATE, &l), curl.easy_getinfo(m->easy, I_RESPONSE_CODE, &status);
        if (bad && !told++) fprintf(stderr, "one: a request to another actor failed and is sent again: %s\n", curl.easy_strerror(bad)); // its words for the kind of error, without the address
        while (*e != l) e = &(*e)->next;
        finish(e, bad ? 0 : status == 404 ? -1 : status == 200);
    }
}
WEAK uint64_t post_wait(void) {
    u first = ~0ull, t = now();
    for (struct letter *l = letters; l; l = l->next) {
        u w = l->easy ? 5 : l->at <= t ? 0 : (l->at - t) / 1000000 + 1;
        if (w < first) first = w;
    }
    return first ? first : 1;
}
