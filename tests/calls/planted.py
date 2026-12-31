#!/usr/bin/env python3
"""Removes one check of the table of calls after another, in a copy, and shows the test that turns red. A check whose removal
nothing notices is reported, and the exit code is 1.

usage: planted.py [NAME | MODE]...     JOBS=n: so many at once (2)"""
import os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run
ROOT = run.ROOT; C, P, D, R, L = "calls/calls.c", "calls/place.c", "calls/decide.c", "runner/dispatch.c", "runner/wall.h"

# name: (the mode that must notice, [(file, what is there, what takes its place)])
FAULTS = {
    "a put-off look asks an actor that has ended": ("full", [(C, "a->stopping || a->ended || (a->leaving", "a->stopping || (a->leaving")]),
    "a failure that cannot be saved holds up everybody": ("numbers", [(C, "    if (bad != RK_STATUS_INVALID_ARG || e->next.n[C_STATE] != ROW_FAILED || a->ended) return bad;", "    return bad;")]),
    "a number may be no text": ("numbers", [(C, " && !memchr(s.ptr, 0, s.len) && is_text(s);", " && !memchr(s.ptr, 0, s.len);")]),
    "a busy storage counts as a doubt": ("busy", [(C, "else if (full_ || not_done(a, c)) {", "else if (full_) {")]),
    "an actor that leaves waits for the storage without end": ("busy", [(C, "    if (a->leaving && now() - a->leaving >= set.finish_ns) return 0;\n", "")]),
    "only a table that is ready stops waiting for the storage": ("busy", [(C, "    if (a->leaving && now() - a->leaving >= set.finish_ns) return 0;", "    if (a->table->cut) return 0;")]),
    "a busy storage is a doubt inside a transaction": ("busy", [(C, "if ((o.what == O_SAVE || o.what == O_COMMIT) && o.epoch == t->epoch) leave_tx", "if (0) leave_tx")]),
    "a busy storage is a doubt at the program's statement": ("busy", [(C, "    if (not_done(k->a, c)) { // not even tried", "    if (0) { // not even tried")]),
    "the transaction stays open when its step begins again": ("busy", [(C, "        leave_tx(k, 1), k->a->calls++, put_off", "        k->a->calls++, put_off")]),
    "one failed look at the due rows throws all away": ("busy", [(C, "o.what == O_PLANNED && o.epoch == t->epoch && ++t->doubts", "0 && ++t->doubts")]),
    "the due rows are asked for without end": ("busy", [(C, "++t->doubts < MANY_DOUBTS && put_off(o, longer", "1 && put_off(o, longer")]),
    "a full queue counts as a doubt": ("full", [(C, "    int full_ = not_taken(c);", "    int full_ = 0;")]),
    "a full queue is asked again, but still counts": ("full", [(C, "        if (put_off(o, full_ ? 25 :", "        if (++t->doubts < MANY_DOUBTS && put_off(o, full_ ? 25 :")]),
    "who fetches hears of a full queue": ("full", [(C, "o.what == O_LOOK ? o.w->kind == NEEDED :", "o.what == O_LOOK ||")]),
    "the due rows are not asked for again": ("full", [(C, " && o.what != O_PLANNED && o.what != O_BEGIN", " && o.what != O_BEGIN")]),
    "a start with a full queue is a doubt": ("full", [(C, "(o.what != O_LIFE && o.what != O_ROWS", "(o.what != O_ROWS")]),
    "reading the open rows with a full queue is a doubt": ("full", [(C, "o.what != O_LIFE && o.what != O_ROWS", "o.what != O_LIFE")]),
    "a put-off write is forgotten": ("full", [(C, "    else send_commit(a, o.what, o.w); // the asker", "    // the asker")]),
    "a put-off accept is sent as a step": ("full", [(C, "send_commit(a, o.what, o.w); // the asker", "send_commit(a, o.what, 0); // the asker")]),
    "a put-off write outlives its table": ("full", [(C, "else if (o.epoch != a->table->epoch) ;", "else if (0) ;")]),
    "a put-off request does not hold its actor": ("full", [(C, "// the request still counts as one of the actor's calls", "\n    o.a->calls--;"), (C, "asker still waits: only this commit's answer sends anybody away\n    a->calls--, actor_gone(a);", "\n    actor_gone(a);")]),
    "only a server's own image is taken": ("deploys", [(P, "return strcmp(b, again) ? 0 : images_get(id);", "return strcmp(b, again) || id != wall_image ? 0 : images_get(id);")]),
    "an old call runs in the new image": ("deploys", [(C, "    place_program(k, &e->row.text[C_BUILD]);", "    ;")]),
    "an old call is saved as one of the new image": ("deploys", [(P, " : 0, c->image, ", " : 0, 0, ")]),
    "numbered calls are offered no frames": ("frames", [(R, "(k->id || k->kept)", "k->id")]),
    "a frame is saved as if it were memory": ("frames", [(P, "c->image, c->frame, c->nframe}", "c->image}")]),
    "a saved frame is a form nobody knows": ("frames", [(P, ", .takes_frames = 1", "")]),
    "a call goes on from a frame without it": ("frames", [(P, "k->c.nframe = r.nframe, k->c.frame = copy(r.frame, r.nframe);", ";")]),
    "a run ahead uses up the call's own frame": ("frames", [("runner/ahead.c", "    if (c.frame)\n        c.frame = copy(k->c.frame, c.nframe);\n", "")]),
    "nobody looks for a missing image again": ("deploys", [(C, "else if (a->table->phase == READY && !a->table->pumping) images_back(a);", ";")]),
    "a missing image is remembered for ever": ("deploys", [(C, "if (!looked++) images_look_again();", ";")]),
    "a place may name another program": ("deploys", [(P, "row_image(place->p, place->n) != wall_image_id(program(build))", "0")]),
    "another program counts only when it is loaded": ("deploys", [(P, "(!why || !strcmp(why, \"other_build\")) && row_image", "!why && row_image")]),
    "damage behind a missing image stays": ("deploys", [(C, "if (damaged) shut(a), opening(a, 1);\n    else pump(a);", "pump(a);")]),
    "a start remembers that an image was missing": ("deploys", [(C, "    images_look_again(); // an actor that sleeps", "    // an actor that sleeps")]),
    "the image is back and nobody is told": ("deploys", [(C, "on_image_back(t->d, e->number);", ";")]),
    "the input is not compared": ("other", [(D, "else if (r->input && r->state != DAMAGED && !same(r->input, input)) SAY(0, CONFLICT_FAULT);", "")]),
    "only the action's name is hashed": ("other", [(C, "txt(&h, v->name.ptr, v->name.len), raw(&h, arg[0], len[0]);", "txt(&h, v->name.ptr, v->name.len);")]),
    "an accept replaces the row that is there": ("again", [(C, 'INSERT INTO _calls (" COLS ") SELECT', 'INSERT OR REPLACE INTO _calls (" COLS ") SELECT'), (C, 'ON CONFLICT (number) DO UPDATE SET number = excluded.number RETURNING " COLS', 'RETURNING " COLS')]),
    "the outcome is told before its commit": ("told", [(C, "    take_outcome(e, k->failed, &k->pend);\n", "    take_outcome(e, k->failed, &k->pend);\n    if (!k->failed) for (struct want *w = a->table->wants; w; w = w->next) if (w->reply && !w->value && !strcmp(w->number, e->number)) { rk_reply_bytes(rt, w->reply, (rk_bytes){(const uint8_t *)k->pend.p, k->pend.n}, 0); w->reply = 1; break; }\n"), (C, "int how = k->tx ? goes_to(k, e) : 0;", "int how = 0;")]),
    "the last write is committed without the answer": ("told", [(C, "int how = k->tx ? goes_to(k, e) : 0;", "int how = 0;")]),
    "a write and its place are two transactions": ("again", [(C, "    u me = op_new(k->a, k->tx ? O_SAVE : O_ONE, 0);", "    if (k->tx) rk_sql_tx_commit(rt, k->tx, 0, 0), leave_tx(k, 0);\n    u me = op_new(k->a, k->tx ? O_SAVE : O_ONE, 0);")]),
    "a commit in doubt counts as done": ("lost", [(C, "if (what != O_SAVE || store_event(c, AT_SAVE) != EV_WRONG) { failed(a); return; }", "if (what != O_SAVE || store_event(c, AT_SAVE) != EV_WRONG) { committed(a); return; }")]),
    "a commit in doubt counts as a failure of the call": ("lost", [(C, 'reply_word(w, "unknown", "not known now; ask again with this number")', 'reply_word(w, "failed", "the call failed")')]),
    "a call that fails is not recorded": ("fails", [(C, "n->n[C_STATE] = e->failed ? ROW_FAILED : ROW_ANSWERED", "n->n[C_STATE] = e->failed ? ROW_OPEN : ROW_ANSWERED")]),
    "the reason of a failure is not recorded": ("fails", [(C, "!i == !e->failed ? e->out[i].n : 0", "!i ? e->out[i].n : 0")]),
    "answers go after six days": ("kept", [(C, "7ull * 86400", "6ull * 86400")]),
    "answers are never dropped": ("kept", [(C, "    if ((w <= keep_ns() && !limited()) ||", "    if (1 ||")]),
    "the number goes with the answer": ("kept", [(C, '"UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "\n                                   "WHERE state IN (1, 2) AND ended', '"DELETE FROM _calls "\n                                   "WHERE state IN (1, 2) AND ended')]),
    "no job is ever set": ("nobody", [(R, "        submit(k, AT_WAKE_UP_AGAIN);\n    else\n        k->at = AT_WAKE_UP_AGAIN; // sent when the old one is gone\n}", "        ;\n    struct actor *a = k->a;\n    drop(k), calls_job(a, 1);\n}")]),
    "the job is set after the accept": ("nobody", [(C, "            need_job(a);\n            break;", "            calls_job(a, 1);\n            break;"), (C, "static void committed(struct actor *a) {\n", "static void committed(struct actor *a) {\n    need_job(a);\n")]),
    "the job goes while calls are open": ("nobody", [(C, " || t->d->alarm != NO_ALARM || (t->first", " || (t->first"), (R, "if (a->calls > a->beats || a->waiting", "if (a->waiting")]),
    "the job stays for ever": ("nobody", [(R, "    a->wake_up = LEAVING;\n", "    return;\n")]),
    "a job of an earlier server is not removed": ("nobody", [(R, "(a->wake_up != THERE && !fired)", "a->wake_up != THERE")]),
    "the start is over before the rows are read": ("nobody", [(C, "    if (id) rk_buffer_free(id);\n    opening(a, 0);", "    if (id) rk_buffer_free(id);\n    open_now(a);\n    opening(a, 0);")]),
    "the log names a call by its number": ("build", [(C, "    return out;\n}\nstatic void put(", "    return number;\n}\nstatic void put(")]),
    "saved calls without a number get no job": ("plain", [(R, "        submit(k, AT_WAKE_UP);\n    else\n        drop(k);", "        submit(k, AT_LOAD);\n    else\n        drop(k);"), (R, "durable && !can_wake(a)", "durable && 0")]),
    "the job goes while a call without a number is saved": ("plain", [(R, "if (a->calls > a->beats || a->waiting", "if (a->waiting")]),
    "an open call is not taken up at the start": ("nobody", [(D, "else if (r->state == OPEN) add(&d->ready, 0, r->call, 0, 0);", "")]),
    "a wait is not taken up at the start": ("nobody", [(D, "else if (r->state == WAITING) ACT(A_WAKE_AT, r->due, r->step, .call = r->call);", "else if (r->state == WAITING) return;")]),
    "a wait ends at once": ("again", [(C, "k->due = k->wake = x->n,", "k->due = k->wake = 0,")]),
    "the time a call has seen is not saved": ("clock", [(P, "k->c.cpu = r.cpu, k->clock = r.clock,", "k->c.cpu = r.cpu, k->clock = 0,")]),
    "a bug is told as missing memory": ("fails", [(L, "WHY_NO_MEMORY = -1000", "WHY_NO_MEMORY = 1")]),
    "a start does not begin a new life": ("again", [(C, "DO UPDATE SET life = life + 1, who", "DO UPDATE SET life = life, who")]),
    "a save does not check the life": ("fenced", [(C, "AND state NOT IN (1, 2, 3) AND (SELECT life FROM _life) = ?\"\n    rk_str q", "AND state NOT IN (1, 2, 3) AND ? > 0\"\n    rk_str q")]),
    "an accept does not check the life": ("fenced", [(C, "WHERE (SELECT life FROM _life) = ? \"\n                                      \"", "WHERE ? > 0 \"\n                                      \"")]),
    "a save does not check the step": ("fenced", [(C, "WHERE number = ? AND (step = ? OR", "WHERE number = ? AND (? >= 0 OR")]),
    "a save does not check that the call is open": ("fenced", [(C, "AND state NOT IN (1, 2, 3) AND (SELECT life FROM _life) = ?\"\n    rk_str q", "AND (SELECT life FROM _life) = ?\"\n    rk_str q")]),
    "a reopened server takes the life of another": ("fenced", [(C, "WHERE ? OR _life.life = ? OR _life.who = ? RETURNING life", "WHERE 1 OR ? OR _life.life = ? OR _life.who = ? RETURNING life")]),
    "a copy counts as the original": ("copy", [(C, "l->text[C_OWNER].n == 32 && !memcmp(l->text[C_OWNER].p, &a->owner, 32)", "1")]),
    "the namespace is not part of the owner": ("copy", [("runner/owner.c", "            hash(space, o->space);", "            memset(o->space, 0, 16);")]),
    "the sum of a server without a key is not checked": ("damaged", [(C, "return seal->n == 32 && (sha256(t.p, t.n, s), !memcmp(seal->p, s, 32));", "return 1;")]),
    "a sealed place is not checked": ("damaged", [(C, "(why = place_check(a, &l->text[C_BUILD], &place, l->n[C_STEP], l->n[C_DUE], &stays)) && stays) e->stays", "0) e->stays")]),
    "a damaged call stays open": ("damaged", [(D, "bool decide_ends_damaged = true;", "bool decide_ends_damaged = false;")]),
    "the table does not hear that the server stops": ("leaves", [(R, "        calls_leave(a), watching_leave(a);\n", "        ;\n")]),
    "an actor goes before the storage has answered": ("leaves", [(C, "if (w && a->leaving) want_add(&t->late, w);\n            else if (w)", "if (w)")]),
    "computing is not cut when the server stops": ("leaves", [(C, "t->cut = 1, on_cut(t->d), pump(a);", "t->cut = 1;")]),
    "a table that has left opens again": ("leaves", [(C, "(a->leaving && t->phase == CLOSED)", "0")]),
    "a call ends because the machine under its computer failed": ("wall", [(R, "            if (k->kept)\n                calls_broken(k);", "            if (0)\n                calls_broken(k);")]),
    "a machine that fails for ever is tried for ever": ("wall", [(C, "if (++e->broken >= MANY_DOUBTS)", "if (++e->broken > 40 ? (e->broken = 1, 0) : 0)")]),
    "failures long ago count too": ("wall", [(C, "e->broken = 0", "(void)0")]),
    "the job goes though a call has begun since the question": ("later", [(R, "e != EV_BROKEN && calls_open(k->a)", "0")]),
    "the job gets a long period though a call has begun since the question": ("later", [(R, "e != EV_BROKEN && calls_open(k->a)", "e == EV_NO_ROW && calls_open(k->a)")]),
    "an actor that sleeps takes the job of its open calls along": ("sleeps", [(R, " || calls_open(a)) {", ") {"), (R, "e != EV_BROKEN && calls_open(k->a)", "0")]),
    "an actor with nothing open keeps its job when it sleeps": ("sleeps", [(R, "        no_wake_up(a, c->reply, 0);", "        rk_reply_unit(rt, c->reply, 0);")]),
    "an outcome asked for as a value comes as an error": ("fails", [(C, "    if (value) {\n", "    if (0) {\n")]),
    "a value does not say what it is": ("again", [(C, "    else if (w->value) {\n", "    else if (0) {\n")]),
    "a call is accepted before the watcher has its actor": ("watched", [(C, "    if (ok && set.watcher) seen_do", "    if (0) seen_do")]),
    "the watcher is asked only once": ("watched", [(C, "if (!a->table->asking && watched_again(&a->table->seen).store) ask_watcher", "if (0) ask_watcher")]),
    "an answer that a visit has overtaken is the last word": ("watched", [(C, "if (!a->table->asking && watched_again(", "if (nr <= 0 && watched_again(")]),
    "a watcher that takes no actors yet is asked again at once": ("watched", [(C, "NOT_READY_MS + arc4random() % NOT_READY_MS)", "0)")]),
    "nothing counts as open while a save is on its way": ("watched", [(D, "if (d->alarm != SET || d->running || d->ticket || d->held.n) return;", "if (d->alarm != SET || d->running) return;")]),
    "the watcher is not told that nothing is open": ("watched", [(C, "case A_DROP_ALARM: if (set.watcher)", "case A_DROP_ALARM: if (0)")]),
    "a visit is not answered with what is open": ("watched", [(C, "seen_do(a, watched_visit(&t->seen, nr, nothing_open(t)));", "(void)0;")]),
    "a visit counts nothing as open while the rows are read": ("watched", [(C, "    if (!t->visit || t->phase != READY) return;", "    if (!t->visit) return;"), (C, "{ return t->phase == READY && t->d->alarm == NO_ALARM; }", "{ return !t->d || t->d->alarm == NO_ALARM; }")]),
    "Rivet's own limit stands in front of the table's": ("large", [("runner/server.c", ".max_incoming_message_size = 4 * WALL_BOX", ".max_incoming_message_size = -1")]),
    "an input is not measured": ("large", [(C, "if (!fits)", "if (0)")]),
    # events with a number
    "a new number on resume": ("events", [(C, "    ans.n = 0, num(&ans, 0);\n    if (rk_actor_ctx_broadcast(", "    ((char *)v.args.ptr)[v.args.len - 1] = \"abcdef\"[a->table->life % 6];\n    ans.n = 0, num(&ans, 0);\n    if (rk_actor_ctx_broadcast(")]),
    "an event is sent before it is saved": ("events", [(C, "    e->event = 1;\n    calls_write(k);", "    { struct rd r = {e->request.p, 0, e->request.n}; rk_str n = rt_(&r), d = rt_(&r); rk_error *x = 0; rk_actor_ctx_broadcast(rt, k->a->h, n, (rk_bytes){(const uint8_t *)d.ptr, d.len}, &x); }\n    e->event = 1;\n    calls_write(k);")]),
    "a saved event is not sent again after a start": ("events", [(C, "            send_event(a, e);\n", "            if (e->row.n[C_LIFE] == t->life) send_event(a, e);\n")]),
    "a refused event is told as sent": ("events", [(C, "&bad)) deny_with(bad);\n    put(&e->in", "&bad)) (void)0;\n    put(&e->in")]),
    "an event keeps its old form": ("events", [(R, "if (k->kept && set.effects)", "if (0)")]),
    "the setting is not asked": ("events", [(R, "if (k->kept && set.effects)", "if (k->kept)")]),
    "a saved event may have any number": ("events", [(C, "!event_read(&l->text[C_PLACE], &v) || memcmp(v.number.ptr, number, CHILD)", "!event_read(&l->text[C_PLACE], &v)")]),
    # planned calls (calls/planned.h)
    "a start does not look for planned rows": ("planned", [(C, "t->first = rows && r->sql->cells[1].kind == RK_SQL_INTEGER ? r->sql->cells[1].integer : 0", "t->first = 0")]),
    "a row that is due does not count as open": ("planned", [(C, " || (t->first && t->first <= (int64_t)wallclock()));", ");")]),
    "a row that is being read does not count as open": ("planned", [(C, "    t->reading = 1, t->read = now, t->asked = t->begun, t->added = 0;\n", "    t->reading = 1, t->read = now, t->asked = t->begun, t->added = 0, t->first = 0;\n")]),
    "nothing waits for the time of a planned row": ("planned", [(C, "t->timer.wake = t->first, later(&t->timer);", "t->timer.wake = t->first;")]),
    "the timer outlives its actor": ("planned", [(C, "    if (t->timer.slot) not_later(&t->timer);\n    if (t->patience", "    if (t->patience")]),
    "a saved row is not looked at before the next start": ("planned", [(C, "    if (!t->first || due < t->first) t->first = due;\n", "")]),
    "the last planned row counts, not the earliest": ("planned", [(C, "if (!t->first || due < t->first) t->first = due;", "t->first = due;")]),
    "the row after the due ones is not looked for": ("planned", [(C, "{ if (!t->first || v[C_DUE].integer < t->first) t->first = v[C_DUE].integer; continue; }", "continue;")]),
    "planned rows are read like open ones at a start": ("planned", [(C, "WHERE state NOT IN (1, 2, 3) AND state <> 4 \"", "WHERE state NOT IN (1, 2, 3) \""), (C, "if (!r.mine || (planned && r.state != DAMAGED))", "if (!r.mine)")]),
    "a planned row that has begun still looks as if it waits": ("planned", [(C, "n->n[C_STATE] = ROW_OPEN, n->n[C_STEP]", "n->n[C_STEP]")]),
    "a planned row keeps the build of the one that planned it": ("planned", [(C, "put(&e->row.text[C_BUILD], place_build(), 16), r.runnable = 1;", ";")]),
    "a call on another image is saved under the old build": ("planned", [(C, "{C_STATE, C_BUILD, C_STEP,", "{C_STATE, C_STEP, C_STEP,"), (C, "SET state = ?, build = ?, step = ?", "SET state = ?, step = ?, step = ?")]),
    "a damaged planned row is not ended": ("planned", [(D, "resume(d, decide_row(d, v))", "take_up(d, decide_row(d, v))")]),
    "a copy runs what the original has planned": ("planned", [(C, "NOT (length(owner) = 32 AND instr(?, owner) > 0)", "? <> ''"), (C, "            if (!r.mine) { other_owner(t, &e->row), kept_drop(t, e), free(number); continue; } // a copy leaves it alone\n", "            r.mine = 1;\n"), (D, "    if (!r->mine) return; // a copy of an actor stands still for what it inherited\n", "")]),
    "a copy lists what the original has planned": ("planned", [(C, "WHERE state = 4 AND owner = ? AND (due > ?", "WHERE state = 4 AND ? <> '' AND (due > ?")]),
    "a call that has started is cancelled as planned": ("planned", [(C, "state = 4 AND due > ? AND (SELECT life", "state = 4 AND due > min(0, ?) AND (SELECT life")]),
    "an old server cancels a planned row": ("planned", [(C, "AND due > ? AND (SELECT life FROM _life) = ? RETURNING number", "AND due > ? AND 0 < ? RETURNING number")]),
    "a row that is planned twice is changed": ("planned", [(C, 'ON CONFLICT (number) DO UPDATE SET number = excluded.number RETURNING number"), v, C_ALL, user', 'ON CONFLICT (number) DO UPDATE SET due = excluded.due, seal = excluded.seal RETURNING number"), v, C_ALL, user')]),
    "a planned row may have any number": ("planned", [(C, 'if (p->number.len != PLANNED_NUMBER || memcmp(p->number.ptr, DUE, 4)) return "bad_number";', "")]),
    "a planned call may have any action": ("planned", [(C, "!p->action.len || p->action.len > 200 || *p->action.ptr == '_' || ", "")]),
    "a planned call may have any arguments": ("planned", [(C, " || cbor_skip(args, p->args.len, 0) != p->args.len) return \"bad_action\"", ") return \"bad_action\"")]),
    "a caller may use the number of a planned call": ("planned", [(C, "if (!good_number(number) || later || (between", "if (!good_number(number) || (between")]),
    # planned by the program itself (FROZEN_PLANS)
    "a numbered call plans under the number of another": ("later", [("runner/plan.c", "k->kept ? calls_step(k, &step) : 0", "0")]),
    "the number of a planned call does not follow from its step": ("later", [(C, "return *step = k->kept->row.n[C_STEP] + 1, k->kept->number;", "static u n; return *step = ++n, k->kept->number;")]),
    "the table does not hear of a call that was planned": ("later", [(C, "    if (what == O_COMMIT && r && k) planned_now(k);", "    ;")]),
    "a planned row and its step are two transactions": ("later", [(C, "e = *(u *)k->c.box == PLAN ? plan_send(k) : send_statement(k);\n", "e = *(u *)k->c.box == PLAN ? plan_send(k) : send_statement(k);\n    if (k->plan && e == EV_DONE) { rk_sql_tx_commit(rt, k->tx, 0, 0), leave_tx(k, 0); }\n")]),
    "a refused plan counts as planned": ("later", [(C, "k->at = AT_STATEMENT, k->plan = 0;", "k->at = AT_STATEMENT;")]),
    "a due call waits for the next beat": ("later", [(C, "t->timer.wake = t->first, later(&t->timer);", "t->timer.wake = t->first;")]),
    "a later plan pushes back the one that is due": ("later", [(C, "if (!t->first || due < t->first) t->first = due;", "t->first = due;"), ("runner/plan.c", "        planned_saved(k->a, k->due);", "        ;")]), # alone it does no harm: the job asks after every plan, and brings the earlier time back
    "the job gets its usual period whatever waits": ("later", [("runner/store.c", "(int64_t)plan_beat(k->a)", "(int64_t)set.wake_ms")]),
    "an old answer starts a planned call again": ("later", [(C, "    if (t->begun != t->asked) { planned_look(a); return; }\n", "")]),
    "a call that is planned while the table is read is forgotten": ("later", [(C, "    t->first = t->added; //", "    t->first = 0; //")]),
    "the job does not start a row whose time was forgotten": ("later", [("runner/plan.c", "        planned_saved(k->a, k->due);", "        ;")]),
    "beside an open call the job does not look at the table": ("later", [(R, "(a->plans || set.plans) && a->wake_up", "a->plans && a->wake_up")]),
    "a call with a number cannot plan": ("later", [(R, "if (set.plans && k->kept)", "if (0)")]),
    # the seal of a row, docs/seal.md
    "rows are saved without a seal": ("sealed", [(C, "    if (row_keys.n) seal_make(&row_keys, SEAL_CALL, l->text[C_OWNER].p, &t, 1, s);\n    else sha256(t.p, t.n, s);\n    put(&l->text[C_SEAL], s, row_keys.n ? SEAL_BYTES : 32);", "    sha256(t.p, t.n, s), put(&l->text[C_SEAL], s, 32);")]),
    "a damaged line keeps its owner": ("sealed", [(C, "            put(&n->text[C_OWNER], &a->owner, 32);\n", "")]),
    "a damaged line keeps its build": ("sealed", [(C, "            if (n->text[C_BUILD].n != 16) put(&n->text[C_BUILD], place_build(), 16);\n", "")]),
    "a row is sealed as something else": ("sealed", [(C, "seal_make(&row_keys, SEAL_CALL,", "seal_make(&row_keys, SEAL_ROW,"), (C, "seal_check(&row_keys, SEAL_CALL,", "seal_check(&row_keys, SEAL_ROW,")]),
    "the log does not say that the key is missing": ("sealed", [(C, '". No FROZEN_KEY is set here"', '""')]),
    "a wrong seal counts": ("sealed", [(C, "        return v == SEAL_GOOD;", "        return v != SEAL_OTHER_KEY;")]),
    "a row under another key counts as damaged": ("sealed", [(C, 'if (v == SEAL_OTHER_KEY) *stays = "other_key";', "")]),
    "a row without a seal is taken": ("sealed", [(C, "row_keys.n && !row_unsealed) { *stays", "0) { *stays")]),
    "FROZEN_UNSEALED does nothing": ("sealed", [(C, "row_keys.n && !row_unsealed) { *stays", "row_keys.n) { *stays")]),
    "a row of another namespace counts as damaged": ("sealed", [(C, "    else if (elsewhere) r.state = OPEN, e->stays = 0;\n", "")]),
    "who asks for a row that stays waits for ever": ("sealed", [(C, "    if (e && e->stays && w->kind != NEEDED) { unknown(w); return; }\n", "")]),
    "who sends a number that is under another key hears what the row says": ("sealed", [(C, "told_stays(e), r.state = DAMAGED;", "told_stays(e);")]),
    "who looks at a row that stays hears what it says": ("sealed", [(C, "    if (e.stays) told_stays(&e), unknown(w);\n    else if", "    if"), (C, "    else if (e->stays) r.state = OPEN, r.due = 0, r.mine |= l->text[C_OWNER].n != 32; // an owner that is cut is nobody's: the row is named and keeps the job here\n", "    else if (e->stays && s == ROW_OPEN) r.state = OPEN, r.due = 0;\n    else if (e->stays) r.state = ENDED, r.value = \"v\";\n")]),
    "a planned row under another key starts": ("sealed", [(C, "            if (e->stays) told_stays(e);\n            else if (r.state", "            if (r.state")]),
    # ending a call by its number
    "a call that is cancelled before it comes leaves no row": ("cancel", [(C, "    if (insert(t, a, &e, w, me)) op_refused(me);\n    line_free(n);", "    struct buf o[4] = {{0}, n->text[C_GROUP], n->text[C_CODE], n->text[C_MESSAGE]};\n    outcome(w, 1, o), a->calls--, free((void *)(me & ~1ull));")]),
    "who cancels a call that ends in the meantime hears nothing": ("cancel", [(C, "for (struct name *w; (w = names_find(&t->ends, e->number));)", "for (struct name *w; 0;)")]),
    "an answer goes to somebody else who asked for the same number": ("other", [(C, "    while (n && conn && strcmp(WANT(n)->conn, conn)) n = names_again(n);\n", "")]),
    "a cancel does not wait for the commit on its way": ("cancel", [(C, "(t->d->ticket || t->d->queue.n || t->d->alarm != SET)", "0")]),
    "a cancelled call goes on computing": ("cancel", [(D, "        if (is_running(d, call)) ACT(A_KILL, d->run, .call = (char *)call), stop_running(d);\n        struct pair *p = take(&d->ready, call);\n        if (p) drop(p);", "")]),
    "a cancel is recorded without its reason": ("cancel", [(C, "        int cancelled = !strcmp(c->fault ? c->fault : \"\", CANCELLED_FAULT);", "        int cancelled = 0;")]),
    "a request that comes after its cancel is another input": ("cancel", [(C, "else if (!l->text[C_INPUT].n) r.input = 0;", ";")]),
    # rows of a kind that this server does not know
    "a state that is not known counts as open": ("unknown", [(C, 'return "state";', "return 0;")]),
    "a row that is not known is ended": ("unknown", [(C, "    else if (e->stays) r.state = OPEN, r.due = 0, r.mine |= l->text[C_OWNER].n != 32; // an owner that is cut is nobody's: the row is named and keeps the job here\n", "    else if (e->stays) r.state = DAMAGED, r.mine = 1;\n")]),
    "a row that is not known is told to one who looks": ("unknown", [(C, "    if (e.stays) told_stays(&e), unknown(w);\n", "    if (e.stays) outcome(w, 1, e.out);\n")]),
    "the sweep forgets answers that are not known": ("unknown", [(C, "AND number NOT GLOB '\" ASKED \"*' AND (SELECT life FROM _life) = ? AND \" JUDGED)", "AND number NOT GLOB '\" ASKED \"*' AND (SELECT life FROM _life) = ? AND (? + length(?) >= 0)\")")]),
    "a row that is not known is not named": ("unknown", [(C, "        if (e->stays) told_stays(e);\n        else if (r.state", "        if (e->stays) ;\n        else if (r.state")]),
    "a place that cannot be judged counts as a missing image": ("unknown", [(C, 'strcmp(why, "other_build") ? why : 0', "0")]),
    "a seal that is too short for any kind stays": ("sealed", [(C, "l->text[C_SEAL].n > SEAL_BYTES)", "l->text[C_SEAL].n && l->text[C_SEAL].n != 32 && l->text[C_SEAL].n != SEAL_BYTES)")]),
    "a planned row is only looked for by its owner": ("hidden", [(C, "if (!r.mine) { other_owner(t, &e->row), kept_drop", "if (!r.mine || r.state == DAMAGED && memcmp(e->row.text[C_OWNER].p, &a->owner, 32)) { kept_drop"), (C, "        if (!r.mine || (planned && r.state != DAMAGED))", "        if (!r.mine || planned)")]),
    "a row of another kind whose owner is cut stays without a word": ("hidden", [(C, ", r.mine |= l->text[C_OWNER].n != 32;", ";")]),
    "a planned row whose time is no number is the next one": ("hidden", [(C, "v[C_DUE].kind == RK_SQL_INTEGER && v[C_DUE].integer > t->read", "(v[C_DUE].kind != RK_SQL_INTEGER || v[C_DUE].integer > t->read)")]),
    "a copy does not note whose the planned rows are": ("hidden", [(C, "if (!r.mine && planned) other_owner(t, &e->row);", "")]),
    "a start does not read the planned row that is due last": ("hidden", [(C, "ORDER BY due DESC, number DESC LIMIT 1", "ORDER BY due DESC, number DESC LIMIT 0")]),
    "a planned row that is due at 0 counts as none": ("hidden", [(C, "max(1, (SELECT min(due) FROM _calls WHERE state = 4))", "(SELECT min(due) FROM _calls WHERE state = 4)")]),
    "a step that is no number matches nothing": ("hidden", [(C, "(step = ? OR (? AND typeof(step) <> 'integer'))", "(step = ? OR (? AND 0))")]),
    "a number that is a blob is asked for as a text": ("hidden", [(C, ".kind = l->blob ? RK_SQL_BLOB : RK_SQL_TEXT", ".kind = RK_SQL_TEXT")]),
    "an empty number is written as none": ("hidden", [(C, "    if (i == C_NUMBER) return", "    if (i == C_NUMBER && l->text[i].n) return")]),
    "a damaged number goes by the name of another row": ("hidden", [(C, "if (n->kind == RK_SQL_TEXT && len && !memchr(n->bytes.ptr, 0, len)) return", "if (len) return")]),
    "a cut row under a key that is not here stays": ("hidden", [(C, "else if (line_cut(l)) e->stays = 0, whole = 0;", "else if (0) ;")]),
    "a longer seal counts as damaged": ("unknown", [(C, 'return "kind_of_seal";', "return 0;")]),
    "another form of a place is not noticed": ("unknown", [(C, ' && place_unknown(&place)) e->stays = "place", built = 0;', ") ;"), (C, 'e->stays = !strcmp(why, "format") ? "place" : strcmp(why, "other_build") ? why : 0, built', "built")]),
    # what one caller can do to the others (docs/callers-judged.md)
    "whoever waits is never let go": ("crowd", [(C, "    if (!w->until || (t->patience.slot", "    return;\n    if (!w->until || (t->patience.slot")]),
    "an accept loses the request that it needs": ("crowd", [(C, "w->until <= now && decide_waits(t->d, w->conn, w->number)", "w->until <= now")]),
    "a full actor refuses a cancel": ("crowd", [(C, "a->table && a->table->cancels < MOST_CANCEL;", "0;")]),
    "any number of cancels gets in": ("crowd", [(C, "a->table && a->table->cancels < MOST_CANCEL;", "1;")]),
    "a cancel that has gone still counts": ("crowd", [(C, "w->a->table->cancels--;", ";")]),
    "any number may wait at one call": ("crowd", [(C, "    return n == MOST_WAIT;", "    return 0;")]),
    "all fetch at once": ("crowd", [(C, "if (t->looking < MOST_LOOK) {", "if (1) {")]),
    "the line of those who fetch stands still": ("crowd", [(C, "    while (t->looks.n && t->looking < MOST_LOOK", "    while (0 && t->looks.n && t->looking < MOST_LOOK")]),
    "somebody who fetched keeps the place": ("crowd", [(C, "    t->looking--;\n    if (t->lining)", "    if (t->lining)")]),
    "those in the line are forgotten when the table closes": ("crowd", [(C, "(w = want_take(&t->looks, 0, 0));) unknown(w);", "0;) unknown(w);")]),
    "the time of those who wait goes on after the table is closed": ("crowd", [(C, "    if (t->patience.slot) not_later(&t->patience);\n    t->closing", "    t->closing")]),
    # a commit that the database refuses (docs/refused-commit.md)
    "a refused commit counts as a doubt": ("refused", [(C, "!r && (what == O_COMMIT || what == O_SAVE && k && store_event(c, AT_SAVE) == EV_EXPIRED) ? commit_refused(c) : 0;", "0;")]),
    "a doubt counts as a refused commit": ("refused", [(C, "commit_refused(c) : 0;", "commit_refused(c) ?: \"the database refused to commit this write: a deferred foreign key is broken; nothing of it is there\" : 0;")]),
    "the reason of a refusal is looked for anywhere in the text": ("refused", [("runner/store.c", "ends_with(why, known[i].end)", "memmem(why.ptr, why.len, known[i].end, strlen(known[i].end) - 2)")]),
    "every internal error is a refusal": ("refused", [("runner/store.c", "ends_with(why, known[i].end)", "1")]),
    "an error that says refused is believed although the commit happened": ("refused", [(C, "    if (what != O_COMMIT && !rows) { t->flying = 0, on_fenced", "    if (what != O_COMMIT && !rows) { committed(a); return; }\n    if (0) { t->flying = 0, on_fenced")]),
    "every refusal is told as a broken foreign key": ("refused", [(C, "S(why));\n        ahead_drop(k), save(k);", "S(\"the database refused to commit this write: a deferred foreign key is broken; nothing of it is there\"));\n        ahead_drop(k), save(k);")]),
    "a refusal is told before it is saved": ("refused", [(C, "        ahead_drop(k), save(k);\n", "        for (struct want *w = t->wants; w; w = w->next) if (w->reply && !strcmp(w->number, e->number)) { rk_reply_error(rt, w->reply, S(\"wall\"), S(\"not_committed\"), S(\"the database refused to commit this write: a deferred foreign key is broken; nothing of it is there\"), (rk_str){0}, 0); w->reply = 1; break; }\n        ahead_drop(k), save(k);\n")]),
    "a refused commit counts as done": ("refused", [(C, "        ahead_drop(k), save(k);\n        return;\n", "        committed(a);\n        return;\n")]),
    "the program is not told that its commit was refused": ("refused", [(C, "        ahead_drop(k), save(k);\n", "        ans.n = 0, num(&ans, 0), num(&ans, 0), num(&ans, 0), ahead_drop(k), save(k);\n")]),
    "a refused commit ends the call without a word to its program": ("refused", [(C, "S(why));\n        ahead_drop(k), save(k);\n", "S(why));\n        struct buf b = {0};\n        raw(&b, ans.p + 8, ans.n - 8), take_outcome(e, 1, &b), free(b.p), e->early = 1, after(t, e, 2), end_line(e), finish_line(e);\n        u me = op_new(a, O_ONE, 0);\n        if (update(t, a, e, 0, me)) op_refused(me);\n")]),
    # a wait in the commit of the write before it (docs/join-wait-numbered.md)
    "a wait has a commit of its own": ("joined", [(P, "look_ahead(k, AT_ONCE, set.join_wait)", "look_ahead(k, AT_ONCE, 0)")]),
    "waits are joined, unasked": ("joined", [("runner/settings.c", '"FROZEN_JOIN_WAIT", 0, 0, 1', '"FROZEN_JOIN_WAIT", 1, 0, 1')]),
    "the table is not told that it is a wait": ("joined", [(C, "            if (e->rests) { e->run = x->n, on_effect(t->d, e->number, e->run, (struct change){WAIT, .payload = \"p\"}); break; }", "            e->rests = 0;")]),
    "the table is told of a write that waits": ("joined", [(C, "on_committed(t->d, t->ticket, e->rests ? 0 : e->row.n[C_DUE])", "e->rests = 0, on_committed(t->d, t->ticket, e->row.n[C_DUE])")]),
    "a write and its wait are one step": ("joined", [(C, "after(t, e, how ? 2 : 1);", "after(t, e, how && !e->rests ? 2 : 1);")]),
    "a cancel after a joined wait writes nothing": ("joined", [(C, "        if (e->early) { // it is in the database", "        if (e->early || e->rests) { // it is in the database"), (C, "            e->early = 0;\n            on_committed", "            e->early = e->rests = 0;\n            on_committed")]),
    "a cancel leaves the mark of a joined wait": ("joined", [(C, "        e->rests = 0; // cancelled before it began to wait: this end is not there yet\n", "        if (e->rests) { on_committed(t->d, x->n, 0); return; }\n")]),
    "the row of a joined wait is the place before it": ("joined", [(P, "save(k, &k->ahead, step, k->due, 0, out)", "save(k, &k->c, step, k->due, 0, out)")]),
    "a joined wait is saved with an answer": ("joined", [(P, "save(k, &k->ahead, step, k->due, 0, out)", "save(k, &k->ahead, step, k->due, 1, out)")]),
    "the row of a joined wait does not say until when": ("joined", [(C, "n->n[C_DUE] = k->due, place_save_ahead", "place_save_ahead")]),
    "the call before the wait goes on after it": ("joined", [("runner/ahead.c", "    wall_drop(&k->c);\n    k->c = k->ahead;\n", "    wall_drop(&k->ahead);\n")]),
    "a joined wait counts from before its commit": ("joined", [("runner/ahead.c", "    if (k->due < due)\n        k->due = due;\n", "")]),
    "a copy runs on over the clock": ("joined", [("runner/ahead.c", "        if (c.state != W_DOOR || first != 27 ||", "        if (c.state == W_DOOR && (first == 22 || first == 23)) { static char zero[16]; in = zero, n = sizeof zero; continue; }\n        if (c.state != W_DOOR || first != 27 ||")]),
    "short waits before a joined one are not added up": ("joined", [("runner/ahead.c", "(wait += ns) > SHORT_WAIT", "(wait += ns) > 2 * SHORT_WAIT")]),
    "the inputs of numbered calls are not counted": ("inputs", [(C, "+ w->start.cap); }", "); }"), (C, "n += e->row.text[i].cap + e->next.text[i].cap;", "n += 0;")]),
    "an accepted input is not counted": ("inputs", [(C, "n += e->row.text[i].cap + e->next.text[i].cap;", "n += 0;")]),
    "a waiting request does not count its input": ("inputs", [(C, "+ w->start.cap); }", "); }")]),
    "a call that has ended still counts": ("inputs", [(C, "    counts(t->a, &e->counted, 0);\n", "")]),
    "a request that was answered still counts": ("inputs", [(C, "    counts(w->a, &w->counted, 0);\n", "")]),
    "a full actor turns away who has a call there": ("inputs", [(C, " && !open_here(a->table, number)) {", ") {")]),
    "a full actor tells nobody an outcome": ("inputs", [(C, "if (kind == SEND && a->bytes >", "if (kind != CANCEL && a->bytes >")]),
    "a repeat keeps its input": ("inputs", [(C, "        if (r && !over(r)) start_done(w);\n", "")]),
    "a call that waits holds its place twice": ("inputs", [(C, "            place_lend(t, e);\n", "")]),
    "a call runs on without its row": ("wall", [(C, "            place_back(t, e);\n", "")]),
    "the place that comes back is that of an earlier step": ("wall", [(C, "    place_save(e->k, e->row.n[C_STEP], e->row.n[C_DUE], 0, p), kept_counts(t, e);", "    place_save(e->k, e->row.n[C_STEP] - 1, e->row.n[C_DUE], 0, p), kept_counts(t, e);")]),
    "whoever waits keeps the input of an accepted call": ("inputs", [(C, "start_done(WANT(w));", ";")]),
    "a call keeps its input after its first save": ("inputs", [(C, "    free(e->next.text[C_PLACE].p), e->next.text[C_PLACE] = (struct buf){0}, trim(", "    trim(")]),
    "the copy of an earlier try is not freed": ("joined", [("runner/ahead.c", "            ahead_drop(k); // of an earlier try, if storage was too busy for the commit\n", "")]),
    "a short wait before a joined one does not count": ("joined", [("runner/ahead.c", "k->rest_ns = wait + ns;", "k->rest_ns = ns;")]),
    "a wait whose row was refused counts as saved": ("joined", [(C, "    e->rests = how == RESTS, e->early = how && how != RESTS;", "    e->rests |= how == RESTS, e->early = how && how != RESTS;")]),
    "a joined wait is saved outside the transaction of the write": ("joined", [(C, "    if (update(t, k->a, e, k->tx, me)) op_refused(me);\n}\nconst char *calls_event", "    if (update(t, k->a, e, e->rests ? 0 : k->tx, me)) op_refused(me);\n}\nconst char *calls_event")]),
    "the build is not checked": ("build", [("calls/place.c", "{ return program(build) != 0; }", "{ return true; }")]),
}
# The same faults again, and now history/check.py must be the one that names them: these are its rules for requests and planned calls.
# The job starts a row whose time was forgotten (docs/overdue.md), so a mistake in the first way only makes calls late. These take the second way out
# as well, or the test could not tell whether the first one works.
ONE_WAY = ("runner/plan.c", "        planned_saved(k->a, k->due);", "        ;")
for name in ("a start does not look for planned rows", "a planned row that is due at 0 counts as none", "a planned row and its step are two transactions"): FAULTS[name][1].append(ONE_WAY)
NAMED = {
    "judged: a new number on resume": ("a new number on resume", "A22"),
    "judged: a saved event is not sent again after a start": ("a saved event is not sent again after a start", "A22"),
    "judged: a planned row and its step are two transactions": ("a planned row and its step are two transactions", "A22"),
    "judged: a due row is never looked for": ("a start does not look for planned rows", "A22"),
}
FAULTS.update({n: FAULTS[of] for n, (of, _) in NAMED.items()})
FAULTS["judged: a planned call starts before its time"] = ("later", [(C, "    int64_t now = wallclock();\n    if (t->first > now) {\n", "    int64_t now = wallclock() + 200000000;\n    if (t->first > now) {\n"), (C, "t->timer.wake = t->first, later(&t->timer);", "t->timer.wake = t->first - 200000000, later(&t->timer);")])
NAMED["judged: a planned call starts before its time"] = (0, "A11")


