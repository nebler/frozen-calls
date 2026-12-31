#!/usr/bin/env python3
"""The rehearsal of a deploy (tools/rehearse) on databases that the real server has left. Needs build.sh, tests/everypoint/build.sh, calls/build.sh,
till.sh and tools/rehearse/build.sh; no engine. Only for a Mac, like the tool.

usage: rehearse.py [versions] [kinds] [quiet] [input] [stop] [limits] [output] [planted]     default: all but planted
  versions  eleven sleeping calls against ten versions: a column added, renamed, dropped, converted once, converted at every start, a table
            moved. Each call has to be judged as written down here, and so has what CANNOT be seen: a column that only means something else
  kinds     calls with a number, planned ones, one that asks another actor; a missing program; seals with the key, without it, with another
  quiet     nothing leaves: no such function is in the program, a listener at the engine's address hears nothing, no file is written
  input     the copy stays as it was, and so does the folder of programs; last writes beside the file; damaged, empty and mixed ones
  stop      Ctrl-C and a stop from outside: the private folder is gone. What a killed run left goes the next time
  limits    a call that waits for ever, one that computes for ever, one that takes too long
  output    --hide-text and the lines without --details show no value and no caller's number; --json says the same as the text; two runs say the same
  planted   the tests again with a mistake put into a copy of the tool, once for each: every one has to be noticed
REHEARSE=folder is the tool (tools/rehearse), JOBS=n planted ones at a time (2)."""
import concurrent.futures, glob, hashlib, json, os, re, shutil, signal, socket, sqlite3, stat, subprocess, sys, tempfile, threading, time
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); TOOL = os.environ.get("REHEARSE") or ROOT + "/tools/rehearse"
sys.path.insert(0, ROOT + "/tools"); import saved as cbor
BIN = os.environ.get("REHEARSE_BIN") or ROOT + "/build/bin/rehearse"; KEY, OTHER = "1b" * 32, "2c" * 32; DAY = 86400000
ACTIONS = "pay careful shout later forever spin chance escape trap look ask".split(); SECRET, NUMBER = "geheimwort", "kundennummer-4711"
SETTINGS = {"FROZEN_MAX_WAIT_MS": str(40 * DAY), "FROZEN_PLANS": "1", "FROZEN_ASKS": "1"}


def elf(v): return f"{ROOT}/build/images/till-{v}.elf"
def clean(): return {k: v for k, v in os.environ.items() if not k.startswith(("FROZEN", "RIVET", "REHEARSE"))}
def args(text, wait=DAY): return cbor.write([{"text": text, "wait_ms": wait}]).hex()
def sql(path, q, *a):
    db = sqlite3.connect(path)
    try: got = db.execute(q, a).fetchall(); db.commit(); return got
    finally: db.close()


class Wrong(Exception): pass
def check(ok, what):
    if not ok: raise Wrong(what)


# --- databases as the server leaves them when it dies ---

def sleeping(path, images, actions=ACTIONS, text=SECRET, **env):
    """Calls without a number, one for each action, that sleep for a day."""
    e = {**clean(), **SETTINGS, "FROZEN_ASKS": "0", "ACTOR": "till", "DURABLE": "1", "DB": path, "LOG": path + ".log", "FROZEN_IMAGES": images, "CALLS": ",".join(f"{a}:0x{args(text)}" for a in actions), **env}
    p = subprocess.run([ROOT + "/build/bin/everypoint", elf("old")], env=e, capture_output=True, text=True, timeout=60)
    os.unlink(path + ".log"); check(sql(path, "SELECT count(*) FROM _frozen") == [(len(actions),)], f"the server left another number of calls: {p.stderr[-300:]}")
    for t in ("_job", "_planned", "_trace", "_engine"): sql(path, f"DROP TABLE IF EXISTS {t}")  # of the stand-in for Rivet
    return path


