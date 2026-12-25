#!/usr/bin/env python3
"""Many calls and many actors (actor A15 to A17). All times are simulated; the counts are what matters.

  sim/scale.py [busy] [wakes] [query] [sparse]      all without a name. Exit code 1 if a limit is broken.

A server here has one processor. It computes in slices of 10 ms, one actor after the other. It has at most 64 saved calls in
memory, and starts at most 64 actors at the same time. The rest waits in rows."""
import collections
import heapq
import itertools
import multiprocessing
import sqlite3
import sys

import run
import today
from run import MS, S, C, check, decisions

SLICE, LOADED, CALLS = 10 * MS, 64, 2000


class Worker(C.Server):
    def __init__(self, *args):
        self.queue, self.loaded, self.ready, self.working = collections.deque(), 0, collections.deque(), None
        self.bytes, self.opening, self.to_open = {}, set(), {}
        self.turns, self.waits, self.most, self.reads = collections.Counter(), collections.defaultdict(int), {"loaded": 0, "opening": 0}, 0
        super().__init__(*args)

    # Starting actors, 64 at a time.
    def on_start(self, actor, gen, default=None):
        if actor not in self.actors and len(self.opening) >= LOADED:
            self.to_open[actor] = gen
        else:
            super().on_start(actor, gen, default)

    def open(self, actor, gen, only_if):
        self.opening.add(actor)
        self.most["opening"] = max(self.most["opening"], len(self.opening))
        super().open(actor, gen, only_if)

    def opened(self, result, actor, id, only_if):
        if result:
            for call, row in result[1].items():
                row["payload"] = row["payload"] and "row"
        super().opened(result, actor, id, only_if)
        self.opening.discard(actor)
        while self.to_open and len(self.opening) < LOADED:
            nxt = next(iter(self.to_open))
            self.on_start(nxt, self.to_open.pop(nxt))

    # The decisions only see a handle. The bytes are in memory from the read of the row to the next commit.
    def tell(self, actor, id, event, **f):
        if event == "effect" and "payload" in f["op"]:
            self.bytes[actor, f["call"]] = f["op"]["payload"]
            f["op"]["payload"] = "row"
        super().tell(actor, id, event, **f)

    def do_commit(self, actor, slot, ticket, c):
        if c.get("payload"):
            c = dict(c, payload=self.bytes.pop((actor, c["call"])))
        super().do_commit(actor, slot, ticket, c)

    def do_run(self, actor, slot, call, run, row):
        op = self.w.programs[call][row["step"]]
        slot["runs"][call, run] = self.w.now
        self.queue.append({"actor": actor, "slot": slot, "call": call, "run": run, "row": row, "op": op, "left": op["compute"]})
        self.fill()

    def live(self, j):
        return self.actors.get(j["actor"]) is j["slot"] and (j["call"], j["run"]) in j["slot"]["runs"]

    def fill(self):
        while self.queue and self.loaded < LOADED:
            j = self.queue.popleft()
            if self.live(j):
                self.loaded += 1
                self.most["loaded"] = max(self.most["loaded"], self.loaded)
                self.read(j)

    def read(self, j):
        if j["row"]["payload"] != "row":
            return self.have(None, j)
        self.reads += 1
        self.w.transaction(self, lambda: self.w.storage.actor(j["actor"])["rows"][j["call"]]["payload"], self.have, j)
        self.after(self.w.limits["commit"], self.read_again, j)

    def read_again(self, j):
        if j["row"]["payload"] == "row" and self.live(j):
            self.read(j)

    def have(self, payload, j):
        if payload is not None and j["row"]["payload"] != "row":
            return
        j["row"] = dict(j["row"], payload=payload)
        j["before"] = dict(self.turns)
        self.ready.append(j)
        self.work()

    def work(self):
        while self.ready and not self.working:
            j = self.ready.popleft()
            if not self.live(j):
                self.unload()
                continue
            if "before" in j:  # how many turns did any other actor get while this one was ready?
                before = j.pop("before")
                self.waits[j["actor"]] = max(self.waits[j["actor"]], max((n - before.get(a, 0) for a, n in self.turns.items() if a != j["actor"]), default=0))
            self.working = j
            self.turns[j["actor"]] += 1
            step = min(SLICE, j["left"])
            j["left"] -= step
            self.w.computed_ns += step
            self.after(step, self.sliced, j)

    def sliced(self, j):
        self.working = None
        if not self.live(j):
            self.unload()
        elif j["left"]:
            self.ready.append(j)
        else:
            self.unload()
            self.computed(j["actor"], j["slot"], j["call"], j["run"], j["row"], j["op"])
        self.work()

    def stop_run(self, slot, key):
        """Only the slices count as computing, not the time in the queue."""
        slot["runs"].pop(key)

    def under_way(self):
        """Computing that is neither saved nor lost yet."""
        return sum(j["op"]["compute"] - j["left"] for j in [*self.ready, *([self.working] if self.working else [])] if self.live(j))

    def unload(self):
        self.loaded -= 1
        self.fill()


