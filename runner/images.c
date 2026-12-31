#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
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
// ---- that this program runs. Whoever moves its image away looks at the time of this file before that and after it
// (tools/programs.py). So the file is there before anybody looks whether the image is, here and each minute again: then
// either the image is still missing here, and comes back, or the other one sees this file.
#ifndef NOTE_MS
#define NOTE_MS 60000
#endif
static struct {
    char path[1200], beside[1230], image[1100];
    const char *elf;
    const struct buf *names;
} note;
static int note_write(void) {
    int f = open(note.beside, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
    int good = f >= 0 && write(f, note.names->p, note.names->n) == (ssize_t)note.names->n && !fsync(f);
    if (f >= 0)
        close(f);
    if (good && !rename(note.beside, note.path))
        return 0;
    unlink(note.beside);
    return 1;
}
// In a thread of its own: a folder in a network can hang, and calls go on without it.
static void *note_again(void *_) {
    for (int told = 0;;) {
        usleep(NOTE_MS * 1000);
        int bad = utimensat(AT_FDCWD, note.path, 0, 0) && note_write();
        if (access(note.image, F_OK) && errno == ENOENT) {
            fprintf(stderr, "one: this server's image was gone from %s: it is put back\n", note.image);
            images_keep_own(note.elf);
        }
        if (bad && !told)
            fprintf(stderr, "one: cannot say in %s that this program runs: %s\n", note.path, strerror(errno));
        told = bad;
    }
    return 0;
}
// As Rivet's library reads them: https://namespace:token@host, or a variable of its own. Rivet's names of namespaces are
// 1 to 63 small letters, digits and hyphens.
static int namespace(char out[64]) {
    const char *e = getenv("RIVET_ENDPOINT"), *s = e ? strstr(e, "://") : 0, *at = 0;
    size_t n;
    if (s)
        for (s += 3, n = strcspn(s, "/"); n && !at;)
            if (s[--n] == '@')
                at = s + n;
    if (at)
        n = strcspn(s, ":@");
    if (!at || !n) {
        s = getenv("RIVET_NAMESPACE");
        s = s && *s ? s : "default";
        n = strlen(s);
    }
    if (n > 63 || strspn(s, "abcdefghijklmnopqrstuvwxyz0123456789-") < n)
        return 1;
    memcpy(out, s, n);
    out[n] = 0;
    return 0;
}
int images_note(const char *elf, const struct buf *names) {
    char space[64];
    pthread_t t;
    if (namespace(space)) {
        fprintf(stderr, "one: this server does not know the name of its namespace\n");
        return 1;
    }
    note.elf = elf;
    note.names = names;
    snprintf(note.path, sizeof note.path, "%s/%016llx.%s.names", set.images, wall_image, space);
    snprintf(note.beside, sizeof note.beside, "%s.%d", note.path, (int)getpid());
    name(note.image, wall_image, "");
    if (note_write()) {
        fprintf(stderr, "one: cannot say in %s that this program runs: %s\n", note.path, strerror(errno));
        return 1;
    }
    return images_keep_own(elf) || pthread_create(&t, 0, note_again, 0);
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
