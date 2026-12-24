#!/usr/bin/env python3
"""Removes one check of the table of calls after another, in a copy, and shows the test that turns red. A check whose removal
nothing notices is reported, and the exit code is 1.

usage: planted.py [NAME]...     JOBS=n: so many at once (2)"""
import os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run
ROOT = run.ROOT; C, W, D = "calls.c", "wake.c", "decide.c"

# name: (the mode that must notice, [(file, what is there, what takes its place)])
FAULTS = {
    "the input is not compared": ("other", [(D, "else if (r->input && r->state != DAMAGED && !same(r->input, input)) SAY(0, CONFLICT_FAULT);", "")]),
    "only the action's name is hashed": ("other", [(C, "txt(&h, v->name.ptr, v->name.len), raw(&h, arg[0], len[0]);", "txt(&h, v->name.ptr, v->name.len);")]),
    "an accept replaces the row that is there": ("again", [(C, "INSERT INTO _calls (", "INSERT OR REPLACE INTO _calls ("), (C, "ON CONFLICT (number) DO UPDATE SET number = excluded.number RETURNING", "RETURNING")]),
    "the outcome is told before its commit": ("told", [(C, "    e->failed = failed;\n    if (failed) set", "    e->failed = failed;\n    if (!failed) for (struct want *w = a->table->wants; w; w = w->next) if (w->reply && !strcmp(w->number, e->number)) { rk_reply_bytes(rt, w->reply, (rk_bytes){(const uint8_t *)x.ptr, x.len}, 0); w->reply = 1; break; }\n    if (failed) set"), (C, "e->early = k->tx && ends_here(k, e);", "e->early = 0;")]),
    "the last write is committed without the answer": ("told", [(C, "e->early = k->tx && ends_here(k, e);", "e->early = 0;")]),
    "a write and its place are two transactions": ("again", [(C, "    u me = op_new(a, k->tx ? O_SAVE : O_ONE, 0);", "    if (k->tx) rk_sql_tx_commit(rt, k->tx, 0, 0), rk_sql_tx_release(rt, k->tx, 0), k->tx = 0;\n    u me = op_new(a, k->tx ? O_SAVE : O_ONE, 0);")]),
    "a commit in doubt counts as done": ("lost", [(C, "            if (!r) failed(a);\n            else if (o.what != O_COMMIT && !rows)", "            if (!r) committed(a);\n            else if (o.what != O_COMMIT && !rows)")]),
    "a commit in doubt counts as a failure of the call": ("lost", [(C, 'reply_word(w, "unknown", "not known now; ask again with this number")', 'reply_word(w, "failed", "the call failed")')]),
    "a call that fails is not recorded": ("fails", [(C, "n->n[C_STATE] = e->failed ? ROW_FAILED : ROW_ANSWERED", "n->n[C_STATE] = e->failed ? ROW_OPEN : ROW_ANSWERED")]),
    "the reason of a failure is not recorded": ("fails", [(C, "!i == !e->failed ? e->out[i].n : 0", "!i ? e->out[i].n : 0")]),
    "answers go after six days": ("kept", [(C, "7ull * 86400", "6ull * 86400")]),
    "answers are never dropped": ("kept", [(C, "    if (w <= keep_ns() ||", "    if (1 ||")]),
    "the number goes with the answer": ("kept", [(C, '"UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "', '"DELETE FROM _calls "')]),
    "no job is ever set": ("nobody", [(W, "    if (wake_there(a)) wake_told(a, 1);\n    else if (!a->wake.busy) wake_send(a, W_SET);", "    wake_told(a, 1);")]),
    "the job is set after the accept": ("nobody", [(W, "    if (wake_there(a)) wake_told(a, 1);\n    else if (!a->wake.busy) wake_send(a, W_SET);", "    wake_told(a, 1);"),
        (C, "static void committed(struct actor *a) {\n", "static void wake_send(struct actor *, int);\nstatic void committed(struct actor *a) {\n    if (!a->wake.there && !a->wake.busy) wake_send(a, W_SET);\n")]),
    "the job goes while calls are open": ("nobody", [(C, "&& t->d->alarm == NO_ALARM;", ";")]),
    "the job stays for ever": ("nobody", [(W, "if (!a->wake.busy && wake_idle(a)) wake_send(a, W_COUNT);", "")]),
    "saved calls without a number get no job": ("plain", [(W, "if ((op != 26 && op != 27) || wake_there(a)) return 0;", "return 0;")]),
    "the job goes while a call without a number is saved": ("plain", [(W, "return !a->plain && ", "return "), (W, "&& !o->sql->cells[0].integer && wake_idle(a)", "")]),
    "an open call is not taken up at the start": ("nobody", [(D, "else if (r->state == OPEN) add(&d->ready, 0, r->call, 0, 0);", "")]),
    "a wait is not taken up at the start": ("nobody", [(D, "else if (r->state == WAITING) ACT(A_WAKE_AT, r->due, r->step, .call = r->call);", "else if (r->state == WAITING) return;")]),
    "a wait ends at once": ("again", [(C, "k->due = x->n, k->timer = 1;", "k->due = 0, k->timer = 1;")]),
    "the time a call has seen is not saved": ("clock", [(C, "n->n[C_ELAPSED] = elapsed(e);", "n->n[C_ELAPSED] = 0;")]),
    "a start does not begin a new life": ("again", [(C, "DO UPDATE SET life = life + 1, who", "DO UPDATE SET life = life, who")]),
    "a save does not check the life": ("fenced", [(C, "AND state NOT IN (1, 2, 3) AND (SELECT life FROM _life) = ? RETURNING step", "AND state NOT IN (1, 2, 3) AND ? > 0 RETURNING step")]),
    "an accept does not check the life": ("fenced", [(C, "WHERE (SELECT life FROM _life) = ? ", "WHERE ? > 0 ")]),
    "a save does not check the step": ("fenced", [(C, "WHERE number = ? AND step = ? AND", "WHERE number = ? AND ? >= 0 AND")]),
    "a save does not check that the call is open": ("fenced", [(C, "AND state NOT IN (1, 2, 3) AND (SELECT life FROM _life) = ? RETURNING step", "AND (SELECT life FROM _life) = ? RETURNING step")]),
    "a reopened server takes the life of another": ("fenced", [(C, "WHERE ? OR _life.life = ? OR _life.who = ? RETURNING life", "WHERE 1 OR ? OR _life.life = ? OR _life.who = ? RETURNING life")]),
    "a copy counts as the original": ("copy", [(C, "l->text[C_OWNER].n == 32 && !memcmp(l->text[C_OWNER].p, t->owner, 32)", "1")]),
    "the namespace is not part of the owner": ("copy", [(C, "txt(&b, p, q - p), txt(&b, i.ptr, i.len);", "txt(&b, i.ptr, i.len);")]),
    "the seal is not checked": ("damaged", [(C, "return l->text[C_SEAL].n == 32 && !memcmp(l->text[C_SEAL].p, s, 32);", "return 1;")]),
    "a damaged call stays open": ("damaged", [(D, "bool decide_ends_damaged = true;", "bool decide_ends_damaged = false;")]),
    "the build is not checked": ("build", [(C, "built = l->text[C_BUILD].n == 16 && !memcmp(l->text[C_BUILD].p, build_name(), 16)", "built = 1")]),
}


