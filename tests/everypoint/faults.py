#!/usr/bin/env python3
"""One fault at a time: what callers are told, and what the actor's database says afterwards.

usage: faults.py [NAME]...      runs the tests whose name contains one of the words, all without arguments
WAITER=waiter-small takes that build of the waiter for all of them (build.sh).
Each test returns a list of what is wrong. Exits with 1 if any list is not empty.
"""
import collections, hashlib, json, os, random, shutil, sqlite3, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from run import problems
import story

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT + "/tests/seal")
import seal
TESTS = {}


def test(f):
    TESTS[f.__name__.replace("_", " ")] = f
    return f


class Actor:
    """One actor's database and what its callers heard, over several lives of the server."""
    def __init__(self, folder, image=os.environ.get("WAITER", "waiter")): self.folder, self.err, self.heard, self.image = folder, "", [], image

    def run(self, calls="", image=None, program="everypoint-checked", may_miss=False, **env):
        """One life of the server. `heard` is what its callers were told, `err` what it printed. A fault that never happens is an error."""
        image = image or self.image
        if image.startswith(("probe", "split")): env.setdefault("ACTOR", "probe")
        log = self.folder + "/log"; open(log, "w").close()
        env = {k: str(v) for k, v in {"DURABLE": 1, "FROZEN_JOIN_END": 1, "CALLS": calls, "DB": self.folder + "/db", "LOG": log, **env}.items() if v is not None}
        p = subprocess.run([f"{ROOT}/build/bin/{program}", f"{ROOT}/build/images/{image}.elf"], env=dict(os.environ, **env), capture_output=True, timeout=60)
        self.log = open(log, errors="replace").read().splitlines()
        self.err = p.stderr.decode(errors="replace"); self.heard = [l for l in self.log if l.split()[0] in ("ok", "error", "unanswered")]
        left = next((l for l in self.err.splitlines() if l.startswith("one: ended;") and l.endswith(" copies left")), "")
        assert not left or left.endswith(", 0 actors counted wrong, 0 copies left"), f"a copy of a call at its wait was never freed, or the bytes of an actor's calls are wrong: {left}"
        if "FAIL" in env and not may_miss: assert any(l.startswith("fault") for l in self.log), f"the fault {env['FAIL']} never happened"
        return p.returncode

    def clean(self):
        for f in os.scandir(self.folder): shutil.rmtree(f) if f.is_dir() else os.remove(f)

    def moments(self): return int(next(l for l in self.log if l.startswith("moments")).split()[1])

    def recorded(self):
        """The codes of the failures that were recorded for calls that had written something."""
        try: return [c for c, in self.rows("SELECT code FROM _frozen_failed")]
        except sqlite3.OperationalError: return []

    def rows(self, sql, *values):
        db = sqlite3.connect(self.folder + "/db")
        try: out = db.execute(sql, values).fetchall(); db.commit(); return out
        finally: db.close()


@test
def a_busy_machine_does_not_stop_the_start(a):
    # Turns so short that nearly every start is interrupted.
    codes = [a.run(SLICE=1, program="everypoint") for _ in range(150)]
    bad = sum(c != 0 for c in codes)
    return [f"{bad} of {len(codes)} starts failed: {a.err.splitlines()[-1:]}"] if bad else []


BOX = 65472  # what fits in the box between a computer and the server


