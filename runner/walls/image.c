// Reads a guest program: an ELF file for ARM64 whose symbols __rw and __ram_end say where data starts and memory ends.
#include "machine.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct eh { uint8_t id[16]; uint16_t type, mach; uint32_t ver; uint64_t entry, phoff, shoff; uint32_t flags; uint16_t ehsize, phsize, phnum, shsize, shnum, shstr; };
struct ph { uint32_t type, flags; uint64_t off, va, pa, fsz, msz, align; };
struct sh { uint32_t name, type; uint64_t flags, addr, off, size; uint32_t link, info; uint64_t align, entsize; };
struct sy { uint32_t name; uint8_t info, other; uint16_t shndx; uint64_t value, size; };
static int in(size_t n, uint64_t off, uint64_t len) { return off <= n && len <= n - off; }
int image_load(const char *file, struct image *m, char err[256]) {
    FILE *f = fopen(file, "rb");
    char *b = 0;
    size_t n = 0;
    const char *bad = "cannot read it";
    memset(m, 0, sizeof *m);
    if (!f || fseek(f, 0, SEEK_END)) goto fail;
    long l = ftell(f);
    if (l < (long)sizeof(struct eh) || l > 64 << 20) { bad = "not a guest program"; goto fail; }
    n = l;
    rewind(f);
    if (!(b = malloc(n)) || fread(b, 1, n, f) != n) goto fail;
    struct eh h;
    memcpy(&h, b, sizeof h);
    bad = "not a guest program";
    if (memcmp(h.id, "\177ELF\2\1", 6) || h.mach != 183 || h.phsize != sizeof(struct ph) || h.shsize != sizeof(struct sh) ||
        !in(n, h.phoff, h.phnum * sizeof(struct ph)) || !in(n, h.shoff, h.shnum * sizeof(struct sh)))
        goto fail;
    for (int i = 0; i < h.shnum; i++) {
        struct sh s, t;
        memcpy(&s, b + h.shoff + i * sizeof s, sizeof s);
        if (s.type != 2 || s.link >= h.shnum || !in(n, s.off, s.size)) continue;
        memcpy(&t, b + h.shoff + s.link * sizeof t, sizeof t);
        if (!in(n, t.off, t.size) || !t.size || b[t.off + t.size - 1]) goto fail;
        for (uint64_t k = 0; k + sizeof(struct sy) <= s.size; k += sizeof(struct sy)) {
            struct sy y;
            memcpy(&y, b + s.off + k, sizeof y);
            if (y.name >= t.size) goto fail;
            const char *name = b + t.off + y.name;
            if (!strcmp(name, "__rw")) m->data = y.value;
            if (!strcmp(name, "__ram_end")) m->end = y.value;
        }
    }
    bad = "the symbols __rw and __ram_end are missing";
    if (!m->data || !m->end) goto fail;
    bad = "its layout is not supported";
    m->base = m->entry = h.entry;
    if (m->base % 16384 || m->data % 16384 || m->end % 16384 || m->base >= m->data || m->data + 65536 > m->end || m->data + 65536 < m->data ||
        m->end - m->base > 64 << 20 || !(m->start = calloc(1, m->end - m->base)))
        goto fail;
    for (int i = 0; i < h.phnum; i++) {
        struct ph p;
        memcpy(&p, b + h.phoff + i * sizeof p, sizeof p);
        if (p.type != 1) continue;
        if (!in(n, p.off, p.fsz) || p.fsz > p.msz || p.va < m->base || !in(m->end - m->base, p.va - m->base, p.msz)) goto fail;
        memcpy(m->start + (p.va - m->base), b + p.off, p.fsz);
    }
    free(b);
    fclose(f);
    return 0;
fail:
    snprintf(err, 256, "%s: %s", file, bad);
    if (f) fclose(f);
    free(b);
    free(m->start);
    m->start = 0;
    return -1;
}