def one(name):
    mode, edits = FAULTS[name]
    with tempfile.TemporaryDirectory() as t:
        shutil.copytree(ROOT + "/calls", t + "/calls")
        for file, old, new in edits:
            p = f"{t}/calls/{file}"; s = open(p).read()
            if s.count(old) != 1: return name, mode, False, f"the planted place occurs {s.count(old)} times in {file}"
            open(p, "w").write(s.replace(old, new))
        b = subprocess.run(["bash", ROOT + "/calls/build.sh"], env=dict(os.environ, CALLS=t + "/calls", OUT=t + "/server"), capture_output=True, text=True)
        if b.returncode: return name, mode, False, "does not build: " + b.stderr[-300:]
        env = dict(os.environ, SERVER=t + "/server", JOBS="1", SHOW="1", KINDS="1")
        for shard in ("0/40", "0/8", "3/8", "1/2", "0/2"):  # a few stories spread over the mode first, all of them last
            r = subprocess.run([sys.executable, ROOT + "/tests/calls/run.py", mode], env=dict(env, SHARD=shard), capture_output=True, text=True)
            if ": RED" in r.stdout: return name, mode, True, r.stdout.splitlines()[1].strip()
        return name, mode, False, (r.stdout + r.stderr[-300:]).strip()


if __name__ == "__main__":
    t = time.time(); names = [n for n in FAULTS if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool: got = []; [(got.append(r), print(f"{'red  ' if r[2] else 'MISSED'} {r[0]}  ({r[1]}: {r[3]})", flush=True)) for r in pool.map(one, names)]
    missed = [r for r in got if not r[2]]
    print(f"{len(got)} faults, {len(missed)} missed, {time.time() - t:.0f} s"); sys.exit(bool(missed))
