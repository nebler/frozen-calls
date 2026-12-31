#!/usr/bin/env python3
"""The reader of waiting calls (tools/inside) against what the program itself says. Needs build.sh and stuck.sh, no engine.

usage: inside.py [values] [same] [rows] [files] [cut] [lines] [crashed] [kill] [reads] [planted]     default: all but planted
  values   an actor that waits in many places of 9 methods, built with --opt 0 and 3. Every row that the server saves is kept and read, and
           each value is compared with what the program writes down about it after the wait. WRONG has to be 0. Prints a table
  same     the program without its symbols has the number of the one with them, and Python works out the same number as the server
  rows     a row with a byte changed, cut anywhere, sealed, with another key, of another line or of a newer format: one sentence, no values
  files    debug files that are missing, changed, or of another program: the same
  cut      a database that is cut off, damaged, empty, or has its last writes beside it
  lines    calls with a number (_calls): planned, waiting, ended, with a wrong seal
  crashed  _frozen_crashed, filled here with real rows: the output says that this is the save before the crash
  kill     the server is killed at every fifth moment. What it left is read, and the reader changes nothing in the file
  reads    --hide-text shows no text of the call anywhere, --unverified marks every line, odd letters cannot steer the terminal
  planted  the tests again with a mistake put into a copy of the reader, once for each: every one has to be noticed
METHODS="goods lent" for some methods only, EVERYPOINT=file is the program (build/bin/everypoint), JOBS=n (4), MORE=1 for more texts, FEW=1 for one only, SHOW=n wrong ones (10)"""
import collections, concurrent.futures, hashlib, json, os, random, re, shutil, sqlite3, struct, subprocess, sys, tempfile, time
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); TOOL = os.environ.get("READER") or ROOT + "/tools/inside"
sys.path.insert(0, TOOL)
import inside, program, saved, stack
DEBUG = ROOT + "/build/stuck/debug"; JOBS = int(os.environ.get("JOBS", "4")); KEY, OTHER = "1b" * 32, "2c" * 32; SERVER = os.environ.get("EVERYPOINT", ROOT + "/build/bin/everypoint")
SOURCE = open(ROOT + "/tests/everypoint/actor/stuck/stuck.blood").read().split("\n")
ACTIONS = os.environ.get("METHODS", "helper rounds choice goods given lent others down hidden").split()
TEXTS = ["abc", "exactly twenty-three by", "exactly twenty-four byte", "k7", "grüße 😀 and more words so that it is long", "q" * 100]
MORE = ["a", "x" * 49, "zz9", "seven words that differ from the others", "0", "${x} and 'more'"]


def elf(o): return f"{ROOT}/build/images/stuck-{o}.elf"


class Actor:
    """One actor's database and the real server against the stand-in for Rivet."""
    def __init__(self, folder, image, **env):
        self.db, self.image = folder + "/db", image
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("FROZEN")}, "ACTOR": "stuck", "DURABLE": "1", "DB": self.db, "LOG": folder + "/log", **env}
    def run(self, calls="", **env):
        return subprocess.run([SERVER, self.image], env={**self.env, "CALLS": calls, **{k: str(v) for k, v in env.items()}}, capture_output=True, text=True, timeout=300).returncode
    def rows(self, q, *a):
        db = sqlite3.connect(self.db)
        try: return db.execute(q, a).fetchall()
        finally: db.close()
    def write(self, *all_):
        db = sqlite3.connect(self.db)
        for q, *a in all_: db.execute(q, a)
        db.commit(); db.close()


def every_save(image, action, text):
    """All rows that one call saves, each with the number of lines the program had said by then, and all that it says."""
    with tempfile.TemporaryDirectory() as f:
        a = Actor(f, image); a.run()  # a server without calls makes the tables
        a.write(("CREATE TABLE kept (n INTEGER PRIMARY KEY, id, due, computer, said)",), *((f"CREATE TRIGGER kept_{e} AFTER {e} ON _frozen BEGIN INSERT INTO kept (id, due, computer, said) VALUES (new.id, new.due, new.computer, (SELECT count(*) FROM said)); END",) for e in ("INSERT", "UPDATE")))
        a.run(f"{action}:{text}"); said = a.rows("SELECT place, name, value FROM said ORDER BY id"); rows = a.rows("SELECT id, due, computer, said FROM kept ORDER BY n")
        if a.rows("SELECT count(*) FROM _frozen") != [(0,)] or not rows or not said: raise SystemExit(f"{action}:{text} did not run to its end")
    return rows, said


