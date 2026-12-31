// runner/kernel.c with a count of who asks for memory, for memory.py. The program finds the kernel's functions behind these.
#include <stddef.h>
#include <stdint.h>
enum { MALLOC, FREE, CALLOC, REALLOC, MEMALIGN, MMAP, MUNMAP, MADVISE, KINDS };
__attribute__((used)) volatile struct { uint64_t times, bytes; } counted[KINDS]; // looptest.c reads it
#define malloc kernel_malloc
#define free kernel_free
#define calloc kernel_calloc
#define realloc kernel_realloc
#define posix_memalign kernel_posix_memalign
#define mmap kernel_mmap
#define munmap kernel_munmap
#define madvise kernel_madvise
#include "kernel.c"
#undef malloc
#undef free
#undef calloc
#undef realloc
#undef posix_memalign
#undef mmap
#undef munmap
#undef madvise
static void count(int kind, size_t k) { counted[kind].times++, counted[kind].bytes += k; }
void *malloc(size_t k) { return count(MALLOC, k), kernel_malloc(k); }
void free(void *p) { count(FREE, 0), kernel_free(p); }
void *calloc(size_t a, size_t b) { return count(CALLOC, a * b), kernel_calloc(a, b); }
void *realloc(void *p, size_t k) { return count(REALLOC, k), kernel_realloc(p, k); }
int posix_memalign(void **o, size_t al, size_t k) { return count(MEMALIGN, k), kernel_posix_memalign(o, al, k); }
void *mmap(void *a, size_t k, int p, int f, int d, long o) { return count(MMAP, k), kernel_mmap(a, k, p, f, d, o); }
int munmap(void *a, size_t k) { return count(MUNMAP, k), kernel_munmap(a, k); }
int madvise(void *a, size_t k, int p) { return count(MADVISE, k), kernel_madvise(a, k, p); }
