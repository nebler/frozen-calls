#!/usr/bin/env python3
"""Calls that were saved by a program from one compiler, met by a server whose program is from another one.

usage: compilers.py OLD.elf NEW.elf      both directions, on the stand-in: two builds of tests/calls/image.sh, each made with its own compiler
OLDSERVER, NEWSERVER name the servers (default build/bin/calls for both). STEP=n: only every n-th moment (1). JOBS=n (3).
The server with the one program is stopped at every moment. Then the database goes to a server with the other one, in two copies:
  kept      the folder of images still has the first program: every call goes on and ends once, and still names its own image
  missing   that one file is gone: two starts one after the other name each such call in the log and leave its row as it was, byte for
            byte, and the actor's data too. Then the file comes back: every call ends once, and a last start changes nothing
Calls with a number (the table _calls) and without one (_frozen). A second `finished` row written into the result by hand has to be noticed each time."""
import collections, os, shutil, sqlite3, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
import run
from run import ORDERS, ROOT, Story
sys.path.insert(1, ROOT + "/tools"); import atmost; atmost.programs(8000)    # about seven servers for each story, 550 stories: a limit that refuses

STEP = int(os.environ.get("STEP", 1)); SERVERS = [os.environ.get(x, run.SERVER) for x in ("OLDSERVER", "NEWSERVER")]
DATA = ("started", "finished", "steps")


def ask(f, sql):
    db = sqlite3.connect(f + "/db")
    try: return db.execute(sql).fetchall()
    finally: db.close()


def has(f, table): return bool(ask(f, f"SELECT 1 FROM sqlite_master WHERE name = '{table}'"))
def saved(f, numbered):  # the rows of calls that are not over
    return ask(f, "SELECT * FROM _calls WHERE state = 0 ORDER BY number") if numbered and has(f, "_calls") else ask(f, "SELECT * FROM _frozen") if not numbered and has(f, "_frozen") else []
def data(f): return {t: ask(f, f"SELECT * FROM {t} ORDER BY id") for t in DATA if has(f, t)}


def copy(s, folder):
    shutil.copytree(s.f, folder); c = Story(folder); c.lines, c.clock, c.servers, c.image, c.server = list(s.lines), s.clock, s.servers, s.image, s.server; c.tries, c.loose = s.tries.copy(), s.loose; return c


def ended_once(s, begun):
    """What is wrong with the actor's own data, if each of these calls has to be over."""
    bad = s.plain(ORDERS)
    for a in ORDERS:
        t = a.input["text"]
        if t not in begun: continue
        want = [(1,)] if a.action == "order" else [(4,)]
        if ask(s.f, f"SELECT count(*) FROM {'finished' if a.action == 'order' else 'steps'} WHERE {'first' if a.action == 'order' else 'name'} = " + (f"(SELECT id FROM started WHERE name = '{t}')" if a.action == "order" else f"'{t}'")) != want: bad.append("a call did not end once")
    return bad


