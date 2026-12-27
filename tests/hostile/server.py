#!/usr/bin/env python3
"""A hostile actor (talk.c) against the whole server with a stand-in for Rivet, compiled with the address checker.

usage: server.py [SEEDS]        needs build/bin/everypoint-checked (tests/everypoint/build.sh; on Linux tools/server/everypoint.sh)
Judged: the server lives and ends in order, the checker says nothing, and the honest calls beside the hostile ones are answered and
have written what they always write. Four servers at a time. Exits with 1 if something was found."""
import fcntl, os, re, shutil, sqlite3, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE)); SERVER = os.environ.get("SERVER", ROOT + "/build/bin/everypoint-checked")
SETTINGS = {"not saved": dict(), "saved": dict(DURABLE=1), "saved, with everything": dict(DURABLE=1, FROZEN_EFFECTS=1, FROZEN_SKIP_READS=1, FROZEN_JOIN_END=1, FROZEN_JOIN_WAIT=1, FROZEN_PLANS=1, FROZEN_EXAMPLES=8),
            "pages locked": dict(FROZEN_LOCK_PAGES=1), "saved, pages locked": dict(DURABLE=1, FROZEN_LOCK_PAGES=1, FROZEN_EXAMPLES=8)}
if sys.platform == "darwin": SETTINGS = {k: v for k, v in SETTINGS.items() if "FROZEN_LOCK_PAGES" not in v}  # pages are not locked on a Mac, see README.md


def image(folder):
    out = folder + "/talk.elf"; free = "clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w".split()
    for f in ("runner/kernel.c", "runner/boot.S", "tests/hostile/talk.c"): subprocess.run(free + ["-c", f"{ROOT}/{f}", "-o", f"{folder}/{os.path.basename(f)}.o"], check=True)
    subprocess.run(["ld.lld", "-T", ROOT + "/runner/link.ld", "--defsym=BASE=0x40200000", "--defsym=HEAP=0x60000"] + [f"{folder}/{f}.o" for f in ("boot.S", "kernel.c", "talk.c")] + ["-o", out], check=True)
    names = dict((l.split()[-1], l.split()[0]) for l in subprocess.run([shutil.which("llvm-nm") or "nm", out], capture_output=True, text=True, check=True).stdout.splitlines())
    open(out + ".map", "w").write(f"40200000 {names['__rw']} {names['__ram_end']}\n"); return out


def life(elf, calls, **settings):
    with tempfile.TemporaryDirectory() as f:
        env = {k: str(v) for k, v in dict(os.environ, ACTOR="probe", CALLS=calls, DB=f + "/db", LOG=f + "/log", FROZEN_CPU_MS=300, UBSAN_OPTIONS="print_stacktrace=1", **settings).items()}
        try: p = subprocess.run([SERVER, elf], env=env, capture_output=True, timeout=100)
        except subprocess.TimeoutExpired: return "it never ends", [], [], ""
        err = p.stderr.decode(errors="replace"); db = sqlite3.connect(f + "/db"); q = lambda s: db.execute(s).fetchall(); tables = {n for n, in q("SELECT name FROM sqlite_master WHERE type = 'table'")}
        rows = [w for w, in q("SELECT what FROM log ORDER BY id")] if "log" in tables else []; left = q("SELECT count(*) FROM _frozen")[0][0] if "_frozen" in tables else 0; db.close()
        heard = [l for l in open(f + "/log", errors="replace").read().splitlines() if l.split()[:1] and l.split()[0] in ("ok", "error", "unanswered")]
        bad = "the address checker: " + re.search(r"(ERROR: .*|runtime error.*)", err)[0][:150] if re.search(r"ERROR: |runtime error", err) else f"exit {p.returncode}: {err[-200:]}" if p.returncode else ""
        return bad, heard, rows, f"{left} rows left"


def main():
    seeds = int(sys.argv[1]) if sys.argv[1:] else 60; found, known = {}, {}  # known: README.md describes it
    if not os.path.exists(SERVER): print(f"NOT RUN: {os.path.relpath(SERVER, ROOT)} is not there"); return 2
    if os.environ.get("HOSTILE_TRACE"):
        with open(os.environ["HOSTILE_TRACE"], "a") as t: t.write("part server\n"); t.flush(); os.fsync(t.fileno()); getattr(fcntl, "F_FULLFSYNC", None) and fcntl.fcntl(t, fcntl.F_FULLFSYNC)
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool:
        elf = image(folder); jobs = [(name, seed) for name in SETTINGS for seed in range(seeds)]; answered = 0
        def talk(job):
            name, seed = job; n = 1000 * seed; return job, life(elf, ",".join([f"honest:{n + 900}", f"talk:{n + 1}", f"talk:{n + 2}", f"honest:{n + 901}", f"talk:{n + 3}", f"talk:{n + 4}"]), **SETTINGS[name])
        for (name, seed), (bad, heard, rows, left) in pool.map(talk, jobs):
            n = 1000 * seed; answered += len(heard)
            for h in (n + 900, n + 901):
                if not bad and f"ok {h}" not in heard: bad = f"honest call {h} heard something else: {heard}"[:300]
                if not bad and [w for w in rows if w // 10 == h] != [h * 10 + k for k in range(6)]: bad = f"honest call {h} did not write what it always writes"
            if not bad and len(heard) != 6: bad = f"{len(heard)} of 6 callers got an answer"
            if bad: found.setdefault(bad.split(":")[0], f"{name}, seed {seed}: {bad}")
        print(f"{'ok   ' if not found else '     '} {len(jobs)} servers with nonsense for requests, beside honest calls; {answered} callers answered")
        want = "user.actor_crashed"
        for name in ("not saved", "saved"):
            for reason in (1002, 1001, 1000, 7):
                bad, heard, rows, left = life(elf, f"trap:{reason},honest:5", **SETTINGS[name])
                if bad or "ok 5" not in heard: found[f"{name}, trap -{reason}"] = f"{name}, trap -{reason}: {bad or heard}"
                elif not any(want in h for h in heard) or left != "0 rows left": known[reason, name] = f"{name}: a program that ends with trap -{reason} crashed, and its caller hears {[h for h in heard if h != 'ok 5']}, {left}"
    for f in known.values(): print("known", f)
    for f in found.values(): print("FOUND", f)
    return bool(found)


sys.exit(main())
