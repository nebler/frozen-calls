// One saved call of a copied database goes on in the real server (runner/, calls/), and nobody outside hears of it.
// This file stands where Rivet, the network and the clock are otherwise. rehearse.py starts it, once for each run:
//   rehearse PROGRAM.elf
//   SOURCE=file     the copy. It is only read: everything happens in a second copy, in memory
//   MODE=new        the program's migrations, then the call. MODE=old: the call without these migrations
//   MODE=twice      only the migrations, two times, as the first two starts of the actor do it
//   CALL=id:N or number:HEX   the call. Every other open call is taken out of the copy first
//   ACTOR=name      which actor of the program this is. Without it: only the names are said
//   OWNER=HEX       whose rows these are (runner/owner.h), as the rows themselves say it
//   ACTOR_ID, KEY_JSON   for Context.info, if they are known
//   START_NS=n      the time of day at which it begins. ROUNDS=n: after so many waits nobody looks on
//   SECONDS=n       of real time, then it is over in any case
//   FROZEN_IMAGES=folder   the old programs. The server writes its own one there too, so it is never the operator's folder
// What happened goes to stdout, one JSON object in each line; texts and bytes in hexadecimal. The server's own words go to
// stderr.
//
// Nothing gets out: owner.c, processes.c and post.c of the server are not part of this program. What they do is done
// here, by writing down what was asked for. Behind that the process has a sandbox, without network, without new
// processes, and without files to write but in FROZEN_IMAGES.
#include <sandbox.h>
#include <sqlite3.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#include "queue.h"
#include "rivetkit.h"
#include "wall.h"
#include "walls/sha256.h"
#include "../calls/post.h"
#include "owner.h"
#include "processes.h"
static sqlite3 *db, *before, *source; // now, as it was when the call woke, and as the copy came
static const char *mode, *want;       // want: the actor's name
static u start_ns, passed_ns;         // the time of day, and how much of it was jumped over
static long rounds, waits, jumps, steps;
static void must(int ok, const char *what) {
    if (ok)
        return;
    fprintf(stderr, "rehearse: %s%s%s\n", what, db ? ": " : "", db ? sqlite3_errmsg(db) : "");
    fflush(stdout);
    _exit(3);
}

// ---- what is said
static void hex(const void *p, size_t n) {
    for (size_t i = 0; i < n; i++)
        printf("%02x", ((const uint8_t *)p)[i]);
}
static void say(const char *kind) {
    printf("{\"k\":\"%s\"", kind);
}
static void say_text(const char *name, const void *p, size_t n) {
    printf(",\"%s\":\"", name), hex(p, n), printf("\"");
}
static void say_word(const char *name, const char *s) {
    say_text(name, s ? s : "", s ? strlen(s) : 0);
}
static void say_number(const char *name, long long v) {
    printf(",\"%s\":%lld", name, v);
}
static void said(void) {
    printf("}\n");
}
static void say_sum(const char *name, const void *p, size_t n) {
    uint8_t h[32];
    sha256(p, n, h), say_text(name, h, 8);
}

// ---- time and chance: the same in every run. The time stands still while anything computes
u sim_clock(int which) {
    return which == CLOCK_REALTIME ? start_ns + passed_ns : 1000000000000 + passed_ns;
}
static uint64_t chance = 1;
static uint8_t any_byte(void) {
    chance = chance * 6364136223846793005 + 1442695040888963407;
    return (chance ^ chance >> 29) * 0xbf58476d1ce4e5b9 >> 56;
}
void arc4random_buf(void *to, size_t n) {
    for (uint8_t *p = to; n--;)
        *p++ = any_byte();
}
uint32_t arc4random(void) {
    uint32_t v;
    return arc4random_buf(&v, 4), v;
}
// random() and randomblob(n) of SQL. The SQLite of this system asks the system for them, whatever a VFS says.
static uint64_t sql_chance = 1;
static uint8_t sql_byte(void) {
    sql_chance = sql_chance * 6364136223846793005 + 1442695040888963407;
    return (sql_chance ^ sql_chance >> 29) * 0xbf58476d1ce4e5b9 >> 56;
}
static void sql_random(sqlite3_context *c, int n, sqlite3_value **v) {
    int64_t x;
    for (int i = 0; i < 8; i++)
        ((uint8_t *)&x)[i] = sql_byte();
    sqlite3_result_int64(c, x);
}
static void sql_randomblob(sqlite3_context *c, int n, sqlite3_value **v) {
    int64_t len = sqlite3_value_int64(v[0]);
    len = len < 1 ? 1 : len;
    if (len > 1000000000) {
        sqlite3_result_error_toobig(c);
        return;
    }
    uint8_t *p = malloc(len);
    for (int64_t i = 0; i < len; i++)
        p[i] = sql_byte();
    sqlite3_result_blob64(c, p, len, free);
}
static int vfs_time(sqlite3_vfs *v, sqlite3_int64 *ms) { // since the year -4713, as SQLite counts
    return *ms = 210866760000000 + sim_clock(CLOCK_REALTIME) / 1000000, SQLITE_OK;
}
static int vfs_day(sqlite3_vfs *v, double *day) {
    sqlite3_int64 ms;
    vfs_time(v, &ms);
    return *day = ms / 86400000.0, SQLITE_OK;
}
static void same_chance(void) { // the migrations may have used some of it, and the run without them has not
    chance = sql_chance = 1;
}

