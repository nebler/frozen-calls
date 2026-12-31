#!/usr/bin/env python3
"""What an operator can do about saved calls (FROZEN_ADMIN, runner/admin.c, tools/saved.py). Usage and rules as in faults.py.

An older server is needed for the tests with "older" in their name. OLDER=file names it; the default is build/bin/everypoint-older:
tests/everypoint/older.sh makes it from the commit 0a4137a."""
import contextlib, http.server, io, itertools, struct, threading, urllib.parse
import faults
from faults import *

faults.TESTS.clear()
sys.path.insert(0, ROOT + "/tools")
import saved

OLDER = os.path.basename(os.environ.get("OLDER", "everypoint-older"))
ON = dict(FROZEN_ADMIN=1, FROZEN_KEY=key(OLD)); T0 = 1800000000 * 10**9
def older(f): f.needs_program = OLDER; return f
def me(space="one", secrets=(OLD,)): return dict(FROZEN_KEY=key(*secrets), RIVET_NAMESPACE=space)
def table(a): return a.rows("SELECT * FROM _frozen ORDER BY id")
def hexed(args): return "0x" + args.hex()


class Direct(saved.Actor):
    """tools/saved.py, with the stand-in in the place of Rivet: each question is a life of the server."""
    def __init__(self, a, before="", env=None, id="a1", name=None, parts=(), **run): super().__init__(env or me(), name, parts, id if not name else None); self.a, self.before, self.how = a, before, run

    def post(self, action, args):
        self.code = self.a.run(self.before + "," * bool(self.before) + f"{action}:{hexed(args)}", **self.how)
        mine = [l.split() for l in self.a.heard if l.split()[1].startswith("arg")] # its place in CALLS, where jobs that fired count too
        if len(mine) != 1 or mine[0][0] != "ok": raise saved.Wrong(f"heard {[' '.join(l) for l in mine]}")
        return b"\xa1" + saved.write("output") + open(f"{self.a.folder}/log.{mine[0][1][3:]}", "rb").read()


def listed(a, table=0, **how): return list(Direct(a, **{**ON, **how}).rows(table))
def of_probe(a, calls="wait:600000,wait:700000", rows=2, **env):
    """Calls of the test actor's build A that wait, and nobody is there. Build B cannot continue them."""
    return stopped_with(a, calls, rows, "SELECT id, due, computer FROM _frozen WHERE due > %d ORDER BY id" % (T0 + 500 * 10**9), **{**ON, **env})


def stopped_with(a, calls, rows, sql, **env):
    """The server stops at the first moment at which `sql` finds so many rows. Until the first of the waits is over they only become more."""
    def at(kill):
        a.clean(); code = a.run(calls, image="probe", KILL=kill, **{"program": "everypoint", **env}); assert code in (0, 137), f"exit {code}: {a.err[-300:]}"
        if a.heard or told(a)[-1:] == ["after"]: return None # too late: the first wait is over
        return a.rows(sql) if code == 137 and a.rows("SELECT 1 FROM sqlite_master WHERE name = '_calls'") else [] if code else None
    low, high = 0, 40 # `high` has them all, or is past the end
    while (got := at(high)) is not None and len(got) < rows: low, high = high, high * 2
    while high - low > 1:
        half = (low + high) // 2; got = at(half)
        if got is None or len(got) >= rows: high = half
        else: low = half
    got = at(high); assert got and len(got) == rows, f"never {rows} rows"
    return got


@test
def the_list_says_what_is_there(a):
    wrong = []; rows = of_probe(a)
    got = listed(a, image="probe-b"); build = "%016x" % struct.unpack_from("<Q", rows[0][2], 40)
    for (i, due, c), r in zip(rows, got):
        want = dict(id=i, due=due, size=len(c), build=build, here="other_build", state=hashlib.sha256(struct.pack("<Q", due) + c).hexdigest()[:32])
        if any(r.get(k) != v for k, v in want.items()): wrong.append(f"{r}, not {want}")
        if not T0 <= r["started"] <= r["saved"] <= due - 600 * 10**9 + 10**9: wrong.append(f"times {r}")
    if len(got) != 2: wrong.append(f"{len(got)} rows")
    if a.rows("SELECT id, due, computer FROM _frozen ORDER BY id") != rows: wrong.append("the list changed a row")
    # While the calls rest in this server, and with their program there.
    a.clean(); got = listed(a, before="wait:600000,wait:700000,quiet:", image="probe")
    if [r["here"] for r in got] != ["yes"] * 2: wrong.append(f"here: {got}")
    if a.heard[-2:] != ["ok 600000", "ok 700000"]: wrong.append(f"the calls: {a.heard}")
    return wrong


@test
def the_list_says_why_a_call_cannot_go_on(a):
    wrong = []; rows = of_probe(a, rows=1, calls="wait:600000"); i, due, good = rows[0]; db = open(a.folder + "/db", "rb").read()
    forms = {"other_build": good, "other_key": resealed(good, NEW), "no_seal": sealed(good[:4] + b"\5" + good[5:-40] + bytes(8)), "format": resealed(good[:4] + b"\7" + good[5:]),
             "other_actor": resealed(good[:24] + hashlib.sha256(b"a2").digest()[:16] + good[40:]), "other_namespace": resealed(good[:8] + seal.space("two") + good[24:])}
    for why, form in forms.items():
        a.clean(); open(a.folder + "/db", "wb").write(db); a.rows("UPDATE _frozen SET computer = ?", form); got = listed(a, image="probe-b")
        if [r["here"] for r in got] != [why]: wrong.append(f"{why}: {got}")
        if table(a)[0][2] != form: wrong.append(f"{why}: the row was changed")
    return wrong


@test
def only_the_key_opens_the_list(a):
    wrong = []; of_probe(a); before = table(a)
    def refused(name, want, d, **ask):
        try: d.ask("_saved", [0, 0, 50]) if not ask else d.post(ask["action"], ask["args"])
        except saved.Wrong as e:
            if want not in str(e): wrong.append(f"{name}: {e}")
        else: wrong.append(f"{name}: it got a list")
        if table(a) != before: wrong.append(f"{name}: a row changed")
    on = dict(image="probe-b", **ON); no = "wall.not_allowed"
    refused("another key", no, Direct(a, env=me(secrets=(NEW,)), **on)); refused("another namespace", no, Direct(a, env=me("two"), **on)); refused("another actor", no, Direct(a, id="a2", **on))
    d = Direct(a, **on); refused("no seal", no, d, action="_saved", args=saved.write([0, 0, 50]))
    args, _ = saved.letter(d.secrets, "one", d.to, "_attach", saved.write([0, 0, 50])); refused("for another action", no, d, action="_saved", args=args)
    for body in ([2, 0, 50], [0, 0], [0, 0, 0], [0, 0, 50, 1], [0, "x", 50], {}, b"", [0, 2**63, 5]):
        args, _ = saved.letter(d.secrets, "one", d.to, "_saved", saved.write(body)); refused(f"a body of {body}", "wall.bad_request", d, action="_saved", args=args)
    refused("cut", no, d, action="_saved", args=args[:-1])
    # By its name and key, as whoever does not know the ID.
    if len(list(Direct(a, name="probe", parts=["a1"], **on).rows(0))) != 2: wrong.append("nothing by its name and key")
    # Off, the action is the program's, as before; and without a key it stays off and the log says why.
    # A sealed message never reaches a program, so that one is refused.
    off = Direct(a, image="probe-b", FROZEN_KEY=key(OLD)); refused("off, with a seal", no, off); said = off.post("_saved", saved.write([0, 0, 50]))
    if a.heard != ["ok arg0"] or b"rows" in said: wrong.append(f"off: {a.heard} {said}") # the test actor answers whatever it is asked
    refused("without a key", "error arg0", Direct(a, image="probe-b", FROZEN_ADMIN=1))
    if "the list of saved calls stays off: FROZEN_KEY is not set" not in a.err: wrong.append(f"without a key the log says {a.err[:200]}")
    return wrong