def sealed(row):
    """The row with the right sum at its end, as an actor could write it itself."""
    m = 2**64 - 1; body = row[:-8]; h = len(body)
    for i in range(0, len(body) // 8 * 8 + 1, 8):
        h = (h ^ int.from_bytes(body[i:i + 8], "little")) * 0x9E3779B97F4A7C15 & m; h ^= h >> 32
    return body + struct.pack("<Q", h)


def with_saved_calls(a, **env):
    """An actor whose server died while several calls were saved."""
    a.run("order:a,tour:b,order:c", KILL=60, **env); rows = a.rows("SELECT id, computer FROM _frozen ORDER BY id")
    assert len(rows) >= 2, f"only {len(rows)} saved calls"
    return rows


@test
def turns_go_round_the_actors(a):
    p = subprocess.run([ROOT + "/build/bin/queuetest"], capture_output=True, text=True); return p.stdout.splitlines() + p.stderr.splitlines()[:3] if p.returncode else []


@test
def the_decisions_alone(a):
    p = subprocess.run([ROOT + "/build/bin/steptest"], capture_output=True, text=True); return p.stdout.splitlines() if p.returncode else []


@test
def a_host_that_does_not_check_the_size(a):
    p = subprocess.run([ROOT + "/build/bin/rowtest", ROOT + "/build/images/probe.elf"], capture_output=True, text=True)
    return [f"exit {p.returncode}: {(p.stdout + p.stderr)[-200:]}"] if p.returncode else []


@test
def every_damaged_byte_of_a_row(a):
    # rowtest reads and runs all of them with the address checker on.
    ps = []
    for i, (_, blob) in enumerate(with_saved_calls(a)):
        open(f"{a.folder}/row{i}", "wb").write(blob)
        ps.append(subprocess.Popen([ROOT + "/build/bin/rowtest", f"{ROOT}/build/images/{a.image}.elf", f"{a.folder}/row{i}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
    out = [(p.communicate()[0], p.returncode) for p in ps]
    for o, _ in out: print("     ", o.strip().splitlines()[-1].split("/")[-1])
    return [f"exit {c}: {o[-600:]}" for o, c in out if c]


@test
def a_damaged_row_harms_nobody_else(a):
    # The whole server with one damaged row among good ones: it stays up, and the other calls finish.
    rows = with_saved_calls(a); (victim, good) = rows[0]; saved = open(a.folder + "/db", "rb").read(); rnd = random.Random(1); wrong = []
    far = good[:64] + struct.pack("<5QIIIQ", 0, 0, 0, 0, 1, 0xFFFFFFF0, 0x1234, 0, 0) + bytes(8); assert sealed(good) == good
    forms = [("far away", sealed(far)), ("another format", sealed(good[:4] + b"\x63" + good[5:])), ("empty", b""), ("not bytes", "text"), ("no value", 7)] + [(f"cut to {k}", good[:k]) for k in (1, 8, 63, 103, 112, 200, len(good) - 1)]
    for _ in range(int(os.environ.get("BYTES", 40))):
        k = rnd.randrange(8, len(good) - 8); bad = good[:k] + bytes([good[k] ^ rnd.randrange(1, 256)]) + good[k + 1:]
        forms += [(f"damaged byte {k}", bad), (f"forged byte {k}", sealed(bad))]
    for name, form in forms:
        for f in os.listdir(a.folder):
            if f.startswith("db"): os.remove(f"{a.folder}/{f}")
        open(a.folder + "/db", "wb").write(saved)
        a.rows("UPDATE _frozen SET computer = ? WHERE id = ?", form, victim)
        code = a.run()
        left = [i for i, in a.rows("SELECT id FROM _frozen")]
        if code: wrong.append(f"{name}: the server ended with {code}")
        elif any(i != victim for i in left): wrong.append(f"{name}: another call did not finish")
        # Told once. A damaged call ends as a recorded failure. A row that may be somebody else's, or another build's, stays.
        # Behind a right sum some changes make another valid row: that call goes on, and may fail in any way, once.
        told = a.err.count("refused a saved call"); foreign = any(f"call: {w} " in a.err for w in ("format", "other_build", "other_actor", "other_namespace", "other_stage", "other_request"))
        if (told, len(left), a.recorded()) not in [(1, 1, [])] * foreign + [(1, 0, ["wall.damaged"])] * (not foreign) + [(0, 0, a.recorded()[:1])] * name.startswith("forged"):
            wrong.append(f"{name}: {told} reports, {len(left)} rows left, recorded {a.recorded()}")
    return wrong


@test
def saved_calls_belong_to_one_actor(a):
    # A copied database, a row under another number, a changed time: not continued, told once each. A copy's rows stay as they are.
    with_saved_calls(a); saved = open(a.folder + "/db", "rb").read(); wrong = []
    def check(name, why, change=(), all_=True, **env):
        a.clean(); open(a.folder + "/db", "wb").write(saved)
        for q in change: a.rows(q)
        before = a.rows("SELECT * FROM _frozen ORDER BY id"); code = a.run(**env); left = a.rows("SELECT * FROM _frozen ORDER BY id")
        want = before if all_ else []; count = len(before) if all_ else 1
        if code or left != want: wrong.append(f"{name}: exit {code}, {len(left)} of {len(before)} rows left, {len(want)} expected")
        if a.err.count(f"refused a saved call: {why} ") != count: wrong.append(f"{name}: {a.err.count(why)} reports, {count} expected")
        if a.recorded() != ([] if all_ else ["wall.damaged"]): wrong.append(f"{name}: recorded {a.recorded()}")
        if "SECRET" in a.err: wrong.append(f"{name}: a token was printed")
        return code
    check("another actor", "other_actor", ACTOR_ID="a2")
    check("another namespace", "other_namespace", NAMESPACE="two")
    check("names run together", "other_namespace", NAMESPACE="onea", ACTOR_ID="1")
    last = "(SELECT max(id) FROM _frozen)"
    check("another number", "number", [f"UPDATE _frozen SET id = id + 1 WHERE id = {last}"], False)
    check("another time", "number", [f"UPDATE _frozen SET due = due + 1 WHERE id = {last}"], False)
    # The right one still finishes them all, also when Rivet cannot name it at first.
    for lives in (0, 1, 3):
        a.clean(); open(a.folder + "/db", "wb").write(saved); code = a.run(NAMELESS=lives)
        if code or a.rows("SELECT 1 FROM _frozen") or (p := problems(a.folder)): wrong.append(f"the right actor, nameless for {lives} lives: exit {code}")
        if a.err.count("cannot name") != lives: wrong.append(f"nameless for {lives} lives: {a.err.count('cannot name')} reports")
    return wrong


@test
def a_saved_call_has_a_wake_up(a):
    # Whenever the server stops, saved calls have a job that wakes their actor. An actor with none loses it.
    wrong = []; job = "SELECT name, every_ms, action FROM _job"; there = [("_frozen", 15000, "_frozen")]; asks = dict(FROZEN_SLEEP_REMOVES_JOB=1)
    def every_moment(name, calls, **env):
        kill = saved = 0
        while True:
            kill += 1; a.clean(); code = a.run(calls, KILL=kill, program="everypoint", **env)
            rows = a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and a.rows("SELECT 1 FROM _frozen"); saved += bool(rows)
            if rows and a.rows(job) != there: wrong.append(f"{name}: stopped at {kill} with {len(rows)} saved calls and jobs {a.rows(job)}")
            if code != 137: break
        if code or not saved or (p := problems(a.folder)): wrong.append(f"{name}: exit {code}, {saved} stories with saved calls")
    every_moment("from the start", "order:a,order:c")
    every_moment("the job fires first", "_frozen:x,order:a,order:c")
    every_moment("the job fires in between", "order:a,_frozen:x,order:c")
    a.clean(); a.run("order:a"); kept = a.rows(job); code = a.run("_frozen:x")
    if code or kept != there or a.rows(job) or a.heard != ["ok x"]: wrong.append(f"nothing saved: jobs {kept}, then {a.rows(job)}, heard {a.heard}")
    # Another build cannot continue the row, but the right one may come: the actor has to go on waking.
    row = with_saved_calls(a)[0]; a.rows("DELETE FROM _frozen WHERE id <> ?", row[0])
    a.rows("UPDATE _frozen SET computer = ?", sealed(row[1][:40] + bytes(8) + row[1][48:])); a.run("_frozen:x")
    if a.rows(job) != there or "other_build" not in a.err: wrong.append(f"a row of another build: jobs {a.rows(job)}")
    a.run("sleep:idle", **asks)
    if a.rows(job) != there: wrong.append(f"a row of another build, asleep: jobs {a.rows(job)}")
    # An actor that goes to sleep with nothing saved can take the job along, so that it is not started once more for
    # nothing. Off unless asked for: the alarm of the next job can be lost with the server.
    a.clean(); a.run("order:a,sleep:idle")
    if a.rows(job) != there: wrong.append(f"asleep, as the server comes: jobs {a.rows(job)}")
    every_moment("it sleeps in between", "order:a,sleep:idle,order:c", **asks)
    every_moment("it is to sleep while calls run", "order:a,sleep:now,order:c", **asks)
    a.clean(); code = a.run("order:a,sleep:idle", **asks)
    if code or a.rows(job) or a.heard != ["ok a"]: wrong.append(f"asleep with nothing saved: exit {code}, jobs {a.rows(job)}, heard {a.heard}")
    a.clean(); code = a.run("order:a,sleep:idle", FAIL="unjob:1:before", **asks)
    if code or a.rows(job) != there: wrong.append(f"asleep, the job cannot be removed: exit {code}, jobs {a.rows(job)}")
    # The storage fails while the job is made or removed.
    for what in ("job:1", "job:2", "unjob:1"):
        for how in ("refuse", "before", "after"):
            a.clean(); code = a.run("_frozen:x,order:a", FAIL=f"{what}:{how}")
            if code or a.heard != ["ok x", "ok a"] or a.rows(job) != there or (p := problems(a.folder)): wrong.append(f"{what} {how}: exit {code}, heard {a.heard}, jobs {a.rows(job)}")
    return wrong


def sizes(a, kind, before, **env):
    """One below, at and one above the limit: the right data, or the error too_large and nothing else."""
    wrong = []
    for n in (BOX - 1, BOX, BOX + 1, BOX + 5000):
        for durable in (1, 0):
            a.clean()
            size = n - before
            call = {"input": f"input:x*{size}", "ask": f"ask:{size}", "answer": f"answer:{size}", "read": "read:1"}[kind]
            code = a.run(call, image="probe", **({"PAD": size} if kind == "read" else {}), **({} if durable else {"DURABLE": None}))
            log = [w for w, in a.rows("SELECT what FROM log ORDER BY id")]; heard = a.heard[0].split()
            told = heard[0] == "error" and heard[-1].endswith(".too_large") or any(w.endswith(".too_large") for w in log)
            where = f"{kind} of {n} bytes, {'saved' if durable else 'not saved'}"
            if code: wrong.append(f"{where}: the server ended with {code}: {a.err[-200:]}"); continue
            if told != (n > BOX): wrong.append(f"{where}: heard {a.heard}, table {[w[:30] for w in log]}")
            answer = open(a.folder + "/log.0", "rb").read() if heard[0] == "ok" else b""
            if n <= BOX and kind == "input" and answer != struct.pack("<Q", size): wrong.append(f"{where}: the input came through as {answer!r}")
            if n <= BOX and kind == "answer" and answer != b"y" * (n - 16): wrong.append(f"{where}: another answer of {len(answer)} bytes")
            if n <= BOX and kind == "ask" and log != ["n" + "x" * (n - 74)]: wrong.append(f"{where}: another text was written")
            if durable and a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{where}: a saved call was left")
            # With saved calls, a statement whose answer does not fit is undone.
            if kind == "read" and durable and ("read" in log) != (n <= BOX): wrong.append(f"{where}: table {log}")
    return wrong


@test
def input_at_the_limit(a): return sizes(a, "input", 8 + 13 + 13 + 8 + 8)
@test
def request_at_the_limit(a): return sizes(a, "ask", 0)
@test
def answer_at_the_limit(a): return sizes(a, "answer", 0)
@test
def database_answer_at_the_limit(a): return sizes(a, "read", 8 + 8 + 10 + 11 + 8 + 16 + 16)


@test
def blood_actor_with_a_large_input(a):
    # Around the limit an actor may also run out of memory, but nobody may get a wrong answer.
    wrong = []
    for n in (1000, 10000, 20000, 30000, 40000, 65000, 65400, 66000, 70000):
        a.run(f"ask:t*{n}"); text = [t for t, in a.rows("SELECT text FROM asked ORDER BY id DESC LIMIT 1")]; why = a.heard[0].split()
        if why[0] == "ok":
            if not text or len(text[0]) != n: wrong.append(f"{n} bytes: ok, but the table holds {len(text[0]) if text else 'nothing'}")
            if b"you asked: t" not in open(a.folder + "/log.0", "rb").read(): wrong.append(f"{n} bytes: a wrong answer")
        elif not why[-1].endswith((".too_large", ".out_of_memory")): wrong.append(f"{n} bytes: heard {a.heard}")
    return wrong


def long_text(n): return "t" + "".join(chr(97 + i % 26) for i in range(1, n)) # what `t*n` stands for


def small(a):
    """The waiter as build.sh makes it for size and with a heap of 32 KiB, or None: not every machine has a Blood compiler."""
    a.image = "waiter-small"
    if os.path.exists(f"{ROOT}/build/images/{a.image}.elf"): return a
    print("      no build/images/waiter-small.elf: skipped")


@test
def a_program_built_for_size(a):
    # What is saved of it is read as strictly, and what a call says and writes is the same at every stop.
    if not small(a): return []
    wrong = []
    for t in (every_damaged_byte_of_a_row, a_damaged_row_harms_nobody_else, blood_actor_with_a_large_input): a.clean(); wrong += [f"{t.__name__}: {w}" for w in t(a)]
    a.clean(); a.run(CALLS); n = a.moments()
    for kill in range(1, n + 1, 3): a.clean(); a.run(CALLS, KILL=kill); wrong += after_a_fault(a, 0, f"killed at {kill}")
    return wrong


@test
def deploys_to_a_program_built_for_size_and_back(a):
    # Every call goes on in the computer that it began in, also when that has a larger or a smaller heap than the server's own.
    if not small(a): return []
    wrong = []; resumed = 0; store = a.folder + "/images"
    for first, second in (("waiter", "waiter-small"), ("waiter-small", "waiter")):
        a.clean(); a.run(CALLS, image=first, FROZEN_IMAGES=store); n = a.moments()
        for kill in range(1, n + 1, 2):
            a.clean(); a.run(CALLS, image=first, KILL=kill, FROZEN_IMAGES=store); a.heard = []; open_ = len(a.rows("SELECT 1 FROM _frozen")) if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else 0
            code = a.run("order:new", image=second, FROZEN_IMAGES=store); where = f"{first} to {second}, killed at {kill}"; resumed += open_
            if code or a.heard != ["ok new"] or a.recorded() or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{where}: exit {code}, {a.heard}, {a.recorded()}, {a.err[-200:]}")
            wrong += [f"{where}: {p}" for p in problems(a.folder)]
    return wrong + ([] if resumed > 50 else [f"only {resumed} calls went on"])


@test
def a_small_heap_ends_only_the_call_that_needs_more(a):
    # Before its first write, after it, or by a large answer of the database. The call ends once, with what is said for memory, its earlier write stays, and
    # its neighbours finish. The same when a server dies in the middle.
    if not small(a): return []
    wrong = []; early = late = fits = 0
    def judge(where, n, code, answers=1):
        nonlocal early, late, fits
        big = long_text(n); count = lambda t, name: a.rows(f"SELECT count(*) FROM {t} WHERE name = ?", name)[0][0]
        began, done = count("started", big), count("finished", big); heard = [l for l in a.heard if l.split()[1].startswith("t*")]
        if code or [count("finished", x) for x in ("near", "far")] != [1, 1] or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{where}: exit {code}, {a.heard}, {a.err[-200:]}")
        if began > 1 or done > began or answers and heard not in ([f"ok t*{n}"], [f"error t*{n} wall.out_of_memory"]) or heard and heard[0].startswith("ok") and not done: wrong.append(f"{where}: {heard}, {began} begun, {done} done")
        failed = bool(heard) and not heard[0].startswith("ok"); early += failed and not began; late += failed and began; fits += not failed
        return failed and began
    after = 0
    for env in (dict(DURABLE=None), {}):
        for n in [100, 2000, *range(3000, 4200, 40), 10000, 30000, 60000]:
            a.clean(); code = a.run(f"order:near,order:t*{n},order:far", **env)
            if judge(f"{n} letters {env}", n, code): after = n
        for pad in (3000, 30000, 60000):
            a.clean(); code = a.run("order:near,order:far", PAD=pad, **env); lost = [l for l in a.heard if l.endswith("wall.out_of_memory")]; done = a.rows("SELECT count(*) FROM finished")[0][0]; begun = a.rows("SELECT count(*) FROM started")[0][0]
            if code or len(a.heard) != 2 or begun != 2 or done != 2 - len(lost) or len(lost) != (pad > 3000): wrong.append(f"an answer of {pad} bytes {env}: exit {code}, {a.heard}, {begun} begun, {done} done")
    if os.path.exists(ROOT + "/build/images/gives-back"): # GIVE_BACK=1: what a call needs after its write has room in what it gave back before (docs/memory.md)
        return wrong + ([] if early and fits and not late else [f"with GIVE_BACK=1: {early} ended before their write, {late} after it, {fits} had enough"])
    if not early or not late or not fits or not after: return wrong + [f"{early} ended before their write, {late} after it, {fits} had enough"]
    calls = f"order:near,order:t*{after},order:far"; a.clean(); a.run(calls)
    for kill in range(1, a.moments() + 1, 3):
        a.clean(); a.run(calls, KILL=kill); old = {x for x, in a.rows("SELECT name FROM started")} if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'started'") else ()
        code = a.run(",".join(f"order:{x}" for x, name in (("near", "near"), (f"t*{after}", long_text(after)), ("far", "far")) if name not in old)); judge(f"killed at {kill}", after, code, 0)
    return wrong


CALLS = "order:a,tour:b,order:c"


def trace(a, name):
    """How often a call of CALLS ended in the database, and whether it left anything at all."""
    if name == "b": n = a.rows("SELECT count(*) FROM steps")[0][0]; return n == 4, n > 0
    ids = [i for i, in a.rows("SELECT id FROM started WHERE name = ?", name)]
    return bool(ids) and a.rows("SELECT count(*) FROM finished WHERE first = ? AND name = ?", ids[0], name)[0][0] == 1, bool(ids)


def after_a_fault(a, code, where):
    """After any fault of the storage: callers were told nothing false, and everything saved is finished after a restart."""
    if code: return [f"{where}: the server ended with {code}: {a.err[-300:]}"]
    heard, wrong = a.heard, [f"{where}: {l}" for l in a.log if l.startswith("after_end")]
    if a.run(): return wrong + [f"{where}: the restart ended with an error: {a.err[-300:]}"]
    wrong += [f"{where}: {p}" for p in problems(a.folder)]
    if a.recorded(): wrong.append(f"{where}: a failure was recorded for a call without a bug")
    for l in heard:
        how, name, *why = l.split(); done, any_ = trace(a, name)
        if how == "ok" and not done: wrong.append(f"{where}: {name} was told ok and is not finished")
        if how == "error" and why == ["wall.not_saved"] and any_: wrong.append(f"{where}: {name} was told nothing is saved, and something is")
        if how == "error" and why[0] not in ("wall.not_saved", "wall.unknown"): wrong.append(f"{where}: {name} was told {why[0]}")
    return wrong


def sweep(a, how, **env):
    """Each request to the database fails once, one after the other."""
    wrong, n = [], 0
    while True:
        n += 1; a.clean(); code = a.run(CALLS, FAIL=f"any:{n}:{how}", may_miss=True, **env)
        if not any(l.startswith("fault") for l in a.log): break
        wrong += after_a_fault(a, code, f"request {n} {how} {env or ''} ({next(l for l in a.log if l.startswith('fault'))[6:30]})")
    return wrong + ([f"only {n - 1} requests"] if n < 30 else [])


@test
def each_request_refused(a): return sweep(a, "refuse")
@test
def each_request_not_done(a): return sweep(a, "before")
@test
def each_request_done_but_reported_as_failed(a): return sweep(a, "after")
@test
def each_request_not_done_and_database_closed(a): return sweep(a, "before", CLOSED=1)
@test
def each_request_answer_lost_and_database_closed(a): return sweep(a, "after", CLOSED=1)


@test
def no_transaction_no_write(a):
    # A transaction that cannot start, and then a kill: a write that went through without its save happens twice.
    wrong = []
    for how in ("refuse", "before"):
        for n in (1, 2, 5):
            for kill in range(8, 110, 6):
                a.clean(); code = a.run(CALLS, FAIL=f"begin:{n}:{how}", KILL=kill, may_miss=True, program="everypoint")
                if code == 137: code = a.run(program="everypoint")
                wrong += [f"begin {n} {how}, kill {kill}: {p}" for p in (["exit " + str(code)] if code else problems(a.folder))]
    return wrong


@test
def saved_calls_that_cannot_be_read_are_not_none(a):
    wrong = []
    for how in ("refuse", "before"):
        for times in (1, 3, 20):
            a.clean(); a.run(CALLS, KILL=60); code = a.run(FAIL=f"load:1:{how}:{times}")
            wrong += [f"{how}, {times} times: {p}" for p in (["exit " + str(code)] if code else problems(a.folder))]
    return wrong


ENDS = {"trap": "user.actor_crashed", **{f"claim:{n}": "user.actor_crashed" for n in (1000, 1001, 1002)}, "loop": "user.actor_crashed", "fail": "shop.sold_out", "answer:99999": "wall.too_large", "wait:3600001": "wall.wait_too_long"}


@test
def a_call_that_fails_after_a_write_is_recorded(a):
    wrong = []
    for call, code in ENDS.items():
        call = call if ":" in call else call + ":1"
        # Undisturbed; and killed right after the write, so that nobody is waiting when it fails.
        if call.startswith("answer"): continue
        for kill in (0, 1):
            a.clean(); end = a.run(call, image="probe", KILL=0); heard = a.heard
            while kill:
                a.clean(); end = a.run(call, image="probe", KILL=kill)
                if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") and a.rows("SELECT 1 FROM log"): break
                kill += 1
            if kill: assert end == 137; end = a.run(image="probe")
            got = a.recorded(); log = [w for w, in a.rows("SELECT what FROM log")]
            where = f"{call}{', killed' if kill else ''}"
            if end: wrong.append(f"{where}: the server ended with {end}")
            if not kill and (len(heard) != 1 or heard[0].split()[-1] != code): wrong.append(f"{where}: heard {heard}")
            if got != [code]: wrong.append(f"{where}: recorded {got}")
            if log != ["before"]: wrong.append(f"{where}: table {log}")
            if a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{where}: still saved")
    # Without a write there is nothing to keep; the caller is told.
    a.clean(); a.run("early:1", image="probe")
    if a.heard != ["error 1 user.actor_crashed"]: wrong.append(f"early: heard {a.heard}")
    return wrong


@test
def nobody_hears_of_an_end_that_is_not_committed(a):
    # The server stops at every moment, also between the commit of the end and the answer. Whoever heard the outcome can
    # rely on it: the end is in the database. And an end that nobody heard is not run again.
    wrong = []
    for call, image, end, joined in (("order:a", "waiter", "SELECT 1 FROM finished", 0), ("order:a", "waiter", "SELECT 1 FROM finished", 1), ("fail:1", "probe", "SELECT 1 FROM _frozen_failed WHERE code = 'shop.sold_out'", 1)):
        kill = between = 0
        while True:
            kill += 1; a.clean(); code = a.run(call, image=image, KILL=kill, program="everypoint", FROZEN_JOIN_END=joined)
            try: open_, ended = len(a.rows("SELECT 1 FROM _frozen")), len(a.rows(end))
            except sqlite3.OperationalError: open_, ended = 1, 0 # stopped before the tables were there
            if a.heard and (open_ or ended != 1): wrong.append(f"{call}, stopped at {kill}: heard {a.heard} with {open_} saved calls and {ended} ends")
            if code != 137: break
            if ended and not open_ and not a.heard:
                between += 1; a.run(image=image, program="everypoint")
                if len(a.rows(end)) != 1 or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{call}, stopped at {kill}: ended {len(a.rows(end))} times")
        if not between: wrong.append(f"{call}: never stopped between the commit and the answer")
    return wrong


@test
def nobody_hears_an_answer_before_it_is_recorded(a):
    wrong = []
    for how, joined in ((h, j) for h in ("refuse", "before", "after") for j in (0, 1)):
        a.clean(); code = a.run("order:a", FAIL=f"delete:1:{how}:20", FROZEN_JOIN_END=joined)
        if code or a.heard != ["error a wall.unknown"]: wrong.append(f"{how}: exit {code}, heard {a.heard}")
    return wrong


@test
def recording_a_failure_can_fail_too(a):
    wrong = []
    for how in ("refuse", "before", "after"):
        for closed in (None, 1):
            for times in (1, 3, 20):
                a.clean(); end = a.run("trap:1", image="probe", FAIL=f"end:1:{how}:{times}", CLOSED=closed); heard = a.heard
                end = end or a.run(image="probe"); got = a.recorded(); where = f"{how}, {times} times, closed {closed}"
                if end: wrong.append(f"{where}: the server ended with {end} {a.err[-200:]}")
                if got != ["user.actor_crashed"] or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{where}: recorded {got}")
                if heard[0].split()[-1] not in ("user.actor_crashed", "wall.unknown"): wrong.append(f"{where}: heard {heard}")
    return wrong


ROUNDS = ["round 1", "round 2", "round 3"]
LEARNT = ["w", "got 1", "w", "got 3", "w", "got 5"]


def cost(a, call, **env):
    """What one call sends to the storage, as (commits, requests): four calls less one, so that the start does not count."""
    def total(n):
        a.clean(); assert a.run(",".join([call] * n), image="probe", **env) == 0 and len(a.heard) == n, a.err[-300:]
        return [int(next(l for l in a.log if l.startswith(w)).split()[1]) for w in ("committed", "sent")]
    one, four = total(1), total(4); return tuple(round((y - x) / 3, 1) for x, y in zip(one, four))


JOINED = dict(FROZEN_JOIN_WAIT=1)


@test
def the_budget_of_a_call(a):
    # Counted, not timed. Three rounds of "write, wait 1 ms" (docs/ending.md): whoever makes it dearer has to change this line.
    wrong = []
    for name, call, most, env in (("not saved", "rounds:1", (3, 3), dict(DURABLE=None)), ("saved", "rounds:1", (3, 12), {}), ("saved, the end alone", "rounds:1", (4, 13), dict(FROZEN_JOIN_END=0)), ("saved, as it is without a setting", "rounds:1", (4, 13), dict(FROZEN_JOIN_END=None)),
                                  *[("saved, on a machine that interrupts it all the time", "rounds:1", (3, 12), dict(SLICE=1))] * 5, ("it asks for the time after its last write", "timed:1", (4, 13), {}), ("it waits for long after it", "rounds:90", (3, 12), {}), ("longer than a short wait", "rounds:101", (7, 16), {}),
                                  ("its waits joined", "rounds:101", (4, 13), JOINED), ("two waits after each write", "naps:101", (4, 13), JOINED), ("the same, not joined", "naps:101", (7, 16), {}), ("its waits joined, the end alone", "rounds:90", (4, 13), dict(FROZEN_JOIN_WAIT=1, FROZEN_JOIN_END=0)),
                                  ("only waits joined, and the end is one of them", "rounds:101", (4, 13), dict(FROZEN_JOIN_WAIT=1, FROZEN_JOIN_END=0)), ("it asks for the time between the write and the wait", "clocked:101", (7, 16), JOINED), *[("joined, on a machine that interrupts it all the time", "rounds:101", (4, 13), dict(JOINED, SLICE=1))] * 3,
                                  ("it ends with an error", "refuses:1", (4, 13), {}), ("it ends with an event", "event:1", (4, 13), {})):
        got = cost(a, call, **env)
        if got != most: wrong.append(f"{name}: {got[0]} commits and {got[1]} requests, the budget is {most[0]} and {most[1]}")
    return wrong


READS = dict(FROZEN_SKIP_READS=1, FROZEN_EFFECTS=1)
SAW = ["saw 0", "saw 1", "saw 2"]


@test
def the_budget_of_a_read(a):
    # Counted, not timed (docs/skip-reads.md). `looks`: three times a read and a write. `browses:n`: only n reads.
    # The first read of a call is saved. After 64 more, or after a second, one is saved again. An end after a read that was not saved has its own commit.
    wrong = []; cpu = dict(FROZEN_CPU_MS=100000)
    for name, call, budget, env in (("as it is", "looks:1", (6, 24), {}), ("reads not saved", "looks:1", (4, 18), READS), ("the same, interrupted all the time", "looks:1", (4, 18), dict(READS, SLICE=1)),
                                    ("only reads", "browses:20", (20, 80), {}), ("only reads, not saved", "browses:20", (2, 24), READS), ("many reads", "browses:200", (5, 213), dict(READS, **cpu)),
                                    ("reads that fail", "misreads:20", (2, 28), READS), ("without saving", "browses:20", (0, 20), dict(READS, DURABLE=None))):
        got = cost(a, call, **env)
        if got != budget: wrong.append(f"{name}: {got[0]} commits and {got[1]} requests, the budget is {budget[0]} and {budget[1]}")
    def saves(ms): a.clean(); a.run("browses:20", image="probe", READ_MS=ms, **READS); return int(next(l for l in a.log if l.startswith("committed")).split()[1])
    more = saves(300) - saves(0) # of 300 ms each: the 1st is saved, then the 6th, the 11th and the 16th
    return wrong + ([f"slow reads: {more} more commits, not 3"] if more != 3 else [])


@test
def a_call_that_reads_is_stopped_at_every_moment(a):
    # What it writes is what it read, and each line is there once, whether the read was saved or is made again.
    ways = [dict(READS, **more) for more in ({}, dict(NUMBERED=1), dict(FROZEN_JOIN_WAIT=1), dict(FROZEN_FRAMES=1))]
    def work(a, job):
        env, kill = job; a.clean(); code = a.run("looks:150", image="probe", KILL=kill, program="everypoint", **env)
        first = kill; again = 0
        while code == 137 and again < 3: again += 1; code = a.run(image="probe", KILL=first // again if again < 3 else 0, program="everypoint", **env)
        got = told(a) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
        return [] if not code and got in ([], SAW) and not a.recorded() else [f"{env}, stopped at {kill}: exit {code}, {got}, {a.recorded()} {a.err[-200:]}"]
    jobs = []
    for env in ways:
        a.clean(); code = a.run("looks:150", image="probe", **env)
        if code or told(a) != SAW: return [f"{env}: exit {code}, {told(a)}"]
        jobs += [(env, k) for k in range(1, a.moments() + 1)]
    return in_parts(work, jobs)


@test
def an_event_after_a_read_says_the_same_every_time(a):
    # Between two lives somebody else writes a line, so a read that is made again hears another number. No event may leave twice with two.
    wrong = []; twice = 0
    for kill in range(1, 120):
        a.clean(); code = a.run("cries:1", image="probe", KILL=kill, **READS)
        if code == 137 and a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'"): a.rows("INSERT INTO log (what) VALUES ('of another call')")
        if code == 137: code = a.run(image="probe", **READS)
        out = sent(a); twice += len(out) > 1
        if code or len(set(out)) > 1: wrong.append(f"stopped at {kill}: exit {code}, events {[(w, n) for w, n, _ in out]}")
    return wrong + ([] if twice else ["no event was ever sent twice"])


@test
def a_call_that_only_reads_comes_to_its_end(a):
    # Every server that takes it up lives only for a part of its reads. It gets on because it is saved now and then.
    wrong = []
    for env in (READS, dict(READS, NUMBERED=1)):
        a.clean(); code = a.run("browses:400", image="probe", KILL=330, FROZEN_CPU_MS=100000, **env); lives = 1
        while code == 137 and lives < 12: lives += 1; code = a.run(image="probe", KILL=330, FROZEN_CPU_MS=100000, **env)
        if code or lives < 3: wrong.append(f"{env}: after {lives} lives: exit {code}")
    return wrong


@test
def a_call_that_reads_is_saved_again_while_its_actor_leaves(a):
    # So that the next server does not begin its reads again. The control: the same call on a server that stays.
    # A read is one request, with a save four, and each request is two moments.
    a.run("browses:60", image="probe", **READS); stays = a.moments()
    a.clean(); code = a.run("browses:60", image="probe", LEAVE=60, **READS); ms, bad = left(a); leaves = a.moments()
    return [] if not code and not bad and leaves > stays + 120 else [f"exit {code}, {bad}: {stays} moments when it stays, {leaves} when it leaves"]


@test
def a_read_that_the_storage_does_not_answer(a):
    # The call goes on from its row, and its caller gets the answer. Whatever else fails is as it was: a call without a row hears that nothing
    # was written, one with a number that nobody knows. If no read is ever answered again, the actor stops and the call stays.
    wrong = []
    for env, unknown in ((READS, "wall.not_saved"), (dict(READS, NUMBERED=1), "call.unknown")):
        reads = 0
        for how in ("refuse", "before", "after", "getpages"):
            for n in range(6, 16):
                for times in (1, 3):
                    a.clean(); code = a.run("looks:1", image="probe", FAIL=f"statement:{n}:{how}:{times}", may_miss=True, **env); got = told(a)
                    failed = next((l for l in a.log if l.startswith("fault")), ""); read = failed.startswith("fault SELECT count") and (n > 6 or "NUMBERED" in env); reads += read
                    fine = got == SAW and a.heard == ["ok 1"] or not read and a.heard == [f"error 1 {unknown}"] and got in ([], SAW)
                    if not fine and "NUMBERED" in env and not read and a.heard == [f"error 1 {unknown}"] and got == SAW[:len(got)]:  # it pauses in its row, and nobody waits for it
                        code = code or a.run(image="probe", **env); fine = told(a) == SAW
                    if code or not fine: wrong.append(f"{env}, {how} {n}, {times} times: exit {code}, {got}, heard {a.heard}, {failed[:40]}")
        if reads < 12: wrong.append(f"{env}: only {reads} reads failed")
        a.clean(); a.run("browses:20", image="probe", FAIL="statement:9:before:0", **env); heard = a.heard # the stand-in gives up in the end
        if len(heard) != 1 or not heard[0].endswith(".unknown"): wrong.append(f"{env}, no answer any more: heard {heard}")
        left_ = len(a.rows("SELECT 1 FROM _calls WHERE state NOT IN (1, 2, 3)" if "NUMBERED" in env else "SELECT 1 FROM _frozen")); code = a.run(image="probe", **env)
        if left_ != 1 or code or a.recorded(): wrong.append(f"{env}, later: {left_} calls were left, exit {code}, {a.recorded()}")
    return wrong


@test
def reads_and_a_full_queue(a):
    # Reads stand in the server's line like other requests, and one that Rivet's full queue refuses is sent again: every call gets its answer.
    # The server has at most 64 on their way, so room for 70 is enough. With a number only one call of an actor computes at a time.
    def work(a, job):
        n, room, call, env = job; a.clean(); code = a.run(",".join([call] * n), image="probe", program="everypoint", FROZEN_CPU_MS=100000, **{"QUEUE": room, **READS, **env}); full = a.log.count("queue full"); v = call.split(":")[1]
        wrong = [] if code == 0 and a.heard == [f"ok {v}"] * n and "the actor stops" not in a.err and not a.rows("SELECT 1 FROM _frozen") else [f"{n} {call}, room for {room} {env}: exit {code}, heard {dict(collections.Counter(a.heard))}, {a.err[-200:]}"]
        return wrong + ([f"{n} {call}, room for {room} {env}: refused {full} times"] if bool(full) != (room < 64) else [])
    return in_parts(work, [(n, room, call, env) for n, room, call in ((200, 70, "browses:200"), (200, 70, "looks:1000"), (129, 40, "browses:20"), (100, 5, "browses:20"), (100, 1, "browses:20")) for env in ({}, JOINED)])


@test
def a_read_that_is_not_even_taken(a):
    # Rivet's queue is full, one time or thirty: more than the seven failures that stop an actor. The same read is asked again, and the call never goes back to its row.
    def work(a, job):
        n, times, env = job; a.clean(); code = a.run("browses:40", image="probe", FAIL=f"read:{n}:queue:{times}", **{**READS, **env}); hit = sum(l.startswith("fault SELECT count") for l in a.log)
        return [] if not code and a.heard == ["ok 40"] and hit == times and "one: a " not in a.err and "the actor stops" not in a.err and not a.recorded() else [f"{env}, read {n}, {times} times: exit {code}, heard {a.heard}, {hit} refused, {a.err[-200:]}"]
    return in_parts(work, [(n, times, env) for n in range(1, 39, 4) for times in (1, 30) for env in ({}, dict(NUMBERED=1))])


@test
def a_call_that_reads_when_its_server_leaves_or_its_actor_ends(a):
    # At every moment, with a number and without, also while a read waits for a place in Rivet's queue: each line is there once, and says what was read.
    ways = [dict(READS, **more) for more in ({}, dict(NUMBERED=1), dict(NUMBERED=1, FAIL="read:2:queue:3"))]
    def work(a, job):
        env, what, at = job; a.clean(); where = f"{env}, {what} at {at}"; code = a.run("looks:150", image="probe", may_miss=True, **{**env, what: at, "FROZEN_FINISH_MS": 300 if at % 2 else None}); first = a.heard
        rest = {k: v for k, v in env.items() if k != "FAIL"}; again = a.run(image="probe", **rest); got = told(a) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
        left_ = [t for t, q in (("_frozen", "SELECT 1 FROM _frozen"), ("_calls", "SELECT 1 FROM _calls WHERE state NOT IN (1, 2, 3)")) if a.rows("SELECT 1 FROM sqlite_master WHERE name = '%s'" % t) and a.rows(q)]
        return [] if not code and not again and got in ([], SAW) and not left_ and not a.recorded() and (got or "ok 150" not in first) else [f"{where}: exit {code} and {again}, heard {first}, {got}, open in {left_}, {a.recorded()} {a.err[-200:]}"]
    jobs = []
    for env in ways:
        a.clean(); code = a.run("looks:150", image="probe", **env)
        if code or told(a) != SAW: return [f"{env}: exit {code}, {told(a)}"]
        jobs += [(env, what, k) for what in ("LEAVE", "END") for k in range(1, a.moments() + 1)]
    print("     ", len(jobs), "stories"); return in_parts(work, jobs)


@test
def many_impossible_reads(a):
    # Refused at once, 20000 times: that must not make the server's stack grow.
    a.run("flood:20000", image="probe", NUMBERED=1, FROZEN_CPU_MS=100000, **READS)
    return [] if a.heard == ["ok 20000"] else [f"heard {a.heard}, {a.err[-200:]}"]


@test
def reads_are_only_left_out_with_numbered_events(a):
    code = a.run("looks:1", image="probe", FROZEN_SKIP_READS=1)
    return [] if code == 1 and "FROZEN_EFFECTS=1" in a.err else [f"exit {code}, {a.err[-200:]}"]


def after_the_end(a, where, code, kills=False, lines=ROUNDS, **env):
    """Three writes whose end may be in the commit of the last: all or a beginning is there, and after a restart all, or nothing."""
    if code not in (0, 137 if kills else 0): return [f"{where}: the server ended with {code}: {a.err[-200:]}"]
    try: got, open_ = told(a), len(a.rows("SELECT 1 FROM _frozen"))
    except sqlite3.OperationalError: got, open_ = [], 0 # stopped before the tables were there
    heard = a.heard; wrong = [f"{where}: {l}" for l in a.log if l.startswith("after_end")]
    if got != lines[:len(got)]: wrong.append(f"{where}: it wrote {got}")
    if 0 < len(got) < len(lines) and not open_: wrong.append(f"{where}: it is over after {got}")
    if any(h.startswith("ok") for h in heard) and (got != lines or open_): wrong.append(f"{where}: heard {heard} with {got} and {open_} saved calls")
    if any("not_saved" in h for h in heard) and got: wrong.append(f"{where}: heard {heard} with {got}")
    if any("lost" in h or "damaged" in h for h in heard): wrong.append(f"{where}: heard {heard}")
    if a.run(image="probe", program="everypoint", **env): return wrong + [f"{where}: the restart ended with an error {a.err[-200:]}"]
    if told(a) != (lines if got else []) or a.rows("SELECT 1 FROM _frozen") or a.recorded(): wrong.append(f"{where}: then it wrote {told(a)}, recorded {a.recorded()}")
    return wrong


def in_parts(work, items):
    """The same work on every item, in folders of their own."""
    def one(i):
        with tempfile.TemporaryDirectory() as f: return work(Actor(f), i)
    with ThreadPoolExecutor(4) as pool: return [x for w in pool.map(one, items) for x in w]


@test
def a_joined_end_is_stopped_at_every_moment(a):
    # Killed at every moment, and once more at moments of the restart. Saved as memory and as a frame, with a key and without.
    kinds = [(call, lines, dict(FROZEN_FRAMES=frames, FROZEN_KEY=k)) for call, lines, frames in (("rounds:5", ROUNDS, 0), ("hand:0", ["H0 0", "H3 173"], 1)) for k in (None, key(OLD))]
    wrong, reached, jobs = [], collections.Counter(), []
    for kind, (call, lines, env) in enumerate(kinds):
        a.clean(); a.run(call, image="probe", program="everypoint", **env); n = a.moments(); assert n > 25 and a.heard == [f"ok {call.split(':')[1]}"] and told(a) == lines, a.heard
        jobs += [(kind, k, j) for k in range(1, n + 1) for j in range(k % 4, n, 4 + 5 * bool(env["FROZEN_KEY"]))]
    def work(a, job):
        kind, k, again = job; call, lines, env = kinds[kind]; code = a.run(call, image="probe", KILL=k, program="everypoint", **env); where = f"{call} {env}, stopped at {k}, then at {again}"
        try:
            reached[kind, "over, and nobody has heard it"] += told(a) == lines and not a.rows("SELECT 1 FROM _frozen") and not a.heard
            for row, in a.rows("SELECT computer FROM _frozen"): reached[kind, "saved as it should be"] += row[6] & 1 == env["FROZEN_FRAMES"] and row[4] == (6 if env["FROZEN_KEY"] else 5)
        except sqlite3.OperationalError: pass
        if again: a.run(image="probe", KILL=again, program="everypoint", **env); a.heard = []
        return after_the_end(a, where, code, True, lines, **env)
    wrong = in_parts(work, jobs)
    return wrong + [f"{kinds[k][0]} {kinds[k][2]}: never {what}" for k in range(4) for what in ("over, and nobody has heard it", "saved as it should be") if not reached[k, what]]


@test
def a_joined_end_and_a_failing_storage(a):
    # Every request fails once, or six times, in each way. A commit in doubt: whoever hears "ok" can rely on it, and nobody hears that something is lost.
    def work(a, job):
        n, how, closed, times = job; code = a.run("rounds:5", image="probe", FAIL=f"any:{n}:{how}:{times}", CLOSED=closed, may_miss=True, program="everypoint")
        return after_the_end(a, f"request {n} {how} {times}, closed {closed}", code)
    wrong = in_parts(work, [(n, how, closed, times) for n in range(1, 24) for how, closed in (("refuse", None), ("before", None), ("after", None), ("before", 1), ("after", 1)) for times in (1, 6)])
    for n in (1, 2, 3):  # the doubt itself: the storage works again at once, so the caller hears the true end
        for how, times in (("before", 1), ("before", 2), ("after", 1)):  # with nothing saved yet its step is tried twice
            a.clean(); a.run("rounds:5", image="probe", FAIL=f"commit:{n}:{how}:{times}"); there = n > 1 or how == "after" or times == 1
            if told(a) != ROUNDS * there or there != (a.heard == ["ok 5"]): wrong.append(f"commit {n} {how} {times}: heard {a.heard}, wrote {told(a)}")
    for how, times in (("before", 1), ("before", 2), ("after", 1)):  # a call with one write has no row before, so nothing would say whether that commit happened
        a.clean(); a.run("waits:5", image="probe", FAIL=f"commit:1:{how}:{times}"); wrote = told(a); there = times == 1
        if a.heard != (["ok 5"] if there else ["error 5 wall.not_saved"]) or wrote != ["after"] * there: wrong.append(f"one write, commit {how} {times}: heard {a.heard}, wrote {wrote}")
    return wrong


@test
def a_joined_end_keeps_its_time(a):
    # The caller hears it after the waits, and a program that looks at a clock sees that they went by.
    wrong = []
    for joined in (0, 1):
        a.clean(); a.run("rounds:30", image="probe", FROZEN_JOIN_END=joined); at = next(int(l.split()[1]) for l in a.log if l.startswith("heard_at"))
        if not 90 <= at < 100: wrong.append(f"joined {joined}: three waits of 30 ms, and the answer comes after {at}")
        a.clean(); a.run("timed:30", image="probe", FROZEN_JOIN_END=joined); size = os.path.getsize(a.folder + "/log.0")
        if size: wrong.append(f"joined {joined}: the program saw a wait of 30 ms end early")
    return wrong


@test
def a_server_leaves_during_a_joined_end(a):
    a.run("rounds:30", image="probe"); n = a.moments()
    def work(a, k):
        out = []
        for finish in (0, None):
            a.clean(); code = a.run("rounds:30", image="probe", LEAVE=k, FROZEN_FINISH_MS=finish, program="everypoint"); ms, bad = left(a)
            if ms is None or ms > 300 or bad: out.append(f"told to stop at {k}: left after {ms} ms, {bad}")
            out += after_the_end(a, f"told to stop at {k}", code)
        return out
    return in_parts(work, range(1, n + 1))


def rests(a):
    """The saved calls that wait, and how many lines there are: (lines, end of the wait in ms)."""
    try: return [(len(told(a)), due / 1e6 - 1.8e12) for due, row in a.rows("SELECT due, computer FROM _frozen") if row[64] == 0]
    except sqlite3.OperationalError: return []


@test
def a_joined_wait_is_stopped_at_every_moment(a):
    # docs/join-wait.md. As for a joined end; and right after the commit of a write the row already waits.
    kinds = [(call, lines, dict(JOINED, FROZEN_FRAMES=frames, FROZEN_KEY=k)) for call, lines, frames in (("rounds:150", ROUNDS, 0), ("learns:150", LEARNT, 0), ("hand:0", ["H0 0", "H3 173"], 1)) for k in (None, key(OLD))[:1 + (lines != LEARNT)]]
    wrong, seen, jobs = [], collections.Counter(), []
    for kind, (call, lines, env) in enumerate(kinds):
        a.clean(); code = a.run(call, image="probe", program="everypoint", **env)
        # A place that is saved outside the transaction of the write waits for that transaction, which waits for it: "a call never finished".
        if code or a.heard != [f"ok {call.split(':')[1]}"] or told(a) != lines: return [f"{call} {env}, never stopped: exit {code}, heard {a.heard}, {(a.err.splitlines() or [''])[-1]}"]
        n = a.moments(); assert n > 25
        jobs += [(kind, k, j) for k in range(1, n + 1) for j in range(k % 4, n, 4 + 5 * bool(env["FROZEN_KEY"]))]
    def work(a, job):
        kind, k, again = job; call, lines, env = kinds[kind]; code = a.run(call, image="probe", KILL=k, program="everypoint", **env); where = f"{call} {env}, stopped at {k}, then at {again}"
        try: got, saved = len(told(a)), a.rows("SELECT computer FROM _frozen")
        except sqlite3.OperationalError: got, saved = 0, []
        for row, in saved:
            seen[kind, "waiting" if row[64] == 0 else "computing"] += 1
            if call == "rounds:150" and row[64]: wrong.append(f"{where}: {got} lines, and its row does not wait")
        if again: a.run(image="probe", KILL=again, program="everypoint", **env); a.heard = []
        return after_the_end(a, where, code, True, lines, **env)
    wrong += in_parts(work, jobs)
    return wrong + [f"{kinds[k][0]}: never saved at its wait" for k in range(len(kinds)) if not seen[k, "waiting"]]


def crowd(a, where, n, code, whole=True, **env):
    """n calls at once, each writes, waits a second and writes: all of them end once, whatever the queue of Rivet does."""
    wrong = [f"{where}: {l}" for l in a.log if l.startswith("after_end")]
    if code not in ((0,) if whole else (0, 137)): return [f"{where}: the server ended with {code}: {a.err[-300:]}"]
    if "the actor stops" in a.err: wrong.append(f"{where}: the actor stopped")
    if whole and a.heard != ["ok 1000"] * n: wrong.append(f"{where}: heard {dict(collections.Counter(a.heard))}")
    if not whole:  # whoever began goes on after the restart, and nobody twice
        heard = a.heard; code = a.run(image="probe", program="everypoint", **{**env, "KILL": None, "LEAVE": None, "END": None})
        if code: return wrong + [f"{where}: the restart ended with {code}: {a.err[-300:]}"]
        if sum(h.startswith("ok") for h in heard) > n: wrong.append(f"{where}: heard {len(heard)}")
    got = collections.Counter(told(a))
    if got["before"] != got["after"] or got["before"] > n or whole and got["before"] != n or a.rows("SELECT 1 FROM _frozen") or a.recorded(): wrong.append(f"{where}: then it wrote {dict(got)}, recorded {a.recorded()[:3]}")
    return wrong


@test
def many_calls_at_once(a):
    # Rivet lets 128 requests of an actor wait. The server never asks for more, so nobody is refused.
    def work(a, job):
        n, env = job; code = a.run(",".join(["wait:1000"] * n), image="probe", program="everypoint", **env); full = a.log.count("queue full")
        return crowd(a, f"{n} calls {env}", n, code) + [f"{n} calls {env}: refused {full} times"] * bool(full)
    return in_parts(work, [(n, env) for n in (100, 129, 200, 1000) for env in ({}, JOINED, dict(COMMIT_MS=25), dict(FROZEN_JOIN_END=None), dict(DURABLE=None))])


@test
def a_full_queue_is_no_failure(a):
    # Others fill the queue too: here it is so short that the server's own limit does not help. Each refused request is sent again, for as long as it takes.
    def work(a, job):
        n, room, env = job; code = a.run(",".join(["wait:1000"] * n), image="probe", program="everypoint", QUEUE=room, **env); full = a.log.count("queue full")
        return crowd(a, f"{n} calls, room for {room} {env}", n, code) + [f"{n} calls, room for {room} {env}: never refused"] * (not full)
    return in_parts(work, [(n, room, env) for n, room in ((129, 40), (200, 40), (200, 5), (100, 1)) for env in ({}, JOINED, dict(DURABLE=None))])


@test
def many_calls_and_a_stop(a):
    # Killed, told to leave, or the actor ends in the same process, while calls stand in the server's line and in Rivet's. What was still asked for is answered before the end or after it.
    wrong, jobs = [], []
    for n, room in ((129, 128), (129, 40), (200, 128)):
        a.clean(); a.run(",".join(["wait:1000"] * n), image="probe", program="everypoint", QUEUE=room); m = a.moments()
        jobs += [(n, room, what, at) for what in ("KILL", "LEAVE", "END", "END late") for at in range(1 + n % 7, m, m // 45)]
    def work(a, job):
        n, room, what, at = job; what, *late = what.split(); env = {"QUEUE": room, what: at, "ENDFIRST": 1 if late else None}
        code = a.run(",".join(["wait:1000"] * n), image="probe", program="everypoint-checked" if what == "END" else "everypoint", **env)
        return crowd(a, f"{n} calls, room for {room}, {what} at {at}", n, code, False, **env)
    print("     ", len(jobs), "stories"); return wrong + in_parts(work, jobs)


ADOPT = ["before", "told wall.not_committed", "parent", "after"]


def orphaned(a, where, code, lines=ADOPT, end=(), killed=False, **env):
    """A commit that is refused every time: a beginning of the story, and after a restart all of it. The child is there only with its parent, and the actor does not stop."""
    if code not in ((0, 137) if killed else (0,)): return [f"{where}: the server ended with {code}: {a.err[-200:]}"]
    try: got, open_ = told(a), len(a.rows("SELECT 1 FROM _frozen"))
    except sqlite3.OperationalError: got, open_ = [], 0
    wrong = [f"{where}: {l}" for l in a.log if l.startswith("after_end")]
    if got != lines[:len(got)] or got and got != lines and not open_: wrong.append(f"{where}: it wrote {got}, {open_} saved calls")
    if not killed and "the actor stops" in a.err: wrong.append(f"{where}: the actor stopped")
    if a.run(image="probe", program="everypoint", **env): return wrong + [f"{where}: the restart ended with an error {a.err[-200:]}"]
    if "the actor stops" in a.err: wrong.append(f"{where}: the actor stopped after the restart")
    if told(a) != (lines if got else []) or a.rows("SELECT 1 FROM _frozen") or a.recorded() != list(end) * bool(got): wrong.append(f"{where}: then it wrote {told(a)}, recorded {a.recorded()}")
    if got and a.rows("SELECT a FROM child") != [(1000,)] * ("parent" in lines): wrong.append(f"{where}: children {a.rows('SELECT a FROM child')}")
    return wrong


def refusals(a): return sum(l.startswith("refused") for l in a.log)
REFUSED = "refused FOREIGN KEY constraint failed"
ADOPTS = [(call, lines, end, env) for call, lines, end in (("adopt:150", ADOPT, []), ("adopt:0", ADOPT, []), ("adopts:0", ["before"], ["shop.no_parent"]), ("adopts:150", ["before"], ["shop.no_parent"])) for env in ({}, JOINED)]
ADOPTS += [("heavy:150", ADOPT, [], dict(PAGES=100)), ("heavy:0", ADOPT, [], dict(JOINED, PAGES=100))]  # refused because it changes too much, not for a key


@test
def a_commit_that_is_always_refused_is_told(a):
    # A deferred foreign key, or more than one commit can hold. The program hears it, goes on, and nobody else in the actor notices. Also as the first request.
    wrong = []
    for call, lines, end, env in ADOPTS:
        a.clean(); code = a.run(f"{call},rounds:5", image="probe", **env); where = f"{call} {env}"
        heard = [f"error {call.split(':')[1]} shop.no_parent"] if end else [f"ok {call.split(':')[1]}"]
        if code or sorted(a.heard) != sorted(heard + ["ok 5"]) or refusals(a) != 1: wrong.append(f"{where}: exit {code}, heard {a.heard}, refused {refusals(a)} times, {a.err[-200:]}")
        if sorted(told(a)) != sorted(lines + ROUNDS) or a.recorded() != end or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{where}: wrote {told(a)}, recorded {a.recorded()}")
        if a.rows("SELECT a FROM child") != [(1000,)] * (not end): wrong.append(f"{where}: children {a.rows('SELECT a FROM child')}")
        code = a.run("foundling:7", image="probe", **env)  # as the first request too: the program hears it
        if code or a.heard != ["ok 7"] or told(a)[-1:] != ["refused 1"] or refusals(a) != 1 or a.recorded() != end: wrong.append(f"{where}, first request: exit {code}, heard {a.heard}, {refusals(a)} refused")
    for env in ({}, dict(FROZEN_JOIN_END=None)):  # its only request: the saved refusal is all there is of it, and the end has to take that away
        a.clean(); a.run("adopt:0", image="probe"); before = told(a); code = a.run("foundling:0", image="probe", **env)
        if code or a.heard != ["ok 0"] or refusals(a) != 1 or told(a) != before or a.recorded() or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"the only request {env}: exit {code}, heard {a.heard}, {len(a.rows('SELECT 1 FROM _frozen'))} saved calls")
    for v, why in ((1, "a deferred foreign key is broken; nothing of it is there"), (2, "it changes more than one commit can hold; nothing of it is there; split it into smaller ones")):
        a.clean(); a.run(f"reasons:{v}", image="probe", PAGES=100)
        if told(a) != ["the database refused to commit this write: " + why]: wrong.append(f"reason {v}: {told(a)}")
    a.clean(); code = a.run("heavy:150", image="probe", DURABLE=None, PAGES=100)  # not saved: no transaction, and the statement hears the database's own error
    if code or told(a) != ["before", "told core.internal_error", "parent", "after"]: wrong.append(f"not saved: exit {code}, {told(a)}")
    a.clean(); code = a.run("stubborn:20", image="probe")  # each one is told, and none counts for the next
    if code or told(a) != ["before", "refused 20"] or refusals(a) != 20: wrong.append(f"twenty: exit {code}, {told(a)}, {refusals(a)} refused")
    return wrong


@test
def a_refused_commit_is_stopped_at_every_moment(a):
    # Killed at every moment, and once more at moments of the restart: before the refusal, before it is saved, and before the program has heard it.
    wrong, jobs = [], []
    for kind, (call, _, _, env) in enumerate(ADOPTS):
        a.clean(); a.run(call, image="probe", program="everypoint", **env); n = a.moments(); assert n > 25 and refusals(a) == 1, a.log
        jobs += [(kind, k, j) for k in range(1, n + 1) for j in range(k % 5, n, 5)]
    def work(a, job):
        kind, kill, again = job; call, lines, end, env = ADOPTS[kind]; code = a.run(call, image="probe", KILL=kill, program="everypoint", **env)
        if again: code = a.run(image="probe", KILL=again, program="everypoint", **env) or code
        return orphaned(a, f"{call} {env}, killed at {kill} and {again}", code, lines, end, True, **env)
    print("     ", len(jobs), "stories"); return wrong + in_parts(work, jobs)


@test
def a_refused_commit_and_a_failing_storage(a):
    # Every request fails once or five times beside the refusals: failures before a refusal do not count, so the actor never stops.
    def work(a, job):
        kind, n, how, times = job; call, lines, end, env = ADOPTS[kind]
        code = a.run(call, image="probe", FAIL=f"any:{n}:{how}:{times}", may_miss=True, program="everypoint", **env)
        return orphaned(a, f"{call} {env}, request {n} {how} {times}", code, lines, end, **env)
    return in_parts(work, [(kind, n, how, times) for kind in range(len(ADOPTS)) for n in range(1, 40) for how in ("refuse", "before", "after") for times in (1, 5)])


@test
def a_failed_commit_that_names_nothing(a):
    # An old owner's commit has the group and code of a refusal. Only the end of the text tells them apart, and the key of the actor, which callers choose, stands before it.
    wrong = []
    for env in ({}, JOINED, dict(ACTOR_KEY='x: FOREIGN KEY constraint failed"}')):
        for n in (1, 2, 3):
            for how, times in (("old", 1), ("old", 3), ("disk", 1), ("disk", 3)):  # with nothing saved yet its step is tried twice
                a.clean(); code = a.run("swallow:7", image="probe", FAIL=f"commit:{n}:{how}:{times}", **env); there = n > 1 or how == "disk" or times == 1
                if code or a.heard != ["ok 7" if there else "error 7 wall.not_saved"] or told(a) != ["one", "two", "three"] * there or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"commit {n} {how} {times} {env}: exit {code}, heard {a.heard}, wrote {told(a)}")
    return wrong


@test
def a_refusal_leaves_only_when_it_is_saved(a):
    # An old owner's database refuses too, without asking anybody. Its next save fails, for good: nobody may hear of the refusal, and the next server decides.
    wrong = []
    for call, lines, end, env in ADOPTS[:8]:  # what is too much stays too much
        a.clean(); code = a.run(call, image="probe", FAIL="wait:1:old:0", **env); v = call.split(":")[1]
        if not refusals(a) or a.heard != [f"error {v} wall.unknown"] or told(a) != ["before"] or a.recorded() or len(a.rows("SELECT 1 FROM _frozen")) != 1: wrong.append(f"{call} {env}: exit {code}, heard {a.heard}, wrote {told(a)}, recorded {a.recorded()}")
        a.rows("INSERT INTO log (id, what) VALUES (1000, 'found')"); a.run(image="probe", **env)  # the parent is there by now
        want = ["before", "found", "after"]
        if a.recorded() or a.rows("SELECT 1 FROM _frozen") or (told(a) != want[:2] if end else "told wall.not_committed" in told(a) or told(a)[-1] != "after") or not a.rows("SELECT a FROM child"): wrong.append(f"{call} {env}, the next server: wrote {told(a)}, recorded {a.recorded()}")
    return wrong


@test
def a_joined_wait_and_a_failing_storage(a):
    # Every request fails once, or six times, in each way. The row says whether a commit in doubt happened, also the first one.
    def work(a, job):
        n, how, closed, times = job; code = a.run("rounds:150", image="probe", FAIL=f"any:{n}:{how}:{times}", CLOSED=closed, may_miss=True, program="everypoint", **JOINED)
        return after_the_end(a, f"request {n} {how} {times}, closed {closed}", code, **JOINED)
    wrong = in_parts(work, [(n, how, closed, times) for n in range(1, 24) for how, closed in (("refuse", None), ("before", None), ("after", None), ("before", 1), ("after", 1)) for times in (1, 6)])
    for n in (1, 2, 3):
        for how, times in (("before", 1), ("before", 2), ("after", 1)):  # with nothing saved yet its step is tried twice
            a.clean(); a.run("rounds:150", image="probe", FAIL=f"commit:{n}:{how}:{times}", **JOINED); there = n > 1 or how == "after" or times == 1
            if told(a) != ROUNDS * there or a.heard != ["ok 150" if there else "error 150 wall.not_saved"] or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"commit {n} {how} {times}: heard {a.heard}, wrote {told(a)}")
    for how, times in [(h, t) for h in ("refuse", "before", "after") for t in (1, 2)]:  # its row fails: the copy at the wait must not become the call
        for n in (1, 2, 3):
            a.clean(); a.run("rounds:150", image="probe", FAIL=f"save:{n}:{how}:{times}", **JOINED); there = n > 1 or times == 1
            if told(a) != ROUNDS * there or a.heard != ["ok 150" if there else "error 150 wall.not_saved"]: wrong.append(f"row {n} {how} {times}: heard {a.heard}, wrote {told(a)}")
    return wrong


@test
def a_joined_wait_whose_row_is_too_large(a):
    # The write is undone for good and the program hears it. Then it waits: the copy that waits after a write that worked must be gone.
    wrong = []
    for n, want in ((1, ["refused 0", "w", "got 2", "w", "got 4"]), (3, ["w", "got 1", "refused 0", "w", "got 4"]), (5, ["w", "got 1", "w", "got 3", "refused 0"])):
        a.clean(); code = a.run("learns:150", image="probe", FAIL=f"save:{n}:large", **JOINED)
        if code or a.heard != ["ok 150"] or told(a) != want: wrong.append(f"row {n}: exit {code}, heard {a.heard}, wrote {told(a)}")
    return wrong


@test
def a_joined_wait_keeps_its_time(a):
    # All waits count, the short ones before a long one too; for the caller, for the program, and in the row.
    wrong = []
    for call, least in (("rounds:150", 450), ("naps:150", 570)):
        for env in ({}, JOINED):
            for fail in (None, "commit:2:after", "commit:2:before"):
                a.clean(); a.run(call, image="probe", FAIL=fail, **env); at = next(int(l.split()[1]) for l in a.log if l.startswith("heard_at"))
                if not least <= at < least + (100 if fail else 10): wrong.append(f"{call} {env} {fail}: {least} ms of waits, and the answer comes after {at}")
    for env in ({}, JOINED):
        a.clean(); a.run("timed:150", image="probe", **env)
        if os.path.getsize(a.folder + "/log.0"): wrong.append(f"{env}: the program saw a wait of 150 ms end early")
    a.clean(); a.run("naps:150", image="probe", **JOINED); ends = {}
    for k in range(1, a.moments() + 1):
        a.clean(); a.run("naps:150", image="probe", program="everypoint", KILL=k, **JOINED)
        for lines, due in rests(a): ends.setdefault(lines, set()).add(round(due))
    if sorted(ends) != [1, 2, 3] or any(len(v) != 1 or not 190 * n <= min(v) <= 190 * n + 5 for n, v in ends.items()): wrong.append(f"the ends of the waits in the rows: {ends}")
    return wrong


@test
def a_server_leaves_during_a_joined_wait(a):
    a.run("rounds:150", image="probe", **JOINED); n = a.moments()
    def work(a, k):
        out = []
        for finish in (0, None):
            a.clean(); code = a.run("rounds:150", image="probe", LEAVE=k, FROZEN_FINISH_MS=finish, program="everypoint", **JOINED); ms, bad = left(a)
            if ms is None or ms > (300 if finish == 0 else 700) or bad: out.append(f"told to stop at {k}: left after {ms} ms, {bad}")
            out += after_the_end(a, f"told to stop at {k}", code, **JOINED)
        return out
    return in_parts(work, range(1, n + 1))


@test
def a_joined_wait_that_is_too_long(a):
    # The server refuses it after the write, as without the setting; and one of an hour is whole.
    wrong = []
    for ms, ok in ((3600000, True), (3600001, False)):
        a.clean(); a.run(f"wait:{ms}", image="probe", HOURS=30, **JOINED); log = told(a)
        if a.heard != [f"ok {ms}" if ok else f"error {ms} wall.wait_too_long"] or ("after" in log) != ok: wrong.append(f"{ms} ms: heard {a.heard}, table {log}")
    return wrong


@test
def a_wait_counts_from_its_commit(a):
    # A commit takes 60 ms here. While the server lives nobody sees the next write earlier than without the setting.
    at = []
    for env in ({}, JOINED):
        a.clean(); a.run("rounds:150", image="probe", COMMIT_MS=60, FROZEN_JOIN_END=0, **env); at.append(next(int(l.split()[1]) for l in a.log if l.startswith("heard_at")))
    return [f"three waits of 150 ms and commits of 60: as they were {at[0]} ms, joined {at[1]}"] if any(not 630 <= t < 640 for t in at) else []


@test
def a_plan_and_a_joined_wait(a):
    # The write before the wait plans a call. The job is set for it, also when nobody knows whether the commit happened.
    wrong = []; env = dict(JOINED, image="probe", FROZEN_PLANS=1)
    for fail in (None, "commit:2:refuse", "commit:2:before", "commit:2:after"):
        a.clean(); code = a.run("planwait:9000", FAIL=fail, **env); job = jobs(a); commits = next(int(l.split()[1]) for l in a.log if l.startswith("committed"))
        if code or a.heard != ["ok 9000"] or len(planned(a)) != 1 or told(a) != ["P0", "P1"] or len(job) != 1 or not 5000 <= job[0][1] <= 9000: wrong.append(f"{fail}: exit {code}, heard {a.heard}, {len(planned(a))} planned, wrote {told(a)}, {jobs(a)}")
        if not fail: fewest = commits
    a.clean(); a.run("planwait:9000", image="probe", FROZEN_PLANS=1); before = next(int(l.split()[1]) for l in a.log if l.startswith("committed"))
    return wrong + [f"{before} commits without the setting, {fewest} with it"] * (before - fewest != 1)


@test
def the_actor_sees_its_own_mistakes_only(a):
    a.run("badsql:1", image="probe"); log = [w for w, in a.rows("SELECT what FROM log")]
    return [] if a.heard == ["ok 1"] and log == ["before", "told sqlite.remote_execution_failed", "after"] else [f"heard {a.heard}, table {log}"]


SAVING = (("not saved", dict(DURABLE=None)), ("saved", {}), ("with a number", dict(NUMBERED=1)))


@test
def a_saved_call_may_not_ask_about_the_statement_before(a):
    # last_insert_rowid() and its like belong to the connection, and saving a call writes on it too: changes() was always 1.
    # Without saving they are right, and stay as they are. (One of the total is the stand-in's own.)
    wrong = []
    for action, before in (("back", []), ("backwards", ["before"])):
        for f, name in enumerate(("last_insert_rowid", "changes", "total_changes")):
            for how, env in SAVING:
                a.clean(); code = a.run(f"{action}:{f}", image="probe", **env); rows = before + ["x", "y", "z"]
                want = rows + ([f"n {3 if name == 'changes' else len(rows) + (name == 'total_changes')}"] if how == "not saved" else ["told wall.use_returning", f"{name}() does not work in a saved call"[:24]]) + ["after"]
                if code or not a.heard[0].startswith("ok") or told(a) != want: wrong.append(f"{name}, {how}: exit {code}, heard {a.heard}, {told(a)}")
    return wrong


@test
def the_text_of_a_statement_as_sqlite_reads_it(a):
    p = subprocess.run([ROOT + "/build/bin/querytest"], capture_output=True, text=True); return p.stdout.splitlines()[:9] + p.stderr.splitlines()[:3] if p.returncode else []


@test
def returning_says_what_a_statement_did(a):
    # What the error tells the author to use: rows times ten, and the last number in them.
    wrong = []
    for how, env in SAVING:
        a.clean(); code = a.run("returns:1", image="probe", **env); got = [w for w in told(a) if w.startswith("rows")]
        if code or got != ["rows 33", "rows 22", "rows 0", "rows 11", "rows 12"]: wrong.append(f"{how}: exit {code}, heard {a.heard}, {told(a)}")
    return wrong


@test
def what_else_belongs_to_the_connection(a):
    # Not disturbed by what the server writes in between, and foreign keys are enforced.
    wrong = []
    for how, env in SAVING:
        a.clean(); code = a.run("connection:1", image="probe", **env)
        if code or told(a) != ["auto 4 auto4", "temp 5", "pragma 77 78", "keys 1", "told sqlite.remote_execution_failed"] or a.rows("SELECT a FROM child") != [(1,)]: wrong.append(f"{how}: exit {code}, heard {a.heard}, {told(a)}")
    return wrong


@test
def a_setting_that_a_saved_call_cannot_have(a):
    # None is ignored in silence. query_only: the server could save nothing any more, and the whole actor would stop.
    wrong = []
    for v, why in enumerate(("PRAGMA foreign_keys cannot be set in a saved call: SQLite ignores it", "PRAGMA defer_foreign_keys cannot be set in a saved call: it would end", "PRAGMA query_only cannot be set in a saved call: the server could not", "PRAGMA recursive_triggers cannot be set in a saved call: it belongs to")):
        for how, env in SAVING:
            a.clean(); code = a.run(f"settings:{v},hand:5", image="probe", **env); got = [l for l in told(a) if not l.startswith("H")]
            if how == "not saved":
                if v != 2 and got != ["before", "after"]: wrong.append(f"{v}, {how}: {got}")
            elif code or len(a.heard) != 2 or any(not h.startswith("ok") for h in a.heard) or len(got) != 4 or got[:2] != ["before", "told wall.no_such_setting"] or not got[2].startswith(why) or got[3] != "after": wrong.append(f"{v}, {how}: exit {code}, heard {a.heard}, {got}")
    return wrong


@test
def a_call_cannot_begin_or_end_a_transaction(a):
    # In a saved call a ROLLBACK that undoes nothing would look like one that worked. Without saving, what other calls write would land in the
    # transaction, also the end of one with a number: its caller has the answer, and after a rollback nobody knows the number.
    wrong = []
    for how, env in SAVING:
        a.clean(); code = a.run("ends:1", image="probe", **env)
        if code or not a.heard[0].startswith("ok") or told(a) != [x for i in range(5) for x in (f"W{i}", "told wall.no_transactions")] + ["after"]: wrong.append(f"{how}: exit {code}, heard {a.heard}, {told(a)}")
    a.clean(); code = a.run("hold:900,early0:#1", image="probe", NUMBERED="some", DURABLE=None)
    if code or len(a.rows("SELECT 1 FROM _calls WHERE number = '#1' AND state IN (1, 2)")) != 1: wrong.append(f"beside a call with a number: exit {code}, heard {a.heard}, {told(a)}")
    return wrong


ORPHANS = "CREATE TABLE IF NOT EXISTS orphan (a REFERENCES log (id) DEFERRABLE INITIALLY DEFERRED)"


@test
def a_refused_commit_is_taken_back(a):
    # The stand-in itself: like Rivet's library it takes back what SQLite refuses to commit, and the actor's next request works.
    a.run("hand:5", image="probe"); a.rows(ORPHANS); before = told(a)
    code = a.run("orphan:0", image="probe", ACTOR_KEY='["x"]'); refused = [l for l in a.log if l.startswith("refused")]
    if code or refused != [REFUSED] or a.heard != ["ok 0"]: return [f"exit {code}, {refused[:3]}, heard {a.heard}, {a.err[-300:]}"]
    said = [l[9:] for l in a.log if l.startswith("metadata")] # Rivet's words, as JSON; the rule for a refusal looks at their end
    if len(said) != 1 or "key [\"x\"]" not in json.loads(said[0])["error"] or not said[0].endswith(': FOREIGN KEY constraint failed"}'): return [f"metadata {said}"]
    return [] if told(a) == before + ["told wall.not_committed", "after"] and not a.rows("SELECT * FROM orphan") else [f"{told(a)}"]


@test
def a_refused_commit_stops_nobody(a):
    # With a number and without one: a child without its parent. No stop, both callers are answered, and the program hears the error. Also
    # when the environment asks Rust for backtraces: they would stand behind the words that tell a refusal, so the server turns them off.
    wrong = []
    for how, env in (("saved", {}), ("with a number", dict(NUMBERED=1))):
        for more in ({}, dict(RUST_BACKTRACE="1"), dict(RUST_LIB_BACKTRACE="1"), dict(RUST_BACKTRACE="full", RUST_LIB_BACKTRACE="full")):
            a.clean(); code = a.run("orphan:1,hand:5", image="probe", **env, **more)
            what = [l for l in a.log if l.startswith(("refused", "stopped"))]
            if code or what != [REFUSED] or sorted(a.heard) != ["ok 1", "ok 5"] or "told wall.not_committed" not in told(a) or a.rows("SELECT * FROM orphan"): wrong.append(f"{how} {more}: exit {code}, {what[:9]}, heard {a.heard}, {told(a)}")
        a.clean(); code = a.run("heavy:1,hand:5", image="probe", PAGES=100, **env)  # more than one commit can hold
        if code or refusals(a) != 1 or any(l.startswith("stopped") for l in a.log) or sorted(a.heard) != ["ok 1", "ok 5"] or "told wall.not_committed" not in told(a) or a.rows("SELECT * FROM heap"): wrong.append(f"{how}, too much: exit {code}, {refusals(a)} refused, heard {a.heard}, {told(a)}")
    return wrong


@test
def a_commit_that_failed_in_another_way_stays_a_doubt(a):
    # What the engine says when another server has the actor, and when nobody knows. None of it says
    # that the database refused the commit, whatever the name of the actor is: callers choose its key, and the error quotes it. The server
    # reads its row, and every line is there once. A server that searches the text for the refusal instead of comparing its end is caught here.
    refusal = "FOREIGN KEY constraint failed"
    def work(a, job):
        key, how, (way, env) = job; wrong = []
        for n in range(1, 5):
            a.clean(); code = a.run("swallow:1", image="probe", FAIL=f"commit:{n}:{how}", ACTOR_KEY=key, may_miss=True, **env)
            if not any(l.startswith("fault") for l in a.log): break
            if code == 0: code = a.run(image="probe", **env)
            lines = told(a); nothing = a.heard and a.heard[0].endswith("wall.not_saved") and not lines
            if code or lines not in (["one", "two", "three"], []) or (not lines and n > 1 and way == "saved"): wrong.append(f"key {key}, {way}, commit {n} {how}: exit {code}, {lines}, {a.err[-200:]}")
        return wrong + ([f"{way}: only {n} commits"] if n < 3 else [])
    return in_parts(work, [(key, how, way) for key in (None, refusal, f': {refusal}"}}', ", so it only runs while the database's in-use pages fit under this limit\"}") for how in ("old", "disk", "before", "after") for way in SAVING[1:]])


@test
def a_transaction_that_takes_too_long_is_told_to_the_program(a):
    # Rivet ends it after 60 s and keeps nothing of it. The same step again would take as long, so the program hears it instead: once, for this
    # write alone, also when no transaction ever ends in time. Nobody stops, and the neighbour is not disturbed.
    def work(a, job):
        kind, times, (way, env) = job; wrong = []; hit = mine = 0
        for n in range(1, 40):
            a.clean(); code = a.run("swallow:1,hand:5", image="probe", FAIL=f"{kind}:{n}:expired:{times}", FROZEN_JOIN_END=0, may_miss=True, **env)
            faults = [l for l in a.log if l.startswith("fault")]; lines = [l for l in told(a) if not l.startswith("H")]; late = [l for l in lines if l.startswith("told")]
            if not faults: break
            if kind == "statement" and "INTO log" not in faults[0]: continue  # one of the server's own
            hit += 1
            # The words of the engine itself where only the table of numbers looks at the answer.
            if code or "stopped" in a.log or sorted(a.heard) != ["ok 1", "ok 5"] or set(late) - {"told wall.not_committed", "told sqlite.transaction_expired"}: wrong.append(f"{way}, {kind} {n} {times}: exit {code}, heard {a.heard}, {lines}, {a.err[-200:]}")
            elif times and len(late) > 1: wrong.append(f"{way}, {kind} {n}: told {len(late)} times, {lines}")
            elif times and len(lines) != 3: wrong.append(f"{way}, {kind} {n} {times}: {lines}")
            mine += len(late) > 0 or not times  # the others hit the neighbour; if all are refused, so are the lines that would tell of it
        return wrong + ([] if hit > 2 and mine > 2 else [f"{way}, {kind} {times}: only {mine} of {hit} times"])
    wrong = in_parts(work, [(kind, times, way) for way in SAVING[1:] for kind in ("statement", "save", "commit") for times in (1, 0) if way[0] == "saved" or kind == "commit" and times])
    hit = 0
    for n in range(1, 40):  # with a number, at the save between the statement and the commit
        a.clean(); code = a.run("swallow:1", image="probe", FAIL=f"statement:{n}:expired", FROZEN_JOIN_END=0, NUMBERED=1, may_miss=True); lines = told(a)
        if not any(l.startswith("fault UPDATE _calls") for l in a.log): continue
        hit += "told wall.not_committed" in lines
        if code or a.heard != ["ok 1"] or len(lines) != 3 or lines.count("told wall.not_committed") > 1: wrong.append(f"with a number, save {n}: exit {code}, heard {a.heard}, {lines}")
    if hit != 3: wrong.append(f"with a number: told at {hit} saves")
    a.clean(); a.run("wait:100", image="probe"); want = told(a)
    for n in range(1, 4):  # a begin only waited behind another one that was too long: that is no fault of this call
        a.clean(); code = a.run("wait:100", image="probe", FAIL=f"begin:{n}:expired", may_miss=True)
        if code or a.heard != ["ok 100"] or told(a) != want: wrong.append(f"begin {n}: exit {code}, heard {a.heard}, {told(a)}")
    return wrong


@test
def the_words_of_a_thread_outlive_a_wait(a):
    # Blood's runtime keeps its own state there, 4,144 bytes, and the clearing of the stack before each request may not reach it. Stopped at every
    # moment and continued from the row; with 42 in the last word the program has trapped, and the caller must hear so.
    def work(a, job):
        (way, env), why = job; wrong, stopped = [], 0
        for kill in range(0, 400):
            a.clean(); code = a.run(f"thread:{why}", image="probe", KILL=kill, **env); heard = list(a.heard)
            if kill and code == 0: break
            if kill: a.run(image="probe", **env); stopped += 1
            words = told(a); left = a.rows("SELECT count(*) FROM _frozen")[0][0] if "NUMBERED" not in env else 0
            if words not in ([], ["before", "after"]) or left or kill == 0 and (code or words == [] or heard != (["error 42 user.actor_crashed"] if why else ["ok 0"])): wrong.append(f"{way}, {why}, killed at {kill}: exit {code}, wrote {words}, heard {heard}, {left} left, {a.err[-200:]}")
        return wrong + ([] if stopped > 20 else [f"only {stopped} stops"])
    return in_parts(work, [(way, why) for way in SAVING[1:] for why in (0, 42)])


@test
def what_lies_on_the_unused_stack_is_not_saved(a):
    # One word in each 128 bytes, at each of the 16 places: the row is as long as without (17).
    def work(a, at):
        for kill in range(35, 90):
            a.clean(); a.run(f"litter:{at}", image="probe", KILL=kill)
            rows = a.rows("SELECT length(computer) FROM _frozen")
            if rows: return [(at, rows[0][0])]
        return [(at, 0)]
    size = in_parts(work, range(1, 18))
    return [] if len({n for _, n in size}) == 1 and size[0][1] else [f"bytes of a row: {sorted(size)}"]


@test
def an_answer_at_once_finds_the_computer_in_place(a):
    # Six calls take turns in the one machine, each with 200 requests that are answered at once, more than the 64 of one turn. One of them traps, one never
    # ends and one says too much. Each has to find its own memory and nobody else's, on a machine that interrupts them all the time too.
    def work(a, job):
        (way, env), effects, slice_ns = job; wrong = []
        code = a.run(",".join(f"chats:{v}" for v in range(4, 10)), image="probe", FROZEN_CPU_MS=300, FROZEN_EFFECTS=effects, SLICE=slice_ns, **env); words = told(a)
        heard = ["error 5 user.actor_crashed", "error 6 user.actor_crashed", "error 7 wall.too_large", "error 9 user.actor_crashed", "ok 4", "ok 8"]
        said = [sum(s[0] == v for s in sent(a)) for v in range(4, 10)]
        if code or sorted(a.heard) != heard or sorted(words) != ["after"] * 3 + ["before"] * 6 or said != [100] * 6: wrong.append(f"{way}, effects {effects}, turns of {slice_ns}: exit {code}, heard {a.heard}, {words}, events {said}, {a.err[-200:]}")
        return wrong
    return in_parts(work, [(way, effects, slice_ns) for way in SAVING for effects in (0, 1) for slice_ns in (None, 1)])


@test
def a_call_that_lets_others_go_first_is_counted_in_full(a):
    # Two calls, each with a mark of 8 KB in its memory from its first request on. Whenever one of them makes an event the other has stopped: for a write,
    # for its wait, or after 64 requests in a row that were answered at once.
    a.run("chats:100,chats:104", image="probe", DURABLE=None, COUNTED=1, FROZEN_CPU_MS=100000)
    counted = [int(l.split()[1]) for l in a.log if l.startswith("counted ")]
    return [] if sorted(a.heard) == ["ok 100", "ok 104"] and len(counted) > 1000 and min(counted) > 8192 else [f"heard {a.heard}, {len(counted)} times, at least {min(counted, default=0)}"]


@test
def saving_is_a_choice(a):
    # DURABLE=0 is the same as no DURABLE, and what is neither 0 nor 1 stops the server at its start.
    wrong = []
    for value, saves in ((None, 0), (0, 0), (1, 1)):
        a.clean(); code = a.run("order:a", DURABLE=value); n = a.moments(); heard = a.heard; left = 0
        for kill in range(1, n, 2):
            a.clean(); a.run("order:a", DURABLE=value, KILL=kill)
            left += bool(a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'")) and len(a.rows("SELECT 1 FROM _frozen"))
        if code or heard != ["ok a"] or (left > 0) != bool(saves): wrong.append(f"DURABLE={value}: exit {code}, {heard}, {left} saved calls after {n // 2} kills")
    for value in ("yes", "", 2):
        a.clean(); code = a.run("order:a", DURABLE=value)
        if code != 1 or a.heard or "DURABLE has to be a number" not in a.err: wrong.append(f"DURABLE={value!r}: exit {code}, {a.heard}, {a.err[-100:]}")
    return wrong


@test
def a_waiting_call_comes_back_from_its_example(a):
    # Byte for byte, for lists that were made up and for real computers: against copies that were never packed (exampletest.c).
    p = subprocess.run([ROOT + "/build/bin/exampletest", ROOT + "/build/images/probe.elf", ROOT + "/build/images/probe-b.elf"], capture_output=True, text=True)
    return [] if p.returncode == 0 else p.stdout.splitlines() + [l for l in p.stderr.splitlines() if not l.startswith("one:")][:5]


# As SLICE: no computer loses its turn by the clock. Two runs of the same calls then go the same way, however busy the machine is. Turns that end
# early have tests of their own.
WHOLE = 60 * 10**9


@test
def waiting_calls_share_an_example(a):
    # Ten calls wait at the same place, two in another one. The same stories with and without examples, killed at every 15th moment, and gone on with by a
    # server that has the other setting: what callers hear, what is written, and how much of each row is there is the same. With examples less is held at the last event, when some of the others still write.
    calls = ",".join([f"cries:{i}" for i in range(6)] + ["tale:200", "tale:207", "pass:50"] + [f"cries:{i}" for i in range(6, 10)])
    def life(a, on, env, **more): return a.run(calls if not more.pop("again", 0) else "", image="probe", COUNTED=1, SEED=3, SLICE=WHOLE, FROZEN_EXAMPLES=on, **env, **more)
    def work(a, job):
        (way, env), most = job; wrong = []; seen = {}; ends = small = large = 0
        for kill in [0, *range(20, 700, 15)]:
            for on in (0, most):
                a.clean(); code = life(a, on, env, KILL=kill); heard = sorted(a.heard); counted = [int(l.split()[1]) for l in a.log if l.startswith("counted ")]
                rows = sorted(length for length, in a.rows("SELECT length(computer) FROM _frozen")) if code == 137 and way != "not saved" and "NUMBERED" not in env else []
                if code == 137 and way != "not saved": code = life(a, most - on, env, again=1)
                seen[on] = code, heard, rows, sorted(told(a)); size = counted[-1] if counted else 0
                if not kill and on: small = size
                elif not kill: large = size
            if seen[0] != seen[most]: wrong.append(f"{way}, {most} examples, killed at {kill}: {seen[0]} and with examples {seen[most]}")
            if seen[0][0] not in (0, 137 if way == "not saved" else 0): wrong.append(f"{way}, killed at {kill}: exit {seen[0][0]}, {a.err[-200:]}")
            ends += seen[0][0] == 0
        if small * 5 > large * 4 or not small or not ends: wrong.append(f"{way}: {small} bytes with examples, {large} without; {ends} ended")
        return wrong
    return in_parts(work, [(way, most) for way in SAVING for most in (1, 4)])


@test
def an_actor_ends_while_its_calls_share_an_example(a):
    # Or has to leave, or loses the call that gave its list for the example. What it holds is given back to the last byte: `run` checks that.
    def work(a, job):
        (way, env), how, at = job; seen = []
        for on in (0, 4):
            a.clean(); code = a.run("tale:200,tale:207,wait:300,wait:400,tale:214,wait:500", image="probe", SEED=3, SLICE=WHOLE, FROZEN_EXAMPLES=on, **{how: at}, **env); seen.append((code, sorted(a.heard), sorted(told(a))))
        return [] if seen[0] == seen[1] and seen[0][0] == 0 else [f"{way}, {how}={at}: {seen}, {a.err[-200:]}"]
    return in_parts(work, [(way, how, at) for way in SAVING for how in ("END", "LEAVE") for at in range(20, 180, 10)])


@test
def a_waiting_call_whose_memory_is_damaged(a):
    # One byte of what it was packed to has changed. No call goes on with other memory: a saved one goes on from its row, and the caller of one that is not
    # saved hears that. The row of a call with a number has its own rules, so there the server ends, and the next one goes on from the rows.
    def work(a, job):
        (way, env), n = job
        code = a.run("tale:200,tale:207,tale:214,tale:221", image="probe", FROZEN_EXAMPLES=2, SPOIL=n, **env); heard, err = a.heard, a.err
        if "is damaged in this server" not in err: return [f"{way}, {n}: nothing was damaged"]
        if "NUMBERED" in env:
            if code != 1: return [f"{way}, {n}: exit {code}"]
            code = a.run(image="probe", FROZEN_EXAMPLES=2, **env)
        lines = told(a); starts = [l for l in lines if l.startswith("A0")]; want = 12 if way != "not saved" else None
        good = code == 0 and len(starts) == 4 and (len(lines) == 12 if way != "not saved" else len(lines) < 12 and sum("wall.unknown" in h for h in heard) == 1)
        return [] if good else [f"{way}, {n}: exit {code}, heard {heard}, {lines}"]
    return in_parts(work, [(way, n) for way in SAVING for n in (1, 2)])


@test
def a_waiting_call_whose_record_is_damaged(a):
    # One byte of what the rest of the call was packed to has changed. Then nobody knows any more who waits for it, so the server ends before anything of it is
    # used, and the next one goes on from the rows. A call with a number keeps its record as it is.
    def work(a, job):
        (way, env), n = job; calls = "tale:200,tale:207,tale:214,tale:221"
        code = a.run(calls, image="probe", FROZEN_EXAMPLES=2, SPOIL_REST=n, **env); found = "is damaged in this server" in a.err
        if "NUMBERED" in env: return [f"{way}, {n}: exit {code}, damaged {found}"] if code or found else []
        if code != 1 or not found: return [f"{way}, {n}: exit {code}, damaged {found}"]
        before = told(a)
        if way == "not saved": return [] if len(before) < 12 else [f"{way}, {n}: {before}"]
        code = a.run(image="probe", FROZEN_EXAMPLES=2, **env); lines = told(a); starts = [l for l in lines if l.startswith("A0")]
        return [] if code == 0 and len(starts) == 4 and len(lines) == 12 else [f"{way}, {n}: exit {code}, {lines}"]
    return in_parts(work, [(way, n) for way in SAVING for n in range(1, 5)])


@test
def an_actor_that_has_ended_waits_for_no_answer(a):
    # One request of it is never answered, or only long after its end. What Rivet gave us goes back at the end: the actor's handle, its transaction and what
    # keeps it awake. The next life does the work. Only a small record stays for the answer, and the log counts the actors for which none came.
    def work(a, job):
        way, env, kind, how = job; wrong = []; hit = 0; woken, again = way == "woken", way == "asked again"  # again: for the outcome of a call that has ended, so its row is looked up
        if woken: a.run("wait:100", image="probe", KILL=47); saved = open(a.folder + "/db", "rb").read(); assert told(a) == ["before"] and a.rows("SELECT id FROM _frozen"), "not saved at its wait"
        if again: assert a.run("wait:100", image="probe", **env) == 0; saved = open(a.folder + "/db", "rb").read()
        for end in range(8, 40) if woken or again else range(32, 54):
            a.clean()
            if woken or again: open(a.folder + "/db", "wb").write(saved)
            code = a.run("" if woken else "_attach:0x8163313030" if again else "wait:100", image="probe", FAIL=f"{kind}:{how}", END=end, HOURS=2, may_miss=True, **env)
            late = "late" in how; met = "late answer to an earlier life" in a.log if late else "lost" in a.log and "over" in a.log[a.log.index("lost"):]
            if code not in (0, 3): wrong.append(f"{way}, {kind} {how}, end at {end}: exit {code}, {a.err[-300:]}"); continue  # 3: the answer is missing in an actor that lives on
            if not met: continue
            hit += 1; kept = [l for l in a.log if l.startswith("kept")]; said = [l.split(": ")[2] for l in a.err.splitlines() if "never answered" in l]
            if code or kept != [f"kept 0 actors 0 regions 0 transactions, lost {int(not late)}"] or told(a) not in ([], ["before", "after"]) or said != ["1"] * (not late): wrong.append(f"{way}, {kind} {how}, end at {end}: exit {code}, {kept}, {said}, wrote {told(a)}, {a.err[-200:]}")
        return wrong + ([] if hit else [f"{way}, {kind} {how}: never met"])
    ways = [(way, env, kind) for way, env in SAVING[1:] for kind in ("begin:1", "save:1", "commit:1", "commit:2") if (way, kind) != ("with a number", "save:1")] + [("woken", {}, kind) for kind in ("begin:1", "commit:1")] + [("asked again", dict(NUMBERED=1), "statement:6")]
    return in_parts(work, [(*w, how) for w in ways for how in ("never", "late")])


@test
def a_table_that_is_refused_is_asked_for_again(a):
    # The storage did not begin with it: a pause, and the actor starts without another life. If it goes on, or is another failure, the log names it.
    wrong = []
    for n in (1, 3, 5):
        for times in (1, 3):
            a.clean(); code = a.run("wait:100", image="probe", FAIL=f"table:{n}:slow:{times}")
            if code or a.heard != ["ok 100"] or "failed" in a.err: wrong.append(f"table {n}, {times} times: exit {code}, heard {a.heard}, {a.err[-300:]}")
    for how, code_ in (("slow:7", "storage_overloaded"), ("before:1", "remote_unavailable")):
        a.clean(); a.run("wait:100", image="probe", FAIL=f"table:1:{how}")
        if a.err.count("the actor cannot start: its table or migration number 1 failed (" + code_) != 1 or a.heard != ["ok 100"]: wrong.append(f"{how}: heard {a.heard}, {a.err[-300:]}")
    return wrong


@test
def a_statement_that_ends_the_transaction_itself(a):
    # INSERT OR ROLLBACK that meets a key which is there. The program hears its error once, and nothing else is disturbed.
    wrong = []
    for how, env in SAVING:
        a.clean(); code = a.run("undoes:1", image="probe", **env)
        if code or not a.heard[0].startswith("ok") or told(a) != ["before", "told sqlite.remote_execution_failed", "after"]: wrong.append(f"{how}: exit {code}, heard {a.heard}, {told(a)}")
    return wrong


@test
def the_kits_own_transaction_is_refused_by_name(a):
    # rivet.transaction() { ... } asks to begin before anything else. Refused in every call, also without saving, with what to do instead.
    wrong = []
    for how, env in SAVING:
        a.clean(); code = a.run("transacts:1", image="probe", **env); got = told(a)
        if code or not a.heard[0].startswith("ok") or got[::3] != ["W2", "W3", "W4", "after"] or got[1::3] != ["told wall.no_transactions"] * 3 or any("one statement" not in w or "RETURNING" not in w for w in got[2::3]): wrong.append(f"{how}: exit {code}, heard {a.heard}, {got}")
    return wrong


@test
def every_refused_door_says_what_it_is(a):
    # What an author reaches for in the kit, by the number of its door: the code, and a word that the text has to have.
    lists = "listed, cancelled or stopped"; sleeps = "the server decides"
    says = {6: "Events.broadcast", 7: "Events.broadcast", 8: "Events.broadcast", 9: "Events.broadcast", 10: "FROZEN_PLANS=1", 11: lists, 12: lists, 13: lists, 14: lists, 17: sleeps, 18: "Context.destroy", 19: sleeps, 20: sleeps, 99: "does not know"}
    wrong = []
    for how, env in SAVING:
        a.clean(); code = a.run("doors:1", image="probe", **env); got = told(a)
        if code or not a.heard[0].startswith("ok") or len(got) != 43: wrong.append(f"{how}: exit {code}, heard {a.heard}, {got}"); continue
        for i, (door, word) in enumerate(says.items()):
            name, told_, text = got[3 * i:3 * i + 3]; want = {10: "no_plans", 99: "no_such_door"}.get(door, "not_offered")
            if name != f"D{door}" or told_ != f"told wall.{want}" or word not in text: wrong.append(f"{how}, door {door}: {name}, {told_}, {text}")
    a.clean(); a.run("plan:1000", image="probe", DURABLE=None, FROZEN_PLANS=1)
    if told(a)[1:2] != ["told wall.no_plans"]: wrong.append(f"a call without saving plans another: {told(a)}")
    return wrong


def pry(a, image, **env):
    """What the actor in Blood heard that differs from what it should: everything the kit has and the wall does not."""
    a.clean(); code = a.run("pry:1", image=image, ACTOR="nosy", **env); lines = dict(l.split(": ", 1) for l in told(a))
    want = {n: "not_offered" for n in ("create_new", "resolve", "gateway_url", "connect", "events", "fetch", "fetch_stream", "socket", "stream", "connections", "plans")}
    wrong = [f"{n}: {lines.get(n)}" for n, c in dict(want, transaction="no_transactions").items() if not lines.get(n, "").startswith(f"wall.{c} ")]
    if lines.get("info") != "a1 nosy  a1": wrong.append(f"info: {lines.get('info')}")
    if code or lines.get("cancelled") != "false": wrong.append(f"exit {code}, heard {a.heard}, {lines}")
    return wrong


@test
def an_actor_knows_who_it_is_wherever_it_runs(a):
    # It asks, waits and asks again. Between the two it is stopped at every moment and goes on at a server in another region.
    # Both answers are the same: the ID, the name and the key. The region is not told, because it would change under the call.
    key = '["shop","7"]'; line = "x9|probe||2|shop|7"; wrong = []
    for how, env in SAVING:
        env = dict(env, ACTOR_ID="x9", KEY_JSON=key); a.clean(); code = a.run("whoami:50", image="probe", REGION="fra", **env)
        if code or told(a) != [line] * 2: wrong.append(f"{how}: exit {code}, {told(a)}")
        if "DURABLE" in env: continue
        last, moved = a.moments(), 0
        for kill in range(1, last + 1):
            a.clean(); a.run("whoami:50", image="probe", REGION="fra", KILL=kill, **env)
            half = a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") and told(a) == [line]
            code = a.run(image="probe", REGION="ams", **env); got = told(a); moved += bool(half) and got == [line] * 2
            if code or got not in ([], [line] * 2): wrong.append(f"{how}, stopped at {kill}: exit {code}, {got}")
        if not moved: wrong.append(f"{how}: it was never stopped between the two answers")
    return wrong


@test
def every_key_arrives_as_it_is(a):
    # Rivet hands the key out as JSON. Each part has to be the text that Python reads there.
    keys = ["[]", '[""]', '["a","","b"]', r'["a\"b\\c"]', r'["\n\t\r\b\f\/"]', r'["\u0001\u00e9\u20ac\uD83D\ude00!"]', '["\u00e9\u20ac\U0001f600",  "]", ",", "["]', '["' + "k" * 1000 + '"]', "[7,\"7\", 0.5]"]
    wrong = []
    for key in keys:
        parts = [str(p) for p in json.loads(key)]; a.clean(); code = a.run("whoami:1", image="probe", KEY_JSON=key)
        if code or told(a) != ["|".join(["a1", "probe", "", str(len(parts)), *parts])] * 2: wrong.append(f"{key[:60]}: exit {code}, {told(a)}")
    for key in ("", "[", '["', '["a', '["a\\', '["\\u', '["\\u00', '["\\ud83d', '["\\ud83d\\u'): # Rivet never writes these. Nothing is read behind the end
        a.clean(); code = a.run("whoami:1", image="probe", KEY_JSON=key)
        if code: wrong.append(f"cut off, {key}: exit {code}, {a.err[-300:]}")
    return wrong


@test
def nothing_of_the_kit_fails_in_silence(a):
    return [f"{how}: {w}" for how, env in SAVING for w in pry(a, "nosy", **env)]


@test
def the_kits_silent_answers_are_noticed(a):
    # Planted: the same actor with the kit's own answers, as it was before. These three did nothing and said nothing.
    wrong = pry(a, "nosy-planted")
    return [f"{n} without our answer is not noticed" for n in ("create_new", "connect", "events") if f"{n}: nothing" not in wrong]


nothing_of_the_kit_fails_in_silence.needs = "nosy"; the_kits_silent_answers_are_noticed.needs = "nosy-planted"


@test
def many_impossible_statements(a):
    return [f"durable {d}: exit {c}, heard {a.heard}" for d in (1, None) if (c := a.run("flood:20000", image="probe", DURABLE=d)) or a.heard != ["ok 20000"]]


@test
def a_wait_of_an_hour_is_whole_and_a_longer_one_is_refused(a):
    wrong = []
    for call in ("wait", "waits"):
        for durable in (1, None):
            for ms, ok in ((3600000, True), (3600001, False), (90000000, False), (18446744073709, False)):
                a.clean(); code = a.run(f"{call}:{ms}", image="probe", HOURS=30, DURABLE=durable); log = [w for w, in a.rows("SELECT what FROM log")]
                if code or a.heard != [f"ok {ms}" if ok else f"error {ms} wall.wait_too_long"] or ("after" in log) != ok: wrong.append(f"{call} {ms} ms, durable {durable}: exit {code}, heard {a.heard}, table {log}")
    return wrong


@test
def an_actor_that_ends_here_stops_here(a):
    # The actor ends at every moment while calls run, wait and save, and starts again in the same process.
    wrong = []; a.run(CALLS)
    for n in range(1, a.moments() + 1):
        a.clean(); code = a.run(CALLS, END=n); wrong += after_a_fault(a, code, f"end at {n}")
    return wrong


@test
def an_actor_that_ends_while_it_starts(a):
    # It ends while it reads its saved calls and continues them.
    wrong = []; a.run(CALLS, KILL=60); saved = open(a.folder + "/db", "rb").read()
    for n in range(1, 40):
        a.clean(); open(a.folder + "/db", "wb").write(saved); code = a.run(END=n, FROZEN_PAGE=1); wrong += after_a_fault(a, code, f"end at {n} of a start")
    return wrong


@test
def the_wall_itself_fails(a):
    # The machine under the computers fails, not the call. Nobody is told that the actor crashed, no failure is recorded,
    # and what was saved goes on: at once, or after a restart when it keeps failing.
    def sweep(times):
        wrong = []; heard = collections.Counter(); n = 2 # 1 starts the computers, 2 asks the image about itself
        while True:
            n += 1; a.clean(); code = a.run(CALLS, WALL=f"{n}:{times}")
            if not any(l.startswith("fault") for l in a.log): break
            if n < 10 and code == 1 and "does not describe itself" in a.err: continue # on a busy machine that takes more turns
            heard.update(h.split(" ", 2)[2] if h.startswith("error") else h.split()[0] for h in a.heard)
            wrong += after_a_fault(a, code, f"run {n}, {times} times")
        return wrong, n - 3, heard
    wrong, n, heard = sweep(1)
    if n < 10 or set(heard) != {"ok", "wall.not_saved"}: wrong.append(f"once: {n} runs, heard {dict(heard)}")
    more, n, heard = sweep(12)
    if n < 10 or "wall.unknown" not in heard: wrong.append(f"12 times: {n} runs, heard {dict(heard)}")
    # Without saving, nobody can say what was written.
    for n in range(4, 10):
        a.clean(); a.run("ask:100", image="probe", DURABLE=None, WALL=n)
        if "does not describe itself" not in a.err: break
    if a.heard != ["error 100 wall.unknown"]: wrong.append(f"not saved: heard {a.heard}")
    return wrong + more


def left(a):
    """How long the server took to leave, in ms, and what it did wrong while leaving."""
    ms = [int(l.split()[1]) for l in a.log if l.startswith("left")]
    return ms[0] if ms else None, [l for l in a.log if l.split()[0] in ("early", "cut", "after_end", "unanswered")]


def leaves_at_every_moment(a, most, **env):
    """It is told to stop at every moment. It ends only when Rivet says that its actor has left, the actor leaves only
    when the storage owes it no answer, every caller hears something true, and the next server finishes the rest."""
    wrong = []; handed = 0; a.run(CALLS)
    for n in range(1, a.moments() + 1):
        a.clean(); code = a.run(CALLS, LEAVE=n, **env); ms, bad = left(a); where = f"told to stop at {n}"; handed += sum("wall.unknown" in h for h in a.heard)
        if ms is None or ms > most or bad: wrong.append(f"{where}: exit {code}, left after {ms} ms, {bad}")
        wrong += after_a_fault(a, code, where)
    return wrong, handed


@test
def a_server_that_leaves_at_once_strands_nothing(a):
    wrong, handed = leaves_at_every_moment(a, 200, FROZEN_FINISH_MS=0)
    return wrong + ([] if handed else ["no call was ever handed on"])


@test
def a_server_that_leaves_lets_short_calls_finish(a):
    wrong, handed = leaves_at_every_moment(a, 1500)
    return wrong + ([f"{handed} calls were handed on"] if handed else [])


@test
def a_call_that_waits_does_not_hold_its_actor(a):
    # One call waits for 20 s, another is still busy for up to 270 ms. Both are done, or saved and told so.
    wrong = []
    def check(name, calls, moment, heard, most, log, **env):
        a.clean(); code = a.run(calls, image="probe", LEAVE=moment, **env); ms, bad = left(a)
        if code or ms is None or ms > most or bad or a.heard != heard: wrong.append(f"{name}: exit {code}, left after {ms} ms, {bad}, heard {a.heard}")
        a.run(image="probe"); got = sorted(w for w, in a.rows("SELECT what FROM log"))
        if got != log or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{name}: then {got}")
    # The moment from which on it waits: saved, and long before its next statement.
    waits = next(k for k in range(1, 60) if a.clean() or a.run("wait:20000", image="probe", KILL=k) == 137 and a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and a.rows("SELECT 1 FROM _frozen WHERE due > 0"))
    unknown = "error 20000 wall.unknown"
    check("one that waits", "wait:20000", waits, [unknown], 50, ["after", "before"])
    check("a wait that ends in time", "wait:1000", waits, ["ok 1000"], 1300, ["after", "before"])
    check("a wait that ends too late", "wait:7000", waits, ["error 7000 wall.unknown"], 50, ["after", "before"])
    both = ["after", "before", "clock ok", "clock ok", "clock ok"]
    check("beside one that finishes", "wait:20000,clock:90", waits, ["ok 90", unknown], 400, both)
    check("beside one that takes too long", "wait:20000,clock:90", waits, ["error 90 wall.unknown", unknown], 150, both, FROZEN_FINISH_MS=50)
    return wrong


@test
def a_server_ends_without_rivet(a):
    code = a.run("order:a", LEAVE=20, DEAF=1); wrong = [] if code == 1 and "ends itself" in a.err else [f"exit {code}: {a.err[-200:]}"]
    return wrong + after_a_fault(a, 0, "ended by itself")


@test
def the_clock_never_runs_backwards(a):
    # The call moves to a machine that started ten days later, whose time of day is 2 s behind or ahead.
    wrong = []
    for up, down in ((864000, 0), (0, 864000)):
        for skew in (-2, 0, 2):
            for kill in range(12, 60, 5):
                a.clean(); code = a.run("clock:200", image="probe", UPTIME=up, KILL=kill)
                if code == 137: code = a.run(image="probe", UPTIME=down, WALL_S=skew)
                log = [w for w, in a.rows("SELECT what FROM log")] if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
                if code or any(w != "clock ok" for w in log): wrong.append(f"uptime {up} s then {down} s, {skew} s off, kill {kill}: exit {code}, table {log}")
    return wrong


@test
def a_wait_inside_the_program_ends_and_the_call_goes_on(a):
    # Blood's library waits by itself in a few places. No system is there to sleep for it, so it computes until the time is over.
    wrong = []
    for how, env in SAVING:
        a.clean(); code = a.run("doze:50", image="probe", **env)
        if code or a.heard != ["ok 50"] or told(a) != ["before", "after"]: wrong.append(f"{how}: exit {code}, heard {a.heard}, {told(a)}")
        a.clean(); code = a.run("doze:3000", image="probe", FROZEN_CPU_MS=100, **env)
        if code or a.heard != ["error 3000 user.actor_crashed"] or told(a) != ["before"]: wrong.append(f"{how}, longer than it may compute: exit {code}, heard {a.heard}, {told(a)}")
    return wrong


@test
def a_wait_of_25_hours_ends_once_and_not_early(a):
    wrong = []; ms = 90000000; a.run(image="probe"); start = a.moments() # counted: another start has other moments
    a.clean(); a.run(f"wait:{ms}", image="probe", HOURS=30, FROZEN_MAX_WAIT_MS=ms); waits = a.moments() - 7
    for kill in (0, 1):
        a.clean(); code = a.run(f"wait:{ms}", image="probe", HOURS=30, FROZEN_MAX_WAIT_MS=ms, KILL=kill * waits)
        if kill: # the second server starts 24 h later, then one 25 h later
            assert code == 137 and a.rows("SELECT 1 FROM _frozen WHERE due > 1800000000000000000 + 89999000000000"), "not saved while it waits"
            a.run(image="probe", WALL_S=86400, KILL=start - 4); log = a.rows("SELECT what FROM log")
            if log != [("before",)]: wrong.append(f"after 24 h: {log}")
            code = a.run(image="probe", WALL_S=90001)
        log = [w for w, in a.rows("SELECT what FROM log")]
        if code or log != ["before", "after"]: wrong.append(f"kill {kill}: exit {code}, table {log}")
    return wrong


@test
def limits_have_names(a):
    wrong = []
    def check(what, want, calls, **env):
        a.clean(); code = a.run(calls, image="probe", **env)
        if code or sorted(a.heard) != sorted(want): wrong.append(f"{what}: exit {code}, heard {a.heard}")
    check("calls per actor", ["ok 50", "ok 50", "error 50 wall.too_many_calls"], "wait:50,wait:50,wait:50", FROZEN_ACTOR_CALLS=2)
    check("memory per actor", ["ok 50", "error 50 wall.too_much_memory"], "wait:50,wait:50", FROZEN_ACTOR_BYTES=100)
    # The first one waits for its statement and is still in the machine: its memory counts when the second one comes.
    a.clean(); code = a.run("order:a,order:b", DURABLE=None, FROZEN_ACTOR_BYTES=100)
    if code or sorted(a.heard) != ["error b wall.too_much_memory", "ok a"]: wrong.append(f"memory of a call in the machine: exit {code}, heard {a.heard}")
    check("wait", ["error 60 wall.wait_too_long"], "wait:60", FROZEN_MAX_WAIT_MS=50)
    check("computing", ["error 1 user.actor_crashed"], "loop:1", FROZEN_CPU_MS=30)
    a.clean(); code = a.run("wait:1", image="probe", FROZEN_CPU_MS="many")
    if not code: wrong.append("a setting that is not a number was accepted")
    return wrong


@test
def computing_time_survives_a_restart(a):
    # Three rounds of computing. The server is killed after two, and the next one allows only what these two took, as the
    # row says. The third round is then too much. On its own it would be half of what is allowed.
    kill, used = 1, 0
    while not used:
        a.clean(); code = a.run("burn:30", image="probe", FROZEN_CPU_MS=100000, KILL=kill); kill += 1
        if code != 137: return ["never killed after the second round"]
        if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") and len(a.rows("SELECT 1 FROM log")) == 2:
            used, = struct.unpack("<Q", a.rows("SELECT computer FROM _frozen")[0][0][72:80])
    limit = used // 1000000 + 1; a.run(image="probe", FROZEN_CPU_MS=limit)
    return [] if a.recorded() == ["user.actor_crashed"] else [f"limit {limit} ms: recorded {a.recorded()}, {len(a.rows('SELECT 1 FROM log'))} rounds"]


@test
def many_requests_do_not_hold_up_others(a):
    a.run("flood:20000,input:x", image="probe", DURABLE=None, FROZEN_TURN_US=1000000) # the clock never ends its turn
    return [] if a.heard == ["ok x", "ok 20000"] else [f"heard {a.heard}"]


@test
def a_crowd_whose_time_has_come(a):
    # More waits end at the same moment than are taken at once. Nothing else happens then, so the server has to look by itself.
    n = 150; code = a.run(",".join(["nap:50"] * n), image="probe", DURABLE=None)
    return [] if code == 0 and a.heard == ["ok 50"] * n else [f"exit {code}, {len(a.heard)} heard, {a.err[-200:]}"]


@test
def saved_calls_are_read_in_pages(a):
    wrong = []; names = [f"n{i}" for i in range(7)]
    for page in (1, 3, 7, 100):
        a.clean(); kill = 90
        code = a.run(",".join("order:" + n for n in names), KILL=kill); saved = len(a.rows("SELECT 1 FROM _frozen"))
        assert code == 137 and saved >= 5, (code, saved)
        code = a.run(FROZEN_PAGE=page); ends = a.rows("SELECT count(*), count(DISTINCT first) FROM finished")
        if code or a.rows("SELECT 1 FROM _frozen") or ends[0][0] < saved or ends[0][0] != ends[0][1]: wrong.append(f"pages of {page}: exit {code}, {saved} saved, {ends} finished")
    for n in range(1, 4): # reading a later page fails once
        a.clean(); a.run(",".join("order:" + n_ for n_ in names), KILL=90)
        code = a.run(FROZEN_PAGE=2, FAIL=f"load:{n}:before")
        if code or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"page {n} fails once: exit {code}")
    return wrong


# What `tale:200` writes and answers in each of three builds of one actor. The numbers after a wait come from local variables.
TALES = {"probe": (["A0 200", "A1 15", "A2 156"], b"A", 156), "probe-b": (["B0 200", "B1 104850", "B2 105349"], b"B", 104850), "probe-c": (["C0 200", "C1 888", "C2 1372"], b"C", 1494)}


FIRST_SAVE = {}


def first_save(image):
    """The first moment at which a killed server leaves `tale:200` saved. It moves whenever a start of the server changes."""
    if image not in FIRST_SAVE:
        with tempfile.TemporaryDirectory() as f:
            b = Actor(f); kill = 1
            while b.run("tale:200", image=image, KILL=kill) == 137 and not (b.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and b.rows("SELECT 1 FROM _frozen")): kill += 1; b.clean()
            FIRST_SAVE[image] = kill
    return FIRST_SAVE[image]


def told(a): return [w for w, in a.rows("SELECT what FROM log ORDER BY id")]


@test
def three_builds_tell_different_tales(a):
    wrong = []
    for build, (lines, letter, value) in TALES.items():
        a.clean(); code = a.run("tale:200", image=build); reply = open(a.folder + "/log.0", "rb").read()
        if code or told(a) != lines or reply != letter + value.to_bytes(8, "little"): wrong.append(f"{build}: exit {code}, {told(a)}, {reply}")
    return wrong


@test
def a_saved_call_waits_for_its_own_build(a):
    # Without a store of images: another build says so, leaves the call alone and serves its own. The right one finishes it.
    wrong = []
    a.run("tale:200", image="probe", KILL=first_save("probe")); saved = a.rows("SELECT * FROM _frozen"); begun = told(a)
    assert len(saved) == 1 and begun and begun != TALES["probe"][0], (saved, begun)
    code = a.run("_frozen:x,tale:200", image="probe-b")
    if code or a.rows("SELECT * FROM _frozen") != saved: wrong.append(f"B touched a call of A: exit {code}")
    if "other_build" not in a.err: wrong.append("B skipped a call of A in silence")
    if told(a) != begun + TALES["probe-b"][0]: wrong.append(f"after B: {told(a)}")
    if not a.rows("SELECT 1 FROM _job"): wrong.append("nothing wakes the actor any more")
    code = a.run(image="probe")
    if code or sorted(told(a)) != sorted(TALES["probe"][0] + TALES["probe-b"][0]) or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"after A came back: exit {code}, {told(a)}")
    return wrong


def tales_of(a, letter): return [w for w in told(a) if w[0] == letter]


@test
def a_saved_call_goes_on_in_its_own_image(a):
    # Three deploys. The servers share a folder of images and nothing else. Each is killed at every moment, and the next build
    # brings the old calls to their own end, beside a new call of its own.
    wrong = []; ended = 0; store = a.folder + "/images"; a.run("tale:200", FROZEN_IMAGES=store, image="probe"); n = a.moments()
    for kill in range(1, n + 1):
        a.clean(); a.run("tale:200", image="probe", KILL=kill, FROZEN_IMAGES=store); begun = len(tales_of(a, "A")) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else 0
        a.run("tale:200", image="probe-b", KILL=first_save("probe-b") - 5 + kill * 7 % 25, FROZEN_IMAGES=store)
        code = a.run("tale:200", image="probe-c", FROZEN_IMAGES=store); got = {b: tales_of(a, b) for b in "ABC"}
        want = {l.decode(): lines for lines, l, _ in TALES.values()}
        if code or got["C"] != want["C"] or got["A"] != want["A"] and (begun or got["A"]) or got["B"] not in ([], want["B"]) or a.rows("SELECT 1 FROM _frozen") or a.recorded():
            wrong.append(f"killed at {kill}: exit {code}, {got}, {a.recorded()} {a.err[-200:]}")
        ended += got["A"] == want["A"] and got["B"] == want["B"]
    return wrong + ([] if ended > n / 4 else [f"only {ended} of {n} stories had saved calls of two old builds"])


@test
def calls_of_three_images_take_turns(a):
    # All of them compute, are interrupted in the middle, and write. None sees another's memory or registers.
    wrong = []; env = dict(FROZEN_IMAGES=a.folder + "/images"); calls = ",".join(["tale:150", "burn:2"] * 4)
    for slice_ns in (5000000, 300000):
        a.clean()
        for image in TALES: code = a.run(calls, image=image, KILL=None if image == "probe-c" else 70, SLICE=slice_ns, FROZEN_CPU_MS=100000, **env)
        got = collections.Counter(told(a)); alone = {}
        for image in TALES:
            b = Actor(a.folder + "/alone"); os.makedirs(b.folder, exist_ok=True); b.clean(); b.run("tale:150", image=image); alone[image] = told(b)
        for image, lines in alone.items():
            counts = {got.pop(line, 0) for line in lines}
            if len(counts) != 1 or counts == {0} or image == "probe-c" and counts != {4}: wrong.append(f"turns of {slice_ns} ns: the calls of {image} wrote {counts}")
        if code or set(got) != {"burnt"} or got["burnt"] % 3 or a.rows("SELECT 1 FROM _frozen") or a.recorded(): wrong.append(f"turns of {slice_ns} ns: exit {code}, left over {dict(got)}, {a.recorded()}")
    return wrong


@test
def a_rollback_continues_calls_of_the_newer_build(a):
    # C has more memory than A, and its call uses it. After the rollback A's server continues it, with C's image and C's size.
    env = dict(FROZEN_IMAGES=a.folder + "/images"); a.run("tale:200", image="probe-c", KILL=first_save("probe-c"), **env)
    saved = a.rows("SELECT id, computer FROM _frozen"); assert len(saved) == 1
    code = a.run("tale:200", image="probe", **env); got = {b: tales_of(a, b) for b in "AC"}
    wrong = [] if code == 0 and got == {"A": TALES["probe"][0], "C": TALES["probe-c"][0]} and not a.rows("SELECT 1 FROM _frozen") else [f"exit {code}, {got}, {a.recorded()}, {a.err[-300:]}"]
    # A forged row names A's image and a place that only C's computers have. C's server refuses it.
    row = saved[0][1]; a.run("nap:1", image="probe", **env); names = [f[:16] for f in os.listdir(env["FROZEN_IMAGES"])]; own = struct.unpack_from("<Q", row, 40)[0]
    other = next(int(n, 16) for n in names if int(n, 16) != own); a.rows("INSERT INTO _frozen SELECT ?, ?, ?", saved[0][0], struct.unpack_from("<Q", row, 56)[0], sealed(row[:40] + struct.pack("<Q", other) + row[48:]))
    code = a.run("tale:200", image="probe-c", **env)
    if code or a.recorded() != ["wall.damaged"] or ": place" not in a.err: wrong.append(f"forged: exit {code}, {a.recorded()}, {a.err[-300:]}")
    return wrong


@test
def an_image_that_is_missing_or_damaged_harms_nobody(a):
    # The call stays saved, the log says why, new calls run. When the right file is there, the call goes on: at the next beat
    # of the job that wakes the actor, or at the next start.
    wrong = []; store = a.folder + "/images"; env = dict(FROZEN_IMAGES=store); aside = a.folder + "/aside"
    def saved_by_a():
        a.clean(); a.run("tale:200", image="probe", KILL=first_save("probe"), **env); name, = os.listdir(store); os.rename(f"{store}/{name}", aside)
        return f"{store}/{name}", open(aside, "rb").read()
    path, good = saved_by_a(); flip = lambda at: good[:at] + bytes([good[at] ^ 1]) + good[at + 1:]
    a.clean(); a.run("nap:1", image="probe-b", **env); other = open(f"{store}/{os.listdir(store)[0]}", "rb").read()
    forms = {"missing": None, "empty": b"", "cut": good[:5000], "longer": good + b"x", "one bit in the head": flip(9), "one bit in the program": flip(len(good) // 2), "one bit in the sum": flip(len(good) - 1), "another image": other}
    for name, form in forms.items():
        path, _ = saved_by_a(); saved = a.rows("SELECT * FROM _frozen"); assert len(saved) == 1
        if form is not None: open(path, "wb").write(form)
        code = a.run("tale:200", image="probe-b", **env)
        if code or a.rows("SELECT * FROM _frozen") != saved or tales_of(a, "B") != TALES["probe-b"][0] or "other_build" not in a.err: wrong.append(f"{name}: exit {code}, {told(a)}, {a.err[-300:]}")
        if form is not None and "cannot be used" not in a.err: wrong.append(f"{name}: the log does not say that the file is bad")
        # It arrives while the actor runs, beside a call of B that is saved too; the job fires before, soon after and again.
        assert a.run("tale:300", image="probe-b", KILL=first_save("probe-b") + 5, **env) == 137 and len(a.rows("SELECT 1 FROM _frozen")) == 2
        code = a.run("_frozen:x,arrive:x,_frozen:x,_frozen:x,tale:200", image="probe-b", ARRIVE=aside, ARRIVE_AS=path, **env)
        if code or tales_of(a, "A") != TALES["probe"][0] or a.rows("SELECT 1 FROM _frozen") or len(tales_of(a, "B")) != 9: wrong.append(f"{name}, then it arrives: exit {code}, {told(a)}, {a.err[-300:]}")
    # The same, killed at every moment.
    kill = 0
    while True:
        kill += 1; path, _ = saved_by_a(); code = a.run("_frozen:x,arrive:x,_frozen:x,tale:200,_frozen:x", image="probe-b", ARRIVE=aside, ARRIVE_AS=path, KILL=kill, **env)
        if os.path.exists(aside): os.rename(aside, path)
        again = a.run(image="probe-c", **env)
        if again or tales_of(a, "A") != TALES["probe"][0] or tales_of(a, "B") not in ([], TALES["probe-b"][0]) or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"it arrives, killed at {kill}: exit {again}, {told(a)}")
        if code != 137: break
    # A damaged file of the server's own image is replaced at its start.
    path, _ = saved_by_a(); open(path, "wb").write(good[:-1]); a.run(image="probe", **env)
    if open(path, "rb").read() != good or len(os.listdir(store)) != 1: wrong.append("its own damaged image was not replaced")
    # A server that cannot leave its own image in the store does not start: its calls could not go on elsewhere.
    a.clean(); open(store, "w").close(); code = a.run("tale:200", image="probe", **env)
    if code != 1 or "image" not in a.err: wrong.append(f"no store: exit {code}, {a.err[-200:]}")
    return wrong


# --- Calls that are saved as frames (docs/frames.md). `split:5` has two variables across its waits: total and round.
# Four requests in two rounds; each odd one is a write, each even one a wait at another place in the code.
FRAMES = [(1, 1, 6, 1), (2, 2, 10, 1), (3, 1, 16, 2), (4, 2, 24, 2)]  # request, position, total, round
SPLIT = ["S5 1", "S5 3", "S5 = 29"]
HEAD = 104


def frames(f): f.needs = "split"; return f


def frame_of(row):
    """Function, layout, seed and pending request, then position, padding, unused, total and round. None: not a frame."""
    size, = struct.unpack_from("<Q", row, 96)
    return struct.unpack_from("<4QHHIQQ", row, HEAD) if row[6:8] == b"\1\0" and size == 64 else None


def with_a_frame(a, image="split", **env):
    """A split call whose server died at its third request, so with its second write's answer in the row."""
    for kill in range(1, 200):
        a.clean(); code = a.run("split:5", image=image, KILL=kill, FROZEN_FRAMES=1, **env); assert code == 137, "never saved as a frame at the third request"
        rows = a.rows("SELECT id, due, computer FROM _frozen") if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []
        if rows and len(told(a)) == 2: assert frame_of(rows[0][2]), "the third request is not saved as a frame"; return rows[0]


@test
@frames
def a_split_call_is_saved_as_a_frame(a):
    # At every moment: what is saved is what the function has in its variables, and either setting continues what the other saved.
    wrong = []; seen = set(); sizes_ = {0: set(), 1: set()}
    for frames, then in ((0, 0), (0, 1), (1, 1), (1, 0)):
        for kill in range(1, 200):
            a.clean(); code = a.run("split:5", image="split", KILL=kill, FROZEN_FRAMES=frames)
            rows = [r for r, in a.rows("SELECT computer FROM _frozen")] if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []
            begun = told(a) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
            for row in rows:
                f = frame_of(row); last = begun == SPLIT; sizes_[frames].add(len(row)) # its last write comes from code that is not split
                if (f is not None) != (frames and not last): wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}: saved as {'a frame' if f else 'memory'}")
                elif f:
                    now_ = (f[3], f[4], f[7], f[8]); seen.add(now_)
                    if f[2] != 5 or f[5:7] != (0, 0) or now_ not in FRAMES: wrong.append(f"killed at {kill}: the frame says {f[2:]}")
            again = a.run(image="split", FROZEN_FRAMES=then) if code else 0
            if again or told(a) != (SPLIT if begun else []) or a.recorded() or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}, then {then}: exit {again}, {told(a)}, {a.recorded()}, {a.err[-200:]}")
            if not code: break
    print(f"      rows of {min(sizes_[0], default=0)} to {max(sizes_[0], default=0)} bytes as memory, {min(sizes_[1], default=0)} to {max(sizes_[1], default=0)} with frames")
    return wrong + ([] if sorted(seen) == FRAMES else [f"frames seen: {sorted(seen)}"])


@test
@frames
def a_split_call_is_interrupted_anywhere(a):
    # Turns so short that they end between any two steps: before a frame is offered, after it, and before its answer is fetched.
    wrong = []
    for i in range(40):
        a.clean(); code = a.run("split:5,split:5,burn:1", image="split", SLICE=1 + i * 500, FROZEN_FRAMES=1, FROZEN_CPU_MS=100000); got = collections.Counter(told(a))
        if code or got != {**{l: 2 for l in SPLIT}, "burnt": 3} or a.recorded(): wrong.append(f"turns of {1 + i * 500} ns: exit {code}, {dict(got)}, {a.recorded()}, {a.err[-200:]}")
    return wrong


@test
def the_calls_for_frames_do_not_hold_the_server(a):
    wrong = []
    for name in ("offers", "late"):
        for frames in (0, 1):
            a.clean(); code = a.run(f"{name}:1,wait:1", image="probe", FROZEN_FRAMES=frames)
            why = [m for m, in a.rows("SELECT message FROM _frozen_failed")]
            # Not "used up its computing time": then it would have held the processor until its turn or its time was over.
            if code or why != ["the actor crashed in its own computer"] or told(a).count("after") != 1: wrong.append(f"{name}, FROZEN_FRAMES={frames}: exit {code}, {why}, {told(a)}")
    return wrong


@test
def a_request_that_is_too_large_takes_its_frame_along(a):
    # It is answered inside the computer. If its frame reached the server, that would hold a frame of no request.
    wrong = []; want = None
    for frames in (0, 1):
        for kill in [0, *range(1, 200)]:
            a.clean(); code = a.run("toolarge:1", image="probe", FROZEN_FRAMES=frames, KILL=kill)
            rows = [r for r, in a.rows("SELECT computer FROM _frozen")] if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []
            if any(r[6:8] != bytes(2) for r in rows): wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}: saved as a frame")
            begun = told(a) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []; again = a.run(image="probe", FROZEN_FRAMES=frames) if code else 0; got = told(a) if begun or not kill else []
            if not kill:
                want = got
                if len(want) != 3 or "too_large" not in want[1]: return [f"told {want}, {a.err[-200:]}"]
            if again or got != (want if begun or not kill else []) or a.recorded(): wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}: exit {code}, {again}, {got}, {a.recorded()}")
            if kill and not code: break
    return wrong