def numbered(path, images, action="pay", wait=DAY, last=2000, **env):
    """One call with a number of its caller. The server is gone `last` ms after it began."""
    with open(path + ".script", "w") as f: f.write("\t".join(["0", "send", NUMBER, "1", action, args(SECRET, wait)[2:], NUMBER]) + "\n")
    e = {**clean(), **SETTINGS, "FROZEN_KEY": KEY, "ACTOR": "till", "DB": path, "LOG": path + ".log", "HIST": path + ".hist", "SCRIPT": path + ".script", "SERVER": "s", "CLOCK": str(18 * 10**17), "FROZEN_IMAGES": images, "FOR": str(last), "POST": path + ".post", **env}
    p = subprocess.run([ROOT + "/build/bin/calls", elf("old")], env=e, capture_output=True, text=True, timeout=60)
    for x in (".script", ".log", ".hist", ".post"):
        if os.path.exists(path + x): os.unlink(path + x)
    check(sql(path, "SELECT count(*) FROM _calls WHERE state IN (0, 4)") == [(1,)], f"the server left no open call: {p.returncode} {p.stderr[-400:]}")
    for t, in sql(path, "SELECT name FROM sqlite_master WHERE type = 'table' AND (name LIKE '\\_sim%' ESCAPE '\\' OR name IN ('_job', '_planned', '_trace', '_engine'))"): sql(path, f"DROP TABLE {t}")
    return path


