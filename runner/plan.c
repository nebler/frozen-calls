#include <string.h>
#include "answer.h"
#include "clock.h"
#include "plan.h"
#include "settings.h"
#include "store.h"
u plan_period(u due, u now, u longest) {
    u ms = due > now ? (due - now + 999999) / 1000000 : 0;
    return ms > longest ? longest : ms < 5000 ? 5000 : ms; // 5 s is the least that Rivet takes
}
// Another period counts from the moment it is set. So the job may not simply get its usual one back: that would push it
// past a call that is due sooner.
u plan_beat(const struct actor *a) {
    // One that is due and has not started always gets the shortest period. Every other period would count from now, and
    // calls planned for later could push its beat back again and again. The same period once more leaves the next beat
    // where it is.
    return a->earliest ? plan_period(a->earliest, wallclock(), set.wake_ms) : set.wake_ms;
}
#ifndef PLANNED // calls/ has no table for them yet
const int plans_known = 0;
enum event plan_send(struct call *k) {
    return EV_BROKEN;
}
enum event plan_answer(struct call *k, const rk_completion *c) {
    return EV_BROKEN;
}
int plan_saved(struct call *k) {
    return 0;
}
enum event plan_earliest(struct call *k) {
    return EV_NO_ROW;
}
enum event plan_earliest_is(struct call *k, const rk_completion *c) {
    return EV_NO_ROW;
}
#else
#include PLANNED
const int plans_known = 1;
static enum event wrong(const char *code, const char *why) {
    deny(S("wall"), S(code), S(why));
    return EV_WRONG;
}
enum event plan_send(struct call *k) {
    enum { NOW, AFTER, AT, MOST = 0x7fffffffffffffff / 1000000 };
    struct rd r = {k->c.box, 8, k->c.len};
    rk_str action = rt_(&r), args = rt_(&r);
    u how = rn(&r), ms = how == NOW ? 0 : rn(&r), day = wallclock();
    if (how > AT)
        return wrong("not_offered", "this server plans single calls, no repeating ones");
    if (ms > MOST || how != AT && ms > MOST - day / 1000000)
        return wrong("bad_time", "this time cannot be written down");
    if (!args.len || (uint8_t)args.ptr[0] >> 5 != 4)
        return wrong("bad_arguments", "the arguments of a planned call have to be a CBOR array");
    char number[PLANNED_NUMBER + 1];
    planned_number(&k->a->owner, 0, k->id, k->effects + 1, number);
    k->plan = how == AT ? ms * 1000000 : day + ms * 1000000;
    const char *bad = planned_add(k, &(struct planned){{number, PLANNED_NUMBER}, k->plan, action, args}, (u)k);
    if (!bad)
        return EV_DONE;
    if (!strcmp(bad, "later") || !strcmp(bad, "storage"))
        return EV_BROKEN;
    return wrong(bad, "this call cannot be planned");
}
enum event plan_answer(struct call *k, const rk_completion *c) {
    char number[PLANNED_NUMBER + 1];
    if (((const rk_op_result *)c->payload)->sql->row_count != 1) // a newer start has this actor
        return EV_BROKEN;
    planned_number(&k->a->owner, 0, k->id, ++k->effects, number);
    ans.n = 0;
    num(&ans, 0);
    txt(&ans, number, PLANNED_NUMBER);
    return EV_DONE;
}
int plan_saved(struct call *k) {
    if (!k->plan)
        return 0;
    planned_saved(k->a, k->plan);
    k->a->planned++;
    if (!k->a->earliest || k->plan < k->a->earliest)
        k->a->earliest = k->plan;
    k->plan = 0;
    return 1;
}
enum event plan_earliest(struct call *k) {
    k->planned = k->a->planned;
    return planned_page(k->a, 0, (rk_str){"", 0}, 1, (u)k) ? EV_DONE : EV_BROKEN;
}
enum event plan_earliest_is(struct call *k, const rk_completion *c) {
    const rk_sql_result *q = ((const rk_op_result *)c->payload)->sql;
    if (k->planned != k->a->planned) // a call was planned since: this answer may not know it
        return EV_BROKEN;
    k->a->earliest = q->row_count ? q->cells[1].integer : 0;
    if (!q->row_count)
        return EV_NO_ROW;
    k->due = k->a->earliest;
    return EV_DONE;
}
#endif
