#!/usr/bin/env python3
"""Tries a new version on copies of real actors, before it is deployed: does every sleeping call still end as it would today?

usage: rehearse.py DATABASE PROGRAMS NEW [--actor NAME] [--details] [--all] [--hide-text] [--json] [--waits N] [--seconds N] [--jobs N]

DATABASE     a COPY of an actor's SQLite file, or a folder of them. It is only read
PROGRAMS     the folder with the programs of all builds (FROZEN_IMAGES)
NEW          the new program: build/images/NAME.elf, with its .map beside it, or a NUMBER.image
--actor      which actor of the new program these databases belong to, if it has more than one
--details    what each call answered and wrote, and what is different, with the values
--all        a line for each call, also for those where nothing changed
--hide-text  no texts and bytes of the actor in the output, only how long they are
--json       the same for a program
--waits      how many waits of a call are followed (1000)          --seconds  how long one run may take (60)
--jobs       how many runs at a time (2)

Every sleeping call gets two copies of its database: one that the new version has migrated, and one that it has not. In both it goes on
in its old program until it ends, and time jumps. Nothing leaves: events, planned calls and questions to other actors are only written down.
Set FROZEN_KEY and the other FROZEN_ settings as your servers have them.

Exit code: 0 nothing changed. 1 something got worse. 3 nothing got worse, but a person has to look: something is different, or could not be
tried. 2 the command could not do its work. README.md beside this file says what a green result means."""
import argparse, collections, concurrent.futures, glob, hashlib, json, os, re, shutil, signal, sqlite3, struct, subprocess, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(ROOT, "tools", "inside"), os.path.join(ROOT, "tools")]
import inside, saved as rows  # tools/inside/saved.py: judges a row and reads it
from program import Refused
import importlib.util
_spec = importlib.util.spec_from_file_location("listing", os.path.join(ROOT, "tools", "saved.py")); listing = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(listing)

STANDIN = os.environ.get("REHEARSE_BIN", os.path.join(ROOT, "build", "bin", "rehearse")); MARK = "frozen-rehearse-"
# What of the server's settings changes how a call goes on. Everything else is set here, so that both runs are the same.
SETTINGS = ("FROZEN_KEY", "FROZEN_UNSEALED", "FROZEN_CPU_MS", "FROZEN_MAX_WAIT_MS", "FROZEN_PLANS", "FROZEN_ASKS", "FROZEN_ASK_MS", "FROZEN_EFFECTS")
SAME, WORSE, DIFFERENT, UNTRIED = "same", "worse", "different", "not tried"
COVERS = ("This covers these copies as they were when they were made. Calls and rows that came later, and actors that are not here, are not covered. "
          "Nor is a column that means something else from now on while its values stay as they are: nothing in a database shows that.")


# --- the private folder ---

class Room:
    """A folder that only its owner can read, with everything that is copied. It goes when the command ends, also after Ctrl-C."""
    def __init__(self):
        for old in glob.glob(os.path.join(tempfile.gettempdir(), MARK + "*")):  # of a run that was killed: it could not clean up
            pid = re.match(rf"{MARK}(\d+)-", os.path.basename(old))
            if pid and not os.path.islink(old) and os.path.isdir(old) and os.stat(old).st_uid == os.getuid() and not alive(int(pid[1])): shutil.rmtree(old, ignore_errors=True)
        self.lock, self.running, self.over = threading.Lock(), set(), False
        self.path = tempfile.mkdtemp(prefix=f"{MARK}{os.getpid()}-"); os.makedirs(self.path + "/images")

    def close(self):
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP): signal.signal(s, signal.SIG_IGN)
        with self.lock:
            self.over = True
            for p in self.running: p.kill()
        for p in list(self.running): p.wait()
        shutil.rmtree(self.path, ignore_errors=True)
        if os.path.exists(self.path): print(f"rehearse.py: {self.path} could not be removed. It holds copies of your data", file=sys.stderr)

    def start(self, args, env, seconds):
        """Runs the stand-in. (what it said, what the server said, its exit code), or None if it took too long."""
        with self.lock:
            if self.over: raise Refused("stopped")
            p = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.path); self.running.add(p)
        try: out, err = p.communicate(timeout=seconds)
        except subprocess.TimeoutExpired: p.kill(); p.communicate(); return None
        finally:
            with self.lock: self.running.discard(p)
        return out.decode("utf8", "replace"), err.decode("utf8", "replace"), p.returncode


