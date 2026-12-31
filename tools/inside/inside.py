#!/usr/bin/env python3
"""Shows where a saved call waits: its functions with file and line, and the values it is sure of. It never changes anything.

usage: inside.py DATABASE [CALL] [--debug FOLDER] [--hide-text] [--unverified] [--all] [--json]

DATABASE       a copy of one actor's SQLite file. Without CALL: a line for each saved call.
CALL           its number, as that list shows it
--debug        where the debug files are (default build/debug): build.sh with GUEST_SYMBOLS=1 puts them there
--hide-text    a length in place of each text
--unverified   read a call whose seal cannot be checked. Every line of the answer says so then
--all          the values of library functions too, not only their names
--json         the same for a program

FROZEN_KEY is needed for calls that a server with a key saved. README.md beside this file says how to use it at night."""
import argparse, json, os, re, shutil, sqlite3, sys, tempfile, time
from contextlib import contextmanager
from struct import unpack_from
import saved, stack
from program import Program, Refused

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
TABLES = {"_frozen": ("id", "due", "computer"), "_frozen_crashed": ("id", "at", "computer"), "_calls": tuple(saved.COLUMNS)}
CRASHED = "The last save BEFORE the crash. The call went on from here and crashed later: this is not the place of the crash."
FRAME = "It is saved as named values (FROZEN_FRAMES), {} bytes of them. No released Blood says which is which, so their names, values and lines are unknown."


# --- the database ---

@contextmanager
def database(path):
    """The file, read only. If its last writes are still in a file beside it, a copy of both is opened: reading those can write."""
    if not os.path.isfile(path): raise Refused(f"there is no database {path}")
    with open(path, "rb") as f: head = f.read(100)
    if len(head) < 100 or head[:16] != b"SQLite format 3\0": raise Refused("this file is no SQLite database, or its beginning is damaged")
    page = int.from_bytes(head[16:18], "big"); page = 65536 if page == 1 else page; pages = int.from_bytes(head[28:32], "big"); size = os.path.getsize(path)
    if size % page or head[24:28] == head[92:96] and pages * page > size: raise Refused(f"the database is cut off: it says that it has {pages * page} bytes, and there are {size}")
    folder = db = None
    try:
        if (beside := [x for x in ("-wal", "-journal") if os.path.exists(path + x) and os.path.getsize(path + x)]):
            folder = tempfile.mkdtemp(); shutil.copyfile(path, os.path.join(folder, "db"))
            for x in beside: shutil.copyfile(path + x, os.path.join(folder, "db" + x))
            db = sqlite3.connect(os.path.join(folder, "db"))
        else: db = sqlite3.connect("file:" + re.sub(r"[?#%]", lambda m: f"%{ord(m[0]):02x}", os.path.abspath(path)) + "?mode=ro&immutable=1", uri=True)
        db.text_factory = lambda b: b.decode("utf8", "surrogateescape")
        yield db
    except sqlite3.Error as e: raise Refused(f"the database is damaged or cut off: {e}")
    finally:
        if db: db.close()
        if folder: shutil.rmtree(folder, ignore_errors=True)