@test
def many_saved_calls_come_in_pages(a):
    n = 120; ids = [i for i, _, _ in of_probe(a, calls=",".join(["wait:600000"] * n), rows=n)]; wrong = []
    class Counted(Direct):
        pages = 0
        def post(self, *x): self.pages += 1; return super().post(*x)
    d = Counted(a, image="probe-b", **ON); got = [r["id"] for r in d.rows(0)]
    if got != ids or d.pages != 3: wrong.append(f"{len(got)} of {n} in {d.pages} pages")
    return wrong


@test
@older
def an_older_server_and_the_age(a):
    # Rows of an older server have no age, and "unknown" is never a time. What it writes over a row of ours has our start and no time of its save.
    wrong = []; key_ = dict(FROZEN_KEY=key(OLD))
    of_probe(a, calls="wait:600000", rows=1, program=OLDER, **dict(key_, FROZEN_ADMIN=None))
    got = listed(a, image="probe-b")
    if [(r["started"], r["saved"]) for r in got] != [(None, None)] or "unknown" not in saved.show(0, got[0]) or "1970" in saved.show(0, got[0]): wrong.append(f"an old row: {got}")
    # Three waits: our server saves the first, the older one the second, ours goes on and ends it.
    a.clean(); of_probe(a, calls="rounds:600000", rows=1); (first,) = listed(a, image="probe-b"); assert first["saved"]
    for kill in itertools.count(20):
        db = open(a.folder + "/db", "rb").read(); code = a.run(image="probe", program=OLDER, KILL=kill, **key_)
        if code == 137 and a.rows("SELECT due FROM _frozen") > [(first["due"] + 500 * 10**9,)]: break
        assert code == 137, "the older server did not save it again"
        open(a.folder + "/db", "wb").write(db)
    (then,) = listed(a, image="probe-b")
    if then["started"] != first["started"] or then["saved"] is not None or then["due"] == first["due"]: wrong.append(f"written over by an older server: {then}")
    code = a.run(image="probe", **ON)
    if code or told(a) != ["round 1", "round 2", "round 3"] or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"the end: exit {code}, {told(a)}")
    return wrong


@test
def a_call_keeps_its_start_on_the_next_server(a):
    of_probe(a, calls="rounds:600000", rows=1); (first,) = listed(a, image="probe-b"); wrong = []; db = open(a.folder + "/db", "rb").read()
    for kill in itertools.count(20): # the next server lives 1000 s later, and stops when it has saved the call again
        a.clean(); open(a.folder + "/db", "wb").write(db); assert a.run(image="probe", KILL=kill, WALL_S=1000, **ON) == 137, "it was not saved again"
        if a.rows("SELECT due FROM _frozen")[0][0] > first["due"] + 500 * 10**9: break
    (then,) = listed(a, image="probe-b")
    if then["started"] != first["started"] or not then["saved"] or then["saved"] < first["saved"] + 1000 * 10**9: wrong.append(f"{first}, then {then}")
    return wrong


@test
@older
def an_older_server_continues_such_rows_wherever_it_stops(a):
    # The three takeovers of run.py, with servers that know the column and one that does not, in every order.
    wrong = []; calls = "order:a,tour:b,order:c"; took = 0
    for one, two, three in ((None, OLDER, None), (OLDER, None, OLDER), (None, OLDER, OLDER)):
        def life(which, calls="", **env): return a.run(calls, program=which or "everypoint", **dict(FROZEN_KEY=key(OLD), **env), **(dict(FROZEN_ADMIN=1) if not which else {}))
        for kill in range(3, 200, 7):
            a.clean(); code = life(one, calls, KILL=kill)
            if code != 137: break
            life(two, KILL=9 + kill % 23); code = life(three); took += 1
            if code or (p := problems(a.folder)) or a.rows("SELECT 1 FROM _frozen") or a.recorded(): wrong.append(f"{one or 'new'}, {two or 'new'}, {three or 'new'}, stopped at {kill}: exit {code}, {p if not code else a.err[-200:]}")
    return wrong + [f"only {took} stories"] * (took < 40)


@test
@older
def with_the_setting_off_an_older_server_sends_the_same(a):
    # Every request to the database: its text, and the kind and length of every value. And with it on: not one more after the start.
    wrong = []; sets = dict(FROZEN_JOIN_WAIT=1), dict(FROZEN_JOIN_END=0), dict(FROZEN_KEY=key(OLD)), dict(NUMBERED=1, FROZEN_KEY=key(OLD)), dict(FROZEN_PLANS=1, FROZEN_EFFECTS=1)
    for env in sets:
        for image, calls in (("waiter", "order:a,tour:b,order:c"), ("probe", "rounds:200,wait:300,trap:1,says:1,fail:1,badsql:1,pass:40000,wait:301,sleep:idle")):
            sent = {}
            for name, program, more in (("older", OLDER, {}), ("off", "everypoint", {}), ("on", "everypoint", ON)):
                a.clean(); code = a.run(calls, image=image, program=program, SEED=5, SQL=a.folder + "/sql", **{**env, **more}); sent[name] = open(a.folder + "/sql").read().splitlines()
                if code: wrong.append(f"{image} {env} {name}: exit {code}")
            if sent["older"] != sent["off"] or len(sent["off"]) < 30: wrong.append(f"{image} {env}: {next(((x, y) for x, y in zip(sent['older'], sent['off']) if x != y), 'another number')}")
            start = [l for l in sent["on"] if "sqlite_master" in l or "ALTER TABLE" in l]
            if "FROZEN_KEY" in env and len(sent["on"]) != len(sent["off"]) + len(start) or not start: wrong.append(f"{image} {env}: {len(sent['on'])} requests with it on, {len(sent['off'])} off, {len(start)} of them at the start")
    return wrong


@test
def the_column_is_added_once_wherever_the_server_stops(a):
    wrong = []; of_probe(a, FROZEN_ADMIN=0); db = open(a.folder + "/db", "rb").read(); rows = a.rows("SELECT id, due, computer FROM _frozen"); seen = set()
    for kill in range(1, 40):
        a.clean(); open(a.folder + "/db", "wb").write(db); a.run(image="probe-b", KILL=kill, **ON); columns = [c[1] for c in a.rows("PRAGMA table_info(_frozen)")]; seen.add(len(columns))
        for _ in range(2):
            if (code := a.run(image="probe-b", **ON)) or [c[1] for c in a.rows("PRAGMA table_info(_frozen)")] != ["id", "due", "computer", "noted"]: wrong.append(f"stopped at {kill}: exit {code}, {columns}")
        if a.rows("SELECT id, due, computer FROM _frozen") != rows: wrong.append(f"stopped at {kill}: the rows changed")
    if seen != {3, 4}: wrong.append(f"columns after a stop: {seen}")
    return wrong