def alive(pid):
    try: os.kill(pid, 0); return True
    except ProcessLookupError: return False
    except PermissionError: return True


# --- what goes in ---

def program(path, room, name):
    """A program as the server starts it: NAME.elf with its .map. A NUMBER.image holds both."""
    to = f"{room.path}/{name}.elf"
    if not os.path.isfile(path): raise Refused(f"there is no program {path}")
    with open(path, "rb") as f: b = f.read()
    if path.endswith(".image"):
        if len(b) < 72 or b[:8] != b"FRNZIMG1" or struct.unpack_from("<Q", b, 32)[0] != len(b) - 72 or hashlib.sha256(b[:-32]).digest() != b[-32:]: raise Refused(f"{path} is no stored program, or it is damaged")
        low, rw, end = struct.unpack_from("<3Q", b, 8); lines, b = f"{low:x} {rw:x} {end:x}\n", b[40:-32]
    else:
        if not os.path.isfile(path + ".map"): raise Refused(f"{path}.map is missing: build.sh writes it beside the program")
        with open(path + ".map") as f: lines = f.read()
    if b[:4] != b"\x7fELF": raise Refused(f"{path} is no program")
    with open(to, "wb") as f: f.write(b)
    with open(to + ".map", "w") as f: f.write(lines)
    return to


def databases(path):
    if os.path.isfile(path): return [path], 0
    if not os.path.isdir(path): raise Refused(f"there is no database and no folder {path}")
    found, others = [], 0
    for folder, _, files in sorted(os.walk(path)):
        for f in sorted(files):
            if f.endswith(("-wal", "-journal", "-shm")): continue
            p = os.path.join(folder, f)
            with open(p, "rb") as o: head = o.read(16)
            if head == b"SQLite format 3\0": found.append(p)
            else: others += 1
    if not found: raise Refused(f"there is no SQLite database in {path}")
    return found, others


def copy(path, to):
    """One file with everything in it that was committed: what is still in a file beside the database is brought in, in the copy only."""
    shutil.copyfile(path, to)
    for x in ("-wal", "-journal"):
        if os.path.exists(path + x): shutil.copyfile(path + x, to + x)
    try:
        db = sqlite3.connect(to)
        try: db.execute("SELECT count(*) FROM sqlite_master").fetchone(); db.execute("PRAGMA journal_mode = DELETE").fetchone()
        finally: db.close()
    except sqlite3.Error as e: raise Refused(f"the database is damaged or cut off: {e}")


class Call:
    """One call that sleeps in this copy."""
    def __init__(self, table, name, values, secrets, unsealed):
        self.table = table; self.why, self.owner, self.image, self.begins = "", None, None, 0; self.planned = False; self.name = name
        if table == "_calls":  # its number is a secret of its caller: shown as in the server's log
            number = name.encode("utf8", "surrogateescape"); self.name = "numbered " + hashlib.sha256(number).hexdigest()[:12]; self.what = "number:" + number.hex()
        else: self.what = f"id:{name}"
        try:
            if table == "_calls":
                one = rows.Line(values, secrets, unsealed); v = one.v; self.planned = v["state"] == 4; self.image = v["build"]; self.owner = v["owner"]
                self.due = v["due"]; self.begins = max(v["accepted"], v["saved"])
            else: one = rows.Row(values[2], values[0], values[1], secrets, unsealed); self.owner, self.image, self.due, self.begins = one.space + one.actor, f"{one.image:016x}", one.due, one.clock_at
        except Refused as e: self.why = re.sub(r",? or say --unverified.*|: say --unverified.*", "", str(e))


