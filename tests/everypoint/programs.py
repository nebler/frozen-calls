#!/usr/bin/env python3
"""Which saved calls need which program, and moving one aside (tools/programs.py, runner/admin.c, runner/images.c). Usage and rules as in faults.py.

The engine here is a small web server that answers as the source of Rivet's says it does (docs/saved-calls.md names the places). Behind it every
actor is a database of its own, and each question is a life of the real server against the stand-in."""
import collections, contextlib, http.server, io, struct, threading, urllib.parse
import faults, admin
from faults import *
from admin import Direct, ON, T0, me, of_probe, stopped_with, told

faults.TESTS.clear()
import programs, saved
OLD_PROGRAM, NEW_PROGRAM, HOUR = "probe", "probe-b", 3600 * 10**9


def number(image):
    """The program's number, from a server that has it."""
    with tempfile.TemporaryDirectory() as t: a = Actor(t); a.run(image=image, program="everypoint", KILL=1, FROZEN_IMAGES=t + "/s"); return os.listdir(t + "/s")[0][:16]
NUMBERS = {}
def id_of(image):
    if image not in NUMBERS: NUMBERS[image] = number(image)
    return NUMBERS[image]


class World:
    """A namespace: its actors, the folder of images, and the engine in front of them."""
    def __init__(self, folder, image=NEW_PROGRAM):
        self.f, self.store, self.image, self.actors, self.asked, self.lists, self.dead, self.live, self.lie, self.env = folder, folder + "/images", image, {}, [], 0, set(), ["probe"], None, {}
        os.mkdir(self.store); self.on_ask = lambda i: None

    def actor(self, i, name="probe", created=None):
        os.mkdir(f"{self.f}/{i}"); a = Actor(f"{self.f}/{i}"); self.actors[i] = (a, name, created or 1700000000000 + len(self.actors)); return a

    def serves(self, image, ago=0, **env):
        """A server of this program runs for a moment, and has last said so `ago` ns ago."""
        a = Actor(tempfile.mkdtemp(dir=self.f)); a.run(image=image, program="everypoint", FROZEN_IMAGES=self.store, RIVET_NAMESPACE="one", **{**ON, **env}); note = f"{self.store}/{id_of(image)}.one.names"
        if os.path.exists(note): at = time.time_ns() - ago; os.utime(note, ns=(at, at))

    def answer(self, i, action, args):
        a = self.actors[i][0]; self.asked.append(i); self.on_ask(i)
        if i in self.dead: raise saved.Wrong("no")
        code = a.run(f"{action}:0x{args.hex()}", image=self.image, program="everypoint", ACTOR_ID=i, RIVET_NAMESPACE="one", **{**ON, **self.env}); assert code == 0, a.err[-300:]
        if a.heard != ["ok arg0"]: raise saved.Wrong(str(a.heard))
        return b"\xa1" + saved.write("output") + open(f"{a.folder}/log.0", "rb").read()

    def page(self, q):
        self.lists += 1; rows = [dict(actor_id=i, name=n, create_ts=t) for i, (_, n, t) in self.actors.items() if n == q.get("name") or i == q.get("actor_id")]; rows.sort(key=lambda r: (-r["create_ts"], r["actor_id"]))
        if "cursor" in q: rows = [r for r in rows if (-r["create_ts"], r["actor_id"]) > (-int(q["cursor"].split(".")[0]), q["cursor"].split(".")[1])]
        some = rows[:2]; return dict(actors=some, pagination=dict(cursor=f"{some[-1]['create_ts']}.{some[-1]['actor_id']}" if rows[2:] else None)) # pages of 2

    @contextlib.contextmanager
    def engine(self):
        w = self
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def say(self, status, out, **head): self.send_response(status); [self.send_header(k, v) for k, v in dict(head, **{"content-length": str(len(out))}).items()]; self.end_headers(); self.wfile.write(out)
            def do_GET(self):
                u = urllib.parse.urlsplit(self.path); q = dict(urllib.parse.parse_qsl(u.query))
                if self.headers.get("authorization") != "Bearer a token" or q.get("namespace") != "one": return self.say(403, b"{}")
                if w.lie is not None: return self.say(200, w.lie)
                self.say(200, json.dumps(dict(names={n: dict(metadata={}) for n in w.live}) if u.path == "/actors/names" else w.page(q)).encode())
            def do_POST(self):
                _, _, i, _, action = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).split("/"); body = saved.read(self.rfile.read(int(self.headers["content-length"])))
                try: out = w.answer(i, action, saved.write(body["args"])); status = 200
                except saved.Wrong: status = 503; out = saved.write(dict(group="guard", code="actor_ready_timeout", message="no"))
                self.say(status, out)
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
        self.vars = dict(me(), RIVET_ENDPOINT=f"http://127.0.0.1:{s.server_port}", RIVET_TOKEN="a token", FROZEN_IMAGES=self.store)
        try: yield self
        finally: s.shutdown(); s.server_close()

    def tool(self, *argv):
        """Runs the tool in this process: its exit code and what it printed."""
        out = io.StringIO(); programs.print = lambda *x, file=None, **how: print(*x, file=out, **how) # not sys.stdout, which the other tests use at the same time
        code = programs.main([str(x) for x in argv] + ["--pause", "0"] * (argv[0] == "count"), self.vars)
        return int(code), out.getvalue()

    def count(self, file="count", *more): return self.tool("count", f"{self.f}/{file}", *more)
    def remove(self, image=OLD_PROGRAM, file="count", *more): return self.tool("remove", id_of(image), f"{self.f}/{file}", *more)
    def there(self, image=OLD_PROGRAM): return os.path.exists(f"{self.store}/{id_of(image)}.image")
    def aside(self): return [n for n in os.listdir(self.store) if ".aside-" in n]


