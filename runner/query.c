#include "query.h"
#include <stdio.h>
#include <string.h>
#include <strings.h>
// SQLite's own knowledge of a statement (its authorizer) is not in reach: Rivet's C interface does not offer it. So the
// text is read as SQLite's tokenizer does it. A function is a name with nothing in its brackets, which no table, column
// or string can be: `changes` as a column, `INSERT INTO changes (a)` and 'changes()' are no hits.
struct word {
    char kind; // 0: the end. 'a': a name, also in quotes. Any other: the character itself, 's' for a text or a number
    const char *p;
    size_t n;
};
static int in_name(unsigned char c) {
    return c >= '0' && c <= '9' || (c | 32) >= 'a' && (c | 32) <= 'z' || c == '_' || c == '$' || c >= 128;
}
static struct word next(const char **at, const char *end) {
    const char *p = *at;
    for (;;) { // blanks and comments
        if (p < end && (*p == ' ' || *p >= 9 && *p <= 13 && *p != 11))
            p++;
        else if (end - p >= 3 && !memcmp(p, "\xef\xbb\xbf", 3)) // the mark at the start of some files
            p += 3;
        else if (end - p >= 2 && p[0] == '-' && p[1] == '-')
            while (p < end && *p != '\n')
                p++;
        else if (end - p >= 3 && p[0] == '/' && p[1] == '*') {
            for (p += 2; p < end && !(end - p >= 2 && p[0] == '*' && p[1] == '/'); p++)
                ;
            p = end - p >= 2 ? p + 2 : end;
        } else
            break;
    }
    if (p == end || !*p) {
        *at = end;
        return (struct word){0};
    }
    struct word w = {*p, p, 1};
    if (*p == '\'' || *p == '"' || *p == '`' || *p == '[') {
        char close = *p == '[' ? ']' : *p;
        const char *q = p + 1;
        while (q < end && (*q != close || close != ']' && q + 1 < end && q[1] == close))
            q += *q == close ? 2 : 1;
        w = (struct word){*p == '\'' ? 's' : 'a', p + 1, q - p - 1};
        p = q < end ? q + 1 : end;
    } else if (in_name(*p) || *p == '@' || *p == ':' || *p == '#') { // a name, a number, or a value to be filled in
        const char *q = p + 1;
        while (q < end && in_name(*q))
            q++;
        w = (struct word){in_name(*p) && *p != '$' && !(*p >= '0' && *p <= '9') ? 'a' : 's', p, q - p};
        p = q;
    } else
        p++;
    *at = p;
    return w;
}
static int is(struct word w, const char *name) {
    return w.kind == 'a' && w.n == strlen(name) && !strncasecmp(w.p, name, w.n);
}
const char *query_asks_back(rk_str sql) {
    static const char *const names[] = {"last_insert_rowid", "changes", "total_changes"};
    const char *at = sql.ptr, *end = at + sql.len, *found = 0;
    struct word w = next(&at, end);
    if (is(w, "create")) { // inside of a trigger they speak of the trigger's own statements, and are right
        const char *t = at;
        struct word v = next(&t, end);
        if (is(v, "temp") || is(v, "temporary"))
            v = next(&t, end);
        if (is(v, "trigger"))
            return 0;
    }
    for (; w.kind; w = next(&at, end)) {
        found = 0;
        for (size_t i = 0; i < sizeof names / sizeof *names; i++)
            if (is(w, names[i]))
                found = names[i];
        if (!found)
            continue;
        const char *t = at;
        if (next(&t, end).kind != '(')
            continue;
        w = next(&t, end);
        if (w.kind == '*' || is(w, "distinct") || is(w, "all")) // SQLite takes these for "nothing" too
            w = next(&t, end);
        if (w.kind == ')')
            return found;
    }
    return 0;
}
static struct word past_explain(const char **at,
                                const char *end) { // SQLite carries out some PRAGMAs also behind EXPLAIN
    struct word w = next(at, end);
    if (is(w, "explain")) {
        w = next(at, end);
        if (is(w, "query"))
            next(at, end), w = next(at, end);
    }
    return w;
}
int query_sets(rk_str sql, char name[40]) {
    const char *at = sql.ptr, *end = at + sql.len;
    if (!is(past_explain(&at, end), "pragma"))
        return 0;
    struct word w = next(&at, end), then = next(&at, end);
    if (then.kind == '.') // main.
        w = next(&at, end), then = next(&at, end);
    if (then.kind != '=' && then.kind != '(')
        return 0;
    snprintf(name, 40, "%.*s", (int)(w.n > 39 ? 39 : w.n), w.p);
    return 1;
}
int query_is_transaction(rk_str sql) {
    static const char *const words[] = {"begin", "commit", "end", "rollback", "savepoint", "release"};
    const char *at = sql.ptr;
    struct word w = past_explain(&at, at + sql.len);
    for (size_t i = 0; i < sizeof words / sizeof *words; i++)
        if (is(w, words[i]))
            return 1;
    return 0;
}
// What a plain read may not name. SQLite takes a text for a name where it needs one, so 'temp'.a counts too; as a value
// it only costs a save.
static int is_no_plain_read(struct word w) {
    // Temporary tables end with the connection, and so with a stop. optimize() of a table for text search writes.
    static const char *const names[] = {"temp", "temporary", "sqlite_temp_master", "sqlite_temp_schema", "optimize"};
    if (w.kind != 'a' && w.kind != 's')
        return 0;
    w.kind = 'a';
    for (size_t i = 0; i < sizeof names / sizeof *names; i++)
        if (is(w, names[i]))
            return 1;
    return w.n >= 7 && !strncasecmp(w.p, "pragma_", 7); // a PRAGMA as a table: pragma_optimize writes
}
int query_only_reads(rk_str sql) {
    const char *at = sql.ptr, *end = at + sql.len;
    struct word w = next(&at, end);
    if (!is(w, "select") || w.p > sql.ptr && strchr("\"[`", w.p[-1]) || query_asks_back(sql))
        return 0;
    while ((w = next(&at, end)).kind) {
        if (w.kind == ';')
            return !next(&at, end).kind;
        if (is_no_plain_read(w))
            return 0;
    }
    return 1;
}
int query_refused(rk_str sql, const char **code, char why[400]) {
    // With these the value is a question, is kept in the database, or changes only how fast it goes.
    static const char *const fine[] = {
        "foreign_key_check", "foreign_key_list", "index_info",   "index_list",  "index_xinfo", "integrity_check",
        "quick_check",       "table_info",       "table_list",   "table_xinfo", "optimize",    "user_version",
        "application_id",    "analysis_limit",   "busy_timeout", "cache_size",  "mmap_size",   "threads"};
    char name[40];
    const char *back = query_asks_back(sql);
    if (back) {
        *code = "use_returning";
        snprintf(
            why, 400,
            "%s() does not work in a saved call: it would tell about the server's own write. Take the value from the "
            "statement itself, with RETURNING",
            back);
        return 1;
    }
    if (query_is_transaction(sql)) {
        *code = "no_transactions";
        snprintf(
            why, 400,
            "a saved call cannot begin or end transactions: each of its statements is saved in one of its own. Put "
            "what belongs together into one statement");
        return 1;
    }
    if (!query_sets(sql, name))
        return 0;
    for (size_t i = 0; i < sizeof fine / sizeof *fine; i++)
        if (!strcasecmp(name, fine[i]))
            return 0;
    *code = "no_such_setting";
    snprintf(why, 400, "PRAGMA %s cannot be set in a saved call: %s", name,
             !strcasecmp(name, "foreign_keys")
                 ? "SQLite ignores it inside a transaction, and each statement of a saved call has one. PRAGMA "
                   "foreign_keys without a value says whether they are enforced"
             : !strcasecmp(name, "defer_foreign_keys")
                 ? "it would end with this statement. Write the row that is pointed to first"
             : !strcasecmp(name, "query_only")
                 ? "the server could not save the call any more"
                 : "it belongs to the database connection, which does not outlive a stop");
    return 1;
}
