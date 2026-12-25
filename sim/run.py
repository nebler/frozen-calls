#!/usr/bin/env python3
"""Random stories of a cluster, judged by history/check.py.

  sim/run.py [SCENARIO] [--seeds 40] [--first 1] [--jobs 2] [--keep FOLDER]
  sim/run.py --decisions "COMMAND"                       another program decides, see INTERFACE.md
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
import remote  # noqa: E402
import rivet  # noqa: E402
import wake  # noqa: E402

MS, S = C.MS, C.S
VERSIONS = {"simulator": 8, "history": 2, "python": platform.python_version()}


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


def asking(rng, call, home, actors, depth=2):
    """A program that asks other actors, two deep. Some requests go back to the actor that asks."""
    ops = []
    for op in program(rng, long=400 * MS):
        if op["kind"] != "ended" and depth and rng.random() < 0.6:
            child = "%s.%d" % (call, len(ops) + 1)
            to = home if rng.random() < 0.2 else rng.choice(actors)
            ops.append({"kind": "outgoing", "compute": op["compute"], "child": child, "to": to,
                        "program": asking(rng, child, to, actors, depth - 1)})
            if rng.random() < 0.15:  # nobody ever answers there
                ops[-1].update(to="nowhere", within=rng.randint(500 * MS, 5 * S))
            elif rng.random() < 0.25:
                ops[-1]["within"] = int(100 * MS * 100 ** rng.random())
            ops.append({"kind": "incoming"})
        else:
            ops.append(op)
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


def cancel_when_due(w, call, actor, tries=100):
    """Somebody cancels a waiting call at about the moment when its wait is over, so that the two meet on one server."""
    row = w.storage.actor(actor)["rows"].get(call)
    server = next((s for s in w.servers.values() if actor in s.actors), None)
    if row and row["state"] in ("waiting", "later") and server:
        w.at(max(0, row["due"] - server.wall() - w.rng.randrange(6 * MS)), w.cancel, call, actor)
    elif tries and not (row and row["state"] == "ended"):
        w.at(20 * MS, cancel_when_due, w, call, actor, tries - 1)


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


def length(ops):
    """How long a program takes when nothing goes wrong and nobody else wants the turn."""
    return sum(op.get("compute", 0) + op.get("wait", 0) + length(op.get("program", ())) + (length([op["later"]]) if op.get("later") else 0) for op in ops)


def finish(w, during, expect=(), tries=1, longer=0):
    """Heal everything, let nobody ask, and give accepted calls a set time. Only then may callers fetch what they missed."""
    end = max(90 * S, 30 * S + 2 * max(length(p) for p in w.programs.values()))
    w.run(during)
    w.heal()
    during += w.limits["watchdog"] + S  # a server that hangs now ends itself only then, and that is the last fault
    during += longer  # so that also what was scheduled at the last moment had its time
    w.run(during + end)
    own = [(name, call, r) for name, a in w.storage.actors.items() for call, r in a["rows"].items() if r["of"] == C.where(name)]
    if all(r["state"] in ("ended", "forgotten") or r["build"] not in w.images for _, _, r in own):
        for name, call, r in own:
            if r["input"] and not r["parent"] and not call.startswith("due:"):  # a caller cannot use these numbers
                w.at(w.rng.randrange(S), w.ask, call, name, tries)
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
    for i in range(8):
        call, actor, t = "due%d" % i, "a%d" % (i % 2), w.rng.randrange(20 * S)
        w.add_call(call, actor, [{"kind": "waiting", "compute": MS, "wait": w.rng.randint(100, 900) * MS}, {"kind": "saved", "compute": MS}, {"kind": "ended", "compute": MS}])
        w.at(t, w.ask, call, actor, 5)
        w.at(t, cancel_when_due, w, call, actor)
    faults(w, 20 * S, 1 * S, True)
    return finish(w, 20 * S)


def drains(seed, rules):
    """Machines are only told to leave, with enough notice, on a good network. So every limit must hold."""
    w = C.World(seed, rules, servers=5)
    callers(w, 60, 10, 20 * S)
    for i in range(10):  # longer than a drain may take: the cut must end these
        w.add_call("long%d" % i, "a%d" % i, [{"kind": "saved", "compute": 4 * S}, {"kind": "ended", "compute": 50 * MS}])
        w.at(i * 2 * S + w.rng.randrange(S), w.ask, "long%d" % i, "a%d" % i, 20)
    for i in range(1, 10):
        w.at(i * 2 * S, lambda: (w.leave(w.rng.choice([n for n, s in sorted(w.servers.items()) if s.actors] or sorted(w.servers)), 5 * S), w.add_server()))
    return finish(w, 21 * S, ["a planned move", "A15", "A16", "A17"])


def returning(seed, rules):
    """s1 works off some calls, loses the placement service and is given up on. s2 takes over and accepts new calls, then
    stops after s1 is back. So s1 gets the actors again and must notice the calls it has never heard of."""
    w = C.World(seed, rules, servers=1, limits={"keep": 1000 * S})  # no commit of a forgotten outcome may warn s1 by accident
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


def late_start(seed, rules):
    """s1 hangs just before it is told to start some actors. They go to s2. s1 wakes and finds the old orders while s2 is leaving."""
    w = C.World(seed, rules, servers=1)
    for i in range(12):
        call, actor = "c%d" % i, "a%d" % (i % 6)
        w.add_call(call, actor, program(w.rng, long=4 * S))
        w.at(1100 * MS + w.rng.randrange(300 * MS), w.ask, call, actor, 20)
    w.at(1 * S, w.pause, "s1", 8 * S)
    w.at(2 * S, w.add_server)
    w.at(9 * S - w.rng.randrange(900 * MS), w.leave, "s2")
    return finish(w, 12 * S, ["pause", "a planned move", "A16"])


def damage_one(w, actors):
    rows = [(c, n) for n in actors for c, r in w.storage.actor(n)["rows"].items() if r["state"] in ("open", "waiting", "asking")]
    if rows:
        w.damage(*w.rng.choice(sorted(rows)))


def between(seed, rules):
    """Calls ask calls of other actors, two deep and sometimes back again, while machines go. Outcomes are kept for 5 s only.
    Some requests have a deadline, some go to an actor that never answers, and some rows go bad."""
    w = C.World(seed, rules, servers=6, lost_reply=0.03, lost_message=0.03, payloads="mixed", limits={"keep": 5 * S})
    actors = ["a%d" % i for i in range(6)]
    for i in range(25):
        call, home, t = "c%d" % i, w.rng.choice(actors), w.rng.randrange(18 * S)
        w.add_call(call, home, asking(w.rng, call, home, actors))
        w.at(t, w.ask, call, home, 1 if w.rng.random() < 0.3 else 20)
        if w.rng.random() < 0.3:
            w.at(t + w.rng.randrange(25 * S), w.ask, call, home, 1)
    faults(w, 25 * S, 1 * S, True)
    w.nowhere.add("nowhere")
    for t in range(4, 25, 5):
        w.at(t * S, damage_one, w, actors)
    return finish(w, 25 * S, ["A10", "a call between actors"])


def deploys(seed, rules):
    """A second build comes. In every other story somebody deletes the first image by force, and sometimes puts it back."""
    w = C.World(seed, rules, servers=4, lost_reply=0.02, lost_message=0.02, payloads="mixed")
    callers(w, 50, 8, 12 * S)
    faults(w, 20 * S, 3 * S, True)
    w.at(6 * S, w.deploy, "b2")
    if seed % 2:
        w.at(6 * S + w.rng.randrange(4 * S), w.delete_by_force, "b1")
        if w.rng.random() < 0.5:
            w.at(19 * S, w.restore, "b1")
    return finish(w, 20 * S, ["deploy"])


def forks(seed, rules):
    """One actor is copied within its namespace, all are copied to a new one. The copies are asked for old and new numbers.
    Some rows go bad."""
    w = C.World(seed, rules, servers=4, lost_reply=0.02, lost_message=0.02, payloads="mixed")
    callers(w, 30, 4, 10 * S)
    faults(w, 18 * S, 3 * S, True)
    copies = [("a%d" % i, "n2/a%d" % i) for i in range(4)] + [("a0", "a0-copy")]
    when = 3 * S + w.rng.randrange(6 * S)
    for actor, name in copies:
        w.at(when, w.fork, actor, name)
        call = "own-" + name.replace("/", "-")
        w.add_call(call, name, program(w.rng))
        w.at(when + 1 + w.rng.randrange(4 * S), w.ask, call, name, 20)

    def ask_for_old():
        for actor, name in copies:
            for call in sorted(w.storage.actor(name)["rows"])[:3]:
                w.ask(call, name, 3)
    w.at(when + 1, ask_for_old)

    w.at(12 * S, damage_one, w, ["a0", "a1", "a2", "a3"])
    w.at(12 * S, ask_at_start, w, set())
    return finish(w, 18 * S, ["fork", "A13"])


def ask_at_start(w, seen):
    """Whenever an actor with a damaged row starts, somebody asks for that call at once."""
    for name, server in sorted(w.servers.items()):
        for actor, slot in sorted(server.actors.items()):
            if slot["mind"] and (actor, slot["life"]) not in seen:
                seen.add((actor, slot["life"]))
                for call, row in sorted(w.storage.actor(actor)["rows"].items()):
                    if row["state"] == "damaged":
                        w.ask(call, actor, 1, server=name)
    if w.now < 40 * S:
        w.at(2 * MS, ask_at_start, w, seen)


def failing(seed, rules):
    """The storage and the placement service go away and come back. Servers hang but still report. A refused commit is only
    told as "internal error". The actors also set schedules of their own."""
    w = C.World(seed, rules, servers=5, lost_reply=0.02, lost_message=0.02, vague=True, payloads="mixed")
    callers(w, 60, 8, 20 * S)
    faults(w, 22 * S, 3 * S, True)
    for t in range(2, 20, 5):
        w.at(t * S + w.rng.randrange(3 * S), w.storage_out, w.rng.randrange(3 * S))
        w.at(t * S + w.rng.randrange(3 * S), w.placement_out, w.rng.randrange(4 * S))
        w.at(t * S + w.rng.randrange(3 * S), lambda: w.servers and w.hang(w.rng.choice(sorted(w.servers))))
    for i in range(40):
        w.at(w.rng.randrange(20 * S), lambda: w.placement.on_schedule("a%d" % w.rng.randrange(8), w.now + w.rng.randrange(5 * S)))
    return finish(w, 26 * S, ["pause"])


def engine(seed, rules):
    """The placement service has the habits seen on Rivet's real engine: slow to give up, starts an actor only when somebody
    asks or its repeating job is due, needs a new start after every doubtful commit."""
    w = C.World(seed, rules, servers=6, lost_reply=0.01, lost_message=0.01, vague=True, placement=rivet.Rivet,
                limits=dict(rivet.TIMES, threshold=7 * S, watchdog=10 * S, patience=8 * S))
    callers(w, 60, 10, 30 * S)
    faults(w, 60 * S, 5 * S, True)
    for t in range(5, 60, 15):
        w.at(t * S + w.rng.randrange(10 * S), lambda: w.servers and w.hang(w.rng.choice(sorted(w.servers))))
    return finish(w, 60 * S)


def resting(seed, rules):
    """Calls wait for up to a minute. Their actors sleep meanwhile, without a server, and are started again when the first
    call is due, or when somebody asks. Alarm messages are often lost. Some servers stop when they are told to start an actor."""
    w = C.World(seed, rules, servers=4, lost_reply=0.05, lost_message=0.05)
    for i in range(30):
        call, actor = "c%d" % i, "a%d" % w.rng.randrange(6)
        ops = program(w.rng, long=100 * MS)
        for op in ops:
            if op["kind"] == "waiting":
                op["wait"] *= 6
        w.add_call(call, actor, ops)
        w.at(w.rng.randrange(50 * S), w.ask, call, actor, 1 if w.rng.random() < 0.5 else 20)
    faults(w, 60 * S, 4 * S, True)
    w.at(8 * S, stop_at_start, w, 6)
    return finish(w, 60 * S)


def talking(rng, call, home):
    """A program that broadcasts to the clients of its actor, asks services outside, and schedules calls, some of which do the same."""
    ops = []
    for op in program(rng, long=300 * MS):
        kind = rng.random()
        if op["kind"] == "ended" or kind < 0.2:
            ops.append(op)
        elif kind < 0.7:
            broadcast = kind < 0.45
            ops += [{"kind": "effect", "compute": op["compute"], "how": "broadcast" if broadcast else "request", "to": home if broadcast else rng.choice(["mail", "sms"])},
                    {"kind": "effect_done"}]
        else:
            number = "due:%s/%d" % (call.replace("due:", ""), len(ops) + 1)
            ops.append({"kind": "saved", "compute": op["compute"], "later": {"call": number, "wait": rng.randint(100 * MS, 25 * S),
                        "program": talking(rng, number, home) if rng.random() < 0.3 else program(rng, long=100 * MS)}})
    return ops


def outward(seed, rules, by_rows=False):
    """Calls send things out of the system and schedule other calls. A service `mail` drops a number that it knows, `sms` does not. Each
    actor has two clients, which come and go; one drops repeats. Servers often stop right after sending and scheduling, some scheduled calls are cancelled just when they are due, and actors sleep."""
    w = C.World(seed, rules, servers=5, lost_reply=0.04, lost_message=0.04, by_rows=by_rows)
    w.keeps_numbers.update(mail=True, sms=False)
    actors = ["a%d" % i for i in range(6)]
    for actor in actors:
        w.clients[actor] = [actor + "-new", actor + "-old"]
        w.keeps_numbers.update({actor + "-new": True, actor + "-old": False})

    def come_and_go():
        w.away ^= {w.rng.choice(sorted(c for cs in w.clients.values() for c in cs))}
        w.at(w.rng.randrange(S), come_and_go)

    def stop_soon(server):
        if w.rng.random() < 0.15 and not getattr(w, "quiet", False):
            w.at(w.rng.randrange(8 * MS), w.stop, server)
            w.at(w.rng.randrange(2 * S), w.add_server)
    w.risky = stop_soon
    w.at(S, come_and_go)
    for i in range(30):
        call, actor = "c%d" % i, w.rng.choice(actors)
        w.add_call(call, actor, talking(w.rng, call, actor))
        w.at(w.rng.randrange(20 * S), w.ask, call, actor, 1 if w.rng.random() < 0.3 else 20)
    for call in sorted(c for c in w.programs if c.startswith("due:")):
        kind = w.rng.random()
        if kind < 0.15:
            w.at(w.rng.randrange(30 * S), end_by_hand_if_there, w, call, w.programs_to[call])
        elif kind < 0.4:
            w.at(0, cancel_when_due, w, call, w.programs_to[call], 2000)
    faults(w, 40 * S, 3 * S, True)
    return finish(w, 40 * S, ["A22"], longer=60 * S)


def planned(seed, rules):
    """The same stories on a server like the one in `calls/`: it keeps scheduled calls to itself until they are due and sends requests to
    somebody outside from the saved row. Its decisions hear `planned` and know nothing else of both."""
    return outward(seed, rules, True)


def end_by_hand_if_there(w, call, actor, tries=20):
    row = w.storage.actor(actor)["rows"].get(call)
    if row:
        w.cancel(call, actor)
    elif tries:
        w.at(S, end_by_hand_if_there, w, call, actor, tries - 1)


def kinds(seed, rules):
    """Six machines, two with a hypervisor. A third of the calls are saved as memory images, which only those two can continue; the
    others are frames, which every machine can. For 15 s there is no machine with a hypervisor. Machines stop, hang and are cut off."""
    w = C.World(seed, rules, servers=6, lost_reply=0.03, lost_message=0.03, full=2)
    callers(w, 60, 10, 45 * S)
    faults(w, 45 * S, 2 * S, True)

    def none_left():
        w.no_full_until = w.now + 15 * S
        for name in sorted(set(w.servers) - w.only_frames):
            w.stop(name)
    w.at(15 * S, none_left)

    def some_again():
        while w.full_ones() < 2:
            w.add_server()
    w.at(30 * S + 1, some_again)
    w.at(45 * S, some_again)  # without any such machine the memory calls would wait for ever, and rightly so
    return finish(w, 45 * S)


def takeovers(seed, rules):
    """Five images within 20 s. Calls ask other actors and wait. Most new images say how they take over the saved frames of the last
    one, some of all before; their function refuses one frame in five, and a memory image is never taken over. Some images change
    the actors' tables. Old images are retired. In every third story some are deleted by force, and nobody asks another actor: whoever
    waits for a call whose image is gone would wait for ever. A release is sometimes taken back for 2 s."""
    w = C.World(seed, rules, servers=5, lost_reply=0.03, lost_message=0.03, payloads="mixed", releases=True, limits={"keep": 5 * S, "fetch": 500 * MS})
    actors = ["a%d" % i for i in range(6)]
    for i in range(35):
        call, home, t = "c%d" % i, w.rng.choice(actors), w.rng.randrange(20 * S)
        w.add_call(call, home, asking(w.rng, call, home, actors) if i % 2 and seed % 3 else program(w.rng))
        w.at(t, w.ask, call, home, 1 if w.rng.random() < 0.3 else 20)
        if w.rng.random() < 0.15:
            w.at(t + w.rng.randrange(5 * S), w.cancel, call, home)
    for i in range(6):  # these wait on their first frame while image after image comes
        w.add_call("long%d" % i, "a%d" % i, [{"kind": "waiting", "compute": MS, "wait": w.rng.randint(12, 20) * S}, {"kind": "saved", "compute": MS}, {"kind": "ended", "compute": MS}])
        w.at(w.rng.randrange(4 * S), w.ask, "long%d" % i, "a%d" % i, 20)
    w.nowhere.add("nowhere")
    tables, lives_with_newest = 1, ["b1"]
    for i in range(1, 5):
        image, old, t, kind = "b%d" % (i + 1), "b%d" % i, i * 4 * S + w.rng.randrange(S), w.rng.random()
        tables += kind < 0.4
        if kind < 0.2:
            lives_with_newest = []
        takes = ["b%d" % j for j in range(1, i + 1)] if w.rng.random() < 0.3 else [old] if w.rng.random() < 0.8 else []
        w.at(t, w.release, image, tables, [tables], list(lives_with_newest), takes)
        lives_with_newest.append(image)
        if w.rng.random() < 0.25:
            w.at(t + S, w.set_default, old)
            w.at(t + 3 * S, w.set_default, image)
        if w.rng.random() < 0.6 and seed % 3 == 0:
            w.at(t + w.rng.randrange(3 * S), w.delete_by_force, old)
        else:
            w.at(t + w.rng.randrange(4 * S), w.retire, old, S)
    faults(w, 24 * S, 1 * S, True)
    for t in range(5, 24, 6):
        w.at(t * S, damage_one, w, actors)
    return finish(w, 24 * S, ["deploy"])


KEYS = [("k1", "k2"), ("k2", "k1"), ("k2",)]


def forged(seed, rules):
    """Calls ask calls of other actors, and a stranger forges, changes and repeats the messages between them, about 30 in a second, and
    takes the numbers of requests for calls of its own. Meanwhile the servers get a new key in three steps. In every other story
    the first two overtake each other, and some old servers are started again. After the change the stranger has the old key."""
    w = C.World(seed, rules, servers=5, lost_reply=0.02, lost_message=0.02, payloads="mixed", keys=("k1",), limits={"keep": 5 * S})
    actors = ["a%d" % i for i in range(6)]
    for i in range(30):
        call, home, t = "c%d" % i, w.rng.choice(actors), w.rng.randrange(28 * S)
        w.add_call(call, home, asking(w.rng, call, home, actors))
        w.at(t, w.ask, call, home, 1 if w.rng.random() < 0.3 else 20)
    w.nowhere.add("nowhere")
    faults(w, 30 * S, 2 * S, True)
    C.Stranger(w, 30 * MS, 35 * S)
    begin = w.rng.randrange(3 * S, 8 * S)
    w.at(begin, w.change_keys, KEYS, seed % 2 == 0)

    def stop_a_new_one():  # and somebody starts an old one in its place: its actors go to servers that do not have the new key
        name = next((n for n, s in sorted(w.servers.items()) if s.keys[0] == "k2" and s.actors), None)
        if name:
            w.stop(name)
            now, w.keys = w.keys, ("k1",)
            w.add_server()
            w.keys = now
    for i in range(6 if seed % 2 else 0):
        w.at(begin + (i + 1) * 1500 * MS, stop_a_new_one)
    return finish(w, 35 * S, ["A10", "a call between actors"])


def stop_at_start(w, times):
    """The next server that is told to start an actor stops before it does."""
    name = next((p["server"] for p in w.placement.at.values() if not p["started"] and p["server"] in w.servers), None)
    if name and times:
        w.stop(name)
        w.add_server()
    if w.now < 60 * S and times:
        w.at(5 * S if name else 5 * MS, stop_at_start, w, times - 1 if name else times)


def clocks(seed, rules):
    """The clocks of the machines are up to ten minutes apart and jump by ten minutes. Servers use the placement service's time."""
    w = C.World(seed, rules, servers=6, lost_reply=0.02, lost_message=0.02, limits={"skew": 600 * S, "one_clock": True})
    callers(w, 60, 12, 25 * S)
    faults(w, 30 * S, 2 * S, True)
    for t in range(3, 30, 3):
        w.at(t * S, lambda: w.servers and w.jump(w.rng.choice(sorted(w.servers)), w.rng.choice([-600, 600]) * S))
    return finish(w, 30 * S, ["A11"])


