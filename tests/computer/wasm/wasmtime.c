// wasmtime MODULE N: N calls of counter.c in Wasmtime, each in an instance of its own from a pool, with fresh memory.
// Prints the same names as tests/computer/cost.c. The answers are the same too (runner/talk.h).
#include <wasmtime.h>
#include "../../../runner/talk.h"
#include <stdio.h>
#include <time.h>
enum { AT = 32768 }; // where the call lies
static u count_, sent, statements, events;
static char *mem;
static size_t size;
static void check(wasmtime_error_t *e, wasm_trap_t *t) {
    if (!e && !t) return;
    wasm_name_t s;
    e ? wasmtime_error_message(e, &s) : wasm_trap_message(t, &s);
    fprintf(stderr, "%.*s\n", (int)s.size, s.data), exit(1);
}
static void need(int good, const char *what) { if (!good) fprintf(stderr, "%s\n", what), exit(1); }
static wasm_trap_t *door(void *env, wasmtime_caller_t *caller, const wasmtime_val_t *a, size_t na, wasmtime_val_t *r, size_t nr) {
    u p = (uint32_t)a[0].of.i32, n = (uint32_t)a[1].of.i32;
    need(n >= 24 && p + n <= size && p + 64 <= size, "a request outside the memory");
    struct comp c = {.box = mem + p, .len = n};
    if (*(u *)c.box == A_STATEMENT) { // the database adds what the statement brings
        u amount;
        memcpy(&amount, c.box + n - 8, 8), count_ += amount;
    }
    u op = say_answer(&c, "count", count_, 0, 0);
    need(op == A_STATEMENT || op == AN_EVENT, "an unknown request");
    op == A_STATEMENT ? statements++ : events++;
    memcpy(mem + p, say, said);
    r[0] = (wasmtime_val_t){.kind = WASMTIME_I32, .of.i32 = said};
    return 0;
}
static u at(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
int main(int n, char **v) {
    need(n == 3, "usage: wasmtime MODULE N");
    int N = atoi(v[2]);
    wasm_config_t *config = wasm_config_new();
    wasmtime_pooling_allocation_config_t *pool = wasmtime_pooling_allocation_config_new();
    wasmtime_pooling_allocation_config_total_memories_set(pool, 8);
    wasmtime_pooling_allocation_config_total_tables_set(pool, 8);
    wasmtime_pooling_allocation_config_total_core_instances_set(pool, 8);
    wasmtime_pooling_allocation_config_max_memory_size_set(pool, 1 << 20);
    wasmtime_pooling_allocation_strategy_set(config, pool);
    wasmtime_config_memory_init_cow_set(config, 1);
    wasm_engine_t *engine = wasm_engine_new_with_config(config);
    wasmtime_linker_t *linker = wasmtime_linker_new(engine);
    wasm_functype_t *type = wasm_functype_new_2_1(wasm_valtype_new_i32(), wasm_valtype_new_i32(), wasm_valtype_new_i32());
    check(wasmtime_linker_define_func(linker, "env", 3, "door", 4, type, door, 0, 0), 0);
    static uint8_t code[1 << 16];
    FILE *f = fopen(v[1], "rb");
    need(f != 0, "no module");
    size_t k = fread(code, 1, sizeof code, f);
    wasmtime_module_t *module;
    wasmtime_instance_pre_t *pre;
    check(wasmtime_module_new(engine, code, k, &module), 0);
    check(wasmtime_linker_instantiate_pre(linker, module, &pre), 0);
    u t = 0, make = 0, drop = 0;
    for (int i = -500; i < N; i++) {
        if (!i) t = at(), make = drop = 0;
        u t0 = at();
        wasmtime_store_t *store = wasmtime_store_new(engine, 0, 0);
        wasmtime_context_t *x = wasmtime_store_context(store);
        wasmtime_instance_t one;
        wasm_trap_t *trap = 0;
        wasmtime_error_t *e = wasmtime_instance_pre_instantiate(pre, x, &one, &trap);
        check(e, trap);
        make += at() - t0;
        wasmtime_extern_t memory, run;
        need(wasmtime_instance_export_get(x, &one, "memory", 6, &memory) && wasmtime_instance_export_get(x, &one, "run", 3, &run), "no exports");
        mem = (char *)wasmtime_memory_data(x, &memory.of.memory), size = wasmtime_memory_data_size(x, &memory.of.memory);
        need(size >= 65536 && !mem[AT + 16], "the memory is not fresh");
        int amount = (i + 500) % 7;
        say_increment(amount), sent += amount;
        memcpy(mem + AT, say, said);
        wasmtime_val_t in[2] = {{.kind = WASMTIME_I32, .of.i32 = AT}, {.kind = WASMTIME_I32, .of.i32 = said}}, out;
        e = wasmtime_func_call(x, &run.of.func, in, 2, &out, 1, &trap);
        check(e, trap);
        struct comp c = {.box = mem + AT, .len = out.of.i32, .state = W_DONE};
        need(c.len <= 64 && counted(&c, sent), "a wrong answer");
        wasmtime_extern_delete(&memory), wasmtime_extern_delete(&run);
        t0 = at();
        wasmtime_store_delete(store);
        drop += at() - t0;
    }
    t = at() - t;
    need(statements == N + 500 && events == statements && count_ == sent, "not every call was made");
    printf("all_ns %.0f make_ns %.0f drop_ns %.0f wrong 0\n", (double)t / N, (double)make / N, (double)drop / N);
    return 0;
}