@test
def the_list_of_numbered_calls_hides_their_numbers(a):
    wrong = []; env = dict(NUMBERED=1, **ON)
    stopped_with(a, "wait:600000,wait:700000", 2, "SELECT 1 FROM _calls WHERE state = 0 AND due > 0", **env)
    rows = a.rows("SELECT rowid, number, accepted, saved, due, build, length(place) FROM _calls ORDER BY rowid"); d = Direct(a, image="probe-b", **env); got = list(d.rows(1))
    for (i, number, accepted, saved_, due, build, size), r in zip(rows, got):
        want = dict(id=i, number=hashlib.sha256(number.encode()).hexdigest(), started=accepted, saved=saved_, due=due, build=build, size=size, planned=False, here="other_build")
        if any(r.get(k) != v for k, v in want.items()): wrong.append(f"{r}, not {want}")
    if len(got) != 2: wrong.append(f"{len(got)} rows")
    if any(n.encode() in open(a.folder + "/log.0", "rb").read() for _, n, *_ in rows): wrong.append("the reply holds a number")
    a.clean(); done = list(Direct(a, before="wait:1,pass:16000", image="probe", **env).rows(1))
    if done or not a.rows("SELECT 1 FROM _calls"): wrong.append(f"a call that has ended is listed: {done}")
    return wrong


# ---- ending one
JOB = "SELECT name FROM _job"
def end_of(a, r, word="", table=0, **how): return Direct(a, **{**ON, **how}).end(saved.handle(table, r), word)
def failures(a): return a.rows("SELECT id, code, message FROM _frozen_failed ORDER BY id")
OPERATOR = ("wall.ended_by_operator", "an operator ended this call; its earlier writes stay")


@test
def the_job_stops_when_the_last_stuck_call_is_ended(a):
    # This is what it is for: a call whose program is missing wakes its actor for ever.
    wrong = []; rows = of_probe(a); a.run("pass:100000", image="probe-b", **ON); beats = sum(l.startswith("beat") for l in a.log)
    if beats < 5 or a.rows(JOB) != [("_frozen",)]: wrong.append(f"before: {beats} beats, {a.rows(JOB)}")
    for n, r in enumerate(listed(a, image="probe-b"), 1):
        d = Direct(a, image="probe-b", **ON); word = d.end(saved.handle(0, r), "other_build"); a.run("pass:100000", image="probe-b", WALL_S=1000 * n, **ON); beats = sum(l.startswith("beat") for l in a.log)
        if word[0] != "ended" or len(table(a)) != 2 - n: wrong.append(f"call {n}: {word}, {len(table(a))} rows")
        if bool(a.rows(JOB)) != (n == 1) or (beats < 5 if n == 1 else beats > 1): wrong.append(f"after call {n}: {beats} beats, jobs {a.rows(JOB)}")
    if failures(a) != [(i, *OPERATOR) for i, _, _ in rows]: wrong.append(f"recorded: {failures(a)}")
    if told(a) != ["before", "before"]: wrong.append(f"written: {told(a)}")
    return wrong


@test
def the_job_stops_in_the_same_life(a):
    wrong = []
    for table_, env in ((0, {}), (1, dict(NUMBERED=1))):
        if table_: stuck_numbers(a, "wait:600000", 1)
        else: of_probe(a, calls="wait:600000", rows=1)
        (r,) = listed(a, table_, image="probe-b", **env); d = Direct(a, image="probe-b", **ON, **env); run = a.run
        a.run = lambda calls, **how: run(calls + ",pass:100000", **how)
        try: word = d.end(saved.handle(table_, r), "other_build")
        finally: a.run = run
        beats = sum(l.startswith("beat") for l in a.log)
        if word[0] != "ended" or beats > 1 or a.rows(JOB): wrong.append(f"table {table_}: {word}, {beats} beats, jobs {a.rows(JOB)}")
    return wrong


@test
def an_end_is_all_there_or_not_at_all(a):
    # The server stops at every moment of it. Then the row is there and nothing is recorded, or the other way round; asked again, it is ended once.
    wrong = []; rows = of_probe(a); (one, other) = listed(a, image="probe-b"); db = open(a.folder + "/db", "rb").read(); seen = collections.Counter(); kill = 0
    while True:
        kill += 1; a.clean(); open(a.folder + "/db", "wb").write(db)
        try: word = end_of(a, one, "other_build", image="probe-b", KILL=kill)[0]
        except saved.Wrong: word = None
        left = [r[0] for r in a.rows("SELECT id FROM _frozen")]; kept = [f[0] for f in failures(a)] if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen_failed'") else []; done = one["id"] not in left; seen[done, word] += 1
        if kept != [one["id"]] * done or other["id"] not in left or word == "ended" and not done: wrong.append(f"stopped at {kill}: told {word}, left {left}, recorded {kept}")
        over = a.rows(JOB) if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_job'") else []
        if not over: wrong.append(f"stopped at {kill}: no job for the other call")
        again = end_of(a, one, "other_build", image="probe-b")[0]
        if again != ("not_there" if done else "ended") or failures(a) != [(one["id"], *OPERATOR)]: wrong.append(f"stopped at {kill}: asked again: {again}, {failures(a)}")
        if word == "ended" and by_itself(a, db, one, kill): break
        if kill > 150: wrong.append("it never came to an end"); break
    if min(seen[False, None], seen[True, None], seen[True, "ended"]) < 1: wrong.append(f"moments: {seen}")
    return wrong


def by_itself(a, db, r, kill): # whether that life ended by itself before this moment
    a.clean(); open(a.folder + "/db", "wb").write(db); d = Direct(a, image="probe-b", KILL=kill, **ON); d.end(saved.handle(0, r), "other_build"); return d.code == 0


@test
def an_end_in_doubt_is_recorded_once(a):
    wrong = []; of_probe(a); (one, _) = listed(a, image="probe-b"); db = open(a.folder + "/db", "rb").read()
    for how, times, want in (("before", 1, "ended"), ("after", 1, "ended"), ("before", 6, "ended"), ("after", 3, "ended"), ("before", 50, "unknown"), ("invalid", 1, "ended"), ("queue", 3, "ended")):
        a.clean(); open(a.folder + "/db", "wb").write(db); word = end_of(a, one, "other_build", image="probe-b", FAIL=f"end:1:{how}:{times}")[0]; gone_ = one["id"] not in [r[0] for r in table(a)]
        if word != want or len(failures(a)) != gone_ or gone_ != (want == "ended"): wrong.append(f"{how}, {times} times: {word}, {failures(a)}, gone: {gone_}")
    return wrong


# In one life of the server: calls come and rest, the list is asked, and one of them is ended while its caller waits.
FIXED = b"r" * 16
def in_one_life(a, before, due_ms, table=0, change=(), **env):
    """What became of the call that is due then. This file runs once more in the middle, to read the list and to write the second question."""
    d = Direct(a); ask = saved.letter(d.secrets, d.space, d.to, "_saved", saved.write([table, 0, 50]), FIXED)[0]; n = len(before.split(","))
    code = a.run(f"{before},quiet:,_saved:{hexed(ask)},quiet:,_end_saved:!{sys.executable} {os.path.abspath(__file__)} --second {a.folder}/log.{n} {due_ms} {table} {'-'.join(change) or 'none'}", image="probe", **{**ON, **env})
    reply = open(f"{a.folder}/log.{n + 1}", "rb").read(); return code, saved.opened(d.secrets, d.space, d.to, FIXED, saved.read(reply)).get("end")