def waking(seed, rules):
    """Rivet's engine hears of a wake-up only after it was confirmed, and a server often dies just after the first save of a call. Nobody
    asks twice. The three ways of wake.py that are proved in model/wake take turns."""
    way = dict(wake.GOOD[seed % len(wake.GOOD)])
    if way["keep"]:
        way["keep"] = 40  # a lost message can make a call late by this much, and every call must end in 90 s
    w = wake.world(seed, rules, way, kills=8, lost_reply=0.01, lost_message=0.01, limits=dict(rivet.TIMES, threshold=7 * S, watchdog=10 * S, patience=8 * S))
    for i in range(50):
        call, actor = "c%d" % i, "a%d" % w.rng.randrange(25)
        w.add_call(call, actor, program(w.rng, long=300 * MS))
        w.at(20 * S + w.rng.randrange(100 * S), w.ask, call, actor, 1)
    w.at(20 * S, faults, w, 100 * S, 12 * S, True)
    return finish(w, 122 * S)


DAY, HOUR, MINUTE = 86400 * S, 3600 * S, 60 * S
WEEKS = {"beat": 5 * MINUTE, "lost_after": 16 * MINUTE, "watchdog": 16 * MINUTE, "rest_after": 10 * MINUTE, "open_again": MINUTE, "keep": 40 * DAY, "fetch": MINUTE}


