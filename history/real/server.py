#!/usr/bin/env python3
"""Histories of the real runner/server.c, stopped at chosen moments and started again, in the format of history/FORMAT.md.

  history/real/server.py CHECKOUT OUT [--stories 200] [--jobs 3] [--seed 1]

CHECKOUT holds build/bin/everypoint (from tools/server/build.sh) and build/images/waiter.elf. Writes OUT/NUMBER/ for each story.
Each story: three calls, a stop at one moment, a start, a stop at another moment or none, a start that runs to the end. The
server has no life numbers and no call numbers. The life here is the number of the process, the call number is the call's name.
What stands in the journal is what the server committed, as history/real/trace.c saw it. The first save of a call is also its
`accepted`: before it, nothing of the call is in the database. `ended` is the deletion of the saved call."""
import argparse
import hashlib
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import history as H  # noqa: E402

CALLS = ["order:a", "tour:b", "order:c"]


def value(table, row):
    return hashlib.blake2b(repr((table, list(row))).encode(), digest_size=6).hexdigest()


def owner(table, row):
    """Which call made this row? The tour's last row holds its sums instead of its name."""
    return "b" if table == "finished" and row[0].startswith(" ") else row[0]


def record(checkout, shim, kills):
    """Runs one story. Returns the lines of trace.c, one list for each process, and the rows left in the database."""
    with tempfile.TemporaryDirectory() as f:
        runs = []
        for i, kill in enumerate(kills):
            log, trace = f + "/log", f + "/trace%d" % i
            env = dict(os.environ, DB=f + "/db", LOG=log, KILL=str(kill), CALLS="" if i else ",".join(CALLS), DURABLE="1",
                       LD_PRELOAD=shim, TRACE=trace, TRACE_LOG_AT=str(os.path.getsize(log) if os.path.exists(log) else 0))
            p = subprocess.run([checkout + "/build/bin/everypoint", checkout + "/build/images/waiter.elf"], env=env, capture_output=True, text=True, timeout=60)
            if p.returncode not in (0, 137):
                raise SystemExit("the server ended with %d\n%s" % (p.returncode, p.stderr[-800:]))
            with open(trace) as t:
                runs.append([json.loads(line) for line in t])
        db = sqlite3.connect(f + "/db")
        there = {name for name, in db.execute("SELECT name FROM sqlite_master")}
        rows = [(t, r) for t, q in (("started", "name"), ("steps", "name, step, total"), ("finished", "name, first")) if t in there
                for r in db.execute("SELECT %s FROM %s ORDER BY id" % (q, t))]
        left = [i for i, in db.execute("SELECT id FROM _frozen")] if "_frozen" in there else []
        db.close()
        return runs, rows, left


def convert(name, seed, runs, rows, left, versions):
    r = H.Recorder(name, seed)
    names, steps, ended = {}, {}, set()  # the server's number of a saved call -> our name; steps so far
    where = dict(namespace="n", actor="waiter")
    clock = 0

    def driver(event, **f):
        nonlocal clock
        clock += 1
        r.add("driver", event, mono_ns=clock, **f)

    def commit(server, life, event, call, **f):
        f = dict(where, life=life, build="b1", call=call, step=steps[call], server=server, **f)
        r.add("journal", event, **f)
        r.add("server", event, **f)

    for i, lines in enumerate(runs):
        server, life, tx = "s%d" % (i + 1), i + 1, None
        for w in ("journal", "server"):
            r.add(w, "woke", server=server, life=life, build="b1", **where)
        if i == 0:
            for c in CALLS:
                driver("sent", call=c.split(":")[1], attempt=1, input_hash=value("input", [c]), **where)
        for x in lines:
            sql, v = x["text"], x["values"]
            into = re.match(r"INSERT INTO (\w+)", sql)
            if x["what"] == "failed":
                raise SystemExit("the database refused: " + sql)
            if x["what"] == "row":
                r.add("server", "loaded", server=server, life=life, call=names[v[0]], step=steps[names[v[0]]], build="b1", **where)
            elif sql == "BEGIN IMMEDIATE":
                tx = []
            elif into and into[1] != "_frozen":
                tx.append((into[1], v))
            elif into and tx is not None:
                (table, row), = tx
                names[v[0]] = call = owner(table, row)
                r.add("server", "saving", server=server, life=life, call=call, step=steps.get(call, 0) + 1, **where)
            elif sql == "COMMIT":
                (table, row), = tx
                call, tx = owner(table, row), None
                if call not in steps:
                    steps[call] = 0
                    commit(server, life, "accepted", call, input_hash=value("input", [c for c in CALLS if c.endswith(":" + call)]))
                steps[call] += 1
                commit(server, life, "saved", call, value_hash=value(table, row))
            elif into or sql.startswith("DELETE FROM _frozen"):
                call = names[v[0]]
                r.add("server", "saving", server=server, life=life, call=call, step=steps[call] + 1, **where)
                steps[call] += 1
                if into:
                    commit(server, life, "waiting", call)
                else:
                    ended.add(call)
                    commit(server, life, "ended", call, value_hash="ok")
            elif x["what"] == "told" and not sql.startswith("moments"):
                how, call = sql.split(" ", 1)
                f = dict(where, call=call, attempt=1, **({"value_hash": "ok"} if how == "ok" else {"fault": "error"}))
                r.add("server", "replied", server=server, life=life, **f)
                driver("heard", **f)
            elif x["what"] == "exit" and v[0]:
                driver("stop", server=server)
    driver("heal")
    left = {names[i] for i in left}
    index = {(x["call"], x["value_hash"]): x["step"] for x in r.lines if x["writer"] == "journal" and x["event"] == "saved"}
    data = [{"call": owner(t, row), "step": index.get((owner(t, row), value(t, row))), "value_hash": value(t, row)} for t, row in rows]
    calls = [{"call": c, "build": "b1", "ended": c not in left, **({} if c in left else {"value_hash": "ok"})} for c in steps]
    head = H.header(r.lines, name, seed, versions)
    head["ended_ns"] = clock + 1
    return head, r.lines, {"builds": ["b1"], "actors": [dict(where, data=data, calls=calls)]}, {"calls": {}, "moves": []}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("checkout")
    p.add_argument("out")
    p.add_argument("--stories", type=int, default=200)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    checkout, rng = os.path.abspath(a.checkout), random.Random(a.seed)
    with tempfile.TemporaryDirectory() as t:
        shim = t + "/trace.so"
        subprocess.run(["clang", "-O2", "-w", "-shared", "-fPIC", "-o", shim, HERE + "/trace.c", "-ldl"], check=True)
        with open(checkout + "/build/images/waiter.elf", "rb") as f:
            versions = {"image": hashlib.sha256(f.read()).hexdigest()[:16], "sqlite": sqlite3.sqlite_version, "recorder": 1}
        with open(checkout + "/build/bin/everypoint", "rb") as f:
            versions["server"] = hashlib.sha256(f.read()).hexdigest()[:16]
        moments = next(int(x["text"].split()[1]) for x in record(checkout, shim, [0])[0][0] if x["text"].startswith("moments"))
        # Every moment comes first, with and without a second stop in turn.
        kills = [[1 + i % moments] + ([rng.randint(1, 40)] if i % 2 else []) + [0] for i in range(a.stories)]

        def story(i):
            H.write("%s/%d" % (a.out, i), *convert("server", i, *record(checkout, shim, kills[i]), versions))
        with ThreadPoolExecutor(a.jobs) as pool:
            list(pool.map(story, range(a.stories)))
    print("%d stories of the real server, %d moments, in %s" % (a.stories, moments, a.out))


if __name__ == "__main__":
    main()
