#include "query.h"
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