def sleeping(path, secrets, unsealed):
    with inside.database(path) as db: return [Call(t, n, v, secrets, unsealed) for t, n, v in inside.lines(db) if t == "_frozen" or t == "_calls" and v[3] not in (1, 2, 3)]


# --- one run ---

def text(h): return bytes.fromhex(h).decode("utf8", "replace")


class Run:
    """What one call did in one copy."""
    def __init__(self, got, waits):
        self.how, self.log, self.end = "timeout", "", {}; self.lines = collections.defaultdict(list); self.waits = waits
        if got is None: return
        out, self.log, code = got
        for l in out.splitlines():
            x = json.loads(l) if l.endswith("}") else {}; self.lines[x.get("k")].append(x)
        self.end = (self.lines["end"] or [{}])[-1]; self.how = self.end.get("how", "no_actor" if code == 4 else "broken"); self.code = code
        if self.lines["broken"]: self.how = "broken"
        self.rows = {text(x["table"]): x for x in self.lines["rows"]}

    def tried(self): return self.how not in ("timeout", "broken", "not_started", "no_actor")

    def fine(self): return self.how == "ended" and self.end.get("state") == 1 or self.how in ("asks", "rounds")

    def refused(self): return [(text(x.get("sql", "")), text(x["group"]) + "." + text(x["code"]), text(x["sqlite"])) for x in self.lines["refused"]]

    def error(self): return ((text(self.end["group"]) + ".") if "group" in self.end else "") + text(self.end["code"]) if "code" in self.end else None

    def said(self, hide=False):
        """How it went, in one sentence without values."""
        e = self.end
        if self.how == "ended" and e.get("state") == 1: return "it ends with an answer" + (f", after {count(e['waits'], 'more wait')}" if e["waits"] else "")
        if self.how == "ended" and self.error():
            last = [s for _, _, s in self.refused() if s][-1:]; why = self.error()
            if "trap" in e and e["trap"] and not hide: return f"it crashes: {plain(text(e['trap']))[:200]}"
            if why == "core.internal_error" and last: return f"it fails: {why}, because SQLite says: {sqlite_words(last[0], hide)}"
            return f"it fails: {why}" + ("" if hide or not e.get("message") else f" ({plain(text(e['message']))[:200]})")
        if self.how == "ended": return "it ends without an outcome"
        if self.how == "asks": return f"it asks another actor ({asked(self.lines['ask'][-1:], hide)}). Nobody was asked, so what comes after that is not known"
        if self.how == "rounds": return f"it waits again and again: after {self.waits} waits, {span(e['passed_ns'])} from now, nobody looked on"
        if self.how == "start_failed": return "it never goes on, because the actor cannot start"
        if self.how == "timeout": return "it took too long to be followed to an end (--seconds)"
        if self.how == "gave_up": return "the server gave up on this actor: " + self.last()
        if self.how == "stuck": return "it stands still: it waits for something that never comes"
        return "it did not go on: " + self.last()

    def last(self):
        said = [l[5:] for l in self.log.splitlines() if re.match(r"one: (refused|saved call|the image|the storage|a computer|the actor)", l)] or [l for l in self.log.splitlines() if l.startswith("rehearse:")]
        return plain(said[-1]) if said else f"the stand-in ended with {self.code}"


def count(n, what): return f"{n} {what}" + ("" if n == 1 else "s")


def span(ns):
    s = ns / 1e9
    for size, name in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if s >= 2 * size: return f"{s / size:.0f} {name}"
    return f"{s:.0f} seconds"


def plain(s): return inside.plain(s)


def sqlite_words(s, hide): return re.sub(r'"[^"]*"|\'[^\']*\'', "(hidden)", plain(s)) if hide else plain(s)