def long_program(rng):
    """Saves, and one or two waits: an hour, some days, or a week."""
    ops = []
    for _ in range(rng.randint(1, 2)):
        ops += [{"kind": "saved", "compute": rng.randint(1, 500) * MS},
                {"kind": "waiting", "compute": MS, "wait": rng.choice([HOUR, 10 * HOUR, 2 * DAY, 4 * DAY, 7 * DAY])}]
    return ops + [{"kind": "saved", "compute": 5 * MS}, {"kind": "ended", "compute": 5 * MS}]


def releases(seed, rules):
    """Twelve days with a new image every day, and calls that wait for up to a week. Some images change the actors' tables, some of
    these changes are such that older images cannot live with them. A release is sometimes taken back for some hours. Every image is
    retired two days after it was replaced. The server program is replaced too, and Rivet starts actors only on the newest one.
    Some calls are cancelled or started again. A server stops, hangs or is cut off about four times a day."""
    w = C.World(seed, rules, servers=4, lost_reply=0.02, lost_message=0.02, limits=WEEKS, payloads="mixed", releases=True)
    for i in range(90):
        call, actor, t = "c%d" % i, "a%d" % w.rng.randrange(12), w.rng.randrange(12 * DAY)
        w.add_call(call, actor, long_program(w.rng))
        w.at(t, ask_for_hours, w, call, actor, 12)
        kind = w.rng.random()
        for _ in range(2 if kind < 0.2 else 1 if kind < 0.25 else 0):  # the wish comes twice
            t += w.rng.randrange(HOUR, 2 * DAY)
            if kind < 0.2 and getattr(rules, "AGAIN", False):
                w.at(t, end_by_hand, w, call, actor, 8, long_program(w.rng), True)
            else:
                w.at(t, end_by_hand, w, call, actor, 8)
    tables, lives_with_newest, first = 1, ["b1"], 5 if w.rng.random() < 0.3 else 1  # some teams leave their tables alone for days
    for day in range(1, 11):
        image, kind = "b%d" % (day + 1), w.rng.random()
        tables += kind < 0.6 and day >= first
        if kind < 0.3 and day >= first:
            lives_with_newest = []  # a change that no older image can live with
        w.at(day * DAY, w.release, image, tables, [tables], list(lives_with_newest))
        lives_with_newest.append(image)
        w.at((day + 2) * DAY, w.retire, "b%d" % day, HOUR)
        if w.rng.random() < 0.25:
            w.at(day * DAY + 2 * HOUR, w.set_default, "b%d" % day)
            w.at(day * DAY + 8 * HOUR, w.set_default, image)
        if w.rng.random() < 0.5:
            w.at(day * DAY + w.rng.randrange(12 * HOUR), w.new_program)
    for i in range(8):  # actors that are new after some images have gone. They hold a change of their tables back, and get another call
        actor = "new%d" % (i % 4)
        t = w.rng.randrange(3 * DAY + 2 * HOUR, 5 * DAY) if i < 4 else w.rng.randrange(5 * DAY, 10 * DAY)
        w.add_call("n%d" % i, actor, long_program(w.rng) if i > 3 else [{"kind": "waiting", "compute": MS, "wait": 7 * DAY}, {"kind": "ended", "compute": MS}])
        w.at(t, ask_for_hours, w, "n%d" % i, actor, 12)
    if w.rng.random() < 0.5:  # one machine that reaches everything but the images, for days
        w.at(w.rng.randrange(2 * DAY, 8 * DAY), lambda: w.split(w.rng.choice(sorted(w.servers)), ["images"], 3 * DAY))
    t = HOUR
    while t < 12 * DAY:
        w.at(t, long_fault, w)
        t += int(w.rng.expovariate(1.0 / (6 * HOUR))) + 1
    return finish(w, 12 * DAY, ["deploy", "A18"], 5)