# `hand:5` is split by hand (guest.c): a write, a wrong statement, a wait, a write. Its total holds what each of them answered.
HAND = ["H0 5", "H3 5173"]


@test
def a_statement_is_a_stop_for_a_frame(a):
    # Frame, write and answer are saved together (here also after the last write, so the end stays alone), and going on the statement is not sent again. A failed one leaves the row as it was.
    wrong = []; seen = {0: set(), 1: set()}
    for frames, then in ((1, 1), (1, 0), (0, 1)):
        for kill in range(1, 200):
            a.clean(); code = a.run("hand:5", image="probe", KILL=kill, FROZEN_FRAMES=frames, FROZEN_JOIN_END=0)
            rows = [r for r, in a.rows("SELECT computer FROM _frozen")] if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []
            begun = told(a) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
            for r in rows:
                kind, answered = r[6], r[64]; seen[frames].add((kind, answered, len(begun), len(r) if kind else 0))
                if kind != frames: wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}: kind {kind}")
                if kind and struct.unpack_from("<4sIQQQ", r, HEAD)[:1] != (b"HAND",): wrong.append(f"killed at {kill}: not the frame of `hand`")
            if bool(rows) != bool(begun) and code: wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}: {len(rows)} rows with {begun}") if not (begun == HAND and not rows) else None
            again = a.run(image="probe", FROZEN_FRAMES=then) if code else 0
            if again or told(a) != (HAND if begun else []) or a.recorded() or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}, then {then}: exit {again}, {told(a)}, {a.recorded()}, {a.err[-200:]}")
            if not code: break
    if len(seen[1]) != 3 or len(seen[0]) != 3: wrong.append(f"kinds of stops: {seen}")
    return wrong