def asked(x, hide):
    """The name and the action of a request (calls/other.h). The key can be a value."""
    if not x: return "?"
    b = bytes.fromhex(x[0]["bytes"]); at = 0; out = []
    def one():
        nonlocal at; n, = struct.unpack_from("<Q", b, at); at += 8 + n; return b[at - n:at].decode("utf8", "replace")
    def number(): nonlocal at; at += 8; return struct.unpack_from("<Q", b, at - 8)[0]
    try: name = one(); [one() for _ in range(number())]; one(); number(); return plain(f"{name}.{one()}")
    except struct.error: return "?"


# --- comparing the two ---

def cell(c, hide):
    if c is None: return "NULL"
    if "int" in c or "real" in c: return c.get("int") or c["real"]
    b = bytes.fromhex(c.get("text", c.get("blob"))); n = c.get("bytes", len(b))
    if hide: return f"({n} bytes)"
    return ('"' + plain(b.decode("utf8", "replace")) + '"' if "text" in c else "x'" + b.hex()[:80] + "'") + (f"... ({n} bytes)" if n > len(b) else "")


def value(h, hide):
    """An answer or arguments, which are CBOR."""
    b = bytes.fromhex(h)
    if hide: return f"({len(b)} bytes)"
    try: return plain(json.dumps(listing.read(b), ensure_ascii=False, default=lambda x: x.hex()))[:400]
    except Exception: return "x'" + b.hex()[:200] + "'"


def freeze(rows_, keep): return collections.Counter(json.dumps([r[i] for i in keep]) for r in rows_)


def compare(old, new, hide):
    """What is different: a list of (short, [details]). Columns that only the new version has are no difference."""
    out = []
    if (old.how, old.end.get("state"), old.error()) != (new.how, new.end.get("state"), new.error()) or old.end.get("trap") != new.end.get("trap"): out.append(("how it ends", [f"today: {old.said(hide)}", f"new version: {new.said(hide)}"]))
    elif old.end.get("message") != new.end.get("message"): out.append(("what its error says", [] if hide else [f"today: {plain(text(old.end['message']))}", f"new version: {plain(text(new.end['message']))}"]))
    if "answer" in old.end and "answer" in new.end and old.end["answer"] != new.end["answer"]: out.append(("its answer", [f"today: {value(old.end['answer'], hide)}", f"new version: {value(new.end['answer'], hide)}"]))
    fails = collections.Counter(new.refused()); fails.subtract(old.refused())
    for (sql, code, said), n in fails.items():
        if n > 0: out.append(("a statement fails now", [f"{plain(sql)[:300]}: {code}" + (f", SQLite says: {sqlite_words(said, hide)}" if said else "")]))
    for kind, what, show in (("event", "the events it would send", lambda x: f"{plain(text(x['name']))} {value(x['args'], hide)}"), ("plan", "the calls it would plan", lambda x: f"{plan(x, hide)}"), ("ask", "what it asks other actors", lambda x: asked([x], hide))):
        a, b = [[{k: v for k, v in x.items() if k != "k"} for x in r.lines[kind]] for r in (old, new)]
        if a != b: out.append((what, [f"today: {', '.join(map(show, a[:5])) or 'none'}", f"new version: {', '.join(map(show, b[:5])) or 'none'}"]))
    if old.fine() and new.fine() and any(old.end[k] != new.end[k] for k in ("waits", "passed_ns")): out.append(("how long it waits", [f"today: {count(old.end['waits'], 'more wait')}, {span(old.end['passed_ns'])}", f"new version: {count(new.end['waits'], 'more wait')}, {span(new.end['passed_ns'])}"]))
    for t in sorted({*old.rows, *new.rows}):
        a, b = old.rows.get(t), new.rows.get(t); columns = (a or b)["columns"]
        if a and b: columns = [c for c in a["columns"] if c in b["columns"]]
        for kind, verb in (("added", "writes"), ("removed", "takes away")):
            sets = [freeze(x[kind], [x["columns"].index(c) for c in columns]) if x else collections.Counter() for x in (a, b)]; counts = [x[kind + "_all"] if x else 0 for x in (a, b)]
            if sets[0] == sets[1] and counts[0] == counts[1]:
                if counts[0] > len((a or b or {}).get(kind, [])): out.append((f"rows of {plain(t)}: too many to compare all", []))
                continue
            names = ", ".join(plain(text(c)) for c in columns)
            show = lambda s: [f"  ({', '.join(cell(c, hide) for c in json.loads(r))})" for r in list((s).elements())[:5]]
            only = [sets[0] - sets[1], sets[1] - sets[0]]
            out.append((f"the rows it {verb} in {plain(t)}", [f"({names})"] + [y for s, who in zip(only, ("today", "new version")) for y in ([f"{who}, {count(sum(s.values()), 'row')}:"] + show(s) if s else [])]))
    return out