// ---- which tables and columns the program touches
static struct name {
    char table[200], column[200]; // column: "" for a table that is written
    struct name *next;
} *used;
static int by_program; // the statement that is being prepared or run comes from the program
static int internal(const char *t) {
    static const char *own[] = {"sqlite_", "_frozen", "_rivet_", 0};
    for (int i = 0; own[i]; i++)
        if (!strncmp(t, own[i], strlen(own[i])))
            return 1;
    return !strcmp(t, "_calls") || !strcmp(t, "_life") || !strcmp(t, "_askers") || !strcmp(t, "_known");
}
static void touches(const char *table, const char *column) {
    if (!by_program || !table || internal(table))
        return;
    for (struct name *i = used; i; i = i->next)
        if (!strcasecmp(i->table, table) && !strcasecmp(i->column, column))
            return;
    struct name *i = calloc(1, sizeof *i);
    must(strlen(table) < 200 && strlen(column) < 200, "a table or a column with a name of more than 199 bytes");
    struct name **end = &used;
    while (*end)
        end = &(*end)->next;
    strcpy(i->table, table), strcpy(i->column, column), *end = i;
}
// Rivet's library refuses a file beside the database too (engine/packages/sqlite-embedded/src/guard.rs). VACUUM INTO asks
// the same way.
static int allowed(void *_, int what, const char *a, const char *b, const char *c, const char *d) {
    if (what == SQLITE_ATTACH && (!a || *a))
        return SQLITE_DENY;
    if (what == SQLITE_INSERT || what == SQLITE_DELETE || what == SQLITE_CREATE_TABLE || what == SQLITE_DROP_TABLE)
        touches(a, "");
    if (what == SQLITE_ALTER_TABLE)
        touches(b, "");
    if (what == SQLITE_UPDATE)
        touches(a, ""), touches(a, b);
    if (what == SQLITE_READ && *b)
        touches(a, b);
    return SQLITE_OK;
}

// ---- comparing two states of a table
static sqlite3_stmt *ask(sqlite3 *d, const char *q) { // or 0
    sqlite3_stmt *s = 0;
    return sqlite3_prepare_v2(d, q, -1, &s, 0) ? 0 : s;
}
static sqlite3_stmt *all_of(sqlite3 *d, const char *table) {
    char *q = sqlite3_mprintf("SELECT * FROM main.\"%w\"", table);
    sqlite3_stmt *s = ask(d, q);
    return sqlite3_free(q), s;
}
struct sum {
    uint8_t b[16];
};
static struct sum sum_of(sqlite3_stmt *s, int from, int to) { // of some columns of this row
    struct sha256 h;
    uint8_t all[32];
    sha256_start(&h);
    for (int i = from; i < to; i++) {
        int kind = sqlite3_column_type(s, i);
        int64_t n = 0;
        double x = sqlite3_column_double(s, i);
        const void *p = &n;
        size_t len = 8;
        if (kind == SQLITE_INTEGER)
            n = sqlite3_column_int64(s, i);
        else if (kind == SQLITE_FLOAT)
            p = &x;
        else if (kind != SQLITE_NULL)
            p = sqlite3_column_blob(s, i), len = sqlite3_column_bytes(s, i);
        uint64_t head[2] = {kind, len};
        sha256_add(&h, head, 16);
        if (len)
            sha256_add(&h, p, len);
    }
    sha256_end(&h, all);
    struct sum out;
    memcpy(&out, all, 16);
    return out;
}
static int by_sum(const void *a, const void *b) {
    return memcmp(a, b, sizeof(struct sum));
}
static struct sum *sums(sqlite3 *d, const char *table, size_t *n) { // of all its rows, in order. 0: no such table
    sqlite3_stmt *s = all_of(d, table);
    if (!s)
        return 0;
    struct sum *all = malloc(sizeof *all);
    size_t cap = 1;
    for (*n = 0; sqlite3_step(s) == SQLITE_ROW; all[(*n)++] = sum_of(s, 0, sqlite3_column_count(s)))
        if (*n == cap)
            all = realloc(all, (cap *= 2) * sizeof *all);
    must(!sqlite3_finalize(s), "a table cannot be read");
    qsort(all, *n, sizeof *all, by_sum);
    return all;
}
static void say_cell(sqlite3_stmt *s, int i) {
    int kind = sqlite3_column_type(s, i);
    double x = sqlite3_column_double(s, i);
    if (kind == SQLITE_INTEGER)
        printf("{\"int\":\"%lld\"}", sqlite3_column_int64(s, i));
    else if (kind == SQLITE_FLOAT)
        printf("{\"real\":\"%.17g\"}", x);
    else if (kind == SQLITE_NULL)
        printf("null");
    else {
        const void *p = sqlite3_column_blob(s, i);
        int n = sqlite3_column_bytes(s, i), most = 400;
        uint8_t h[32];
        printf("{\"%s\":\"", kind == SQLITE_TEXT ? "text" : "blob"), hex(p, n < most ? n : most), printf("\"");
        if (n > most)
            sha256(p, n, h), printf(",\"bytes\":%d,\"sum\":\"", n), hex(h, 8), printf("\"");
        printf("}");
    }
}
enum { MOST_ROWS = 5000 }; // so many of each table are said one by one
// The rows of `a` that are not in `b`: a row that is there twice counts twice.
static void say_more(const char *name, sqlite3 *d, const char *table, const struct sum *a, size_t na,
                     const struct sum *b, size_t nb) {
    struct sum *more = malloc((na + 1) * sizeof *more);
    size_t n = 0, told = 0;
    for (size_t i = 0, k = 0; i < na;) {
        int c = k == nb ? -1 : by_sum(a + i, b + k);
        if (c < 0)
            more[n++] = a[i++];
        else
            i += c == 0, k++;
    }
    printf(",\"%s\":[", name);
    char *done = calloc(n + 1, 1);
    sqlite3_stmt *s = n ? all_of(d, table) : 0;
    while (s && told < n && told < MOST_ROWS && sqlite3_step(s) == SQLITE_ROW) {
        struct sum one = sum_of(s, 0, sqlite3_column_count(s)), *at = bsearch(&one, more, n, sizeof one, by_sum);
        if (!at)
            continue;
        while (at > more && !by_sum(at - 1, &one))
            at--;
        while (at < more + n && !by_sum(at, &one) && done[at - more])
            at++;
        if (at == more + n || by_sum(at, &one))
            continue;
        done[at - more] = 1;
        printf(told++ ? ",[" : "[");
        for (int i = 0; i < sqlite3_column_count(s); i++)
            printf(i ? "," : ""), say_cell(s, i);
        printf("]");
    }
    printf("],\"%s_all\":%zu", name, n);
    sqlite3_finalize(s), free(done), free(more);
}
static void say_columns(const char *name, sqlite3 *d, const char *table) {
    sqlite3_stmt *s = all_of(d, table);
    printf(",\"%s\":[", name);
    for (int i = 0; s && i < sqlite3_column_count(s); i++)
        printf(i ? ",\"" : "\""), hex(sqlite3_column_name(s, i), strlen(sqlite3_column_name(s, i))), printf("\"");
    printf("]");
    sqlite3_finalize(s);
}
static void say_written(void) { // what became of each table that the program wrote to
    for (struct name *i = used; i; i = i->next) {
        if (*i->column)
            continue;
        size_t nb = 0, na = 0;
        struct sum *b = sums(before, i->table, &nb), *a = sums(db, i->table, &na);
        say("rows"), say_word("table", i->table);
        printf(",\"was\":%s,\"is\":%s", b ? "true" : "false", a ? "true" : "false");
        say_columns("columns", a ? db : before, i->table);
        say_more("added", db, i->table, a, na, b, nb);
        say_more("removed", before, i->table, b, nb, a, na);
        said(), free(a), free(b);
    }
}
// Whether the migrations changed the values of a column that the program uses. The sums of all rows are added up, so
// their order does not count.
static struct sum column_sum(sqlite3 *d, const char *table, const char *column, int *there) {
    char *q = sqlite3_mprintf("SELECT \"%w\".\"%w\" FROM main.\"%w\"", table, column, table);
    sqlite3_stmt *s = ask(d, q);
    uint64_t all[2] = {0}, one[2];
    sqlite3_free(q);
    for (*there = s != 0; s && sqlite3_step(s) == SQLITE_ROW; all[0] += one[0], all[1] += one[1]) {
        struct sum x = sum_of(s, 0, 1);
        memcpy(one, &x, 16);
    }
    sqlite3_finalize(s);
    struct sum out;
    return memcpy(&out, all, 16), out;
}
static void say_moved(void) {
    by_program = 1; // of a table that it writes, every column counts
    for (struct name *i = used; i; i = i->next) {
        sqlite3_stmt *s = *i->column ? 0 : all_of(before, i->table);
        for (int c = 0; s && c < sqlite3_column_count(s); c++)
            touches(i->table, sqlite3_column_name(s, c));
        sqlite3_finalize(s);
    }
    for (struct name *i = used; i; i = i->next) {
        int was, is;
        if (!*i->column)
            continue;
        struct sum a = column_sum(source, i->table, i->column, &was), b = column_sum(before, i->table, i->column, &is);
        if (was == is && !by_sum(&a, &b))
            continue;
        say("moved"), say_word("table", i->table), say_word("column", i->column);
        printf(",\"was\":%s,\"is\":%s", was ? "true" : "false", is ? "true" : "false"), said();
    }
}

