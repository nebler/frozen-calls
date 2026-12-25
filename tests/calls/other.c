// calls/other.c and calls/letter.c by themselves: reads "request HEX", "reply HEX", "row HEX", "key HEX" (an actor's key in JSON; its
// name is shop), "event HEX" (the arguments of the event ev), "sent HEX" (a row with an event), "count HEX" (the number of a call: 8 bytes of a counter, then the call's own number; the owner is 00 to 1f), "letter HEX" (the arguments of the action buy, for shop with the key ["a"]) or "answer HEX" (to a letter of zeros) from every line and says what it finds. The bytes lie in a
// block of exactly their size, so that the sanitizer sees whoever reads past them. Built by tests/calls/other.py.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../../calls/other.h"
#include "../../calls/letter.h"
void post(enum post_to to, rk_str whom, const char *action, const uint8_t *args, size_t n, uint64_t after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *me) {}
void arc4random_buf(void *p, size_t n) { memset(p, 7, n); }
int main(void) {
    static char line[1 << 19], kind[20];
    struct owner me = {"space space spac", "actor actor acto"};
    letter_keys();
    while (fgets(line, sizeof line, stdin)) {
        int at = 0;
        sscanf(line, "%19s %n", kind, &at);
        size_t n = strcspn(line + at, "\n") / 2;
        uint8_t *p = malloc(n);
        for (size_t i = 0; i < n; i++) sscanf(line + at + 2 * i, "%2hhx", p + i);
        struct buf out = {0}, row = {(char *)p, n};
        struct request q;
        struct asked x;
        if (!strcmp(kind, "request")) {
            const char *bad = request_read((rk_str){(char *)p, n}, &q);
            if (bad) printf("no: %s\n", bad);
            else printf("%.*s %zu %lld\n", (int)q.action.len, q.action.ptr, q.args.len, (long long)q.deadline_ms);
        } else if (!strcmp(kind, "reply")) {
            int how = reply_read(p, n, &out);
            printf("%d ", how);
            for (size_t i = 0; how && i < out.n && i < 80; i++) printf("%02x", (uint8_t)out.p[i]);
            printf("\n");
        } else if (!strcmp(kind, "key")) {
            uint8_t h[16];
            letter_own(S("shop"), (rk_str){(char *)p, n}, h);
            for (int i = 0; i < 16; i++) printf("%02x", h[i]);
            printf("\n");
        } else if (!strcmp(kind, "letter") || !strcmp(kind, "answer")) {
            struct letter l = {0};
            uint8_t named[16];
            rk_str body = {0};
            letter_own(S("shop"), S("[\"a\"]"), named);
            int how = *kind == 'l' ? letter_read((rk_str){(char *)p, n}, S("buy"), &me, named, &l, &body) : letter_answered((rk_str){(char *)p, n}, &l, &me, &body);
            printf("%s %.*s\n", *kind == 'a' ? how ? "good" : "none" : how == GOOD_LETTER ? "good" : how == BAD_LETTER ? "bad" : "none", how == GOOD_LETTER ? (int)body.len : 0, body.ptr);
        } else if (!strcmp(kind, "event")) {
            char number[CHILD + 1];
            memset(number, '5', CHILD);
            bool good = event_make(&out, S("ev"), (rk_str){(char *)p, n}, number);
            if (good) for (size_t i = 0; i < out.n; i++) printf("%02x", (uint8_t)out.p[i]);
            printf(good ? "\n" : "no\n");
        } else if (!strcmp(kind, "count")) {
            struct owner o;
            char number[CHILD + 1], call[99] = {0};
            int64_t step = 0;
            for (int i = 0; i < 32; i++) ((uint8_t *)&o)[i] = i;
            memcpy(&step, p, 8), memcpy(call, p + 8, n - 8), child_number(&o, call, step, number);
            printf("%s\n", number);
        } else if (!strcmp(kind, "sent")) {
            struct event_ v;
            bool good = event_read(&row, &v);
            printf(good ? "good %.*s %zu %zu\n" : "bad\n", (int)v.name.len, v.name.ptr, v.args.len, v.place.n);
        } else printf("%s\n", asked_read(&row, &x) ? "good" : "bad");
        free(out.p), free(p);
    }
}