def one(images, servers, numbered, k):
    """(what is wrong, what was reached)"""
    with tempfile.TemporaryDirectory() as top:
        s = Story(top + "/a"); os.mkdir(s.f); s.image, s.server = images[0], servers[0]; more = {} if numbered else dict(DURABLE=1)
        if not numbered: s.loose = [a.number for a in ORDERS]    # the server was not told the numbers
        def go(s, store): s.run([], SETTLE=1, FROZEN_IMAGES=store, **more); return s.stderr
        store = top + "/store"; s.run([s.send(a, numbered=numbered) for a in ORDERS], k, FROZEN_IMAGES=store, **more)
        before = saved(s.f, numbered); held, = os.listdir(store); bad, reached = list(s.wrong), collections.Counter()
        begun = {n for t in ("started", "steps") if has(s.f, t) for n, in ask(s.f, f"SELECT name FROM {t}")}
        if not before: return bad, reached
        reached["with saved calls"] += 1; s.image, s.server = images[1], servers[1]
        kept, missing = copy(s, top + "/kept"), copy(s, top + "/missing"); without = top + "/without"; shutil.copytree(store, without); os.unlink(f"{without}/{held}")
        text = go(kept, store); bad += ["kept: " + b for b in ended_once(kept, begun) + kept.wrong]
        if saved(kept.f, numbered): bad.append("kept: a call is still saved")
        if "loaded image" in text: reached["the other compiler's image was loaded"] += 1
        elif any(r for r in before if place(r, numbered)): bad.append("kept: the image was not loaded")
        if numbered:
            builds = dict(ask(kept.f, "SELECT number, build FROM _calls"))
            if any(builds[n] != b for n, b in ask(s.f, "SELECT number, build FROM _calls WHERE state = 0")): bad.append("kept: a call changed its build")
        was = data(missing.f)
        for start in (1, 2):
            text = go(missing, without); missing.wrong = [w for w in missing.wrong if "a job was never removed" not in w]    # it stays, and it has to
            if not ask(missing.f, "SELECT 1 FROM _sim_jobs"): bad.append("missing: nothing wakes the actor any more")
            if saved(missing.f, numbered) != before: bad.append(f"missing: start {start} changed a saved row")
            if data(missing.f) != was: bad.append(f"missing: start {start} wrote into the actor's data")
            if text.count("refused: build" if numbered else "other_build") != len(before): bad.append(f"missing: start {start} did not name each call once")
        shutil.copy(f"{store}/{held}", f"{without}/{held}"); go(missing, without); bad += ["restored: " + b for b in ended_once(missing, begun) + missing.wrong]
        if saved(missing.f, numbered): bad.append("restored: a call is still saved")
        reached["stayed without its image, and ended with it"] += 1; now = data(missing.f); go(missing, without)
        if data(missing.f) != now: bad.append("restored: a last start changed the data")
        db = sqlite3.connect(kept.f + "/db"); planted = has(kept.f, "finished") and bool(db.execute("SELECT 1 FROM finished").fetchall())
        if planted:
            cols = [c[1] for c in db.execute("PRAGMA table_info(finished)") if c[1] != "id"]; db.execute(f"INSERT INTO finished ({','.join(cols)}) SELECT {','.join(cols)} FROM finished LIMIT 1"); db.commit()
        db.close()
        if planted and not ended_once(kept, begun): bad.append("a second end written by hand was not noticed")
        return sorted(set(bad)), reached


def place(row, numbered): return not numbered or any(isinstance(x, bytes) and len(x) > 200 for x in row)    # it was saved in the middle; before that there is nothing that needs the image


def main():
    old, new = (os.path.abspath(p) for p in sys.argv[1:3]); wrong = 0
    for title, images, servers in (("old to new", (old, new), SERVERS), ("new to old", (new, old), SERVERS[::-1])):
        for numbered in (True, False):
            with tempfile.TemporaryDirectory() as f:
                s = Story(f); s.image, s.server = images[0], servers[0]; s.run([s.send(a, numbered=numbered) for a in ORDERS], SETTLE=1, **({} if numbered else dict(DURABLE=1))); n = s.moments()
            with ThreadPoolExecutor(int(os.environ.get("JOBS", 3))) as pool: got = list(pool.map(lambda k: (k, *one(images, servers, numbered, k)), range(1, n + 1, STEP)))
            reached = sum((r for _, _, r in got), collections.Counter()); bad = [(k, b) for k, b, _ in got if b]; wrong += len(bad) + (len(reached) < 3)
            print(f"{title}, {'with' if numbered else 'without'} a number: {len(got)} stories, {len(bad)} went wrong; " + ", ".join(f"{c} {w}" for w, c in reached.items()), flush=True)
            for b, c in collections.Counter(x for _, b in bad for x in b).most_common(8): print(f"    {c} x {b}", flush=True)
            for k, b in bad[:2]: print("    stopped at", k, "->", "; ".join(b)[:400], flush=True)
    return bool(wrong)


if __name__ == "__main__": sys.exit(main())
