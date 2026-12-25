// A program around calls/post.c for tests/calls/post.py: sends what its arguments say and prints what comes back.
//   post LETTER...     LETTER: watcher | id=ID | NAME[/KEYPART...], then ?ACTION; "drop:" in front: nobody wants the answer after 100 ms
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "../../calls/cbor.h"
#include "../../calls/post.h"
#include "clock.h"
u wall_image;
u now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
static int left;
static void then(void *me, int ok, const uint8_t *p, size_t n) {
    printf("%s %s ", (char *)me, ok > 0 ? "ok" : ok ? "nobody" : "no");
    if (n > 100) printf("%zu bytes", n); else for (size_t i = 0; i < n; i++) printf("%02x", p[i]);
    printf("\n"), left--;
}
int main(int c, char **v) {
    const char *why = post_ready();
    if (why) { printf("off: %s\n", why); return 0; }
    for (int i = 1; i < c; i++) {
        char *t = strdup(v[i]), *action = strchr(t, '?');
        *action++ = 0;
        if (!strncmp(t, "drop:", 5)) t += 5;
        struct buf b = {0};
        enum post_to to = !strcmp(t, "watcher") ? TO_WATCHER : !strncmp(t, "id=", 3) ? TO_ACTOR : TO_NAMED;
        if (to == TO_ACTOR) raw(&b, t + 3, strlen(t + 3));
        if (to == TO_WATCHER) post_watcher(&b);
        if (to == TO_NAMED) {
            int n = 0, get = *t == '=' ? t++, 1 : 0;
            for (char *p = t; (p = strchr(p, '/')); p++) n++;
            char *p = t, *w = strsep(&p, "/");
            for (txt(&b, w, strlen(w)), num(&b, n); (w = strsep(&p, "/"));) txt(&b, w, strlen(w));
            txt(&b, 0, 0), num(&b, !get);
        }
        left++, post(to, (rk_str){b.p, b.n}, action, (const uint8_t *)"\x81\x01", 2, 0, then, v[i]);
    }
    for (u t = now(); left > 0 && now() - t < 20000000000ull;) {
        struct timespec s = {0, (long)(post_wait() > 50 ? 50 : post_wait()) * 1000000};
        nanosleep(&s, 0), post_run();
        for (int i = 1; i < c; i++) if (!strncmp(v[i], "drop:", 5) && now() - t > 100000000) post_drop(v[i]), v[i] = "gone", left--;
    }
    return left != 0;
}