def second(path, due_ms, table, change):
    with tempfile.TemporaryDirectory() as f:
        d = Direct(Actor(f)); rows = saved.opened(d.secrets, d.space, d.to, FIXED, saved.read(open(path, "rb").read()))["rows"]; r = [r for r in rows if abs(r["due"] - T0 - int(due_ms) * 10**6) < 500000][0]
        if change != "none": k, v = change.split("-"); r[k] = v * len(r[k])
        sent = []; d.post = lambda action, args: sent.append(args) or b"\xa0"
        d.ask = lambda action, body: sent.append(saved.letter(d.secrets, d.space, d.to, action, saved.write(body), FIXED)[0]) or {}
        d.end(saved.handle(int(table), r)); print(hexed(sent[0]))


@test
def the_waiting_caller_hears_who_ended_it(a):
    # The call rests in this server, also when its memory is packed as the difference to an example.
    wrong = []; calls = ["wait:600000", "wait:700000", "wait:800000", "wait:700001"]
    for env in ({}, dict(FROZEN_EXAMPLES=2), dict(FROZEN_JOIN_WAIT=1)):
        for mine in (c[5:] for c in calls):
            a.clean(); code, word = in_one_life(a, ",".join(calls), mine, **env); want = sorted([f"error {mine} wall.ended_by_operator"] + ["ok " + c[5:] for c in calls if c[5:] != mine])
            if code or word != "ended" or sorted(l for l in a.heard if " arg" not in l and l != "ok x") != want or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"{env} {mine}: exit {code}, {word}, heard {a.heard}")
            if [f[1:] for f in failures(a)] != [OPERATOR] or told(a).count("after") != 3: wrong.append(f"{env} {mine}: {failures(a)}, {told(a)}")
        # All of them are due at the same time: the others are looked at, and wait on.
        a.clean(); code, word = in_one_life(a, ",".join(["wait:700000"] * 5), 700000, **env); heard = sorted(l for l in a.heard if " arg" not in l and l != "ok x")
        if code or word != "ended" or heard != ["error 700000 wall.ended_by_operator"] + ["ok 700000"] * 4: wrong.append(f"{env}, due together: exit {code}, {word}, {a.heard}")
    return wrong


@test
def a_call_that_has_moved_on_is_not_ended(a):
    # The row is read, and the call goes on before the answer comes: what the answer says is right, and too old.
    wrong = []; rounds = ["round 1", "round 2", "round 3"]
    a.clean(); code, word = in_one_life(a, "rounds:600000", 600000, FAIL="load:3:late", LATE_MS=650000)
    if code or word != "busy" or told(a) != rounds or a.recorded(): wrong.append(f"exit {code}, {word}, {told(a)}, {a.recorded()}")
    seen = collections.Counter()
    for n in range(8, 40): # one of these requests is the question for the row
        a.clean()
        try: code, word = in_one_life(a, "rounds:20000", 20000, 1, NUMBERED=1, FAIL=f"any:{n}:late", LATE_MS=25000, may_miss=True)
        except (saved.Wrong, OSError, AssertionError): seen["another one"] += 1; continue # its list came too late
        seen[word] += 1; ended = ends_of(a)
        if code or (word == "ended") != bool(ended) or (word == "ended" and told(a) != rounds[:1]) or word != "ended" and told(a) != rounds: wrong.append(f"{n}: exit {code}, {word}, {told(a)}, {ended}")
    if not seen["changed"] or not seen["ended"]: wrong.append(f"seen: {seen}")
    return wrong


@test
def only_the_call_that_was_shown_is_ended(a):
    wrong = []; (i, due, good), = of_probe(a, calls="rounds:600000", rows=1); (r,) = listed(a, image="probe-b"); db = open(a.folder + "/db", "rb").read()
    for name, change in (("another state", dict(state="0" * 32)), ("another call", dict(id=i - 1)), ("a later call", dict(id=i + 1))):
        word = end_of(a, dict(r, **change), "other_build", image="probe-b")[0]
        if word != ("changed" if "state" in change else "not_there") or [x[:3] for x in table(a)] != [(i, due, good)]: wrong.append(f"{name}: {word}")
    # It goes on in the meantime: in the same life, right before the question, and it ends as if nobody had asked.
    for pause in (600000, 600100, 1200050):
        a.clean(); open(a.folder + "/db", "wb").write(db); word = end_of(a, r, before=f"pass:{pause}", image="probe")[0]
        if word not in ("changed", "busy", "not_there") or a.recorded() or told(a) != ["round 1", "round 2", "round 3"]: wrong.append(f"after {pause} ms: {word}, {a.recorded()}, {told(a)}")
    return wrong


@test
def a_row_that_cannot_be_judged_needs_its_word(a):
    wrong = []; (i, due, good), = of_probe(a, rows=1, calls="wait:600000"); db = open(a.folder + "/db", "rb").read()
    forms = {"other_build": good, "other_key": resealed(good, NEW), "no_seal": sealed(good[:4] + b"\5" + good[5:-40] + bytes(8)), "format": resealed(good[:4] + b"\7" + good[5:]), "other_stage": resealed(good[:64] + b"\5" + good[65:])}
    for why, form in forms.items():
        image = "probe-b" if why == "other_build" else "probe"
        for word in ("", "yes", "ended", next(w for w in forms if w != why), why):
            a.clean(); open(a.folder + "/db", "wb").write(db); a.rows("UPDATE _frozen SET computer = ?", form); (r,) = listed(a, image=image); got = end_of(a, r, word, image=image)
            if got != (("ended", None) if word == why else ("needs_word", why)) or [x[2] for x in table(a)] != [form] * (word != why) or len(a.recorded()) != (word == why): wrong.append(f"{why} with {word!r}: {got}, {len(table(a))} rows, {a.recorded()}")
    # What belongs to somebody else is never ended here.
    for why, form in (("other_actor", resealed(good[:24] + hashlib.sha256(b"a2").digest()[:16] + good[40:])), ("other_namespace", resealed(good[:8] + seal.space("two") + good[24:]))):
        a.clean(); open(a.folder + "/db", "wb").write(db); a.rows("UPDATE _frozen SET computer = ?", form); (r,) = listed(a, image="probe"); got = end_of(a, r, why, image="probe")
        if got != ("not_ours", why) or [x[2] for x in table(a)] != [form] or a.recorded(): wrong.append(f"{why}: {got}")
    return wrong


@test
def an_ended_call_never_goes_on(a):
    # Its program arrives in the same moments: it is ended and nothing more is written, or it goes on and nobody has ended it.
    wrong = []; seen = collections.Counter(); store = a.folder + "/images"
    os.mkdir(store); env = dict(FROZEN_IMAGES=store); of_probe(a, calls="wait:600000", rows=1); db = open(a.folder + "/db", "rb").read(); os.mkdir(store); a.run(image="probe", KILL=1, **env); mine, = os.listdir(store); program = open(f"{store}/{mine}", "rb").read()
    a.clean(); open(a.folder + "/db", "wb").write(db); (r,) = listed(a, image="probe-b"); db = open(a.folder + "/db", "rb").read()
    for fail in ([None] + [f"{what}:{n}:{how}" for what in ("end", "load") for n in (1, 2, 3) for how in ("late", "before", "after")]):
        for order in ("ask,arrive:x,_frozen:x", "arrive:x,_frozen:x,ask", "_frozen:x,arrive:x,ask,_frozen:x", "arrive:x,ask,_frozen:x"):
            a.clean(); os.mkdir(store); open(a.folder + "/db", "wb").write(db); open(a.folder + "/aside", "wb").write(program)
            d = Direct(a, image="probe-b", ARRIVE=a.folder + "/aside", ARRIVE_AS=f"{store}/{mine}", FAIL=fail, may_miss=True, **env, **ON); run = a.run
            a.run = lambda calls, **how: run(order.replace("ask", calls), **how)
            try: word = d.end(saved.handle(0, r), "other_build")[0]
            except saved.Wrong as e: word = str(e)
            finally: a.run = run
            went = "after" in told(a); kept = a.recorded(); seen[word, went] += 1
            if d.code or went == bool(kept) and not a.rows("SELECT 1 FROM _frozen") or word == "ended" and (went or kept != [OPERATOR[0]]) or len(told(a)) != 1 + went: wrong.append(f"{order} {fail}: exit {d.code}, {word}, {told(a)}, {kept}")
    if len(seen) < 2 or not seen["ended", False]: wrong.append(f"seen: {seen}")
    return wrong