# --- what the program said, for one value at one save ---

COUNTED = {"tally.ups", "words"}  # the program says only how long these lists are


def words(v):
    """A value as the program writes it."""
    if isinstance(v, bool): return str(v).lower()
    if isinstance(v, stack.Enum): return v.name if v.value is None else v.name + " " + words(v.value)
    if isinstance(v, stack.Struct): return " ".join(map(words, v.values()))
    if isinstance(v, list): return "|".join(map(words, v))
    return str(v)


def hidden(v):
    if isinstance(v, stack.Enum): return hidden(v.value)
    return isinstance(v, stack.Unknown) or any(map(hidden, v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()))


def equal(v, want, name):
    if isinstance(v, float): return abs(v - float(want)) <= 1e-6 * abs(v)
    if name == "seen": return "".join(" " + words(x) for x in v) == want
    return str(v.n) == want if name in COUNTED else words(v) == want


def flat(name, v):
    if isinstance(v, stack.Struct):
        for k, x in v.items(): yield from flat(name + "." + k, x)
    else: yield name, v


def kind(v, t, want, name):
    if isinstance(v, bool) or want in ("true", "false"): return "true or false"
    if isinstance(v, stack.Text): return "short text" if len(v.encode()) < 24 else "long text"
    if not isinstance(v, stack.Unknown): return {stack.List: "list", stack.Enum: "optional", float: "broken number", int: "whole number"}[type(v)]
    if t.startswith("Option_") or want and (want == "None" or want.startswith("Some ")): return "optional"
    if t.startswith("Vec_") or name in COUNTED: return "list"
    if want is None: return "other"
    if t in ("f32", "f64") or name.endswith("weight"): return "broken number"
    if re.fullmatch(r"-?\d+", want) and t != "str": return "whole number"
    return "short text" if len(want.encode()) < 24 else "long text"


class Truth:
    """At a save the call either waits for a time, and says its next line after that, or it waits inside the statement that says line n."""
    def __init__(self, said, n, stage, call): self.said, self.stage, self.call = said, stage, call; self.here = min(n - 1 if stage else n, len(said) - 1); self.place, self.name, self.value = said[max(self.here, 0)]

    def of(self, function, name, level):
        """None: the program never says it."""
        if function == "say": return {"call": self.call, "place": self.place, "name": self.name, "value": self.value}.get(name) if self.stage else None
        if name in ("input.text", "call"): return self.call
        if name == "input.wait_ms": return "150"
        if function == "deeper" and name == "level": return str(level)
        place = f"deeper {level}" if function == "deeper" else self.place
        near = sorted((2 * abs(j - self.here) + ((j > self.here) if self.stage else (j < self.here)), w) for j, (p, n, w) in enumerate(self.said) if n == name and p == place and not (self.stage and w.startswith("nobody can say")))
        if near: return near[0][1]
        all_ = {w for _, n, w in self.said if n == name and not w.startswith("nobody can say")}; return all_.pop() if len(all_) == 1 else None


class ARGS: debug, hide_text, unverified, all = DEBUG, False, False, False


LOADED = {}  # the programs that this process has read


def compare(job):
    o, action, call = job; rows, said = every_save(elf(o), action, call); out, programs = [], LOADED
    levels = max([int(p.split()[1]) for p, _, _ in said if p.startswith("deeper")], default=0)
    for number, due, computer, n in rows:
        c = inside.Call("_frozen", str(number), (number, due, computer), [], ARGS).open(programs); truth = Truth(said, n, c.row.stage, call); deeper = [s for s in c.scopes if inside.name(s) == "stuck.deeper"]
        if not c.scopes or inside.name(c.scopes[-1]) != "kmain": raise SystemExit("a stack without its beginning")
        mine = [s for s in c.scopes if not s.library and s.die and s.die.name.startswith("stuck.") and s.line]
        for above, s in zip([None] + mine, mine):  # the line that is shown has to call the function that is shown above it
            calls = {"pause": "sleep", "say": "rivet.sql"}.get(s.die.name.split(".")[-1]) if above is None else above.die.name.split(".")[-1]
            block = calls == "StuckLive"  # the block that `hidden` gives to `twice` has only the name of its layer
            if calls and not block and calls + "(" not in SOURCE[s.line - 1].replace("sql\"", "sql(").replace("<rivet.Error>", ""): out.append((o, "line", "WRONG", f"{s.die.name} {s.line}", truth.place, SOURCE[s.line - 1].strip()[:60], calls, s.line, False))
        for s in c.scopes:
            if s.library or not s.die or not s.die.name.startswith("stuck."): continue
            f = s.die.name.split(".")[-1]; level = levels - (len(deeper) - 1 - deeper.index(s)) if s in deeper else 0
            for name, t, _, v in s.values:
                for full, x in flat(name, v):
                    want = truth.of(f, full, level); verdict = "unknown" if hidden(x) else "unsaid" if want is None else "right" if equal(x, want, full) else "WRONG"
                    out.append((o, kind(x, t if full == name else "", want, full), verdict, f"{f} {full}", truth.place[:30], "" if hidden(x) else words(x)[:60], (want or "")[:60], s.line, "." in full))
    return out


