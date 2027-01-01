// See http.h. Uses libcurl loaded dynamically via dlopen (matching calls/post.c) so servers
// running with FROZEN_HTTP=0 have zero runtime dependency on libcurl.
#include <ctype.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "http.h"
#include "settings.h"
#include "walls/sha256.h"
#include "../calls/calls.h"
// Stable libcurl option/info constants.
enum {
    O_WRITEDATA = 10001,
    O_URL = 10002,
    O_POSTFIELDS = 10015,
    O_HTTPHEADER = 10023,
    O_HEADERDATA = 10029,
    O_CUSTOMREQUEST = 10036,
    O_NOBODY = 44,
    O_FOLLOWLOCATION = 52,
    O_POSTFIELDSIZE = 60,
    O_HTTPGET = 80,
    O_NOSIGNAL = 99,
    O_PRIVATE = 10103,
    O_TIMEOUT_MS = 155,
    O_CONNECTTIMEOUT_MS = 156,
    O_WRITEFUNCTION = 20011,
    O_HEADERFUNCTION = 20079,
    I_RESPONSE_CODE = 0x200002,
    I_PRIVATE = 0x100015,
    MSG_DONE = 1,
};
enum { MAX_REQ_HEADERS = 64, MAX_RESP_HEADERS = 128, HTTP_SPARE = 256 };
struct curl_msg {
    int msg;
    void *easy;
    union {
        void *any;
        int result;
    } data;
};
static struct {
    int (*global_init)(long);
    void *(*easy_init)(void);
    int (*easy_setopt)(void *, int, ...);
    int (*easy_getinfo)(void *, int, ...);
    void (*easy_cleanup)(void *);
    const char *(*easy_strerror)(int);
    void *(*multi_init)(void);
    int (*multi_add)(void *, void *);
    int (*multi_remove)(void *, void *);
    int (*multi_perform)(void *, int *);
    int (*multi_poll)(void *, void *, unsigned, int, int *);
    struct curl_msg *(*multi_read)(void *, int *);
    void *(*slist_append)(void *, const char *);
    void (*slist_free)(void *);
} curl;
static void *multi;
struct http_job {
    struct call *k;
    http_done_fn done;
    void *easy;
    void *slist;
    struct buf url;
    struct buf body;
    struct buf resp_body;
    struct buf resp_hdrs;
    u resp_hdr_count;
    int body_too_large;
    struct http_job *next;
};
static struct http_job *jobs;
static int eq_ci(const char *a, size_t an, const char *b, size_t bn) {
    if (an != bn)
        return 0;
    for (size_t i = 0; i < an; i++)
        if (tolower((unsigned char)a[i]) != tolower((unsigned char)b[i]))
            return 0;
    return 1;
}
static int is_allowed_method(rk_str m) {
    static const char *const ok[] = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"};
    for (size_t i = 0; i < sizeof ok / sizeof *ok; i++)
        if (m.len == strlen(ok[i]) && !memcmp(m.ptr, ok[i], m.len))
            return 1;
    return 0;
}
static int has_bad_ctrl(rk_str s, int allow_space) {
    for (size_t i = 0; i < s.len; i++) {
        unsigned char c = (unsigned char)s.ptr[i];
        if (c == '\r' || c == '\n' || c == 0 || (!allow_space && (c <= ' ' || c == 0x7f)))
            return 1;
    }
    return 0;
}
// Extracts the host from an http:// or https:// URL (without port or brackets).
// Returns 1 on success, 0 if malformed.
static int parse_url_host(rk_str url, const char **host_out, size_t *len_out) {
    size_t off = 0;
    if (url.len > 7 && !memcmp(url.ptr, "http://", 7))
        off = 7;
    else if (url.len > 8 && !memcmp(url.ptr, "https://", 8))
        off = 8;
    else
        return 0;
    if (has_bad_ctrl(url, 0))
        return 0;
    // Authority ends at '/', '?', '#', or end of string.
    size_t auth_end = off;
    while (auth_end < url.len && url.ptr[auth_end] != '/' && url.ptr[auth_end] != '?' && url.ptr[auth_end] != '#')
        auth_end++;
    // Skip any userinfo before the last '@' in authority.
    size_t host_start = off;
    for (size_t i = off; i < auth_end; i++)
        if (url.ptr[i] == '@')
            host_start = i + 1;
    if (host_start >= auth_end)
        return 0;
    if (url.ptr[host_start] == '[') { // IPv6 literal [::1]:port
        size_t close = host_start + 1;
        while (close < auth_end && url.ptr[close] != ']')
            close++;
        if (close >= auth_end || close == host_start + 1)
            return 0;
        if (close + 1 < auth_end && url.ptr[close + 1] != ':')
            return 0;
        *host_out = url.ptr + host_start + 1;
        *len_out = close - (host_start + 1);
        return 1;
    }
    size_t host_end = host_start;
    while (host_end < auth_end && url.ptr[host_end] != ':')
        host_end++;
    if (host_end == host_start)
        return 0;
    *host_out = url.ptr + host_start;
    *len_out = host_end - host_start;
    return 1;
}
static int host_allowed(const char *host, size_t len) {
    const char *allow = set.http_allow;
    if (!allow || !*allow)
        return 1;
    const char *p = allow;
    while (*p) {
        while (*p == ',' || *p == ' ' || *p == '\t')
            p++;
        if (!*p)
            break;
        const char *start = p;
        while (*p && *p != ',')
            p++;
        const char *end = p;
        while (end > start && (end[-1] == ' ' || end[-1] == '\t'))
            end--;
        size_t rn = (size_t)(end - start);
        if (rn == 1 && start[0] == '*')
            return 1;
        if (rn > 2 && start[0] == '*' && start[1] == '.') {
            const char *dom = start + 2;
            size_t dn = rn - 2;
            if (eq_ci(host, len, dom, dn))
                return 1;
            if (len > dn && host[len - dn - 1] == '.' && eq_ci(host + len - dn, dn, dom, dn))
                return 1;
        } else if (eq_ci(host, len, start, rn))
            return 1;
    }
    return 0;
}
static void make_key(struct call *k, char out[HTTP_KEY_LEN]) {
    uint8_t h[32];
    struct sha256 s;
    sha256_start(&s);
    sha256_add(&s, &k->a->owner, 32);
    sha256_add(&s, "http", 4);
    u counter = ++k->effects;
    if (k->kept) {
        u step = 0;
        const char *name = calls_step(k, &step);
        u nlen = name ? strlen(name) : 0;
        sha256_add(&s, &nlen, 8);
        if (nlen)
            sha256_add(&s, name, nlen);
        sha256_add(&s, &step, 8);
    } else if (k->id) {
        u zero = 0;
        sha256_add(&s, &zero, 8);
        sha256_add(&s, &k->id, 8);
    } else {
        if (!k->http_seed)
            arc4random_buf(&k->http_seed, 8);
        u one = 1;
        sha256_add(&s, &one, 8);
        sha256_add(&s, &k->http_seed, 8);
    }
    sha256_add(&s, &counter, 8);
    sha256_end(&s, h);
    memcpy(out, "http:", 5);
    for (int i = 0; i < 64; i++)
        out[5 + i] = "0123456789abcdef"[h[i / 2] >> (i % 2 ? 0 : 4) & 15];
}
const char *http_ready(void) {
    if (multi)
        return 0;
    static const char *const names[] = {"libcurl.so.4", "/usr/lib/libcurl.4.dylib", "libcurl-gnutls.so.4"};
    void *l = 0;
    for (int i = 0; i < 3 && !l; i++)
        l = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
    if (!l)
        return "libcurl is not installed";
#define GET(f, n)                                                                                                      \
    if (!(*(void **)&curl.f = dlsym(l, "curl_" n)))                                                                    \
    return "this libcurl is too old"
    GET(global_init, "global_init");
    GET(easy_init, "easy_init");
    GET(easy_setopt, "easy_setopt");
    GET(easy_getinfo, "easy_getinfo");
    GET(easy_cleanup, "easy_cleanup");
    GET(easy_strerror, "easy_strerror");
    GET(multi_init, "multi_init");
    GET(multi_add, "multi_add_handle");
    GET(multi_remove, "multi_remove_handle");
    GET(multi_perform, "multi_perform");
    GET(multi_read, "multi_info_read");
    GET(slist_append, "slist_append");
    GET(slist_free, "slist_free_all");
#undef GET
    *(void **)&curl.multi_poll = dlsym(l, "curl_multi_poll"); // optional (libcurl >= 7.66)
    return curl.global_init(3) || !(multi = curl.multi_init()) ? "libcurl does not start" : 0;
}
const char *http_make(struct call *k, rk_str req, const char **code_out) {
    struct rd r = {req.ptr, 0, req.len};
    rk_str method = rt_(&r);
    rk_str url = rt_(&r);
    rk_str body = rt_(&r);
    if (r.at + 8 > r.n) {
        *code_out = "bad_http";
        return "the HTTP request is cut off";
    }
    u nh = rn(&r);
    if (!is_allowed_method(method)) {
        *code_out = "bad_http";
        return "HTTP method must be GET, POST, PUT, PATCH, DELETE, or HEAD";
    }
    const char *host = 0;
    size_t host_len = 0;
    if (!parse_url_host(url, &host, &host_len)) {
        *code_out = "bad_http";
        return "HTTP URL must be a valid http:// or https:// address";
    }
    if (!host_allowed(host, host_len)) {
        *code_out = "http_denied";
        return "this host is not allowed by FROZEN_HTTP_ALLOW";
    }
    if (nh > MAX_REQ_HEADERS) {
        *code_out = "bad_http";
        return "too many HTTP headers (at most 64)";
    }
    rk_str hname[MAX_REQ_HEADERS], hval[MAX_REQ_HEADERS];
    u kept = 0;
    for (u i = 0; i < nh; i++) {
        rk_str name = rt_(&r), val = rt_(&r);
        if (!name.len || has_bad_ctrl(name, 0) || memchr(name.ptr, ':', name.len) || has_bad_ctrl(val, 1)) {
            *code_out = "bad_http";
            return "HTTP header contains an invalid character";
        }
        // Strip guest-supplied Idempotency-Key so the host's deterministic key is always authoritative.
        if (eq_ci(name.ptr, name.len, "Idempotency-Key", 15))
            continue;
        hname[kept] = name;
        hval[kept] = val;
        kept++;
    }
    u timeout_ms = r.at + 8 <= r.n ? rn(&r) : 0;
    if (r.at != r.n) {
        *code_out = "bad_http";
        return "the HTTP request is malformed";
    }
    if (!timeout_ms || timeout_ms > set.http_timeout_ms)
        timeout_ms = set.http_timeout_ms;
    char key[HTTP_KEY_LEN];
    make_key(k, key);
    struct buf out = {0};
    num(&out, HTTP_OP);
    txt(&out, key, HTTP_KEY_LEN);
    txt(&out, method.ptr, method.len);
    txt(&out, url.ptr, url.len);
    txt(&out, body.ptr, body.len);
    num(&out, kept);
    for (u i = 0; i < kept; i++) {
        txt(&out, hname[i].ptr, hname[i].len);
        txt(&out, hval[i].ptr, hval[i].len);
    }
    num(&out, timeout_ms);
    if (out.n > WALL_BOX + HTTP_SPARE) {
        free(out.p);
        *code_out = "too_large";
        return "the HTTP request is too large to save";
    }
    free(k->pend.p);
    k->pend = out;
    return 0;
}
static size_t on_body(char *p, size_t one, size_t n, void *me) {
    struct http_job *j = me;
    size_t bytes = one * n;
    if (j->resp_body.n + bytes > WALL_BOX) {
        j->body_too_large = 1;
        return 0;
    }
    raw(&j->resp_body, p, bytes);
    return bytes;
}
static size_t on_header(char *p, size_t one, size_t n, void *me) {
    struct http_job *j = me;
    size_t bytes = one * n;
    // Reset headers on a new HTTP status line (e.g. 100-continue).
    if (bytes >= 5 && !memcmp(p, "HTTP/", 5)) {
        j->resp_hdrs.n = 0;
        j->resp_hdr_count = 0;
        return bytes;
    }
    if (j->resp_hdr_count >= MAX_RESP_HEADERS || j->resp_hdrs.n > WALL_BOX)
        return bytes;
    size_t end = bytes;
    while (end && (p[end - 1] == '\r' || p[end - 1] == '\n'))
        end--;
    if (!end)
        return bytes;
    const char *colon = memchr(p, ':', end);
    if (!colon || colon == p)
        return bytes;
    size_t nlen = (size_t)(colon - p);
    const char *val = colon + 1;
    size_t vlen = end - nlen - 1;
    while (vlen && (*val == ' ' || *val == '\t'))
        val++, vlen--;
    while (vlen && (val[vlen - 1] == ' ' || val[vlen - 1] == '\t'))
        vlen--;
    if (j->resp_hdrs.n + 16 + nlen + vlen <= WALL_BOX) {
        txt(&j->resp_hdrs, p, nlen);
        txt(&j->resp_hdrs, val, vlen);
        j->resp_hdr_count++;
    }
    return bytes;
}
static void free_job(struct http_job *j) {
    if (j->easy) {
        curl.multi_remove(multi, j->easy);
        curl.easy_cleanup(j->easy);
    }
    if (j->slist)
        curl.slist_free(j->slist);
    free(j->url.p);
    free(j->body.p);
    free(j->resp_body.p);
    free(j->resp_hdrs.p);
    free(j);
}
void http_send(struct call *k, http_done_fn done) {
    if (!multi && http_ready()) {
        done(k, 0, 0, 0, 0, 0, 0, "outbound HTTP is not ready");
        return;
    }
    struct rd r = {k->pend.p, 0, k->pend.n};
    u op = rn(&r);
    rk_str key = rt_(&r);
    rk_str method = rt_(&r);
    rk_str url = rt_(&r);
    rk_str body = rt_(&r);
    u nh = rn(&r);
    if (op != HTTP_OP || key.len != HTTP_KEY_LEN || !method.len || !url.len) {
        done(k, 0, 0, 0, 0, 0, 0, "saved HTTP request is damaged");
        return;
    }
    struct http_job *j = calloc(1, sizeof *j);
    j->k = k;
    j->done = done;
    raw(&j->url, url.ptr, url.len);
    raw(&j->url, "", 1);
    if (body.len)
        raw(&j->body, body.ptr, body.len);
    struct buf line = {0};
    raw(&line, "Idempotency-Key: ", 17);
    raw(&line, key.ptr, key.len);
    raw(&line, "", 1);
    j->slist = curl.slist_append(j->slist, line.p);
    int has_expect = 0;
    for (u i = 0; i < nh; i++) {
        rk_str name = rt_(&r), val = rt_(&r);
        if (eq_ci(name.ptr, name.len, "Expect", 6))
            has_expect = 1;
        line.n = 0;
        raw(&line, name.ptr, name.len);
        raw(&line, ": ", 2);
        raw(&line, val.ptr, val.len);
        raw(&line, "", 1);
        j->slist = curl.slist_append(j->slist, line.p);
    }
    if (!has_expect)
        j->slist = curl.slist_append(j->slist, "Expect:");
    free(line.p);
    u timeout_ms = r.at + 8 <= r.n ? rn(&r) : set.http_timeout_ms;
    if (!timeout_ms || timeout_ms > set.http_timeout_ms)
        timeout_ms = set.http_timeout_ms;
    j->easy = curl.easy_init();
    curl.easy_setopt(j->easy, O_URL, j->url.p);
    curl.easy_setopt(j->easy, O_HTTPHEADER, j->slist);
    curl.easy_setopt(j->easy, O_FOLLOWLOCATION, 0l);
    curl.easy_setopt(j->easy, O_NOSIGNAL, 1l);
    curl.easy_setopt(j->easy, O_CONNECTTIMEOUT_MS, (long)(timeout_ms < 5000 ? timeout_ms : 5000));
    curl.easy_setopt(j->easy, O_TIMEOUT_MS, (long)timeout_ms);
    curl.easy_setopt(j->easy, O_WRITEFUNCTION, on_body);
    curl.easy_setopt(j->easy, O_WRITEDATA, j);
    curl.easy_setopt(j->easy, O_HEADERFUNCTION, on_header);
    curl.easy_setopt(j->easy, O_HEADERDATA, j);
    curl.easy_setopt(j->easy, O_PRIVATE, j);
    char mstr[16] = {0};
    if (method.len < sizeof mstr)
        memcpy(mstr, method.ptr, method.len);
    if (!strcmp(mstr, "GET") && !j->body.n)
        curl.easy_setopt(j->easy, O_HTTPGET, 1l);
    else if (!strcmp(mstr, "HEAD"))
        curl.easy_setopt(j->easy, O_NOBODY, 1l);
    else {
        curl.easy_setopt(j->easy, O_CUSTOMREQUEST, mstr);
        if (j->body.n || !strcmp(mstr, "POST") || !strcmp(mstr, "PUT") || !strcmp(mstr, "PATCH")) {
            curl.easy_setopt(j->easy, O_POSTFIELDSIZE, (long)j->body.n);
            curl.easy_setopt(j->easy, O_POSTFIELDS, j->body.n ? j->body.p : "");
        }
    }
    j->next = jobs;
    jobs = j;
    k->http = 1;
    curl.multi_add(multi, j->easy);
    int running = 0;
    curl.multi_perform(multi, &running);
}
void http_drop(struct call *k) {
    for (struct http_job **p = &jobs; *p;) {
        if ((*p)->k == k) {
            struct http_job *j = *p;
            *p = j->next;
            k->http = 0;
            free_job(j);
            return;
        }
        p = &(*p)->next;
    }
    k->http = 0;
}
void http_run(int idle) {
    if (!jobs)
        return;
    int running = 0, left = 0, completed = 0;
    curl.multi_perform(multi, &running);
    struct curl_msg *m;
    while ((m = curl.multi_read(multi, &left))) {
        if (m->msg != MSG_DONE)
            continue;
        struct http_job *j = 0;
        long status = 0;
        int res = m->data.result;
        curl.easy_getinfo(m->easy, I_PRIVATE, &j);
        curl.easy_getinfo(m->easy, I_RESPONSE_CODE, &status);
        for (struct http_job **p = &jobs; *p; p = &(*p)->next)
            if (*p == j) {
                *p = j->next;
                break;
            }
        struct call *k = j->k;
        http_done_fn done = j->done;
        k->http = 0;
        struct buf hdrs = {0};
        if (!res && !j->body_too_large) {
            num(&hdrs, j->resp_hdr_count);
            raw(&hdrs, j->resp_hdrs.p, j->resp_hdrs.n);
        }
        const char *err = j->body_too_large ? "too_large" : res ? curl.easy_strerror(res) : 0;
        int ok = !res && !j->body_too_large;
        struct buf body = j->resp_body;
        j->resp_body = (struct buf){0};
        free_job(j);
        completed++;
        done(k, ok, status, body.p, body.n, hdrs.p, hdrs.n, err);
        free(body.p);
        free(hdrs.p);
    }
#ifdef server_time
    // Under a simulated clock (tests/everypoint), rk_cq_wait advances virtual time without sleeping.
    // Poll sockets briefly only when the event loop is otherwise idle so real HTTP responses arrive
    // without blocking ready calls or exhausting virtual time.
    if (idle && jobs && !completed) {
        if (curl.multi_poll)
            curl.multi_poll(multi, 0, 0, 5, 0);
        else
            usleep(2000);
    }
#else
    (void)idle;
#endif
}
u http_wait(void) {
    return jobs ? 5 : ~0ull;
}
