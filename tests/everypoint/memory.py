#!/usr/bin/env python3
"""How long a call can go on in a loop, how large its row gets, and who takes its memory. Needs looper.sh.

usage: memory.py [NAME]...             the tests whose name contains one of the words, all without arguments. Also needs build.sh
       memory.py measure [ROUNDS]      the table of docs/memory.md, for the program as it is and with GIVE_BACK=1
       memory.py cost [PAIRS]          what a call of the usual programs costs both ways, in turn. Also needs tests/computer/build.sh
Each round is a statement with a text of so many bytes and the same text back, a little work and a wait; 200 bytes are kept.
The answers come from looptest.c, not from a database, so 10,000 rounds take less than a second.
"""
import os, re, statistics, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from faults import Actor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IMAGES = ROOT + "/build/images/"
SIZES = (100, 1000, 3000, 4000, 10000, 20000)


def loop(image, action, rounds, size, counted=False):
    env = dict(os.environ, COUNTED=open(f"{IMAGES}{image}.at").read().strip()) if counted else os.environ
    p = subprocess.run([ROOT + "/build/bin/looptest", f"{IMAGES}{image}.elf", action, str(rounds), str(size)], env=env, capture_output=True, text=True, errors="replace", timeout=300)
    if p.returncode not in (0, 1): raise SystemExit(f"{image} {action} {size}: exit {p.returncode}\n{p.stdout}{p.stderr}")
    end = re.search(r"(done|out of memory) after (\d+) rounds, why (-?\d+), largest row (\d+) bytes, ([\d.]+) us", p.stdout)
    return dict(ended=end[1], rounds=int(end[2]), most=int(end[4]), us=float(end[5]), answer=p.stderr, out=p.stdout,
                rows={int(n): int(b) for n, b in re.findall(r"round (\d+): (\d+) bytes saved", p.stdout)})


def measure(rounds):
    for image in ("looper", "looper-back"):
        if not os.path.exists(f"{IMAGES}{image}.elf"): continue
        print(f"\n{image}: at most {rounds} rounds\n| text built by | bytes a round | ended | row at the wait after 1, 10, 100, 1,000 rounds | largest row | computing a round |\n|---|---|---|---|---|---|")
        jobs = [(a, s) for a in ("talk", "join") for s in SIZES]
        with ThreadPoolExecutor(4) as pool: got = list(pool.map(lambda j: loop(image, j[0], rounds, j[1]), jobs))
        for (action, size), r in zip(jobs, got):
            rows = ", ".join(f"{r['rows'][n]:,}" if n in r["rows"] else "-" for n in (1, 10, 100, 1000))
            print(f"| {dict(talk='one buffer', join='joining')[action]} | {size:,} | {r['ended']} after {r['rounds']:,} | {rows} | {r['most']:,} | {r['us']} µs |")
    for image in ("looper-count", "looper-back-count"):
        if not os.path.exists(f"{IMAGES}{image}.elf"): continue
        for size in (1000, 3500): print(f"\n{image}: who asked for memory, 10 rounds of {size:,} bytes\n" + "\n".join(l for l in loop(image, "talk", 10, size, True)["out"].splitlines() if l.startswith("  ")))