# One tool at a time in this process: its `print` and the functions of `os` that a test replaces are there once
ONE = threading.Lock()
def world(f):
    def run(a):
        with ONE, World(a.folder).engine() as w: return f(w)
    run.__name__ = f.__name__; return test(run)


def with_calls(a, i="a1", numbered=0, calls="wait:600000,wait:700000", rows=2, **env):
    """Leaves saved calls of the old program in this actor's database."""
    stopped_with(a, calls, rows, "SELECT 1 FROM _calls WHERE state = 0 AND due > 0" if numbered else "SELECT id FROM _frozen WHERE due > %d" % (T0 + 500 * 10**9), ACTOR_ID=i, **({"NUMBERED": 1} if numbered else {}), **{**ON, **env})


def needs_of(a, image=NEW_PROGRAM, **env): return Direct(a, image=image, **{**ON, **env}).ask("_programs", [1])


# ---- what an actor says
@test
def an_actor_says_what_its_calls_need(a):
    wrong = []; old, new = id_of(OLD_PROGRAM), id_of(NEW_PROGRAM); rows = of_probe(a); before = admin.table(a); got = needs_of(a); started = min(struct.unpack_from("<Q", r[3])[0] for r in before)
    want = dict(kind="call", program=old, calls=2, oldest=started, dated=2, due=max(r[1] for r in rows), copied=False)
    if got != dict(own=new, needs=[want]): wrong.append(f"{got}, not {want}")
    if admin.table(a) != before: wrong.append("the question changed a row")
    good = rows[0][2]; db = open(a.folder + "/db", "rb").read(); i = rows[0][0]
    # A row of another form may need any program. One that belongs to another actor needs none here.
    for name, form, program, copied in (("another format", admin.resealed(good[:4] + b"\7" + good[5:]), "", False), ("no letters", b"x" * 300, "", False), ("too short", good[:103], "", False), ("text", "t" * 200, "", False), ("nothing", 0, "", False),
                                        ("another actor", admin.resealed(good[:24] + hashlib.sha256(b"a2").digest()[:16] + good[40:]), old, True), ("another namespace", admin.resealed(good[:8] + seal.space("two") + good[24:]), old, True), ("without a seal", sealed(good[:4] + b"\5" + good[5:-40] + bytes(8)), old, False)):
        a.clean(); open(a.folder + "/db", "wb").write(db); a.rows("UPDATE _frozen SET computer = ? WHERE id = ?", form, i)
        a.rows("CREATE TRIGGER stays BEFORE DELETE ON _frozen BEGIN SELECT raise(IGNORE); END"); got = needs_of(a)["needs"] # else a start ends what is damaged
        if sorted((n["program"], n["copied"], n["calls"]) for n in got) != sorted([(program, copied, 1), (old, False, 1)]): wrong.append(f"{name}: {got}")
    return wrong