def ask_for_hours(w, call, actor, times):
    """A caller that does not give up: it asks again after some minutes, until the call is known."""
    if times and call not in w.storage.actor(actor)["rows"] and not getattr(w, "quiet", False):
        w.ask(call, actor, 2)
        w.at(w.rng.randrange(20 * MINUTE), ask_for_hours, w, call, actor, times - 1)


def end_by_hand(w, call, actor, times, program=None, first=False):
    """A person cancels a call, or starts it again on new code, and repeats the wish until the call has an outcome. The first wish of
    the day comes even if it has one."""
    row = w.storage.actor(actor)["rows"].get(call)
    if times and row and (first or row["state"] not in ("ended", "forgotten")) and not getattr(w, "quiet", False):
        w.again(call, actor, program) if program else w.cancel(call, actor)
        w.at(MINUTE, end_by_hand, w, call, actor, times - 1, program)


def long_fault(w):
    name, kind = w.rng.choice(sorted(w.servers)), w.rng.random()
    if kind < 0.4:
        w.stop(name)
        w.at(w.rng.randrange(HOUR), w.add_server)
    elif kind < 0.7:
        w.pause(name, w.rng.randrange(6 * HOUR))
    else:
        w.split(name, w.rng.sample(["storage", "placement", "callers", "images"], w.rng.randint(1, 3)), w.rng.randrange(6 * HOUR))