# ---- the same for calls with a number
def stuck_numbers(a, calls, n): return stopped_with(a, calls, n, "SELECT 1 FROM _calls WHERE state = 0 AND due > 0", NUMBERED=1, **ON)
COLUMNS = "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended"
def seal_of(row, secret=OLD): # docs/seal.md, "In the table of calls"
    text = b"".join(struct.pack("<q", v) if isinstance(v, int) else struct.pack("<Q", len(b := (v or b"") if not isinstance(v, str) else v.encode())) + b for v in row); return seal.make(secret, "call", row[2][:16], text)
BY = ("call", "ended_by_operator", "an operator ended this call; its earlier writes stay")
def ends_of(a): return a.rows("SELECT number, fault_group, fault_code, fault_message FROM _calls WHERE state = 2 ORDER BY number")


@test
def a_numbered_call_is_ended_too(a):
    wrong = []; env = dict(NUMBERED=1); stuck_numbers(a, "wait:20000,wait:30000", 2); rows = listed(a, 1, image="probe-b", **env); db = open(a.folder + "/db", "rb").read(); got = [end_of(a, r, w, 1, image="probe-b", **env)[0] for r in rows[:1] for w in ("", "other_key", "other_build")]
    if got != ["needs_word", "needs_word", "ended"] or ends_of(a) != [("20000", *BY)]: wrong.append(f"{got}, {ends_of(a)}")
    row, = a.rows(f"SELECT {COLUMNS}, seal FROM _calls WHERE state = 2")
    if seal_of(row[:-1]) != row[-1] or row[6] is not None: wrong.append("its row has no right seal, or still its place")
    if end_of(a, rows[0], "other_build", 1, image="probe-b", **env)[0] != "not_there": wrong.append("ended twice")
    a.run("wait:20000,wait:30000", image="probe", **env, **ON) # whoever asks again hears it, and the other call goes on
    if a.heard != ["error 20000 call.ended_by_operator", "ok 30000"] or told(a).count("after") != 1: wrong.append(f"asked again: {a.heard}, {told(a)}")
    # Its caller is waiting, and it rests here. Another state or another number: nothing happens.
    for change, want in (((), "ended"), (("state", "1"), "changed"), (("number", "2"), "changed")):
        a.clean(); code, word = in_one_life(a, "wait:20000,wait:30000", 20000, 1, change, **env); first = "error 20000 call.ended_by_operator" if want == "ended" else "ok 20000"
        if code or word != want or not {first, "ok 30000"} <= set(a.heard) or len(ends_of(a)) != (want == "ended"): wrong.append(f"{change}: exit {code}, {word}, {a.heard}, {ends_of(a)}")
    # The server stops at every moment of it.
    seen = collections.Counter()
    for kill in range(1, 100):
        a.clean(); open(a.folder + "/db", "wb").write(db)
        try: word = end_of(a, rows_of(db, a)[0], "other_build", 1, image="probe-b", KILL=kill, **env)[0]
        except saved.Wrong: word = None
        done = len(ends_of(a)); open_ = a.rows("SELECT count(*) FROM _calls WHERE state = 0")[0][0]; seen[done, word] += 1
        if done + open_ != 2 or word == "ended" and not done: wrong.append(f"stopped at {kill}: {word}, {done} ended, {open_} open")
        if len(listed(a, 1, image="probe-b", **env)) != open_: wrong.append(f"stopped at {kill}: the list")
    if min(seen[0, None], seen[1, None], seen[1, "ended"]) < 1: wrong.append(f"moments: {seen}")
    return wrong


def rows_of(db, a, memo={}): # the list of this database, asked once
    if db not in memo:
        memo[db] = listed(a, 1, image="probe-b", NUMBERED=1); a.clean(); open(a.folder + "/db", "wb").write(db)
    return memo[db]


@test
def a_numbered_row_of_another_kind(a):
    # Under another key, without a seal, of a kind that nobody knows here, somebody else's, damaged; and planned for later.
    wrong = []; env = dict(NUMBERED=1); stuck_numbers(a, "wait:600000", 1); db = open(a.folder + "/db", "rb").read(); row = a.rows(f"SELECT {COLUMNS} FROM _calls")[0]
    def put(change, secret=OLD, mark=None):
        new = [change.get(c, v) for c, v in zip(COLUMNS.split(", "), row)]; a.clean(); open(a.folder + "/db", "wb").write(db); a.rows(f"UPDATE _calls SET ({COLUMNS}, seal) = ({', '.join('?' * 17)})", *new, mark or seal_of(new, secret))
    theirs = hashlib.sha256(b"one").digest()[:16] + hashlib.sha256(b"a2").digest()[:16]; planned = dict(state=4, step=0, due=T0 + 10**13, number="due:" + "a" * 64)
    for name, how, why in (("another key", ({}, NEW), "other_key"), ("a plain sum", ({}, OLD, bytes(32)), "no_seal"), ("a state from the future", (dict(state=7),), "format"), ("a longer seal", ({}, OLD, bytes(48)), "format"),
                           ("planned", (planned,), None), ("planned, another key", (planned, NEW), "other_key"), ("another actor's", (dict(owner=theirs),), "other_actor")):
        put(*how); (r,) = listed(a, 1, image="probe", **env); first = end_of(a, r, "", 1, image="probe", **env); then = end_of(a, r, why or "", 1, image="probe", **env) if why else first
        if r["here"] != (why or "yes") or r["planned"] != ("planned" in name): wrong.append(f"{name}: listed as {r}")
        if why == "other_actor": good = first == then == ("not_ours", why) and not ends_of(a)
        else: good = (first == ("needs_word", why) or not why) and then == ("ended", None) and [e[1:] for e in ends_of(a)] == [BY]
        if not good: wrong.append(f"{name}: {first}, {then}, {ends_of(a)}")
        a.run("pass:40000", image="probe", **env, **ON)
        if told(a) != ["before"] or why != "other_actor" and a.rows(JOB): wrong.append(f"{name}: afterwards {told(a)}, {a.rows(JOB)}")
    put(dict(planned, due=T0 + 30 * 10**9)); (r,) = listed(a, 1, image="probe-b", **env); word = end_of(a, r, "", 1, image="probe-b", **env)[0] # it is about to start
    if word != "busy" or ends_of(a): wrong.append(f"planned for soon: {word}")
    return wrong


# ---- the tool as a person uses it, through a gateway like Rivet's
# ---- calls that crashed (FROZEN_CRASHED)
def crashed(a): return a.rows("SELECT id, at, computer FROM _frozen_crashed ORDER BY at, id") if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen_crashed'") else []
KEEP = dict(FROZEN_CRASHED=3); PLAIN = "the actor crashed in its own computer"


