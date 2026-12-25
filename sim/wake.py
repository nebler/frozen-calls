#!/usr/bin/env python3
"""Rivet confirms a wake-up job when it is in the actor's database. Its engine hears of it a little later, by a message that dies with
the server. What closes this gap, and what does it cost?

  sim/wake.py [--seeds 10] [--jobs 2]

A way of waking is: `ack` (nothing is accepted before the engine has the alarm), `keep` (the job is never removed, only moved to a long
interval of so many seconds) and `watch` (nobody, "all" actors, or only "new" ones: those that no alarm of their own has started yet)."""
import argparse
import multiprocessing
import sys

import cluster as C
import rivet
from cluster import MS, S
from watcher import Watcher

WATCH = "watch"
WAYS = {
    "today: the job is confirmed": dict(ack=False, keep=None, watch=None),
    "a: the job is kept": dict(ack=False, keep=600, watch=None),
    "b: wait for the engine": dict(ack=True, keep=None, watch=None),
    "c: a watcher": dict(ack=False, keep=None, watch="all"),
    "a and c: kept, a watcher for new actors": dict(ack=False, keep=600, watch="new"),
}
GOOD = [w for name, w in WAYS.items() if name[0] in "bc" or " and c" in name]
VISIT, AGAIN = 30 * S, 10 * S  # an actor that is awake is visited after this time; a visit is repeated after that
GAP = 100 * MS                  # the engine hears of a confirmed job up to this much later


class Engine(rivet.Rivet):
    """Why was this actor started? Rivet tells it (`has_wake`)."""
    def __init__(self, world):
        super().__init__(world)
        self.by_alarm, self.starts_of = {}, {}

    def ensure(self, actor):
        alarm = actor not in self.asks and self.wakes.get(actor, (self.w.now + 1,))[0] <= self.w.now
        done = super().ensure(actor)
        if done:
            self.by_alarm[self.gen] = alarm
            self.starts_of[actor] = self.starts_of.get(actor, 0) + 1
        return done

    def forward(self, actor, what, *args):
        p = self.at.get(actor)
        if p and p["started"]:
            self.w.send("placement", p["server"], what, *args)
        else:
            self.ensure(actor)

    def on_store(self, conn, actor, due):
        self.forward(WATCH, "store", conn, actor, due)

    def on_remove(self, actor, nr):
        self.forward(WATCH, "remove", actor, nr)

    def on_visit(self, actor, nr):
        asleep = actor not in self.at
        self.forward(actor, "visit", actor, nr)
        if asleep and actor in self.at and self.w.visit_kills and self.w.rng.random() < 0.5:  # the server dies while it starts the visited actor
            self.w.visit_kills -= 1
            self.w.at(self.w.rng.randrange(10 * MS), self.w.stop, self.at[actor]["server"])
            self.w.at(S, self.w.add_server)