@test
def a_frame_belongs_to_one_request(a):
    # Going on, the program makes another statement first: it may neither get the saved answer nor reach the database.
    wrong = []; a.run("astray:5", image="probe", FROZEN_FRAMES=1); why = a.rows("SELECT code, message FROM _frozen_failed")
    if told(a) != HAND[:1] or why != [("wall.damaged", "frame")]: wrong.append(f"astray: {told(a)}, {why}")
    a.clean(); a.run("astray:5", image="probe") # as memory it never goes on from a frame, so it never goes astray
    if told(a) != HAND or a.recorded(): wrong.append(f"astray as memory: {told(a)}, {a.recorded()}")
    # The server insists on it, not the program: whoever fetches the answer without naming the request, or sends the request again, is ended.
    for act in ("oldway", "resends"):
        a.clean(); a.run(act + ":5", image="probe", FROZEN_FRAMES=1); why = a.rows("SELECT code, message FROM _frozen_failed")
        if told(a) != HAND[:1] or why != [("wall.damaged", "frame")]: wrong.append(f"{act}: {told(a)}, {why}")
        a.clean(); a.run(act + ":5", image="probe")
        if told(a) != HAND or a.recorded(): wrong.append(f"{act} as memory: {told(a)}, {a.recorded()}")
    # Another request between the offer and its own: the frame says too little, so the call is saved as memory.
    kinds = set()
    for kill in range(1, 200):
        a.clean(); code = a.run("between:5", image="probe", KILL=kill, FROZEN_FRAMES=1)
        if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'"): kinds |= {r[6] for r, in a.rows("SELECT computer FROM _frozen")}
        begun = told(a) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
        if code: a.run(image="probe", FROZEN_FRAMES=1)
        if told(a) != (HAND if begun else []) or a.recorded(): wrong.append(f"between, killed at {kill}: {told(a)}, {a.recorded()}")
        if not code: break
    if kinds != {0}: wrong.append(f"between: kinds {kinds}")
    return wrong