def plan(x, hide):
    b = bytes.fromhex(x["place"]); at = 8; out = []
    for _ in range(3): n, = struct.unpack_from("<Q", b, at); at += 8 + n; out.append(b[at - n:at])
    return f"{plain(out[1].decode('utf8', 'replace'))} {value(out[2].hex(), hide)} at {inside.when(x['due'])}"


HINTS = (("no_plans", "FROZEN_PLANS"), ("wait_too_long", "FROZEN_MAX_WAIT_MS"), ("not_offered", "FROZEN_ASKS and FROZEN_KEY"), ("used up its computing time", "FROZEN_CPU_MS"))


def notes(old, new):
    """What a person should know, although it is no difference between the two."""
    out = []; words = " ".join([new.error() or "", text(new.end.get("message", "")), *(c for _, c, _ in new.refused())])
    for word, setting in HINTS:
        if word in words: out.append(f"it needs {setting}: is that set here as on your servers?")
    if new.lines["info"]: out.append("it asked who its actor is. A copy does not say that, so it heard an ID and a key that are not the real ones")
    moved = [x for x in new.lines["moved"] if x["was"] and x["is"]]
    if moved: out.append("the migrations change the values of " + ", ".join(sorted({plain(text(x["table"]) + "." + text(x["column"])) for x in moved})) + ", which this call uses")
    if old and old.tried() and new.tried():
        for a, b in zip(old.lines["got"], new.lines["got"]):
            if a["n"] != b["n"]: break
            if a["sum"] != b["sum"]:
                sql = next((text(x["text"]) for x in new.lines["sql"] if x["n"] == b["n"]), "?"); out.append(f"from its statement {b['n']} on it hears something else than today: {plain(sql)[:200]}"); break
    return out


class Verdict:
    def __init__(self, call, kind, said, differences=(), notes_=(), runs=None): self.call, self.kind, self.said, self.differences, self.notes, self.runs = call, kind, said, list(differences), list(notes_), runs or {}


def judge(call, old, new, hide):
    if not new.tried(): return Verdict(call, UNTRIED, "with the new version " + new.said(hide), runs={"new": new})
    if old is None:
        kind = UNTRIED if new.fine() else WORSE
        return Verdict(call, kind, f"it starts in the new program: {new.said(hide)}. The program that planned it is not there, so nothing shows how it would end today", notes_=notes(None, new), runs={"new": new})
    if not old.tried(): return Verdict(call, UNTRIED, f"without the new version {old.said(hide)}", runs={"old": old, "new": new})
    found = compare(old, new, hide); fails = [x for x in found if x[0] == "a statement fails now"]; both = {"old": old, "new": new}; more = notes(old, new)
    if old.fine() and not new.fine(): return Verdict(call, WORSE, f"with the new version {new.said(hide)}. Today {old.said(hide)}", found, more, both)
    if fails: return Verdict(call, WORSE, f"with the new version a statement fails that works today. {new.said(hide)[0].upper() + new.said(hide)[1:]}", found, more, both)
    if found: return Verdict(call, DIFFERENT, f"{new.said(hide)}, but not as today: {', '.join(dict.fromkeys(x[0] for x in found))}", found, more, both)
    return Verdict(call, SAME, new.said(hide) + ("" if new.fine() else ", today as well as with the new version"), (), more, both)