def cost(pairs):
    """One way, then the other, `pairs` times: other work on this Mac slows both. The difference is taken within each pair."""
    images = [f"{IMAGES}waiter-give{g}.elf" for g in (0, 1)]
    for kind, name in (("increment", "counter, not saved"), ("saved", "counter, saved at its statement"), ("order", "write, wait, write")):
        got = [[], []]
        for i in range(pairs + 1):
            for g in ((0, 1), (1, 0))[i % 2]:
                p = subprocess.run([ROOT + "/build/bin/cost", kind, images[g], "3000"], capture_output=True, text=True)
                if p.returncode: raise SystemExit(p.stdout + p.stderr)
                w = p.stdout.split(); got[g].append({k: float(v) / 1000 for k, v in zip(w[::2], w[1::2])})
        for key, what in (("all_ns", "the whole call"), ("guest_ns", "of it computing")):
            old, new = ([r[key] for r in x[1:]] for x in got); diff = sorted(b - a for a, b in zip(old, new)); slower = sum(d > 0 for d in diff)
            print(f"{name}, {what}: {statistics.median(old):.2f} µs before, {statistics.median(new):.2f} after; difference in a pair {statistics.median(diff):+.2f} (middle half {diff[pairs // 4]:+.2f} to {diff[-1 - pairs // 4]:+.2f}), slower in {slower} of {pairs}")
    for g in (0, 1):
        with tempfile.TemporaryDirectory() as f:
            a = Actor(f); a.run("order:a", image=f"waiter-give{g}", program="everypoint", STORY=1)
            print(f"rows of `order`, GIVE_BACK={g}: {[len(r) for r, in a.rows("SELECT row FROM _trace WHERE what = 'save' ORDER BY seq")]} bytes")


TESTS = {}


def test(f):
    TESTS[f.__name__.replace("_", " ")] = f
    return f


def text_of(round_, size):
    """What actor/looper sends in this round."""
    text = f"round {round_}:"; word = round_
    while len(text) < size: word = (word * 31 + 7) % 1000003; text += f" {word}"
    return text


def summary_of(rounds, size):
    out = ""
    for i in range(rounds): t = text_of(i, size); out = f"{i + 1}/{len(t)}/{t[-8:]} {out}"[:200]
    return out


def call(action, rounds, size, wait=200):
    """The same as an entry of CALLS."""
    num = lambda n: b"\x1b" + struct.pack(">Q", n)
    return f"{action}:0x" + (b"\x81\xa3\x66rounds" + num(rounds) + b"\x65bytes" + num(size) + b"\x67wait_ms" + num(wait)).hex()


def server(a, calls="", image="looper-back", **env): return a.run(calls, image=image, ACTOR="looper", program="everypoint", **env)


def finished(a, rounds, size, calls=1):
    """What is wrong in the database after `calls` calls of so many rounds have ended. They share one row, so their numbers are mixed."""
    out = [] if not a.rows("SELECT 1 FROM _frozen") else ["a frozen call was left behind"]; ended = a.rows("SELECT n, summary FROM ended")
    plain = lambda s: re.sub(r"\d+/(\d+/)", r"\1", s) if calls > 1 else s
    if len(ended) != calls or any(n != rounds or plain(s) != plain(summary_of(rounds, size)) for n, s in ended): out.append(f"ended with {str(ended)[:200]}")
    if a.rows("SELECT n FROM page") != [(rounds * calls,)][:calls]: out.append(f"{a.rows('SELECT n FROM page')} rounds in the database, {rounds * calls} expected")
    return out + [f"recorded {c}" for c in a.recorded()]


