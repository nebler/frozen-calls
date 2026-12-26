#!/usr/bin/env python3
"""The watcher of a pool (calls/watching.c) as an actor of the real server, against the stand-in for Rivet.

usage: watcher.py [first] [work] [doubt] [job] [leaves] [fenced] [forged] [absent] [gap]
  first    a new pool: the server is stopped, or Rivet takes the watcher away, at every moment until it takes actors. Requests keep coming,
           and the engine may never have heard of its job, which is overdue at the next start and runs before the request that caused it.
           It says "stored" only when its own alarm would start it again
  work     names come, come again, and go, some by an old number; the server is stopped at every moment. Afterwards exactly the
           names that were told "stored" and did not go are visited, in time and again, by their present number
  doubt    the reply to every commit is lost, or the commit is refused
  job      its repeating job cannot be set, once or up to six times in a row; at the seventh it stops
  leaves   the server is told to go at every moment
  forged   somebody without the key sends: no row comes and none goes
  absent   an actor of a row does not exist: its row stays, and it is visited more and more rarely, at last once an hour
  fenced   another server starts a new life of it at every moment: this one writes nothing more and says stored to nobody
  gap      KNOWN TO FAIL, calls/README.md says why: the engine takes a new watcher away by itself in the moment in which that asks to
           sleep, and then the server dies before its alarm has left it. Asked for by name it is red. Among all modes it is reported and does
           not count, but once it no longer fails the run is red: then the story belongs to `first`
The stand-in itself breaks off if "stored" is said without a row, or before the engine has the alarm.   JOBS=n (4), SERVER=file, STEP=n: every n-th story"""
import os, re, sqlite3, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run import SERVER, IMAGE, START, KEY, cbor


GAP = "it takes actors although the engine has no alarm"


class Pool:
    def __init__(self, f): self.f, self.clock, self.n, self.bad, self.log = f, START, 0, [], ""

    def run(self, asks, kill=0, **env):
        self.n += 1; script = f"{self.f}/{self.n}.script"
        with open(script, "w") as o:
            for i, (when, action, whom, x) in enumerate(asks):
                args = b"\x82" + cbor(whom) + (b"" if isinstance(x, str) else cbor(x))
                o.write("\t".join([str(when), "raw", whom, str(i), action, args.hex(), x if isinstance(x, str) else "-"]) + "\n")
        open(self.f + "/log", "w").close()
        e = dict(os.environ, DB=self.f + "/db", LOG=self.f + "/log", KILL=str(kill), SCRIPT=script, HIST=self.f + "/hist", SERVER=f"s{self.n}", CLOCK=str(self.clock), ACTOR="_frozen_watcher", FROZEN_WATCHER="1", FROZEN_KEY=KEY, WATCHER="ok", **{k: str(v) for k, v in env.items()})
        p = subprocess.run([SERVER, IMAGE], env=e, capture_output=True, text=True, timeout=20); self.log = open(self.f + "/log").read()
        if p.returncode not in (0, 137): self.bad.append((p.stderr.strip().splitlines() or ["?"])[-1][:200])
        for l in re.findall(r" at (\d+)", self.log): self.clock = max(self.clock, int(l) * 10**6)
        self.clock += 10**9; return p.returncode == 137

    def told(self): return {m[1]: int(m[2]) for m in re.finditer(r"answer _store (\S+) ok (\d+)", self.log) if int(m[2])}
    def moments(self): return int(re.search(r"moments (\d+)", self.log)[1])
    def self_(self):
        db = sqlite3.connect(self.f + "/db"); r = db.execute("SELECT ready, life FROM _watch_self").fetchall() if db.execute("SELECT 1 FROM sqlite_master WHERE name = '_watch_self'").fetchall() else []; db.close(); return r[0] if r else (0, 0)

    def ready(self):
        """Somebody asks, then waits for 8 s and asks again. In between the alarm can start it, if the engine has one."""
        for i in range(6):
            if self.self_()[0]: return True
            self.run([] if i % 2 else [(0, "_store", "zero", 30000)], FOR=8000)
            self.clock += 5 * 10**9
        return False


def asks(): return [(0, "_store", "a", 30000), (0, "_store", "b", 30000), ("+20", "_store", "c", 40000), ("+40", "_store", "b", 35000), ("+60", "_remove", "a", "last"), ("+60", "_remove", "b", "first"), ("+80", "_store", "d", 20000), ("+80", "_remove", "d", "last"), ("+100", "_store", "a", 30000), ("+200", "_store", "e", 30000)]


