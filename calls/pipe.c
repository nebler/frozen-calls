// decide.c as a program that the simulator can ask: sim/run.py --decisions build/bin/decide (sim/INTERFACE.md, "Plugging in
// a program"). Every value stays the JSON text it came as, so nothing in decide.c can depend on what is in it.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "decide.h"
// The text of the value at p, and where it ends. Trusts its input: it comes from remote.py.
static char *end_of(char *p) {
    int deep = 0;
    do {
        if (*p == '"') { for (p++; *p != '"'; p++) if (*p == '\\') p++; p++; }
        else if (*p == '{' || *p == '[') deep++, p++;
        else if (*p == '}' || *p == ']') deep--, p++;
        else if (deep) p++;
        else while (*p && !strchr(",]}\n", *p)) p++;
    } while (deep);
    return p;
}
static char *cut(char *p) { return strndup(p, end_of(p) - p); }
static char *get(char *o, const char *key) { // the value of a key of the object o, or 0 for null and for none
    size_t n = strlen(key);
    for (char *p = o + 1; *p && *p != '}';) {
        char *k = p, *v = end_of(p) + 2, *e = end_of(v); // "key": value
        if (!strncmp(k + 1, key, n) && k[n + 1] == '"') return strncmp(v, "null", 4) ? cut(v) : 0;
        p = *e == ',' ? e + 2 : e;
    }
    return 0;
}
static int64_t num(char *o, const char *key) { char *t = get(o, key); return t ? strtoll(t, 0, 10) : 0; }
static int which(char *t, const char *const *of) { int i = 0; while (strcmp(t, of[i])) i++; return i; }
static const char *const STATES[] = {"\"open\"", "\"waiting\"", "\"asking\"", "\"ended\"", "\"forgotten\"", "\"damaged\""};
static const char *const KINDS[] = {"\"accepted\"", "\"saved\"", "\"waiting\"", "\"outgoing\"", "\"incoming\"", "\"ended\"", "\"forgotten\""};
static const char *T(const char *t) { return t ? t : "null"; }
static struct change change_of(char *o) {
    return (struct change){which(get(o, "kind"), KINDS), .child = get(o, "child"), .to = get(o, "to"), .input = get(o, "input"), .value = get(o, "value"),
                           .fault = get(o, "fault"), .payload = get(o, "payload"), .wait = num(o, "wait"), .dated = get(o, "wait") != 0};
}
static void print_change(struct change *c) {
    printf("{\"kind\": %s, \"call\": %s, \"step\": %lld", KINDS[c->kind], c->call, (long long)c->step);
    if (c->kind == ACCEPTED) printf(", \"input\": %s, \"parent\": %s", T(c->input), T(c->parent));
    if (c->kind == SAVED) printf(", \"value\": %s, \"payload\": %s", T(c->value), T(c->payload));
    if (c->kind == WAIT) printf(", \"wait\": %lld, \"payload\": %s", (long long)c->wait, T(c->payload));
    if (c->kind == OUTGOING) printf(", \"child\": %s, \"to\": %s, \"input\": %s, \"payload\": %s", c->child, T(c->to), T(c->input), T(c->payload));
    if (c->kind == OUTGOING) c->dated ? printf(", \"wait\": %lld", (long long)c->wait) : printf(", \"wait\": null");
    if (c->kind == INCOMING) printf(", \"child\": %s, \"value\": %s, \"fault\": %s", c->child, T(c->value), T(c->fault));
    if (c->kind == END) printf(", \"value\": %s, \"fault\": %s", T(c->value), T(c->fault));
    if (c->successor) printf(", \"successor\": %s", c->successor);
    printf("}");
}
static void print_row(struct entry *r) {
    printf("{\"step\": %lld, \"input\": %s, \"parent\": %s, \"state\": %s, \"due\": ", (long long)r->step, T(r->input), T(r->parent), STATES[r->state]);
    r->due ? printf("%lld", (long long)r->due) : printf("null");
    printf(", \"value\": %s, \"fault\": %s, \"payload\": %s, \"runnable\": %s, \"reply\": ", T(r->value), T(r->fault), T(r->payload), r->runnable ? "true" : "false");
    r->replied ? printf("[%s, %s]", T(r->reply_value), T(r->reply_fault)) : printf("null");
    r->child ? printf(", \"child\": {\"call\": %s, \"to\": %s, \"input\": %s}}", r->child, T(r->to), T(r->child_input)) : printf(", \"child\": null}");
}
static void print_acts(struct decide *d) {
    static const char *const NAME[] = {"commit", "run", "kill", "reply", "unknown", "wake_at", "forget_at", "request", "request_done", "thanks", "refuse_row",
                                       "set_alarm", "drop_alarm", "cut_at", "reopen", "gone", "empty", "alarm_at", "asleep"};
    printf("[");
    int i = 0;
    for (struct todo *a; (a = decide_next(d)); decide_done(a)) {
        printf("%s[\"%s\"", i++ ? ", " : "", NAME[a->what]);
        long long n = a->n;
        switch (a->what) {
        case A_COMMIT: printf(", %lld, ", n), print_change(&a->c); break;
        case A_RUN: printf(", %s, %lld, ", a->call, n), print_row(a->row); break;
        case A_KILL: printf(", %s, %lld", a->call, n); break;
        case A_REPLY: printf(", %s, %s, %s, %s", a->conn, a->call, T(a->value), T(a->fault)); break;
        case A_UNKNOWN: printf(", %s, %s", a->conn, a->call); break;
        case A_WAKE_AT: printf(", %s, %lld, %lld", a->call, n, (long long)a->step); break;
        case A_FORGET_AT: case A_REFUSE_ROW: printf(", %s", a->call); break;
        case A_REQUEST: printf(", %s, %s, %s, %s", a->call, a->child, T(a->to), T(a->input)); break;
        case A_REQUEST_DONE: printf(", %s", a->child); break;
        case A_THANKS: printf(", %s, %s", a->child, T(a->to)); break;
        case A_CUT_AT: case A_ALARM_AT: printf(", %lld", n); break;
        default: break;
        }
        printf("]");
    }
    printf("]\n");
    fflush(stdout);
}
static struct decide *new_actor(char *n) {
    struct decide *d = decide_new();
    char *me = get(n, "me"), *rows = get(n, "rows");
    for (char *p = rows + 1; *p == '{';) {
        char *o = cut(p), *of = get(o, "of"), *child = get(o, "child"), *reply = get(o, "reply"), *r = get(o, "runnable");
        struct entry v = {get(o, "call"), get(o, "input"), get(o, "parent"), .value = get(o, "value"), .fault = get(o, "fault"), .payload = get(o, "payload"),
                        .step = num(o, "step"), .due = num(o, "due"), .state = which(get(o, "state"), STATES), .mine = !strcmp(of, me), .runnable = r && *r == 't'};
        if (child) v.child = get(child, "call"), v.to = get(child, "to"), v.child_input = get(child, "input");
        if (reply) {
            char *second = end_of(reply + 1) + 2;
            v.replied = true, v.reply_value = strncmp(reply + 1, "null", 4) ? cut(reply + 1) : 0, v.reply_fault = strncmp(second, "null", 4) ? cut(second) : 0;
        }
        decide_row(d, v);
        p = end_of(p);
        if (*p == ',') p += 2;
    }
    return d;
}
int main(void) {
    DAMAGED_FAULT = "\"damaged\"", CANCELLED_FAULT = "\"cancelled\"", CONFLICT_FAULT = "\"conflict\"", REFUSED_FAULT = "\"refused\"", GONE_FAULT = "\"gone\"", BUSY_FAULT = "\"busy\"", DEADLINE_FAULT = "\"deadline\"";
    decide_always_alarm = getenv("LIKE_THE_REFERENCE") != 0;
    decide_most = getenv("MOST") ? atoll(getenv("MOST")) : 1000;
    static struct decide *actors[1 << 20];
    char *line = 0;
    size_t cap = 0;
    while (getline(&line, &cap, stdin) > 0) {
        struct decide **d = &actors[num(line, "actor") & 0xfffff];
        char *n = get(line, "new"), *e = get(line, "event"), *call = get(line, "call"), *conn = get(line, "conn");
#define IS(x) !strcmp(e, "\"" x "\"")
        if (n) *d = new_actor(n);
        else if (IS("opened")) on_opened(*d);
        else if (IS("ask")) on_ask(*d, conn, call, get(line, "input"), get(line, "parent"));
        else if (IS("cancel")) on_cancel(*d, conn, call);
        else if (IS("again")) on_again(*d, conn, call, get(line, "successor"));
        else if (IS("alarm_set")) on_alarm_set(*d);
        else if (IS("effect")) on_effect(*d, call, num(line, "run"), change_of(get(line, "op")));
        else if (IS("committed")) on_committed(*d, num(line, "ticket"), num(line, "due"));
        else if (IS("fenced")) on_fenced(*d, num(line, "ticket"));
        else if (IS("unknown")) on_unknown(*d, num(line, "ticket"));
        else if (IS("due")) on_due(*d, call, num(line, "step"));
        else if (IS("rest")) on_rest(*d, num(line, "now"));
        else if (IS("left")) on_left(*d, conn, call);
        else if (IS("answer")) on_answer(*d, call, get(line, "child"), get(line, "value"), get(line, "fault"));
        else if (IS("thanks")) on_thanks(*d, call);
        else if (IS("forget")) on_forget(*d, call);
        else if (IS("image_back")) on_image_back(*d, call);
        else if (IS("drain")) on_drain(*d, num(line, "limit"));
        else if (IS("cut")) on_cut(*d);
        else return fprintf(stderr, "unknown event %s\n", e), 1;
        print_acts(*d);
    }
}