// ---- the call, as somebody sees it who looks over the server's shoulder
static int asked_for;     // the door of its last request, until it has the answer
static long statements;
static char *asked_sql;   // the statement that the program has just asked for
static size_t asked_len;
static char sql_error[600]; // SQLite's own words about its last one. The program only hears "An internal error occurred"
static int enough, went_out, crash_why;
static struct buf answer, trap;
enum { MOST_LINES = 3000 };
static void heard(const char *in, size_t n) { // its request was answered
    struct rd r = {in, 0, n};
    int door = asked_for;
    asked_for = 0;
    if (rn(&r)) {
        rk_str g = rt_(&r), c = rt_(&r), m = rt_(&r);
        say("refused"), say_number("door", door), say_number("n", statements);
        say_text("group", g.ptr, g.len), say_text("code", c.ptr, c.len), say_text("message", m.ptr, m.len);
        if (door == 26 && asked_sql)
            say_text("sql", asked_sql, asked_len);
        say_word("sqlite", door == 26 || door == 10 ? sql_error : ""), said();
    } else if (door == 26 && statements <= MOST_LINES)
        say("got"), say_number("n", statements), say_sum("sum", in, n), said();
}
void seen_step(struct comp *c, const char *in, size_t n) { // what runner/dispatch.c calls in the place of wall_step
    if (asked_for && n >= 8)
        heard(in, n);
    steps++;
    wall_step(c, in, n);
    if (c->state == W_CRASHED) {
        crash_why = c->why, trap.n = 0;
        if (c->len > 6 && !memcmp(c->box, "trap: ", 6))
            raw(&trap, c->box + 6, c->len - 6);
    }
    if (c->state == W_BROKEN)
        say("broken"), said();
    if (c->state == W_DONE)
        answer.n = 0, raw(&answer, c->box, c->len);
    if (c->state != W_DOOR)
        return;
    struct rd r = {c->box, 0, c->len};
    asked_for = rn(&r), *sql_error = 0;
    if (asked_for == 26) {
        rk_str q = rt_(&r);
        free(asked_sql), asked_sql = malloc(q.len + 1), memcpy(asked_sql, q.ptr, asked_len = q.len);
        if (++statements <= MOST_LINES)
            say("sql"), say_number("n", statements), say_text("text", q.ptr, q.len),
                say_sum("with", r.p + r.at, r.n - r.at), said();
    } else if (asked_for == 27) {
        u ns = rn(&r);
        if (++waits <= MOST_LINES)
            say("wait"), say_number("ns", ns > INT64_MAX ? INT64_MAX : ns), said();
        enough |= waits > rounds;
    } else if (asked_for == 28)
        say("asking"), say_sum("sum", r.p + r.at, r.n - r.at), said();
    else if (asked_for == 16)
        say("info"), said();
}