def lines(db):
    """(table, number as text, the values of the line) of everything that is saved."""
    there = {n for n, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not there & set(TABLES): raise Refused("this database has no table of saved calls: it is not the database of a Frozen Calls actor, or nothing was ever saved")
    for table, columns in TABLES.items():
        if table not in there: continue
        bad = db.execute(f"PRAGMA quick_check({table})").fetchone()
        if bad and bad[0] != "ok": raise Refused(f"the database is damaged or cut off: {bad[0].splitlines()[-1]}")
        for v in db.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY 1"): yield table, str(v[0]), v


# --- one call ---

class Call:
    """What is known of one line, in the order: its seal or sum, its program, the debug files, and only then what is in it."""
    def __init__(self, table, name, values, secrets, a):
        self.table, self.name, self.a = table, name, a; self.notes, self.scopes, self.row, self.line = [], [], None, None
        if table == "_calls":
            self.line = one = saved.Line(values, secrets, a.unverified); self.row = one.row; self.trust = one.trust; v = one.v
            self.notes.append(f"It is {saved.STATES[v['state']]}, at step {v['step']}.")
            if one.why: self.notes.append(one.why[0].upper() + one.why[1:] + ".")
            if one.asks: self.notes.append(re.sub(r"'.*'", "(a name that --hide-text hides)", one.asks) + "." if a.hide_text else one.asks + ".")
        else:
            crashed = table == "_frozen_crashed"; self.row = saved.Row(values[2], values[0], None if crashed else values[1], secrets, a.unverified); self.trust = self.row.trust
            if crashed: self.notes.append(CRASHED); self.notes.append(f"It crashed at {when(values[1])}.")
        if self.row:
            r = self.row; self.notes.append({0: f"It waits until {when(r.due)}." if r.due else "It goes on when its answer is there, or at once.", 1: "What it waited for is there, and it goes on with that next.", 2: "It is about to send an event."}[r.stage])
            self.notes.append(f"Program {r.image:016x}, {r.cpu / 1e6:.1f} ms of computing so far, {r.bytes} bytes saved.")
        self.unverified = self.trust == "UNVERIFIED"

    def open(self, programs):
        """Its stack and values."""
        r = self.row
        if not r: return self
        if r.image not in programs: programs[r.image] = Program(self.a.debug, r.image)
        p = programs[r.image]
        if r.framed: self.notes.append(FRAME.format(len(r.frame) - 40)); return self
        memory = stack.Memory(p, r.changes); version = p.about.get("blood", ""); all_ = stack.scopes(p, stack.walk(p, memory)); reader = stack.Reader(memory, version)
        if not reader.blood: self.notes.append(f"It was built by Blood {version or '(not known)'}. How that stores texts, lists and optionals is not known here, so they are unknown.")
        if p.about.get("opt") != "0": self.notes.append("Optimised code: only what lies in registers is sure. A program that is built with GUEST_OPT=0 shows much more.")
        for i, s in enumerate(all_):
            library = is_library(s.file)
            s.values = [v for v in stack.variables(p, memory, all_, i, reader) if not v[0].startswith("__")] if self.a.all or not library else []; s.library = library
        self.scopes = all_; return self


def when(ns):
    """A time of the database, in ns since 1970, as UTC."""
    if not isinstance(ns, int) or not 0 < ns < 1 << 62: return f"at {ns}, which is no time of day"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ns // 10**9)) + f".{ns // 10**6 % 1000:03d} UTC"


def short(file):
    """The path below the folder it was built in."""
    file = os.path.normpath(file) if file else "?"
    for mark in ("/build/inside/", "/build/nosy-kit/", "/runner/"):
        if mark in file: return ("runner/" if mark == "/runner/" else "") + file.split(mark)[-1]
    return file


def is_library(file): return bool(re.match(r"(std|rivet|pkg|wall/inside|runner)/|\?$|unknown\.blood$", short(file)))


def name(s): return re.sub(r"^blood\$|(_[0-9a-f]{12,})?(\$[0-9a-f]{12,})?$", "", s.die.name if s.die and s.die.name else s.name)


# --- how it is shown ---

def plain(text): return "".join(c if c.isprintable() else c.encode("unicode_escape", "surrogatepass").decode() for c in text)


def shown(v, hide, deep=0):
    u = isinstance(v, stack.Unknown)
    if u: return f"unknown: {v.why}" if not deep else f"unknown ({v.why})"
    if isinstance(v, stack.Text): return f"a text of {len(v.encode())} bytes" if hide else '"' + plain(v.replace("\\", "\\\\").replace('"', '\\"')) + '"'
    if isinstance(v, stack.Struct): return "{ " + ", ".join(f"{k}: {shown(x, hide, 1)}" for k, x in v.items()) + " }"
    if isinstance(v, stack.List): return "[" + ", ".join([shown(x, hide, 1) for x in v] + ([f"and {v.n - len(v)} more"] if v.n > len(v) else [])) + "]"
    if isinstance(v, stack.Enum): return v.name if v.value is None else f"{v.name}({shown(v.value, hide, 1)})"
    return str(v).lower() if isinstance(v, bool) else repr(v)


def data(v, hide):
    """The same for a program: {"unknown": why}, {"text_bytes": n}, or the value. Whole numbers above 2^53 are texts, for readers in JavaScript."""
    if isinstance(v, stack.Unknown): return {"unknown": v.why}
    if isinstance(v, stack.Text): return {"text_bytes": len(v.encode())} if hide else v
    if isinstance(v, stack.Struct): return {k: data(x, hide) for k, x in v.items()}
    if isinstance(v, stack.List): return [data(x, hide) for x in v] + ([{"more": v.n - len(v)}] if v.n > len(v) else [])
    if isinstance(v, stack.Enum): return {v.name: None if v.value is None else data(v.value, hide)}
    if isinstance(v, float) and v - v != 0: return {"float": repr(v)}
    return str(v) if isinstance(v, int) and not isinstance(v, bool) and abs(v) >= 1 << 53 else v


def write(c, a):
    out = [f"call {plain(c.name)} of {c.table}" + (f" ({c.trust})" if c.trust else " (its seal is right)")] + ["  " + n for n in c.notes]
    for s in c.scopes:
        out.append(f"  {name(s)}  {short(s.file)}:{s.line}" if s.line else f"  {name(s)}  (made by the compiler)")
        out += [f"      {n}: {t} = {shown(v, a.hide_text)}" for n, t, _, v in s.values]
    print("\n".join(("UNVERIFIED  " if c.unverified else "") + x for x in out))


def as_data(c, a):
    return {"call": c.name, "table": c.table, "trust": c.trust or "sealed", "notes": c.notes, "image": f"{c.row.image:016x}" if c.row else None, **({"unverified": True} if c.unverified else {}),
            **({"before_the_crash": True} if c.table == "_frozen_crashed" else {}), "stack": [{"function": name(s), "file": short(s.file), "line": s.line, "library": s.library,
            **({"unverified": True} if c.unverified else {}), "values": [{"name": n, "type": t, "line": l, "value": data(v, a.hide_text)} for n, t, l, v in s.values]} for s in c.scopes]}


def one_line(table, call, values, secrets, a, programs):
    """For the list: where the innermost function of the actor's own waits, or why that is not known."""
    try:
        c = Call(table, call, values, secrets, a).open(programs); s = next((s for s in c.scopes if not s.library), c.scopes[0] if c.scopes else None)
        where = f"{name(s)}  {short(s.file)}:{s.line}" if s else " ".join(n for n in c.notes if not n.startswith("Program")); mark = "UNVERIFIED  " if c.unverified else ""
        return True, f"{mark}{table}  {plain(call)}  {'last save BEFORE the crash: ' if table == '_frozen_crashed' else ''}{where}"
    except Refused as e: return False, f"{table}  {plain(call)}  not read: {e}"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage=argparse.SUPPRESS)
    p.add_argument("database"); p.add_argument("call", nargs="?"); p.add_argument("--debug", default=os.path.join(ROOT, "build", "debug"))
    for x in ("--hide-text", "--unverified", "--all", "--json"): p.add_argument(x, action="store_true")
    a = p.parse_args(); secrets = saved.keys(); programs = {}
    with database(a.database) as db: found = list(lines(db))
    if a.call is None:
        got = [one_line(*x, secrets, a, programs) for x in found]
        if a.json: print(json.dumps([{"ok": ok, "line": t} for ok, t in got], ensure_ascii=False, indent=1))
        else: print("\n".join(t for _, t in got) or "No call is saved here.")
        return 0 if all(ok for ok, _ in got) else 1
    mine = [x for x in found if x[1] == a.call]
    if not mine: raise Refused("there is no saved call with this number here: it may have ended. Without a number, all saved calls are listed")
    shown_ = [Call(*x, secrets, a).open(programs) for x in mine]
    if a.json: print(json.dumps([as_data(c, a) for c in shown_], ensure_ascii=False, indent=1))
    else:
        for c in shown_: write(c, a)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    try: sys.exit(main())
    except Refused as e: sys.exit(f"inside.py: {e}.")
