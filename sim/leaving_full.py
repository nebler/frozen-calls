#!/usr/bin/env python3
"""A machine with a hypervisor is told to leave while many calls saved as memory are open on it. Where do they go, and how long does it take?

  sim/leaving_full.py [--calls 1000] [--start MS] [--every 16] [--lanes one|each] [--order any|due] [--seed 1] [--jobs 2] [--only TEXT]

Every call waits, one in each actor, and is due at some moment of the ten minutes after the order to leave. "Awake": all actors are
loaded on the machine at that moment, the worst case. The machine has 30 s of notice. A new one of its kind is ordered at once and
joins after 30 s, if the row says so. "Full": all 64 places of a machine are taken by calls that compute, and as many
more wait for a place: about five minutes of work for each machine.

Moving an actor, as the Real engine team measured it (one busy Mac, engine 3.1.4, a server that leaves with 100 and with 1,000 waiting actors):
they are given back one after another, 8 ms each (5 to 11), and are up elsewhere 2.15 s after that, one every 16 ms (tests/real/RESULTS.md, 18). The last two numbers are the
line through the middle of the two measured ends (3.5 to 4.0 s and 15.7 to 20.5 s). **The 16 ms are a mean and no constant of the engine:** later runs had means from 7.7 to 43 ms, and
starts that came in bunches. --every sets another mean; this program always spaces them evenly. A second receiving server did not make the starts faster, with all on one machine, so
the line is one for all (--lanes one). One for each receiving machine (--lanes each) is a what-if that no measurement supports. An actor that slept is up after 120 ms (81 to 151 ms were measured), in the same line (assumed). More than 1,000 actors is a guess with the same line. Putting an actor to sleep costs as much as giving it back (assumed).
The machine is filled before the order to leave, and nobody stands in line for that.
With --start instead: all are given back at once, a start takes that many ms, 64 at once on a machine. All times are simulated and follow from that. Runs of up to 10,000 calls are judged by history/check.py. Larger
ones keep no history, so there only the calls are counted."""
import argparse
import collections
import multiprocessing
import sys

import economics as E
import scale
from run import MS, S, C, check, decisions
import run
from frames_economics import Apart

START, NOTICE, DURING, PLACES, LEAST = 120 * MS, 30, 600, scale.LOADED, 5 * S
GIVE, APART, EVERY = 8 * MS, 2150 * MS, 16 * MS  # measured: giving one back; from there to its start elsewhere; between two starts
SIZES = (("memory, 7 KB", 7000), ("frame, 243 to 404 bytes", 404))


class Uncounted(collections.Counter):
    """Whose turn came how often is not asked here, and with many actors it takes long to count."""

    def __setitem__(self, key, value):
        pass