def judge(w, limit):
    """Ends the story and lets the one checker judge it. Returns its broken rules."""
    w.heal()
    w.run(w.now + limit)
    result = w.result(run.VERSIONS, (), limit)
    result[0]["disturbed"] = True
    return check.judge(*run.disturbed_moves(result))


def percent(values, p):
    return sorted(values)[min(len(values) - 1, int(len(values) * p))] / S


# ---- A15: one very busy actor beside quiet ones
def busy(rules=decisions, most=100, during=20):
    """2,000 calls for one actor in 20 s, five times as many as fit. 20 quiet actors get a short call every second."""
    rules.Actor.most = most
    w = C.World(1, rules, servers=1, server=Worker, limits={"patience": 1000 * S})
    peak, hot = 0, [{"kind": "saved", "compute": 20 * MS}, {"kind": "saved", "compute": 20 * MS}, {"kind": "ended", "compute": 10 * MS}]
    for i in range(CALLS):
        w.add_call("h%d" % i, "hot", hot)
        w.at(i * during * S // CALLS + 2 * S, w.ask, "h%d" % i, "hot", 1)
    quiet = {}
    for i in range(20 * during):
        call = "q%d" % i
        quiet[call] = i * S // 20 + 2 * S
        w.add_call(call, "quiet%d" % (i % 20), [{"kind": "ended", "compute": 5 * MS}])
        w.at(quiet[call], w.ask, call, "quiet%d" % (i % 20), 3)
    for a in range(20):  # the actors are awake before it starts
        w.add_call("w%d" % a, "quiet%d" % a, [{"kind": "ended", "compute": MS}])
        w.ask("w%d" % a, "quiet%d" % a, 9)
    for _ in range((during + 2) * 10):
        w.run(w.now + 100 * MS)
        peak = max(peak, sum(r["state"] not in ("ended", "forgotten") for r in w.storage.actor("hot")["rows"].values()))
        if peak > 500:  # far over every limit: the rest of the story says nothing new, and takes long
            return {"stopped after": "%d s" % (w.now // S), "turned away": 0, "of these saved anyway": 0, "most open": peak, "quiet: most turns of others while ready": 0, "broken": []}
    s = w.servers["s1"]
    v = judge(w, 200 * S)
    turned = [x["call"] for x in w.rec.lines if x["event"] == "heard" and x.get("fault") == "busy"]
    accepted = {x["call"] for x in w.rec.lines if x["writer"] == "journal" and x["event"] == "accepted"}
    late = [w.ended_at.get(c, w.now) - t for c, t in quiet.items()]
    return {"accepted": sum(c[0] == "h" for c in accepted), "turned away": len(turned), "of these saved anyway": len(set(turned) & accepted),
            "most open": peak, "quiet: most turns of others while ready": max(n for a, n in s.waits.items() if a != "hot"),
            "quiet: p50": percent(late, 0.5), "quiet: p99": percent(late, 0.99), "broken": v.rules}


# ---- A16: ten thousand saved calls that are due at the same moment, after a restart
def wakes(actors, calls=10_000, servers=4):
    decisions.Actor.most = 1_000_000
    w = C.World(1, decisions, servers=servers, server=Worker, limits={"keep": 10_000 * S})
    during = 40 * S if actors > 1 else 240 * S  # one actor sends one commit at a time
    due = during + 60 * S
    for i in range(calls):
        call = "c%d" % i
        w.add_call(call, "a%d" % (i % actors), [{"kind": "saved", "compute": MS}, {"kind": "waiting", "compute": 0, "wait": 0},
                                                {"kind": "saved", "compute": MS}, {"kind": "ended", "compute": MS}])
        w.at(S + i * during // calls, w.ask, call, "a%d" % (i % actors), 3)
    # The same wall time for all: the wait is what is left until then.
    for ops in w.programs.values():
        ops[1] = Until(ops[1], w, due)
    w.run(due - 10 * S)
    saved = sum(r["state"] == "waiting" for a in w.storage.actors.values() for r in a["rows"].values())
    for name in list(w.servers):
        w.stop(name)
    w.run(due + S)
    new = [w.servers[w.add_server()] for _ in range(servers)]
    while len(w.ended_at) < calls and w.now < due + 1000 * S:
        w.run(w.now + S)
    done = max(w.ended_at.values()) - due - S
    v = judge(w, 100 * S)
    ends = collections.Counter(x["call"] for x in w.rec.lines if x["writer"] == "journal" and x["event"] == "ended")
    return {"saved and due": saved, "ended": len(ends), "ended twice": sum(n > 1 for n in ends.values()),
            "most loaded": max(s.most["loaded"] for s in new), "most starting": max(s.most["opening"] for s in new),
            "all done after": done / S, "broken": v.rules}


class Until(dict):
    """A wait until one moment, however long that is when the call gets there."""
    def __init__(self, op, w, due):
        super().__init__(op)
        self.w, self.due = w, due

    def __getitem__(self, key):
        return max(0, self.due - self.w.now) if key == "wait" else super().__getitem__(key)


def pages(rows=10_000, page=64, cursor="due, call"):
    """The query for this, on real SQLite: pages of 64 rows that are all due at the same moment, while finished ones disappear."""
    db = table(rows, lambda i: 5)
    seen, last = [], (0, "")
    while True:
        got = db.execute("SELECT due, call FROM calls WHERE state = 'waiting' AND due <= 9 AND (%s) > (%s) ORDER BY due, call LIMIT ?" % (
            cursor, ", ".join("?" * len(cursor.split(",")))), (*last[:len(cursor.split(","))], page)).fetchall()
        if not got:
            return {"rows": rows, "read": len(seen), "skipped": rows - len(set(seen)), "read twice": len(seen) - len(set(seen))}
        seen += [c for _, c in got]
        last = got[-1]
        db.executemany("UPDATE calls SET state = 'ended', due = NULL WHERE call = ?", [(c,) for _, c in got[::2]])


def table(rows, due):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE calls (call TEXT PRIMARY KEY, state TEXT NOT NULL, due INTEGER, payload BLOB) WITHOUT ROWID")
    db.execute("CREATE INDEX next_due ON calls (due, call) WHERE state = 'waiting'")
    db.executemany("INSERT INTO calls VALUES (?, 'waiting', ?, NULL)", (("c%07d" % i, due(i)) for i in range(rows)))
    return db


# ---- A17: a million quiet actors, ten of them due
def sparse(quiet):
    decisions.Actor.most = 1000
    w = C.World(1, decisions, servers=4, server=Worker)
    for i in range(10):
        w.add_call("c%d" % i, "a%d" % i, [{"kind": "saved", "compute": MS}, {"kind": "waiting", "compute": 0, "wait": 60 * S},
                                          {"kind": "saved", "compute": MS}, {"kind": "ended", "compute": MS}])
        w.at(S + i * 100 * MS, w.ask, "c%d" % i, "a%d" % i, 3)
    for i in range(quiet):  # each has a call that waits for next week
        name = "q%d" % i
        w.placement.alarms[name] = ((1, 1), C.WALL + 600_000 * S + i)
        w.placement.later.append((C.WALL + 600_000 * S + i, name, (1, 1)))
    heapq.heapify(w.placement.later)
    w.run(30 * S)
    asleep = sum(len(s.actors) for s in w.servers.values()) == 0
    p = w.placement
    looked, starts = p.looked, p.starts
    w.run(90 * S)
    done = len(w.ended_at)
    return {"quiet": quiet, "all asleep before": asleep, "alarms looked at in 60 s": p.looked - looked, "actors started": p.starts - starts, "calls done": done}


def query(rows=1_000_000):
    db, steps = table(rows, lambda i: i + 1), itertools.count()
    sql = "SELECT call, due FROM calls WHERE state = 'waiting' AND due <= 10 ORDER BY due, call LIMIT 64"
    plan = " / ".join(r[3] for r in db.execute("EXPLAIN QUERY PLAN " + sql))
    db.set_progress_handler(lambda: next(steps) and 0, 1)
    found = len(db.execute(sql).fetchall())
    small = next(steps)
    db.execute("SELECT count(*) FROM calls WHERE due <= 10 AND payload IS NULL").fetchall()
    return {"rows": rows, "found": found, "plan": plan, "SQLite's steps": small, "steps of a full scan": next(steps) - small}


def show(name, r):
    print("  %-34s %s" % (name, ", ".join("%s: %s" % (k, "%.2f s" % v if isinstance(v, float) else v) for k, v in r.items())), flush=True)
    return r


def main():
    parts, fine = sys.argv[1:] or ["busy", "wakes", "sparse"], []
    if "busy" in parts:
        print("A15: one busy actor, 20 quiet ones, at most 100 open calls for each")
        r = show("reference", busy())
        fine += [r["most open"] <= 100, r["of these saved anyway"] == 0, r["turned away"] > 0, r["quiet: most turns of others while ready"] <= 2, not r["broken"]]
        if not all(fine):  # the comparisons below take long and cannot make it good again
            print("BROKEN: %s" % fine)
            return 1
        r = show("planted: no limit", busy(most=10**9))
        fine += [r["most open"] > 100]
        r = show("planted: all calls at once (today)", busy(rules=today, during=8))
        fine += [r["quiet: most turns of others while ready"] > 2]
    if "wakes" in parts:
        print("A16: 10,000 calls due at the same moment, all servers restarted")
        shapes = (10_000, 100, 1)
        with multiprocessing.Pool(2) as pool:
            results = pool.map(wakes, shapes, chunksize=1)
        for actors, r in zip(shapes, results):
            show("%d actors" % actors, r)
            fine += [r["saved and due"] == r["ended"] == 10_000, not r["ended twice"], r["most loaded"] <= LOADED, r["most starting"] <= LOADED, not r["broken"]]
    if "wakes" in parts or "query" in parts:
        r = show("the query, SQLite " + sqlite3.sqlite_version, pages())
        fine += [r["skipped"] == r["read twice"] == 0]
        fine += [show("planted: next page by due only", pages(cursor="due"))["skipped"] > 0]
    if "sparse" in parts:
        print("A17: quiet actors, ten due")
        for n in (1000, 1_000_000):
            r = show("%d quiet" % n, sparse(n))
            fine += [r["all asleep before"], r["actors started"] == r["calls done"] == 10, r["alarms looked at in 60 s"] <= 100]
        r = show("one actor, the query", query())
        fine += [r["found"] == 10, "SCAN" not in r["plan"], r["SQLite's steps"] < 1000]
    print("all limits hold" if all(fine) else "BROKEN: %s" % fine)
    return 0 if all(fine) else 1


if __name__ == "__main__":
    sys.exit(main())