# --- one database ---

class Rehearsal:
    def __init__(self, a, room):
        self.a, self.room = a, room; self.secrets = rows.keys(); self.unsealed = os.environ.get("FROZEN_UNSEALED") == "1"; self.programs = {}; self.lock = threading.Lock()
        self.env = {**{k: v for k, v in os.environ.items() if k in SETTINGS}, "TZ": "UTC", "LC_ALL": "C", "DURABLE": "1", "ROUNDS": str(a.waits), "SECONDS": str(a.seconds)}
        self.now = time.time_ns()
        if not os.path.isfile(STANDIN): raise Refused(f"{STANDIN} is not there: build it with tools/rehearse/build.sh")
        self.new = program(a.new, room, "new"); self.image, actors = self.names(self.new)
        if a.actor and a.actor not in actors: raise Refused(f"the new program has no actor {a.actor!r}. It has: {', '.join(actors)}. Calls of an actor that is gone never go on")
        if not a.actor and len(actors) != 1: raise Refused(f"the new program has {len(actors)} actors: say with --actor which of them these databases belong to: {', '.join(actors)}")
        self.actor = a.actor or actors[0]

    def run(self, elf, db, seconds=None, **env):
        got = self.room.start([STANDIN, elf], {**self.env, "SOURCE": db, "ACTOR": self.actor, **env}, seconds or self.a.seconds)
        return Run(got, self.a.waits)

    def names(self, elf):
        images = f"{self.room.path}/images"; got = self.room.start([STANDIN, elf], {**self.env, "FROZEN_IMAGES": images}, 60)
        said = [json.loads(l) for l in (got or ("",))[0].splitlines() if '"program"' in l]
        if not said: raise Refused("the new program does not say what it is" + (f": {plain(got[1].strip().splitlines()[-1])}" if got and got[1].strip() else ""))
        return said[0]["image"], [text(x) for x in said[0]["actors"]][::-1]

    def old_program(self, image):
        """The program of a call, brought into our own folder: a server writes into the folder that it gets. False: it is missing."""
        with self.lock:
            to = f"{self.room.path}/images/{image}.image"; there = os.path.join(self.a.programs, image + ".image")
            if image not in self.programs:
                self.programs[image] = image == self.image or os.path.isfile(there)
                if self.programs[image] and not os.path.exists(to): shutil.copyfile(there, to)
            return self.programs[image]

    def database(self, n, path):
        """(what is wrong with the database, [Verdict])"""
        db = f"{self.room.path}/{n}.db"; copy(path, db); out = {"file": path, "refused": None, "starts": None, "broken": False, "calls": []}
        with sqlite3.connect(db) as d: any_ = d.execute("SELECT count(*) FROM sqlite_master WHERE name IN ('_frozen', '_calls')").fetchone()[0]
        d.close(); calls = sleeping(db, self.secrets, self.unsealed) if any_ else []; images = {"FROZEN_IMAGES": f"{self.room.path}/images", "OWNER": "00" * 32, "START_NS": str(self.now)}
        out["starts"] = self.starts(self.run(self.new, db, MODE="twice", **images)); dead = out["starts"][0] == "dead"
        for c in calls: out["calls"].append(self.call(c, db, images, path, dead))
        owners = {c.owner for c in calls if c.owner}
        if len(owners) > 1: out["note"] = "its calls name more than one actor: this database began as a copy of another one. The calls of that other actor stand still there, whatever is said about them here"
        os.unlink(db); return out

    def starts(self, r):
        """What the migrations do at the first start and at the second. The server runs all of them at every start."""
        bad = r.lines["migration"]; what = lambda x: f"migration {x['n']} ({plain(text(x['sql']))[:200]})" if x["n"] else "a table of the server"
        if bad and bad[0]["pass"] == 1: return "dead", f"the actor cannot start any more: {what(bad[0])} fails. SQLite says: {sqlite_words(text(bad[0]['error']), self.a.hide_text)}"
        if bad: return "worse", f"the actor starts once and then never again, because every start runs all migrations: the second time {what(bad[0])} fails. SQLite says: {sqlite_words(text(bad[0]['error']), self.a.hide_text)}"
        if r.how != "started": return "untried", "whether the actor starts could not be tried: " + r.said(self.a.hide_text)
        moved = [f"{plain(t)} ({count(max(x['added_all'], x['removed_all']), 'row')})" for t, x in r.rows.items() if x["added_all"] or x["removed_all"]]
        if moved: return "worse", f"every start changes rows again, because every start runs all migrations: {', '.join(moved)}"
        return "fine", ""

    def call(self, c, db, images, path, dead):
        if c.why: return Verdict(c, UNTRIED, c.why)
        there = self.old_program(c.image)
        if not there and not c.planned: return Verdict(c, UNTRIED, f"its program {c.image} is not in {self.a.programs}. Without it the call does not go on, before the deploy or after it")
        if dead: return Verdict(c, WORSE, "it never goes on, because the actor cannot start")
        stem = os.path.basename(path).split(".")[0]
        env = {**images, "CALL": c.what, "OWNER": c.owner.hex(), "START_NS": str(max(self.now, c.begins))}
        if hashlib.sha256(stem.encode()).digest()[:16] == c.owner[16:]: env["ACTOR_ID"] = stem
        old = None
        if there:
            elf = self.new
            if c.planned: elf = program(f"{self.room.path}/images/{c.image}.image", self.room, f"old-{threading.get_ident()}") if c.image != self.image else self.new  # it starts on the server's own program
            old = self.run(elf, db, MODE="old", **env)
        return judge(c, old, self.run(self.new, db, MODE="new", **env), self.a.hide_text)


