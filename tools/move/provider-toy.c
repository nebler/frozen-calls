// The smallest provider: a computation that keeps its own place, like a compiler's pausable function does. It tests the
// harness on any system without a wall and without Blood. BUILD, FAMILY, FEATURES and FORMAT make a different side.
#include <dirent.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef BUILD
#define BUILD 1
#endif
#ifndef FAMILY
#define FAMILY "arm64"
#endif
#ifndef FEATURES
#define FEATURES 1
#endif
#ifndef FORMAT
#define FORMAT 1
#endif
struct frame { uint64_t number, step, sum; };
static void go(struct frame *f, uint64_t until) {
    for (; f->step < until; f->step++) f->sum = f->sum * 6364136223846793005ull + f->number * BUILD + f->step;
}
int main(int c, char **v) {
    char path[4096];
    if (c == 3 && !strcmp(v[1], "info"))
        return printf("kind 3\npayload_format %d\nfamily %s\nfeatures %d\nprogram %064x\nstart %064x\nmaker toy\n", FORMAT, FAMILY, FEATURES, BUILD, 7), 0;
    if (c == 6 && !strcmp(v[1], "freeze")) {
        for (uint64_t i = atoll(v[3]), n = i + atoll(v[4]); i < n; i++) {
            struct frame f = {i, 0, 1};
            go(&f, 50 + i % 7);
            snprintf(path, sizeof path, "%s/%" PRIu64, v[5], i);
            FILE *o = fopen(path, "wb");
            if (!o || fwrite(&f, sizeof f, 1, o) != 1 || fclose(o)) return 1;
        }
        return 0;
    }
    if (c == 4 && !strcmp(v[1], "resume")) {
        DIR *d = opendir(v[3]);
        struct dirent *e;
        while (d && (e = readdir(d))) {
            if (e->d_name[0] == '.') continue;
            struct frame f, whole = {strtoull(e->d_name, 0, 10), 0, 1};
            snprintf(path, sizeof path, "%s/%s", v[3], e->d_name);
            FILE *o = fopen(path, "rb");
            int bad = !o || fread(&f, sizeof f, 1, o) != 1 || fgetc(o) != EOF;
            if (o) fclose(o);
            if (!bad) go(&f, 100);
            go(&whole, 100);
            printf("%s %s\n", e->d_name, bad ? "refused damaged" : f.number == whole.number && f.sum == whole.sum ? "ok" : "wrong answer");
        }
        return !d;
    }
    return 2;
}