def ask(row, counter):
    """The number of a request, computed here: calls/README.md, "The bytes of the number"."""
    return "ask:" + hashlib.sha256(row[8:40] + bytes(8) + row[48:56] + struct.pack("<Q", counter)).hexdigest()


def sent(a):
    """Every attempt to send: what the event says, its number, and all its bytes."""
    try: lines = open(a.folder + "/db.sent").read().split()[1::2]
    except FileNotFoundError: return []
    out = []
    for l in lines:
        b = bytes.fromhex(l); mark = b"\xa1\x6afrozen_ask\x78\x44"
        out.append((b[1], b[-68:].decode() if b[:-68].endswith(mark) and b[0] in (0x82, 0x83) else None, b))
    return out


@test
def the_number_of_a_request(a):
    # The value that calls/README.md gives for the server's own call 7: the same function makes the numbers that the next test expects.
    row = bytes(8) + bytes(range(32)) + bytes(8) + struct.pack("<Q", 7)
    return [] if ask(row, 3) == "ask:5d86a6a0f55730f15301997ec87438d95032b545f30bd95a73492e6cfcbf25e6" else [ask(row, 3)]


@test
def an_event_has_one_number(a):
    # Killed at every moment and once more after the restart. Attempts may repeat, but only with the same number and bytes, and none
    # leaves before the row says so. `tells` sends five events. Without the setting they repeat too, and nobody can see it: the control.
    wrong = []; repeats = {0: 0, 1: 0}; stages = set()
    for on, frames, again in ((1, 0, 1), (1, 0, 9), (1, 1, 4), (0, 0, 1)):
        for kill in range(1, 300):
            a.clean(); env = dict(image="probe", FROZEN_EFFECTS=on, FROZEN_FRAMES=frames); code = a.run("tells:1", KILL=kill, SEED=1, **env); first = code
            where = f"FROZEN_EFFECTS={on}, killed at {kill}"; numbers = {}
            for life in range(2):
                if not code: break
                rows = [r for r, in a.rows("SELECT computer FROM _frozen")] if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []
                out = sent(a)
                if on and rows:
                    row, = rows; flag = row[6] >> 1; stage = row[64]; count, = struct.unpack_from("<Q", row, 64); count >>= 8
                    numbers = {i: ask(row, i) for i in range(1, 6)}
                    if flag != (count > 0): wrong.append(f"{where}: flag {flag} with {count}")
                    if flag: stages.add(stage)
                    if any(w > count for w, _, _ in out): wrong.append(f"{where}: sent {[w for w, _, _ in out]} with {count} in the row")
                code = a.run(image="probe", FROZEN_EFFECTS=on, FROZEN_FRAMES=frames, KILL=kill + again if life == 0 and again > 1 else 0, SEED=2 + life)
            out = sent(a); begun = told(a) if a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") else []
            if code or begun not in ([], ["T0", "T1"]) or a.recorded() or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{where}: exit {code}, {begun}, {a.recorded()}, {a.err[-200:]}")
            if sorted({w for w, _, _ in out}) != ([1, 2, 3, 4, 5] if begun else []): wrong.append(f"{where}: sent {[w for w, _, _ in out]}")
            repeats[on] += len(out) > len(set(o[0] for o in out))
            if len(set(out)) != len({w for w, _, _ in out}): wrong.append(f"{where}: one event as two")
            if on and (len({n for _, n, _ in out}) != len(set(out)) or any(n is None or numbers and n != numbers[w] for w, n, _ in out)): wrong.append(f"{where}: numbers {[(w, n) for w, n, _ in out]}")
            if not on and any(n for _, n, _ in out): wrong.append(f"{where}: a number without the setting")
            if not first: break
    if not repeats[0] or not repeats[1]: wrong.append(f"no event was ever sent twice: {repeats}")
    if stages != {0, 1, 2}: wrong.append(f"stages seen: {stages}")
    print("      stories with a repeated event:", {f"FROZEN_EFFECTS={k}": v for k, v in repeats.items()})
    return wrong


