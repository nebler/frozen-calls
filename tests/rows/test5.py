#!/usr/bin/env python3
"""Kept rows of the server's formats, saved by the program of tests/everypoint/guest.c.

  test5.py [COUNT [SEED]]  format 5 (tools/row/ROW5.md): each kept row is what MANIFEST5 says, both readers take it, and today's
                           server continues it to its right end; then both readers say the same about COUNT damaged rows
                           (default 30000). Format 4: both readers and the server refuse each kept row as `format`, it stays
                           as it is, and a call of today's format beside it goes on
  test5.py keep SET        makes a new set with today's runner. Existing sets are never changed
Needs build/bin/everypoint and build/images/probe.elf (tools/server/everypoint.sh). When the server has a newer format, the rows of
format 5 go the way of format 4."""
import collections, hashlib, os, random, shutil, sqlite3, struct, subprocess, sys, tempfile
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(os.path.dirname(here))
sys.path.insert(0, root + "/tools/row"); sys.dont_write_bytecode = True
import row5
sys.path.insert(1, root + "/tools"); import atmost; atmost.programs(200)    # a limit that refuses
# name: the call, the moment to stop at, what its table must say in the end
STORIES = {"waits": ("wait:60000", "0", ["before", "after"]), "answered": ("swallow:1", "1", ["one", "two", "three"]), "last-answer": ("fail:1", "1", ["before"]),
           "clock": ("clock:70000", "0", ["clock ok"] * 3), "computes": ("burn:3", "1", ["burnt"] * 3), "large-request": ("ask:60000", "1", ["n" + "x" * 59926])}
VERDICTS = "ok too_short letters format sum other_namespace other_actor other_build number other_stage cpu clock changes place length answer".split()


def serve(folder, image, **env):
    env = {k: str(v) for k, v in (dict(DURABLE=1, ACTOR="probe", CALLS="", HOURS=30, DB=folder + "/db", LOG=folder + "/log") | env).items()}
    p = subprocess.run([root + "/build/bin/everypoint", image], env=dict(os.environ, **env), capture_output=True, text=True, timeout=60)
    return p.returncode, p.stderr


def query(folder, q, *v):
    db = sqlite3.connect(folder + "/db")
    try: out = db.execute(q, v).fetchall(); db.commit(); return out
    finally: db.close()


def keep(name):
    d = f"{here}/{name}"; os.mkdir(d)
    subprocess.run(["strip", "-o", d + "/probe.elf", root + "/build/images/probe.elf"], check=True); shutil.copy(root + "/build/images/probe.elf.map", d + "/probe.elf.map")
    with open(here + "/MANIFEST5", "a") as m:
        for story, (call, answered, _) in STORIES.items():
            for kill in range(1, 60):  # the first moment at which such a row is there
                with tempfile.TemporaryDirectory() as f:
                    code, _ = serve(f, d + "/probe.elf", CALLS=call, KILL=kill)
                    if code != 137: sys.exit(f"{story}: no such row")
                    try: rows = query(f, "SELECT computer FROM _frozen")
                    except sqlite3.OperationalError: continue
                    if rows and str(rows[0][0][64]) == answered: break
            open(f"{d}/{story}.row", "wb").write(rows[0][0]); m.write(f"{name}/{story}.row {hashlib.sha256(rows[0][0]).hexdigest()} {len(rows[0][0])}\n")