# --- what comes out ---

def totals(found):
    n = collections.Counter(v.kind for d in found for v in d["calls"]); n["starts"] = sum(bool(d["starts"]) and d["starts"][0] in ("dead", "worse") for d in found)
    n["refused"] = sum(bool(d["refused"]) for d in found); n["unstarted"] = sum(bool(d["starts"]) and d["starts"][0] == "untried" for d in found); return n


def verdict(n):
    if n[WORSE] or n["starts"]: return 1
    return 3 if n[DIFFERENT] or n[UNTRIED] or n["refused"] or n["unstarted"] else 0


def write(found, others, a, actor):
    n = totals(found); code = verdict(n); all_ = sum(n[k] for k in (SAME, WORSE, DIFFERENT, UNTRIED))
    print({0: "Nothing changed.", 1: "SOMETHING GETS WORSE. Do not deploy this version.", 3: "Nothing gets worse, but a person has to look."}[code])
    print(f"{count(all_, 'sleeping call')} of {plain(actor)} in {count(len(found), 'database')}: {n[SAME]} the same, {n[WORSE]} worse, {n[DIFFERENT]} different, {n[UNTRIED]} not tried.")
    if n["starts"]: print(f"{count(n['starts'], 'database')} on which the migrations do not work.")
    if others: print(f"{count(others, 'other file')} in that folder: no SQLite databases, left out.")
    if not all_: print("No call sleeps here, so only the migrations were tried.")
    print()
    for d in found:
        name = plain(os.path.relpath(d["file"], a.database) if os.path.isdir(a.database) else os.path.basename(d["file"]))
        if d["refused"]: print(f"NOT TRIED  {name}: {d['refused']}")
        if d["starts"] and d["starts"][0] != "fine": print(f"{'NOT TRIED ' if d['starts'][0] == 'untried' else 'WORSE     '} {name}: {d['starts'][1]}")
        if d.get("note"): print(f"note       {name}: {d['note']}")
        for v in sorted(d["calls"], key=lambda v: (WORSE, DIFFERENT, UNTRIED, SAME).index(v.kind)):
            if v.kind == SAME and not (a.all or a.details or v.notes): continue
            print(f"{v.kind.upper() if v.kind != SAME else 'same':10} {name}  {plain(v.call.name)}: {v.said}")
            for x in v.notes: print(f"             note: {x}")
            if a.details: detail(v, a.hide_text)
    print("\n" + COVERS)


