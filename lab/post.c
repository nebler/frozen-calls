// A way from one actor to another over the engine's gateway, for calls/post.h: plain HTTP to the address and with the token that the server
// has itself. For the lab: one thread per request, no TLS, only 127.0.0.1. LAB_POST=off: there is none, as in the server without this file.
#include <arpa/inet.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include "../calls/post.h"
struct letter { char path[500], action[40]; uint8_t *args; size_t n; uint64_t after; void (*then)(void *, int, const uint8_t *, size_t); void *me; int ok, code; uint8_t in[8192]; uint8_t *out; size_t nout; struct letter *next; };
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static struct letter *back;
_Atomic int lab_posting;    // the shim looks for answers more often while there are requests
void lab_posted(const char *action, const char *path, int code, const char *said);
int post_there(void) { return !getenv("LAB_POST"); }
static void *carry(void *p) {
    struct letter *l = p;
    const char *at = strrchr(getenv("RIVET_ENDPOINT"), ':') + 1;
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(atoi(at)), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct timeval limit = {.tv_sec = 10};
    char h[1200];
    if (l->after) usleep(l->after * 1000);
    int s = socket(AF_INET, SOCK_STREAM, 0);
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
    int n = snprintf(h, sizeof h, "POST %s HTTP/1.1\r\nHost: x\r\nConnection: close\r\nx-rivet-token: %s\r\nAuthorization: Bearer %s\r\nx-rivet-encoding: cbor\r\n"
                     "Content-Type: application/cbor\r\nContent-Length: %zu\r\n\r\n%c%cargs", l->path, getenv("RIVET_TOKEN"), getenv("RIVET_TOKEN"), l->n + 6, 0xa1, 0x64);
    size_t have = 0;
    ssize_t r = -1;
    if (!connect(s, (void *)&to, sizeof to) && write(s, h, n) == n && write(s, l->args, l->n) == (ssize_t)l->n)
        while (have < sizeof l->in - 1 && (r = read(s, l->in + have, sizeof l->in - 1 - have)) > 0) have += r;
    close(s);
    l->in[have] = 0;
    if (have > 12) l->code = atoi((char *)l->in + 9);
    uint8_t *b = memmem(l->in, have, "\xa1\x66output", 8);
    if (l->code == 200 && b) l->ok = 1, l->out = b + 8, l->nout = l->in + have - l->out;
    pthread_mutex_lock(&m), l->next = back, back = l, pthread_mutex_unlock(&m);
    return 0;
}
void post(enum post_to to, rk_str whom, const char *action, const uint8_t *args, size_t n, uint64_t after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *me) {
    struct letter *l = calloc(1, sizeof *l);
    pthread_t t;
    snprintf(l->action, sizeof l->action, "%s", action);
    if (to == TO_WATCHER) snprintf(l->path, sizeof l->path, "/gateway/_frozen_watcher/action/%s?rvt-namespace=default&rvt-method=getOrCreate&rvt-key=%s&rvt-pool=%s", action, getenv("RIVET_POOL"), getenv("RIVET_POOL"));
    else snprintf(l->path, sizeof l->path, "/gateway/%.*s/action/%s", (int)whom.len, whom.ptr, action);
    l->args = malloc(n), memcpy(l->args, args, n), l->n = n, l->after = after_ms, l->then = then, l->me = me, lab_posting++;
    if (pthread_create(&t, 0, carry, l)) abort();
    pthread_detach(t);
}
void post_run(void) {
    pthread_mutex_lock(&m);
    struct letter *l = back;
    back = 0;
    pthread_mutex_unlock(&m);
    for (struct letter *n; l; l = n) {
        n = l->next, lab_posting--;
        const char *body = strstr((char *)l->in, "\r\n\r\n");
        lab_posted(l->action, l->path, l->code, l->ok ? "" : body ? body + 4 : "nothing");
        if (l->then) l->then(l->me, l->ok, l->out, l->nout);
        free(l->args), free(l);
    }
}