@test
def calls_with_a_number_and_planned_ones(a):
    wrong = []; old = id_of(OLD_PROGRAM); with_calls(a, numbered=1); got = needs_of(a, NUMBERED=1)["needs"]; due, first = a.rows("SELECT max(due), min(accepted) FROM _calls WHERE state = 0")[0]
    if got != [dict(kind="numbered", program=old, calls=2, oldest=first, dated=2, due=due, copied=False)]: wrong.append(f"{got}")
    db = open(a.folder + "/db", "rb").read()
    for change, want in (("state = 7", [("numbered", "", 2, False)]), ("build = 'x'", [("numbered", "", 2, False)]), ("build = upper(build)", [("numbered", "", 2, False)]), ("due = 0", [("numbered", old, 2, False)]), ("owner = randomblob(32)", [("numbered", old, 2, True)]), ("state = 2", []), ("state = 4, due = due + 100000000000000000", [("planned", "", 2, False)])):
        a.clean(); open(a.folder + "/db", "wb").write(db); a.rows(f"UPDATE _calls SET {change}"); a.rows("CREATE TRIGGER stays BEFORE UPDATE ON _calls BEGIN SELECT raise(IGNORE); END") # else a start ends what is damaged
        try: got = needs_of(a, NUMBERED=1)["needs"]
        except saved.Wrong as e: wrong.append(f"{change}: {e}"); continue
        short = sorted((n["kind"], n["program"], n["calls"], n["copied"]) for n in got)
        if short != sorted(want): wrong.append(f"{change}: {short}, not {want}")
        if change.startswith("state = 4"): # it starts in the program of the server that is there then, so the tool does not count it
            c = programs.Count(a.folder + "/none"); c.answers = {"a1": dict(own=old, needs=got)}; wrong += [f"planned: {c.needs()}"] * bool(c.needs())
    return wrong


@test
def kept_rows_of_crashed_calls_count_too(a):
    a.run("says:600000", image=OLD_PROGRAM, FROZEN_CRASHED=5, **ON); got = needs_of(a)["needs"]; kept = a.rows("SELECT count(*), max(at) FROM _frozen_crashed")[0]
    return [] if kept[0] == 1 and [(n["kind"], n["program"], n["calls"], n["due"]) for n in got] == [("crashed", id_of(OLD_PROGRAM), *kept)] else [f"{got}, {kept}"]


@test
def only_the_key_may_ask(a):
    wrong = []; of_probe(a)
    for name, d in (("another key", Direct(a, env=me(secrets=(NEW,)), image=NEW_PROGRAM, **ON)), ("another actor", Direct(a, id="a2", image=NEW_PROGRAM, **ON))):
        try: wrong.append(f"{name}: {d.ask('_programs', [1])}")
        except saved.Wrong as e: wrong += [f"{name}: {e}"] * ("wall.not_allowed" not in str(e))
    for body in ([], [2], [1, 1], {}, 1):
        try: wrong.append(f"{body}: {Direct(a, image=NEW_PROGRAM, **ON).ask('_programs', body)}")
        except saved.Wrong as e: wrong += [f"{body}: {e}"] * ("wall.bad_request" not in str(e))
    return wrong


@test
def the_storage_fails_and_nobody_says_zero(a):
    wrong = []; of_probe(a); n = 0; db = open(a.folder + "/db", "rb").read()
    for what in ("statement", "load"): # its two questions, among those of the start
        for how in ("before", "after", "late", "never"):
            for k in range(1, 8):
                a.clean(); open(a.folder + "/db", "wb").write(db)
                try: got = Direct(a, image=NEW_PROGRAM, FAIL=f"{what}:{k}:{how}", may_miss=True, **ON).ask("_programs", [1])
                except saved.Wrong as e: n += "wall.unknown" in str(e); continue
                if [x["calls"] for x in got["needs"]] != [2]: wrong.append(f"{what} {k} {how}: {got}")
    return wrong + [f"only {n} failures were told"] * (n < 4)