@test
def a_crashed_call_keeps_its_last_row(a):
    # The server stops at every moment. The row is in one table or in the other, never in both or in none, and the copy is the row, byte for byte.
    wrong = []; seen = collections.Counter(); KEEP = dict(FROZEN_CRASHED=3, FROZEN_CPU_MS=50)
    for call in ("trap:1", "says:11", "loop:1"):
        for kill in range(1, 100, 1 if call == "trap:1" else 3):
            a.clean(); code = a.run(call, image="probe", KILL=kill, **KEEP); known = a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen_crashed'")
            live = a.rows("SELECT id, computer FROM _frozen") if known else []; dead = crashed(a); why = failures(a) if known else []; begun = a.rows("SELECT 1 FROM sqlite_master WHERE name = 'log'") and told(a); seen[bool(live), bool(dead)] += 1
            if len(live) + len(dead) != bool(begun) or [w[0] for w in why] != [d[0] for d in dead]: wrong.append(f"{call} stopped at {kill}: {len(live)} live, {len(dead)} crashed, {why}, written {begun}")
            if not code: break
            again = a.run(image="probe", **KEEP); then = crashed(a)
            if again or a.rows("SELECT 1 FROM _frozen") or len(then) != bool(begun) or dead and then != dead: wrong.append(f"{call} stopped at {kill}, and on: exit {again}, {len(then)} crashed")
            # It traps, or its time is over, before it saves again; only the wait of `says` is one more save, at the same place.
            if live and call != "says:11" and [(i, c) for i, _, c in then] != live: wrong.append(f"{call} stopped at {kill}: the copy is not its last row")
            if then and not T0 <= then[0][1] <= T0 + 10**12: wrong.append(f"at {then[0][1]}")
    columns = a.rows("SELECT name, type, \"notnull\", pk FROM pragma_table_info('_frozen_crashed')")
    if columns != [("id", "INTEGER", 0, 1), ("at", "INTEGER", 1, 0), ("computer", "BLOB", 1, 0)]: wrong.append(f"the table: {columns}")
    return wrong + [f"moments: {seen}"] * (len(seen) < 3)


@test
def only_crashes_are_kept(a):
    # Not what a program says itself, nor what a person ends; and nothing at all without the setting.
    wrong = []
    for call, kept in (("trap:1", 1), ("claim:1000", 1), ("loop:1", 1), ("astray:5", 1), ("fail:1", 0), ("wait:3600001", 0), ("early:1", 0), ("wait:300", 0)):
        for on in (1, 0):
            a.clean(); a.run(call, image="probe", FROZEN_FRAMES=1, **(KEEP if on else {})); got = crashed(a)
            if len(got) != (kept and on): wrong.append(f"{call}, {'on' if on else 'off'}: {len(got)} kept")
            if not on and a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen_crashed'"): wrong.append(f"{call}: a table without the setting")
    a.clean(); rows = of_probe(a, calls="wait:600000", rows=1, **KEEP); (r,) = listed(a, image="probe-b", **KEEP); word = end_of(a, r, "other_build", image="probe-b", **KEEP)
    if word[0] != "ended" or crashed(a): wrong.append(f"ended by a person: {word}, {len(crashed(a))} kept")
    # A damaged row ends its call. It is kept as it was found.
    a.clean(); rows = of_probe(a, calls="wait:600000", rows=1, FROZEN_KEY=None, FROZEN_ADMIN=None, **KEEP); bad = rows[0][2][:-100] + bytes(100); a.rows("UPDATE _frozen SET computer = ?", bad); a.run(image="probe", **KEEP)
    if [c for _, _, c in crashed(a)] != [bad] or a.recorded() != ["wall.damaged"]: wrong.append(f"damaged: {len(crashed(a))} kept, {a.recorded()}")
    return wrong


@test
def the_last_crashes_stay(a):
    wrong = []
    for most in (1, 3):
        a.clean(); ids = []
        for n in range(5):
            a.run("trap:1,pass:1000", image="probe", FROZEN_CRASHED=most, WALL_S=100 * n); ids.append(failures(a)); new = {i for i, *_ in failures(a)}
            got = crashed(a); last = [i for i, in a.rows("SELECT id FROM _frozen_failed ORDER BY at DESC, id DESC LIMIT ?", most)]
            if sorted(i for i, *_ in got) != sorted(last): wrong.append(f"at most {most}, after {n + 1}: {len(got)} kept, not the last ones")
    return wrong


@test
def a_crashed_call_is_never_continued(a):
    # Whatever its row says, no server reads that table as calls: not this one, not one without the setting, not an older one.
    wrong = []; calls = "wait:600000"; rows = of_probe(a, calls=calls, rows=1, **KEEP); i, due, c = rows[0]; a.run("trap:1", image="probe-b", **KEEP, **ON)
    a.rows("DELETE FROM _frozen"); a.rows("DELETE FROM _frozen_crashed"); a.rows("INSERT INTO _frozen_crashed VALUES (?, ?, ?)", i, due, c) # a good row that would go on at once, if anybody took it for a call
    before = told(a), crashed(a)
    for program, env in (("everypoint", {**KEEP, **ON}), ("everypoint", dict(FROZEN_KEY=key(OLD))), (OLDER, dict(FROZEN_KEY=key(OLD)))):
        if not os.path.exists(f"{ROOT}/build/bin/{program}"): continue
        code = a.run("pass:700000", image="probe", program=program, **env)
        if code or (told(a), crashed(a)) != before or a.rows("SELECT 1 FROM _frozen") or a.rows(JOB): wrong.append(f"{program} {sorted(env)}: exit {code}, {told(a)}, {len(crashed(a))} kept, jobs {a.rows(JOB)}")
    if listed(a, image="probe", **KEEP): wrong.append("it is in the list of saved calls")
    return wrong


@test
def a_copy_never_keeps_a_call_from_ending(a):
    # When the storage refuses the copy, the call still ends, with its own reason, and once.
    wrong = []
    for how, times, kept in (("before", 1, 1), ("after", 1, 1), ("after", 2, 1), ("before", 2, 1), ("before", 0, 0), ("invalid", 1, 0), ("invalid", 0, 0), ("large", 0, 0), ("getpages", 0, 0)):
        a.clean(); code = a.run("says:1,pass:100000", image="probe", FAIL=f"copy:1:{how}:{times}", **KEEP); why = [f[1:] for f in failures(a)]
        if code or len(crashed(a)) != kept or a.rows("SELECT 1 FROM _frozen") or a.rows(JOB) or [h for h in a.heard if h != "ok x"] != ["error 1 user.actor_crashed"] or len(why) != 1 or why[0][0] != "user.actor_crashed" or "assertion_failed" not in why[0][1]: wrong.append(f"{how}, {times} times: exit {code}, {len(crashed(a))} kept, {a.heard}, {why}")
    return wrong


