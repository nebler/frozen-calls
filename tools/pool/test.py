#!/usr/bin/env python3
"""Tests journal.c, the collecting in pool.py and the judge together, without an engine: the server with the journal against
the stand-in of tests/everypoint, killed after each commit and started again under another name. Then planted faults.
Needs build/bin/journal-sim and journal-early (README.md). IMAGE=file as for agent.py."""
import asyncio, collections, json, os, sqlite3, subprocess, sys, tempfile
sys.dont_write_bytecode = True
from concurrent.futures import ThreadPoolExecutor
import pool
from pool import H, ROOT, check
IMAGE = os.environ.get("IMAGE", ROOT + "/build/move/waiter.elf")


SERVER = {}  # name of a server: another program for it


class M:
    def __init__(self, name): self.name = name


class T:
    numbers, frames, open, engine, stamp, versions, end, stop, gone, gone_at = False, False, "SELECT id FROM _frozen", 0, "t", {"test": "stand-in"}, 60, 7, {}, {}


class Story(pool.Run):
    def __init__(self, folder, calls):
        self.t = T(); self.t.out = folder
        super().__init__(self.t, "sim", M("X"), M("Y")); self.folder, self.numbers, self.ids, self.visited = folder, [f"{c}-a0" for c in calls], {"a0": ""}, 1 << 62

    def serve(self, name, kill=0, first=False, **more):
        f = self.folder; r, w = os.pipe()
        env = dict(os.environ, DURABLE="1", DB=f + "/db", LOG=f + "/log", POOL_RUN=self.pool, POOL_SERVER=name, POOL_KILL=str(kill), **more,
                   CALLS=",".join(f"{n.split('-')[0]}:#{n}#" for n in self.numbers) if first else "")
        with open(f"{f}/{name}.jsonl", "w") as h:
            p = subprocess.run(["/bin/sh", "-c", 'exec "$0" "$1" 3>&1', f"{ROOT}/build/bin/{SERVER.get(name, 'journal-sim')}", IMAGE], env=env, stdout=h, stderr=subprocess.DEVNULL, timeout=60)
        self.lines += map(json.loads, open(f"{f}/{name}.jsonl"))
        return p.returncode

    async def read(self, key, q): return [list(r) for r in sqlite3.connect(self.folder + "/db").execute(q)]


def story(calls, kill, plain={}, spoil=None, **more):
    """Returns the verdict, the history folder's content and whether the server was killed."""
    with tempfile.TemporaryDirectory() as f:
        s = Story(f, calls)
        for n in s.numbers: s.write("sent", namespace="default", actor="a0", call=n, attempt=1)
        died = s.serve("run-X1", kill, True, **more) != 0
        if died: s.write("stop", server="run-X1"); s.serve("run-Y1", **{k: v for k, v in more.items() if k != "KILL"})
        if spoil:
            db = sqlite3.connect(f + "/db"); db.executescript(spoil); db.commit(); db.close()
        for n in s.numbers: s.write("gave_up", namespace="default", actor="a0", call=n, attempt=1)
        journal, final = asyncio.run(s.collect(["a0"]))
        for l in s.lines:
            if l["writer"] == "server": l["actor"] = "a0"
        keep = [{k: v for k, v in l.items() if k in H.FIELDS} for l in s.lines + journal]
        # The stand-in's time is not the clock of the history, so waits (A11) mean nothing here and `look` leaves them out.
        head = H.header(keep, s.pool, 1, T.versions, ["A1", "A3", "A4", "A9", "A12"]); head["ended_ns"] = s.ended
        if pool.broken_promises(keep): raise SystemExit("a caller heard that nothing was written, but it was")
        v = check.judge(head, keep, dict(builds=[journal[0]["build"]], actors=final), dict(calls=plain))
        return v, journal, died


def waits(off):
    """The whole way with `finish`: the folder is written, read back and judged. The due times are moved to the real clock, plus `off`."""
    with tempfile.TemporaryDirectory() as f:
        s = Story(f, ["order"]); read = s.read
        async def shifted(key, q):
            rows = await read(key, q)
            for x in rows if "_journal" in q else []:
                if x[1] == "waiting": x[9] = x[10] * 10**6 + off
            return rows
        s.read = shifted
        s.write("sent", namespace="default", actor="a0", call="order-a0", attempt=1); s.serve("run-X1", 0, True)
        s.write("gave_up", namespace="default", actor="a0", call="order-a0", attempt=1)
        v = check.judge(*H.read(asyncio.run(s.finish(["a0"], ["A1", "A3", "A11"], {}))))
        return set(v.rules) | ({"does not count"} if v.why else set())


def leaves(empty, woke, after=None):
    """A server is told to leave. It says that the actor is empty after `empty` seconds, and the actor starts elsewhere after
    `woke`. The clocks of the two machines are 5 s before and 3 s behind the driver's, known to 1 ms: that must not matter."""
    with tempfile.TemporaryDirectory() as f:
        s = Story(f, ["tour"]); x, y = M("X"), M("Y"); x.clock, y.clock = (5 * 10**9, 10**6), (-3 * 10**9, 10**6)
        s.write("sent", namespace="default", actor="a0", call="tour-a0", attempt=1); s.serve("run-X1", 0, True)
        s.write("gave_up", namespace="default", actor="a0", call="tour-a0", attempt=1)
        for l in s.lines:
            if l["writer"] == "server": l["wall_ns"] += x.clock[0]; l["at"] = 0
        s.servers = {"run-X1": x, "run-Y1": y}; s.write("drain", server="run-X1"); told = s.lines[-1]["wall_ns"]
        last = [l for l in s.lines if l["writer"] == "server"][-1]
        def line(server, m, event, at, n): s.lines.append(dict(last, server=server, event=event, seq=n, wall_ns=told + int(at * 1e9) + m.clock[0], mono_ns=last["mono_ns"] + n)); [s.lines[-1].pop(k, None) for k in ("call", "step", "value_hash", "fault")]
        if empty: line("run-X1", x, "emptied", empty, last["seq"] + 1)
        if after: s.lines.append(dict(last, seq=last["seq"] + 2, mono_ns=last["mono_ns"] + 10**9))
        if woke: line("run-Y1", y, "woke", woke, 1); s.lines[-1]["at"] = 1 << 62
        return set(check.judge(*H.read(asyncio.run(s.finish(["a0"], ["A16", "A17"] if woke else ["A17"], {})))).rules) & {"A15", "A16", "A17"}


