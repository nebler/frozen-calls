#!/usr/bin/env python3
"""Random stories of a cluster, judged by history/check.py.

  sim/run.py [SCENARIO] [--seeds 40] [--first 1] [--jobs 2] [--keep FOLDER]
  sim/run.py leaving --first 17 --seeds 1 --keep out     repeats one story and keeps its files

Exit code: 0 every story passes and every moment was reached, 1 a story is broken, 3 the batch does not count."""
import argparse
import multiprocessing
import os
import platform
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "history")]
import check  # noqa: E402
import history as H  # noqa: E402
import cluster as C  # noqa: E402
import decisions  # noqa: E402

MS, S = C.MS, C.S
VERSIONS = {"simulator": 1, "history": 1, "python": platform.python_version()}


def program(rng, fails=0.1, long=2 * S):
    ops = []
    for _ in range(rng.randint(1, 5)):
        compute = int(MS * (long / MS) ** rng.random())
        if rng.random() < 0.35:
            ops.append({"kind": "waiting", "compute": compute, "wait": rng.randint(100 * MS, 10 * S)})
        else:
            ops.append({"kind": "saved", "compute": compute})
    ops.append({"kind": "ended", "compute": rng.randint(1, 50) * MS})
    if rng.random() < fails:
        ops[-1]["fault"] = "divide by zero"
    return ops


def callers(w, calls, actors, during):
    """Some callers repeat until they hear, some send once and never come back, some share a number or misuse one."""
    for i in range(calls):
        call, actor, t = "c%d" % i, "a%d" % w.rng.randrange(actors), w.rng.randrange(during)
        w.add_call(call, actor, program(w.rng))
        w.at(t, w.ask, call, actor, 1 if w.rng.random() < 0.3 else 20)
        if w.rng.random() < 0.15:
            w.at(t + w.rng.randrange(3 * S), w.ask, call, actor, 5)
        if w.rng.random() < 0.05:
            w.at(t + w.rng.randrange(3 * S), w.ask, call, actor, 1, "another input")
        if w.rng.random() < 0.05:
            w.at(t + w.rng.randrange(3 * S), w.cancel, call, actor)


def faults(w, during, every, drains):
    """A machine leaves, stops, hangs or loses its network, again and again. New ones join."""
    t = 2 * S
    while t < during:
        w.at(t, one_fault, w, drains)
        t += int(w.rng.expovariate(1.0 / every)) + 1


def one_fault(w, drains):
    if not w.servers:
        return
    name = w.rng.choice(sorted(w.servers))
    kind = w.rng.random()
    if kind < 0.3:
        w.stop(name)
        w.at(w.rng.randrange(2 * S), w.add_server)
    elif kind < 0.6 and drains:
        w.leave(name, w.rng.choice([0, 100 * MS, 500 * MS, 5 * S]))
        w.add_server()
    elif kind < 0.75:
        w.pause(name, w.rng.randrange(8 * S))
    elif kind < 0.9:
        others = w.rng.sample(["storage", "placement", "callers"], w.rng.randint(1, 3))
        w.split(name, others, w.rng.randrange(8 * S))
    else:
        w.slow_link(name, w.rng.randrange(600 * MS), w.rng.randrange(5 * S))


def finish(w, during, expect=()):
    """Heal everything, let nobody ask, and give accepted calls a set time. Only then may callers fetch what they missed."""
    end = 90 * S
    w.run(during)
    w.heal()
    w.run(during + end)
    rows = [r for a in w.storage.actors.values() for r in a["rows"].values()]
    if all(r["state"] == "ended" for r in rows):
        for name, a in w.storage.actors.items():
            for call, r in a["rows"].items():
                if r["input"]:
                    w.at(w.rng.randrange(S), w.ask, call, name, 1)
        w.run(during + end + 10 * S)
    return w.result(VERSIONS, expect, end)


def leaving(seed, rules):
    """20 servers, 200 calls on 30 actors, a fault about every second for 30 seconds, 2% of messages lost."""
    w = C.World(seed, rules, servers=20, lost_reply=0.02, lost_message=0.02)
    callers(w, 200, 30, 30 * S)
    faults(w, 30 * S, 1 * S, True)
    return finish(w, 30 * S, ["A1", "A3", "A4", "A5", "a stop during a call", "a call continued by another life"])


def crowded(seed, rules):
    """3 servers, 40 calls on 2 actors: the same few actors are handed over again and again."""
    w = C.World(seed, rules, servers=3, lost_reply=0.05, lost_message=0.05)
    callers(w, 40, 2, 20 * S)
    faults(w, 20 * S, 1 * S, True)
    return finish(w, 20 * S)


