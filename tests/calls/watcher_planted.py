#!/usr/bin/env python3
"""Takes one rule of calls/watching.c after another out, in a copy; tests/calls/watcher.py must turn red.   [NAME]...  JOBS=n (2)"""
import os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); W = "calls/watching.c"
FAULTS = {
    "it gives up at the first job that is not set": ("job", W, "if (++w->doubts >= 7) stop(a, \"its job", "if (++w->doubts >= 1) stop(a, \"its job"),
    "it asks for its job for ever": ("job", W, "if (++w->doubts >= 7) stop(a, \"its job", "if (0) stop(a, \"its job"),
    "nobody asks for the job again": ("job", W, "if (w->job_at && t >= w->job_at) w->job_at = 0, set_job(a);", ""),
    "it takes actors as soon as its job is confirmed": ("first", W, "w->job = 1, watch_alarm_set", "w->w->ready = 1, w->job = 1, watch_alarm_set"),
    "it takes actors as soon as its job runs": ("first", W, "if (cbor_is(v->name, WAKE_UP)) {", "if (cbor_is(v->name, WAKE_UP)) { if (w && w->w) w->w->ready = 1;"),
    "that Rivet sends it away counts as proof": ("first", W, "a->stopping || !w->sleeping)", "a->stopping)"),
    "it asks to sleep before its job is confirmed": ("first", W, "if (w->job && !w->sleeping)", "if (!w->sleeping)"),
    "a later life trusts the job of an earlier one": ("first", W, "case W_SET_ALARM: if (!w->w->ready) set_job(a);", "case W_SET_ALARM: if (w->life > 1) w->job = 1; else set_job(a);"),
    "it is ready although that was not saved": ("first", W, "    w->slept = reply;\n", "    w->slept = reply; rest(a);\n"),
    "that it is ready is not kept": ("work", W, "UPDATE _watch_self SET ready = 1 WHERE life = ?", "UPDATE _watch_self SET ready = 0 WHERE life = ?"),
    "it does not go back to sleep": ("first", W, "w->sleeping = !rk_actor_ctx_sleep(rt, a->h, 0);", "w->sleeping = 1;"),
    "it says stored when the commit was refused": ("doubt", W, "if (!q) watch_unknown(w->w);", "if (!q) watch_committed(w->w);"),
    "a commit in doubt ends it for good": ("doubt", W, "if (end == 1 + W_REOPEN && !a->stopping && !a->ended && !a->leaving) opening(a, 1);", ""),
    "nobody is visited": ("work", W, "watch_tick(w->w, now_ms(), AGAIN_MS), pump(a);", "(void)0;"),
    "it sleeps although it has rows": ("work", W, "if (busy && !w->awake && !a->leaving) rk_actor_ctx_keep_awake_begin(rt, a->h, &w->awake, 0);", ""),
    "the rows are not read at the start": ("work", W, "watcher_row(w->w, whom, v[1].integer, v[2].integer), free(whom);", "free(whom);"),
    "the last number is not kept": ("work", W, "UPDATE _watch_self SET last = ? WHERE life = ? RETURNING life", "UPDATE _watch_self SET last = 0 * ? WHERE life = ? RETURNING life"),
    "it does not let go when the server leaves": ("leaves", W, "if (w && w->w && !w->start && !w->w->ticket) watch_drain(w->w), pump(a);", ""),
    "it leaves in the middle of its start": ("leaves", W, "w->w && !w->start && !w->w->ticket", "w->w && !w->w->ticket"),
    "a start in doubt ends it": ("doubt", W, "    shut(a), opening(a, 1);", "    stop(a, \"doubt\");"),
    "a row is written although another life is newer": ("fenced", W, "SELECT ?, ?, ? WHERE (SELECT life FROM _watch_self) = ? ON CONFLICT", "SELECT ?, ?, ? WHERE ? > 0 ON CONFLICT"),
    "a row is removed although another life is newer": ("fenced", W, "WHERE whom = ? AND (SELECT life FROM _watch_self) = ?", "WHERE whom = ? AND ? > 0"),
    "a visit to nobody is repeated like any other": ("absent", W, "ok >= 0, now_ms()", "1, now_ms()"),
    "a visit to nobody holds up the others": ("absent", "calls/watch.c", "if (!there) r->asked =", "if (!there) for (struct post *q = w->rows.first; q; q = q->next) q->asked ="),
    "an old life says stored": ("fenced", W, "else if (!q->row_count) watch_fenced(w->w);", ""),
}


def one(name):
    mode, file, old, new = FAULTS[name]
    with tempfile.TemporaryDirectory() as t:
        shutil.copytree(ROOT + "/calls", t + "/calls"); shutil.copytree(ROOT + "/runner", t + "/runner"); s = open(f"{t}/{file}").read()
        if s.count(old) != 1: return name, mode, False, f"its place occurs {s.count(old)} times"
        open(f"{t}/{file}", "w").write(s.replace(old, new))
        b = subprocess.run(["bash", ROOT + "/calls/build.sh"], env=dict(os.environ, SRC=t, OUT=t + "/server"), capture_output=True, text=True)
        if b.returncode: return name, mode, False, "does not build: " + b.stderr[-300:]
        r = subprocess.run([sys.executable, ROOT + "/tests/calls/watcher.py", mode], env=dict(os.environ, SERVER=t + "/server", JOBS="1", **({} if mode in ("leaves", "doubt", "job") else {"STEP": "2"})), capture_output=True, text=True)
        return name, mode, ": RED" in r.stdout, (r.stdout.splitlines() or [r.stderr[-200:]])[min(1, len(r.stdout.splitlines()) - 1)].strip()[:160] if r.stdout else r.stderr[-200:]


if __name__ == "__main__":
    names = [n for n in FAULTS if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool: got = [(print("red   " if r[2] else "MISSED", f"{r[0]}  ({r[1]}: {r[3]})", flush=True), r)[1] for r in pool.map(one, names)]
    missed = sum(not r[2] for r in got); print(f"{len(got)} faults, {missed} missed"); sys.exit(bool(missed))