SCENARIOS = {f.__name__: f for f in (leaving, crowded, drains, returning, late_start, between, deploys, forks, failing, engine, resting, clocks, releases, waking, kinds, takeovers, forged, outward, planned)}
# Moments that a batch must reach at least once, or it proves nothing about them.
MOMENTS = {
    "leaving": ["a stop during a call", "a call continued by another life", "a wait that ended in another life", "a repeated call",
                "another input under a used number", "a failed call", "a cancelled call", "a stale commit refused",
                "a lost reply to a commit that happened", "a lost reply to a commit that did not happen",
                "a call finished that nobody heard", "a planned move", "a machine gone before its drain ended", "pause", "split"],
    "crowded": ["a stale commit refused", "a call continued by another life", "a stop between commit and reply"],
    "returning": ["a call continued by another life", "a wait that ended in another life", "split"],
    "late_start": ["a planned move", "pause"],
    "between": ["a call between actors", "a reply that reached another life", "an outcome forgotten", "a caller too late for the outcome",
                "a call continued by another life", "an asker heard: damaged", "an asker heard: deadline"],
    "deploys": ["deploy", "a call left without its build", "a call continued by another life"],
    "releases": ["deploy", "an old image deleted", "an actor's tables changed", "calls of two images open in one actor", "a call started again",
                 "a cancelled call", "an actor slept", "a call continued by another life", "a wait that ended in another life"],
    "waking": ["a stop during a call", "a call continued by another life", "a wait that ended in another life", "an actor slept"],
    "takeovers": ["a call taken over", "a call taken over while it asked", "a call taken over while it waited", "a call that outlived its image", "a call left without its build",
                  "a call continued by another life", "a wait that ended in another life", "an actor's tables changed", "a lost reply to a commit that happened"],
    "forged": ["a call between actors", "a reply that reached another life", "a call continued by another life", "an outcome forgotten", "a planned move"],
    "forks": ["fork", "a damaged row refused", "a call continued by another life"],
    "failing": ["pause", "a call continued by another life", "a lost reply to a commit that did not happen", "a stop during a call"],
    "engine": ["pause", "split", "a stop during a call", "a call continued by another life", "a wait that ended in another life"],
    "resting": ["an actor slept", "a wait that ended in another life", "a call continued by another life"],
    "clocks": ["pause", "a wait that ended in another life", "a call continued by another life"],
    "kinds": ["a stop during a call", "a call continued by another life", "a wait that ended in another life"],
    "outward": ["a broadcast sent by two lives", "a request sent by two lives", "a broadcast that nobody saw", "a broadcast seen twice", "a request seen twice",
                "a scheduled call that ran", "a scheduled call that began in another life", "a scheduled call cancelled", "an actor slept", "a stop during a call"],
    "planned": ["a broadcast sent by two lives", "a request sent by two lives", "a broadcast that nobody saw", "a broadcast seen twice", "a request seen twice",
                "a scheduled call that ran", "a scheduled call that began in another life", "a scheduled call cancelled", "a stop during a call"],
    "drains": ["a planned move", "a call continued by another life"],
}