// ---- what the server would send to others
void post(enum post_to to, rk_str whom, const char *action, const uint8_t *args, size_t n, uint64_t after_ms,
          void (*then)(void *, int, const uint8_t *, size_t), void *me) {
    if (!then) // thanks, and questions about answers that others keep: they belong to no open call
        return;
    struct rd r = {whom.ptr, 0, whom.len};
    rk_str name = to == TO_ACTOR ? whom : rt_(&r); // an ID, or a name. The parts of its key can be data
    went_out = 1;
    say("ask"), say_text("name", name.ptr, name.len), say_word("action", action), said();
}
void post_drop(void *me) {
}
void post_run(void) {
}
uint64_t post_wait(void) {
    return UINT64_MAX;
}
const char *post_ready(void) {
    return 0;
}
void post_watcher(struct buf *whom) {
    txt(whom, "", 0), num(whom, 0), txt(whom, "", 0), num(whom, 0);
}
void processes_run(char **argv) {
}
int processes_alone(void) {
    return 0;
}
int owner_ask(rk_runtime *r, u ctx, struct owner *o) {
    const char *h = getenv("OWNER") ?: "";
    must(strlen(h) == 64, "OWNER is not 32 bytes");
    for (int i = 0; i < 32; i++)
        must(sscanf(h + 2 * i, "%2hhx", (uint8_t *)o + i) == 1, "OWNER is not 32 bytes");
    return 0;
}
rk_status rk_actor_ctx_broadcast(rk_runtime *r, uint64_t a, rk_str n, rk_bytes b, rk_error **e) {
    say("event"), say_text("name", n.ptr, n.len), say_text("args", b.ptr, b.len), said();
    return 0;
}

// ---- the database
struct rk_error {
    char g[32], c[48], m[200], why[900];
};
static rk_error err;
static void set_err(const char *g, const char *c, const char *m, const char *why) {
    snprintf(err.g, sizeof err.g, "%s", g), snprintf(err.c, sizeof err.c, "%s", c);
    snprintf(err.m, sizeof err.m, "%s", m), snprintf(err.why, sizeof err.why, "%s", why);
}
// As the real engine says it (docs/rivet-errors.md): what SQLite said stands only in the metadata.
static void set_mistake(const char *what) {
    char why[900], clean[600];
    snprintf(clean, sizeof clean, "%s", what);
    for (char *p = clean; *p; p++)
        if (*p == '"' || *p == '\\' || (uint8_t)*p < ' ')
            *p = '\'';
    snprintf(why, sizeof why, "{\"error\":\"failed to step sqlite execute statement: %s\"}", clean);
    set_err("core", "internal_error", "An internal error occurred", why);
    snprintf(sql_error, sizeof sql_error, "%s", what);
}
enum { RUN, BEGIN, COMMIT, ROLLBACK, BATCH, NOTHING };
struct op {
    int what, program; // program: the statement is the program's own
    uint64_t tx, user;
    char *sql;
    size_t len, n;
    rk_sql_value *v;
    struct op *more, *next; // more: the other statements of a batch
};
static struct op *ops, *spent;
static rk_sql_result res;
static rk_op_result out;
static uint64_t open_tx, last_tx;
static void *copied(const void *p, size_t n) {
    char *d = calloc(1, n + 1);
    if (n)
        memcpy(d, p, n);
    return d;
}
static struct op *op_new(int what, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t user) {
    struct op *o = calloc(1, sizeof *o);
    o->what = what, o->tx = tx, o->user = user, o->sql = copied(q.ptr, q.len), o->len = q.len, o->n = n;
    o->v = calloc(n + 1, sizeof *v);
    for (size_t i = 0; i < n; i++) {
        o->v[i] = v[i];
        if (v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB)
            o->v[i].bytes.ptr = copied(v[i].bytes.ptr, v[i].bytes.len);
    }
    return o;
}
static rk_status push(struct op *o) {
    struct op **e = &ops;
    if (o->what == RUN && asked_for == 26 && asked_sql && o->len == asked_len && !memcmp(o->sql, asked_sql, o->len))
        o->program = 1;
    while (*e)
        e = &(*e)->next;
    *e = o;
    return 0;
}
static void let_go(void) {
    for (struct op *o = spent, *next; o; o = next) {
        next = o->more;
        for (size_t i = 0; i < o->n; i++)
            if (o->v[i].kind == RK_SQL_TEXT || o->v[i].kind == RK_SQL_BLOB)
                free((void *)o->v[i].bytes.ptr);
        free(o->v), free(o->sql), free(o);
    }
    spent = 0;
    for (size_t i = 0; i < res.column_count; i++)
        free((void *)res.columns[i].ptr);
    for (size_t i = 0; i < res.column_count * res.row_count; i++)
        if (res.cells[i].kind == RK_SQL_TEXT || res.cells[i].kind == RK_SQL_BLOB)
            free((void *)res.cells[i].bytes.ptr);
    free((void *)res.columns), free((void *)res.cells), memset(&res, 0, sizeof res);
}
static int execute(struct op *o) { // 0, or not, and `err` says why
    sqlite3_stmt *s = 0;
    const char *rest = 0;
    let_go(); // the result of the statement before it in a batch
    by_program = o->program;
    int bad = sqlite3_prepare_v2(db, o->sql, -1, &s, &rest);
    if (bad)
        set_mistake(sqlite3_errmsg(db));
    else if (rest[strspn(rest, " \t\r\n\f\v")]) // Rivet's library takes one statement
        bad = 1, set_mistake("sqlite execute only supports a single statement");
    if (bad || !s)
        return sqlite3_finalize(s), by_program = 0, bad;
    for (size_t i = 0; i < o->n && !bad; i++) {
        rk_sql_value *v = o->v + i;
        bad = v->kind == RK_SQL_INTEGER ? sqlite3_bind_int64(s, i + 1, v->integer)
              : v->kind == RK_SQL_FLOAT ? sqlite3_bind_double(s, i + 1, v->real)
              : v->kind == RK_SQL_TEXT
                  ? sqlite3_bind_text(s, i + 1, (char *)v->bytes.ptr, v->bytes.len, SQLITE_STATIC)
              : v->kind == RK_SQL_BLOB
                  ? sqlite3_bind_blob(s, i + 1, v->bytes.ptr, v->bytes.len, SQLITE_STATIC)
                  : sqlite3_bind_null(s, i + 1);
    }
    int cols = sqlite3_column_count(s), r = SQLITE_DONE;
    rk_str *names = calloc(cols + 1, sizeof *names);
    for (int i = 0; i < cols; i++)
        names[i].ptr = strdup(sqlite3_column_name(s, i)), names[i].len = strlen(names[i].ptr);
    rk_sql_value *cells = 0;
    size_t rows = 0;
    while (!bad && (r = sqlite3_step(s)) == SQLITE_ROW) {
        cells = realloc(cells, (rows + 1) * (cols + 1) * sizeof *cells);
        for (int i = 0; i < cols; i++) {
            rk_sql_value *v = cells + rows * cols + i;
            memset(v, 0, sizeof *v);
            int t = sqlite3_column_type(s, i);
            v->kind = t == SQLITE_INTEGER ? RK_SQL_INTEGER
                      : t == SQLITE_FLOAT ? RK_SQL_FLOAT
                      : t == SQLITE_TEXT  ? RK_SQL_TEXT
                      : t == SQLITE_BLOB  ? RK_SQL_BLOB
                                          : RK_SQL_NULL;
            v->integer = sqlite3_column_int64(s, i), v->real = sqlite3_column_double(s, i);
            if (t == SQLITE_TEXT || t == SQLITE_BLOB) {
                const void *p = sqlite3_column_blob(s, i);
                v->bytes.len = sqlite3_column_bytes(s, i), v->bytes.ptr = copied(p, v->bytes.len);
            }
        }
        rows++;
    }
    bad = bad || r != SQLITE_DONE;
    if (bad)
        set_mistake(sqlite3_errmsg(db));
    sqlite3_finalize(s), by_program = 0;
    res = (rk_sql_result){.columns = names, .column_count = cols, .cells = cells, .row_count = rows};
    out.kind = RK_OP_SQL_RESULT, out.sql = &res;
    return bad;
}
static int plain(const char *q) {
    if (!sqlite3_exec(db, q, 0, 0, 0))
        return 0;
    return set_mistake(sqlite3_errmsg(db)), 1;
}
static int finish(int commit) { // as Rivet's library ends a transaction
    int bad = commit && plain("COMMIT");
    if ((bad || !commit) && !sqlite3_get_autocommit(db))
        must(!sqlite3_exec(db, "ROLLBACK", 0, 0, 0), "a transaction cannot be taken back");
    return bad;
}
// A call that this one has planned is written down and taken away again: it belongs to a later time, and nobody asked for
// it here.
static int numbered;
static struct buf target;
static sqlite3_int64 target_id;
static void planned(void) {
    static sqlite3_stmt *look, *away;
    if (!look) {
        must(!sqlite3_prepare_v2(db, "SELECT number, due, place FROM _calls WHERE state = 4 AND number IS NOT ? LIMIT 1",
                                 -1, &look, 0) &&
                 !sqlite3_prepare_v2(db, "DELETE FROM _calls WHERE number = ?", -1, &away, 0),
             "no table of calls");
        if (numbered)
            sqlite3_bind_text(look, 1, target.p, target.n, SQLITE_STATIC);
    }
    while (sqlite3_step(look) == SQLITE_ROW) {
        say("plan"), say_number("due", sqlite3_column_int64(look, 1));
        say_text("place", sqlite3_column_blob(look, 2), sqlite3_column_bytes(look, 2)), said();
        sqlite3_bind_text(away, 1, (char *)sqlite3_column_text(look, 0), sqlite3_column_bytes(look, 0),
                          SQLITE_TRANSIENT);
        sqlite3_reset(look);
        must(sqlite3_step(away) == SQLITE_DONE, "a planned call cannot be taken away"), sqlite3_reset(away);
    }
    sqlite3_reset(look);
}