def drains(seed, rules):
    """Machines are only told to leave, with enough notice, on a good network. So every limit must hold."""
    w = C.World(seed, rules, servers=5)
    callers(w, 60, 10, 20 * S)
    for i in range(1, 10):
        w.at(i * 2 * S, lambda: (w.leave(w.rng.choice(sorted(w.servers)), 5 * S), w.add_server()))
    return finish(w, 21 * S, ["a planned move", "A15", "A16", "A17"])


def returning(seed, rules):
    """s1 works off some calls, loses the placement service and is given up on. s2 takes over and accepts new calls, then
    stops after s1 is back. So s1 gets the actors again and must notice the calls it has never heard of."""
    w = C.World(seed, rules, servers=1)
    calls = 0
    for when, n in ((0, 8), (12, 8)):
        for _ in range(n):
            call, actor = "c%d" % calls, "a%d" % (calls % 4)
            calls += 1
            w.add_call(call, actor, program(w.rng, long=300 * MS))
            w.at(when * S + w.rng.randrange(2 * S), w.ask, call, actor, 3)
    w.at(6 * S, w.add_server)
    w.at(7 * S, w.split, "s1", ["placement"], 8 * S)
    w.at(15 * S + w.rng.randrange(2 * S), w.stop, "s2")
    return finish(w, 22 * S)


SCENARIOS = {f.__name__: f for f in (leaving, crowded, drains, returning)}
# Moments that a batch must reach at least once, or it proves nothing about them.
MOMENTS = {
    "leaving": ["a stop during a call", "a call continued by another life", "a wait that ended in another life", "a repeated call",
                "another input under a used number", "a failed call", "a cancelled call", "a stale commit refused",
                "a lost reply to a commit that happened", "a lost reply to a commit that did not happen",
                "a call finished that nobody heard", "a planned move", "a machine gone before its drain ended", "pause", "split"],
    "crowded": ["a stale commit refused", "a call continued by another life", "a stop between commit and reply"],
    "returning": ["a call continued by another life", "a wait that ended in another life", "split"],
    "drains": ["a planned move", "a call continued by another life"],
}


def disturbed_moves(run):
    """A17 speaks of machines that can work: not of those that were hung, cut off or slow while they left."""
    head, lines, final, known = run
    bad = {x["server"] for x in lines if x["event"] in ("pause", "split")}
    for m in known["moves"]:
        m["disturbed"] = m["server"] in bad or head["disturbed"]
    del head["disturbed"]
    return run


def one(job):
    scenario, seed, keep = job
    run = SCENARIOS[scenario](seed, decisions)
    run[0]["disturbed"] = scenario != "drains"
    run = disturbed_moves(run)
    if keep:
        H.write(os.path.join(keep, "%s-%d" % (scenario, seed)), *run)
    v = check.judge(*run)
    return seed, v.word, v.rules, v.text(), v.moments, dict(v.checked), len(run[1])


def batch(scenario, first, seeds, jobs=2, keep=None):
    work = [(scenario, s, keep) for s in range(first, first + seeds)]
    if jobs == 1:
        return [one(job) for job in work]
    with multiprocessing.Pool(jobs) as pool:
        return pool.map(one, work, chunksize=1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scenario", nargs="?", choices=sorted(SCENARIOS))
    p.add_argument("--seeds", type=int, default=40)
    p.add_argument("--first", type=int, default=1)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--keep")
    p.add_argument("--until", metavar="RULE", help="stop at the first story that breaks this rule; exit code 1 when found, 0 when not")
    a = p.parse_args()
    if a.until:
        for seed in range(a.first, a.first + a.seeds):
            _, _, rules, text, _, _, _ = one((a.scenario, seed, None))
            if a.until in rules:
                print("%s broken by seed %d (all rules broken there: %s)" % (a.until, seed, " ".join(rules)))
                return 1
        print("no story of %d breaks %s" % (a.seeds, a.until))
        return 0
    code = 0
    for scenario in [a.scenario] if a.scenario else sorted(SCENARIOS):
        results = batch(scenario, a.first, a.seeds, a.jobs, a.keep)
        words = [r[1] for r in results]
        moments = set().union(*[r[4] for r in results])
        checked = {rule: sum(r[5].get(rule, 0) for r in results) for rule in check.RULES}
        missing = [m for m in MOMENTS[scenario] if m not in moments]
        print("%s, seeds %d to %d: %d pass, %d broken, %d do not count; %d lines" % (
            scenario, a.first, a.first + a.seeds - 1, words.count("pass"), words.count("broken"), words.count("does not count"),
            sum(r[6] for r in results)))
        print("  checked: " + " ".join("%s:%d" % kv for kv in checked.items() if kv[1]))
        for seed, word, _, text, _, _, _ in [r for r in results if r[1] != "pass"][:3]:
            print("seed %d: %s" % (seed, text))
        if missing:
            print("  never reached: " + ", ".join(missing))
        code = 1 if "broken" in words or code == 1 else 3 if missing or "does not count" in words else code
    return code


if __name__ == "__main__":
    sys.exit(main())