class Machine(scale.Worker):
    """Starting an actor takes a while, and only 64 are started at once."""
    sleep_first, gives_back, start, lanes, order, every = False, False, START, "one", "any", EVERY  # start None: as measured

    def __init__(self, *args):
        self.coming, self.line_up, self.starting = {}, collections.deque(), 0
        super().__init__(*args)
        self.turns = Uncounted()

    def on_start(self, actor, gen, default=None):
        if actor in self.actors or self.leaving is not None:
            return super().on_start(actor, gen, default)
        new, self.coming[actor] = actor not in self.coming, gen
        if new and self.start is None and self.w.now < self.w.told_at:
            self.after(START, self.begin, actor)  # filling the machine is not measured here, so nobody stands in line for it
        elif new and self.start is None:
            lane = self if self.lanes == "each" else self.w
            lane.next_free = max(self.w.now, getattr(lane, "next_free", 0)) + self.every
            self.after(lane.next_free - self.w.now + (APART if actor in self.w.handed else START), self.begin, actor)
            self.w.handed.discard(actor)
        elif new:
            self.line_up.append(actor)
            self.next_start()

    def next_start(self):
        while self.line_up and self.starting < scale.LOADED:
            self.starting += 1
            self.after(self.start, self.begin, self.line_up.popleft())

    def begin(self, actor):
        self.starting -= 1
        gen = self.coming.pop(actor)
        if self.gives_back and actor[0] == "a" and self.loaded + len(self.queue) >= PLACES:
            self.after(LEAST, self.release, actor, gen)  # the shortest period of a job on Rivet. Then the engine chooses again
        else:
            super().on_start(actor, gen)
        self.next_start()

    def tell(self, actor, id, event, **f):
        slot = self.actors.get(actor)
        if event == "rest" and slot and slot["mind"] and slot["mind"].alarm == "none" and slot["mind"].idle():
            return self.do_asleep(actor, slot)  # all its calls are over: Rivet lets such an actor sleep
        super().tell(actor, id, event, **f)

    def one_after_another(self, act, then):
        """Whoever computes comes last: a call that is due in the meantime is not cut."""
        actors = list(self.actors)  # in the order in which they came, and here that is the order in which their calls are due
        if self.order == "any":
            self.w.rng.shuffle(actors)
        actors.sort(key=lambda a: bool(self.actors[a]["runs"]))
        for i, actor in enumerate(actors):
            self.after(i * GIVE, act, actor)
        self.after(len(actors) * GIVE, then)

    def rest_one(self, actor):
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            self.tell(actor, slot["id"], "rest", now=self.wall())

    def drain_one(self, cut, actor):
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            self.w.told(self.name, actor, cut)
            self.w.handed.add(actor)
            self.tell(actor, slot["id"], "drain", limit=cut)
        elif slot:
            self.drop(actor)

    def on_leave(self, cut=None):
        """With `sleep_first` an actor whose calls only wait goes to sleep before the machine is emptied: nobody starts it until it is due."""
        if self.sleep_first and self.leaving is None and not getattr(self, "asked_to_rest", False):
            self.asked_to_rest = True
            self.w.placement.leaving.add(self.name)
            if self.start is None:
                return self.one_after_another(self.rest_one, lambda: self.on_leave(cut))
            for actor, slot in list(self.actors.items()):
                if slot["mind"]:
                    self.tell(actor, slot["id"], "rest", now=self.wall())
            self.after(2 * S, self.on_leave, cut)
        elif self.start is None and self.leaving is None:
            self.leaving = self.w.now
            self.w.send(self.name, "placement", "beat", self.name, True)
            self.one_after_another(lambda actor: self.drain_one(self.w.limits["cut"] if cut is None else cut, actor), self.maybe_leave)
        else:
            super().on_leave(cut)


class Scheduler(Apart):
    """The engine chooses among all machines of the right kind and does not know which are full. With `informed` it is told, and it leaves an
    actor in its rows as long as no machine has a free place."""
    informed = counts = False  # `knows` is something else in cluster.py

    def ensure(self, actor):
        before = self.leaving
        if actor.startswith("busy"):  # the work that fills the others, the same for each
            others = [n for n in sorted(self.seen) if n != self.w.first]
            self.leaving = set(self.seen) - {others[int(actor[4:]) % len(others)]} if others else before
        elif self.informed:
            self.leaving = before | {n for n in self.seen if n in self.w.servers and self.w.servers[n].loaded + len(self.w.servers[n].queue) >= PLACES}
        elif self.counts:  # what Rivet's engine does (read, docs/placing.md): two at random, and of these the one with fewer actors
            able = sorted(n for n in self.seen if n not in before and n not in self.w.only_frames and n in self.w.servers)
            if able:
                two = self.w.rng.choices(able, k=2)
                best = min(two, key=lambda n: len(self.w.servers[n].actors) + len(self.w.servers[n].coming))
                self.leaving = set(self.seen) - {best}
        super().ensure(actor)
        self.leaving = before


class NoHistory:
    lines = ()

    def add(self, *args, **f):
        return {}


