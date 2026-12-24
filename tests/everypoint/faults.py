#!/usr/bin/env python3
"""One fault at a time: what callers are told, and what the actor's database says afterwards.

usage: faults.py [NAME]...      runs the tests whose name contains one of the words, all without arguments
Each test returns a list of what is wrong. Exits with 1 if any list is not empty.
"""
import os, random, sqlite3, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TESTS = {}


def test(f):
    TESTS[f.__name__.replace("_", " ")] = f
    return f


class Actor:
    """One actor's database and what its callers heard, over several lives of the server."""
    def __init__(self, folder): self.folder, self.err, self.heard = folder, "", []

    def run(self, calls="", image="waiter", **env):
        """One life of the server. `heard` is what its callers were told, `err` what it printed."""
        if image == "probe": env.setdefault("ACTOR", "probe")
        log = self.folder + "/log"; open(log, "w").close()
        env = {k: str(v) for k, v in {"DURABLE": 1, "CALLS": calls, "DB": self.folder + "/db", "LOG": log, **env}.items() if v is not None}
        p = subprocess.run([ROOT + "/build/bin/everypoint", f"{ROOT}/build/images/{image}.elf"], env=dict(os.environ, **env), capture_output=True, timeout=60)
        self.err = p.stderr.decode(errors="replace"); self.heard = [l for l in open(log).read().splitlines() if not l.startswith("moments")]
        return p.returncode

    def rows(self, sql, *values):
        db = sqlite3.connect(self.folder + "/db")
        try: out = db.execute(sql, values).fetchall(); db.commit(); return out
        finally: db.close()


@test
def a_busy_machine_does_not_stop_the_start(a):
    # Turns so short that nearly every start is interrupted.
    codes = [a.run(SLICE=1) for _ in range(150)]
    bad = sum(c != 0 for c in codes)
    return [f"{bad} of {len(codes)} starts failed: {a.err.splitlines()[-1:]}"] if bad else []


BOX = 65472  # what fits in the box between a computer and the server


def with_saved_calls(a):
    """An actor whose server died while several calls were saved."""
    a.run("order:a,tour:b,order:c", KILL=60); rows = a.rows("SELECT id, computer FROM _frozen ORDER BY id")
    assert len(rows) >= 2, f"only {len(rows)} saved calls"
    return rows


@test
def every_damaged_byte_of_a_row(a):
    # rowtest reads and runs all of them with the address checker on.
    ps = []
    for i, (_, blob) in enumerate(with_saved_calls(a)):
        open(f"{a.folder}/row{i}", "wb").write(blob)
        ps.append(subprocess.Popen([ROOT + "/build/bin/rowtest", ROOT + "/build/images/waiter.elf", f"{a.folder}/row{i}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
    out = [(p.communicate()[0], p.returncode) for p in ps]
    for o, _ in out: print("     ", o.strip().splitlines()[-1].split("/")[-1])
    return [f"exit {c}: {o[-600:]}" for o, c in out if c]


@test
def a_damaged_row_harms_nobody_else(a):
    # The whole server with one damaged row among good ones: it stays up, and the other calls finish.
    rows = with_saved_calls(a); (victim, good) = rows[0]; saved = open(a.folder + "/db", "rb").read(); rnd = random.Random(1); wrong = []
    far = struct.pack("<4QIIIQ", *struct.unpack("<Q", good[:8]), 0, 0, 1, 0xFFFFFFF0, 0x1234, 0, 0)
    forms = [("far away", far), ("empty", b""), ("not bytes", "text"), ("no value", 7)] + [(f"cut to {k}", good[:k]) for k in (1, 8, 31, 40, 200, len(good) - 1)]
    for _ in range(40):
        k = rnd.randrange(8, len(good)); forms.append((f"byte {k}", good[:k] + bytes([good[k] ^ rnd.randrange(1, 256)]) + good[k + 1:]))
    for name, form in forms:
        for f in os.listdir(a.folder):
            if f.startswith("db"): os.remove(f"{a.folder}/{f}")
        open(a.folder + "/db", "wb").write(saved)
        a.rows("UPDATE _frozen SET computer = ? WHERE id = ?", form, victim)
        code = a.run()
        left = [i for i, in a.rows("SELECT id FROM _frozen")]
        if code: wrong.append(f"{name}: the server ended with {code}")
        elif any(i != victim for i in left): wrong.append(f"{name}: another call did not finish")
        # A row that is refused stays, and is reported once. Some changed bytes make another valid row: those go on.
        elif left and a.err.count("saved call") != 1: wrong.append(f"{name}: {a.err.count('saved call')} reports for one refused row")
        elif not left and not name.startswith("byte"): wrong.append(f"{name}: the refused row is gone")
    return wrong


def sizes(a, kind, before, **env):
    """One below, at and one above the limit: the right data, or the error too_large and nothing else."""
    wrong = []
    for n in (BOX - 1, BOX, BOX + 1, BOX + 5000):
        for durable in (1, 0):
            for f in os.listdir(a.folder): os.remove(f"{a.folder}/{f}")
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


def one(name):
    t = time.time()
    with tempfile.TemporaryDirectory() as f:
        try: wrong = TESTS[name](Actor(f))
        except Exception as e: wrong = [f"{type(e).__name__}: {e}"]
    print(f"{'BAD' if wrong else 'ok '} {name} ({time.time() - t:.1f} s)" + "".join(f"\n      {w}" for w in wrong[:6]), flush=True)
    return not wrong


if __name__ == "__main__":
    names = [n for n in TESTS if not sys.argv[1:] or any(w in n for w in sys.argv[1:])]
    if not names: sys.exit("no such test")
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", 6))) as pool: done = list(pool.map(one, names))
    print(f"{sum(done)} of {len(done)} passed"); sys.exit(not all(done))