// ---- the actor's life: it starts, moves its tables forward, wakes, and its call goes on
enum { READY = 1, START, MIGRATE, WAKE, LIVE };
static int phase, answered = 1, pass, servers, migration, start_failed, gave_up;
static struct name *names; // of the program's actors
static rk_ev_registry ev_reg;
static rk_ev_actor_starting ev_start;
static const char *actor_id(void);
static rk_str as_str(const char *s) {
    return (rk_str){s, strlen(s)};
}
static sqlite3 *in_memory(sqlite3 *from) {
    sqlite3 *d;
    must(!sqlite3_open_v2(":memory:", &d, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, 0), "no database in memory");
    sqlite3_backup *b = sqlite3_backup_init(d, "main", from, "main");
    must(b && sqlite3_backup_step(b, -1) == SQLITE_DONE, "the database cannot be copied");
    must(!sqlite3_backup_finish(b), "the database cannot be copied");
    return d;
}
static int look_target(sqlite3_stmt **s) { // whether it has ended
    static sqlite3_stmt *open, *failed;
    if (!open) {
        const char *q = numbered ? "SELECT state, answer, fault_group, fault_code, fault_message FROM _calls WHERE number = ?"
                                 : "SELECT 0 FROM _frozen WHERE id = ?";
        must(!sqlite3_prepare_v2(db, q, -1, &open, 0) &&
                 !sqlite3_prepare_v2(db, "SELECT code, message FROM _frozen_failed WHERE id = ?", -1, &failed, 0),
             "no table of saved calls");
    }
    sqlite3_reset(open), sqlite3_reset(failed);
    if (numbered)
        sqlite3_bind_text(open, 1, target.p, target.n, SQLITE_STATIC);
    else
        sqlite3_bind_int64(open, 1, target_id), sqlite3_bind_int64(failed, 1, target_id);
    int there = sqlite3_step(open) == SQLITE_ROW;
    if (numbered)
        return *s = open, !there || sqlite3_column_int64(open, 0) >= 1 && sqlite3_column_int64(open, 0) <= 3;
    *s = sqlite3_step(failed) == SQLITE_ROW ? failed : 0;
    return !there;
}
static void end(const char *how) { // says how it stands, and what was written, and leaves
    sqlite3_stmt *s = 0;
    say("end"), printf(",\"how\":\"%s\"", how);
    if (!strcmp(how, "ended") && look_target(&s)) {
        int state = numbered ? sqlite3_column_int64(s, 0) : s ? 2 : 1, at = numbered ? 2 : -1;
        if (state == 1 && numbered)
            say_text("answer", sqlite3_column_blob(s, 1), sqlite3_column_bytes(s, 1));
        else if (state == 1) {
            struct rd r = {answer.p, 8, answer.n};
            rk_str a = rt_(&r);
            say_text("answer", a.ptr, a.len);
        } else if (state == 2) {
            if (numbered)
                say_text("group", sqlite3_column_blob(s, 2), sqlite3_column_bytes(s, 2));
            say_text("code", sqlite3_column_blob(s, at + 1), sqlite3_column_bytes(s, at + 1));
            say_text("message", sqlite3_column_blob(s, at + 2), sqlite3_column_bytes(s, at + 2));
        }
        say_number("state", state);
    }
    if (crash_why)
        say_number("why", crash_why), say_text("trap", trap.p, trap.n);
    say_number("waits", waits), say_number("statements", statements), say_number("steps", steps);
    say_number("passed_ns", passed_ns), say_number("due", next_due() == ~0ull ? 0 : (long long)next_due()), said();
    by_program = 0;
    if (before) {
        say_written();
        if (!strcmp(mode, "new"))
            say_moved();
    }
    fflush(stdout);
    _exit(0);
}
static void only_target(void) {
    static const char *twice[] = {"DELETE FROM _frozen", "DELETE FROM _calls WHERE state NOT IN (1, 2, 3)"};
    for (int i = 0; i < 2; i++) {
        char q[200];
        sqlite3_stmt *s;
        int its = numbered == i;
        snprintf(q, sizeof q, "%s%s", twice[i], !its ? "" : i ? " AND number <> ?" : " WHERE id <> ?");
        must(!sqlite3_prepare_v2(db, q, -1, &s, 0), "no table of saved calls");
        if (its && i)
            sqlite3_bind_text(s, 1, target.p, target.n, SQLITE_STATIC);
        else if (its)
            sqlite3_bind_int64(s, 1, target_id);
        must(sqlite3_step(s) == SQLITE_DONE, "the other calls cannot be taken out"), sqlite3_finalize(s);
    }
}
static rk_status completed(rk_completion *c, struct op *o, int bad) {
    c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->payload = &out;
    if (bad)
        c->status = RK_STATUS_ERROR, c->error = &err;
    struct op *last = o;
    while (last->more)
        last = last->more;
    last->more = spent, spent = o;
    return 0;
}
// The statements of a start: the program's migrations first, then the server's own tables.
static int one_migration(struct op *o) {
    if (!strncmp(o->sql, "CREATE TABLE IF NOT EXISTS _frozen (id", 38))
        servers = 1;
    if (!servers) {
        migration++;
        if (!strcmp(mode, "old"))
            return out.kind = RK_OP_SQL_RESULT, out.sql = &res, 0;
        o->program = 1;
    }
    int bad = execute(o);
    if (bad) {
        say("migration"), say_number("n", servers ? 0 : migration), say_number("pass", pass);
        say_text("sql", o->sql, o->len), say_word("error", sql_error), said();
    }
    return bad;
}
static int run(struct op *o) {
    int bad = 0;
    memset(&out, 0, sizeof out);
    if (o->what == RUN)
        bad = phase == WAKE ? one_migration(o) : execute(o); // WAKE is what comes next
    else if (o->what == BATCH) {
        bad = plain("BEGIN IMMEDIATE");
        for (struct op *i = o->more; i && !bad; i = i->more)
            bad = execute(i);
        bad = finish(!bad) || bad;
    } else if (o->what == BEGIN) {
        bad = plain("BEGIN IMMEDIATE");
        if (!bad)
            out.kind = RK_OP_HANDLE, out.handle = open_tx = ++last_tx;
    } else if (o->what != NOTHING) {
        if (o->tx != open_tx)
            return set_err("sqlite", "transaction_terminal", "not done", "{}"), 1;
        bad = finish(o->what == COMMIT), open_tx = 0;
        if (!bad && o->what == COMMIT)
            planned();
    }
    return bad;
}
static void next_pass(void) { // of MODE=twice: what the second start changes counts
    if (pass == 2) {
        say("end"), printf(",\"how\":\"started\""), say_number("migrations", migration), said();
        say_written(), fflush(stdout), _exit(0);
    }
    before = in_memory(db);
    while (used) { // only what the second start touches
        struct name *i = used->next;
        free(used), used = i;
    }
}
rk_status rk_cq_wait(rk_runtime *r, uint64_t q, rk_completion *c, size_t cap, uint64_t ms, size_t *n, uint64_t *id,
                     rk_error **e) {
    let_go();
    memset(c, 0, sizeof *c);
    *n = 1, c->actor = 1;
    for (struct op **p = &ops, *o; (o = *p); p = &o->next) {
        if (open_tx && o->tx != open_tx)
            continue;
        *p = o->next, o->next = 0;
        int bad = run(o);
        return completed(c, o, bad);
    }
    must(!ops, "a transaction stays open");
    if (start_failed || gave_up)
        end(start_failed ? "start_failed" : "gave_up");
    if (phase == READY) {
        phase = START, c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_READY, c->payload = &ev_reg;
        return 0;
    }
    if (phase == START) {
        phase = MIGRATE, c->kind = RK_EV_ACTOR_STARTING, c->payload = &ev_start;
        ev_start = (rk_ev_actor_starting){.actor_id = as_str(actor_id()), .name = as_str(want),
                                          .key_json = as_str(getenv("KEY_JSON") ?: "[]"), .region = as_str("here")};
        return 0;
    }
    if (phase == MIGRATE && answered) {
        phase = WAKE, answered = servers = migration = 0, pass++;
        c->kind = RK_EV_ON_MIGRATE, c->reply = 1;
        return 0;
    }
    if (phase == WAKE && answered) {
        if (!strcmp(mode, "twice")) {
            next_pass(), phase = MIGRATE, *n = 0;
            return 0;
        }
        only_target();
        before = in_memory(db), same_chance();
        while (used) {
            struct name *i = used->next;
            free(used), used = i;
        }
        phase = LIVE, answered = 0;
        c->kind = RK_EV_ON_WAKE, c->reply = 1;
        return 0;
    }
    *n = 0;
    u now = sim_clock(CLOCK_REALTIME), due = next_due();
    if (any_ready() || due <= now)
        return 0;
    // Nothing computes and nothing is asked for: whatever happens next is a matter of time.
    sqlite3_stmt *s;
    if (phase == LIVE && answered) {
        if (look_target(&s))
            end("ended");
        if (went_out)
            end("asks");
        if (enough)
            end("rounds");
    }
    if (due == ~0ull || ++jumps > 4 * rounds + 1000)
        end(steps ? "stuck" : "not_started");
    passed_ns += due - now;
    return 0;
}
static rk_status told(uint64_t reply, int bad) {
    if (reply == 1)
        answered = 1, start_failed |= bad;
    return 0;
}
rk_status rk_reply_unit(rk_runtime *r, uint64_t reply, rk_error **e) {
    return told(reply, 0);
}
rk_status rk_reply_bytes(rk_runtime *r, uint64_t reply, rk_bytes b, rk_error **e) {
    return told(reply, 0);
}
rk_status rk_reply_error(rk_runtime *r, uint64_t reply, rk_str g, rk_str c, rk_str m, rk_str x, rk_error **e) {
    return told(reply, 1);
}
rk_status rk_sql_execute(rk_runtime *r, uint64_t a, rk_str q, const rk_sql_value *v, size_t n, uint64_t u,
                         rk_error **e) {
    return push(op_new(RUN, 0, q, v, n, u));
}
rk_status rk_sql_tx_execute(rk_runtime *r, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t u,
                            rk_error **e) {
    return push(op_new(RUN, tx, q, v, n, u));
}
rk_status rk_sql_begin_transaction(rk_runtime *r, uint64_t a, uint64_t ms, rk_str name, uint64_t u, rk_error **e) {
    return push(op_new(BEGIN, 0, name, 0, 0, u));
}
rk_status rk_sql_tx_commit(rk_runtime *r, uint64_t tx, uint64_t u, rk_error **e) {
    return push(op_new(COMMIT, tx, (rk_str){"", 0}, 0, 0, u));
}
rk_status rk_sql_tx_rollback(rk_runtime *r, uint64_t tx, uint64_t u, rk_error **e) {
    return push(op_new(ROLLBACK, tx, (rk_str){"", 0}, 0, 0, u));
}
rk_status rk_sql_tx_release(rk_runtime *r, uint64_t tx, rk_error **e) {
    return 0;
}
rk_status rk_sql_execute_batch(rk_runtime *r, uint64_t a, const rk_sql_statement *s, size_t count, uint64_t u,
                               rk_error **e) {
    struct op *b = op_new(BATCH, 0, (rk_str){"", 0}, 0, 0, u), **last = &b->more;
    for (size_t i = 0; i < count; i++, last = &(*last)->more)
        *last = op_new(RUN, 0, s[i].sql, s[i].params, s[i].param_count, 0);
    return push(b);
}
// The repeating job only wakes an actor whose server has died. Here none dies, and the time jumps by itself.
rk_status rk_cron_every(rk_runtime *r, uint64_t a, rk_str name, int64_t ms, rk_str action, rk_bytes args, bool h,
                        int64_t history, uint64_t u, rk_error **e) {
    return push(op_new(NOTHING, 0, (rk_str){"", 0}, 0, 0, u));
}
rk_status rk_cron_delete(rk_runtime *r, uint64_t a, rk_str name, uint64_t u, rk_error **e) {
    return push(op_new(NOTHING, 0, (rk_str){"", 0}, 0, 0, u));
}
rk_status rk_actor_ctx_sleep(rk_runtime *r, uint64_t a, rk_error **e) {
    return 0;
}
rk_status rk_actor_ctx_stop_with_error(rk_runtime *r, uint64_t a, rk_str m, rk_error **e) {
    return gave_up = 1, 0;
}
rk_status rk_actor_ctx_keep_awake_begin(rk_runtime *r, uint64_t a, uint64_t *o, rk_error **e) {
    return *o = 1, 0;
}
rk_status rk_region_end(rk_runtime *r, uint64_t g, rk_error **e) {
    return 0;
}