@test
def the_history_of_requests_that_leave(a):
    # history/check.py judges what the server really did (story.py), rule A22 among the others. Killed at every moment and once more.
    wrong = []; checked = 0; reached = collections.Counter(); parts = []
    def part(i, call, action, env, plain, again):
        os.makedirs(f"{a.folder}/part{i}"); b = Actor(f"{a.folder}/part{i}"); bad = []; n = 0; seen = collections.Counter()
        for kill in range(1, 300):
            b.clean(); code = first = b.run(action, KILL=kill, SEED=1, **env); wall = 0
            begun = b.rows("SELECT 1 FROM sqlite_master WHERE name = '_trace'") and b.rows("SELECT 1 FROM _trace")
            if code and begun and again: wall += 1000; code = b.run(KILL=again + kill % 7, SEED=2, WALL_S=wall, **env)
            if code: b.run(SEED=3, WALL_S=wall + 1000, **env)
            if not first: break
            if not b.rows("SELECT 1 FROM _trace"): continue # it was never saved: nothing of it happened
            why, v, _ = story.judge(b.folder, call, plain); n += v.checked["A22"]; seen.update(set(v.moments))
            if why: bad.append(f"{action}, {env}, killed at {kill}, then {again}: {why[:3]}")
        return bad, n, seen
    for call, action, sets in (("tells", "tells:1", dict(FROZEN_EFFECTS=1)), ("tells", "tells:1", dict(FROZEN_EFFECTS=1, FROZEN_FRAMES=1)), ("soon", "soon:9000000", dict(FROZEN_PLANS=1)), ("plan", "plan:9000000", dict(FROZEN_PLANS=1, FROZEN_EFFECTS=1))):
        env = dict(image="probe", STORY=1, **sets); a.clean(); code = a.run(action, SEED=1, **env); why, _, (_, _, _, plain) = story.judge(a.folder, call)
        if code or why: wrong.append(f"{action} undisturbed: exit {code}, {why}")
        else: parts += [(call, action, env, plain, again) for again in (0, 5, 19)]
    with ThreadPoolExecutor(4) as pool:
        for bad, n, seen in pool.map(lambda x: part(x[0], *x[1]), enumerate(parts)): wrong += bad; checked += n; reached += seen
    if checked < 1000 or not reached["a broadcast sent by two lives"]: wrong.append(f"{checked} requests checked, reached {dict(reached)}")
    print("     ", checked, "requests checked,", reached["a broadcast sent by two lives"], "stories with one sent by two lives")
    return wrong


@test
def a_row_with_a_request(a):
    # A row whose request is still to be sent, changed with a right sum; and storage that fails around the save before it.
    wrong = []; good = None
    for kill in range(1, 200):
        a.clean(); a.run("tells:1", image="probe", KILL=kill, FROZEN_EFFECTS=1)
        rows = a.rows("SELECT computer FROM _frozen") if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []
        if rows and rows[0][0][6] == 2 and rows[0][0][64] == 2: good = rows[0][0]; break
    if not good: return ["no such row"]
    saved = open(a.folder + "/db", "rb").read(); n, = struct.unpack_from("<Q", good, 96); at = HEAD + 12 * n + 8
    def put(i, form, v): return sealed(good[:i] + struct.pack(form, v) + good[i + struct.calcsize(form):])
    for name, row, why in (("no count", put(64, "<Q", 2), "stage"),):
        a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ?", row); code = a.run(image="probe")
        if code or a.recorded() != ["wall.damaged"] or f"call: {why} " not in a.err or sent(a): wrong.append(f"{name}: exit {code}, {a.recorded()}, {a.err[-200:]}, sent {len(sent(a))}")
    # Lengths inside the request that point past its end, behind a right sum: nothing is read outside (the address checker is on).
    for v in (2**64 - 1, 2**31, 70000):
        a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ?", put(at + 8, "<Q", v)); code = a.run(image="probe")
        if code: wrong.append(f"a length of {v}: exit {code}, {a.err[-300:]}")
    for fail in ("wait:1:refuse", "wait:1:before", "wait:1:after", "wait:2:after:3", "wait:3:before:3"):
        a.clean(); code = a.run("tells:1", image="probe", FROZEN_EFFECTS=1, FAIL=fail); out = sent(a)
        if code or told(a) != ["T0", "T1"] or [w for w, _, _ in out] != [1, 2, 3, 4, 5]: wrong.append(f"FAIL={fail}: exit {code}, {told(a)}, sent {[w for w, _, _ in out]}")
    a.clean(); code = a.run("tells:1", image="probe", FROZEN_EFFECTS=1, FAIL="wait:1:before:0") # it can never be saved, so it never leaves
    if sent(a) or not any("wall.unknown" in h for h in a.heard): wrong.append(f"never saved: exit {code}, {a.heard}, sent {len(sent(a))}")
    a.clean(); a.run("badtell:1", image="probe", FROZEN_EFFECTS=1)
    if told(a) != ["before", "told wall.bad_event"] or sent(a): wrong.append(f"no array: {told(a)}, sent {len(sent(a))}")
    return wrong


DAY0 = 1800000000000  # ms: the time of day of the stand-in when it starts
AT = 1900000000000    # ms: when the second call of `plan` is due
FAST = [("_frozen", 15000, "_frozen")]


def planned(a): return a.rows("SELECT number, due, action, args FROM _planned ORDER BY due")


def jobs(a): return a.rows("SELECT name, every_ms, action FROM _job")


@test
def a_planned_call_is_written_once(a):
    # `plan` writes, plans two calls and writes down the number that it got for each. At every stop, and once more after the restart:
    # what is planned has a job, a saved call has the job with its usual period, and at the end there are two rows, no more and no less.
    wrong = []; slow = 0; calls = "plan:600000,sleep:idle,plan:700000,sleep:idle"; env = dict(image="probe", FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1)
    def look(where):
        nonlocal slow
        has = lambda t: a.rows("SELECT 1 FROM sqlite_master WHERE name = ?", t)
        rows, job = planned(a), jobs(a); saved = a.rows("SELECT computer FROM _frozen") if has("_frozen") else []; lines = told(a) if has("log") else []
        if (rows or saved) and len(job) != 1: wrong.append(f"{where}: {len(rows)} planned, {len(saved)} saved, jobs {job}")
        if saved and job != FAST: wrong.append(f"{where}: a saved call with {job}")
        slow += bool(rows and job and job != FAST)
        numbers = [w[3:] for w in lines if w[0] == "P" and w != "P0"]
        if len(set(numbers)) != len(numbers) or not set(numbers) <= {r[0] for r in rows}: wrong.append(f"{where}: {lines} with {rows}")
        return rows, job, lines
    # The last number: whether later lives wait for the alarm. The table of the stand-in notes for each row whether the engine had one.
    for alarm, again, then in ((0, 1, 0), (0, 7, 1), (1, 3, 1)):
        for kill in range(1, 400):
            a.clean(); code = first = a.run(calls, KILL=kill, SEED=1, FROZEN_ALARM_STORED=alarm, **env); where = f"alarm {alarm}, killed at {kill}"; look(where)
            if not alarm: a.rows("UPDATE _planned SET sure = 1") # this life did not promise it
            if code: code = a.run(KILL=kill % 50 + again, SEED=2, FROZEN_ALARM_STORED=then, **env); look(where + " and once more")
            if code: code = a.run(SEED=3, FROZEN_ALARM_STORED=then, **env)
            if then and a.rows("SELECT 1 FROM _planned WHERE sure = 0"): wrong.append(f"{where}: added before the engine had an alarm")
            rows, job, lines = look(where + ", at the end"); begun = lines.count("P0")
            if code or a.rows("SELECT 1 FROM _frozen") or a.recorded(): wrong.append(f"{where}: exit {code}, {a.recorded()}, {a.err[-200:]}")
            if len(rows) != 2 * begun or len(lines) != 3 * begun: wrong.append(f"{where}: {len(rows)} rows, {lines}")
            if [r[1] for r in rows if r[3] == b"\x81\1"] != [AT * 10**6] * begun or any(r[2] != "later" or r[3] not in (b"\x81\0", b"\x81\1") for r in rows): wrong.append(f"{where}: {rows}")
            if any(not (DAY0 + 600000) * 10**6 <= r[1] <= (DAY0 + 800000) * 10**6 for r in rows if r[3] == b"\x81\0"): wrong.append(f"{where}: due {rows}")
            if not first: break
    if slow < 9: wrong.append(f"only {slow} stops with the slower job")
    return wrong


