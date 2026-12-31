#!/usr/bin/env python3
"""Takes one rule of the requests between actors, or of the seals, after another out, in a copy; the test that is named beside it must
turn red. A fault that nothing notices is reported, and the exit code is 1.   [NAME]...  JOBS=n (2)"""
import os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
C, O, S, D, W, R, M = "calls/calls.c", "calls/other.c", "calls/letter.c", "calls/decide.c", "calls/watching.c", "runner/dispatch.c", "runner/server.c"
SENT = "asked_write(&n->text[C_PLACE], S(c->child), (rk_str){e->request.p, e->request.n}, &place), free(place.p);"
AGAIN = "send_request(s, (100ull << (s->tries < 7 ? s->tries++ : 7)) + arc4random() % 100);"
FAULTS = {
    # saved before it is sent, and the same each time
    "a request is sent before it is saved": ("stops", [(C, SENT, SENT + "\n        { struct buf b = {0}; struct request q; request_read((rk_str){e->request.p, e->request.n}, &q); request_body(&b, &q, S(c->child), S(t->id), S(e->number)); letter_send(&a->owner, TO_NAMED, q.whom, strndup(q.action.ptr, q.action.len), &b, 0, 0, 0, 0); }")]),
    "the number contains the life": ("stops", [(C, "    request_body(&b, &q, x.child, S(s->a->table->id), S(s->e->number));", "    ((char *)x.child.ptr)[60] = 'a' + s->a->table->life % 6; request_body(&b, &q, x.child, S(s->a->table->id), S(s->e->number));")]),
    "the number contains the attempt": ("odd", [(C, "    request_body(&b, &q, x.child, S(s->a->table->id), S(s->e->number));", "    if (s->tries) ((char *)x.child.ptr)[60] = 'a' + s->tries; request_body(&b, &q, x.child, S(s->a->table->id), S(s->e->number));")]),
    "two requests of one call have one number": ("stops", [(O, "txt(&b, call, strlen(call)), num(&b, step);", "txt(&b, call, strlen(call));")]),
    "the number does not say whose it is": ("stops", [(O, "    raw(&b, o, sizeof *o), txt(&b, call", "    txt(&b, call")]),
    "a saved request may have any number": ("forged", [(C, "!asked_read(&l->text[C_PLACE], &x) || memcmp(x.child.ptr, e->child, CHILD)", "!asked_read(&l->text[C_PLACE], &x)")]),
    "after a start nobody sends the request again": ("stops", [(D, "        ACT(A_REQUEST, .call = r->call, .child = r->child, .to = r->to, .input = r->child_input);", "")]),
    "after a deploy a call that asked goes on in the new program": ("deploys", [(C, "    place_program(k, &e->row.text[C_BUILD]);", "    ;")]),
    "a call asks although its program is not there": ("deploys", [(D, "    else if (!r->runnable) return; // the image", "    else if (!r->runnable && r->state != ASKING) return; // the image")]),
    "the image of a call that asks is back and nobody is told": ("alone", [(C, "r->state != WAITING && r->state != ASKING)) continue;", "r->state != WAITING)) continue;")]),
    "after a deploy a call that asked waits for its old server": ("deploys", [("calls/place.c", "return strcmp(b, again) ? 0 : images_get(id);", "return strcmp(b, again) || id != wall_image ? 0 : images_get(id);")]),
    "a call that asks is saved as if it were memory": ("frames", [("calls/place.c", "c->image, c->frame, c->nframe}", "c->image}")]),
    "a frame loses the answer of the other actor": ("frames", [("calls/place.c", "if (r.answered) raw(in, r.answer, r.len);\n    else num(in, 0);", "num(in, 0);")]),
    # the ID instead of the name, once it is known
    "whoever knows the ID asks by the name": ("recreated", [(C, "    const char *id = whom_of(s->e, x.child.ptr);", "    const char *id = 0;")]),
    "the ID is not saved": ("recreated", [(C, "    know(s->e, x.child, id);\n", "    know(s->e, x.child, id); return;\n")]),
    "a start does not read the ID": ("recreated", [(C, "if (child->bytes.len == CHILD) know(", "if (0) know(")]),
    "nobody says who it is": ("recreated", [(C, "int named = w && w->sealed &&", "int named = 0 &&")]),
    "thanks go to the name": ("recreated", [(C, "id = e ? whom_of(e, x->child) : 0;", "id = 0;")]),
    "the ID of one request counts for the next": ("recreated", [(C, "return e->whom && !memcmp(e->whose, child, CHILD) ? e->whom : 0;", "return e->whom;")]),
    "the IDs stay for ever": ("recreated", [(C, "{S(OLD_KNOWN), &life, 1}", "{S(\"SELECT 1\"), 0, 0}")]),
    # replies
    "a request that was lost is not sent again": ("alone", [(C, AGAIN, ";")]),
    "silence is a failure": ("odd", [(C, AGAIN, "on_answer(a->table->d, e->number, e->row.text[C_PLACE].n ? e->child : \"\", 0, \"f\"), pump(a);")]),
    "the outcome of a request is not saved": ("stops", [(C, "else raw(&k->pend, e->said.p, e->said.n);", "else raw(&k->pend, e->said.p, e->said.n - 1);")]),
    "an answer that does not fit goes to the computer": ("large", [(O, "if (value.len + 16 > WALL_BOX)", "if (0)")]),
    "an answer that makes the call too large is taken": ("large", [(C, "if (too_large(k, place_size(k, 1)))", "if (0)")]),
    "an error that does not fit goes to the computer": ("large", [(O, "if (out->n > WALL_BOX)", "if (0)")]),
    "a request that is over is still sent": ("alone", [(C, "!memcmp(q.child.ptr, x->child, CHILD)) stop_sending(e);", "!memcmp(q.child.ptr, x->child, CHILD)) (void)0;")]),
    # kept until the asker confirms
    "an answer for another actor goes after a week": ("late", [(C, "AND number NOT GLOB '\" ASKED \"*' ", "")]),
    "nobody says thanks": ("thanks", [(C, "if (from_text(&whom, x->to)) thank(", "if (0) thank("), (C, "if (over(&r) && r.mine) thank(", "if (0) thank(")]),
    "thanks are said before the reply is saved": ("stops", [(C, "            on_answer(a->table->d, e->number, child,", "            { struct request q; request_read(x.request, &q); thank(a, TO_NAMED, q.whom, child); }\n            on_answer(a->table->d, e->number, child,")]),
    "the number goes with the thanks": ("thanks", [(C, "        if (rk_sql_execute_batch(rt, a->h, (rk_sql_statement[]){{S(\"UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL \"\n                                       \"WHERE number = ?", "        if (rk_sql_execute_batch(rt, a->h, (rk_sql_statement[]){{S(\"DELETE FROM _calls \"\n                                       \"WHERE number = ?")]),
    "thanks change a row that is not known": ("forged", [(C, "WHERE number = ? AND state IN (1, 2) AND (SELECT life FROM _life) = ? AND \" JUDGED)", "WHERE number = ? AND state IN (1, 2) AND (SELECT life FROM _life) = ? AND (? + length(?) >= 0)\")")]),
    "thanks end a call that still runs": ("deadline", [(C, "\"WHERE number = ? AND state IN (1, 2) AND", "\"WHERE number = ? AND state IN (0, 1, 2) AND")]),
    "thanks are said once, and nobody asks": ("stops", [(C, "        ask_needed(a, q);\n", "")]),
    "an answer that came too late stays": ("deadline", [(C, "count_(set.asks ? ms : 0)", "count_(0)")]),
    "an asker says thanks although its call is open": ("late", [(C, "if (over(&r) && r.mine) thank(", "if (1) thank(")]),
    "a question about an answer finds nobody": ("stops", [(C, "INSERT INTO _askers (number, whom, call, again, pause) SELECT ?, ?, ?, ?, ? WHERE", "INSERT INTO _askers (number, whom, call, again, pause) SELECT ?, ? || 'x', ?, ?, ? WHERE")]),
    "the row about an answer stays": ("thanks", [(C, "DELETE FROM _askers WHERE number = ? AND", "DELETE FROM _askers WHERE number = ? || 'x' AND")]),
    "a late copy leaves an asker behind": ("thanks", [(C, "\"AND NOT EXISTS (SELECT 1 FROM _calls WHERE number = ?) ON CONFLICT", "\"AND ? <> '' ON CONFLICT")]),
    "an actor may sleep while its calls wait": ("alone", [(C, "    rk_actor_ctx_keep_awake_begin(rt, a->h, &k->awake, 0);\n", "")]),
    # the deadline
    "a deadline is not kept": ("deadline", [(C, ".dated = 1,", ".dated = 0,")]),
    "a request without a deadline waits for ever": ("deadline", [(C, ".dated = 1,", ".dated = q.deadline_ms > 0,")]),
    "a request without a deadline has one minute": ("deadline", [("runner/settings.c", "number(\"FROZEN_ASK_MS\", 3600000,", "number(\"FROZEN_ASK_MS\", 60000,")]),
    "a deadline is a second longer": ("deadline", [(C, "n->n[C_DUE] = c->dated ? wallclock() + c->wait : 0;", "n->n[C_DUE] = c->dated ? wallclock() + c->wait + 1000000000 : 0;")]),
    "a deadline begins again after a start": ("deadline", [(C, "r.child_input = \"i\";", "r.child_input = \"i\", r.due = l->n[C_DUE] ? wallclock() + 900000000 : 0;")]),
    # seals
    "no seal is checked": ("forged", [(S, "return BAD_LETTER;", "return GOOD_LETTER;")]),
    "a message may go to anybody": ("forged", [(S, "{l->to, 16}, {&n, 8}, {action, n}", "{l->to, 0}, {&n, 8}, {action, n}"), (S, "{l->to, 16}, {&n, 8}, {action.ptr, n}", "{l->to, 0}, {&n, 8}, {action.ptr, n}")]),
    "a message may do anything": ("forged", [(S, "{&n, 8}, {action, n}", "{&n, 0}, {action, 0}"), (S, "{&n, 8}, {action.ptr, n}", "{&n, 0}, {action.ptr, 0}")]),
    "a message may say anything": ("forged", [(S, "{action, n}, {body->p, body->n}", "{action, n}, {body->p, 0}"), (S, "{action.ptr, n}, {body->ptr, body->len}", "{action.ptr, n}, {body->ptr, 0}")]),
    "only the first key is accepted": ("forged", [(S, "    unsetenv(\"FROZEN_KEY\");", "    keys.n = keys.n > 1 ? 1 : keys.n, unsetenv(\"FROZEN_KEY\");")]),
    "a start does not ask about old answers": ("released", [(C, "if (!sweep(a)) read_rows(a);", "read_rows(a);")]),
    "messages of the servers need no seal": ("forged", [(C, "(!sealed && (visit || cbor_is(v->name, \"_thanks\") || cbor_is(v->name, \"_needed\")))", "0")]),
    "a caller may use the numbers of servers": ("forged", [(C, "|| (between && !sealed))", ")")]),
    "a sealed request may have any number": ("forged", [(C, "if (sealed && (!between || child.len != CHILD || ", "if (sealed && (")]),
    "a program sees a sealed message": ("forged", [(C, "        if (sealed) not_allowed(c); // no program ever sees a sealed message\n        return sealed;", "        return 0;")]),
    "any reply counts": ("forged", [(C, "good = ok > 0 && letter_answered((rk_str){(const char *)p, n}, &s->letter, &a->owner, &body)", "good = ok > 0 && (letter_answered((rk_str){(const char *)p, n}, &s->letter, &a->owner, &body), 1)")]),
    "a reply does not say to which message": ("forged", [(S, "{{l->random, 16}, {l->from, 16}, {l->to, 16}, {body->p, body->n}}", "{{l->random, 0}, {l->from, 16}, {l->to, 16}, {body->p, body->n}}"), (S, "{{l->random, 16}, {l->from, 16}, {l->to, 16}, {body->ptr, body->len}}", "{{l->random, 0}, {l->from, 16}, {l->to, 16}, {body->ptr, body->len}}")]),
    "every message has the same random": ("forged", [(S, "arc4random_buf(l->random, 16)", "memset(l->random, 7, 16)")]),
    "a reply is not sealed": ("forged", [(C, "    if (l) letter_answer(&s, l, &a->owner, b), free(b->p), *b = s;\n", "")]),
    "the watcher does not check seals": ("watcher forged", [(W, "a->named, &l, &body) == GOOD_LETTER &&", "a->named, &l, &body) != NO_LETTER &&")]),
    # secrets and settings
    "the token is in a message": ("secret", [(C, "        case A_REQUEST:\n", "        case A_REQUEST:\n            fprintf(stderr, \"asking with %s\\n\", getenv(\"RIVET_TOKEN\"));\n")]),
    "the address is in the saved row": ("secret", [(C, "        n->n[C_DUE] = c->dated ? wallclock() + c->wait : 0;", "        n->n[C_DUE] = c->dated ? wallclock() + c->wait : 0, put(&n->text[C_MESSAGE], getenv(\"RIVET_ENDPOINT\"), 26);"), (C, "    if (!l->text[i].n && i != C_INPUT && l->n[C_STATE]", "    if (i == C_MESSAGE && l->n[C_STATE] == 0 && l->text[i].n) return (rk_sql_value){.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)l->text[i].p, l->text[i].n}};\n    if (!l->text[i].n && l->n[C_STATE]")]),
    "it goes on without a key": ("off", [(M, "        if (why) {", "        if (0) {")]),
    "a call without a number asks": ("off", [(R, "const char *bad = !k->kept    ?", "const char *bad = 0    ?")]),
    "it asks although the setting is off": ("off", [(R, ": !set.asks ?", ": 0 ?")]),
}