def one(name):
    mode, edits = FAULTS[name]; word = NAMED.get(name, (0, ""))[1]
    with tempfile.TemporaryDirectory() as t:
        shutil.copytree(ROOT + "/calls", t + "/calls"); shutil.copytree(ROOT + "/runner", t + "/runner")
        for file, old, new in edits:
            p = f"{t}/{file}"; s = open(p).read()
            if s.count(old) != 1: return name, mode, False, f"the planted place occurs {s.count(old)} times in {file}"
            open(p, "w").write(s.replace(old, new))
        b = subprocess.run(["bash", ROOT + "/calls/build.sh"], env=dict(os.environ, SRC=t, OUT=t + "/server"), capture_output=True, text=True)
        if b.returncode: return name, mode, False, "does not build: " + b.stderr[-300:]
        env = dict(os.environ, SERVER=t + "/server", JOBS="1", SHOW="1", KINDS="99" if word else "1", **({"JUDGED": "1"} if word else {}))  # the rule may not be the most frequent reason
        for shard in ("0/40", "0/8", "3/8", "1/2", "0/2"):  # a few stories spread over the mode first, all of them last
            r = subprocess.run([sys.executable, ROOT + "/tests/calls/run.py", mode], env=dict(env, SHARD=shard), capture_output=True, text=True)
            if ": RED" in r.stdout and word in r.stdout: return name, mode, True, next(l for l in r.stdout.splitlines()[1:] if word in l).strip()
            said = [l for l in r.stderr.splitlines() if "stand-in: a" in l]  # it broke off already in the run that nothing disturbs
            if said and not word: return name, mode, True, said[0][:100]
        return name, mode, False, (r.stdout + r.stderr[-300:]).strip()


if __name__ == "__main__":
    t = time.time(); names = [n for n in FAULTS if not sys.argv[1:] or any(a in n or a == FAULTS[n][0] for a in sys.argv[1:])]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool: got = []; [(got.append(r), print(f"{'red  ' if r[2] else 'MISSED'} {r[0]}  ({r[1]}: {r[3]})", flush=True)) for r in pool.map(one, names)]
    missed = [r for r in got if not r[2]]
    print(f"{len(got)} faults, {len(missed)} missed, {time.time() - t:.0f} s"); sys.exit(bool(missed))