# ---- a server says that its program runs
@test
def a_running_server_leaves_a_note(a):
    wrong = []; store = a.folder + "/images"; p = id_of(OLD_PROGRAM); note = f"{store}/{p}.one.names"; env = dict(image=OLD_PROGRAM, program="everypoint", FROZEN_IMAGES=store, RIVET_NAMESPACE="one", **ON)
    a.run("wait:1", **env)
    if sorted(os.listdir(store)) != [p + ".image", p + ".one.names"] or open(note).read() != "probe\n": wrong.append(f"{os.listdir(store)}")
    # It says so again and again, also after somebody has taken the file away, and puts its image back.
    script = a.folder + "/do.py"; open(script, "w").write(f"import os, time\nos.utime({note!r}, (5, 5)); time.sleep(.5); one = os.stat({note!r}).st_mtime; os.remove({note!r}); os.rename({store + '/' + p + '.image'!r}, {a.folder + '/gone'!r}); time.sleep(.8)\nopen({a.folder + '/saw'!r}, 'w').write(f'{{one > 1e9}} {{sorted(os.listdir({store!r}))}}'); print('done')")
    code = a.run(f"input:!{sys.executable} {script}", **env); saw = open(a.folder + "/saw").read()
    if code or saw != f"True {[p + '.image', p + '.one.names']}" or a.err.count("it is put back") != 1: wrong.append(f"exit {code}, {saw}, {a.err[-300:]}")
    # The namespace is in the address too. A server that does not know it says so and does not start.
    for more, want in ((dict(RIVET_NAMESPACE=None), "default"), (dict(RIVET_NAMESPACE=None, RIVET_ENDPOINT="https://two-b:tok%40en@host.example/x@y"), "two-b"), (dict(RIVET_NAMESPACE=None, RIVET_ENDPOINT="https://host.example"), "default"), (dict(RIVET_NAMESPACE="../../x"), None)):
        a.clean(); code = a.run("wait:1", **{**env, **more}); names = sorted(os.listdir(store))
        if names != sorted([p + ".image"] + [f"{p}.{want}.names"] * bool(want)) or bool(code) != (not want): wrong.append(f"{more}: exit {code}, {names}")
    # Off, there is no such file.
    a.clean(); a.run("wait:1", **{**env, "FROZEN_ADMIN": None})
    if os.listdir(store) != [p + ".image"]: wrong.append(f"off: {os.listdir(store)}")
    return wrong


# ---- the count
@world
def the_count_goes_over_all_actors(w):
    wrong = []; old, new = id_of(OLD_PROGRAM), id_of(NEW_PROGRAM); w.live = ["probe", "_frozen_watcher"]; w.serves(NEW_PROGRAM); w.serves(OLD_PROGRAM, 2 * HOUR); w.actor("w1", "_frozen_watcher")
    with_calls(w.actor("a1")); w.actor("a2"); with_calls(w.actor("a3"), "a3", numbered=1); w.actor("a4"); w.actor("a5"); w.actor("x1", "stranger"); code, out = w.count()
    if code or sorted(w.asked) != ["a1", "a2", "a3", "a4", "a5"] or "5 actors answered, 0 did not" not in out: wrong.append(f"exit {code}, asked {w.asked}: {out}")
    lines = out.splitlines(); at = next(i for i, l in enumerate(lines) if l.startswith(old)); said = lines[at + 1]; due = saved.when(max(w.actors["a1"][0].rows("SELECT max(due) FROM _frozen")[0][0], w.actors["a3"][0].rows("SELECT max(due) FROM _calls")[0][0]))
    if "last ran" not in lines[at] or "4 saved calls in 2 actors;" not in said or "started 2027-01-15" not in said or f"due {due}" not in said: wrong.append(f"the old program: {lines[at:at + 2]}")
    at = next(i for i, l in enumerate(lines) if l.startswith(new))
    if lines[at] != f"{new}  runs" or "no saved call needs it" not in lines[at + 1]: wrong.append(f"the new one: {lines[at:at + 2]}")
    os.rename(f"{w.store}/{old}.image", w.f + "/gone"); code, out = w.tool("show", w.f + "/count")
    if code or f"{old}  NOT IN THE FOLDER: its calls wait\n    4 saved calls" not in out: wrong.append(f"not there: exit {code}, {out}")
    # A kind that no server serves is not in the engine's list of names. The note of a server that did has it, or the operator.
    w.asked.clear(); w.count("more", "--names", "stranger", "--not", "probe")
    if w.asked != ["x1"]: wrong.append(f"--names: {w.asked}")
    w.asked.clear(); w.live = []; w.count("none live")
    if len(w.asked) != 5: wrong.append(f"nobody serves them now: {w.asked}")
    text = open(w.f + "/count").read() + out
    if key(OLD) in text or "a token" in text: wrong.append("a secret was written down")
    return wrong