def after(p, told, removed):
    """Nobody asks any more. For 70 s: who is visited, when, by which number?"""
    db = sqlite3.connect(p.f + "/db"); rows = {w: (n, d) for w, n, d in db.execute("SELECT whom, nr, due FROM _watch")}; db.close(); p.run([], FOR=70000); bad = p.bad
    seen = {}
    for w, n, t in re.findall(r"visits (\S+) (\d+) at (\d+)", p.log): seen.setdefault(w, []).append((int(n), int(t)))
    for w, n in told.items():
        if w not in rows and w not in removed: bad.append("a name that was told stored is gone")
        if w in rows and rows[w][0] < n: bad.append("an old number took the place of a new one")
    for w, (n, due) in rows.items():
        if w not in seen: bad.append("a name with a row is not visited"); continue
        if {x for x, _ in seen[w]} != {n}: bad.append("a visit with another number")
        first = min(t for _, t in seen[w])
        if first < due: bad.append("a visit too early")
        if first > max(due, p.start) + 7500: bad.append("a visit too late")
        gaps = [b - a for (_, a), (_, b) in zip(seen[w], seen[w][1:])]
        if any(g < 10000 for g in gaps) or any(g > 12000 for g in gaps) or len(gaps) < 1: bad.append("visits that do not come every 10 s")
    if set(seen) - set(rows): bad.append("somebody without a row is visited")
    return bad


def begin(f, need=True):
    p = Pool(f)
    if need and not p.ready(): p.bad.append("the watcher never takes actors")
    return p


def counts(k):
    with tempfile.TemporaryDirectory() as f: p = begin(f); p.run(asks(), FOR=300); return p.moments() if k == "m" else int(re.search(r"commits (\d+)", p.log)[1])


def play(job):
    kind, k, x = job
    with tempfile.TemporaryDirectory() as f:
        if kind == "first":
            p = Pool(f); beat = [(f"+{i * int(x)}" if i else 0, "_store", f"q{i}", 30000) for i in range(3)]
            away = isinstance(x, str)
            if not p.run(beat, 0 if away else k, ALARMLOST=1, FOR=9000, **(dict(SLEEP=k) if away else {})) and not re.search("asks to sleep|slept", p.log): p.bad.append("it never asks the engine")
            told = p.told(); p.clock += 6 * 10**9; p.run(beat, ALARMLOST=1, FOR=9000)  # its job is overdue now, but a request starts it
            if told or p.told(): p.bad.append(GAP)
            if not away: p.clock += 6 * 10**9; p.run(beat, k, FOR=9000); p.clock += 6 * 10**9; p.run(beat, ALARMLOST=1, FOR=9000)  # now the engine answers, up to moment k
            if not p.ready(): p.bad.append("the watcher never takes actors")
            p.run([(0, "_store", "z", 30000)], FOR=300)
            if "z" not in p.told(): p.bad.append("a watcher that is ready does not take an actor")
            return job, p.bad
        if kind == "gap":
            p = Pool(f); p.run([(0, "_store", "a", 30000)], ALARMLOST=1, TAKEN=1, FOR=9000)
            if "slept" not in p.log: return job, ["the test does not reach the moment"]
            p.clock += 6 * 10**9; p.run([(0, "_store", "b", 30000)], ALARMLOST=1, FOR=9000)
            if p.self_()[0] or p.told(): p.bad.append(GAP)
            return job, p.bad
        if kind == "job":
            p = Pool(f); p.run([(0, "_store", "a", 30000), ("+6000", "_store", "b", 30000)], JOBFAIL=k, FOR=9000); asked = p.log.count("job failed")
            if asked != min(k, 7): p.bad.append(f"the job was refused {asked} times")
            if k < 7 and not re.search("asks to sleep|slept", p.log): p.bad.append("it gives up although its job could be set")
            if p.self_()[1] != 1: p.bad.append("it began a new life")
            if k < 7 and not p.ready(): p.bad.append("the watcher never takes actors")
            return job, p.bad
        p = begin(f); env = dict(FOR=300)
        if kind == "forged":  # somebody without the key: no row comes and none goes
            rows = lambda: (lambda db: (db.execute("SELECT * FROM _watch ORDER BY whom").fetchall(), db.close())[0])(sqlite3.connect(f + "/db"))
            p.run([(0, "_store", "a", 30000)], FOR=300); before = rows()
            if "a" not in p.told(): p.bad.append("a good seal was refused")
            p.run([(0, "_store", "e", 30000)] if x == "_store" else [(0, "_remove", "a", "last")], FORGE=1, FOR=300)
            if rows() != before or p.told(): p.bad.append(f"a forged {x} was taken")
            if not re.search(f"answer {x} . error", p.log): p.bad.append(f"a forged {x} was not refused")
            return job, p.bad
        if kind == "absent":
            p.run([(0, "_store", "a", 30000), (0, "_store", "b", 30000)], FOR=300); p.run([], FOR=4 * 3600000, ABSENT="a"); at = {w: [int(t) for v, t in re.findall(r"visits (\S+) \d+ at (\d+)", p.log) if v == w] for w in "ab"}; gap = {w: [y - z for z, y in zip(t, t[1:])] for w, t in at.items()}
            want = [min(10 * 2 ** (i + 1), 3600) for i in range(len(gap["a"]))]
            if len(gap["a"]) < 9 or any(not w * 1000 <= g <= w * 1000 + 1500 for g, w in zip(gap["a"], want)): p.bad.append(f"visits to nobody do not become rarer: {gap['a']}")
            if len(gap["b"]) < 1300 or max(gap["b"]) > 12000: p.bad.append("the others wait because of it")
            if len(sqlite3.connect(f + "/db").execute("SELECT 1 FROM _watch").fetchall()) != 2: p.bad.append("a row went without the word of its actor")
            p.run([], FOR=300)
            if "visits a" not in p.log: p.bad.append("a new life does not visit it at once")
            return job, p.bad
        if kind == "doubt": env["LOSE"] = f"{k}:{x}"
        if kind == "leaves": env = dict(LEAVE=k, FOR=30000)  # longer than Rivet waits before it cuts
        if kind == "fenced":  # what is in the tables when the other life begins is what must be there at the end
            env |= dict(MEDDLE=k, MEDDLE_SQL="BEGIN IMMEDIATE; UPDATE _watch_self SET life = life + 1, who = x'00'; CREATE TABLE _sim_then AS SELECT * FROM _watch; COMMIT")
            p.run(asks(), **env); db = sqlite3.connect(f + "/db"); q = lambda s: db.execute(s).fetchall()
            if q("SELECT count(*) FROM sqlite_master WHERE name = '_sim_then'") == [(1,)]:
                if q("SELECT * FROM _watch ORDER BY whom") != q("SELECT * FROM _sim_then ORDER BY whom"): p.bad.append("a server that was replaced still wrote")
                if q("SELECT count(*) FROM _sim_told WHERE nr > (SELECT last FROM _watch_self)") != [(0,)]: p.bad.append("a server that was replaced says stored")
            db.close(); return job, p.bad
        p.run(asks(), k if kind == "work" else 0, **env); told = p.told(); removed = set(re.findall(r"ask _remove (\S+)", p.log)); log = p.log
        if kind == "leaves" and "answer" not in log and k > 40: p.bad.append("nobody was answered")
        if kind != "work" and log.count("ask ") != log.count("answer "): p.bad.append("somebody got no answer")
        if kind == "leaves" and "cut\n" in log: p.bad.append("it holds the server until it is cut off")
        if kind == "doubt" and "e" not in told and k < x_commits: p.bad.append("after one commit in doubt it takes nobody any more")
        if kind == "work":  # the next life goes on counting
            db = sqlite3.connect(f + "/db"); most = db.execute("SELECT max(nr) FROM _sim_told").fetchone()[0] or 0; db.close(); p.run([(0, "_store", "c", 40000)], FOR=300); told |= p.told()
            if p.told().get("c", 0) <= most: p.bad.append("a number is used twice")
        p.start = p.clock // 10**6 + 5000; bad = after(p, told, removed)
        return job, sorted(set(bad))