def continues(path, story):
    """Puts the row into the database of a new actor of the same name. Returns what is wrong."""
    b = open(path, "rb").read(); num, due = struct.unpack_from("<2Q", b, 48); image = os.path.dirname(path) + "/probe.elf"
    with tempfile.TemporaryDirectory() as f:
        serve(f, image); query(f, "INSERT INTO _frozen VALUES (?, ?, ?)", num, due, b)
        first = {"answered": ["one"], "computes": ["burnt"], "last-answer": ["before"], "waits": ["before"], "large-request": STORIES[story][2]}.get(story, [])
        for w in first: query(f, "INSERT INTO log (what) VALUES (?)", w)  # what the call had written before it was saved
        code, err = serve(f, image); log = [w for w, in query(f, "SELECT what FROM log ORDER BY id")]
        bad = [] if code == 0 and "refused" not in err else [f"exit {code}: {err[-200:]}"]
        if log != STORIES[story][2]: bad.append(f"its table: {[w[:20] for w in log]}")
        if query(f, "SELECT 1 FROM _frozen"): bad.append("the row was left")
        failed = [c for c, in query(f, "SELECT code FROM _frozen_failed")]
        if failed != (["shop.sold_out"] if story == "last-answer" else []): bad.append(f"recorded: {failed}")
        return bad


def reader(folder):
    if os.uname().sysname == "Darwin": more = ["-framework", "Hypervisor"]
    else:
        play = root + "/tests/conformance/pretend-apple"; more = ["-I" + play, folder + "/pretend.o", "-pthread"]
        subprocess.run(["gcc", "-O1", "-w", "-D_GNU_SOURCE", "-I" + play, "-c", play + "/pretend.c", "-o", folder + "/pretend.o"], check=True)
    r = root + "/runner"
    subprocess.run(["clang" if len(more) == 2 else "gcc", "-O1", "-g", "-w", "-D_GNU_SOURCE", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-I" + r, "-I" + root + "/build/include",
                    root + "/tools/row/row5.c", r + "/row.c", r + "/seal.c", r + "/walls/sha256.c", r + "/wall.c", *more, "-o", folder + "/row5"], check=True)
    if len(more) == 2: subprocess.run(["codesign", "-s", "-", "--entitlements", r + "/ent.plist", "-f", folder + "/row5"], check=True)
    return folder + "/row5"


def damage(r, b):
    """Most damage gets the right sum, or no rule behind the sum would be tried."""
    b = bytearray(b[:-8]); kind = r.randrange(9); n, = struct.unpack_from("<Q", b, 96)
    if kind == 0: b[r.randrange(len(b))] ^= 1 << r.randrange(8)
    elif kind == 1: b[r.randrange(104)] = r.randrange(256)
    elif kind == 2: b[8 * r.randrange(8, 13) + r.randrange(8)] ^= 1 << r.randrange(8)
    elif kind == 3: struct.pack_into("<Q", b, 8 * r.randrange(8, 13), r.choice((0, 1, 2, n - 1, n + 1, 1 << 63, (1 << 64) - 1, 1 << 40)))
    elif kind == 4: b = b[:r.randrange(len(b) + 1)] if r.random() < .5 else b[:r.randrange(130)]
    elif kind == 5: b += bytes(r.randrange(1, 12))
    elif kind == 6: struct.pack_into("<I", b, 104 + 12 * r.randrange(n), r.choice((0, 8191, 8192, WORDS - 1, WORDS, 0xffffffff, r.randrange(WORDS))))
    elif kind == 7: struct.pack_into("<Q", b, 104 + 12 * n, r.choice((0, 7, 8, 65472, 65473, len(b), (1 << 64) - 1)))
    elif 112 + 12 * n < len(b): b[112 + 12 * n + r.randrange(8)] ^= 1 + r.randrange(3)
    b = bytes(b); return b + (struct.pack("<Q", row5.total(b)) if r.random() < .9 else r.randbytes(8))


def refused(path):
    """A row of format 4 in the database of its own actor, beside a call of today. Returns what is wrong."""
    b = open(path, "rb").read(); num, due = struct.unpack_from("<2Q", b, 48); image = os.path.dirname(path) + "/probe.elf"
    with tempfile.TemporaryDirectory() as f:
        serve(f, image); query(f, "INSERT INTO _frozen VALUES (?, ?, ?)", num, due, b)
        code, err = serve(f, image, CALLS="wait:1000"); bad = [] if code == 0 and err.count("refused a saved call: format ") == 1 else [f"exit {code}: {err[-200:]}"]
        if query(f, "SELECT id, due, computer FROM _frozen") != [(num, due, b)]: bad.append("the row did not stay as it was")
        if query(f, "SELECT code FROM _frozen_failed"): bad.append("it was recorded as failed")
        if query(f, "SELECT what FROM log ORDER BY id") != [("before",), ("after",)]: bad.append("the call beside it did not end")
        return bad