def values(journal):
    out = {}
    for l in journal:
        if l["event"] == "saved": out.setdefault(l["call"], dict(steps={}))["steps"][str(l["step"])] = l["value_hash"]
        if l["event"] == "ended": out.setdefault(l["call"], dict(steps={}))["outcome"] = [l["value_hash"], None]
    return out


def main():
    bad = 0; seen = collections.Counter()
    def look(name, v, want, moved=None):
        nonlocal bad
        got = set(v.rules) - {"A11"}; ok = (not got and not v.why) if want is None else want in got; bad += not ok
        if not ok or want: print(f"{'ok ' if ok else 'BAD'} {name:46} broken: {','.join(sorted(got)) or 'nothing'}")
        if not ok: print("   ", v.text())
    with ThreadPoolExecutor(3) as ex:
        for calls in (["order"], ["tour"], ["order", "tour"]):
            v, journal, _ = story(calls, 0); plain = values(journal) if len(calls) == 1 else {}; look("+".join(calls) + " undisturbed", v, None)
            stories = list(ex.map(lambda k: story(calls, k, plain), range(1, 12)))
            for k, (v, journal, died) in enumerate(stories, 1):
                look(f"{'+'.join(calls)} killed after commit {k}", v, None); seen["killed"] += died
                per = collections.defaultdict(set)
                for l in journal:
                    if l.get("call"): per[l["call"]].add(l["server"])
                seen["continued"] += sum(len(s) > 1 for s in per.values()); seen["stories"] += 1
    print(f"{seen['stories']} stories, {seen['killed']} killed, {seen['continued']} calls continued by the other server, {bad} wrong")
    if not seen["continued"]: bad += 1
    # The storage does the commit or not, and reports a failure: the server reads back, and the history must stay whole.
    for what in ("commit:1", "commit:2", "commit:3", "wait:1", "end:1"):
        for how in ("before", "after"):
            v, journal, _ = story(["tour"], 0, FAIL=f"{what}:{how}"); name = f"tour, {what} fails {how} it is done"
            if (what, how) != ("commit:1", "before"): look(name, v, None); continue
            ok = not v.rules and not any(l.get("call") for l in journal); bad += not ok  # refused: the call never was
            if not ok: print("BAD", name, v.text())
    # Planted: each must be found.
    plain = values(story(["tour"], 0)[1])
    look("planted: a write is missing", story(["tour"], 4, plain, "DELETE FROM steps WHERE id = 2")[0], "A3")
    look("planted: a write is there twice", story(["tour"], 4, plain, "INSERT INTO steps (name, step, total) SELECT name, step, total FROM steps WHERE id = 2; DELETE FROM _wrote")[0], "A3")
    look("planted: a step was made twice", story(["tour"], 4, plain, "INSERT INTO _journal (event, row, number, step, life, server, build, value, ms) SELECT event, row, number, step, life, server, build, value, ms FROM _journal WHERE step = 3")[0], "A4")
    look("planted: wrong local variable", story(["tour"], 4, plain, "UPDATE steps SET total = total + 1 WHERE id = 3; UPDATE _journal SET value = replace(value, '|2|5', '|2|6')")[0], "A4")
    look("planted: an older life commits last", story(["tour"], 4, plain, "UPDATE _journal SET life = 1 WHERE event = 'ended'; UPDATE _journal SET life = 3 WHERE event = 'woke' AND life = 2")[0], "A9")
    look("planted: another build went on", story(["tour"], 4, plain, "UPDATE _journal SET build = 'other' WHERE life = 2")[0], "A12")
    look("planted: a call never ended", story(["tour"], 4, plain, "DELETE FROM _journal WHERE event = 'ended'")[0], "A1")
    SERVER["run-X1"] = "journal-early"; look("planted: the answer leaves before the end is kept", story(["tour"], 0, plain)[0], "A5"); SERVER.clear()
    look("planted: write and save not one transaction", next((v for v in (story(["tour"], 0, plain, KILL=str(k), NOTX="1")[0] for k in range(16, 120)) if "A3" in v.rules), check.Verdict()), "A3")
    for off, want in ((0, set()), (10**18, {"A11"})):
        got = waits(off); ok = got == want; bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {'planted: a wait ends before its time' if off else 'a wait ends in time, history read from its folder':46} broken: {','.join(sorted(got)) or 'nothing'}")
    for name, how, want in (("told to leave, empty, then elsewhere", (1, 1.1), set()), ("planted: elsewhere before it is empty", (1, 0.9), {"A16"}), ("planted: it never says that it is empty", (0, 0), {"A17"}),
                            ("planted: it needs too long", (20, 21), {"A17"}), ("planted: it goes on after it is empty", (1, 1.1, True), {"A15"})):
        got = leaves(*how); ok = got == want; bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {name:46} broken: {','.join(sorted(got)) or 'nothing'}")
    print("TEST", "FAILED" if bad else "passed"); return bad


if __name__ == "__main__": sys.exit(1 if main() else 0)
