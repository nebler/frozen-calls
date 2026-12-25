#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "images.h"
#include "settings.h"
#include "walls/sha256.h"
// One file for each image, <number>.image: letters 8 | base, data, end 24 | length 8 | the ELF file | SHA-256 of all
// before 32. A file is written beside its place and moved there, so it is whole or absent. It never changes.
#define LETTERS 0x31474d495a4e5246ull // "FRNZIMG1"
enum { HEAD = 40, SUM = 32, MOST = 64 << 20, REMEMBER = 16 };
static u bad[REMEMBER];
static int nbad;
static void name(char out[1100], u id, const char *more) {
    snprintf(out, 1100, "%s/%016llx.image%s", set.images, (unsigned long long)id, more);
}
static char *whole(const char *path, size_t *n) {
    struct stat s;
    char *b = 0;
    int f = open(path, O_RDONLY | O_CLOEXEC);
    if (f < 0)
        return 0;
    if (!fstat(f, &s) && S_ISREG(s.st_mode) && s.st_size <= MOST && (b = malloc(s.st_size + 1))) {
        *n = 0;
        for (ssize_t k; *n < (size_t)s.st_size && (k = read(f, b + *n, s.st_size - *n)) > 0;)
            *n += k;
        if (*n != (size_t)s.st_size)
            free(b), b = 0;
    }
    close(f);
    return b;
}
// Why these bytes are not a stored image, or 0.
static const char *judge(const char *b, size_t n) {
    u head[5];
    uint8_t sum[SUM];
    if (n < HEAD + SUM)
        return "too short";
    memcpy(head, b, HEAD);
    if (head[0] != LETTERS)
        return "not an image";
    if (head[4] != n - HEAD - SUM)
        return "wrong length";
    sha256(b, n - SUM, sum);
    return memcmp(sum, b + n - SUM, SUM) ? "wrong sum" : 0;
}
int images_keep_own(const char *elf) {
    if (!set.images)
        return 0;
    char path[1100], beside[1100], mark[30];
    size_t n = 0, m = 0;
    mkdir(set.images, 0777);
    name(path, wall_image, "");
    char *there = whole(path, &n);
    int good = there && !judge(there, n);
    free(there);
    if (good)
        return 0;
    char *b = 0, *e = whole(elf, &m);
    int f = -1, done = 0;
    snprintf(mark, sizeof mark, ".%d", (int)getpid());
    name(beside, wall_image, mark);
    if (e && (b = malloc(HEAD + m + SUM))) {
        u head[5] = {LETTERS, 0, 0, 0, m};
        wall_image_place(0, head + 1);
        memcpy(b, head, HEAD);
        memcpy(b + HEAD, e, m);
        sha256(b, HEAD + m, (uint8_t *)b + HEAD + m);
        n = HEAD + m + SUM;
        errno = 0;
        done = (f = open(beside, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666)) >= 0 &&
               write(f, b, n) == (ssize_t)n && !fsync(f) && !rename(beside, path);
        int folder = open(set.images, O_RDONLY | O_CLOEXEC); // the name has to survive a power loss too
        if (folder >= 0)
            fsync(folder), close(folder);
    }
    if (!done)
        fprintf(stderr, "one: cannot keep this server's image in %s: %s\n", path, strerror(errno));
    if (f >= 0)
        close(f);
    if (!done)
        unlink(beside);
    free(b);
    free(e);
    return !done;
}
void images_look_again(void) {
    nbad = 0;
}
struct image *images_get(u id) {
    struct image *im = wall_image_find(id);
    if (im || !set.images)
        return im;
    for (int i = 0; i < nbad && i < REMEMBER; i++)
        if (bad[i] == id)
            return 0;
    char path[1100];
    size_t n = 0;
    name(path, id, "");
    char *b = whole(path, &n);
    if (b) {
        const char *why = judge(b, n);
        u place[3];
        memcpy(place, b + 8, n >= HEAD ? 24 : 0);
        if (!why && !(im = wall_image_load(b + HEAD, n - HEAD - SUM, place, &why)))
            ;
        else if (!why && wall_image_id(im) != id)
            why = "another image", im = 0;
        if (why)
            fprintf(stderr, "one: the image in %s cannot be used: %s\n", path, why);
        else
            fprintf(stderr, "one: loaded image %llx for a saved call\n", (unsigned long long)id);
        free(b);
    }
    if (!im)
        bad[nbad++ % REMEMBER] = id;
    return im;
}