class Server(C.Server):
    way = {}

    def open(self, actor, gen, only_if):
        super().open(actor, gen, only_if)
        self.actors[actor].update(nr=0, gone=0, job=False, engine=False, watched=False, ok=True, until=None, known=False, idle=False)

    def opened(self, result, actor, id, only_if):
        slot = self.slot(actor, id)
        if slot and not slot["mind"] and result:
            a, alarm = self.w.storage.actor(actor), self.w.placement.by_alarm.get(slot["gen"], False)
            slot["known"] = a["known"] = a.get("known", False) or alarm  # part of the start transaction
            if actor == WATCH:
                slot["life"] = result[0]
                self.line("woke", actor, life=slot["life"])
                slot["mind"] = Watcher(slot["life"], dict(a.setdefault("rows of others", {})), a.get("last", 0), slot["known"])
                self.w.send(self.name, "placement", "started", self.name, actor, slot["gen"])
                self.tell(actor, id, "opened")
                return self.tick(slot)
        super().opened(result, actor, id, only_if)

    # The alarm of an actor: a job in its database, a message to the engine, and a row at the watcher.
    def do_set_alarm(self, actor, slot, due=None):
        self.serial += 1
        slot.update(token=(slot["life"], self.serial), job=False, engine=False, ok=False, until=due, nr=0, idle=False)
        slot["watched"] = actor == WATCH or not self.way["watch"] or (self.way["watch"] == "new" and slot["known"])
        self.save_job(actor, slot, slot["token"], due)
        self.register(actor, slot, slot["token"], due)

    def save_job(self, actor, slot, token, due):
        if self.actors.get(actor) is slot and slot["token"] == token and not slot["job"]:
            self.w.transaction(self, lambda: self.job(actor, slot["life"]), self.job_saved, actor, slot, token, due)
            self.after(self.w.limits["commit"], self.save_job, actor, slot, token, due)

    def job(self, actor, life):
        self.w.writes["job"] += 1
        return life == self.w.storage.actor(actor)["life"]

    def job_saved(self, result, actor, slot, token, due):
        if self.actors.get(actor) is slot and slot["token"] == token and not slot["job"] and result:
            slot["job"] = True
            # Confirmed. The message to the engine still stands in the memory of this server.
            self.after(self.w.rng.choice([1, 1, 1, self.w.rng.randint(1, 100)]) * GAP // 100, self.say_alarm, actor, slot, token, due)
            self.maybe_set(actor, slot)

    def say_alarm(self, actor, slot, token, due):
        if self.actors.get(actor) is slot and slot["token"] == token and not slot["engine"]:
            self.w.send(self.name, "placement", "alarm", self.name, actor, token, self.alarm_time(due))
            self.after(self.w.limits["commit"], self.say_alarm, actor, slot, token, due)

    def on_alarm_ok(self, actor, token):
        slot = self.actors.get(actor)
        if slot and slot["token"] == token and not slot["engine"]:
            slot["engine"] = True
            self.maybe_set(actor, slot)

    def maybe_set(self, actor, slot):
        if slot["job"] and (slot["engine"] or not (self.way["ack"] or actor == WATCH)) and slot["watched"] and not slot["ok"]:
            slot["ok"] = True
            self.tell(actor, slot["id"], "alarm_set")

    def do_drop_alarm(self, actor, slot):
        """Nothing is open any more."""
        slot["idle"] = True
        if self.way["keep"]:
            self.serial += 1
            slot.update(token=(slot["life"], self.serial), job=False, engine=False, ok=True, until=self.wall() + self.way["keep"] * S)
            self.save_job(actor, slot, slot["token"], slot["until"])
            if self.way["watch"] == "new" and not slot["known"]:
                # Visit it only after its own alarm must have come. A visit before that moves the job on, and the actor stays new for ever.
                self.w.send(self.name, "placement", "store", (self.name, slot["id"]), actor, self.w.now + self.way["keep"] * S + VISIT)
        else:
            self.w.writes["job"] += 1
            super().do_drop_alarm(actor, slot)
        self.leave_watcher(actor, slot, idle=True)

    def on_ring(self, actor, token):
        slot = self.actors.get(actor)
        if slot:
            left = self.w.limits["every"] if slot["until"] is None else max(self.w.limits["every"], slot["until"] - self.wall())
            self.w.send(self.name, "placement", "engine_alarm", actor, self.w.now + left, token)

    # The watched actor's side.
    def register(self, actor, slot, token, due):
        if self.actors.get(actor) is slot and slot["token"] == token and not slot["watched"]:
            visit = self.w.now + (VISIT if due is None else max(0, due - self.wall()) + VISIT)
            self.w.send(self.name, "placement", "store", (self.name, slot["id"]), actor, visit)
            self.after(2 * S, self.register, actor, slot, token, due)

    def on_stored(self, conn, actor, nr):
        slot = self.slot(actor, conn[1])  # a reply counts only in the life that asked, and never after its number was given back
        if slot and nr > max(slot["gone"], slot["nr"]):
            slot["nr"] = nr
            if slot["ok"]:
                self.leave_watcher(actor, slot, idle=self.idle(slot))
            else:
                slot["watched"] = True
                self.maybe_set(actor, slot)

    def beat(self):
        """Rivet lets an actor sleep that has had nothing to do for 30 s."""
        super().beat()
        for actor, slot in list(self.actors.items()):
            if actor != WATCH and slot["mind"] and slot["ok"] and self.idle(slot) and self.w.now - slot["heard"] > 30 * S and self.hung_at is None:
                self.drop(actor)

    def idle(self, slot):
        return slot["idle"]

    def leave_watcher(self, actor, slot, idle):
        if slot["nr"] and (slot["known"] if self.way["watch"] == "new" else idle):
            self.w.send(self.name, "placement", "remove", actor, slot["nr"])
            slot.update(gone=slot["nr"], nr=0)

    def on_visit(self, actor, nr):
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            if nr == slot["gone"]:
                slot.update(gone=0)  # the removal was lost
            slot["nr"] = max(nr, slot["nr"])
            self.leave_watcher(actor, slot, idle=self.idle(slot))

    # The watcher's side.
    def tick(self, slot):
        if self.actors.get(WATCH) is slot:
            self.tell(WATCH, slot["id"], "tick", now=self.w.now, again=AGAIN)
            self.after(S, self.tick, slot)

    def on_store(self, conn, actor, due):
        if WATCH in self.actors:
            self.tell(WATCH, self.actors[WATCH]["id"], "store", conn=conn, whom=actor, due=due)

    def on_remove(self, actor, nr):
        if WATCH in self.actors:
            self.tell(WATCH, self.actors[WATCH]["id"], "remove", whom=actor, nr=nr)

    def do_keep(self, _, slot, ticket, rows, last):
        def act():
            a = self.w.storage.actor(WATCH)
            if a["life"] != slot["life"]:
                return "fenced"
            self.w.writes["watcher"] += 1
            for actor, row in rows.items():
                a["rows of others"].pop(actor, None)
                if row:
                    a["rows of others"][actor] = row
            a["last"] = last
            return "committed"

        def heard(result):
            if self.actors.get(WATCH) is slot and slot["mind"].flight and slot["mind"].flight[0] == ticket:
                self.tell(WATCH, slot["id"], result, ticket=ticket)
        self.w.transaction(self, act, heard)
        self.after(self.w.limits["commit"], heard, "unknown")

    def do_stored(self, _, slot, conn, actor, nr):
        self.w.send(self.name, conn[0], "stored", conn, actor, nr)

    def do_visit(self, _, slot, actor, nr):
        self.w.visits += 1
        self.w.send(self.name, "placement", "visit", actor, nr)

    # The moment that matters: the first save of a call is confirmed, and the server dies.
    def committed(self, result, actor, slot, ticket):
        c = slot["commits"].get(ticket)
        super().committed(result, actor, slot, ticket)
        if c and c["kind"] == "accepted" and result == "committed":
            self.w.first_saves.append(self.w.now - self.w.sent_at.get(c["call"], self.w.now))
            if self.w.kills and self.w.rng.random() < self.w.kill_share and self.alive:
                self.w.kills -= 1
                self.w.stop(self.name)
                other = self.w.placement.at.get(WATCH, {}).get("server")
                if other in self.w.servers and self.w.rng.random() < 0.5:  # and the watcher's server in the same moment
                    self.w.stop(other)
                    self.w.at(S, self.w.add_server)
                self.w.at(self.w.rng.randrange(2 * S), self.w.add_server)


def world(seed, rules, way, servers=6, kills=0, **f):
    w = C.World(seed, rules, servers=0, vague=True, placement=Engine, server=type("Server", (Server,), {"way": way}), **f)
    w.writes, w.visits, w.kills, w.kill_share, w.first_saves, w.visit_kills = {"job": 0, "watcher": 0}, 0, kills, 0.3, [], kills // 3
    for _ in range(servers):
        w.add_server()
    if way["watch"]:
        make_ready(w)
    return w


def make_ready(w):
    """Whoever starts the pool asks the watcher until its alarm has started it once. Nobody does later."""
    if not w.storage.actor(WATCH).get("known"):
        if not w.placement.wakes.get(WATCH):
            w.placement.ensure(WATCH)
        w.at(S, make_ready, w)


def story(seed, way, kills, actors=20, length=3600):
    """One hour: every actor gets one call, and half of them one more, much later. Nobody asks twice. How many calls stand still?"""
    import run
    w = world(seed, run.decisions, way, kills=kills, limits=dict(rivet.TIMES, threshold=7 * S, patience=8 * S))
    n = 0
    for i in range(actors):
        for _ in range(1 + i % 2):
            call = "c%d" % n
            n += 1
            w.add_call(call, "a%d" % i, [{"kind": "saved", "compute": 20 * MS}, {"kind": "waiting", "compute": MS, "wait": 3 * S}, {"kind": "ended", "compute": 20 * MS}])
            w.at(w.rng.randrange(30 * S, 1200 * S), w.ask, call, "a%d" % i, 1)
    w.run(length * S)
    rows = [r for name, a in w.storage.actors.items() if name != WATCH for r in a["rows"].values()]
    starts = w.placement.starts_of
    return {"accepted": len(rows), "stranded": sum(r["state"] not in ("ended", "forgotten") for r in rows), "starts": sum(v for k, v in starts.items() if k != WATCH),
            "watcher starts": starts.get(WATCH, 0), "visits": w.visits, "job": w.writes["job"], "watcher": w.writes["watcher"], "first": sorted(w.first_saves)}


def watcher_away(seed):
    """The watcher's server dies, and a second later calls arrive for actors that it does not know. How long until they are saved?"""
    import run
    w = world(seed, run.decisions, WAYS["c: a watcher"], limits=dict(rivet.TIMES, threshold=7 * S, patience=8 * S))
    for i in range(20):
        w.add_call("c%d" % i, "a%d" % i, [{"kind": "ended", "compute": 20 * MS}])
        w.at(61 * S + i * 10 * MS, w.ask, "c%d" % i, "a%d" % i, 20)
    w.at(60 * S, lambda: w.stop(w.placement.at[WATCH]["server"]))
    w.run(200 * S)
    return w.first_saves


def cell(job):
    name, seeds, kills = job
    rs = [story(s, WAYS[name], kills) for s in range(1, seeds + 1)]
    total = lambda k: sum(r[k] for r in rs)
    first = sorted(x for r in rs for x in r["first"])
    calls = total("accepted")
    return name, kills, total("stranded"), ["%d of %d" % (total("stranded"), calls), "%.2f" % (total("starts") / calls), "%.2f" % (total("job") / calls), "%.2f" % (total("watcher") / calls),
                                            "%.2f" % (total("visits") / calls), "%.0f ms" % (first[len(first) // 2] / MS), "%.0f ms" % (first[int(len(first) * 0.99)] / MS), "%.1f s" % (first[-1] / S)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seeds", type=int, default=10)
    p.add_argument("--jobs", type=int, default=2)
    a = p.parse_args()
    with multiprocessing.Pool(a.jobs) as pool:
        away = sorted(x for r in pool.map(watcher_away, range(1, a.seeds + 1)) for x in r)
        rows = pool.map(cell, [(name, a.seeds, kills) for kills in (0, 6) for name in WAYS], chunksize=1)
    print("| way | servers killed | stranded | starts per call | job writes per call | watcher commits per call | visits per call | ask to first save, median | 99 of 100 | longest |\n|" + "---|" * 10)
    bad = 0
    for name, kills, stranded, row in rows:
        print("| %s | %s | %s |" % (name, kills or "none", " | ".join(row)))
        bad += bool(stranded) != (kills > 0 and WAYS[name] not in GOOD)
    print("watcher's server dies: %d of %d new actors get their first save, after %.0f to %.0f s" % (len(away), 20 * a.seeds, away[0] / S, away[-1] / S))
    print("as proved: every good way strands nothing, the others do" if not bad else "%d rows are not as proved" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