@test
def the_allocator_alone(a):
    # memorytest.c: 600,000 random steps against a model, and by hand what random steps do not reach.
    ps = [subprocess.Popen([ROOT + "/build/bin/memorytest", "25", str(1 + 25 * i)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for i in range(4)]
    return [l for p in ps for o in [p.communicate()[0]] if p.returncode for l in o.splitlines()[:4] or ["it ended without a word"]]


@test
def a_long_loop_goes_on(a):
    wrong = []; jobs = [("talk", 10000, 100), ("talk", 10000, 1000), ("talk", 10000, 4000), ("talk", 10000, 10000), ("join", 10000, 1000), ("join", 1000, 10000)]
    with ThreadPoolExecutor(3) as pool: got = list(pool.map(lambda j: loop("looper-back", *j), jobs))
    for (action, rounds, size), r in zip(jobs, got):
        row = r["rows"]
        if r["ended"] != "done" or summary_of(rounds, size) not in r["answer"]: wrong.append(f"{action}, {size} bytes: {r['ended']} after {r['rounds']} rounds")
        elif max(row.values()) > 6500 or row[1000] > row[100] + 100: wrong.append(f"{action}, {size} bytes: rows of {row}") # 200 bytes are kept, whatever a round needs
    old = loop("looper", "talk", 10000, 10000) # as it is
    return wrong + ([] if old["ended"] == "out of memory" and old["rounds"] < 10 else [f"without it: {old['ended']} after {old['rounds']} rounds, so this test shows nothing"])


@test
def every_piece_goes_back(a):
    # Blood's runtime keeps small pieces for itself, unless it is told that somebody watches the memory (memory.h). If a later Blood
    # asks in another way, this says so.
    got = {}
    for image in ("looper-count", "looper-back-count"):
        out = loop(image, "talk", 10, 1000, True)["out"]; got[image] = {k: int(n) for k, n in re.findall(r"  (\w+) +(\d+) times", out)}
    old, new = got.values(); kept = new["malloc"] + new["calloc"] + new["posix_memalign"] - new["free"]
    return ([] if new["free"] > 100 and kept < 20 else [f"{kept} pieces are kept: {new}"]) + ([] if old["free"] < 10 else [f"without it too: {old}"])


def rows_at_waits(a, image, size):
    """The memory in every row that was saved at a wait, as far as it differs from the start: words in their order."""
    a.clean(); code = server(a, call("talk", 6, size), image, STORY=1); assert code == 0 and a.heard and a.heard[0].startswith("ok"), (code, a.heard, a.err[-300:])
    out = []
    for blob, in a.rows("SELECT row FROM _trace WHERE what = 'save' ORDER BY seq"):
        answered, n = struct.unpack_from("<Q", blob, 64)[0], struct.unpack_from("<Q", blob, 96)[0]
        if answered: continue # saved with the answer of a statement, which is the text itself
        out.append((len(blob), b"".join(blob[104 + 12 * i + 4:104 + 12 * i + 12] for i in range(n))))
    assert len(out) == 6, f"{len(out)} rows at a wait"
    return out


@test
def old_text_is_not_in_the_row(a):
    # Of its texts the program keeps the last 8 letters. The rest is given back before the wait, and may not lie in the actor's database.
    def found(image, size):
        hits = 0
        for i, (_, memory) in enumerate(rows_at_waits(a, image, size)):
            for r in range(i + 1): words = text_of(r, size)[:-8].encode(); hits += any(words[k:k + 16] in memory for k in range(0, len(words) - 16, 4))
        return hits
    wrong = [f"{size} bytes: the text of an earlier round is in {n} rows" for size in (300, 1000, 9000) if (n := found("looper-back", size))]
    return wrong + ([] if found("looper", 1000) else ["without it neither, so this test shows nothing"])


@test
def a_server_killed_at_every_moment_of_a_loop(a):
    wrong = []; lives = 0; size = 9000; calls = call("talk", 5, size) + "," + call("join", 5, size)
    a.clean(); code = server(a, calls); n = a.moments(); wrong += finished(a, 5, size, 2) + [f"exit {code}"] * bool(code)
    def one(kill):
        with tempfile.TemporaryDirectory() as f:
            b = Actor(f); first = server(b, calls, KILL=kill); open_ = b.rows("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and len(b.rows("SELECT 1 FROM _frozen"))
            began = b.rows("SELECT 1 FROM sqlite_master WHERE name = 'page'") and b.rows("SELECT n FROM page")
            code = server(b, KILL=1 + kill % 23); code = server(b) # killed once more while it goes on
            if first != 137 or code: return [f"killed at {kill}: exit {first}, {code}, {b.err[-200:]}"], 0
            ended = len(b.rows("SELECT 1 FROM ended")) # a call that was never saved is gone; one that had written has to end
            return [f"killed at {kill}: {w}" for w in finished(b, 5, size, ended) + ["none ended"] * bool(began and not ended)], open_ or 0
    with ThreadPoolExecutor(4) as pool:
        for w, o in pool.map(one, range(1, n + 1)): wrong += w; lives += o
    return wrong + ([] if lives > n / 2 else [f"only {lives} calls went on"])


@test
def one_call_over_many_servers(a):
    # 300 rounds of 9,000 bytes, 2.7 MB through a memory of 128 KB, and every server dies after 97 moments.
    code = server(a, call("talk", 300, 9000), KILL=97); lives = 1
    while code == 137 and lives < 200: code = server(a, KILL=97); lives += 1
    return finished(a, 300, 9000) + ([] if code == 0 and lives > 10 else [f"exit {code} after {lives} servers"])


@test
def a_call_goes_on_as_it_began(a):
    # A deploy that switches it on or off: a saved call goes on in its own image, and without that image it stays.
    wrong = []; store = a.folder + "/images"
    for old, new in (("looper", "looper-back"), ("looper-back", "looper")):
        for kill in (50, 65, 80):
            where = f"{old}, then {new}, killed at {kill}"
            a.clean(); first = server(a, call("talk", 6, 1000), old, KILL=kill, FROZEN_IMAGES=store); before = a.rows("SELECT id, computer FROM _frozen")
            if first != 137 or not before: wrong.append(f"{where}: exit {first}, {len(before)} saved"); continue
            code = server(a, "", new)
            if code or a.rows("SELECT id, computer FROM _frozen") != before or "other_build" not in a.err: wrong.append(f"{where}, no image: exit {code}, the row did not stay as it was")
            code = server(a, "", new, FROZEN_IMAGES=store); wrong += [f"{where}: {w}" for w in finished(a, 6, 1000) + [f"exit {code}"] * bool(code)]
    return wrong


@test
def too_much_at_one_time_ends_only_that_call(a):
    code = server(a, ",".join((call("talk", 4, 500), call("talk", 4, 40000), call("join", 4, 500))))
    ended = a.rows("SELECT n, summary FROM ended"); said = sorted(l.split()[0] + " " + l.split()[-1] if l.startswith("error") else "ok" for l in a.heard)
    good = code == 0 and said == ["error wall.out_of_memory", "ok", "ok"] and len(ended) == 2 and not a.rows("SELECT 1 FROM _frozen") 
    wrong = [] if good else [f"exit {code}, heard {a.heard}, {ended}"]
    a.clean(); code = server(a, call("talk", 4, 18000)) # it has enough for the first round and not for the second
    late = (code, a.heard, a.rows("SELECT n FROM page"), a.recorded(), a.rows("SELECT 1 FROM _frozen"))
    return wrong + ([] if late == (0, ["error arg0 wall.out_of_memory"], [(1,)], ["wall.out_of_memory"], []) else [f"after a write: {late}"])


def one(name):
    t = time.time()
    with tempfile.TemporaryDirectory() as f:
        try: wrong = TESTS[name](Actor(f))
        except Exception as e: wrong = [f"{type(e).__name__}: {e}"]
    print(f"{'BAD' if wrong else 'ok '} {name} ({time.time() - t:.1f} s)" + "".join(f"\n      {w}" for w in wrong[:6]), flush=True)
    return not wrong


if __name__ == "__main__":
    if sys.argv[1:2] == ["measure"]: sys.exit(measure(int((sys.argv[2:] or [10000])[0])))
    if sys.argv[1:2] == ["cost"]: sys.exit(cost(int((sys.argv[2:] or [40])[0])))
    names = [n for n in TESTS if not sys.argv[1:] or any(w in n for w in sys.argv[1:])]
    if not names: sys.exit("no such test")
    with ThreadPoolExecutor(3) as pool: done = list(pool.map(one, names))
    print(f"{sum(done)} of {len(done)} passed"); sys.exit(not all(done))
