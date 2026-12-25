// Asks an actor again and again over HTTP and times each answer: knock PORT TOKEN POOL ACTOR WIDTH COUNT kept|new BODY [PATH]
// ACTOR can be ACTOR:ACTION. WIDTH callers, each a thread with an actor of its own (key w0, w1, ...). `kept`: one connection for all its requests. `new`: one for each. PATH: a plain GET of it instead, for what the gateway's HTTP costs alone.
// Prints one line of JSON: microseconds (mean, middle, nine of ten, most), bad answers, seconds, and the CPU time this process itself used.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
static int port, width, count, kept, bad;
static char **v;
static const char *path;
static long *took;
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t go = PTHREAD_COND_INITIALIZER;
static int here;

static long us(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000L + t.tv_nsec / 1000; }
static int dial(void) {
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    int s = socket(AF_INET, SOCK_STREAM, 0), on = 1;
    struct timeval t = {60, 0};
    setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on), setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t);
    if (connect(s, (void *)&a, sizeof a)) return close(s), -1;
    return s;
}
static int ask(int s, const char *q, size_t n) {    // 1: a whole answer with status 200
    char b[70000];
    size_t have = 0;
    if (write(s, q, n) != (ssize_t)n) return 0;
    for (;;) {
        ssize_t r = read(s, b + have, sizeof b - 1 - have);
        if (r <= 0) return 0;
        b[have += r] = 0;
        char *end = strstr(b, "\r\n\r\n"), *l;
        if (!end) continue;
        size_t head = end + 4 - b;
        int ok = !strncmp(b + 9, "200", 3) && !strstr(b, "error at step");
        if ((l = strcasestr(b, "content-length:")) && l < end) { if (have >= head + strtoul(l + 15, 0, 10)) return ok; }
        else if (have >= 5 && !memcmp(b + have - 5, "0\r\n\r\n", 5)) return ok;    // in chunks
    }
}
static void *caller(void *p) {
    long i = (long)p;
    char q[2000], body[600];
    int nb = snprintf(body, sizeof body, "{\"args\":[\"%s\"]}", v[8]), n;
    const char *more = kept ? "" : "Connection: close\r\n";
    if (path) n = snprintf(q, sizeof q, "GET %s HTTP/1.1\r\nHost: x\r\n%s\r\n", path, more);
    else { char *act = strchr(v[4], ':'); n = snprintf(q, sizeof q, "POST /gateway/%.*s/action/%s?rvt-namespace=default&rvt-method=getOrCreate&rvt-key=w%ld&rvt-pool=%s HTTP/1.1\r\nHost: x\r\n%sx-rivet-token: %s\r\nAuthorization: Bearer %s\r\n"
                      "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n%s", act ? (int)(act - v[4]) : (int)strlen(v[4]), v[4], act ? act + 1 : "run", i, v[3], more, v[2], v[2], nb, body); }
    int s = kept ? dial() : -1;
    pthread_mutex_lock(&m);
    if (++here == width) pthread_cond_broadcast(&go);
    while (here < width) pthread_cond_wait(&go, &m);
    pthread_mutex_unlock(&m);
    for (int k = 0; k < count; k++) {
        long t = us();
        if (!kept) s = dial();
        int ok = s >= 0 && ask(s, q, n);
        took[i * count + k] = us() - t;
        if (!ok) __atomic_fetch_add(&bad, 1, __ATOMIC_RELAXED);
        if (!kept || !ok) { if (s >= 0) close(s); s = kept ? dial() : -1; }
    }
    if (s >= 0) close(s);
    return 0;
}
static int by(const void *a, const void *b) { long x = *(long *)a, y = *(long *)b; return (x > y) - (x < y); }
int main(int c, char **a) {
    if (c < 9) return fprintf(stderr, "see lab/knock.c\n"), 2;
    v = a, port = atoi(a[1]), width = atoi(a[5]), count = atoi(a[6]), kept = !strcmp(a[7], "kept"), path = c > 9 ? a[9] : 0;
    if (width < 1 || width > 256 || count < 1 || count > 1000000) return 2;
    long n = (long)width * count, sum = 0, t = us();
    took = calloc(n, sizeof *took);
    pthread_t th[256];
    for (long i = 0; i < width; i++) if (pthread_create(th + i, 0, caller, (void *)i)) return 1;
    for (int i = 0; i < width; i++) pthread_join(th[i], 0);
    t = us() - t;
    struct rusage r;
    getrusage(RUSAGE_SELF, &r);
    for (long i = 0; i < n; i++) sum += took[i];
    qsort(took, n, sizeof *took, by);
    printf("{\"asked\": %ld, \"bad\": %d, \"mean_us\": %ld, \"middle_us\": %ld, \"nine_of_ten_us\": %ld, \"most_us\": %ld, \"seconds\": %.3f, \"own_cpu_us_each\": %.1f}\n", n, bad, sum / n, took[n / 2], took[n * 9 / 10], took[n - 1],
           t / 1e6, (r.ru_utime.tv_sec + r.ru_stime.tv_sec) * 1e6 / n + (r.ru_utime.tv_usec + r.ru_stime.tv_usec) / (double)n);
}
