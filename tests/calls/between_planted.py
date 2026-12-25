#!/usr/bin/env python3
"""Takes one rule of the requests between actors, or of the seals, after another out, in a copy; the test that is named beside it must
turn red. A fault that nothing notices is reported, and the exit code is 1.   [NAME]...  JOBS=n (2)"""
import os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
C, O, S, D, W, R, M = "calls/calls.c", "calls/other.c", "calls/seal.c", "calls/decide.c", "calls/watching.c", "runner/dispatch.c", "runner/server.c"
SENT = "asked_write(&n->text[C_PLACE], S(c->child), (rk_str){e->request.p, e->request.n}, &place), free(place.p);"
AGAIN = "else send_request(s, (100ull << (s->tries < 7 ? s->tries++ : 7)) + arc4random() % 100);"
FAULTS = {
    # saved before it is sent, and the same each time
    "a request is sent before it is saved": ("stops", [(C, SENT, SENT + "\n        { struct buf b = {0}; struct request q; request_read((rk_str){e->request.p, e->request.n}, &q); request_args(&b, &q, S(c->child), &a->owner); post(TO_NAMED, q.whom, strndup(q.action.ptr, q.action.len), (uint8_t *)b.p, b.n, 0, 0, 0); }")]),
    "the number contains the life": ("stops", [(C, "    request_args(&b, &q, x.child, &s->a->owner);", "    ((char *)x.child.ptr)[60] = 'a' + s->a->table->life % 6; request_args(&b, &q, x.child, &s->a->owner);")]),
    "the number contains the attempt": ("odd", [(C, "    request_args(&b, &q, x.child, &s->a->owner);", "    if (s->tries) ((char *)x.child.ptr)[60] = 'a' + s->tries; request_args(&b, &q, x.child, &s->a->owner);")]),
    "two requests of one call have one number": ("stops", [(O, "txt(&b, call, strlen(call)), num(&b, step);", "txt(&b, call, strlen(call));")]),
    "the number does not say whose it is": ("stops", [(O, "    raw(&b, o, sizeof *o), txt(&b, call", "    txt(&b, call")]),
    "a saved request may have any number": ("forged", [(C, "!asked_read(&l->text[C_PLACE], &x) || memcmp(x.child.ptr, e->child, CHILD)", "!asked_read(&l->text[C_PLACE], &x)")]),
    "after a start nobody sends the request again": ("stops", [(D, "        ACT(A_REQUEST, .call = r->call, .child = r->child, .to = r->to, .input = r->child_input);", "")]),
    # replies
    "a request that was lost is not sent again": ("odd", [(C, AGAIN, ";")]),
    "silence is a failure": ("odd", [(C, AGAIN, "else on_answer(a->table->d, e->number, e->row.text[C_PLACE].n ? e->child : \"\", 0, \"f\"), pump(a);")]),
    "half a reply counts": ("odd", [(O, "    if (!n || cbor_skip(p, n, 0) != n) return 0; // a broken reply says nothing\n", "")]),
    "the outcome of a request is not saved": ("stops", [(C, "else raw(&k->pend, e->said.p, e->said.n);", "else raw(&k->pend, e->said.p, e->said.n - 1);")]),
    "an answer that does not fit goes to the computer": ("large", [(O, "if (value.len + 16 > WALL_BOX)", "if (0)")]),
    "an error that does not fit goes to the computer": ("large", [(O, "if (out->n > WALL_BOX)", "if (0)")]),
    "the reply of a server without calls counts as nothing": ("large", [(O, "        return 2;\n    }\n    if (cbor_is(word, \"answered\"))", "        return 0;\n    }\n    if (cbor_is(word, \"answered\"))")]),
    "a request that is over is still sent": ("stops", [(C, "!memcmp(q.child.ptr, x->child, CHILD))) stop_sending(i);", "!memcmp(q.child.ptr, x->child, CHILD))) (void)0;")]),
    # kept until the asker confirms
    "an answer for another actor goes after a week": ("late", [(C, "AND number NOT GLOB '\" ASKED \"*' ", "")]),
    "nobody says thanks": ("thanks", [(C, "if (from_text(&whom, x->to)) thanks_args", "if (0) thanks_args")]),
    "thanks are said before the reply is saved": ("stops", [(C, "            on_answer(a->table->d, e->number, child,", "            { struct request q; struct buf t = {0}; request_read(x.request, &q); thanks_args(&t, S(child), &a->owner); post(TO_NAMED, q.whom, \"_thanks\", (uint8_t *)t.p, t.n, 0, 0, 0); }\n            on_answer(a->table->d, e->number, child,")]),
    "the number goes with the thanks": ("thanks", [(C, "        if (rk_sql_execute(rt, a->h, S(\"UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL \"\n                                       \"WHERE number = ?", "        if (rk_sql_execute(rt, a->h, S(\"DELETE FROM _calls \"\n                                       \"WHERE number = ?")]),
    "thanks end a call that still runs": ("deadline", [(C, "\"WHERE number = ? AND state IN (1, 2) AND", "\"WHERE number = ? AND state IN (0, 1, 2) AND")]),
    # the deadline
    "a deadline is not kept": ("deadline", [(C, ".dated = q.deadline_ms > 0,", ".dated = 0,")]),
    "a deadline is a second longer": ("deadline", [(C, "n->n[C_DUE] = c->dated ? wallclock() + c->wait : 0;", "n->n[C_DUE] = c->dated ? wallclock() + c->wait + 1000000000 : 0;")]),
    "a deadline begins again after a start": ("deadline", [(C, "r.child_input = \"i\";", "r.child_input = \"i\", r.due = l->n[C_DUE] ? wallclock() + 900000000 : 0;")]),
    # seals
    "the seal of a request is not checked": ("forged", [(C, "|| !seal_good(how, \"ask\", &a->owner, S(both), 0)", "")]),
    "the seal of a request does not cover its input": ("forged", [(O, "both[CHILD] = ' ', request_input(q, both + CHILD + 1);", "both[CHILD] = ' ', memset(both + CHILD + 1, 'x', 64), both[CHILD + 65] = 0;"), (C, "both[CHILD] = ' ', request_input(&q, both + CHILD + 1);", "both[CHILD] = ' ', memset(both + CHILD + 1, 'x', 64), both[CHILD + 65] = 0;")]),
    "the seal of a request does not cover its action": ("forged", [(O, "    txt(&b, q->action.ptr, q->action.len), raw(&b, q->args.ptr", "    raw(&b, q->args.ptr")]),
    "a caller may use the numbers of servers": ("forged", [(C, "(kind != THANKS && !asked && number.len >= 4 && !memcmp(number.ptr, ASKED, 4))", "0")]),
    "the seal of thanks is not checked": ("forged", [(C, " && seal_good(how, \"thanks\", &a->owner, number, 0)", "")]),
    "a seal does not say what for": ("forged", [(S, "txt(&b, what, strlen(what)), txt(&b, bytes, n);", "txt(&b, bytes, n);")]),
    "a seal does not say which key": ("forged", [(S, "raw(&b, \"frozen seal 1\", 13), num(&b, nr),", "raw(&b, \"frozen seal 1\", 13),")]),
    "only the first key is accepted": ("forged", [(S, "    return words(key, what", "    return key == seal_first() && words(key, what")]),
    "the seal of a visit is not checked": ("forged", [(C, " || !seal_good(s, \"visit\", &a->owner, id, nr)", "")]),
    "the watcher does not check seals": ("watcher forged", [(W, " && seal_good(s, store ? \"store\" : \"remove\", &a->owner, whom, x)", "")]),
    # secrets and settings
    "the token is in a message": ("secret", [(C, "        case A_REQUEST:\n", "        case A_REQUEST:\n            fprintf(stderr, \"asking with %s\\n\", getenv(\"RIVET_TOKEN\"));\n")]),
    "the address is in the saved row": ("secret", [(C, "        n->n[C_DUE] = c->dated ? wallclock() + c->wait : 0;", "        n->n[C_DUE] = c->dated ? wallclock() + c->wait : 0, put(&n->text[C_MESSAGE], getenv(\"RIVET_ENDPOINT\"), 26);"), (C, "    if (!l->text[i].n && l->n[C_STATE]", "    if (i == C_MESSAGE && l->n[C_STATE] == 0 && l->text[i].n) return (rk_sql_value){.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)l->text[i].p, l->text[i].n}};\n    if (!l->text[i].n && l->n[C_STATE]")]),
    "it goes on without a key": ("off", [(M, "        if (why) {", "        if (0) {")]),
    "a call without a number asks": ("off", [(R, "const char *bad = !k->kept ?", "const char *bad = 0 ?")]),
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