// ---- before the actor starts
rk_status rk_runtime_new(size_t w, size_t b, rk_runtime **o, rk_error **e) {
    static sqlite3_vfs vfs;
    vfs = *sqlite3_vfs_find(0);
    vfs.zName = "rehearse", vfs.pNext = 0, vfs.xCurrentTime = vfs_day, vfs.xCurrentTimeInt64 = vfs_time;
    must(!sqlite3_vfs_register(&vfs, 1), "SQLite does not take the clock");
    mode = getenv("MODE") ?: "new", want = getenv("ACTOR");
    start_ns = strtoull(getenv("START_NS") ?: "0", 0, 10), rounds = atol(getenv("ROUNDS") ?: "1000");
    if (!want)
        return 0; // only the names are asked for
    must(start_ns > 0, "START_NS is missing");
    char *uri = sqlite3_mprintf("file:%s?mode=ro&immutable=1", getenv("SOURCE")); // the driver chose the name
    must(!sqlite3_open_v2(uri, &source, SQLITE_OPEN_READONLY | SQLITE_OPEN_URI, 0), "the copy cannot be opened");
    db = in_memory(source);
    sqlite3_set_authorizer(db, allowed, 0);
    must(!sqlite3_create_function(db, "random", 0, SQLITE_UTF8 | SQLITE_INNOCUOUS, 0, sql_random, 0, 0) &&
             !sqlite3_create_function(db, "randomblob", 1, SQLITE_UTF8 | SQLITE_INNOCUOUS, 0, sql_randomblob, 0, 0),
         "SQLite does not take the random numbers");
    // What Rivet's library has as a default, and the SQLite of this machine not (libsqlite3-sys is built without them).
    must(!sqlite3_exec(db, "PRAGMA foreign_keys = ON; PRAGMA temp_store = MEMORY; PRAGMA recursive_triggers = OFF; "
                           "PRAGMA legacy_alter_table = OFF", 0, 0, 0),
         "the settings of SQLite");
    const char *call = getenv("CALL") ?: "";
    if (!strncmp(call, "id:", 3))
        target_id = strtoll(call + 3, 0, 10);
    else if (!strncmp(call, "number:", 7)) {
        numbered = 1;
        unsigned x;
        for (const char *p = call + 7; sscanf(p, "%2x", &x) == 1; p += 2)
            raw(&target, &(char){x}, 1);
    } else
        must(!strcmp(mode, "twice"), "CALL is missing");
    return 0;
}
rk_status rk_registry_register(rk_runtime *r, uint64_t g, rk_str n, uint64_t f, rk_error **e) {
    struct name *i = calloc(1, sizeof *i);
    snprintf(i->table, sizeof i->table, "%.*s", (int)n.len, n.ptr), i->next = names, names = i;
    return 0;
}
rk_status rk_registry_serve(rk_runtime *r, uint64_t g, const rk_serve_config *c, uint64_t u, rk_error **e) {
    int there = 0;
    say("program"), printf(",\"image\":\"%016llx\",\"actors\":[", wall_image);
    for (struct name *i = names; i; i = i->next)
        printf("\""), hex(i->table, strlen(i->table)), printf(i->next ? "\"," : "\""), there |= want && !strcmp(i->table, want);
    printf("]"), said(), fflush(stdout);
    if (!there)
        _exit(want ? 4 : 0);
    return 0;
}
rk_status rk_registry_wait_ready(rk_runtime *r, uint64_t g, uint64_t u, rk_error **e) {
    return phase = READY, 0;
}
rk_status rk_registry_shutdown(rk_runtime *r, uint64_t g, uint64_t u, rk_error **e) {
    fflush(stdout), _exit(3);
}
rk_status rk_registry_new(rk_runtime *r, uint64_t q, uint64_t *o, rk_error **e) {
    return 0;
}
rk_status rk_cq_new(rk_runtime *r, size_t c, uint64_t *o, rk_error **e) {
    return 0;
}
rk_status rk_cq_release(rk_runtime *r, uint64_t q, uint64_t b, rk_error **e) {
    return 0;
}
rk_status rk_actor_factory_new(rk_runtime *r, uint64_t q, const rk_actor_config *c, uint64_t m, uint64_t *o,
                               rk_error **e) {
    return 0;
}
rk_status rk_actor_factory_release(rk_runtime *r, uint64_t f, rk_error **e) {
    return 0;
}
rk_status rk_actor_ctx_release(rk_runtime *r, uint64_t a, rk_error **e) {
    return 0;
}
rk_status rk_cancel_token_is_cancelled(rk_runtime *r, uint64_t t, bool *o, rk_error **e) {
    *o = false;
    return 0;
}
rk_status rk_cancel_token_release(rk_runtime *r, uint64_t t, rk_error **e) {
    return 0;
}
rk_status rk_conn_release(rk_runtime *r, uint64_t c, rk_error **e) {
    return 0;
}
rk_status rk_tracing_init(rk_str f, rk_tracing_format o) {
    return 0;
}
struct rk_buffer {
    const char *text;
};
static const char *actor_id(void) {
    return getenv("ACTOR_ID") ?: "unknown";
}
rk_status rk_actor_ctx_actor_id(rk_runtime *r, uint64_t a, rk_buffer **o, rk_error **e) { // for questions to other actors
    static rk_buffer id;
    return id.text = actor_id(), *o = &id, 0;
}
rk_bytes rk_buffer_bytes(const rk_buffer *b) {
    return (rk_bytes){(const uint8_t *)b->text, strlen(b->text)};
}
void rk_buffer_free(rk_buffer *b) {
}
rk_str rk_error_group(const rk_error *e) {
    return as_str(e->g);
}
rk_str rk_error_code(const rk_error *e) {
    return as_str(e->c);
}
rk_str rk_error_message(const rk_error *e) {
    return as_str(e->m);
}
rk_str rk_error_metadata_json(const rk_error *e) {
    return as_str(e->why);
}
void rk_error_free(rk_error *e) {
}
// Before anything else runs. The sandbox is the second lock: if a mistake here or in the server reached for the network or
// a file, the system would refuse it.
__attribute__((constructor)) static void shut(void) {
    char rules[1400], *folder = getenv("FROZEN_IMAGES") ? realpath(getenv("FROZEN_IMAGES"), 0) : 0, *why = 0;
    must(folder && !strpbrk(folder, "\"\\") && strlen(folder) < 1000, "FROZEN_IMAGES has to be a folder of its own");
    snprintf(rules, sizeof rules,
             "(version 1)(allow default)(deny network*)(deny process-fork)(deny process-exec*)(deny signal)"
             "(deny file-write*)(allow file-write* (subpath \"%s\"))",
             folder);
    must(!sandbox_init(rules, 0, &why), why ? why : "no sandbox");
    struct rlimit none = {0, 0};
    setrlimit(RLIMIT_CORE, &none); // a dump would hold the actor's data
    // Real time, should rehearse.py be gone. Not RLIMIT_CPU: with it a computer of Apple's hypervisor never comes back.
    alarm(atoi(getenv("SECONDS") ?: "60") + 5);
    static char buffer[1 << 16];
    setvbuf(stdout, buffer, _IOFBF, sizeof buffer);
}