@test
def why_a_program_crashed_is_recorded_and_not_told(a):
    # The text comes from the computer: it is bounded, has no letters that move a terminal, and only the record has it.
    wrong = []; x = "x" * (1024 - 6)
    for n, want in ((1, ": assertion_failed in probe.says at probe.c:1: secret-of-the-program"), (0, ""), (2, ": a?[2Jb??????"), (3, ""), (4, ""), (5, ": " + x), (6, "")):
        for on in (1, 0):
            a.clean(); code = a.run(f"says:{n}", image="probe", **(KEEP if on else {})); why = failures(a); heard = open(a.folder + "/log").read()
            want_ = PLAIN + want * on
            if n == 2 and on: ok = len(why) == 1 and why[0][2].startswith(PLAIN + ": a?[2Jb?") and all(" " <= c <= "~" for c in why[0][2])
            else: ok = len(why) == 1 and why[0][1:] == ("user.actor_crashed", want_)
            if code or not ok: wrong.append(f"text {n}, {'on' if on else 'off'}: exit {code}, {str(why)[:200]}")
            if "secret" in heard + a.err or "assertion" in heard + a.err: wrong.append(f"text {n}: it was told to the caller, or is in the log")
    # With a number the record is what callers get, so only the log of the server has the text. Its row is not kept.
    a.clean(); a.run("says:1", image="probe", NUMBERED=1, FROZEN_KEY=key(OLD), **KEEP); row = a.rows("SELECT fault_group, fault_code, fault_message FROM _calls"); heard = open(a.folder + "/log").read()
    if row != [("user", "actor_crashed", PLAIN)] or "secret" in heard or crashed(a): wrong.append(f"numbered: {row}, {len(crashed(a))} kept")
    if a.err.count("crashed: assertion_failed in probe.says") != 1: wrong.append(f"numbered: the log says {a.err[-300:]}")
    a.clean(); a.run("says:1", image="probe", NUMBERED=1, FROZEN_KEY=key(OLD))
    if "assertion" in a.err: wrong.append("numbered: the log has the text without the setting")
    return wrong


# ---- limits for these records (FROZEN_FAILED_KEEP_MS, FROZEN_FAILED_MOST, FROZEN_CRASHED_KEEP_MS)
DAY = 86400; TABLES = "CREATE TABLE IF NOT EXISTS _frozen_crashed (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, computer BLOB NOT NULL)"
def records(a, failed_=(), crashed_=()):
    """An actor that has run, with records that are so many seconds old."""
    a.clean(); a.run("wait:1", image="probe"); a.rows(TABLES)
    for i, s in enumerate(failed_, 1): a.rows("INSERT INTO _frozen_failed VALUES (?, ?, 'x.y', 'z')", i, T0 - s * 10**9)
    for i, s in enumerate(crashed_, 1): a.rows("INSERT INTO _frozen_crashed VALUES (?, ?, x'00')", i, T0 - s * 10**9)
def left_failed(a): return a.rows("SELECT id FROM _frozen_failed")
def left(a): return [i for i, in a.rows("SELECT id FROM _frozen_failed ORDER BY id")], [i for i, in a.rows("SELECT id FROM _frozen_crashed ORDER BY id")]


