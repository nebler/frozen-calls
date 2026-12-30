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
        for image, calls in (("waiter", "order:a,tour:b,order:c"), ("probe", "rounds:200,wait:300,trap:1,fail:1,badsql:1,pass:40000,wait:301,sleep:idle")):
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


# ---- the tool as a person uses it, through a gateway like Rivet's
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
if __name__ == "__main__": main()