def main(a):
    global WORDS
    if a[:1] == ["keep"] and len(a) == 2: return keep(a[1])
    kept = [l.split() for l in open(here + "/MANIFEST5")]; old = [l.split() for l in open(here + "/MANIFEST4")]; bad = 0; r = random.Random(int(a[1]) if len(a) > 1 else 1); count = int(a[0]) if a else 30000
    found = {f"{d}/{f}" for d in os.listdir(here) if d.startswith(("f4-", "f5-")) for f in os.listdir(f"{here}/{d}") if f.endswith(".row")}
    if not kept or not old or found != {n for n, _, _ in kept + old}: bad += 1; print("FAIL files and manifests differ")
    with tempfile.TemporaryDirectory() as t:
        tool = reader(t)
        for n, digest, _ in old:
            b = open(f"{here}/{n}", "rb").read(); wrong = refused(f"{here}/{n}") + (["the file was changed"] if hashlib.sha256(b).hexdigest() != digest else [])
            said = subprocess.run([tool, f"{here}/{n.split('/')[0]}/probe.elf"], input=struct.pack("<I", len(b)) + b[8:40] + b[48:64] + b, stdout=subprocess.PIPE).stdout.decode().split()[3:]
            both = said + [row5.judge(b, *row5.own(b), 1 << 13, 1 << 63)]
            if both != ["format"] * 2: wrong.append(f"the readers say {both}")
            bad += bool(wrong); print("FAIL" if wrong else "ok   refused by name:", n, *wrong)
        for name in sorted({n.split("/")[0] for n, _, _ in kept}):
            good = []
            for n, digest, _ in kept:
                if not n.startswith(name + "/"): continue
                b = open(f"{here}/{n}", "rb").read(); good.append(b); wrong = [] if hashlib.sha256(b).hexdigest() == digest else ["the file was changed"]
                wrong += continues(f"{here}/{n}", n.split("/")[1][:-4]); bad += bool(wrong); print("FAIL" if wrong else "ok  ", n, *wrong)
            head = subprocess.run([tool, f"{here}/{name}/probe.elf"], input=b"", stdout=subprocess.PIPE).stdout.split(); WORDS, most = int(head[0]), int(head[2])
            rows = [(g, g) for g in good]
            for _ in range(count): g = r.choice(good); rows.append((g, damage(r, g)))
            text = b"".join(struct.pack("<I", len(b)) + g[8:40] + g[48:64] + b for g, b in rows)
            p = subprocess.run([tool, f"{here}/{name}/probe.elf"], input=text, stdout=subprocess.PIPE); said = p.stdout.decode().splitlines()[1:]
            mine = [row5.judge(b, g[8:24], g[24:40], g[40:48], *struct.unpack_from("<2Q", g, 48), WORDS, most) for g, b in rows]
            differ = [i for i in range(len(rows)) if i >= len(said) or said[i] != mine[i]]; seen = collections.Counter(said)
            if p.returncode or differ or said[:len(good)] != ["ok"] * len(good) or hex(int(head[1], 16)) != hex(int.from_bytes(good[0][40:48], "little")): bad += 1
            for i in differ[:3]: print("FAIL the readers differ: C", said[i] if i < len(said) else "stopped", "Python", mine[i])
            if count >= 10000 and [v for v in VERDICTS if not seen[v]]: bad += 1; print("FAIL never seen:", [v for v in VERDICTS if not seen[v]])
            print(f"{name}: damaged={count} differ={len(differ)}", dict(seen))
    print("ROWS5", "FAILED" if bad else "passed"); return bool(bad)


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