@world
def who_does_not_answer_is_not_zero(w):
    wrong = []; old = id_of(OLD_PROGRAM); w.serves(OLD_PROGRAM, 2 * HOUR); w.actor("a1"); w.actor("a2"); w.actor("a3"); w.dead = {"a2"}; code, out = w.count()
    if code != 1 or "NOT COMPLETE" not in out or "no saved call needs it" in out or "not known: no actor that has answered needs it" not in out or "did not answer: a2" not in out: wrong.append(f"exit {code}, {out}")
    code, out = w.remove()
    if code != 1 or not w.there() or "1 actors did not answer" not in out: wrong.append(f"removed all the same: {out}")
    w.asked.clear(); w.dead = set(); code, out = w.count()
    if code or w.asked != ["a2"] or "no saved call needs it" not in out: wrong.append(f"once more: exit {code}, asked {w.asked}, {out}")
    # It is gone for good: then so are its calls. But an actor that is only missing in a list is not gone.
    w.dead = {"a4"}; w.actor("a4"); w.count("b"); keep = w.actors["a4"]; page = w.page; w.page = lambda q: page(q) if "actor_id" in q else dict(page(q), actors=[r for r in page(q)["actors"] if r["actor_id"] != "a4"]); code, _ = w.count("b")
    if code != 1: wrong.append("missing in a list, it counts as gone")
    w.page = page; del w.actors["a4"]; code, out = w.count("b")
    if code: wrong.append(f"it is gone: exit {code}, {out}")
    return wrong