FAILED = []


def ok(what, good, more=""):
    print(f"{'ok ' if good else 'BAD'} {what}" + (f"   {more}" if more and not good else ""), flush=True)
    if not good: FAILED.append(what)


def values():
    t = time.time(); jobs = [(o, a, c) for o in "03" for a in ACTIONS for c in ([TEXTS[4]] if os.environ.get("FEW") else TEXTS + (MORE if os.environ.get("MORE") else []))]
    with concurrent.futures.ProcessPoolExecutor(JOBS) as ex: all_ = [x for out in ex.map(compare, jobs) for x in out]
    count = collections.Counter(x[:3] for x in all_); fields = collections.Counter((x[0], x[2]) for x in all_ if x[8]); sum_ = lambda o, w, k: fields[o, w] if k == "in a struct" else sum(n for (a, b, c), n in count.items() if a == o and c == w and k in (b, "all"))
    print(f"  {'':16}{'--opt 0':>27}{'--opt 3':>27}"); print(f"  {'':16}" + "".join(f"{w:>9}" for _ in "03" for w in ("right", "WRONG", "unknown")))
    for k in sorted({x[1] for x in all_}) + ["all", "in a struct"]: print(f"  {k:16}" + "".join(f"{sum_(o, w, k):>9}" for o in "03" for w in ("right", "WRONG", "unknown")))
    said = collections.Counter(x[3] for x in all_ if x[2] == "unsaid"); wrong = [x for x in all_ if x[2] == "WRONG"]; places = {(x[3].split()[0], x[7]) for x in all_ if x[2] == "right"}
    for x in list(dict.fromkeys(wrong))[:int(os.environ.get("SHOW", "10"))]: print("  WRONG", x)
    print(f"  shown, but the program does not say them: {sum(said.values())}: {', '.join(f'{k} {n}' for k, n in said.most_common(12))}"); print(f"  {len(places)} waiting lines in {len({p for p, _ in places})} functions, {time.time() - t:.0f} s")
    ok("no value is wrong", not wrong, f"{len(wrong)} are")
    ok("with --opt 0 every kind is shown somewhere", all(sum_("0", "right", k) for k in ("whole number", "broken number", "true or false", "short text", "long text", "list", "optional", "in a struct")))
    ok("with --opt 3 whole numbers are shown", sum_("3", "right", "whole number") > 0)
    if "lent" in ACTIONS: ok("a list that a waiting function was lent with `mut` is unknown in the one below it", {x[2] for x in all_ if x[3] == "lent words" and x[4].startswith("change ")} == {"unknown"})
    ok("nothing is shown that nobody checks, but how long a pause is", set(said) <= {"pause ms"}, str(said))


# --- everything that has to be refused ---

def cli(*args, **env):
    e = {**{k: v for k, v in os.environ.items() if not k.startswith("FROZEN")}, **env}
    p = subprocess.run([sys.executable, TOOL + "/inside.py", *map(str, args)], env=e, capture_output=True, text=True, timeout=120); return p.returncode, p.stdout, p.stderr


def refusal(got, *words_):
    """Nothing but one sentence, and that names the reason."""
    code, out, err = got; return code == 1 and not out and err.startswith("inside.py: ") and err.count("\n") == 1 and err.endswith(".\n") and "Traceback" not in err and all(w in err for w in words_)


