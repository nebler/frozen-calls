#!/usr/bin/env python3
"""Moves an actor's database between machines while its calls are in the middle, with the real server on both.

usage: move.py save IMAGE FILE.tar       on the first machine: a story for every moment, the server stopped there for good
       move.py continue IMAGE FILE.tar   on the second: another server gets each database and brings every call to its end
       move.py refuse OTHER IMAGE FILE.tar   a server with another build of the program gets each database first: it must
                                         name the reason and leave the saved calls as they are, for the right build after it
Needs build/bin/server-move (see README.md). JOBS=n stories at once (default 4)."""
import collections, os, platform, shutil, sqlite3, subprocess, sys, tarfile, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT + "/tests/everypoint")
import run as everypoint
SERVER = os.environ.get("SERVER", ROOT + "/build/bin/server-move")
REFUSED = "a frozen call belongs to another version of the program"


def serve(folder, image, kill=0, calls=()):
    env = dict(os.environ, DB=folder + "/db", LOG=folder + "/log", KILL=str(kill), CALLS=",".join(calls), DURABLE="1")
    p = subprocess.run([SERVER, image], env=env, capture_output=True, text=True, timeout=60)
    if p.returncode != (137 if kill else 0): sys.exit(f"exit {p.returncode}\n{p.stderr[-800:]}")
    return p.stderr


def program(text): return text.split(", image ")[1].split()[0]


def saved(folder):
    """The rows of saved calls. Opening the database also undoes what the stopped server had not finished."""
    db = sqlite3.connect(folder + "/db")
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = '_frozen'").fetchall(): return []
        return db.execute("SELECT id, due, computer FROM _frozen ORDER BY id").fetchall()
    finally: db.close()


def each(work, jobs):
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool: return list(pool.map(work, jobs))


def save(image, out):
    with tempfile.TemporaryDirectory() as top:
        def story(k):
            f = f"{top}/{k}"; os.mkdir(f)
            text = serve(f, image, k, everypoint.CALLS)
            return program(text)
        story(0); n = everypoint.moments(top + "/0"); shutil.rmtree(top + "/0")
        seen = set(each(story, range(1, n + 1)))
        # Copies are counted, so that the databases travel exactly as the stopped server left them, journals included.
        with tempfile.TemporaryDirectory() as look:
            shutil.copytree(top, look + "/c"); rows = [len(saved(f"{look}/c/{k}")) for k in range(1, n + 1)]
        journals = sum(os.path.exists(f"{top}/{k}/db-journal") for k in range(1, n + 1))
        with tarfile.open(out, "w:gz") as t: t.add(top, "stories")
    print(f"SERVER save on={platform.system()} program={','.join(seen)} stories={n} with_saved_calls={sum(map(bool, rows))} saved_calls={sum(rows)} open_journals={journals}")


def go_on(image, file, other=None):
    with tempfile.TemporaryDirectory() as top:
        with tarfile.open(file) as t: t.extractall(top, filter="data")
        top += "/stories"
        def story(k):
            f = f"{top}/{k}"; bad = []; before = saved(f)
            if other:
                text = serve(f, other)
                if text.count(REFUSED) != len(before): bad.append("not every saved call was refused by name")
                if saved(f) != before: bad.append("a refused call was changed or lost")
            text = serve(f, image); refused = text.count(REFUSED)
            if refused: bad.append("a saved call was refused")
            return len(before), refused, bad + everypoint.problems(f), program(text), k
        r = each(story, sorted(map(int, os.listdir(top))))
    wrong = [(k, b) for _, _, b, _, k in r if b]; kinds = collections.Counter(x for _, b in wrong for x in b)
    print(f"SERVER {'refuse' if other else 'continue'} on={platform.system()} program={','.join({x[3] for x in r})} stories={len(r)} saved_calls={sum(x[0] for x in r)} refused={sum(x[1] for x in r)} wrong={len(wrong)} {dict(kinds) or ''}".rstrip())
    for w in wrong[:3]: print("   ", *w)
    return 1 if wrong or not any(x[0] for x in r) else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["save"] and len(a) == 3: save(*a[1:])
    elif a[:1] == ["continue"] and len(a) == 3: sys.exit(go_on(*a[1:]))
    elif a[:1] == ["refuse"] and len(a) == 4: sys.exit(go_on(a[2], a[3], a[1]))
    else: sys.exit(__doc__)