@test
def the_job_of_calls_that_wait_for_later(a):
    # Its period ends when the earliest is due, and is never longer than the setting. With nothing left to wait for the job goes.
    wrong = []; env = dict(image="probe", FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1) # asleep: once no call is open
    for v, longest, least, most in ((60000, 600000, 55000, 60000), (2000, 600000, 5000, 5000), (9000000, 600000, 600000, 600000), (9000000, 20000, 20000, 20000)):
        a.clean(); code = a.run(f"plan:{v},sleep:idle", FROZEN_SLOW_WAKE_MS=longest, **env); job = jobs(a)
        if code or len(job) != 1 or not least <= job[0][1] <= most: wrong.append(f"due in {v} ms, longest {longest}: exit {code}, {job}")
    a.rows("DELETE FROM _planned"); a.run("_frozen:x", **env)
    if jobs(a): wrong.append(f"nothing waits: {jobs(a)}")
    for between in ("", "quiet:,"): # the call comes while the job is being changed, or after it
        a.clean(); code = a.run(f"plan:60000,sleep:idle,{between}hand:5", **env)
        if code or jobs(a) != FAST or told(a)[-2:] != HAND: wrong.append(f"a call after the change: exit {code}, {jobs(a)}, {told(a)}")
    # The job is slow, fires and stays, because the storage fails when the earliest is asked for. The next call gets the usual period all the same.
    for how in ("refuse", "before", "after"):
        a.clean(); code = a.run("plan:9000000,sleep:idle,pass:21000,hand:5", FROZEN_SLOW_WAKE_MS=20000, FAIL=f"earliest:5:{how}", **env)
        if code or jobs(a) != FAST or told(a)[-2:] != HAND: wrong.append(f"a call after a slow job that stayed, {how}: exit {code}, {jobs(a)}, {told(a)}")
    # While a call is open, or when the actor starts, the next beat comes no later than the earliest call that waits.
    a.clean(); code = a.run("plan:9000", **env); job = jobs(a)
    if code or not 5000 <= job[0][1] <= 9000: wrong.append(f"the call before is just over: exit {code}, {job}")
    due = lambda ms: a.rows("UPDATE _planned SET due = ? WHERE due < ?", (DAY0 + ms) * 10**6, AT * 10**6)
    for ms, least, most in ((9000, 8000, 9000), (3000, 5000, 5000), (100000, 15000, 15000)):
        due(ms); code = a.run(**env); job = jobs(a)
        if code or not least <= job[0][1] <= most: wrong.append(f"at a start, due in {ms} ms: exit {code}, {job}")
    due(9000); code = a.run(FAIL="earliest:1:before", **env); job = jobs(a) # asked once more after the start
    if code or not 8000 <= job[0][1] <= 9000: wrong.append(f"at a start, no answer at first: exit {code}, {job}")
    # The storage fails while it is asked or the job is changed: a job stays, whatever it is.
    for what in ("earliest:1", "earliest:2", "earliest:3", "earliest:4", "job:2", "job:3"):
        for how in ("refuse", "before", "after"):
            a.clean(); code = a.run("plan:60000,sleep:idle,hand:5", FAIL=f"{what}:{how}", **env)
            if code or len(jobs(a)) != 1 or jobs(a)[0][1] > 15000 or told(a)[-2:] != HAND: wrong.append(f"{what} {how}: exit {code}, {jobs(a)}, {told(a)}")
    return wrong


@test
def the_next_beat_never_moves_past_a_call_that_is_due(a):
    # Another period counts from the moment it is set, so every change could push the job back. Stopped at every moment of a story in
    # which the job becomes slower, faster and is set at a start: once it fires in time for the call that waits, it stays so.
    wrong = []; seen = 0; env = dict(image="probe", FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1, SEED=1)
    late = lambda: a.rows("SELECT at - (SELECT min(due) FROM _planned) / 1000000 FROM _job")[0][0] # ms; the time of day rounds
    has = lambda: a.rows("SELECT 1 FROM sqlite_master WHERE name = '_planned'") and a.rows("SELECT 1 FROM _planned") and jobs(a)
    for calls in ("plan:9000,sleep:idle,hand:5", "plan:9000,sleep:idle,hand:5,sleep:idle,hand:6"):
        good = 0
        for kill in range(1, 300):
            a.clean(); code = a.run(calls, KILL=kill, **env)
            if has():
                if late() <= 5: good = 1; seen += 1
                elif good: wrong.append(f"{calls}, stopped at {kill}: {late()} ms late, {jobs(a)}")
            if not code: break
        if code or not good or late() > 5: wrong.append(f"{calls}: exit {code}, {late()} ms late")
    # The same at a start: the job of the last life is right, and this one dies at every moment.
    a.clean(); a.run("plan:9000,sleep:idle", **env); before = open(a.folder + "/db", "rb").read()
    if late() > 5: wrong.append(f"before the start: {late()} ms late")
    for kill in range(1, 100):
        a.clean(); open(a.folder + "/db", "wb").write(before); code = a.run(KILL=kill, **env)
        if late() > 5: wrong.append(f"a start, stopped at {kill}: {late()} ms late, {jobs(a)}")
        if not code: break
    if seen < 20: wrong.append(f"only {seen} stops with the job in time")
    return wrong


@test
def a_call_that_is_due_has_its_beat(a):
    # Other calls are planned when one is already due and waits for its beat: none may push that beat back. Nor may a call that comes or
    # ends. The next beat after its time comes within 5 s, the least that Rivet takes, however many there are.
    wrong = []; env = dict(image="probe", FROZEN_PLANS=1); seen = 0
    for more in ("soon:8000,pass:7500,", "soon:9000,pass:4500,", "soon:9000,pass:1000,", "plan:12000,pass:4800,", "soon:9000,sleep:idle,hand:5,sleep:idle,pass:4500,", "soon:100,pass:4500,", "soon:100,soon:9000,pass:3000,"):
        for rounds in range(5):
            for sets in ({}, dict(FROZEN_SLEEP_REMOVES_JOB=1)):
                for first in ("soon:2000,pass:4500,", "soon:9000,pass:9000,", "soon:6000,pass:5900,", "soon:100,pass:3000,"):
                    calls = first + more * rounds + "pass:20000"; a.clean(); code = a.run(calls, SEED=1, **sets, **env)
                    beats = [int(l.split()[1]) for l in a.log if l.startswith("beat ")]; late = []
                    for _, due, *_ in planned(a):
                        ms = due / 10**6 - DAY0
                        if ms < 10**9: late.append(min([b for b in beats if b >= ms - 1] or [10**9]) - ms); seen += 1
                    if code or not late or max(late) > 5010: wrong.append(f"{calls}, {sets}: exit {code}, late by {[round(x) for x in late]} ms, beats {beats}")
    if seen < 200: wrong.append(f"only {seen} planned calls")
    return wrong


@test
def a_plan_in_the_last_write(a):
    # It is in the commit that also ends the call. Whatever happens to that commit, the job is in time for the planned call when the caller hears the end.
    wrong = []; env = dict(image="probe", FROZEN_PLANS=1)
    for joined in (1, 0):
        for fail in (None, "commit:2:refuse", "commit:2:before", "commit:2:after"):
            a.clean(); code = a.run("lastplan:9000", FROZEN_JOIN_END=joined, FAIL=fail, **env); job = jobs(a)
            if code or a.heard != ["ok 9000"] or len(planned(a)) != 1 or told(a) != ["P0"] or len(job) != 1 or not 5000 <= job[0][1] <= 9000:
                wrong.append(f"joined {joined}, {fail}: exit {code}, heard {a.heard}, {len(planned(a))} planned, {jobs(a)}")
    return wrong


@test
def one_change_of_the_job_at_a_time(a):
    # Two that are on their way together have no order in Rivet, so the older time could win. The stand-in turns them round.
    wrong = []; env = dict(image="probe", FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1, SWAP=1)
    late = lambda: a.rows("SELECT at - (SELECT min(due) FROM _planned) / 1000000 FROM _job")[0][0]
    for calls in ("plan:14000,plan:9000", "plan:14000,plan:11000,plan:8000", "plan:13000,sleep:idle,hand:5,hand:6,plan:8000", "plan:9000,plan:14000,sleep:idle,plan:7000",
                  "soon:14000,soon:9000", "soon:14000,soon:12000,soon:10000,soon:8000", "soon:14000,hand:5,soon:12000,hand:6,soon:9000", "plan:14000,soon:12000,soon:9000", "hand:5,soon:14000,plan:12000,soon:9000",
                  "soon:14000,second:9000", "soon:14000,soon:12000,second:9000"):
        for seed in range(1, 9):
            a.clean(); code = a.run(calls, SEED=seed, **env)
            if "two changes of the job" in a.log: wrong.append(f"{calls}, seed {seed}: two at a time")
            if code or late() > 5: wrong.append(f"{calls}, seed {seed}: exit {code}, {late()} ms late, {jobs(a)}")
    # An answer to "which is the earliest" that was read before a commit and comes after it is not used.
    for calls in ("plan:14000,plan:9000", "plan:14000,plan:12000,plan:10000,plan:8000"):
        for seed in range(1, 9):
            a.clean(); code = a.run(calls, SEED=seed, EARLY=1, **env)
            if code or late() > 5 or "a change of the job past a planned call" in a.log: wrong.append(f"{calls}, seed {seed}, early answers: exit {code}, {late()} ms late, {[l for l in a.log if 'past' in l]}")
    # One that fails is tried again, and is never passed over in silence. The first one is the start's; `wait` keeps the server there.
    for how in ("refuse", "before", "after"):
        a.clean(); code = a.run("soon:9000,wait:6000", FAIL=f"job:2:{how}", **env)
        if code or late() > 5 or "the repeating job" not in a.err: wrong.append(f"{how}: exit {code}, {late()} ms late, {a.err[-200:]}")
        a.clean(); code = a.run("soon:9000,wait:6000", FAIL=f"job:2:{how}:99", **env)
        if code or len(jobs(a)) != 1 or "stays as it was" not in a.err: wrong.append(f"{how}, for ever: exit {code}, {jobs(a)}, {a.err[-200:]}")
    return wrong


@test
def only_the_job_wakes_the_actor_by_its_action(a):
    # The same action from outside is an action that the program does not have. It touches neither the job nor a row.
    wrong = []; asks = dict(FROZEN_SLEEP_REMOVES_JOB=1)
    a.clean(); code = a.run("order:a"); kept = jobs(a); code = a.run("_frozen:outside")
    if code or kept != FAST or jobs(a) != FAST or a.heard == ["ok outside"]: wrong.append(f"exit {code}, {kept}, then {jobs(a)}, heard {a.heard}")
    a.run("_frozen:x")
    if jobs(a) or a.heard != ["ok x"]: wrong.append(f"the job itself: {jobs(a)}, heard {a.heard}")
    return wrong


@test
def a_call_that_cannot_be_planned(a):
    wrong = []; env = dict(image="probe", FROZEN_PLANS=1); full = ["P0", "P1", "P2"]; short = lambda: [w[:2] for w in told(a)]
    a.run("badplan:1", **env)
    if told(a) != ["P0", "told wall.bad_arguments", "told wall.not_offered", "told wall.bad_time", "told wall.bad_time"] or planned(a): wrong.append(f"bad requests: {told(a)}, {planned(a)}")
    a.clean(); a.run("plan:1000", image="probe")
    if told(a) != ["P0"] + ["told wall.no_plans"] * 2 or planned(a): wrong.append(f"without the setting: {told(a)}")
    a.clean(); a.run("plan:1000", PLAN_SAYS="bad_action:1", **env)
    if told(a)[1] != "told wall.bad_action" or len(planned(a)) != 1: wrong.append(f"the table refuses: {told(a)}, {planned(a)}")
    for says in ("later:1", "later:3", "storage:2", "gone:1"): # the step starts again
        a.clean(); code = a.run("plan:1000", PLAN_SAYS=says, **env)
        if code or short() != full or len(planned(a)) != 2: wrong.append(f"{says}: exit {code}, {told(a)}, {planned(a)}")
    for says in ("later:9999", "gone:9999"): # nothing half done: the call stays saved, and goes on when it can
        a.clean(); a.run("plan:1000", PLAN_SAYS=says, **env); left = len(a.rows("SELECT 1 FROM _frozen")), short(), len(planned(a)); a.run(**env)
        if left != (1, ["P0"], 0) or short() != full or len(planned(a)) != 2 or a.recorded(): wrong.append(f"{says}: {left}, then {told(a)}, {planned(a)}, {a.recorded()}")
    for what in ("plan:1", "plan:2", "save:2", "commit:2", "commit:3"):
        for how in ("refuse", "before", "after"):
            a.clean(); code = a.run("plan:1000", FAIL=f"{what}:{how}", **env)
            if code or short() != full or len(planned(a)) != 2: wrong.append(f"{what} {how}: exit {code}, {told(a)}, {planned(a)}")
    return wrong


@test
def a_row_that_this_server_cannot_judge_stays(a):
    # What a later build may write: another format, another kind, another stage, another request, a seal although this server has no key.
    # Such a row is not run, not changed and not ended. It is named, it keeps the job, and the actor's other call goes on.
    wrong = []; key = "11" * 32; job = "SELECT 1 FROM _job"
    def begin(**env):
        for kill in range(1, 200):
            a.clean(); a.run("tells:1", image="probe", KILL=kill, FROZEN_EFFECTS=1, **env)
            rows = a.rows("SELECT computer FROM _frozen") if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []
            if rows and rows[0][0][6] == 2 and rows[0][0][64] == 2: return rows[0][0]
    good = begin(); n, = struct.unpack_from("<Q", good, 96); at = HEAD + 12 * n + 8
    def put(i, form, v, right=True): b = good[:i] + struct.pack(form, v) + good[i + struct.calcsize(form):]; return sealed(b) if right else b
    begun = open(a.folder + "/db", "rb").read(); forms = [("a seal and no key", None, "other_key")]
    for right in (True, False): # the sum of a format that nobody knows here says nothing
        forms += [("format 7", put(4, "<H", 7, right), "format"), ("another kind", put(6, "<H", 4 | 2, right), "format"), ("another kind of place", put(6, "<H", 256 | 2, right), "format")]
    forms += [("stage 3", put(64, "<Q", 3 | 1 << 8), "other_stage"), ("a stage without the flag", put(6, "<B", 0), "other_stage"), ("another request", put(at, "<Q", 26), "other_request")]
    for name, row, why in forms:
        a.clean()
        if row: open(a.folder + "/db", "wb").write(begun); a.rows("UPDATE _frozen SET computer = ?", row)
        else: begin(FROZEN_KEY=key)
        before = a.rows("SELECT * FROM _frozen"); was = len(sent(a))
        for life in (1, 2): # and nothing adds up over the starts
            code = a.run("hand:5,sleep:idle", image="probe", FROZEN_SLEEP_REMOVES_JOB=1, FROZEN_EFFECTS=1)
            if code or a.rows("SELECT * FROM _frozen") != before or a.recorded() or len(sent(a)) != was: wrong.append(f"{name}, start {life}: exit {code}, recorded {a.recorded()}, {len(a.rows('SELECT 1 FROM _frozen'))} rows, sent {len(sent(a)) - was}")
            if a.err.count(f"call: {why} ") != 1: wrong.append(f"{name}, start {life}: {a.err[-200:]}")
            if a.heard != ["ok 5"]: wrong.append(f"{name}, start {life}: the other call heard {a.heard}")
            if not a.rows(job): wrong.append(f"{name}, start {life}: no job")
        # A server that knows the row goes on with it.
        if row: a.rows("UPDATE _frozen SET computer = ?", good)
        code = a.run(image="probe", FROZEN_EFFECTS=1, **({} if row else dict(FROZEN_KEY=key)))
        if code or a.rows("SELECT 1 FROM _frozen") or [w for w in told(a) if w[0] == "T"] != ["T0", "T1"]: wrong.append(f"{name}, back again: exit {code}, {told(a)}")
    return wrong


@test
def no_call_is_saved_before_the_engine_has_the_alarm(a):
    # The stand-in's engine has an alarm only when somebody waited for it. A saved call without one is stranded if the server dies there.
    wrong = []; stranded = {0: 0, 1: 0}
    for stored in (0, 1):
        for kill in range(1, 300):
            a.clean(); code = a.run("order:a,sleep:idle,order:c", KILL=kill, program="everypoint", FROZEN_ALARM_STORED=stored, FROZEN_SLEEP_REMOVES_JOB=1)
            if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and a.rows("SELECT 1 FROM _frozen") and not a.rows("SELECT 1 FROM _engine"): stranded[stored] += 1
            if code != 137: break
        if code or (p := problems(a.folder)): wrong.append(f"FROZEN_ALARM_STORED={stored}: exit {code}")
    if stranded[1] or not stranded[0]: wrong.append(f"stopped with a saved call and no alarm: {stranded}")
    for how in ("refuse", "before", "after"): # the engine or the library fails once
        a.clean(); code = a.run("order:a,order:c", FAIL=f"stored:1:{how}", FROZEN_ALARM_STORED=1)
        if code or sorted(a.heard) != ["ok a", "ok c"] or problems(a.folder): wrong.append(f"{how}: exit {code}, heard {a.heard}")
    a.clean(); code = a.run("order:a", FAIL="stored:1:before:0", FROZEN_ALARM_STORED=1) # it never answers well
    if any(h.startswith("ok") for h in a.heard) or a.rows("SELECT 1 FROM started"): wrong.append(f"never stored: exit {code}, heard {a.heard}")
    return wrong


@test
@frames
def a_changed_frame_is_refused(a):
    id_, due, good = with_a_frame(a); saved = open(a.folder + "/db", "rb").read(); wrong = []; assert sealed(good) == good
    def check(name, row, recorded, message=None, end=None):
        a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ?", row)
        code = a.run(image="split", FROZEN_FRAMES=1); why = a.rows("SELECT code, message FROM _frozen_failed"); left = a.rows("SELECT 1 FROM _frozen")
        if code or left or [c for c, _ in why] != recorded or message and why[0][1] != message or told(a) != SPLIT[:2] + (end or []): wrong.append(f"{name}: exit {code}, {why}, {told(a)}, {len(left)} left")
    put = lambda at, form, v: good[:at] + struct.pack(form, v) + good[at + struct.calcsize(form):]
    check("unchanged", good, [], end=SPLIT[2:])
    # By accident: any changed byte of the frame record. The sum of the row notices.
    for k in range(HEAD, HEAD + 64): check(f"byte {k}", good[:k] + bytes([good[k] ^ 1 << k % 8]) + good[k + 1:], ["wall.damaged"], "sum")
    # On purpose, with the sum put right: whatever does not fit the function is refused in the call's own computer.
    f = HEAD
    for name, at, form, v in [("a request of another round", f + 24, "<Q", 1), ("a request at another place", f + 24, "<Q", 4), ("no request", f + 24, "<Q", 0), ("an impossible request", f + 24, "<Q", 5), ("position 0", f + 32, "<H", 0), ("position 2", f + 32, "<H", 2), ("padding", f + 34, "<H", 8), ("an unused byte", f + 39, "<B", 1), ("a frame of another request", f + 56, "<Q", 1)]:
        check(name, sealed(put(at, form, v)), ["wall.damaged"], "frame")
    for size in (0, 7, 8, 31, 40, 63, 65, 72, 88):
        body = (good[f:f + 64] + bytes(100))[:size]; check(f"a record of {size} bytes", sealed(good[:96] + struct.pack("<Q", size) + body + good[f + 64:]), ["wall.damaged"], "frame")
    for size in (2**64 - 1, 2**32, 100000, 60000): check(f"a length of {size}", sealed(put(96, "<Q", size)), ["wall.damaged"], "changes")
    # Another function or another layout is another program's frame. That ends nothing: the call stays, with its wake-up.
    for name, at in (("another function", f), ("another layout", f + 8)):
        a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ?", sealed(put(at, "<Q", 1))); before = a.rows("SELECT * FROM _frozen")
        code = a.run("sleep:idle", image="split", FROZEN_FRAMES=1, FROZEN_SLEEP_REMOVES_JOB=1); count = a.err.count("refused a saved call: other_layout ")
        if code or count != 1 or a.rows("SELECT * FROM _frozen") != before or a.recorded() or told(a) != SPLIT[:2] or not a.rows("SELECT 1 FROM _job"): wrong.append(f"{name}: exit {code}, {count} reports, {a.recorded()}, {told(a)}, jobs {a.rows('SELECT 1 FROM _job')}")
        a.rows("UPDATE _frozen SET computer = ?", good); code = a.run(image="split", FROZEN_FRAMES=1)
        if code or told(a) != SPLIT or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{name}, then the right program: exit {code}, {told(a)}")
    # Another value with a right sum is another valid frame. No kind of saved call can know better: it goes on, once, with that value.
    check("another total", sealed(put(f + 40, "<Q", 17)), [], end=["S5 = 30"])
    # A kind that this server does not know may be a newer server's: it stays.
    for kind in (4, 5, 0x101):
        a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ?", sealed(put(6, "<H", kind))); before = a.rows("SELECT * FROM _frozen")
        code = a.run(image="split", FROZEN_FRAMES=1)
        if code or a.rows("SELECT * FROM _frozen") != before or "call: format " not in a.err: wrong.append(f"the unknown kind {kind}: exit {code}, {a.err[-200:]}")
    return wrong


@test
@frames
def a_frame_of_another_build_is_refused_by_name(a):
    # B keeps the same two variables in each other's places, so A's frame would give a wrong total there and no error.
    wrong = []; id_, due, row = with_a_frame(a); saved = a.rows("SELECT * FROM _frozen"); env = dict(FROZEN_FRAMES=1)
    code = a.run("split:9", image="split-b", **env)
    if code or a.rows("SELECT * FROM _frozen") != saved or "call: other_build " not in a.err: wrong.append(f"B: exit {code}, {a.err[-300:]}")
    if told(a) != SPLIT[:2] + ["S9 1", "S9 3", "S9 = 33"]: wrong.append(f"after B: {told(a)}")
    code = a.run(image="split", **env)
    if code or told(a)[-1] != SPLIT[2] or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"A came back: exit {code}, {told(a)}")
    # With a store of images B's server continues it, in A's image.
    env["FROZEN_IMAGES"] = a.folder + "/images"; id_, due, row = with_a_frame(a, FROZEN_IMAGES=env["FROZEN_IMAGES"]); own, = struct.unpack_from("<Q", row, 40)
    code = a.run("split:9", image="split-b", **env); got = [w for w in told(a) if w.startswith("S5")]
    if code or got != SPLIT or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"B with A's image: exit {code}, {got}, {a.err[-300:]}")
    # Forged, with the sum put right: the row says that it is B's. Then the layout, which names each variable, still tells them apart.
    other = next(int(f[:16], 16) for f in os.listdir(env["FROZEN_IMAGES"]) if int(f[:16], 16) != own)
    a.rows("INSERT INTO _frozen SELECT ?, ?, ?", id_ + 1000, due, sealed(row[:40] + struct.pack("<QQ", other, id_ + 1000) + row[56:])); before = told(a)
    code = a.run(image="split-b", **env); why = a.rows("SELECT code, message FROM _frozen_failed")
    if code or why or told(a) != before or "call: other_layout " not in a.err or len(a.rows("SELECT 1 FROM _frozen")) != 1: wrong.append(f"forged: exit {code}, {why}, {told(a)}, {a.err[-300:]}")
    return wrong


def order(f): f.needs = "order"; return f


def orders(a):
    """Rows of `started` and `finished`, and each saved call: is it a frame, its bytes, the bytes of its answer, the row."""
    if not a.rows("SELECT 1 FROM sqlite_master WHERE name = 'finished'"): return [], [], [] # made after `started`
    saved = []
    for row, in a.rows("SELECT computer FROM _frozen") if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else []:
        n, = struct.unpack_from("<Q", row, 96); frame = row[6:8] == b"\1\0"; at = HEAD + (n if frame else 12 * n)
        length, = struct.unpack_from("<Q", row, at); assert len(row) == at + 16 + length, f"the row says {'frame' if frame else 'memory'} and is not one"
        saved.append((frame, len(row), length, row))
    return a.rows("SELECT id, name FROM started"), a.rows("SELECT name, first FROM finished"), saved


