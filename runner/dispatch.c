#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "admin.h"
#include "ahead.h"
#include "answer.h"
#include "clock.h"
#include "dispatch.h"
#include "effect.h"
#include "http.h"
#include "images.h"
#include "life.h"
#include "plan.h"
#include "query.h"
#include "queue.h"
#include "settings.h"
#include "store.h"
#include "../calls/calls.h"
#include "../calls/letter.h"
#include "../calls/watching.h"
struct type types[MAX_TYPES];
int ntypes;
#define BAD_ERROR "the call failed, and Rivet does not accept the text of its error"
static void tell_error(struct call *k, rk_str g, rk_str c, rk_str m) {
    // Refused, the request would stay open and nobody would ever answer it.
    if (k->reply && rk_reply_error(rt, k->reply, g, c, m, (rk_str){0}, 0) == RK_STATUS_INVALID_ARG)
        rk_reply_error(rt, k->reply, S("wall"), S("bad_error"), S(BAD_ERROR), (rk_str){0}, 0);
    k->reply = 0;
}
static void submit(struct call *k, enum place p);
static void wait_until(struct call *k, u when, int again);
static int can_wake(struct actor *a);
static void ask_wake_up(struct call *k);
// The call has its outcome, in `pend`. Whoever waits hears it once it is recorded.
static void tell_outcome(struct call *k) {
    if (k->failed) {
        struct rd r = {k->pend.p, 0, k->pend.n};
        rk_str g = rt_(&r), c = rt_(&r), m = rt_(&r);
        tell_error(k, g, c, m);
    } else if (k->reply)
        rk_reply_bytes(rt, k->reply, (rk_bytes){(const uint8_t *)k->pend.p, k->pend.n}, 0);
    if (k->ender)
        admin_ended(k->ender, "ended"), k->ender = 0;
    count.done++;
    calls_clean(k->a);
    drop(k);
}
// Its end was committed together with its last write. The caller hears it when the waits after that are over.
static void ended(struct call *k) {
    struct buf b = k->pend;
    k->pend = k->end;
    k->end = b;
    k->saved = 0;
    wall_drop(&k->c);
    if (k->end_wait)
        wait_until(k, wallclock() + k->end_wait, 0);
    else
        tell_outcome(k);
}
static void conclude(struct call *k) {
    wall_drop(&k->c);
    if (k->kept)
        calls_over(k);
    else if (k->saved)
        submit(k, AT_RECORD);
    else // nothing was ever written for it
        tell_outcome(k);
}
static void keep_error(struct call *k, rk_str g, rk_str c, rk_str m) {
    struct buf b = {0}; // the texts may lie in the computer's box
    utf8_txt(&b, g);    // here and nowhere later, so that the same is saved and told
    utf8_txt(&b, c);
    utf8_txt(&b, m);
    free(k->pend.p);
    k->pend = b;
    k->failed = 1;
}
static void fail(struct call *k, rk_str g, rk_str c, rk_str m) {
    keep_error(k, g, c, m);
    conclude(k);
}
// The same for one that did not end by itself.
static void crash(struct call *k, const char *g, const char *c, const char *m) {
    k->crashed = 1;
    fail(k, S(g), S(c), S(m));
}
void end_large(struct call *k, size_t size) {
    if (!k->kept) // calls.c says it with the number
        fprintf(stderr, "one: call %llu ends: %s\n", k->id, large_said(size));
    crash(k, "wall", LARGE, large_said(size));
}
static void step(struct call *k, enum event e, const rk_completion *c);
// Why the engine does not want this server. An address can hold a password: `http://name:password@host`.
static void print_reason(const rk_completion *c) {
    fprintf(stderr, "one: Rivet ended this server: status %d", (int)c->status);
    if (c->error) {
        rk_str g = rk_error_group(c->error), d = rk_error_code(c->error), m = rk_error_message(c->error),
               why = rk_error_metadata_json(c->error);
        fprintf(stderr, ", %.*s.%.*s: %.*s ", (int)g.len, g.ptr, (int)d.len, d.ptr, (int)m.len, m.ptr);
        for (size_t i = 0; i < why.len; i++) {
            fputc(why.ptr[i], stderr);
            if (i < 2 || memcmp(why.ptr + i - 2, "://", 3))
                continue;
            size_t end = i + 1;
            while (end < why.len && !strchr("@/ \"\\", why.ptr[end]))
                end++;
            if (end < why.len && why.ptr[end] == '@')
                fputs("...", stderr), i = end - 1;
        }
    }
    fputc('\n', stderr);
}
static void beat_step(struct call *k, enum event e, const rk_completion *c);
static void read_failed(struct call *k);
static int sets_job(enum place p) {
    return p == AT_WAKE_UP || p == AT_WAKE_UP_AGAIN || p == AT_SLOWER || p == AT_NO_WAKE_UP || p == AT_BEAT;
}
// Rivet lets 128 requests of an actor wait and refuses the next (docs/many-calls.md). Its transactions run one at a
// time, so more of them waiting there gains nothing: the other half is left for the job, the table of calls and Rivet
// itself.
enum { MOST_ASKING = 64 };
// Whether a request at this place is one of them. Inside a transaction they are not.
static int asks(struct call *k, enum place p) {
    return !k->tx && (p == AT_DIRECT || p == AT_READ || p == AT_BEGIN || p == AT_SAVE_REFUSED || p == AT_SAVE_WAIT ||
                      p == AT_SAVE_SEND || p == AT_READ_BACK || p == AT_RECORD);
}
static void job_unchanged(void) {
    fprintf(stderr, "one: the repeating job could not be changed, or nobody knows whether it was\n");
}
// Sends the request of a place. One that is refused at once is an event like any other.
static void submit(struct call *k, enum place p) {
    struct actor *a = k->a;
    k->at = p;
    frozen(k, 1);
    if (sets_job(p) && a->setting) {
        k->in_line = 1;
        return;
    }
    int one = asks(k, p);
    if (one && a->asking >= MOST_ASKING) {
        hold_back(k);
        return;
    }
    enum event e = store_send(k, p);
    if (e == EV_DONE) {
        k->sent = 1;
        k->asking = one;
        a->asking += one;
        if (sets_job(p))
            a->setting = k;
        return;
    }
    if (sets_job(p))
        job_unchanged();
    if (k->beat)
        beat_step(k, e == EV_NEVER ? EV_BROKEN : e, 0);
    else if (p == AT_READ && e == EV_BROKEN)
        read_failed(k);
    else
        step(k, e, 0);
}
// The next change of the job, when the one before is answered. Its period is computed only now.
static void next_in_line(struct actor *a) {
    struct call *k = a->all;
    while (k && !k->in_line)
        k = k->sister;
    if (!k || a->setting)
        return;
    k->in_line = 0;
    if (k->beat && a->wake_up != THERE)
        beat_step(k, EV_NO_ROW, 0); // no call is open any more: the job is right, or gone
    else if (k->at == AT_WAKE_UP_AGAIN && can_wake(a)) {
        k->at = AT_ALARM_STORED; // another call has done it
        step(k, EV_DONE, 0);
    } else if (k->at == AT_WAKE_UP_AGAIN && a->wake_up == THERE)
        submit(k, AT_ALARM_STORED);
    else
        submit(k, k->at);
    next_in_line(a);
}
static void wait_until(struct call *k, u when, int again) {
    k->wake = when;
    k->again = again;
    frozen(k, 1);
    later(k);
}
// The call waits for its time, and its row says all about it.
static void rest(struct call *k) {
    rests(k, 1);
    wait_until(k, k->due, 0);
}
// The actor has to leave this server. Its calls go on wherever it starts next, from their rows.
static void hand_on(struct call *k) {
    count.handed_on++;
    tell_error(k, S("wall"), S("unknown"), S("this server is stopping: the call goes on on another one"));
    drop(k);
}
static void send_out(struct call *k);
// Calls that are not done in time are handed on between two steps, when the storage owes them no answer.
static int too_late(struct call *k) {
    if (!k->a->leaving || now() - k->a->leaving < set.finish_ns || !k->saved || k->sent || k->tx || k->http)
        return 0;
    hand_on(k);
    return 1;
}
// Whether staying is worth it for a call that only waits: it can go on here before the time is up.
static int soon(struct actor *a) {
    u left = now() - a->leaving, end = left < set.finish_ns ? wallclock() + set.finish_ns - left : 0;
    for (struct call *k = a->all; k; k = k->sister)
        if (k->due < end && !k->in_turn)
            return 1;
    return 0;
}
// ---- actors whose actions take turns (one_at_a_time)
// A call has its turn from its first step to its end, also while it waits for a time or goes on after a start. All that
// is open in the actor's database counts, so a saved call that cannot go on here holds the others back too: they would
// see its half of the work.
int turn_free(struct actor *a) {
    return !a->inside && !a->waiting && !a->was && !calls_busy(a);
}
u came_now(struct actor *a) {
    u t = wallclock();
    return a->came = t > a->came ? t : a->came + 1;
}
static void has_turn(struct call *k) {
    k->has_turn = k->a->t->turns;
    k->a->inside += k->has_turn;
}
static void not_started(struct call *k) {
    tell_error(k, S("wall"), S("not_started"), S("this server is stopping, and the call had not had its turn: nothing of it was run; call again"));
    drop(k);
}
static int nobody_waits(struct call *k) { // Rivet has told its caller that its time is over
    bool gone = false;
    return k->cancel && !rk_cancel_token_is_cancelled(rt, k->cancel, &gone, 0) && gone;
}
static void next_turn(struct actor *a) {
    while (!a->ended && !a->stopping && turn_free(a)) {
        struct call *k = a->turn_first;
        u theirs = calls_turn(a);
        if (!k && theirs == ~0ull)
            return;
        if (!k || theirs < k->came) {
            calls_take_turn(a);
            continue;
        }
        turn_leave(k);
        frozen(k, 0);
        if (nobody_waits(k)) {
            not_started(k);
            continue;
        }
        has_turn(k);
        if (set.durable && !can_wake(a))
            ask_wake_up(k);
        else
            ready(k);
    }
}
// The actor leaves. Those in the line stay for as long as those before them can still end here.
static void turns_leave(struct actor *a) {
    int all = a->inside, rest = a->resting;
    if (now() - a->leaving < set.finish_ns && !calls_busy(a) && !a->waiting && (rest < all || !all || soon(a)))
        return;
    while (a->turn_first)
        not_started(a->turn_first);
}
// After any work on an actor. When it has to leave and all its calls wait for longer than they may stay, it goes at
// once.
void settled(struct actor *a) {
    int turns = a->t && a->t->turns, calls;
    do { // the line may have been all that kept it here
        calls = a->calls;
        if (a->leaving && !a->ended)
            calls_leave(a), watching_leave(a);
        if (a->leaving && a->turn_first)
            turns_leave(a);
        if (turns)
            next_turn(a);
    } while (turns && a->leaving && a->calls < calls);
    if (a->leaving && a->resting == a->calls && !soon(a))
        for (struct call *k = a->all, *n; k; k = n) {
            n = k->sister;
            hand_on(k);
        }
    a->busy--;
    actor_gone(a);
}
// A clock for one call that never goes back, wherever the call goes on. Between servers it is as good as their times of
// day; on one server it follows the clock that nobody sets.
static u own_clock(struct call *k) {
    u up = now(), day = wallclock();
    u passed = k->clock_up ? up - k->clock_up : day > k->clock_at ? day - k->clock_at : 0;
    k->clock = k->clock ? k->clock + passed : up;
    k->clock_up = up;
    k->clock_at = day;
    return k->clock;
}
// What the author of a program hears who reaches for something of Rivet's kit that is not here (runner/README.md, "What
// a program can reach"). 0: nobody knows this door.
static const char *not_offered(u door) {
    switch (door) {
    case 6: // list, current, send, disconnect
    case 7:
    case 8:
    case 9:
        return "the actor's connections are not offered here (Connections, Conn). Events.broadcast reaches every "
               "client";
    case 11: // list, cancel, repeating, stop
    case 12:
    case 13:
    case 14:
        return "planned calls cannot be listed, cancelled or stopped from a program (Schedule)";
    case 18:
        return "Context.destroy is not offered here: an actor cannot delete itself";
    case 17: // sleep, keep_awake, allow_sleep
    case 19:
    case 20:
        return "Context.sleep, keep_awake and allow_sleep are not offered here: the server decides when an actor "
               "sleeps";
    }
    return 0;
}
// Whether the call may go on after this statement without a save: it only reads, and a server that takes the call up
// can read again, because nobody has heard of the first answer (docs/skip-reads.md).
static int skips_save(struct call *k) {
    struct rd r = {k->c.box, 8, k->c.len};
    u step = 0;
    if (!set.skip_reads || k->a->leaving || !k->kept && !k->saved || !query_only_reads(rt_(&r)))
        return 0;
    if (k->kept)
        calls_step(k, &step);
    if (step != k->read_step)
        k->read_step = step, k->reads = 0;
    if (!k->reads)
        k->read_since = now();
    if (k->reads >= MOST_READS || now() - k->read_since >= READS_NS)
        return 0;
    k->reads++;
    return 1;
}
// The storage did not answer a read. What the call has saved is still right, so it goes on from there.
static void read_failed(struct call *k) {
    if (k->kept)
        calls_broken(k);
    else
        step(k, EV_BROKEN, 0);
}
// The requests after which a computer stays in the machine, a bit for each: the clocks, Context.info, events and
// statements. It goes on there if nobody else has run until its answer comes. `frozen` writes its memory down,
// `displace` only then.
enum { STAYS = 1u << 16 | 1u << 21 | 1u << 22 | 1u << 23 | 1u << 25 | 1u << 26 };
enum served { ANSWERED, WAITING }; // WAITING: something else goes on with this call, or it is over
static enum served serve(struct call *k) {
    struct rd r = {k->c.box, 0, k->c.len};
    u op = rn(&r), ctx = k->inv ? k->inv : k->a->h;
    const char *why;
    rk_error *e = 0;
    ans.n = 0;
    num(&ans, 0);
    switch (op) {
    case 26:
        if (skips_save(k)) {
            if (k->a->asking >= MOST_ASKING) {
                submit(k, AT_READ);
                return WAITING;
            }
            enum event sent = send_statement(k);
            if (sent == EV_WRONG) // answered here: an actor that repeats it must not make this stack grow
                return ANSWERED;
            k->at = AT_READ;
            frozen(k, 1);
            if (sent == EV_DONE)
                k->sent = k->asking = 1, k->a->asking++;
            else
                read_failed(k);
        } else if (k->kept) {
            frozen(k, 1);
            calls_write(k);
        } else if (k->id)
            submit(k, AT_BEGIN);
        else if (k->a->asking >= MOST_ASKING)
            submit(k, AT_DIRECT);
        else if (send_statement(k)) // answered here: an actor that repeats it must not make this stack grow
            return ANSWERED;
        else {
            k->at = AT_DIRECT;
            k->sent = k->asking = 1;
            k->a->asking++;
            lingers(k);
        }
        return WAITING;
    case 25: {
        rk_str n = rt_(&r), d = rt_(&r);
        if (k->kept && set.effects) { // saved with a number first (calls/other.h)
            frozen(k, 1);
            const char *bad = calls_event(k, n, d);
            if (!bad)
                return WAITING;
            deny(S("wall"), S("bad_event"), (rk_str){bad, strlen(bad)});
            return ANSWERED;
        }
        if (set.effects && k->id && !k->kept) {
            if (effect_make(k, n, d)) {
                submit(k, AT_SAVE_SEND);
                return WAITING;
            }
            deny(S("wall"), S("bad_event"), S("the arguments of an event have to be a CBOR array of a known length"));
            return ANSWERED;
        }
        rk_status s = rk_actor_ctx_broadcast(rt, ctx, n, (rk_bytes){(const uint8_t *)d.ptr, d.len}, &e);
        if (s)
            deny_with(e);
        return ANSWERED;
    }
    case 27: {
        u ns = rn(&r);
        if (ns > set.max_wait_ns) { // an actor cannot see that a wait failed, so the call may not go on
            fail(k, S("wall"), S("wait_too_long"), S("a single wait is longer than this server allows"));
            return WAITING;
        }
        k->due = wallclock() + ns;
        if (k->kept && ns > SHORT_WAIT) {
            frozen(k, 1);
            calls_wait(k);
        } else if (k->id && ns > SHORT_WAIT)
            submit(k, AT_SAVE_WAIT);
        else
            wait_until(k, k->due, 0);
        return WAITING;
    }
    case 28: { // another actor (calls/other.h)
        const char *bad = !k->kept    ? "only a call with a number of its caller can ask another actor"
                          : !set.asks ? "this server does not ask other actors (FROZEN_ASKS)"
                                      : 0;
        if (!bad) {
            frozen(k, 1);
            bad = calls_ask(k, (rk_str){r.p + r.at, r.n - r.at});
        }
        if (!bad)
            return WAITING;
        deny(S("wall"), S("not_offered"), S(bad));
        return ANSWERED;
    }
    case HTTP_OP: { // outbound HTTP (http.h)
        if (!set.http) {
            deny(S("wall"), S("not_offered"), S("outbound HTTP requests are not offered here (FROZEN_HTTP=1)"));
            return ANSWERED;
        }
        const char *code = "bad_http";
        const char *bad = http_make(k, (rk_str){r.p + r.at, r.n - r.at}, &code);
        if (bad) {
            deny(S("wall"), (rk_str){code, strlen(code)}, (rk_str){bad, strlen(bad)});
            return ANSWERED;
        }
        if (k->id && !k->kept)
            submit(k, AT_SAVE_SEND);
        else {
            frozen(k, 1);
            send_out(k);
        }
        return WAITING;
    }
    case PLAN:
        if (set.plans && k->kept) { // an open call of the table has its job
            frozen(k, 1);
            calls_write(k);
            return WAITING;
        }
        if (set.plans && k->id) {
            // A row that waits must have a job that is sure. A new call has one; one that goes on after a start may not
            // yet.
            k->planning = !can_wake(k->a);
            if (k->planning) {
                frozen(k, 1);
                ask_wake_up(k);
            } else
                submit(k, AT_BEGIN);
            return WAITING;
        }
        why = set.plans ? "only a saved call or one with a number can plan another: this one is neither"
                        : "this server does not plan calls: it was started without FROZEN_PLANS=1";
        deny(S("wall"), S("no_plans"), S(why));
        return ANSWERED;
    case 22:
        num(&ans, wallclock());
        return ANSWERED;
    case 16: // Context.info. The same on every server, so nothing about it is saved
        raw(&ans, k->a->info.p, k->a->info.n);
        return ANSWERED;
    case 23:
        num(&ans, own_clock(k));
        return ANSWERED;
    case 21:
        num(&ans, 0);
        return ANSWERED;
    case 2:
    case 3:
    case 4: // rivet.transaction() { ... } begins, commits or rolls back
        deny(
            S("wall"), S("no_transactions"),
            S("rivet.transaction does not work here: the server carries out each statement by itself. Put what belongs "
              "together into one statement, with RETURNING for its result, or write statements that each leave the "
              "data right, because the call can end between two of them"));
        return ANSWERED;
    default:
        why = not_offered(op);
        deny(S("wall"), why ? S("not_offered") : S("no_such_door"),
             why ? S(why) : S("the program asked for something that this server does not know"));
        return ANSWERED;
    }
}
// The machine under the computer failed. What the call has saved is still right, so it goes on from there. When that
// fails again and again, `next_step` gives up as it does for the storage: the call stays saved.
static void broken(struct call *k) {
    fprintf(stderr, "one: a computer failed (%d); its call is %s\n", k->c.why, k->saved ? "continued" : "refused");
    if (k->saved) {
        k->at = AT_READ_BACK;
        step(k, EV_BROKEN, 0);
        return;
    }
    if (k->id)
        tell_error(k, S("wall"), S("not_saved"), S("the call's computer failed: nothing of it was written"));
    else // without saving nobody knows what it wrote
        tell_error(k, S("wall"), S("unknown"), S("the call's computer failed: some of it may have been written"));
    drop(k);
}
// What Blood says of a trap: its kind, the function and the line. The bytes come from the computer, so only letters that
// harm no terminal are taken. It never goes to the caller: a program's text can hold data.
static void keep_reason(struct call *k) {
    k->why.n = 0;
    if (k->c.len > 6 && !memcmp(k->c.box, "trap: ", 6))
        for (uint32_t i = 6; i < k->c.len; i++)
            raw(&k->why, k->c.box[i] >= ' ' && k->c.box[i] <= '~' ? k->c.box + i : "?", 1);
    if (k->why.n && k->kept) // its record is what callers get, so there only the log has it
        calls_said(k, (rk_str){k->why.p, k->why.n});
}
void go(struct call *k, const char *in, size_t n) {
    k->at = AT_COMPUTE;
    k->c.frames = set.frames && (k->id || k->kept);
    k->c.at_once = STAYS;
    frozen(k, 0);
    displace();
    rests(k, 0);
    for (int asked = 1;; asked++) {
        u t = now();
        wall_step(&k->c, in, n);
        count.busy_ns += now() - t;
        count.slices++;
        if ((k->c.state == W_PREEMPTED || k->c.state == W_DOOR) && k->c.cpu > set.cpu_ns) {
            wall_leave();
            count.crashed++;
            crash(k, "user", "actor_crashed", "the call used up its computing time");
            return;
        }
        if (k->c.state == W_PREEMPTED) {
            frozen(k, 1);
            ready(k);
            return;
        }
        if (k->c.state == W_DOOR) {
            if (serve(k) == WAITING)
                return;
            if (asked == 64) { // many small requests are work for the server too: others first
                k->pend.n = 0;
                raw(&k->pend, ans.p, ans.n);
                wall_leave();
                frozen(k, 1);
                ready(k);
                return;
            }
            in = ans.p;
            n = ans.n;
            continue;
        }
        if (k->c.state == W_BROKEN) {
            if (k->kept)
                calls_broken(k);
            else
                broken(k);
            return;
        }
        if (k->c.state == W_CRASHED) {
            if (k->c.why == WHY_OTHER_FRAME &&
                k->saved) { // nothing is wrong with the call: the program that knows it is missing
                count.refused++;
                fprintf(stderr, "one: refused a saved call: other_layout (number %llu)\n", k->id);
                leaves(k->a, k->id, 0);
                tell_error(k, S("wall"), S("unknown"),
                           S("this server cannot go on with the call: it may still finish"));
                drop(k);
                return;
            }
            count.crashed++;
            if (k->c.why == WHY_NO_MEMORY)
                crash(k, "wall", "out_of_memory", "the actor needed more memory than its computer has");
            else if (k->c.why == WHY_BAD_FRAME || k->c.why == WHY_OTHER_FRAME)
                crash(k, "wall", "damaged", "frame");
            else {
                if (set.crashed)
                    keep_reason(k);
                crash(k, "user", "actor_crashed", "the actor crashed in its own computer");
            }
            return;
        }
        if (k->c.state == W_TOO_LARGE || k->c.len < 8) { // every answer starts with a number
            fail(k, S("wall"), S("too_large"), S("an answer can have at most 65472 bytes"));
            return;
        }
        struct rd r = {k->c.box, 0, k->c.len};
        if (rn(&r)) {
            rk_str g = rt_(&r), c = rt_(&r), m = rt_(&r);
            fail(k, g, c, m);
            return;
        }
        rk_str o = rt_(&r);
        k->pend.n = 0;
        raw(&k->pend, o.ptr, o.len);
        conclude(k);
        return;
    }
}
const char *end_saved(struct actor *a, u id, u due, struct ask *ender) {
    if (!a->up || a->was || a->leaving || a->stopping || a->ended) // its rows are being read, or it goes
        return "busy";
    struct call *k = 0;
    for (struct call *i = a->all, *n; i && !k; i = n) {
        n = i->sister;
        if (i->small && i->due != due)
            continue;
        int packed = i->small != 0; // then so is its number
        if (packed)
            i = not_later(i);
        if (i->id == id)
            k = i;
        if (i->id == id && i->resting && i->due == due)
            break;
        if (packed)
            later(i);
        if (k) // it computes, or a request of it is on its way: it is not as it was shown any more
            return "busy";
    }
    if (k && k->slot)
        k = not_later(k);
    if (k)
        rests(k, 0);
    else { // nobody has it here. It is gone from this list first, or it could be read again and go on
        for (int i = 0; i < a->waiting; i++)
            if (a->left[i].id == id)
                a->left[i--] = a->left[--a->waiting];
        k = newcall(a, 0);
        k->id = id;
        k->saved = 1;
    }
    k->ender = ender;
    fprintf(stderr, "one: an operator ends saved call %llu\n", id);
    fail(k, S("wall"), S("ended_by_operator"), S("an operator ended this call; its earlier writes stay"));
    return 0;
}
static void migrate(struct call *k) {
    if (k->mig < k->a->t->nmig) {
        rk_error *e = 0;
        if (rk_sql_execute(rt, k->a->h, k->a->t->mig[k->mig], 0, 0, (u)k, &e)) {
            deny_with(e);
            fail(k, S("sql"), S("migration"), S("a migration failed"));
        } else
            k->sent = 1;
    } else {
        rk_reply_unit(rt, k->reply, 0);
        drop(k);
    }
}
static void answer(struct call *k) {
    if (too_late(k))
        return;
    struct buf b = k->pend; // `pend` is used again before the computer has read all of this
    k->pend = (struct buf){0};
    go(k, b.p, b.n);
    free(b.p);
}
static void http_done(struct call *k, int ok, long status, const char *body, size_t body_n, const char *hdrs,
                      size_t hdrs_n, const char *err) {
    struct actor *a = k->a;
    a->busy++;
    k->sending = 0;
    k->pend.n = 0;
    if (k->dead || a->ended) {
        settled(a);
        return;
    }
    ans.n = 0;
    if (!ok) {
        if (err && !strcmp(err, "too_large"))
            deny(S("wall"), S("too_large"), S("the HTTP response has more than 65472 bytes"));
        else {
            const char *m = err ? err : "HTTP request failed";
            deny(S("wall"), S("http_failed"), (rk_str){m, strlen(m)});
        }
    } else {
        num(&ans, 0);
        num(&ans, (u)status);
        txt(&ans, body, body_n);
        if (ans.n + hdrs_n <= WALL_BOX)
            raw(&ans, hdrs, hdrs_n);
        else if (ans.n + 8 <= WALL_BOX)
            num(&ans, 0); // drop response headers if body alone fits in WALL_BOX
        else {
            ans.n = 0;
            deny(S("wall"), S("too_large"), S("the HTTP response has more than 65472 bytes"));
        }
    }
    if (!too_late(k))
        go(k, ans.p, ans.n);
    settled(a);
}
// The request is saved, so it may leave. If this server dies before the next save, the call sends it again.
static void send_out(struct call *k) {
    k->sending = 1;
    if (too_late(k)) // not sent yet: that is up to the next server
        return;
    if (k->pend.n >= 8 && *(u *)k->pend.p == HTTP_OP) {
        http_send(k, http_done);
        return;
    }
    effect_send(k);
    k->sending = 0;
    k->pend.n = 0;
    go(k, ans.p, ans.n);
}
static void go_on(struct call *k) {
    if (k->sending)
        send_out(k);
    else if (k->pend.n)
        answer(k);
    else
        rest(k);
}
// One page of saved calls. They are held until all pages are there and the actor has started. Returns 1 at the last.
static int hold_page(struct actor *a, const rk_sql_result *q) {
    for (size_t i = 0; i < q->row_count; i++) {
        const rk_sql_value *v = q->cells + i * q->column_count;
        a->last = v[0].integer;
        if (a->up) { // read once more: only those that were left are nobody's, the others run here or have ended
            while (a->at < a->nwas && a->was[a->at].id < a->last)
                a->at++;
            if (a->at == a->nwas || a->was[a->at].id != a->last)
                continue;
        }
        struct call *k = newcall(a, 0);
        const char *why = from_row(k, v);
        if (why && row_stays(why)) {
            drop(k);
            continue;
        }
        if (why) { // nobody can continue it: it ends as a failure, and what it wrote stays
            k->id = v[0].integer;
            k->saved = 1;
            k->crashed = 1;
            keep_error(k, S("wall"), S("damaged"), S(why));
        }
        k->held = 1;
        has_turn(k);
        frozen(k, 1);
    }
    return q->row_count < set.page;
}
// Whether an image has arrived that a call of this actor was left for.
static int arrived(struct actor *a) {
    images_look_again();
    for (int i = 0; i < a->waiting; i++)
        if (a->left[i].image && images_get(a->left[i].image))
            return 1;
    return 0;
}
static int by_id(const void *x, const void *y) {
    u a = ((const struct left *)x)->id, b = ((const struct left *)y)->id;
    return a < b ? -1 : a > b;
}
// Reads the saved calls once more and continues those that were left before and can go on now.
static void read_again(struct actor *a) {
    a->was = a->left, a->nwas = a->waiting, a->at = 0;
    a->left = 0, a->waiting = a->room = 0;
    qsort(a->was, a->nwas, sizeof *a->was, by_id);
    a->last = 0;
    submit(newcall(a, 0), AT_LOAD);
}
static void beat_over(struct call *k) {
    k->a->beats = 0;
    k->beat = 0;
    if (k->reply) // a start
        submit(k, AT_WAKE_UP);
    else
        drop(k);
}
// While a call is open the job keeps its usual period, and an actor that dies or sleeps now would be started for a call
// that waits only at the next beat. So the next beat moves to the earliest of them, if that is sooner.
// With `start` it is the first thing a start asks, and the start goes on after it: setting the job without knowing them
// could push it past one that is due.
static void beat(struct actor *a, u start) {
    if (!start && (a->ended || a->stopping || a->leaving))
        return;
    if (a->beats) {
        a->beat_more = 1;
        return;
    }
    struct call *k = newcall(a, start);
    k->beat = 1;
    a->beats = 1;
    submit(k, AT_EARLIEST);
}
static void beat_step(struct call *k, enum event e, const rk_completion *c) {
    struct actor *a = k->a;
    int asked = k->at == AT_EARLIEST, old = 0;
    if (asked && e == EV_DONE) {
        e = plan_earliest_is(k, c);
        old = e == EV_BROKEN;
        if (e == EV_DONE)
            a->plans = 1;
    }
    if (k->reply) { // a start does not wait for it: it asks once more when it is ready
        a->beat_more |= e == EV_BROKEN;
        beat_over(k);
    } else if (a->ended || a->stopping || a->leaving)
        beat_over(k);
    else if (old)
        submit(k, AT_EARLIEST);
    else if (e == EV_BROKEN && ++k->failures < MAX_FAILURES)
        wait_until(k, wallclock() + (25ull << k->failures) * 1000000, 1);
    else if (e == EV_BROKEN) {
        fprintf(stderr, "one: the repeating job stays as it was: a call that waits for its time may start late\n");
        beat_over(k);
    } else if (asked && e == EV_DONE && a->wake_up == THERE && plan_beat(a) < set.wake_ms)
        submit(k, AT_BEAT);
    else if (a->beat_more) {
        a->beat_more = k->failures = 0;
        submit(k, AT_EARLIEST);
    } else
        beat_over(k);
}
void planned_now(struct call *k) {
    if (plan_saved(k))
        beat(k->a, 0);
}
// The computers that were frozen when this actor last ran, continued where they were.
void started(struct actor *a) {
    a->up = 1;
    if (a->beat_more) {
        a->beat_more = 0;
        beat(a, 0);
    }
    for (struct call *k = a->all, *n; k; k = n) {
        n = k->sister;
        if (!k->held)
            continue;
        k->held = 0;
        rk_actor_ctx_keep_awake_begin(rt, a->h, &k->awake, 0);
        if (k->failed) {
            conclude(k);
            continue;
        }
        count.resumed++;
        go_on(k);
    }
}
// Whether something outside this server will start the actor again if the server dies now. The job is in the actor's
// database, but its alarm goes to the engine by itself, a little later. At a start nobody can wait for that: the alarm
// leaves only when the start is answered.
static int can_wake(struct actor *a) {
    return a->wake_up == THERE && (a->alarm_stored || !set.alarm_stored);
}
// Makes sure of it, for a call that may not start before.
static void ask_wake_up(struct call *k) {
    if (k->a->wake_up == THERE)
        submit(k, AT_ALARM_STORED);
    else if (k->a->wake_up == REMOVED)
        submit(k, AT_WAKE_UP_AGAIN);
    else
        k->at = AT_WAKE_UP_AGAIN; // sent when the old one is gone
}
// One thing happened to a call that waited for the storage. next_step decides; this carries it out.
static void step(struct call *k, enum event e, const rk_completion *c) {
    if (k->ends && (k->at == AT_SAVE && e != EV_DONE || k->at == AT_COMMIT && e == EV_WRONG)) {
        // not in a commit that may have happened
        if (k->ends == RESTS) // it does not wait: a server that finds its next row is not to come only then
            k->due = wallclock();
        k->ends = 0;
        ahead_drop(k);
    }
    // Read back, a row says by itself whether the call waits. Without one it counts what was saved before.
    int rested = k->ends == RESTS;
    struct next x = next_step(k->at, e, k->failures, rested && k->at != AT_COMMIT || !k->ends ? k->saved : k->ends);
    struct actor *a = k->a;
    if (e == EV_DONE &&
        (k->at == AT_COMMIT || k->at == AT_SAVE_REFUSED || k->at == AT_SAVE_WAIT || k->at == AT_SAVE_SEND))
        k->saved = 1, k->reads = 0;
    // After a commit in doubt it is planned, or will be again. With the end in that commit there is no row to read.
    if (e == EV_DONE && (k->at == AT_COMMIT || k->at == AT_READ_BACK) || k->at == AT_READ_BACK && x.act == DO_END)
        planned_now(k);
    int over = e == EV_DONE && (k->at == AT_COMMIT || k->at == AT_UNDO);
    if (k->tx && (x.act != DO_SEND || x.place < AT_BEGIN || x.place > AT_COMMIT)) { // the transaction is left
        if (!over)
            rk_sql_tx_rollback(rt, k->tx, 0, 0);
        rk_sql_tx_release(rt, k->tx, 0);
        k->tx = 0;
    }
    k->failures = x.failures;
    if (e == EV_DONE && (k->at == AT_WAKE_UP || k->at == AT_WAKE_UP_AGAIN))
        a->wake_up = THERE, a->alarm_stored = 0;
    if (e == EV_DONE && k->at == AT_WAKE_UP_AGAIN && a->plans) // the one known may have started since
        beat(a, 0);
    if (e == EV_DONE && k->at == AT_ALARM_STORED)
        a->alarm_stored = 1;
    if (e == EV_DONE && k->at == AT_WAKE_UP_AGAIN && !can_wake(a)) { // this call waits a little longer
        submit(k, AT_ALARM_STORED);
        return;
    }
    switch (x.act) {
    case DO_SEND:
        k->at = x.place;
        if (x.pause_ms)
            wait_until(k, wallclock() + x.pause_ms * 1000000ull, 1);
        else
            submit(k, x.place);
        return;
    case DO_ANSWER:
        if (k->job) {
            drop(k);
            calls_job(a, 1);
        } else if (k->planning) {
            k->planning = 0;
            submit(k, AT_BEGIN);
        } else
            answer(k);
        return;
    case DO_SEND_OUT:
        send_out(k);
        return;
    case DO_SLEEP:
        if (rested)
            ahead_joined(k);
        rest(k);
        return;
    case DO_CONTINUE:
        go_on(k);
        return;
    case DO_START:
        if (!hold_page(a, ((const rk_op_result *)c->payload)->sql)) {
            submit(k, AT_LOAD);
            return;
        }
        if (a->up) { // read once more
            free(a->was);
            a->was = 0;
            started(a);
        } else
            calls_opening(a, k->reply);
        drop(k);
        return;
    case DO_FORGET: // removed, slower or as it was, which may be slower too: the next call sets its usual period before
                    // it starts
        a->wake_up = REMOVED;
        if (k->reply)
            rk_reply_unit(rt, k->reply, 0);
        for (struct call *i = a->all, *n; i; i = n) { // calls that came in the meantime
            n = i->sister;
            if (i->at == AT_WAKE_UP_AGAIN)
                submit(i, AT_WAKE_UP_AGAIN);
        }
        drop(k);
        return;
    case DO_END:
        if (k->ends)
            ended(k);
        else
            tell_outcome(k);
        return;
    case TELL_NOTHING_SAVED:
        tell_error(k, S("wall"), S("not_saved"), S("the call could not be saved: nothing of it was written"));
        drop(k);
        return;
    case TELL_LOST:
        fprintf(stderr, "one: a running call lost what was saved about it (number %llu)\n", k->id);
        tell_error(k, S("wall"), S("lost"), S("what was saved about this call is gone or damaged"));
        drop(k);
        return;
    case DO_RECORD_PLAIN:
        if (set.crashed && k->crashed) // the copy of its row may be what is too much
            k->crashed = 0;
        else if (k->failed)
            keep_error(k, S("wall"), S("bad_error"), S(BAD_ERROR));
        submit(k, AT_RECORD);
        return;
    case END_LARGE:
        end_large(k, large_size);
        return;
    case LET_GO:
        fprintf(stderr, "one: Rivet does not accept a request of call %llu; it stops here, and what is saved stays\n",
                k->id);
        tell_error(k, S("wall"), S("unknown"), S("this server cannot go on with the call: it may still finish"));
        if (k->saved) // so the job stays, too: the next start tries again
            leaves(k->a, k->id, 0);
        drop(k);
        return;
    case GIVE_UP:
        fprintf(stderr, "one: the storage or the computers keep failing; the actor stops and its saved calls stay\n");
        tell_error(k, S("wall"), S("unknown"), S("this server cannot go on with the call: it may still finish"));
        // A start that failed ends the actor by itself.
        if ((a->up || k->at != AT_LOAD && k->at != AT_WAKE_UP) && !a->stopping) {
            a->stopping = 1;
            rk_actor_ctx_stop_with_error(rt, a->h, S("the storage does not answer"), 0);
        }
        if (k->job)
            calls_job(a, 0);
        drop(k);
        return;
    }
}
static void completed_one(struct call *k, const rk_completion *c) {
    const rk_op_result *o = c->payload;
    k->sent = 0;
    if (k->dead) {
        if (k->at == AT_BEGIN && !c->status)
            rk_sql_tx_release(rt, o->handle, 0);
        if (k->tx && !k->a->ended) // the actor goes on without this call
            rk_sql_tx_rollback(rt, k->tx, 0, 0);
        drop(k);
        return;
    }
    if (k->mig != ~0ull) {
        if (c->status) {
            if ((not_tried(c) || not_taken(c)) && ++k->failures < MAX_FAILURES) {
                wait_until(k, wallclock() + (25ull << (k->failures - 1)) * 1000000, 1);
                return;
            }
            rk_str d = c->error ? rk_error_code(c->error) : S("unknown");
            fprintf(stderr, "one: the actor cannot start: its table or migration number %llu failed (%.*s)\n",
                    k->mig + 1, (int)d.len, d.ptr);
            fail(k, S("sql"), S("migration"), S("a migration failed"));
            return;
        }
        k->mig += k->a->t->looks && k->mig == k->a->t->looks && o->sql->row_count ? 2 : 1;
        migrate(k);
        return;
    }
    if (k->kept && k->at != AT_READ) {
        calls_written(k, c);
        return;
    }
    if (not_taken(c)) { // nothing happened, and the storage is well: once more, for as long as that is the only reason
        wait_until(k, wallclock() + 25000000, 1);
        return;
    }
    enum event e = store_event(c, k->at == AT_READ ? AT_STATEMENT : k->at);
    if (k->at == AT_READ && (e == EV_BROKEN || e == EV_EXPIRED)) { // expired: the one that it waited behind
        read_failed(k);
        return;
    }
    if (k->beat) {
        beat_step(k, e, c);
        return;
    }
    if (k->at == AT_BEGIN && !c->status)
        k->tx = o->handle;
    if (k->at == AT_STATEMENT || k->at == AT_DIRECT || k->at == AT_READ || k->at == AT_SAVE && e == EV_WRONG) {
        if (read_answer(c) && e == EV_DONE)
            e = EV_WRONG; // it does not fit
        k->pend.n = 0;
        raw(&k->pend, ans.p, ans.n);
    }
    if (k->at == AT_COMMIT && e == EV_WRONG || e == EV_EXPIRED) {
        const char *why = commit_refused(c);
        deny(S("wall"), S("not_committed"), (rk_str){why, strlen(why)});
        k->pend.n = 0;
        raw(&k->pend, ans.p, ans.n);
    }
    if (k->at == AT_STATEMENT && k->plan && e == EV_DONE) {
        e = plan_answer(k, c);
        k->pend.n = 0;
        raw(&k->pend, ans.p, ans.n);
    }
    if (k->at == AT_EARLIEST && e == EV_DONE) {
        e = plan_earliest_is(k, c);
        // A planned call whose time has come does not wait for the job. It may have saved something before the page was
        // read, and then it is not on it: the page is empty, or shows a later one.
        if (e != EV_BROKEN && calls_open(k->a))
            e = EV_BROKEN;
    }
    if (k->at == AT_READ_BACK && !c->status)
        e = !o->sql->row_count ? EV_NO_ROW : from_row(k, o->sql->cells) ? EV_BAD_ROW : EV_DONE;
    step(k, e, c);
}
// Those that have waited longest ask first, also before the call whose answer made room.
static void next_asking(struct actor *a) {
    struct call *k;
    while (a->asking < MOST_ASKING && (k = held_back(a)))
        if (!too_late(k))
            submit(k, k->at);
}
static void completed(struct call *k, const rk_completion *c) {
    struct actor *a = k->a;
    if (k->asking) {
        k->asking = 0;
        a->asking--;
        next_asking(a);
    }
    if (a->setting != k) {
        completed_one(k, c);
        return;
    }
    a->setting = 0;
    if (c->status)
        job_unchanged();
    completed_one(k, c); // `a` stays: whoever calls this holds it
    next_in_line(a);
}
// With no call left the repeating job goes, or it would start the actor again for nothing. `reply` is Rivet's question,
// if it waits for this: 0 for none. A call that comes in the meantime makes a new job before it computes.
// `fired`: the job is there even if this server did not make it. A row of the table of calls can need it without a call
// here.
static void no_wake_up(struct actor *a, u reply, int fired) {
    if (a->calls > a->beats || a->waiting || a->stopping || a->ended || a->wake_up == LEAVING ||
        (a->wake_up != THERE && !fired) || calls_open(a)) {
        if (reply)
            rk_reply_unit(rt, reply, 0);
        return;
    }
    a->wake_up = LEAVING;
    submit(newcall(a, reply), AT_EARLIEST);
}
// The repeating job has woken the actor: its saved calls go on by themselves, also one whose image has arrived since.
static void woken(struct actor *a, const rk_completion *c) {
    static const uint8_t null = 0xf6; // CBOR
    if (c->reply)
        rk_reply_bytes(rt, c->reply, (rk_bytes){&null, 1}, 0);
    if (c->invocation)
        rk_actor_ctx_release(rt, c->invocation, 0);
    if (c->cancel)
        rk_cancel_token_release(rt, c->cancel, 0);
    calls_woken(a);
    if (a->up && !a->was && a->waiting && !a->leaving && !a->stopping && !a->ended && arrived(a))
        read_again(a);
    else
        no_wake_up(a, 0, 1);
    calls_clean(a); // after that: its request would keep the job for one more beat
    // Also when nothing is known of a plan: beside an open call it is the only look at the table.
    if ((a->plans || set.plans) && a->wake_up == THERE)
        beat(a, 0);
}
void need_job(struct actor *a) {
    if (a->ended || a->stopping || can_wake(a)) {
        calls_job(a, can_wake(a));
        return;
    }
    struct call *k = newcall(a, 0);
    k->job = 1;
    ask_wake_up(k);
}
// Its calls stop here; what is saved may go on elsewhere.
static void has_ended(struct actor *a) {
    a->ended = 1;
    calls_closing(a);
    watching_closing(a);
    for (struct call *k = a->all, *n; k; k = n) {
        n = k->sister;
        drop(k);
    }
}
// Rivet starts an actor again beside a life of it that had not finished in time, and never reports the end of that one.
// It cannot write any more, so its calls would only go on for nothing.
static void ended_unheard(struct actor *a) {
    fprintf(stderr,
            "one: an actor starts here again, and Rivet has not reported the end of its last life: it is over\n");
    a->busy++;
    for (struct call *k = a->all; k; k = k->sister)
        if (k->reply && !k->dead)
            tell_error(k, S("wall"), S("unknown"), S("the actor has started again: the call may still finish"));
    has_ended(a);
    a->busy--;
    actor_gone(a);
}
static void handle(const rk_completion *c, struct actor *a) {
    if (c->kind == RK_EV_OP_COMPLETE) {
        if ((c->user_data & 3) == 3)
            watching_done(c);
        else if (c->user_data & 1)
            calls_done(c);
        else if (c->user_data & 2)
            admin_done(c);
        else if (c->user_data)
            completed((void *)c->user_data, c);
        return;
    }
    if (c->kind == RK_EV_ACTOR_STARTING) {
        const rk_ev_actor_starting *s = c->payload;
        if ((a = *life_of(s->actor_id)))
            ended_unheard(a);
        a = calloc(1, sizeof *a);
        count.starts++;
        a->h = c->actor;
        for (int i = 0; i < ntypes; i++)
            if (types[i].name.len == s->name.len && !memcmp(types[i].name.ptr, s->name.ptr, s->name.len))
                a->t = types + i;
        *find(a->h) = a;
        raw(&a->id, s->actor_id.ptr, s->actor_id.len);
        *life_of(s->actor_id) = a;
        letter_own(s->name, s->key_json, a->named);
        struct buf key = {0};
        u parts = key_parts(s->key_json, &key);
        txt(&a->info, s->actor_id.ptr, s->actor_id.len);
        txt(&a->info, s->name.ptr, s->name.len);
        txt(&a->info, "", 0); // the datacenter: this server's, so it would change under a call that moves
        num(&a->info, parts);
        raw(&a->info, key.p, key.n);
        free(key.p);
        if (c->reply)
            rk_reply_unit(rt, c->reply, 0);
        return;
    }
    if (c->kind == RK_EV_ON_MIGRATE && a) {
        struct call *k = newcall(a, c->reply);
        k->mig = 0;
        migrate(k);
        return;
    }
    if (c->kind == RK_EV_ACTION && a) {
        const rk_ev_action *v = c->payload;
        displace(); // how much memory the actor's calls take decides whether this one is let in
        if (v->conn)
            rk_conn_release(rt, v->conn, 0);
        if (watching_is(a)) {
            watching_action(c, a, v);
            return;
        }
        // Only the job itself: from outside the name is an action like any other, which the program does not have.
        if (v->has_scheduled_fire && v->name.len == strlen(WAKE_UP) && !memcmp(v->name.ptr, WAKE_UP, v->name.len)) {
            woken(a, c);
            return;
        }
        if (set.admin && admin_action(c, a, v))
            return;
        if (calls_action(c, a, v))
            return;
        struct call *k = newcall(a, c->reply);
        k->inv = c->invocation;
        k->cancel = c->cancel;
        if (set.durable)
            arc4random_buf(&k->id, 8), k->id = (k->id >> 1) | 1;
        if (set.admin)
            k->started = wallclock();
        struct buf in = {0};
        num(&in, 4);
        txt(&in, a->t->name.ptr, a->t->name.len);
        txt(&in, v->name.ptr, v->name.len);
        txt(&in, v->args.ptr, v->args.len);
        num(&in, v->has_scheduled_fire);
        if (a->calls > set.actor_calls)
            fail(k, S("wall"), S("too_many_calls"), S("this actor has as many calls as this server allows"));
        else if (a->bytes > (long)set.actor_bytes)
            fail(k, S("wall"), S("too_much_memory"), S("this actor's calls hold as much memory as this server allows"));
        else if (in.n > WALL_BOX)
            fail(k, S("wall"), S("too_large"), S("a call's input can have at most 65472 bytes with its names"));
        else if (a->t->turns && (a->turn_first || calls_turn(a) != ~0ull || !turn_free(a))) {
            raw(&k->pend, in.p, in.n);
            k->came = came_now(a);
            turn_wait(k);
            frozen(k, 1);
        } else {
            has_turn(k);
            if (set.durable && !can_wake(a)) {
                raw(&k->pend, in.p, in.n);
                ask_wake_up(k);
            } else
                go(k, in.p, in.n);
        }
        free(in.p);
        return;
    }
    if (c->kind == RK_EV_ON_WAKE && a && watching_is(a)) {
        watching_opening(a, c->reply);
        return;
    }
    if (c->kind == RK_EV_ON_WAKE && a) {
        if (owner_ask(rt, a->h, &a->owner)) { // a start that fails is tried again
            fprintf(stderr, "one: Rivet cannot name the actor yet: it does not start\n");
            rk_reply_error(rt, c->reply, S("wall"), S("no_name"), S("the actor's name is not known yet"), (rk_str){0},
                           0);
        } else if (set.durable) // ready when its saved calls are known
            beat(a, c->reply);
        else
            calls_opening(a, c->reply);
        return;
    }
    if (c->kind == RK_EV_ON_SLEEP && a && watching_is(a)) {
        watching_slept(a, c->reply);
        return;
    }
    if (c->kind == RK_EV_ON_SLEEP && a && set.sleep_removes_job) { // the storage works until this is answered
        no_wake_up(a, c->reply, 0);
        return;
    }
    if (c->kind == RK_EV_ACTOR_ABORTED && a) { // it has to leave: Rivet waits a while for its calls, then cuts them off
        a->leaving = now();
        return;
    }
    if (c->kind == RK_EV_ACTOR_ENDED && a) {
        has_ended(a);
        return;
    }
    if (c->kind == RK_EV_REGISTRY) {
        rk_registry_event e = c->payload ? ((const rk_ev_registry *)c->payload)->event : RK_REGISTRY_SERVE_ENDED;
        if (c->status || c->error) {
            print_reason(c);
            if (e == RK_REGISTRY_READY || e == RK_REGISTRY_SERVE_ENDED)
                _exit(1); // whoever watches this server must see that it does not work
            return;
        }
        if (e == RK_REGISTRY_READY)
            fprintf(stderr, "one: serving %d actor types with one thread\n", ntypes);
        if (e == RK_REGISTRY_SERVE_ENDED) { // all actors have left. SHUTDOWN_DONE only means that they were told to
            if (count.unanswered)
                fprintf(stderr, "one: ended actors with requests that were never answered: %llu\n", count.unanswered);
            fprintf(
                stderr,
                "one: ended; %llu calls handed on, %llu actor starts, %llu actors counted wrong, %llu copies left\n",
                count.handed_on, count.starts, count.uneven, count.copies);
            _exit(0);
        }
        return;
    }
    if (c->reply)
        rk_reply_unit(rt, c->reply, 0);
}
void event(const rk_completion *c) {
    u what = c->kind == RK_EV_OP_COMPLETE ? c->user_data : 0;
    struct actor *a = (what & 3) == 3 ? watching_actor(what)
                      : what & 1      ? calls_actor(what)
                      : what & 2      ? admin_actor(what)
                      : what          ? ((struct call *)what)->a
                      : c->actor      ? *find(c->actor)
                                      : 0;
    if (a)
        a->busy++;
    handle(c, a);
    if (a)
        settled(a);
}
static void run_due(struct call *k) {
    if (k->c.state == W_BROKEN && !k->again) { // its memory did not survive the wait (example.c)
        frozen(k, 0);
        rests(k, 0);
        broken(k);
        return;
    }
    if (k->kept && k->at == AT_READ && k->again) { // Rivet's queue was full
        k->again = 0;
        submit(k, AT_READ);
        return;
    }
    if (k->kept) {
        calls_due(k);
        return;
    }
    if (k->mig != ~0ull) { // a table that was not even tried
        migrate(k);
        return;
    }
    if (k->again) {
        if (!too_late(k))
            submit(k, k->at);
        return;
    }
    if (k->ends == ENDS) {
        tell_outcome(k);
        return;
    }
    ans.n = 0;
    num(&ans, 0);
    go(k, ans.p, ans.n);
}
static void run_ready(struct call *k) {
    if (k->dead)
        drop(k);
    else if (k->c.state != W_PREEMPTED)
        answer(k);
    else if (!too_late(k))
        go(k, 0, 0);
}
void run_some(void) {
    u t = wallclock();
    struct call *k;
    struct actor *a;
    for (int i = 0; i < 64 && (k = due(t)); i++) {
        (a = k->a)->busy++;
        run_due(k);
        settled(a);
    }
    if ((k = next_ready())) {
        (a = k->a)->busy++;
        run_ready(k);
        settled(a);
    }
}
