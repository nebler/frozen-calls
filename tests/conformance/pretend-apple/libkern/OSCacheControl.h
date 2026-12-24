#define sys_icache_invalidate(p, n) __builtin___clear_cache((char *)(p), (char *)(p) + (n))