def waiting(folder, action="goods", text="abc", o="0", kill=40, **env):
    """An actor whose server was killed while a call waits."""
    a = Actor(folder, elf(o), **env)
    for k in range(kill, kill + 40):
        for f in os.listdir(folder): os.remove(f"{folder}/{f}")
        a.run(f"{action}:{text}", KILL=k)
        if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and a.rows("SELECT count(*) FROM _frozen") == [(1,)]: return a
    raise SystemExit(f"no saved call of {action}")


def one(a): return a.rows("SELECT id, due, computer FROM _frozen")[0]


def judged(row, secrets=(), unverified=False):
    """"" if the row is read, or the sentence."""
    class A(ARGS): pass
    A.unverified = unverified
    try: inside.Call("_frozen", str(row[0]), row, list(secrets), A).open(LOADED); return ""
    except program.Refused as e: return str(e)


def resum(b): return b[:-8] + saved.total(b[:-8]).to_bytes(8, "little")


def rows():
    rnd = random.Random(5); key, other = bytes.fromhex(KEY), bytes.fromhex(OTHER)
    with tempfile.TemporaryDirectory() as f: plain = one(waiting(f))
    with tempfile.TemporaryDirectory() as f: a = waiting(f, FROZEN_KEY=KEY); seal = one(a); db = a.db; shutil.copy(db, f + "/copy"); out = [cli(f + "/copy", seal[0], "--debug", DEBUG, *m, **e) for m, e in (((), {}), ((), {"FROZEN_KEY": OTHER}), ((), {"FROZEN_KEY": KEY}), (("--unverified",), {}), ((), {"FROZEN_KEY": "1b1b"}))]
    ok("a row without a seal is read, and the output says that anybody can make its sum", not judged(plain))
    ok("a sealed row is refused without the key, with another one and with half of one", refusal(out[0], "FROZEN_KEY is not set", "--unverified") and refusal(out[1], "none of the keys") and refusal(out[4], "FROZEN_KEY is not"), str(out))
    ok("it is read with its key, and that is said", out[2][0] == 0 and "its seal is right" in out[2][1] and "goods" in out[2][1] and "UNVERIFIED" not in out[2][1])
    ok("--unverified reads it, and marks every line", out[3][0] == 0 and "goods" in out[3][1] and all(l.startswith("UNVERIFIED  ") for l in out[3][1].splitlines()))
    ok("with a key set a row without a seal is refused", "has no seal" in judged(plain, [key]) and not judged(plain, [key], True))
    for name, row, secrets in (("with a sum", plain, []), ("with a seal", seal, [key])):
        b = row[2]; at = [*range(104), *rnd.sample(range(104, len(b)), 60), *range(len(b) - 40, len(b))]
        def turned(i, bit): return (*row[:2], b[:i] + bytes([b[i] ^ bit]) + b[i + 1:])
        ok(f"a row {name} with one bit changed is refused: {len(at)} places", all(judged(turned(i, 1 << rnd.randrange(8)), secrets) for i in at))
        ok(f"a row {name} is refused wherever it is cut", all(judged((*row[:2], b[:n]), secrets) for n in [*range(0, 130), *rnd.sample(range(130, len(b)), 40), len(b) - 1]))
    b = plain[2]; ok("a changed seal is refused with --unverified too, when its key is here", "is wrong" in judged((*seal[:2], seal[2][:-1] + bytes([seal[2][-1] ^ 1])), [key], True))
    ok("the row of another line, and one with another time", all("another line" in judged(x) for x in ((plain[0] + 1, *plain[1:]), (plain[0], plain[1] + 1, b))))
    newer = resum(b[:4] + b"\x07" + b[5:]); stage = resum(b[:64] + b"\x05" + b[65:]); image = resum(b[:40] + b"\1" * 8 + b[48:])
    ok("a newer format or stage is said to be newer, not damaged", all("newer" in judged((*plain[:2], x)) for x in (newer, stage)))
    ok("a row of another program is refused, and that names the image", "0101010101010101" in judged((*plain[:2], image)))
    # Whoever has the database can make a right sum over a wrong memory. The reader may refuse it or show what is there, but must not break.
    said = collections.Counter()
    for _ in range(int(os.environ.get("FORGED", "150"))):
        i = 104 + 12 * rnd.randrange(struct.unpack_from("<Q", b, 96)[0]) + 4; said[judged((*plain[:2], resum(b[:i] + rnd.choice([rnd.randbytes(8), bytes(8), (0x40200000 + 8 * rnd.randrange(1 << 17)).to_bytes(8, "little")]) + b[i + 8:])))[:40]] += 1
    ok(f"forged memory with a right sum never breaks the reader: {sum(said.values())} rows, {sum(said.values()) - said['']} refused", True)


