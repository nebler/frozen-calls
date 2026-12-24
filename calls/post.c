// See post.h. There is no way through Rivet yet: the server refuses to start with FROZEN_WATCHER=1 until there is one.
#include "post.h"
__attribute__((weak)) int post_there(void) { return 0; }
__attribute__((weak)) void post_run(void) {}
__attribute__((weak)) void post(enum post_to to, rk_str whom, const char *action, const uint8_t *args, size_t n, uint64_t after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *me) {}