def main(name):
    global x_commits
    t = time.time(); m = counts("m"); x_commits = counts("c")
    jobs = {"first": [("first", k, x) for k in range(1, 60) for x in (300, 4900, "300")], "work": [("work", k, 0) for k in range(0, m + 1)],
            "doubt": [("doubt", k, h) for k in range(1, x_commits + 1) for h in ("lost", "refused")], "leaves": [("leaves", k, 0) for k in range(1, m, 2)], "fenced": [("fenced", k, 0) for k in range(8, m)], "job": [("job", k, 0) for k in (0, 1, 2, 6, 7, 20)], "absent": [("absent", 0, 0)], "gap": [("gap", 0, 0)]}.get(name, [("forged", 0, "_store"), ("forged", 0, "_remove")])[::int(os.environ.get("STEP", 1)) if name not in ("forged", "absent") else 1]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool: got = list(pool.map(play, jobs))
    bad = [g for g in got if g[1]]
    if name == "gap" and not sys.argv[1:]:
        known = [GAP in b for _, b in got] == [True]; print("gap: " + ("still open, as calls/README.md says; it does not count" if known else f"RED, no longer as calls/README.md says: {bad}")); return not known
    print(f"{name}: {'RED' if bad else 'green'}, {len(got)} stories, {len(bad)} went wrong in {time.time() - t:.0f} s")
    for j, b in bad[:3]: print("   ", *j, "->", "; ".join(b)[:300])
    return bool(bad)


if __name__ == "__main__": sys.exit(max([main(n) for n in sys.argv[1:] or ("first", "work", "doubt", "job", "leaves", "fenced", "forged", "absent", "gap")]))