class Place:
    """A folder with the programs, and room for databases."""
    def __enter__(self): self.t = tempfile.TemporaryDirectory(); self.path = self.t.name; self.images = self.path + "/images"; self.tmp = self.path + "/tmp"; os.mkdir(self.images); os.mkdir(self.tmp); return self
    def __exit__(self, *_): self.t.cleanup()
    def file(self, name): return f"{self.path}/{name}"

    def start(self, db, version, *more, programs=None, **env):
        new = version if "/" in version else elf(version); env = {k: v for k, v in {**SETTINGS, **env}.items() if v is not None}
        return subprocess.Popen([sys.executable, TOOL + "/rehearse.py", db, programs or self.images, new, *more], env={**clean(), "REHEARSE_BIN": BIN, "TMPDIR": self.tmp, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def text(self, db, version, *more, code=None, **env):
        p = self.start(db, version, *more, **env); out, err = p.communicate(timeout=120)
        check(code is None or p.returncode == code, f"{version}: exit {p.returncode} and not {code}: {out[-600:]} {err[-600:]}"); mine = [x for x in os.listdir(self.tmp) if x.startswith(f"frozen-rehearse-{p.pid}-")]; check(not mine, f"it left {mine}")
        return out if p.returncode != 2 else err

    def data(self, db, version, *more, code=None, **env): return json.loads(self.text(db, version, "--json", *more, code=code, **env))


# --- the tests ---

HIT = ("pay", "careful", "shout", "forever", "trap", "ask")
WANT = {  # version: (exit code, what the migrations do, the verdict for each call that uses accounts.total)
    "same": (0, "fine", "same"), "more": (0, "fine", "same"),
    "add": (1, "worse", "same"),         # (a): the calls do not mind the column. ALTER TABLE itself works only once
    "rename": (1, "worse", "worse"),     # (b)
    "drop": (1, "worse", "worse"),       # (c)
    "cents": (3, "fine", "different"),   # (d) with converted rows: seen
    "silent": (0, "fine", "same"),       # (d) without: NOT seen, and nothing could
    "again": (1, "worse", "different"),
    "move": (1, "fine", "worse"),
    "gone": (0, "fine", "same"),         # a sleeping call does not need its action in the new program
}


def by_action(place, db, version, code=None, **env):
    """Which call is which: its text is its action here."""
    d = place.data(db, version, "--waits", "30", code=code, **env); ids = json.load(open(db + ".who")); return d, {ids[c["call"]]: c for c in d["databases"][0]["calls"]}


def one_by_one(place, name="all"):
    """The same as `sleeping`, and a note which number is which action."""
    path = place.file(name); who = {}
    for a in ACTIONS:
        part = sleeping(f"{place.path}/part", place.images, [a])
        if not who: shutil.copyfile(part, path)
        else:
            for row in sql(part, "SELECT id, due, computer FROM _frozen"): sql(path, "INSERT INTO _frozen VALUES (?, ?, ?)", *row)
        who[str(sql(part, "SELECT id FROM _frozen")[0][0])] = a; os.unlink(part)
    with open(path + ".who", "w") as f: json.dump(who, f)
    return path


def versions():
    with Place() as p:
        db = one_by_one(p); said = {}
        def one(v):
            code, starts, hit = WANT[v]; d, calls = by_action(p, db, v, code, FROZEN_KEY=KEY, FROZEN_UNSEALED="1"); at = d["databases"][0]["starts"]
            check(at["kind"] == starts, f"{v}: its migrations are {at}")
            for a in ACTIONS:
                want = hit if a in HIT else "same"; c = calls[a]; check(c["verdict"] == want, f"{v}: {a} is {c['verdict']} and not {want}: {c['sentence']} {c['differences']}")
            return d, calls
        with concurrent.futures.ThreadPoolExecutor(2) as pool: said = dict(zip(WANT, pool.map(one, WANT)))
        starts = lambda v: said[v][0]["databases"][0]["starts"]["why"]; calls = lambda v: said[v][1]
        check("duplicate column name: note" in starts("add") and "starts once and then never again" in starts("add"), starts("add"))
        for v in ("rename", "drop"): check("no such column: total" in calls(v)["pay"]["sentence"], calls(v)["pay"]["sentence"])
        check("a statement fails now" in [x["what"] for x in calls("rename")["careful"]["differences"]], "a write that fails without a word is not named")
        check("no such table: accounts" in calls("move")["pay"]["sentence"], calls("move")["pay"]["sentence"])
        check("accounts (1 row)" in starts("again"), starts("again"))
        pay = calls("cents")["pay"]; all_ = json.dumps(pay)
        check({"its answer", "the rows it writes in accounts"} <= {x["what"] for x in pay["differences"]} and "10005" in all_ and "105" in all_ and "accounts.total" in " ".join(pay["notes"]), f"cents: {pay}")
        check("its statement 1" in " ".join(pay["notes"]), f"the first statement that hears something else is not named: {pay['notes']}")
        same = calls("same"); check(same["pay"]["today"]["answer"] == same["pay"]["new"]["answer"] == '"cash has 105"', f"{same['pay']}")
        check(same["trap"]["sentence"].startswith("it crashes: division_by_zero") and "today as well" in same["trap"]["sentence"], same["trap"]["sentence"])
        check(same["chance"]["today"]["answer"] == same["chance"]["new"]["answer"], "random numbers are others in the second run")
        check("asks another actor (till.pay)" in same["ask"]["sentence"] or "not offered" in same["ask"]["sentence"] or "not_offered" in same["ask"]["sentence"], same["ask"]["sentence"])
    return "11 calls against 10 versions, each judged as it should be"


def kinds():
    with Place() as p:
        key = {"FROZEN_KEY": KEY}; call = lambda db, v, *a, **e: p.data(db, v, *a, **{**key, **e})["databases"][0]["calls"][0]
        pay = numbered(p.file("pay"), p.images); one = call(pay, "same", code=0)
        check(one["table"] == "_calls" and one["new"]["answer"] == '"cash has 105"' and one["program"] == name_of(p), f"a call with a number: {one}")
        check(call(pay, "rename", code=1)["verdict"] == "worse", "a call with a number is not worse after a rename")
        check(call(pay, "cents", code=3)["verdict"] == "different", "a call with a number is not different after a conversion")
        ask = numbered(p.file("ask"), p.images, "ask"); one = call(ask, "same"); check("asks another actor (till.pay)" in one["sentence"] and one["new"]["how"] == "asks" and one["verdict"] == "not tried", f"a call that asks is not known to be the same: {one}"); call(ask, "same", code=3)
        one = call(ask, "cents", code=3); check([x["what"] for x in one["differences"]] == ["what it asks"], f"a question with another value: {one}")
        one = call(ask, "same", FROZEN_ASKS="0"); check(any("FROZEN_ASKS" in n for n in one["notes"]), f"a setting that is missing is not named: {one}")
        asking = numbered(p.file("asking"), p.images, "ask", 200, 20000); one = call(asking, "same", code=3); check(one["new"]["how"] == "asks", f"a call that has asked already: {one}")
        # One that plans another, and the planned one itself: that starts in the new program
        plan = numbered(p.file("plan"), p.images, "later"); one = p.data(plan, "same", code=0, **key)["databases"][0]["calls"]; check(len(one) == 1 and one[0]["new"]["answer"] == '"planned"', f"a call that plans: {one}")
        text = p.text(plan, "same", "--details", **key); check("its answer" in text, text)
        planned = numbered(p.file("planned"), p.images, "later", 200, 20000); one = call(planned, "same", code=3); check(one["planned"] and one["new"]["answer"] == '"cash has 105"' and [x["what"] for x in one["differences"]] == ["the rows it writes in log"], f"a planned call starts in the new program, which writes other words: {one}")
        check(call(planned, "more", code=0)["verdict"] == "same", "a planned call that is the same in the new program")
        check(call(planned, "gone", code=1)["verdict"] == "worse", "a planned call whose action is gone in the new program")
        check(call(planned, "rename", code=None)["new"]["answer"] == '"cash has 105"', "a planned call starts in the new program, which knows the new name")
        empty = p.file("none"); os.mkdir(empty)
        one = call(planned, "more", code=3, programs=empty); check(one["verdict"] == "not tried" and one["today"] is None, f"a planned call without its old program: {one}")
        one = call(planned, "gone", code=1, programs=empty); check(one["verdict"] == "worse", f"a planned call that fails, without its old program: {one}")
        one = call(pay, "same", code=3, programs=empty); check(one["verdict"] == "not tried" and name_of(p) in one["sentence"] and "is not in" in one["sentence"], f"a missing program: {one}")
        bad = p.file("bad"); shutil.copytree(p.images, bad); f = f"{bad}/{name_of(p)}.image"; b = bytearray(open(f, "rb").read()); b[5000] ^= 1; open(f, "wb").write(b)
        one = call(pay, "same", code=3, programs=bad); check(one["verdict"] == "not tried", f"a damaged program: {one}")
        # Seals
        for more, word in (({"FROZEN_KEY": None}, "FROZEN_KEY is not set"), ({"FROZEN_KEY": OTHER}, "none of the keys"),):
            one = call(pay, "same", code=3, **more); check(one["verdict"] == "not tried" and word in one["sentence"], f"without the right key: {one}")
        check(call(pay, "same", code=0, FROZEN_KEY=OTHER + "," + KEY)["verdict"] == "same", "the second key counts too")
        sealed = sleeping(p.file("sealed"), p.images, ["pay"], FROZEN_KEY=KEY); check(call(sealed, "same", code=0)["verdict"] == "same" and call(sealed, "same", code=3, FROZEN_KEY=None)["verdict"] == "not tried", "a sealed row")
        open_ = sleeping(p.file("open"), p.images, ["pay"]); check(call(open_, "same", code=3)["verdict"] == "not tried" and call(open_, "same", code=0, FROZEN_UNSEALED="1")["verdict"] == "same", "a row without a seal beside a key")
        sql(sealed, "UPDATE _frozen SET computer = CAST(substr(computer, 1, 300) || X'01' || substr(computer, 302) AS BLOB)"); one = call(sealed, "same", code=3); check("changed or damaged" in one["sentence"], f"a changed row: {one}")
        check("no actor 'nobody'" in p.text(pay, "same", "--actor", "nobody", code=2, **key), "an actor that the new program does not have")
        check("say with --actor" in p.text(pay, ROOT + "/build/images/calls.elf", code=2, **key), "a program with several actors")
        stored = f"{p.images}/{name_of(p)}.image"; check(call(pay, stored, code=0)["verdict"] == "same", "a new program as a stored image")
    return "calls with a number, planned, asking, sealed, without a program"


def name_of(p): return re.sub(r"\.image$", "", sorted(os.listdir(p.images))[0])


def build(standin, out, keep):
    """The stand-in from another source. keep: a folder for the server's part, which is the same each time."""
    subprocess.run([ROOT + "/tools/rehearse/build.sh"], env={**clean(), "KEEP": keep, "STANDIN": standin, "OUT": out}, check=True, capture_output=True)


# What the second lock is for: code that calls the engine and writes a file when a question goes out.
REACH = """went_out = 1;
    { extern int socket(int, int, int), connect(int, const void *, unsigned);
      struct { unsigned char len, family; unsigned short port; unsigned addr; char zero[8]; } to = {16, 2, 0, 0x0100007f};
      int port = atoi(strrchr(getenv("OWNER_PORT"), ':') + 1); to.port = port >> 8 | (port & 255) << 8;
      connect(socket(2, 1, 0), &to, 16); FILE *f = fopen(getenv("OWNER_FILE"), "w"); if (f) fclose(f); }
"""
SANDBOX = 'must(!sandbox_init(rules, 0, &why), why ? why : "no sandbox");'
FORBIDDEN = "socket connect bind listen accept send sendto sendmsg recv getaddrinfo fork vfork execv execve execvp execl execlp posix_spawn posix_spawnp popen system dlopen kill".split()


def quiet():
    names = {l.split()[-1].lstrip("_").split("$")[0] for l in subprocess.run(["nm", "-u", BIN], capture_output=True, text=True, check=True).stdout.splitlines()}
    check("hv_vcpu_run" in names, "nm does not show what the program uses"); check(not names & set(FORBIDDEN), f"the program can reach out: {names & set(FORBIDDEN)}")
    heard = []; s = socket.create_server(("127.0.0.1", 0)); s.settimeout(0.2); over = threading.Event()
    def listen():
        while not over.is_set():
            try: c, _ = s.accept(); heard.append(c); c.close()
            except OSError: pass
    t = threading.Thread(target=listen); t.start()
    try:
        with Place() as p:
            out = {"RIVET_ENDPOINT": f"http://127.0.0.1:{s.getsockname()[1]}", "FROZEN_KEY": KEY, "FROZEN_UNSEALED": "1"}
            ask = numbered(p.file("ask"), p.images, "ask"); shout = sleeping(p.file("shout"), p.images, ["shout", "later"])
            check(p.data(ask, "same", code=3, **out)["databases"][0]["calls"][0]["new"]["how"] == "asks", "it does not come to the question"); time.sleep(0.5); check(not heard, "somebody was called")
            text = p.text(shout, "cents", "--details", **out); check("the events it would send" in text and "paid" in text, f"the event is not written down: {text}"); check(not heard, "somebody was called")
            esc = sleeping(p.file("esc"), p.images, ["escape"], p.file("reached")); before = sorted(os.listdir(p.path))
            one = p.data(esc, "same", code=0, **out)["databases"][0]["calls"][0]; check(one["new"]["answer"] == '"internal_error internal_error"', f"a file beside the database: {one}")
            check(sorted(os.listdir(p.path)) == before, f"a file was written: {sorted(os.listdir(p.path))}")
            why = p.data(esc, "reach", code=1, **out)["databases"][0]["starts"]["why"]; check("not authorized" in why, f"a migration that opens a file: {why}")
            # The second lock, and whether this test would hear anything at all
            source = open(TOOL + "/standin.c").read(); reached = p.file("reached"); keep = os.environ.get("REHEARSE_KEEP") or p.file("server")
            for name, text in (("locked", source), ("open", source.replace(SANDBOX, ""))):
                with open(p.file(name + ".c"), "w") as f: f.write(text.replace("went_out = 1;\n", REACH, 1).replace('getenv("OWNER_PORT")', f'"http://127.0.0.1:{s.getsockname()[1]}"').replace('getenv("OWNER_FILE")', f'"{reached}"'))
                build(p.file(name + ".c"), p.file(name), keep); p.data(ask, "same", REHEARSE_BIN=p.file(name), **out); time.sleep(0.5)
                if name == "locked": check(not heard and not os.path.exists(reached), "code that reaches out is not stopped by the system")
                else: check(heard and os.path.exists(reached), "without the sandbox the listener should have heard something: this test shows nothing")
    finally: over.set(); t.join(); s.close()
    return "no function for it, no connection, no file; and the system stops code that tries"


def state(folder): return {os.path.join(f, n): (hashlib.sha256(open(os.path.join(f, n), "rb").read()).hexdigest(), os.stat(os.path.join(f, n)).st_mtime_ns) for f, _, names in os.walk(folder) for n in names}


def input_():
    with Place() as p:
        folder = p.file("copies"); os.mkdir(folder); a = sleeping(folder + "/a", p.images, ["pay", "shout"]); shutil.copyfile(a, folder + "/b"); open(folder + "/notes.txt", "w").write("hello")
        # Its last writes are still beside it: a checkpoint has not come yet
        w = folder + "/w"; shutil.copyfile(a, p.file("w")); db = sqlite3.connect(p.file("w")); db.execute("PRAGMA journal_mode = WAL"); db.execute("PRAGMA wal_autocheckpoint = 0"); db.execute("UPDATE accounts SET total = 700"); db.commit(); shutil.copyfile(p.file("w"), w); shutil.copyfile(p.file("w-wal"), w + "-wal"); db.close()
        old = state(folder), state(p.images); d = p.data(folder, "cents", code=3); check((state(folder), state(p.images)) == old, "a copy or the folder of programs was changed")
        check([os.path.basename(x["file"]) for x in d["databases"]] == ["a", "b", "w"] and d["other_files"] == 1 and all(len(x["calls"]) == 2 for x in d["databases"]), f"another list of databases: {d}")
        check('"cash has 705"' in json.dumps(p.data(w, "same", code=0), ensure_ascii=False).replace('\\"', '"'), "the last writes beside the file are not seen")
        cut = p.file("cut"); open(cut, "wb").write(open(a, "rb").read()[:9000]); check("cut off" in p.data(cut, "same", code=3)["databases"][0]["refused"], "a file that is cut off")
        none = p.file("none"); sql(none, "CREATE TABLE t (x)"); d = p.data(none, "same", code=0); check(d["databases"][0]["calls"] == [] and d["databases"][0]["starts"]["fine"], f"an actor without saved calls: {d}")
        d = p.data(none, "rename", code=1); check(d["databases"][0]["starts"]["kind"] == "worse", "migrations that fail on an actor without saved calls")
        sql(none, "CREATE TABLE accounts (other)"); d = p.data(none, "same", code=1); check("cannot start any more" in d["databases"][0]["starts"]["why"], f"an actor that cannot start: {d}")
        broken = p.file("broken"); shutil.copyfile(a, broken); sql(broken, "ALTER TABLE accounts RENAME TO elsewhere"); sql(broken, "CREATE TABLE accounts (name)"); d = p.data(broken, "same", code=1)
        check({c["verdict"] for c in d["databases"][0]["calls"]} == {"worse"} and "cannot start" in d["databases"][0]["calls"][0]["sentence"], f"calls of an actor that cannot start: {d}")
        two = p.file("two"); shutil.copyfile(a, two)
        for row in sql(sleeping(p.file("x"), p.images, ["pay"], ACTOR_ID="another"), "SELECT id, due, computer FROM _frozen"): sql(two, "INSERT INTO _frozen VALUES (?, ?, ?)", *row)
        check("more than one actor" in p.data(two, "same", code=0)["databases"][0]["note"], "a copy with calls of two actors")
        for bad, word in ((p.file("nothing"), "there is no database"), (p.file("images"), "no SQLite database")): check(word in p.text(bad, "same", code=2), f"{bad} is not refused")
        named = p.file("a1.db"); shutil.copyfile(sleeping(p.file("look"), p.images, ["look"]), named); check('a1 till' in json.dumps(p.data(named, "same", code=0)), "a file with the name of its actor")
    return "the copy stays as it is; last writes, cut off, empty, mixed"


def folders(p): return glob.glob(p.tmp + "/frozen-rehearse-*")


def stop():
    with Place() as p:
        db = sleeping(p.file("db"), p.images, ["spin"]); many = p.file("many"); os.mkdir(many)
        for i in range(40): shutil.copyfile(db, f"{many}/{i}")
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            q = p.start(many, "same", "--seconds", "50", FROZEN_CPU_MS="45000"); end = time.time() + 20
            while time.time() < end and not (folders(p) and any(f.endswith(".db") for f in os.listdir(folders(p)[0]))): time.sleep(0.02)
            check(folders(p), "no private folder was seen"); f = folders(p)[0]; check(stat.S_IMODE(os.stat(f).st_mode) == 0o700, "others can read the private folder")
            check(all(not stat.S_IMODE(os.stat(os.path.join(f, x)).st_mode) & 0o77 for x in os.listdir(f)), "others can read the copies"); time.sleep(0.4); mine = children(q.pid); check(mine, "nothing runs yet")
            q.send_signal(s)
            try: out, err = q.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                for c in mine: os.kill(c, signal.SIGKILL)
                q.kill(); q.communicate(); raise Wrong(f"20 s after {s.name} it still runs") from None
            check(q.returncode == 2 and "stopped" in err and "Traceback" not in err, f"after a stop: {q.returncode} {err[-500:]}")
            check(not os.listdir(p.tmp), f"copies were left after {s.name}: {os.listdir(p.tmp)}"); check(not [c for c in mine if runs(c)], "a run goes on after the stop")
        q = p.start(many, "same", FROZEN_CPU_MS="20000", **{})
        while not folders(p): time.sleep(0.02)
        time.sleep(0.5); q.kill(); q.communicate(); check(folders(p), "a killed run cannot clean up"); stranger = p.tmp + "/frozen-rehearse-notes"; os.mkdir(stranger)
        q = p.start(db, "same"); q.communicate(timeout=60); check(os.listdir(p.tmp) == ["frozen-rehearse-notes"], f"what a killed run left is still there, or more is gone: {os.listdir(p.tmp)}")
    return "Ctrl-C, TERM, HUP and KILL"


def children(pid): return [int(x) for x in subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()]
def runs(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False


def limits():
    with Place() as p:
        call = lambda db, *a, **e: p.data(db, "same", *a, **e)["databases"][0]["calls"][0]
        ever = sleeping(p.file("ever"), p.images, ["forever"]); one = call(ever, "--waits", "7", code=0); check(one["new"]["how"] == "rounds" and "after 7 waits" in one["sentence"], f"a call that waits for ever: {one}"); check("after 7 waits" in p.text(ever, "same", "--waits", "7", code=0), "that a call was not followed to its end is not said")
        spin = sleeping(p.file("spin"), p.images, ["spin"]); one = call(spin, code=0); check("used up its computing time" in one["sentence"] and "today as well" in one["sentence"], f"a call that computes for ever: {one}")
        t = time.time(); one = call(spin, "--seconds", "1", code=3, FROZEN_CPU_MS="50000"); check(one["verdict"] == "not tried" and "too long" in one["sentence"] and time.time() - t < 20, f"a run that takes too long: {one}")
        late = sleeping(p.file("late"), p.images, ["pay"]); one = call(late, code=0); check(one["new"]["answer"] == '"cash has 105"', "a day is jumped over")
        forever = sleeping(p.file("short"), p.images, ["forever"]); one = call(forever, FROZEN_MAX_WAIT_MS=None); check(any("FROZEN_MAX_WAIT_MS" in n for n in one["notes"]), f"a setting that differs is not named: {one}")
    return "waits, computing, time"


def output():
    with Place() as p:
        a = sleeping(p.file("a"), p.images, ["pay", "careful", "shout", "ask"]); n = numbered(p.file("n"), p.images); key = {"FROZEN_KEY": KEY, "FROZEN_UNSEALED": "1"}
        for v in ("same", "rename", "cents"):
            for db in (a, n):
                for more in ((), ("--hide-text", "--details"), ("--hide-text", "--json")):
                    text = p.text(db, v, "--all", *more, **key); check(SECRET not in text, f"a text of the actor is shown with {more or 'no option'}: {text}"); check(NUMBER not in text, "a caller's number is shown")
                check(NUMBER not in p.text(db, v, "--details", **key), "a caller's number is shown with --details")
        check(SECRET in p.text(a, "cents", "--details", **key) + p.text(a, "cents", "--json", **key) or "cash has" in p.text(a, "cents", "--details", **key), "--details shows no values")
        text, d = p.text(a, "rename", "--all", **key), p.data(a, "rename", **key); check(d["exit"] == 1 and text.startswith("SOMETHING GETS WORSE"), text)
        check("4 sleeping calls of till in 1 database: 0 the same, 4 worse" in text and d["totals"]["worse"] == 4, text)
        for t in (text, p.text(a, "same", **key)): check("not covered" in t and "means something else" in t, "it does not say what it does not cover")
        check(p.text(a, "same", **key).startswith("Nothing changed."), "the summary of a harmless version")
        both = [p.data(p_, "cents", **key) for p_ in (a, a)]; check(both[0] == both[1], "two runs say something else")
    return "no values unless asked for, the same twice"


# --- mistakes that are put into a copy of the tool ---

PLANTED = [  # (which test, file, what is replaced, by what)
    ("kinds", "rehearse.py", 'if new.how == "asks": return', 'if False: return'),
    ("limits", "rehearse.py", 'and v.runs["new"].how != "rounds"', ''),
    ("versions", "rehearse.py", 'if fails: return Verdict(call, WORSE,', 'if False: return Verdict(call, WORSE,'),
    ("versions", "rehearse.py", 'self.run(self.new, db, MODE="twice", **images)', 'self.run(self.new, db, MODE="new", CALL="id:1", **images)'),
    ("versions", "standin.c", 'if (pass == 2) {', 'if (pass == 1) {\n        before = in_memory(db);'),
    ("versions", "rehearse.py", 'if sets[0] == sets[1] and counts[0] == counts[1]:', 'if True:'),
    ("versions", "standin.c", 'chance = sql_chance = 1;', 'chance = sql_chance = time(0) * getpid();'),
    ("versions", "standin.c", '"PRAGMA foreign_keys = ON; ', '"CREATE TABLE extra (x); DROP TABLE IF EXISTS accounts; PRAGMA foreign_keys = ON; '),
    ("versions", "standin.c", 'if (!strcmp(mode, "old"))', 'if (0)'),
    ("versions", "rehearse.py", 'columns = [c for c in a["columns"] if c in b["columns"]]', 'pass; found = None if a["columns"] == b["columns"] else out.append(("columns", []))'),
    ("kinds", "rehearse.py", 'v["state"] == 4', 'False'),
    ("kinds", "rehearse.py", 'if not there and not c.planned: return', 'if False: return'),
    ("kinds", "rehearse.py", 'except Refused as e: self.why = re.sub', 'except Refused as e: self.owner, self.image = b"0" * 32, "0" * 16; re.sub'),
    ("kinds", "standin.c", 'say_sum("sum", r.p + r.at, r.n - r.at), said();', 'said();'),
    ("kinds", "standin.c", 'went_out = 1;\n', ''),
    ("quiet", "standin.c", 'if (what == SQLITE_ATTACH && (!a || *a))\n        return SQLITE_DENY;', ''),
    ("quiet", "standin.c", 'went_out = 1;\n', 'went_out = 1;\n    { extern int socket(int, int, int); socket(2, 1, 0); }\n'),
    ("quiet", "standin.c", 'must(!sandbox_init(rules, 0, &why), why ? why : "no sandbox");', 'if (0) sandbox_init(rules, 0, &why);'),
    ("input", "rehearse.py", 'for x in ("-wal", "-journal"):\n        if os.path.exists(path + x): shutil', 'for x in ():\n        if os.path.exists(path + x): shutil'),
    ("input", "rehearse.py", 'db = f"{self.room.path}/{n}.db"; copy(path, db)', 'db = path; copy(path, f"{self.room.path}/{n}.db"); sqlite3.connect(db).execute("VACUUM")'),
    ("input", "rehearse.py", 'images = f"{self.room.path}/images"; got', 'images = self.a.programs; got'),
    ("stop", "rehearse.py", 'shutil.rmtree(self.path, ignore_errors=True)\n', 'pass\n'),
    ("stop", "rehearse.py", 'for p in self.running: p.kill()', 'pass'),
    ("stop", "rehearse.py", 'os.umask(0o077)', 'os.umask(0o022)'),
    ("stop", "rehearse.py", 'and not alive(int(pid[1]))', 'and False'),
    ("limits", "standin.c", 'enough |= waits > rounds;', ''),
    ("limits", "rehearse.py", 'except subprocess.TimeoutExpired: p.kill(); p.communicate(); return None', 'except subprocess.TimeoutExpired: out, err = p.communicate()'),
    ("output", "rehearse.py", 'if hide: return f"({n} bytes)"', ''),
    ("output", "rehearse.py", '"numbered " + hashlib.sha256(number).hexdigest()[:12]', '"numbered " + name'),
]


def planted():
    with tempfile.TemporaryDirectory(dir=ROOT + "/build") as top:
        server = top + "/server"; build(ROOT + "/tools/rehearse/standin.c", top + "/first", server)
        def one(i):
            test, file, a, b = PLANTED[i]; f = f"{top}/{i}"; os.makedirs(f + "/tools"); shutil.copytree(ROOT + "/tools/rehearse", f + "/tools/rehearse"); os.symlink(ROOT + "/tests", f + "/tests")
            for x in ("inside", "saved.py"): os.symlink(f"{ROOT}/tools/{x}", f"{f}/tools/{x}")
            path = f"{f}/tools/rehearse/{file}"; s = open(path).read(); check(s.count(a) == 1, f"the place for this mistake is not there once: {a!r}"); open(path, "w").write(s.replace(a, b)); bin_ = BIN
            if file == "standin.c": bin_ = f + "/rehearse"; build(path, bin_, server)
            p = subprocess.run([sys.executable, os.path.abspath(__file__), test], env={**os.environ, "REHEARSE": f + "/tools/rehearse", "REHEARSE_BIN": bin_, "REHEARSE_KEEP": server}, capture_output=True, text=True, timeout=300)
            said = next((l for l in p.stdout.splitlines() if l.startswith("WRONG")), ""); said = said or (p.stdout + p.stderr).strip()[-150:]; return p.returncode == 1 and said.startswith("WRONG"), f"{test}: {b.strip()[:70] or 'left out: ' + a.strip()[:60]!r}: {said[:150]}"
        only = [int(x) for x in os.environ.get("ONLY", "").split(",") if x] or range(len(PLANTED))
        with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", "2"))) as pool: got = list(pool.map(one, only))
    for i, (ok, said) in zip(only, got): print(f"  {'noticed' if ok else 'NOT NOTICED'} {i} {said}")
    check(all(ok for ok, _ in got), f"{sum(not ok for ok, _ in got)} mistakes were not noticed"); return f"{len(got)} mistakes, all noticed"


TESTS = {"versions": versions, "kinds": kinds, "quiet": quiet, "input": input_, "stop": stop, "limits": limits, "output": output, "planted": planted}
if __name__ == "__main__":
    chosen = sys.argv[1:] or [t for t in TESTS if t != "planted"]; bad = 0
    if set(chosen) - set(TESTS): sys.exit(__doc__)
    for t in chosen:
        began = time.time()
        try: print(f"ok     {t}: {TESTS[t]()} ({time.time() - began:.1f} s)", flush=True)
        except (Wrong, subprocess.TimeoutExpired) as e: bad = 1; print(f"WRONG  {t}: {e}", flush=True)
    sys.exit(bad)