# name: (others with a hypervisor, are they full, a new one comes, the scheduler knows who is full (or COUNTS: how many actors each has), actors sleep first, awake, kind)
COUNTS, RETURNS = "counts", "counts, and a full machine gives the actor back"
CASES = {
    "memory; two others have room": (2, False, True, False, False, True, "memory"),
    "memory; two others have room; put to sleep first": (2, False, True, False, True, True, "memory"),
    "memory; the others are full, no new one": (2, True, False, False, False, True, "memory"),
    "memory; the others are full": (2, True, True, False, False, True, "memory"),
    "memory; the others are full; put to sleep first": (2, True, True, False, True, True, "memory"),
    "memory; the others are full; the scheduler knows": (2, True, True, True, False, True, "memory"),
    "memory; the others are full; as Rivet chooses": (2, True, True, COUNTS, False, True, "memory"),
    "memory; the others are full; as Rivet chooses, put to sleep first": (2, True, True, COUNTS, True, True, "memory"),
    "memory; the others are full; as Rivet chooses, a full one gives back": (2, True, True, RETURNS, False, True, "memory"),
    "memory; the others are full; as Rivet chooses, a full one gives back, put to sleep first": (2, True, True, RETURNS, True, True, "memory"),
    "memory; the others are full; both": (2, True, True, True, True, True, "memory"),
    "memory; it was the only one": (0, False, True, False, False, True, "memory"),
    "memory; it was the only one; put to sleep first": (0, False, True, False, True, True, "memory"),
    "memory; the actors slept already; it was the only one": (0, False, True, False, False, False, "memory"),
    "frames; 16 others without a hypervisor": (16, False, True, False, False, True, "frame"),
}


class World(C.World):
    kind = "memory"

    def __init__(self, *args, **f):
        self.handed = set()  # given back by the machine that leaves, and not started elsewhere yet
        self.told_at = 0  # when the machine is told to leave
        super().__init__(*args, **f)

    def send(self, source, target, kind, *args):
        """An actor that stands in line hears the same order to start again with every beat. That changes nothing and is most of the work of a large run."""
        server = self.servers.get(target)
        if kind == "start" and server and server.alive and server.coming.get(args[0]) == args[1]:
            return
        super().send(source, target, kind, *args)

    def is_memory(self, call):
        return self.kind == "memory"

    def payloads(self, call, step):
        return "frame"  # small ones in any case, so that 100,000 of them fit into this program. Their sizes are multiplied in main()

    # Here every actor is moved once, so its move is found by its name. The search in cluster.py takes long with many.
    def told(self, server, actor, cut):
        super().told(server, actor, cut)
        self.by_name = getattr(self, "by_name", {})
        self.by_name[actor] = self.moves[-1]

    def move(self, server, actor):
        m = getattr(self, "by_name", {}).get(actor)
        return m if m and m["server"] == server and "empty_ns" not in m else None

    def moved(self, actor, life, server):
        m = getattr(self, "by_name", {}).get(actor)
        if m and m["server"] != server:
            m.setdefault("next_ns", self.now)


def ask_until_saved(w, call, actor):
    """The caller leaves once its call is saved. An actor whose callers wait on an open connection cannot sleep."""
    if call not in w.storage.actor(actor)["rows"]:
        w.ask(call, actor, 1)
        w.at(S, ask_until_saved, w, call, actor)