def detail(v, hide):
    for what, more in v.differences:
        print(f"             {what}:")
        for x in more: print(f"                 {x}")
    if v.kind == SAME and v.runs:
        r = v.runs["new"]
        if "answer" in r.end: print(f"             its answer: {value(r.end['answer'], hide)}")
        for t, x in r.rows.items():
            if x["added_all"] or x["removed_all"]: print(f"             it writes {count(x['added_all'], 'row')} to {plain(t)} and takes away {x['removed_all']}")


def as_data(found, others, a, actor, code):
    def run(r): return None if r is None else {"how": r.how, "sentence": r.said(a.hide_text), **({"error": r.error()} if r.error() else {}), **({"answer": value(r.end["answer"], a.hide_text)} if "answer" in r.end else {}), "waits": r.end.get("waits")}
    return {"exit": code, "actor": actor, "covers": COVERS, "totals": {k: totals(found)[k] for k in (SAME, WORSE, DIFFERENT, UNTRIED)}, "other_files": others,
            "databases": [{"file": d["file"], "refused": d["refused"], "starts": d["starts"] and {"fine": d["starts"][0] == "fine", "kind": d["starts"][0], "why": d["starts"][1]}, "note": d.get("note"),
                           "calls": [{"table": v.call.table, "call": v.call.name, "program": v.call.image, "planned": v.call.planned, "verdict": v.kind, "sentence": v.said, "notes": v.notes, "today": run(v.runs.get("old")), "new": run(v.runs.get("new")),
                                      "differences": [{"what": w, "more": m} for w, m in v.differences]} for v in d["calls"]]} for d in found]}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage=argparse.SUPPRESS)
    for x in ("database", "programs", "new"): p.add_argument(x)
    p.add_argument("--actor"); p.add_argument("--waits", type=int, default=1000); p.add_argument("--seconds", type=int, default=60); p.add_argument("--jobs", type=int, default=2)
    for x in ("--details", "--all", "--hide-text", "--json"): p.add_argument(x, action="store_true")
    a = p.parse_args()
    if not (a.waits > 0 and a.seconds > 0 and a.jobs > 0): raise Refused("--waits, --seconds and --jobs have to be above 0")
    if not os.path.isdir(a.programs): raise Refused(f"there is no folder {a.programs}")
    a.programs = os.path.abspath(a.programs); files, others = databases(a.database)
    os.umask(0o077)
    def stop(s, _): raise KeyboardInterrupt(s)
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT): signal.signal(s, stop)
    room = Room(); pool = None
    try:
        r = Rehearsal(a, room)
        def one(n, path):
            try: return r.database(n, path)
            except (Refused, OSError, sqlite3.Error) as e: return {"file": path, "refused": str(e), "starts": None, "calls": []}
        pool = concurrent.futures.ThreadPoolExecutor(a.jobs); found = list(pool.map(one, range(len(files)), files))
    finally:
        room.close()
        if pool: pool.shutdown(cancel_futures=True)
    code = verdict(totals(found))
    if a.json: print(json.dumps(as_data(found, others, a, r.actor, code), ensure_ascii=False, indent=1))
    else: write(found, others, a, r.actor)
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    try: sys.exit(main())
    except Refused as e: print(f"rehearse.py: {e}.", file=sys.stderr); sys.exit(2)
    except KeyboardInterrupt: print("rehearse.py: stopped. The copies are removed.", file=sys.stderr); sys.exit(2)
    except Exception: import traceback; traceback.print_exc(); sys.exit(2)  # Python's own code would be 1, and that means "worse"