def one(name):
    mode, edits = FAULTS[name]; test, mode = ("watcher.py", mode.split()[1]) if " " in mode else ("between.py", mode)
    with tempfile.TemporaryDirectory() as t:
        shutil.copytree(ROOT + "/calls", t + "/calls"); shutil.copytree(ROOT + "/runner", t + "/runner")
        for file, old, new in edits:
            p = f"{t}/{file}"; s = open(p).read()
            if s.count(old) != 1: return name, mode, False, f"its place occurs {s.count(old)} times in {file}"
            open(p, "w").write(s.replace(old, new))
        b = subprocess.run(["bash", ROOT + "/calls/build.sh"], env=dict(os.environ, SRC=t, OUT=t + "/server"), capture_output=True, text=True)
        if b.returncode: return name, mode, False, "does not build: " + b.stderr[-300:]
        env = dict(os.environ, SERVER=t + "/server", JOBS="1", SHOW="1", KINDS="1")
        for shard in ("0/60", "7/30", "1/8", "0/1"):  # a few stories first, all of them last
            r = subprocess.run([sys.executable, f"{ROOT}/tests/calls/{test}", mode], env=dict(env, SHARD=shard), capture_output=True, text=True); out = r.stdout.splitlines()
            red = next((l.strip() for l in out if l.startswith("  undisturbed")), None) or (out[1].strip() if ": RED" in r.stdout else None)
            if red: return name, mode, True, red[:170]
        return name, mode, False, (r.stdout + r.stderr[-300:]).strip()


if __name__ == "__main__":
    t = time.time(); names = [n for n in FAULTS if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]; missed = 0
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool:
        for r in pool.map(one, names): missed += not r[2]; print(f"{'red   ' if r[2] else 'MISSED'} {r[0]}  ({r[1]}: {r[3]})", flush=True)
    print(f"{len(names)} faults, {missed} missed, {time.time() - t:.0f} s"); sys.exit(bool(missed))