@test
def old_records_go_only_when_a_limit_says_so(a):
    wrong = []; ages = (400 * DAY, 8 * DAY, 6 * DAY, 100, 50)
    for env, want in (({}, ([1, 2, 3, 4, 5], [1, 2, 3, 4, 5])), (dict(FROZEN_FAILED_KEEP_MS=7 * DAY * 1000), ([3, 4, 5], [1, 2, 3, 4, 5])), (dict(FROZEN_FAILED_KEEP_MS=70000), ([5], [1, 2, 3, 4, 5])), (dict(FROZEN_FAILED_MOST=2), ([4, 5], [1, 2, 3, 4, 5])),
                      (dict(FROZEN_FAILED_MOST=4, FROZEN_FAILED_KEEP_MS=7 * DAY * 1000), ([3, 4, 5], [1, 2, 3, 4, 5])), (dict(FROZEN_CRASHED_KEEP_MS=70000), ([1, 2, 3, 4, 5], [5])), (dict(FROZEN_CRASHED=50), ([1, 2, 3, 4, 5], [3, 4, 5])),
                      (dict(FROZEN_CRASHED=50, FROZEN_CRASHED_KEEP_MS=0), ([1, 2, 3, 4, 5], [1, 2, 3, 4, 5])), (dict(FROZEN_CRASHED=1, FROZEN_CRASHED_KEEP_MS=0), ([1, 2, 3, 4, 5], [5])), (dict(FROZEN_FAILED_MOST=2, CALL_KEEP_MS=2**60 // 10**6 * 2), ([4, 5], [1, 2, 3, 4, 5]))):
        records(a, ages, ages); code = a.run("wait:1", image="probe", **env)
        if code or left(a) != want: wrong.append(f"{env}: exit {code}, {left(a)} left, not {want}")
    return wrong


@test
def many_records_go_a_few_at_a_time(a):
    # 500 in a commit, and the next ones a minute later at the earliest, when something happens in the actor anyway.
    wrong = []; records(a, crashed_=[8 * DAY] * 25); a.rows("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 1200) INSERT INTO _frozen_failed SELECT i, ?, 'x.y', 'z' FROM n", T0 - 8 * DAY * 10**9)
    env = dict(FROZEN_FAILED_KEEP_MS=DAY * 1000, FROZEN_CRASHED_KEEP_MS=DAY * 1000); a.run("wait:1", image="probe", **env); first = [len(x) for x in left(a)]
    if first != [700, 15]: wrong.append(f"after one: {first}")
    code = a.run("wait:1,pass:61000,wait:1,pass:30000,wait:1", image="probe", **env)
    if code or left(a) != ([], []): wrong.append(f"after two minutes: exit {code}, {[len(x) for x in left(a)]}")
    # A call that cannot go on here beats, and that is enough.
    a.clean(); of_probe(a, calls="wait:600000", rows=1); a.rows("INSERT INTO _frozen_failed VALUES (1, ?, 'x.y', 'z')", T0 - 7 * 10**10); a.run("pass:200000", image="probe-b", FROZEN_FAILED_KEEP_MS=100000, **ON)
    if left_failed(a): wrong.append("a beat does not look")
    # So is the end of any call, at most once a minute.
    records(a); a.run("trap:1,pass:61000,trap:1,pass:1000,trap:1", image="probe", FROZEN_FAILED_MOST=1); n = len(left(a)[0]); a.run("wait:1", image="probe", FROZEN_FAILED_MOST=1)
    if (n, len(left(a)[0])) != (2, 1): wrong.append(f"after failures: {n}, then {len(left(a)[0])}")
    return wrong


@test
def nobody_is_woken_for_old_records(a):
    # The actor has nothing to do: no job is made for the limits, and the last job goes as soon as without them.
    wrong = []; env = dict(FROZEN_FAILED_KEEP_MS=70000, FROZEN_FAILED_MOST=1, FROZEN_CRASHED=1); beats = {}
    for name, how in (("without", {}), ("with", env)):
        records(a, [1, 2], [1, 2]); code = a.run("wait:65000,trap:1,pass:3000000", image="probe", **how); beats[name] = sum(l.startswith("beat") for l in a.log)
        if code or a.rows(JOB): wrong.append(f"{name}: exit {code}, jobs {a.rows(JOB)}")
    if beats["with"] != beats["without"]: wrong.append(f"beats: {beats}")
    return wrong


@test
def a_server_that_lost_the_actor_deletes_nothing(a):
    # Another server has started it since: `_life` says so. What was due then stays for that one.
    wrong = []; env = dict(FROZEN_FAILED_KEEP_MS=70000, FROZEN_FAILED_MOST=1, FROZEN_CRASHED=1)
    for newer in (0, 1):
        records(a); script = a.folder + "/newer.py"
        open(script, "w").write(f"import sqlite3; d = sqlite3.connect({a.folder + '/db'!r}); d.execute('UPDATE _life SET life = life + {newer}, who = CASE {newer} WHEN 0 THEN who ELSE randomblob(16) END')\nfor i in 1, 2, 3: d.execute('INSERT INTO _frozen_failed VALUES (?, 5, ?, ?)', (i, 'x.y', 'z')); d.execute('INSERT INTO _frozen_crashed VALUES (?, 5, ?)', (i, b'x'))\nd.commit(); print('0x00'); open({script + '.ran'!r}, 'w')")
        a.run(f"wait:200000,pass:1000,input:!{sys.executable} {script},pass:150000,wait:1", image="probe", **env); got = left(a)
        if not os.path.exists(script + ".ran"): wrong.append("the other server never came")
        if got != (([1, 2, 3], [1, 2, 3]) if newer else ([], [])): wrong.append(f"{'another' if newer else 'the same'} server has it: {got} left")
    return wrong


@test
def cleaning_can_stop_anywhere(a):
    wrong = []; env = dict(FROZEN_FAILED_KEEP_MS=70000, FROZEN_CRASHED=2); records(a, [100, 90, 10], [8 * DAY, 90, 80, 10]); db = open(a.folder + "/db", "rb").read(); seen = collections.Counter()
    for kill in range(1, 100):
        a.clean(); open(a.folder + "/db", "wb").write(db); code = a.run("wait:200", image="probe", KILL=kill, **env); now = left(a); seen[str(now)] += 1
        if now not in (([1, 2, 3], [1, 2, 3, 4]), ([3], [3, 4])): wrong.append(f"stopped at {kill}: {now}")
        if not code: break
        again = a.run(image="probe", **env)
        if again or left(a) != ([3], [3, 4]) or a.rows("SELECT 1 FROM _frozen"): wrong.append(f"stopped at {kill}, and on: exit {again}, {left(a)}")
    for how, times in (("before", 1), ("after", 1), ("invalid", 1), ("before", 0), ("large", 0)): # it may fail: the calls go on
        a.clean(); open(a.folder + "/db", "wb").write(db); code = a.run("wait:200", image="probe", FAIL=f"end:1:{how}:{times}", **env)
        if code or "ok 200" not in a.heard: wrong.append(f"{how}, {times} times: exit {code}, {a.heard}")
    return wrong + [f"moments: {seen}"] * (len(seen) != 2)


@contextlib.contextmanager
def gateway(a, reply=None, **run):
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_POST(self):
            u = urllib.parse.urlsplit(self.path); q = dict(urllib.parse.parse_qsl(u.query)); body = saved.read(self.rfile.read(int(self.headers["content-length"]))); seen.append((u.path, q, dict(self.headers)))
            d = Direct(a, **run)
            try: out = reply(body) if reply else d.post(u.path.split("/")[-1], saved.write(body["args"])); status = 200
            except saved.Wrong: status = 400; g, _, c = a.heard[0].split()[-1].partition("."); out = saved.write(dict(group=g, code=c, message="\x1b[31mno"))
            self.send_response(status); self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    try: yield dict(me(), RIVET_ENDPOINT=f"http://127.0.0.1:{s.server_port}", RIVET_TOKEN="a token"), seen
    finally: s.shutdown(); s.server_close()


def tool(env, *argv):
    out, err = io.StringIO(), io.StringIO()
    p = subprocess.run([sys.executable, ROOT + "/tools/saved.py", *argv], env=dict(PATH=os.environ["PATH"], **env), capture_output=True, text=True, timeout=120); return p.returncode, p.stdout, p.stderr


@test
def the_tool_prints_the_list(a):
    wrong = []; rows = of_probe(a)
    with gateway(a, image="probe-b", **ON) as (env, seen):
        code, out, err = tool(env, "list", "probe", "a1")
        if code or out.count("no: its program is not here") != 2 or "2 saved calls" not in out or any(f"call:{i}:" not in out for i, _, _ in rows): wrong.append(f"exit {code}: {out}{err}")
        if out.count("started 2027-01-15 08:00:0") != 2: wrong.append(f"times: {out}")
        path, q, h = seen[0]
        if path != "/gateway/probe/action/_saved" or q != {"rvt-namespace": "one", "rvt-method": "get", "rvt-key": "a1"} or {k.lower(): v for k, v in h.items()}.get("x-rivet-token") != "a token": wrong.append(f"asked {seen[0]}")
        code, out, err = tool(dict(env, FROZEN_KEY=key(NEW)), "list", "probe", "a1")
        if code != 1 or "wall.not_allowed: ?[31mno" not in err or "\x1b" in err: wrong.append(f"another key: exit {code}, {err!r}")
        first = f"call:{rows[0][0]}:"; call = next(l for l in tool(env, "list", "probe", "a1")[1].splitlines() if l.startswith(first))
        code, out, err = tool(env, "end", call, "probe", "a1")
        if code != 1 or "--although other_build" not in out or len(table(a)) != 2: wrong.append(f"without the word: exit {code}, {out}{err}")
        code, out, err = tool(env, "end", "--although", "other_build", call, "probe", "a1")
        if code or out != "ended\n" or len(table(a)) != 1: wrong.append(f"the end: exit {code}, {out}{err}")
        code, out, err = tool(env, "end", call[:-1], "probe", "a1")
        if code != 1 or "all of it" not in err: wrong.append(f"half a name: exit {code}, {out}{err}")
        if key(NEW) in out + err or "a token" in out + err: wrong.append("a secret was printed")
    return wrong


@test
def the_tool_trusts_no_reply(a):
    # Whoever stands between, or has the database, can send anything. A reply without the right seal is never read, and one with it may hold any text.
    wrong = []; d = Direct(a); hostile = dict(id=5, started=2**64 - 1, saved=0, due=None, build="\x1b]0;x\x07" + "y" * 90000, size="big", state="ab" * 16, here="\x1b[2J")
    if any(c in saved.show(0, hostile) for c in "\x1b\x07") or len(saved.show(0, hostile)) > 900: wrong.append(f"printed {saved.show(0, hostile)[:300]!r}")
    for row in (dict(hostile, state="$(reboot)"), dict(hostile, id="1; ls"), {}):
        try: wrong.append(f"taken: {saved.show(0, row)}")
        except saved.Wrong: pass
    rnd = random.Random(1); good = b"\xa2" + saved.write("rows") + saved.write([dict(id=1)]) + saved.write("after") + b"\xf6"
    if saved.read(good) != dict(rows=[dict(id=1)], after=None): wrong.append("a good reply is not read")
    for b in [good[:k] for k in range(len(good))] + [bytes(rnd.choice(good) ^ (rnd.random() < .1) * rnd.randrange(256) for _ in range(30)) for _ in range(20000)] + [b"\x9b" + b"\xff" * 8, b"\x5b" + b"\x7f" * 8, b"\x81" * 5000, b"\xbf", b"\xa1\x01\x01"]:
        try: saved.read(b)
        except saved.Wrong: pass
    with gateway(a, reply=lambda body: b"\xa1" + saved.write("output") + saved.write(bytes(40) + good)) as (env, _):
        code, out, err = tool(env, "list", "probe", "a1")
        if code != 1 or "seal of the reply" not in err: wrong.append(f"no seal: exit {code}, {out}{err}")
    with gateway(a, reply=lambda body: bytes(saved.MOST_REPLY + 5)) as (env, _):
        code, out, err = tool(env, "list", "probe", "a1")
        if code != 1 or "too long" not in err: wrong.append(f"too long: exit {code}, {out}{err}")
    return wrong


for n, f in list(faults.TESTS.items()): # without the older server its tests are skipped, like those without their program
    if hasattr(f, "needs_program") and not os.path.exists(f"{ROOT}/build/bin/{OLDER}"): f.needs = OLDER
if __name__ == "__main__": second(*sys.argv[2:]) if sys.argv[1:2] == ["--second"] else main()