@test
@order
def a_blood_call_is_a_frame_only_while_it_waits(a):
    # Insert (memory), wait (frame), select (memory, in a computer that began from the frame), insert (memory).
    # Stopped at every moment, and continued by a server with either setting.
    wrong = []; sizes_ = {}
    for frames, then in ((1, 1), (1, 0), (0, 1)):
        stops = []
        for kill in range(1, 200):
            a.clean(); code = a.run("order:tea", image="order", KILL=kill, FROZEN_FRAMES=frames, FROZEN_JOIN_END=0); started, finished, saved = orders(a)
            for f, size, length, _ in saved:
                stop = (len(finished), length); kind = "frame" if f else "memory"
                if stops[-1:] != [(stop, kind)]: stops.append((stop, kind))
                sizes_.setdefault((frames, kind), set()).add(size)
            if code: code = a.run(image="order", FROZEN_FRAMES=then); again = True
            else: again = False
            if code or orders(a) != (([(1, "tea")], [("tea", 1)], []) if started else ([], [], [])) or a.recorded(): wrong.append(f"FROZEN_FRAMES={frames}, killed at {kill}, then {then}: exit {code}, {orders(a)[:2]}, {a.recorded()}, {a.err[-200:]}")
            if not again: break
        kinds = [k for _, k in stops]; waits = [k for (_, length), k in stops if length == 0]
        if kinds != (["memory", "frame", "memory", "memory"] if frames else ["memory"] * 4) or len(waits) != 1: wrong.append(f"FROZEN_FRAMES={frames}: stops {stops}")
    print("      bytes of a row: " + "; ".join(f"FROZEN_FRAMES={f}, {k}: {sorted(v)}" for (f, k), v in sorted(sizes_.items())))
    return wrong


@test
@order
def one_kind_is_never_read_as_the_other(a):
    # The kind of each row is changed, by accident and with the sum or the seal put right. Nothing of it may run: no second insert.
    wrong = []
    for env in ({}, dict(FROZEN_KEY=key(OLD))):
        put_right = (lambda row: resealed(row)) if env else sealed; seen = set()
        for kill in range(1, 200):
            a.clean()
            if a.run("order:tea", image="order", KILL=kill, FROZEN_FRAMES=1, SEED=1, FROZEN_JOIN_END=0, **env) != 137: break
            if not (a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and (rows := a.rows("SELECT computer FROM _frozen"))): continue
            row = rows[0][0]
            if (row[6], len(row)) in seen: continue
            seen.add((row[6], len(row))); saved = open(a.folder + "/db", "rb").read(); before = a.rows("SELECT * FROM started"), a.rows("SELECT * FROM finished")
            other = row[:6] + bytes([1 - row[6]]) + row[7:]
            for name, form, whys in (("by accident", other, ("seal" if env else "sum",)), ("on purpose", put_right(other), ("changes", "length"))):
                a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ?", form); code = a.run(image="order", FROZEN_FRAMES=1, **env)
                why = [m for m, in a.rows("SELECT message FROM _frozen_failed")]; after = a.rows("SELECT * FROM started"), a.rows("SELECT * FROM finished")
                if code or len(why) != 1 or why[0] not in whys or a.recorded() != ["wall.damaged"] or after != before: wrong.append(f"kind {row[6]} of {len(row)} bytes, {name}: exit {code}, {why}, {after}")
        if len(seen) != 4 or sorted(k for k, _ in seen) != [0, 0, 0, 1]: wrong.append(f"rows seen: {sorted(seen)}")
    return wrong


# --- The seal of docs/seal.md. tests/seal/seal.py makes and checks it here, not the server's own code.
OLD, NEW = bytes(range(32)), bytes(range(100, 132))
def key(*secrets): return ",".join(s.hex() for s in secrets)
def judged(row, *secrets, space="one"): return seal.check(secrets, "row", seal.space(space), row[:-40], row[-40:])
def resealed(row, secret=OLD, space=None): return row[:-40] + seal.make(secret, "row", space or row[8:24], row[:-40])


@test
def a_sealed_row_is_as_its_page_says(a):
    wrong = []; rows = with_saved_calls(a, FROZEN_KEY=key(OLD, NEW))
    for i, (_, r) in enumerate(rows):
        if r[:8] != b"FRZN\6\0\0\0" or judged(r, OLD) != "good": wrong.append(f"row {i}: {r[:8]}, {judged(r, OLD)}")
        # One bit of every byte, and every length: as it is, and with the seal put right.
        open(f"{a.folder}/row{i}", "wb").write(r)
        p = subprocess.run([ROOT + "/build/bin/rowtest", f"{ROOT}/build/images/{a.image}.elf", f"{a.folder}/row{i}"], env=dict(os.environ, FROZEN_KEY=key(OLD)), capture_output=True, text=True, timeout=600)  # half a minute alone; a machine full of other tests needs several
        if p.returncode: wrong.append(f"row {i}: exit {p.returncode}: {(p.stdout + p.stderr)[-400:]}")
    if any(s in open(a.folder + "/db", "rb").read() + a.err.encode() for s in (OLD, OLD.hex().encode())): wrong.append("the key is in the database or was printed")
    code = a.run(FROZEN_KEY=key(OLD))
    if code or a.rows("SELECT 1 FROM _frozen") or (p := problems(a.folder)): wrong.append(f"continued: exit {code}, {a.err[-200:]}")
    return wrong


@test
@frames
def a_frame_has_a_seal_too(a):
    env = dict(FROZEN_KEY=key(OLD)); id_, due, good = with_a_frame(a, **env); saved = open(a.folder + "/db", "rb").read(); wrong = []
    if good[:8] != b"FRZN\6\0\1\0" or judged(good, OLD) != "good": wrong.append(f"{good[:8]}, {judged(good, OLD)}")
    total = good[:HEAD + 40] + struct.pack("<Q", 17) + good[HEAD + 48:]
    for name, row, why, lines in (("unchanged", good, None, SPLIT), ("another total", total, "seal", SPLIT[:2]), ("cut", good[:-50], "length", SPLIT[:2]), ("by somebody with the key", resealed(total), None, SPLIT[:2] + ["S5 = 30"])):
        a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ?", row); code = a.run(image="split", FROZEN_FRAMES=1, **env)
        if code or told(a) != lines or a.recorded() != ["wall.damaged"] * bool(why) or why and f"call: {why} " not in a.err: wrong.append(f"{name}: exit {code}, {told(a)}, {a.recorded()}")
    a.clean(); open(a.folder + "/db", "wb").write(saved); other = resealed(good, NEW); a.rows("UPDATE _frozen SET computer = ?", other); code = a.run(image="split", FROZEN_FRAMES=1, **env)
    if code or told(a) != SPLIT[:2] or a.recorded() or a.rows("SELECT computer FROM _frozen") != [(other,)] or "call: other_key " not in a.err: wrong.append(f"under another key: exit {code}, {told(a)}, {a.recorded()}, {a.err[-200:]}")
    return wrong


@test
def a_changed_row_with_a_seal(a):
    env = dict(FROZEN_KEY=key(OLD)); rows = with_saved_calls(a, **env); victim, good = rows[0]; saved = open(a.folder + "/db", "rb").read(); wrong = []
    plain = sealed(good[:4] + b"\5" + good[5:-40] + bytes(8)); other = rows[1][1]
    def check(name, row, why, stays, rest=[], **more):
        a.clean(); open(a.folder + "/db", "wb").write(saved); a.rows("UPDATE _frozen SET computer = ? WHERE id = ?", row, victim)
        code = a.run(**{**env, **more}); left = a.rows("SELECT id, computer FROM _frozen"); count = a.err.count(f"refused a saved call: {why} ")
        if code or count != bool(why) or a.recorded() != ["wall.damaged"] * (bool(why) and not stays) or sorted(left) != sorted([(victim, row)] * stays + rest): wrong.append(f"{name}: exit {code}, {count} times {why}, recorded {a.recorded()}, {len(left)} left, {a.err[-200:]}")
    check("unchanged", good, None, False)
    flip = lambda k: good[:k] + bytes([good[k] ^ 1]) + good[k + 1:]; n = len(good)
    for k in [*range(24, 104, 4), *range(104, n - 40, 97), *range(n - 32, n, 3)]: check(f"byte {k}", flip(k), "seal", False)
    check("the number of the key", flip(n - 40), "other_key", True)
    check("the namespace", flip(8), "other_namespace", True)
    check("sealed for another namespace", resealed(good, space=seal.space("two")), "seal", False)
    check("sealed for another use", good[:-40] + seal.make(OLD, "call", good[8:24], good[:-40]), "seal", False)
    check("another row of this actor", other, "number", False)
    check("of another actor", resealed(good[:24] + bytes(16) + good[40:]), "other_actor", True)
    check("cut", good[:140], "too_short", False)
    # Cut or made longer, its last 40 bytes are no seal and name no key that is here. It is damaged all the same, whatever keys the server has.
    cuts = [HEAD + 48, HEAD + 49, n // 3, n // 2, n - 41, n - 40, n - 8, n - 1]; none, others = dict(FROZEN_KEY=None), dict(FROZEN_KEY=key(NEW))
    for k in cuts: check(f"cut to {k} of {n}", good[:k], "length", False)
    for more in (none, others): check(f"cut in half, {more}", good[:n // 2], "length", False, rows[1:], **more) # the whole rows beside it stay
    check("8 bytes more", good + bytes(8), "length", False)
    check("without a seal and cut", plain[:n // 2], "length", False)
    # What a later build may write, or what may be another actor's, is not judged by its length.
    check("another stage and cut", (good[:64] + b"\3" + good[65:])[:n // 2], "other_key", True)
    check("another namespace and cut", flip(8)[:n // 2], "other_namespace", True)
    check("another actor and cut", flip(24)[:n // 2], "other_key", True)
    check("without a seal, another namespace and cut", (plain[:8] + bytes(16) + plain[24:])[:n // 2], "no_seal", True)
    check("without a seal, another actor and cut", (plain[:24] + bytes(16) + plain[40:])[:n // 2], "no_seal", True)
    # The count of changes so large that its bytes are more than a number holds.
    check("a count that wraps round", (good[:96] + struct.pack("<Q", 1 << 62) + good[104:])[:n // 2], "length", False)
    # Whoever has no key can still write a row of the old format, and its sum.
    check("without a seal", plain, "no_seal", True)
    check("without a seal, still accepted", plain, None, False, FROZEN_UNSEALED=1)
    check("without a seal and damaged, still accepted", plain[:70] + b"\7" + plain[71:], "sum", False, FROZEN_UNSEALED=1)
    # A fork of the namespace with the same secret: nothing ends there.
    a.clean(); open(a.folder + "/db", "wb").write(saved); before = a.rows("SELECT * FROM _frozen"); a.run(NAMESPACE="two", **env)
    if a.rows("SELECT * FROM _frozen") != before or a.recorded() or a.err.count("call: other_namespace ") != len(before): wrong.append(f"a fork: {a.err[-300:]}")
    return wrong


@test
def the_key_can_be_replaced(a):
    # A call that waits, over all steps. Each server saves it again, or only looks at it.
    wrong = []; job = "SELECT name, every_ms, action FROM _job"
    def begin(keys):
        a.clean(); code = a.run("tale:200", image="probe", KILL=first_save("probe"), FROZEN_KEY=keys); assert code == 137
        row, = a.rows("SELECT computer FROM _frozen"); return row[0]
    def leaves_alone(name, why, **env):
        before = a.rows("SELECT * FROM _frozen"); code = a.run("sleep:idle", image="probe", FROZEN_SLEEP_REMOVES_JOB=1, **env) # asleep, the job goes unless a call needs it
        if code or a.rows("SELECT * FROM _frozen") != before or a.recorded() or a.err.count(f"call: {why} ") != 1 or not a.rows(job): wrong.append(f"{name}: exit {code}, recorded {a.recorded()}, jobs {a.rows(job)}, {a.err[-200:]}")
    def finishes(name, **env):
        code = a.run(image="probe", **env)
        if code or told(a) != TALES["probe"][0] or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{name}: exit {code}, {told(a)}, {a.err[-200:]}")
    # In the right order: OLD; OLD,NEW; NEW,OLD; NEW.
    if judged(begin(key(OLD, NEW)), OLD) != "good": wrong.append("OLD,NEW does not seal with OLD")
    finishes("sealed by OLD,NEW, read by OLD", FROZEN_KEY=key(OLD))
    if judged(begin(key(NEW, OLD)), NEW) != "good": wrong.append("NEW,OLD does not seal with NEW")
    finishes("sealed by NEW,OLD, read by OLD,NEW", FROZEN_KEY=key(OLD, NEW))
    begin(key(OLD)); finishes("sealed by OLD, read by NEW,OLD", FROZEN_KEY=key(NEW, OLD))
    # One call over all of them: every second server dies at the call's next save.
    begin(key(OLD)); seals = []
    for keys in (key(OLD, NEW), key(NEW, OLD)):
        before = a.rows("SELECT computer FROM _frozen"); held = open(a.folder + "/db", "rb").read()
        for kill in range(1, 200):
            for f in os.listdir(a.folder):
                if f.startswith("db"): os.remove(f"{a.folder}/{f}")
            open(a.folder + "/db", "wb").write(held); code = a.run(image="probe", KILL=kill, FROZEN_KEY=keys); now_ = a.rows("SELECT computer FROM _frozen")
            if code != 137 or now_ and now_ != before: break
        if code != 137: wrong.append(f"never saved again: {code}"); break
        seals.append((judged(now_[0][0], OLD), judged(now_[0][0], NEW)))
    if seals != [("good", "other_key"), ("other_key", "good")]: wrong.append(f"seals of the two steps: {seals}")
    finishes("after both steps", FROZEN_KEY=key(NEW))
    # In the wrong order: a server without the new key meets a row that has it. It waits, and is not lost.
    begin(key(NEW, OLD)); leaves_alone("only the old key", "other_key", FROZEN_KEY=key(OLD)); leaves_alone("no key", "other_key"); finishes("the right key", FROZEN_KEY=key(NEW))
    # Switching it on: the old rows wait until they are allowed.
    begin(None); leaves_alone("a row without a seal", "no_seal", FROZEN_KEY=key(OLD)); finishes("allowed", FROZEN_KEY=key(OLD), FROZEN_UNSEALED=1)
    if "protects nothing yet" not in a.err: wrong.append("nothing is said about FROZEN_UNSEALED")
    return wrong


@test
def an_error_text_that_is_no_text(a):
    # Rivet refuses a text that is not UTF-8. The program's failure is recorded and told all the same, once, with U+FFFD for each byte that is no letter.
    def mended(b):
        out = ""
        while b:
            for k in range(1, 5):
                try: c = b[:k].decode()
                except UnicodeDecodeError: continue
                break
            else: c, k = "\ufffd", 1
            out += c; b = b[k:]
        return out
    edges = [b"\xc3\xa9", b"\xc2\x80", b"\xc1\xbf", b"\xdf\xbf", b"\xe0\xa0\x80", b"\xe0\x9f\xbf", b"\xed\x9f\xbf", b"\xed\xa0\x80", b"\xed\xbf\xbf", b"\xee\x80\x80", b"\xef\xbf\xbf", b"\xf0\x90\x80\x80", b"\xf0\x8f\xbf\xbf", b"\xf4\x8f\xbf\xbf", b"\xf4\x90\x80\x80", b"\xf7\xbf\xbf\xbf", b"\xf8\x88\x80\x80\x80", b"\xff", b"\x80", b"\xe2\x82", b"\xf0\x9f\x98"]
    pick = random.Random(1); some = [0x41, 0x7f, 0x80, 0x8f, 0x90, 0x9f, 0xa0, 0xbf, 0xc2, 0xdf, 0xe0, 0xe1, 0xed, 0xef, 0xf0, 0xf1, 0xf4, 0xff]
    texts = [(e + b"......")[:6] for e in edges] + [bytes(pick.choice(some) for _ in range(6)) for _ in range(200)]; wrong = []
    for i in range(0, len(texts), 20):
        part = texts[i:i + 20]; a.clean(); code = a.run(",".join(f"bytes:{int.from_bytes(t, 'little')}" for t in part), image="probe")
        got = sorted(m for m, in a.rows("SELECT message FROM _frozen_failed")); want = sorted(mended(b"<" + t + b">") for t in part)
        if code or got != want or len(a.heard) != len(part) or any(not h.startswith("error") or not h.endswith(" shop.sold_out") for h in a.heard): wrong.append(f"exit {code}, {[(g, w) for g, w in zip(got, want) if g != w][:3]}, {a.heard[:2]}, {a.err[-200:]}")
    for call, env in (("cut:1", dict(FROZEN_JOIN_END=0)), ("cut0:1", {}), ("cut0:1", dict(DURABLE=None))):
        a.clean(); code = a.run(call, image="probe", **env)
        if code or a.heard != ["error 1 shop.sold_out"] or "stopped" in a.log: wrong.append(f"{call} {env}: exit {code}, {a.heard}, {a.err[-200:]}")
    a.clean(); a.run("cutcode:1", image="probe")
    if a.recorded() != ["shop.sold\ufffd"]: wrong.append(f"a code that is cut: {a.recorded()}")
    for n in range(4):  # the record holds 199 bytes of the code, and no half letter
        a.clean(); code = a.run(f"longcode:{n}", image="probe"); whole = "shop." + "x" * n + "\u20ac" * 80
        if code or a.recorded() != [whole.encode()[:199].decode(errors="ignore")] or len(a.heard) != 1: wrong.append(f"a long code {n}: exit {code}, {a.recorded()}, {a.err[-200:]}")
    return wrong


@test
def a_request_that_rivet_never_accepts_ends_one_call(a):
    # INVALID_ARG for a request of our own: no doubt and no failing storage. That call ends, the actor and its other calls go on.
    wrong = []; hit = collections.Counter()
    for kind in ("begin", "save", "wait", "commit", "delete"):
        inside = kind in ("save", "commit", "delete")  # there it is asked again, so once is not the end of the call
        for env in ({}, dict(FROZEN_JOIN_END=0)):
            for times in (1, 7) if inside else (1,):
                for n in range(1, 40):
                    a.clean(); code = a.run("wait:300,pass:9000,rounds:5" if times > 1 else "wait:300,rounds:5", image="probe", FAIL=f"{kind}:{n}:invalid:{times}", may_miss=True, **env); where = f"{kind} {n} {times} {env}"
                    if not any(l.startswith("fault") for l in a.log): break
                    lost = [h for h in a.heard if h.endswith("wall.unknown")]; none = [h for h in a.heard if h.endswith("wall.not_saved")]; left = len(a.rows("SELECT 1 FROM _frozen")); hit[kind] += 1; hit["seven"] += times > 1 and len(lost)
                    fine = sum(h.startswith("ok") for h in a.heard)
                    if code or any("stopped" in l for l in a.log) or fine + len(lost) + len(none) != 2 or len(lost) > 1: wrong.append(f"{where}: exit {code}, heard {a.heard}, {a.err[-300:]}")
                    # Nothing of a call was saved yet: it hears that, but only after a second try.
                    elif none and not (times > 1 and kind != "delete" and inside and n <= 2): wrong.append(f"{where}: heard {a.heard}")
                    elif times == 1 and bool(lost) == inside: wrong.append(f"{where}: heard {a.heard}")
                    elif left > len(lost) or left and not a.rows("SELECT 1 FROM _job"): wrong.append(f"{where}: {left} saved calls, jobs {a.rows('SELECT 1 FROM _job')}")
    a.clean(); code = a.run("wait:300,pass:20000,pass:20000", image="probe", FAIL="begin:2:invalid")  # the job fires afterwards, and stays for the saved call
    if code or "error 300 wall.unknown" not in a.heard or len(a.rows("SELECT 1 FROM _frozen")) != 1 or not a.rows("SELECT 1 FROM _job"): wrong.append(f"when the job fires: exit {code}, {a.heard}, jobs {a.rows('SELECT 1 FROM _job')}, rows {len(a.rows('SELECT 1 FROM _frozen'))}")
    want = told(a); code = a.run("", image="probe")
    if code or told(a)[:len(want)] != want or told(a)[-1:] != ["after"] or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"the next start: exit {code}, wrote {told(a)}")
    a.clean(); code = a.run("cut:1,rounds:5", image="probe", FROZEN_JOIN_END=0, FAIL="end:2:invalid")  # the first belongs to the start. A failure that cannot be recorded with its text
    if code or a.recorded() != ["wall.bad_error"] or "error 1 wall.bad_error" not in a.heard or "ok 5" not in a.heard or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"its own text: exit {code}, {a.recorded()}, {a.heard}")
    if len(hit) < 6 or hit["seven"] < 4 or min(hit[k] for k in ("begin", "save", "commit")) < 8: wrong.append(f"hit only {hit}")
    return wrong


@test
def an_answer_that_rivet_refuses_is_another_one(a):
    code = a.run("fail:1", image="probe", NOREPLY=1)  # else the caller would wait until its own time is over
    return [] if not code and a.heard == ["error 1 wall.bad_error"] else [f"exit {code}, {a.heard}"]


@test
def a_page_that_cannot_be_read_is_not_the_programs_mistake(a):
    # A page is lost, in either of the two ways that Rivet tells: the storage's failure, so it is asked again and the program hears nothing of it. Only the end of the reason tells.
    wrong = []; a.run("wait:100", image="probe"); want = told(a)
    for how in ("old", "getpages"):
        for env in ({}, dict(NUMBERED=1)):
            hit = 0
            for n in range(1, 60):
                a.clean(); code = a.run("wait:100", image="probe", FAIL=f"statement:{n}:{how}", may_miss=True, **env); where = f"{how} {env} statement {n}"
                if not any(l.startswith("fault") for l in a.log): break
                hit += any(l.startswith("fault") and "INTO log" in l for l in a.log)
                first = env and a.heard == ["error 100 call.unknown"] and not told(a)  # its first statement: nothing is there, and it hears nothing false
                if code or not first and told(a) != want or not env and not first and a.heard != ["ok 100"]: wrong.append(f"{where}: exit {code}, heard {a.heard}, wrote {told(a)}")
            if hit < 2: wrong.append(f"{how} {env}: only {hit} statements of the program were hit")
    a.clean(); a.run("badsql:1", image="probe", PLAIN=1); want = told(a)
    for key in ('x: disk I/O error"}', 'sqlite storage get_pages timed out before storage answered"}'):  # callers choose the key, and it stands in the reason
        a.clean(); code = a.run("badsql:1", image="probe", PLAIN=1, ACTOR_KEY=key)
        if code or told(a) != want or "told core.internal_error" not in want: wrong.append(f"a key with these words: exit {code}, wrote {told(a)}, not {want}")
    return wrong


@test
def a_server_that_the_engine_refuses_says_so(a):
    code = a.run(REJECTED="no such namespace at http://name:secret@host/x and https://host/a@b"); wrong = []
    if code != 1: wrong.append(f"exit {code}")
    if "serving" in a.err: wrong.append("it says that it serves")
    if "core.internal_error" not in a.err or "no such namespace at http://...@host/x and https://host/a@b" not in a.err or "secret" in a.err: wrong.append(a.err[-400:])
    return wrong


@test
def a_key_that_cannot_be_used(a):
    wrong = []; good = key(OLD)
    for bad in (good[:-1], good + "0", good.upper(), good + ",", key(OLD, OLD), "0" * 64, key(*(bytes([i]) * 32 for i in range(1, 6)))):
        code = a.run(FROZEN_KEY=bad)
        if code != 1 or "FROZEN_KEY cannot be used" not in a.err or bad[:16].lower() in a.err.lower(): wrong.append(f"a text of {len(bad)}: exit {code}, {a.err[:200]}")
    a.run()
    if "no FROZEN_KEY" not in a.err: wrong.append("without a key nothing is said")
    a.run(FROZEN_KEY=good)
    if "FROZEN" in a.err or good in a.err: wrong.append(f"with a key: {a.err[:200]}")
    return wrong


def one(name):
    t = time.time(); needs = getattr(TESTS[name], "needs", None)
    if needs and not os.path.exists(f"{ROOT}/build/images/{needs}.elf"): print(f"--  {name}: skipped: no program {needs}.elf", flush=True); return None
    with tempfile.TemporaryDirectory() as f:
        try: wrong = TESTS[name](Actor(f))
        except Exception as e: wrong = [f"{type(e).__name__}: {e}"]
    print(f"{'BAD' if wrong else 'ok '} {name} ({time.time() - t:.1f} s)" + "".join(f"\n      {w}" for w in wrong[:6]), flush=True)
    return not wrong


def main():
    names = [n for n in TESTS if not sys.argv[1:] or any(w in n for w in sys.argv[1:])]
    if not names: sys.exit("no such test")
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", 6))) as pool: done = list(pool.map(one, names))
    skipped = done.count(None); ran = [d for d in done if d is not None]
    print(f"{sum(ran)} of {len(ran)} passed" + f", {skipped} skipped" * bool(skipped)); sys.exit(not all(ran))


if __name__ == "__main__": main()