def files():
    with tempfile.TemporaryDirectory() as f:
        a = waiting(f); row = one(a); name = f"{struct.unpack_from('<Q', row[2], 40)[0]:016x}"; other = next(x for x in os.listdir(DEBUG) if x != name)
        def tried(change):
            shutil.rmtree(f + "/debug", ignore_errors=True); shutil.copytree(DEBUG, f + "/debug"); change(f"{f}/debug/{name}"); return cli(a.db, row[0], "--debug", f + "/debug")
        def turn(p):
            b = bytearray(open(p, "rb").read()); b[len(b) // 2] ^= 1; open(p, "wb").write(b)
        def list_again(p): open(p + "/SHA256SUMS", "w").writelines(f"{hashlib.sha256(open(p + '/' + n, 'rb').read()).hexdigest()}  {n}\n" for n in program.FILES)
        ok("the right files are read", tried(lambda p: None)[0] == 0)
        ok("no debug files of this program", refusal(tried(shutil.rmtree), "there are no debug files", name))
        for n in (*program.FILES, "SHA256SUMS"):
            ok(f"{n} is missing", refusal(tried(lambda p: os.remove(f"{p}/{n}")), n, "missing"))
            if n != "SHA256SUMS": ok(f"{n} is changed", refusal(tried(lambda p: turn(f"{p}/{n}")), n, "SHA-256"))
        ok("files of another program under this number", refusal(tried(lambda p: (shutil.rmtree(p), shutil.copytree(p[:-16] + other, p))), "another program"))
        def forged(p): turn(p + "/start"); list_again(p)
        ok("another start memory with a right list", refusal(tried(forged), "another program"))


def cut():
    with tempfile.TemporaryDirectory() as f:
        a = waiting(f); number = one(a)[0]; b = open(a.db, "rb").read(); page = int.from_bytes(b[16:18], "big"); p = f + "/cut"
        def tried(data):
            open(p, "wb").write(data); return cli(p, number, "--debug", DEBUG)
        sizes = [0, 50, 100, page, 2 * page, len(b) // 2, len(b) // 2 // page * page, len(b) - page, len(b) - 1]
        ok(f"a database that is cut off, at {len(sizes)} places", all(refusal(tried(b[:n])) for n in sizes), str([tried(b[:n]) for n in sizes if not refusal(tried(b[:n]))][:1]))
        more = Actor(f + "/more", ""); os.mkdir(f + "/more"); shutil.copy(a.db, more.db); more.write(("CREATE TABLE after_it (x BLOB)",), ("INSERT INTO after_it VALUES (zeroblob(40000))",)); long = open(more.db, "rb").read()
        ok("cut off behind the saved calls, where only another table lost its end", cli(more.db, number, "--debug", DEBUG)[0] == 0 and refusal(tried(long[:-5 * page]), "cut off: it says"))
        root = a.rows("SELECT rootpage FROM sqlite_master WHERE name = '_frozen'")[0][0]
        ok("the page of the saved calls is overwritten", refusal(tried(b[:(root - 1) * page] + b"\x55" * page + b[root * page:]), "damaged"))
        ok("a file that is no database, one that is not there, one without calls", refusal(tried(b"hello" * 100), "no SQLite") and refusal(cli(f + "/none"), "no database") and (sqlite3.connect(f + "/e").execute("CREATE TABLE t (x)") and True) and refusal(cli(f + "/e"), "no table of saved calls"))
        ok("a number that is not there", refusal(cli(a.db, 5, "--debug", DEBUG), "no saved call"))
        row = one(a); a.write(("DELETE FROM _frozen",)); live = sqlite3.connect(a.db); live.execute("PRAGMA journal_mode = wal"); live.execute("PRAGMA wal_autocheckpoint = 0"); live.execute("INSERT INTO _frozen (id, due, computer) VALUES (?, ?, ?)", row); live.commit()
        for x in ("", "-wal"): shutil.copy(a.db + x, p + x)
        was = [open(p + x, "rb").read() for x in ("", "-wal")]; got = cli(p, number, "--debug", DEBUG); live.close()
        ok("the last writes in a file beside the database are read, and nothing is changed", got[0] == 0 and "goods" in got[1] and len(was[1]) > 0 and was == [open(p + x, "rb").read() for x in ("", "-wal")] and not os.path.exists(p + "-shm"), str(got))


def lines():
    if not os.path.exists(ROOT + "/build/bin/calls"): print("skip calls with a number: calls/build.sh makes build/bin/calls"); return
    sys.path.insert(0, ROOT + "/tests/calls"); import run as numbered
    numbered.IMAGE = elf("0")
    with tempfile.TemporaryDirectory() as f:
        for kill in range(55, 90):
            for x in os.listdir(f): os.remove(f"{f}/{x}")
            s = numbered.Story(f, "stuck"); s.run([s.send(numbered.Ask("n-1", "goods", "abc")), s.send(numbered.Ask("n-2", "rounds", "k7"))], kill=kill, FROZEN_KEY=KEY)
            db = sqlite3.connect(f + "/db"); two = db.execute("SELECT number, place, state FROM _calls ORDER BY 1").fetchall() if db.execute("SELECT 1 FROM sqlite_master WHERE name = '_calls'").fetchall() else []; db.close()
            if len(two) == 2 and all(p and p[:4] == b"FRZN" for _, p, _ in two): break
        else: raise SystemExit("no two calls with numbers wait")
        env = {"FROZEN_KEY": KEY}; all_ = cli(f + "/db", "--debug", DEBUG, **env); first = cli(f + "/db", "n-1", "--debug", DEBUG, **env)
        ok("calls with a number are listed, with where they wait", all_[0] == 0 and [l.split()[:2] for l in all_[1].splitlines()] == [["_calls", "n-1"], ["_calls", "n-2"]] and all("stuck.blood:" in l for l in all_[1].splitlines()), str(all_))
        ok("one of them is read by its number, with the seal of its line", first[0] == 0 and "its seal is right" in first[1] and 'names: Vec_Str = ["abc", "second"' in first[1] or "stuck.say" in first[1], str(first))
        ok("without the key it is refused", refusal(cli(f + "/db", "n-1", "--debug", DEBUG), "FROZEN_KEY is not set"))
        def changed(q, *more, **e):
            shutil.copy(f + "/db", f + "/c"); db = sqlite3.connect(f + "/c"); db.execute(q); db.commit(); db.close(); return cli(f + "/c", "n-1", "--debug", DEBUG, *more, **(e or env))
        for q in ("step = step + 1", "due = 7", "build = '0000000000000000'", "state = 1", "saved = saved + 1", "place = substr(place, 1, 200)", "input = x'00'", "seal = zeroblob(40)", "owner = zeroblob(32)", "accepted = 1"):
            ok(f"a line of _calls that was changed: {q}", refusal(changed(f"UPDATE _calls SET {q} WHERE number = 'n-1'")))
        ok("a state that is newer", refusal(changed("UPDATE _calls SET state = 9 WHERE number = 'n-1'"), "newer"))
        shutil.copy(f + "/db", f + "/was"); s.run([], FROZEN_KEY=KEY); over = cli(f + "/db", "n-1", "--debug", DEBUG, **env); ok("a call that has ended: its state, and that no computer is saved", over[0] == 0 and "It is answered" in over[1] and "no saved computer" in over[1] and "abc" not in over[1], str(over)); shutil.copy(f + "/was", f + "/db")
        row = changed("UPDATE _calls SET number = 'n-1' WHERE number = 'n-1'", "--unverified", FROZEN_KEY=OTHER); ok("--unverified marks every line here too", row[0] == 0 and all(l.startswith("UNVERIFIED  ") for l in row[1].splitlines()), str(row))


def crashed():
    with tempfile.TemporaryDirectory() as f:
        a = waiting(f); number, due, computer = one(a); at = 1_800_000_000_000_000_000
        a.write(("CREATE TABLE _frozen_crashed (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, computer BLOB NOT NULL)",), ("INSERT INTO _frozen_crashed VALUES (?, ?, ?)", number, at, computer), ("DELETE FROM _frozen",), ("ALTER TABLE _frozen ADD COLUMN later BLOB",))
        text, list_, data = (cli(a.db, *x, "--debug", DEBUG) for x in ((number,), (), (number, "--json")))
        ok("a crashed call is read from its last save", text[0] == 0 and "stuck.StuckLive.goods" in text[1] and "2027-01-15 08:00:00" in text[1], str(text))
        ok("the output says that this is the save BEFORE the crash, also in the list and for programs", "BEFORE the crash" in text[1] and "not the place of the crash" in text[1] and "BEFORE the crash" in list_[1] and json.loads(data[1])[0]["before_the_crash"] is True)
        a.write(("UPDATE _frozen_crashed SET id = id + 1",)); ok("the row of another crashed call is refused", refusal(cli(a.db, number + 1, "--debug", DEBUG), "another line"))
        a.write(("UPDATE _frozen_crashed SET computer = substr(computer, 1, 500)",)); ok("and one that is cut", refusal(cli(a.db, number + 1, "--debug", DEBUG)))


def killed(job):
    o, action, k = job
    with tempfile.TemporaryDirectory() as f:
        a = Actor(f, elf(o)); a.run(f"{action}:abc", KILL=k); files_ = {x: open(f"{f}/{x}", "rb").read() for x in os.listdir(f) if x.startswith("db")}
        os.chmod(f, 0o500); code, out, err = cli(a.db, "--debug", DEBUG); os.chmod(f, 0o700); same_ = files_ == {x: open(f"{f}/{x}", "rb").read() for x in os.listdir(f) if x.startswith("db")}
        n = a.rows("SELECT count(*) FROM _frozen")[0][0] if a.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") else 0
    return same_, n, (code == 0 and len(out.splitlines()) == n and out.count("stuck.blood:") == n) if n else code == 0 or refusal((code, out, err), "no table"), (job, out, err)


def kill():
    jobs = [(o, a, k) for o, a in (("0", "hidden"), ("3", "rounds")) for k in range(1, 140, 10 if os.environ.get("FEW") else 5)]
    with concurrent.futures.ThreadPoolExecutor(JOBS) as ex: got = list(ex.map(killed, jobs))
    ok(f"killed at {len(jobs)} moments, {sum(n for _, n, _, _ in got)} saved calls are left, and each is read", sum(n for _, n, _, _ in got) > 10 and all(g for _, _, g, _ in got), str([x for _, _, g, x in got if not g][:1]))
    ok("the reader changes nothing in the files", all(s for s, *_ in got))


def same():
    for o in "03":
        with tempfile.TemporaryDirectory() as f:
            ids = [subprocess.run([ROOT + "/build/stuck/start", x, f], capture_output=True, text=True).stdout.strip() for x in (elf(o), f"{ROOT}/build/stuck/stuck-{o}.elf")]
        ok(f"--opt {o}: without its symbols the program has the same number", ids[0] == ids[1] and len(ids[0]) == 16 and b".debug_info" not in open(elf(o), "rb").read() and b".debug_info" in open(f"{ROOT}/build/stuck/stuck-{o}.elf", "rb").read(), str(ids))
        ok("and Python works out that number from the files", bool(program.Program(DEBUG, int(ids[0], 16))))


def reads():
    secret = "a secret that is longer than 23 bytes \x1b[2J\u202e"; class_ = type("A", (ARGS,), {"all": True})
    with tempfile.TemporaryDirectory() as f:
        for action, k in (("goods", 40), ("rounds", 60), ("given", 60), ("lent", 90)):
            a = waiting(f, action, secret, kill=k); full, hide, both = (cli(a.db, one(a)[0], "--debug", DEBUG, "--all", *m) for m in ((), ("--hide-text",), ("--hide-text", "--json")))
            ok(f"--hide-text in {action}", full[0] == hide[0] == both[0] == 0 and "a secret" in full[1] and "secret" not in hide[1] + both[1] and " bytes" in hide[1] and "text_bytes" in both[1])
            ok(f"no letter of a text can steer the terminal, {action}", not re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f\u202e]", full[1]) and "\\x1b[2J\\u202e" in full[1])
        row = saved.Row(one(a)[2], *one(a)[:2], [], False); p = program.Program(DEBUG, row.image); m = stack.Memory(p, row.changes)
        ok("what is not saved is not known: the box and the unused stack", all(m.read(x, 8) is None for x in (p.rw, p.rw + 65528, m.sp - 8, m.low)) and m.read(m.sp, 8) is not None and m.word(p.end) is None)


PLANTED = [  # (part, file, what is there, the mistake, its name)
    ("values", "stack.py", "for r, o in saved.items(): up[r] = memory.word(base + off + o)", "for r, o in saved.items(): up[r] = memory.word(base + off + o) if r >= 29 else regs.get(r)", "the registers of the waiting function are taken for those of its callers"),
    ("reads", "stack.py", "        return None\n\n    def word", "        return bytes(n)\n\n    def word", "memory that is not saved is 0"),
    ("values", "stack.py", "still_needed(program, memory, frame, at, begin, begin + size)", "True", "a text is shown although its memory may be used again"),
    ("values", "stack.py", "whole.said.get(\"frame_base\"), plain or lent_here); begin", "whole.said.get(\"frame_base\"), True); begin", "places in memory count in optimised code"),
    ("values", "stack.py", "out = not sure or named(t) & changed", "out = False", "what a function above may change is not looked at"),
    ("values", "stack.py", "reader.taken = how != \"read\"", "reader.taken = False", "a text that was moved away is an empty one"),
    ("values", "stack.py", "if tag > 1:", "tag ^= 1\n        if tag > 1:", "Some and None are taken for each other"),
    ("values", "stack.py", "signed=\"_signed\" in kind", "signed=False", "numbers below 0"),
    ("values", "stack.py", "frames.append(Frame(pc - 4, regs))", "frames.append(Frame(pc, regs))", "the line after the call"),
    ("values", "stack.py", "if any(a <= scope.line <= b and x.name in names", "if any(False", "a list that a block is working on"),
    ("rows", "saved.py", "if verdict == \"wrong\": raise", "if False: raise", "a wrong seal"),
    ("rows", "saved.py", "if seal != plain(text): raise", "if False: raise", "a wrong sum"),
    ("rows", "saved.py", "if self.number != number or", "if False and", "a row of another line"),
    ("rows", "inside.py", "(\"UNVERIFIED  \" if c.unverified else \"\") + x for x in out", "(\"UNVERIFIED  \" if c.unverified and x is out[0] else \"\") + x for x in out", "only the first line is marked"),
    ("files", "program.py", "if sums.get(f) != hashlib.sha256(data[f]).hexdigest(): raise", "if False: raise", "files that do not fit their list"),
    ("files", "program.py", "self.code + self.start) != image:", "self.code + self.start) != image and False:", "files of another program"),
    ("cut", "inside.py", "if size % page or", "if False and size % page or False and", "the size of the database is not looked at"),
    ("cut", "inside.py", "if (beside := ", "if (beside := [] and ", "the last writes beside the database are left out"),
    ("crashed", "inside.py", "self.notes.append(CRASHED); ", "", "a crashed call looks like one that waits"),
    ("lines", "saved.py", "self.trust = sealed(\"its line in _calls\"", "self.trust = \"\" and sealed(\"its line in _calls\"", "the seal of a line in _calls"),
    ("kill", "inside.py", "?mode=ro&immutable=1\", uri=True)", "\", uri=True); db.execute(\"PRAGMA user_version = 7\")", "the reader writes"),
    ("reads", "inside.py", "return f\"a text of {len(v.encode())} bytes\" if hide else", "return", "--hide-text hides nothing"),
    ("reads", "inside.py", "c if c.isprintable() else", "c if True else", "letters that steer the terminal"),
]


def plant(m):
    part, file, old, new, name = m
    with tempfile.TemporaryDirectory() as f:
        shutil.copytree(TOOL, f + "/r"); p = f"{f}/r/{file}"; text = open(p).read()
        if text.count(old) != 1: return name, f"{text.count(old)} places for this mistake", ""
        open(p, "w").write(text.replace(old, new)); got = subprocess.run([sys.executable, os.path.abspath(__file__), part], env={**os.environ, "READER": f + "/r", "FEW": "1", "JOBS": "2"}, capture_output=True, text=True, timeout=590)
    bad = [l for l in got.stdout.splitlines() if l.startswith("BAD") or "WRONG (" in l]
    return name, "" if got.returncode and bad else "nobody noticed", (bad or got.stderr.splitlines()[-1:] or [""])[0][:150]


def planted():
    only = os.environ.get("ONLY"); mine = [m for m in PLANTED if not only or m[0] in only.split(",")]
    with concurrent.futures.ThreadPoolExecutor(max(1, JOBS // 2)) as ex:
        for name, bad, how in ex.map(plant, mine): ok(f"noticed: {name}" + (f"   {how}" if not bad else ""), not bad, f"{bad} {how}")


if __name__ == "__main__":
    want = sys.argv[1:] or "values same rows files cut lines crashed kill reads".split()
    for part in want: globals()[part]()
    print(f"{len(FAILED)} failed" if FAILED else "all passed"); sys.exit(bool(FAILED))