def disturbed_moves(run):
    """A17 speaks of machines that can work: not of those that were hung, cut off or slow while they left."""
    head, lines, final, known = run
    bad = {x.get("server") for x in lines if x["event"] in ("pause", "split")}
    for m in known["moves"]:
        m["disturbed"] = m["server"] in bad or head["disturbed"]
    del head["disturbed"]
    return run


def one(job):
    scenario, seed, keep, command = job
    rules = remote.Remote(*command) if command else decisions
    try:
        run = SCENARIOS[scenario](seed, rules)
    finally:
        if command:
            rules.close()
    run[0]["disturbed"] = scenario != "drains"
    run = disturbed_moves(run)
    if keep:
        H.write(os.path.join(keep, "%s-%d" % (scenario, seed)), *run)
    v = check.judge(*run)
    quiet = v.word == "does not count" and all(w.startswith("never reached: ") for w in v.why)
    return seed, "quiet" if quiet else v.word, v.rules, v.text(), v.moments, dict(v.checked), len(run[1])


def batch(scenario, first, seeds, jobs=2, keep=None, command=None):
    work = [(scenario, s, keep, command) for s in range(first, first + seeds)]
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
    p.add_argument("--decisions", metavar="COMMAND", help="a program that decides, over a pipe")
    p.add_argument("--until", metavar="RULE", help="stop at the first story that breaks this rule; exit code 1 when found, 0 when not")
    p.add_argument("--sleeps", action="store_true", help="that program knows the events `rest`, `left` and `again`")
    p.add_argument("--cleans", action="store_true", help="that program sends `ask_needed` and knows `needed`: no answer may stay for ever (A20)")
    p.add_argument("--takes", action="store_true", help="that program knows `converted` and `kept`, so a newer image can take a call over")
    p.add_argument("--quiet", type=int, default=0, metavar="N", help="for new seeds: up to N stories may miss an expected moment by chance. They are named")
    a = p.parse_args()
    if a.decisions:
        a.decisions = a.decisions, a.sleeps, a.cleans, a.takes
    if a.until:
        for seed in range(a.first, a.first + a.seeds):
            _, _, rules, text, _, _, _ = one((a.scenario, seed, None, a.decisions))
            if a.until in rules:
                print("%s broken by seed %d (all rules broken there: %s)" % (a.until, seed, " ".join(rules)))
                return 1
        print("no story of %d breaks %s" % (a.seeds, a.until))
        return 0
    code = 0
    for scenario in [a.scenario] if a.scenario else sorted(SCENARIOS):
        results = batch(scenario, a.first, a.seeds, a.jobs, a.keep, a.decisions)
        words = [r[1] for r in results]
        quiet = words.count("quiet")
        if quiet > a.quiet:
            words, quiet = ["does not count" if w == "quiet" else w for w in words], 0
        moments = set().union(*[r[4] for r in results])
        checked = {rule: sum(r[5].get(rule, 0) for r in results) for rule in check.RULES}
        missing = [m for m in MOMENTS[scenario] if m not in moments and not (a.decisions and (m == "an actor slept" and not a.sleeps or ("taken over" in m or "outlived" in m) and not a.takes))]
        print("%s, seeds %d to %d: %d pass, %d broken, %d do not count%s; %d lines" % (
            scenario, a.first, a.first + a.seeds - 1, words.count("pass"), words.count("broken"), words.count("does not count"),
            ", %d too quiet" % quiet if quiet else "",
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