@world
def a_count_can_stop_anywhere(w):
    wrong = []; w.serves(OLD_PROGRAM, 2 * HOUR); with_calls(w.actor("a1")); [w.actor(f"a{i}") for i in range(2, 5)]; w.count(); whole = open(w.f + "/count", "rb").read(); full = programs.Count(w.f + "/count"); lines = whole.splitlines(keepends=True); places = [0]
    for l in lines: places += [places[-1] + len(l) // 2, places[-1] + len(l) - 1, places[-1] + len(l)] if len(l) > 2 else []
    for cut in sorted(set(places)):
        open(w.f + "/count", "wb").write(whole[:cut]); w.asked.clear(); have = {json.loads(l)["actor"] for l in whole[:cut].split(b"\n")[:-1] if b'"actor"' in l}
        if cut and cut < len(whole) and b"\n" in whole[:cut] and programs.Count(w.f + "/count").complete(): wrong.append(f"cut at {cut}: complete")
        code, out = w.count(); c = programs.Count(w.f + "/count")
        if code or set(w.asked) != set(w.actors) - have or len(w.asked) != len(set(w.asked)) or c.needs()[id_of(OLD_PROGRAM)]["calls"] != 2 or set(c.answers) != set(full.answers): wrong.append(f"cut at {cut}: exit {code}, asked {w.asked}, had {have}, {out[-300:]}")
    open(w.f + "/count", "wb").write(b"x\n" + whole); code, out = w.count()
    if code != 1 or "damaged" not in out: wrong.append(f"damaged: exit {code}, {out}")
    return wrong


@world
def actors_that_come_during_the_count(w):
    wrong = []; w.serves(OLD_PROGRAM, 2 * HOUR); [w.actor(f"a{i}") for i in range(4)]
    late = w.actor("late", created=1600000000000); del w.actors["late"]; with_calls(late, "late") # an old one that the first lists did not have
    def on(i):
        if i == "a3": w.actors["late"] = (late, "probe", 1600000000000)
    w.on_ask = on; code, out = w.count()
    if code or "late" not in w.asked or "2 saved calls in 1 actor;" not in out: wrong.append(f"exit {code}, {w.asked}, {out}")
    # Every question makes another actor, for ever: the count still ends.
    n = [0]
    def more(i):
        if n[0] < 40: n[0] += 1; w.actor(f"n{n[0]}", created=time.time_ns() // 10**6 + 10**9)
    w.on_ask = more; code, out = w.count("b")
    if code or not 5 <= n[0] < 40: wrong.append(f"new ones all the time, {n[0]}: exit {code}, {out[-300:]}")
    return wrong


@world
def only_one_count_writes_a_file(w):
    w.actor("a1"); w.actor("a2"); w.serves(NEW_PROGRAM); said = []
    w.on_ask = lambda i: said.append(subprocess.run([sys.executable, ROOT + "/tools/programs.py", "count", w.f + "/count"], env=dict(PATH=os.environ["PATH"], **w.vars), capture_output=True, text=True)) if not said else None
    code, _ = w.count(); return [] if not code and said[0].returncode == 1 and "another run is at work" in said[0].stderr and w.asked == ["a2", "a1"] else [f"exit {code}, {said}, {w.asked}"]


@world
def the_tool_trusts_no_list(w):
    wrong = []; w.actor("a1"); w.serves(NEW_PROGRAM); w.live = ["probe"]
    for lie in (b"", b"[]", b"{}", b"\xff", b'{"names":[]}', b'{"names":{"probe":1},"actors":{}}', b'{"names":{"probe":1},"actors":[{"actor_id":"../x","create_ts":1}]}', b'{"names":{"probe":1},"actors":[{"actor_id":"a"}]}', b'{"names":{"probe":1},"actors":[],"pagination":{"cursor":5}}', b'{"names":{"probe":1},"actors":[],"pagination":{"cursor":"x"}}'):
        w.lie = lie; code, out = w.count("c"); os.path.exists(w.f + "/c") and os.remove(w.f + "/c")
        if code != 1 or "Rivet" not in out or "Traceback" in out: wrong.append(f"{lie}: exit {code}, {out}")
    return wrong


# ---- moving a program aside
@world
def a_program_that_somebody_needs_stays(w):
    wrong = []; old = id_of(OLD_PROGRAM); hours = 2 * HOUR; a = w.actor("a1"); w.actor("a2"); w.serves(NEW_PROGRAM)
    def no(name, *words, **how):
        code, out = w.remove(**how) if how else w.remove()
        if code != 1 or not w.there() or w.aside() or any(x not in out for x in words): wrong.append(f"{name}: exit {code}, {out}")
    w.serves(OLD_PROGRAM); w.count(); no("it runs", "a server has run it")
    w.serves(OLD_PROGRAM, hours); os.remove(w.f + "/count"); no("no count", "there is no count")
    with_calls(a); w.count(); no("saved calls", "2 saved calls need it"); fine = open(a.folder + "/db", "rb").read()
    a.clean(); with_calls(a, numbered=1); os.remove(w.f + "/count"); w.count(); no("calls with a number", "2 saved calls need it")
    a.clean(); a.run("says:600000", image=OLD_PROGRAM, FROZEN_CRASHED=5, **ON); os.remove(w.f + "/count"); w.count(); no("kept rows", "1 kept rows of crashed calls", "--although crashed")
    a.clean(); open(a.folder + "/db", "wb").write(fine); a.rows("UPDATE _frozen SET computer = ?", admin.resealed(b"FRZN\7" + a.rows("SELECT computer FROM _frozen")[0][0][5:])); os.remove(w.f + "/count"); w.count(); no("a row of a newer form", "may need any program")
    a.clean(); os.remove(w.f + "/count"); w.count(); note = f"{w.store}/{old}.one.names"; at = os.stat(note).st_mtime_ns; good = open(w.f + "/count").read()
    os.rename(note, w.f + "/note"); no("no note", "--although no_note"); os.rename(w.f + "/note", note)
    open(f"{w.store}/{old}.two.names", "w").write("probe\n"); os.utime(f"{w.store}/{old}.two.names", (5, 5)); no("another namespace", "in the namespace two, which is not counted"); os.remove(f"{w.store}/{old}.two.names")
    open(note, "a").write("shop\n"); os.utime(note, ns=(at, at)); no("a kind that was not counted", "its actors shop are not counted"); open(note, "w").write("probe\n"); os.utime(note, ns=(at, at))
    began = json.loads(good.splitlines()[0])["began"]; open(w.f + "/count", "w").write(good.replace(str(began), str(began - 8 * 24 * HOUR))); os.utime(note, (5, 5)); no("an old count", "older than 7 days"); os.utime(note, ns=(at, at)); open(w.f + "/count", "w").write(good)
    w.actor("a9", created=5); no("an actor that was not counted", "1 actors are not counted yet"); del w.actors["a9"]
    open(w.f + "/count", "w").write("\n".join(good.splitlines()[:-1]) + "\n"); no("not complete", "not complete"); open(w.f + "/count", "w").write(good)
    w.serves(OLD_PROGRAM, 5 * 60 * 10**9); no("it ran until just before", "not ten minutes before"); w.serves(OLD_PROGRAM, hours)
    code, out = w.remove()
    if code or w.there() or len(w.aside()) != 1: wrong.append(f"none of that: exit {code}, {out}")
    return wrong


@world
def a_mistake_only_makes_a_call_wait(w):
    # The count is wrong in the worst way: it says zero, and there are two calls. They wait, nothing is lost, and `back` is all it takes.
    wrong = []; old = id_of(OLD_PROGRAM); w.serves(NEW_PROGRAM); w.serves(OLD_PROGRAM, 2 * HOUR); a = w.actor("a1"); w.count(); with_calls(a); before = a.rows("SELECT id, due, computer FROM _frozen"); code, out = w.remove()
    if code or w.there(): wrong.append(f"the mistake was not made: {out}")
    env = dict(image=NEW_PROGRAM, program="everypoint", FROZEN_IMAGES=w.store, RIVET_NAMESPACE="one", WALL_S=1000, **ON)
    for _ in range(3): a.run("wait:1", **env)
    if a.rows("SELECT id, due, computer FROM _frozen") != before or a.recorded() or "refused a saved call: other_build" not in a.err: wrong.append(f"they do not wait: {a.recorded()}, {a.err[-300:]}")
    # In the life of one server: its repeating job finds the program again.
    script = a.folder + "/back"; open(script, "w").write(f"#!/bin/sh\nFROZEN_IMAGES='{w.store}' '{sys.executable}' '{ROOT}/tools/programs.py' back {old} > '{a.folder}/said' 2>&1; echo done\n"); os.chmod(script, 0o755)
    code = a.run(f"input:!{script},pass:100000,_frozen:x,pass:200000,wait:1", **env); said = open(a.folder + "/said").read()
    if code or "is back" not in said or not w.there() or w.aside() or a.rows("SELECT 1 FROM _frozen") or a.recorded() or told(a).count("before") - told(a).count("after"): wrong.append(f"after `back`: exit {code}, {a.err[-600:]} {said}, {told(a)}, {a.recorded()}")
    code, out = w.tool("back", old)
    if code != 1 or "in its place already" not in out: wrong.append(f"back twice: exit {code}, {out}")
    return wrong


@world
def a_server_that_comes_back_brings_its_program(w):
    # A rollback: the old server starts again after its program was moved aside, or is deleted. It has its own file.
    wrong = []; w.serves(OLD_PROGRAM, 2 * HOUR); w.actor("a1"); w.count(); w.remove()
    if w.there(): wrong.append("it was not moved")
    w.serves(OLD_PROGRAM)
    if not w.there(): wrong.append("its program is not back")
    code, out = w.tool("back", id_of(OLD_PROGRAM))
    if code or not w.there() or w.aside(): wrong.append(f"back over it: exit {code}, {out}")
    return wrong


@world
def a_server_starts_while_its_program_is_moved(w):
    # At every request of the tool to the folder a server of the old program starts, or one that ran before it started says so again. Its program is there in the end.
    wrong = []; old = id_of(OLD_PROGRAM); w.actor("a1"); w.serves(NEW_PROGRAM); ways = collections.Counter(); whole = "rename", "listdir", "stat"; real = {n: getattr(os, n) for n in whole}
    for how in ("a start", "a note alone"):
        for k in range(1, 60):
            for n in w.aside(): os.remove(f"{w.store}/{n}")
            w.serves(OLD_PROGRAM, 2 * HOUR); os.path.exists(w.f + "/count") and os.remove(w.f + "/count"); w.count(); at = [0]
            def hook(name):
                def f(*x, **y):
                    at[0] += 1
                    if at[0] == k:
                        [setattr(os, n, r) for n, r in real.items()]
                        if how == "a start": w.serves(OLD_PROGRAM)
                        else: os.utime(f"{w.store}/{old}.one.names")
                        [setattr(os, n, hook(n)) for n in whole]
                    return real[name](*x, **y)
                return f
            [setattr(os, n, hook(n)) for n in whole]
            try: code, out = w.remove()
            finally: [setattr(os, n, r) for n, r in real.items()]
            ways[how, code, w.there()] += 1
            if at[0] < k: break
            if how == "a start" and not w.there(): wrong.append(f"{how} at {k}: exit {code}, the program of a running server is not there")
            if how == "a note alone" and code and not w.there(): wrong.append(f"{how} at {k}: refused, and gone")
    if ways["a start", 1, True] < 10 or ways["a note alone", 1, True] < 10: wrong.append(f"seen: {ways}")
    return wrong


@world
def two_tools_at_once(w):
    wrong = []; old = id_of(OLD_PROGRAM); w.serves(OLD_PROGRAM, 2 * HOUR); w.actor("a1"); w.count(); seen = collections.Counter()
    def run(*argv): return subprocess.Popen([sys.executable, ROOT + "/tools/programs.py", *argv], env=dict(PATH=os.environ["PATH"], **w.vars), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(12):
        ps = [run("remove", old, w.f + "/count") for _ in range(2)]; out = [(p.communicate()[0], p.returncode) for p in ps]; seen[tuple(sorted(c for _, c in out))] += 1
        if sorted(c for _, c in out) != [0, 1] or w.there() or len(w.aside()) != 1 or any("Traceback" in o for o, _ in out): wrong.append(f"{out}")
        ps = [run("back", old) for _ in range(2)]; out = [(p.communicate()[0], p.returncode) for p in ps]
        if sorted(c for _, c in out) != [0, 1] or not w.there() or w.aside() or any("Traceback" in o for o, _ in out): wrong.append(f"back: {out}")
    return wrong


@world
def deleting_takes_a_wait_and_another_count(w):
    wrong = []; old = id_of(OLD_PROGRAM); w.serves(NEW_PROGRAM); w.serves(OLD_PROGRAM, 40 * 24 * HOUR); a = w.actor("a1"); w.count(); d = lambda f="count": w.tool("delete", old, f"{w.f}/{f}")
    def no(name, word, *how):
        code, out = d(*how)
        if code != 1 or word not in out or not (w.aside() or w.there()): wrong.append(f"{name}: exit {code}, {out}")
    no("still in its place", "is not moved aside"); w.remove(); no("at once", "can go from"); (n,) = w.aside(); day = n.split("-")[0] + "-" + str(int(n.split("-")[1]) - 31 * 86400); os.rename(f"{w.store}/{n}", f"{w.store}/{day}"); began = json.loads(open(w.f + "/count").readline())["began"]
    early = began - 32 * 24 * HOUR; open(w.f + "/early", "w").write(open(w.f + "/count").read().replace(str(began), str(early))); no("the count from before", "began before it was moved", "early")
    with_calls(a); w.count("needed"); no("needed again", "2 saved calls need it", "needed"); a.clean(); w.count("late"); code, out = d("late")
    if code or w.aside() or w.there(): wrong.append(f"after all that: exit {code}, {out}")
    code, out = w.tool("back", old)
    if code != 1 or "not here" not in out: wrong.append(f"back: exit {code}, {out}")
    return wrong


if __name__ == "__main__": main()