def story(job):
    name, calls, start, lanes, order, seed, every = job
    others, full, new, knows, sleep_first, awake, kind = CASES[name]
    decisions.Actor.most = 1000
    Machine.every = every * MS
    Machine.start, Machine.lanes, Machine.order = start and start * MS, lanes, order
    World.kind, Machine.sleep_first, Scheduler.informed, Scheduler.counts = kind, sleep_first, knows is True, knows in (COUNTS, RETURNS)
    Machine.gives_back = knows == RETURNS
    w = World(seed, decisions, servers=1, server=Machine, full=100 if kind == "memory" else 0, placement=Scheduler,
              limits={"beat": S, "lost_after": 46 * S, "keep": 10**6 * S, "commit": 30 * S, "patience": 3 * S, "rest_after": 10**6 * S if awake else 2 * S, "open_again": 60 * S, "skew": 0})
    judged = calls <= 10_000
    if not judged:
        w.rec = NoHistory()
    load = max(20, calls // 400)  # seconds until all calls are saved
    told, due = (load + 30) * S, {}
    w.told_at = told
    for i in range(calls):
        call = "c%d" % i
        due[call] = told + 5 * S + i * DURING * S // calls
        w.add_call(call, "a%d" % (i * 7919 % calls), [scale.Until({"kind": "waiting", "compute": 0, "wait": 0}, w, due[call]), {"kind": "ended", "compute": MS}])
        w.at(S + i * load * S // calls, ask_until_saved, w, call, "a%d" % (i * 7919 % calls))
    w.run(told - 20 * S)
    first = w.first = next(iter(w.servers))
    for _ in range(others):
        w.add_server()
    if full:  # each of the others is filled by calls that compute for minutes
        for i in range(others * PLACES * 2):
            w.add_call("long%d" % i, "busy%d" % i, [{"kind": "ended", "compute": 5 * S // 2}])
            w.at(told - 15 * S - w.now, ask_until_saved, w, "long%d" % i, "busy%d" % i)
    w.run(told)
    here = len(w.servers[first].actors)
    waiting = sum(r["state"] == "waiting" for a in w.storage.actors.values() for r in a["rows"].values())
    call_of = {"a%d" % (i * 7919 % calls): "c%d" % i for i in range(calls)}
    old = {a: x["life"] for a, x in w.storage.actors.items() if a[0] == "a"}
    if start:  # as measured: no actor sleeps by itself, each is told so in its turn
        w.limits["rest_after"] = 2 * S
    if new:
        w.at(E.BOOT * S, w.add_server)
    w.leave(first, NOTICE * S, 5 * S)
    server, empty, back = w.servers[first], None, None
    while w.now < told + (DURING + 2400) * S and (w.now <= told + DURING * S or any(c not in w.ended_at for c in due)):
        w.run(w.now + (100 * MS if empty is None or back is None and w.now < told + 60 * S else S))
        if empty is None and not server.actors and server.alive and first in w.placement.leaving:
            empty = w.now - told
        if server.leaving is not None and (empty is not None or not server.alive):
            w.limits["rest_after"] = 2 * S  # not before: the server of today does not let such actors sleep
        if back is None and (empty is not None or not server.alive):
            old = {a: n for a, n in old.items() if w.storage.actors[a]["life"] == n and call_of[a] not in w.ended_at}
            back = None if old else w.now - told
    late = sorted((w.ended_at.get(c, w.now) - t) / S for c, t in due.items())
    rules = []
    if judged:
        result = w.result(run.VERSIONS)
        result[0]["disturbed"] = True
        rules = [r for r in check.judge(*run.disturbed_moves(result)).rules if r != "A1"]
    return name, {"here": here, "waiting": waiting, "empty": empty and empty / S, "back": back and back / S, "late": [late[len(late) // 2], late[len(late) * 99 // 100], late[-1]],
                  "missing": sum(c not in w.ended_at for c in due), "rules": rules, "judged": judged}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--calls", type=int, default=1000)
    p.add_argument("--start", type=int, help="assume this many ms for the start of an actor instead of what was measured")
    p.add_argument("--every", type=int, default=EVERY // MS, help="mean time between two starts, in ms. Measured: 7.7 to 43")
    p.add_argument("--lanes", choices=("one", "each"), default="one", help="is the line for starts one for the engine, or one for each machine")
    p.add_argument("--order", choices=("any", "due"), default="any", help="does the machine give back its actors in any order, or first the one whose call is due first")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--only", default="")
    a = p.parse_args()
    names, bad = [n for n in CASES if a.only in n], 0
    print("%s. %d open calls on the machine. All of them read anew: %s" % ("An actor starts in %d ms" % a.start if a.start else "Moves as measured, one start every %d ms, the line for starts: %s, order: %s, seed %d" % (a.every, a.lanes, a.order, a.seed), a.calls, "; ".join("%s: %.1f MB" % (n, b * a.calls / 1e6) for n, b in SIZES)))
    print("| %d calls | actors on it | empty after | all started elsewhere after | a due call is late: median | 99 of 100 | most | never ended |\n|" % a.calls + "---|" * 8)
    with multiprocessing.Pool(a.jobs) as pool:
        for name, r in pool.imap(story, [(n, a.calls, a.start, a.lanes, a.order, a.seed, a.every) for n in names]):
            print("| %s | %d | %s | %s | %.1f s | %.1f s | %.1f s | %d |" % (name, r["here"], "%.1f s" % r["empty"] if r["empty"] is not None else "not in time",
                  "%.1f s" % r["back"] if r["back"] else "not seen", *r["late"], r["missing"]), flush=True)
            bad += bool(r["rules"]) or r["waiting"] != a.calls
            if r["rules"] or r["waiting"] != a.calls:
                print("PROBLEM: rules %s, %d calls waited" % (r["rules"], r["waiting"]))
    print("rules broken: %s" % ("none" if not bad else bad) if a.calls <= 10_000 else "not judged, %d problems" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
