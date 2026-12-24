"""A cluster in one program: servers, storage with owners, a placement service, callers, a network and a clock.

One seed decides everything. The rules under test are in decisions.py; this file only carries out what they ask for, loses,
delays and repeats messages, stops and pauses servers, and writes down what happens in the format of history/FORMAT.md."""
import copy
import hashlib
import heapq
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "history"))
import history as H  # noqa: E402

MS = 1_000_000
S = 1000 * MS
WALL = 1_800_000_000 * S

LIMITS = {
    "latency": (200_000, 3 * MS),  # one way, for every message
    "commit": 400 * MS,            # wait this long for the reply to a commit, then it is unknown
    "beat": 500 * MS,              # servers report to the placement service
    "lost_after": 3 * S,           # silent for this long: the placement service gives up on a server
    "cut": 1 * S,                  # a drain lets a call compute for this long
    "patience": 4 * S,             # a caller waits this long
    "skew": 200 * MS,              # wall clocks of servers differ by up to this much, both ways
}


def digest(*parts):
    return hashlib.blake2b(repr(parts).encode(), digest_size=6).hexdigest()


def undisturbed(call, program):
    """What the call computes when nothing goes wrong. Every value depends on all local values before it."""
    local, out = digest("start", call), {"steps": {}, "waits": {}}
    for i, op in enumerate(program, 1):
        local = digest(local, i)
        if op["kind"] == "saved":
            out["steps"][str(i)] = digest("value", local)
        elif op["kind"] == "waiting":
            out["waits"][str(i)] = op["wait"]
        else:
            out["outcome"] = [None, op["fault"]] if op.get("fault") else [digest("answer", local), None]
    return out


class Storage:
    """One database per actor. A transaction is applied whole, when its message arrives, and checks who sent it."""

    def __init__(self, world):
        self.w, self.actors = world, {}

    def actor(self, name):
        return self.actors.setdefault(name, {"life": 0, "gen": 0, "rows": {}, "data": []})

    def open(self, name, gen, only_if, server, build, wall):
        a = self.actor(name)
        if (only_if is not None and a["life"] != only_if) or gen < a["gen"]:
            return None  # a start that was ordered before a newer one must not take the actor back
        a["gen"] = gen
        a["life"] += 1
        self.w.journal("woke", name, a["life"], server, build, wall)
        self.w.moved(name, a["life"], server)
        return a["life"], copy.deepcopy(a["rows"])

    def commit(self, name, life, c, server, build, wall):
        a = self.actor(name)
        if life != a["life"]:
            return "fenced"
        row, kind = a["rows"].get(c["call"]), c["kind"]
        if kind == "accepted":
            if row:
                return "fenced"
            a["rows"][c["call"]] = {"step": 0, "input": c["input"], "state": "open", "due": None, "value": None, "fault": None,
                                    "local": None, "build": build}
            self.w.journal(kind, name, life, server, build, wall, call=c["call"], step=0, input_hash=c["input"])
            return "committed"
        if not row:  # a cancel of a number that nobody has seen yet
            row = a["rows"][c["call"]] = {"step": 0, "input": None, "build": build}
            self.w.journal("accepted", name, life, server, build, wall, call=c["call"], step=0)
        if c["step"] != row["step"] + 1:
            return "fenced"
        row.update(step=c["step"], state={"saved": "open", "waiting": "waiting", "ended": "ended"}[kind])
        row.update(local=c.get("local"), due=c.get("due"))
        if kind == "ended":
            row.update(value=c.get("value"), fault=c.get("fault"))
        if kind == "saved":
            a["data"].append({"call": c["call"], "step": c["step"], "value_hash": c["value"]})
        self.w.journal(kind, name, life, server, build, c.get("now", wall), call=c["call"], step=c["step"],
                       value_hash=c.get("value"), fault=c.get("fault"))
        self.w.work_done(name, c, kind)
        return "committed"


class Placement:
    """Stands in for Rivet: knows which server has which actor, gives up on silent servers, keeps the alarms.
    It never fails here. Its messages do."""

    def __init__(self, world):
        self.w, self.seen, self.leaving, self.at, self.alarms, self.gen = world, {}, set(), {}, {}, 0
        world.at(world.limits["beat"], self.tick)

    def tick(self):
        for name in [n for n, t in self.seen.items() if self.w.now - t > self.w.limits["lost_after"]]:
            del self.seen[name]
            self.w.gave_up_on(name)
            for actor in [a for a, p in self.at.items() if p["server"] == name]:
                del self.at[actor]
        for actor in self.alarms:
            self.ensure(actor)
        for actor, p in self.at.items():
            if not p["started"]:
                self.w.send("placement", p["server"], "start", actor, p["gen"])
        self.w.at(self.w.limits["beat"], self.tick)

    def ensure(self, actor):
        if actor in self.at:
            return
        able = sorted(n for n in self.seen if n not in self.leaving)
        if able:
            self.gen += 1
            self.at[actor] = {"server": self.w.rng.choice(able), "gen": self.gen, "started": False}
            self.w.send("placement", self.at[actor]["server"], "start", actor, self.gen)

    def on_beat(self, server, leaving):
        self.seen[server] = self.w.now
        if leaving:
            self.leaving.add(server)

    def on_started(self, server, actor, gen):
        p = self.at.get(actor)
        if p and p["gen"] == gen:
            p["started"] = True

    def on_released(self, server, actor, gen):
        p = self.at.get(actor)
        if p and p["gen"] == gen:
            del self.at[actor]
            if actor in self.alarms:
                self.ensure(actor)
        self.w.send("placement", server, "released_ok", actor, gen)

    def on_alarm(self, server, actor, token):
        if token > self.alarms.get(actor, (0, 0)):
            self.alarms[actor] = token
        self.w.send("placement", server, "alarm_ok", actor, token)

    def on_drop_alarm(self, server, actor, token):
        if self.alarms.get(actor) == token:
            del self.alarms[actor]

    def on_ask(self, conn, actor, call, input):
        p = self.at.get(actor)
        if p and p["started"]:
            self.w.send("placement", p["server"], "ask", conn, actor, call, input)
        else:
            self.ensure(actor)
            self.w.send("placement", "callers", "unknown", conn, call)

    def on_cancel(self, conn, actor, call):
        p = self.at.get(actor)
        if p:
            self.w.send("placement", p["server"], "cancel", conn, actor, call)


class Server:
    """One process. Holds the actors placed here and carries out their decisions."""

    def __init__(self, world, name, build):
        self.w, self.name, self.build = world, name, build
        self.alive, self.leaving, self.paused_until = True, None, 0
        self.skew = world.rng.randint(-world.limits["skew"], world.limits["skew"])
        self.actors, self.releases, self.serial, self.last_wall = {}, {}, 0, 0
        self.beat()

    def wall(self):
        return WALL + self.w.now + self.skew

    def after(self, delay, fn, *args):
        self.w.at(delay, self.wake, fn, args)

    def wake(self, fn, args):
        if self.alive:
            if self.w.now < self.paused_until:
                self.w.at(self.paused_until - self.w.now, self.wake, fn, args)
            else:
                fn(*args)

    def line(self, event, actor, **f):
        self.w.rec.add("server", event, server=self.name, mono_ns=self.w.now, wall_ns=self.wall(), namespace="n", actor=actor,
                       build=self.build, **f)

    def beat(self):
        self.w.send(self.name, "placement", "beat", self.name, self.leaving is not None)
        self.after(self.w.limits["beat"], self.beat)

    # Starting an actor here: one transaction raises the life and reads the rows.
    def on_start(self, actor, gen):
        have = self.actors.get(actor)
        if have and gen > have["gen"]:
            # Placed here again: somebody else may have had the actor in between, so what this server remembers is worth nothing.
            self.forget(actor)
            have = None
        if have:
            if have["mind"]:
                self.w.send(self.name, "placement", "started", self.name, actor, have["gen"])
        elif self.leaving is not None:
            self.release(actor, gen)
        else:
            self.open(actor, gen, None)

    def open(self, actor, gen, only_if):
        self.serial += 1
        slot = self.actors[actor] = {"gen": gen, "mind": None, "id": self.serial, "life": None, "runs": {}, "token": None, "commits": {}}
        self.w.transaction(self, lambda: self.w.storage.open(actor, gen, only_if, self.name, self.build, self.wall()), self.opened, actor, slot["id"], only_if)
        self.after(self.w.limits["commit"], self.open_again, actor, slot["id"], only_if)

    def slot(self, actor, id):
        slot = self.actors.get(actor)
        return slot if slot and slot["id"] == id else None

    def open_again(self, actor, id, only_if):
        slot = self.slot(actor, id)
        if slot and not slot["mind"]:
            # The transaction may have happened. As the newest life it is ours alone to repeat; otherwise ask the placement.
            if only_if is None:
                self.open(actor, slot["gen"], None)
            else:
                self.drop(actor)

    def opened(self, result, actor, id, only_if):
        slot = self.slot(actor, id)
        if not slot or slot["mind"]:
            return
        if result is None:
            self.drop(actor)
            return
        slot["life"], rows = result
        self.line("woke", actor, life=slot["life"])
        for call, row in rows.items():
            self.line("loaded", actor, life=slot["life"], call=call, step=row["step"], value_hash=row["value"], fault=row["fault"])
        slot["mind"] = self.w.decisions.Actor(slot["life"], rows, self.w.limits)
        self.w.send(self.name, "placement", "started", self.name, actor, slot["gen"])
        self.tell(actor, id, "opened")

    def forget(self, actor):
        self.w.emptied(self.name, actor)
        slot = self.actors.pop(actor)
        for key in list(slot["runs"]):
            self.stop_run(slot, key)
        return slot

    def drop(self, actor):
        self.release(actor, self.forget(actor)["gen"])

    def release(self, actor, gen):
        self.releases[actor, gen] = True
        self.say_released(actor, gen)

    def say_released(self, actor, gen):
        if (actor, gen) in self.releases:
            self.w.send(self.name, "placement", "released", self.name, actor, gen)
            self.after(self.w.limits["beat"], self.say_released, actor, gen)

    def on_released_ok(self, actor, gen):
        self.releases.pop((actor, gen), None)
        self.maybe_leave()

    def tell(self, actor, id, event, **f):
        slot = self.slot(actor, id)
        if slot and slot["mind"]:
            for action in slot["mind"].on(event, **f):
                getattr(self, "do_" + action[0])(actor, slot, *action[1:])

    # What the decisions ask for.
    def do_commit(self, actor, slot, ticket, c):
        c = dict(c)
        if c["kind"] == "waiting":  # the end of a wait is a wall time, computed once and saved
            c["now"] = self.wall()
            c["due"] = c["now"] + c.pop("wait")
        slot["commits"][ticket] = c
        self.line("accepting" if c["kind"] == "accepted" else "saving", actor, life=slot["life"], call=c["call"], step=c["step"])
        self.w.transaction(self, lambda: self.w.storage.commit(actor, slot["life"], c, self.name, self.build, self.wall()),
                           self.committed, actor, slot, ticket)
        self.after(self.w.limits["commit"], self.committed, "unknown", actor, slot, ticket)

    def committed(self, result, actor, slot, ticket):
        c = slot["commits"].pop(ticket, None)
        if not c or self.actors.get(actor) is not slot:
            return
        event = {"committed": c["kind"], "fenced": "fenced", "unknown": "save_unknown"}[result]
        self.line(event, actor, life=slot["life"], call=c["call"], step=c["step"], value_hash=c.get("value"), fault=c.get("fault"))
        self.tell(actor, slot["id"], result, ticket=ticket, **({"due": c.get("due")} if result == "committed" else {}))

    def do_run(self, actor, slot, call, run, row):
        op = self.w.programs[call][row["step"]]
        slot["runs"][call, run] = self.w.now
        self.after(op["compute"], self.computed, actor, slot, call, run, row, op)

    def computed(self, actor, slot, call, run, row, op):
        if self.actors.get(actor) is not slot or (call, run) not in slot["runs"]:
            return
        self.stop_run(slot, (call, run))
        local = digest(row["local"] or digest("start", call), row["step"] + 1)
        out = {"kind": op["kind"], "local": local}
        if op["kind"] == "waiting":
            out["wait"] = op["wait"]
        elif op["kind"] == "saved":
            out["value"] = digest("value", local)
        elif op.get("fault"):
            self.line("trapped", actor, life=slot["life"], call=call, fault=op["fault"])
            out["fault"] = op["fault"]
        else:
            out["value"] = digest("answer", local)
        self.tell(actor, slot["id"], "effect", call=call, run=run, op=out)

    def stop_run(self, slot, key):
        self.w.computed_ns += self.w.now - slot["runs"].pop(key)

    def do_kill(self, actor, slot, call, run):
        if (call, run) in slot["runs"]:
            self.stop_run(slot, (call, run))

    def do_reply(self, actor, slot, conn, call, value, fault):
        self.line("replied", actor, life=slot["life"], call=call, attempt=conn[1], value_hash=value, fault=fault)
        self.w.send(self.name, "callers", "heard", conn, call, value, fault)

    def do_unknown(self, actor, slot, conn, call):
        self.w.send(self.name, "callers", "unknown", conn, call)

    def do_wake_at(self, actor, slot, call, due, step):
        self.after(max(0, due - self.wall()), self.due, actor, slot, call, step)

    def due(self, actor, slot, call, step):
        if self.actors.get(actor) is slot:
            self.line("due", actor, life=slot["life"], call=call, step=step)
            self.tell(actor, slot["id"], "due", call=call)

    def do_set_alarm(self, actor, slot):
        self.serial += 1
        slot["token"] = (slot["life"], self.serial)
        slot["alarm_ok"] = False
        self.say_alarm(actor, slot, slot["token"])

    def say_alarm(self, actor, slot, token):
        if self.actors.get(actor) is slot and slot["token"] == token and not slot["alarm_ok"]:
            self.w.send(self.name, "placement", "alarm", self.name, actor, token)
            self.after(self.w.limits["commit"], self.say_alarm, actor, slot, token)

    def on_alarm_ok(self, actor, token):
        slot = self.actors.get(actor)
        if slot and slot["token"] == token and not slot["alarm_ok"]:
            slot["alarm_ok"] = True
            self.tell(actor, slot["id"], "alarm_set")

    def do_drop_alarm(self, actor, slot):
        self.w.send(self.name, "placement", "drop_alarm", self.name, actor, slot["token"])

    def do_cut_at(self, actor, slot, limit):
        self.after(limit, self.tell, actor, slot["id"], "cut")

    def do_reopen(self, actor, slot):
        for key in list(slot["runs"]):
            self.stop_run(slot, key)
        self.open(actor, slot["gen"], slot["life"])

    def do_gone(self, actor, slot):
        self.drop(actor)

    def do_empty(self, actor, slot):
        self.drop(actor)

    def on_ask(self, conn, actor, call, input):
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            self.tell(actor, slot["id"], "ask", conn=conn, call=call, input=input)
        else:
            self.w.send(self.name, "callers", "unknown", conn, call)

    def on_cancel(self, conn, actor, call):
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            self.tell(actor, slot["id"], "cancel", conn=conn, call=call)

    # Leaving on purpose.
    def on_leave(self, cut=None):
        cut = self.w.limits["cut"] if cut is None else cut
        if self.leaving is None:
            self.leaving = self.w.now
            self.w.send(self.name, "placement", "beat", self.name, True)
            for actor, slot in list(self.actors.items()):
                if slot["mind"]:
                    self.w.told(self.name, actor, cut)
                    self.tell(actor, slot["id"], "drain", limit=cut)
                else:
                    self.drop(actor)
            self.maybe_leave()

    def maybe_leave(self):
        if self.leaving is not None and not self.actors and not self.releases:
            self.w.left(self)

    def die(self):
        self.alive = False
        for slot in self.actors.values():
            for key in list(slot["runs"]):
                self.stop_run(slot, key)


class World:
    def __init__(self, seed, decisions, servers=3, limits=None, lost_reply=0.0, lost_message=0.0):
        self.rng, self.seed, self.decisions = random.Random(seed), seed, decisions
        self.limits = dict(LIMITS, **(limits or {}))
        self.lost_reply, self.lost_message = lost_reply, lost_message
        self.now, self.heap, self.order = 0, [], 0
        self.rec = H.Recorder("sim", seed)
        self.programs, self.inputs, self.asks, self.attempts = {}, {}, {}, {}
        self.splits, self.slow = set(), {}
        self.servers, self.names = {}, 0
        self.computed_ns = self.useful_ns = 0
        self.moves, self.drain_times, self.ended_at, self.sent_at = [], {}, {}, {}
        self.build, self.builds = "b1", ["b1"]
        self.storage, self.placement = Storage(self), Placement(self)
        for _ in range(servers):
            self.add_server()

    # Time and messages.
    def at(self, delay, fn, *args):
        self.order += 1
        heapq.heappush(self.heap, (self.now + int(delay), self.order, fn, args))

    def run(self, until):
        while self.heap and self.heap[0][0] <= until:
            self.now, _, fn, args = heapq.heappop(self.heap)
            fn(*args)
        self.now = until

    def travel(self, a, b):
        low, high = self.limits["latency"]
        return self.rng.randint(low, high) + self.slow.get(a, 0) + self.slow.get(b, 0)

    def cut(self, a, b):
        return (a, b) in self.splits or (b, a) in self.splits

    def send(self, a, b, what, *args):
        if self.rng.random() >= self.lost_message:
            self.at(self.travel(a, b), self.deliver, a, b, what, args)

    def deliver(self, a, b, what, args):
        if self.cut(a, b):
            return
        if b == "placement":
            getattr(self.placement, "on_" + what)(*args)
        elif b == "callers":
            getattr(self, "on_" + what)(*args)
        elif b in self.servers:
            self.servers[b].wake(getattr(self.servers[b], "on_" + what), args)

    def transaction(self, server, act, then, *args):
        """To the storage and back. The act happens when the message arrives, also if its sender is gone by then."""
        def arrive():
            if self.cut(server.name, "storage"):
                return
            result = act()
            if self.rng.random() >= self.lost_reply:
                self.at(self.travel(server.name, "storage"), back, result)

        def back(result):
            if not self.cut(server.name, "storage"):
                server.wake(then, (result,) + args)
        self.at(self.travel(server.name, "storage"), arrive)

    # What happened.
    def journal(self, event, actor, life, server, build, wall, **f):
        self.rec.add("journal", event, namespace="n", actor=actor, life=life, server=server, build=build, wall_ns=wall, **f)

    def driver(self, event, **f):
        self.rec.add("driver", event, mono_ns=self.now, **f)

    def work_done(self, actor, c, kind):
        if c.get("fault") != "cancelled":
            self.useful_ns += self.programs[c["call"]][c["step"] - 1]["compute"]
        if kind == "ended":
            self.ended_at.setdefault(c["call"], self.now)

    # Moves on purpose, for A15 to A17.
    def told(self, server, actor, cut):
        self.moves.append({"server": server, "actor": actor, "namespace": "n", "told_ns": self.now,
                           "limit_ns": cut + self.limits["commit"] * 2 + 50 * MS})
        if server not in self.placement.seen:
            self.moves[-1]["lost_ns"] = self.now

    def move(self, server, actor):
        return next((m for m in reversed(self.moves) if m["server"] == server and m["actor"] == actor and "empty_ns" not in m), None)

    def emptied(self, server, actor):
        m = self.move(server, actor)
        if m:
            m["empty_ns"], m["empty_seq"] = self.now, self.rec.last.get("server/" + server, 0)

    def moved(self, actor, life, server):
        for m in self.moves:
            if m["actor"] == actor and m["server"] != server:
                m.setdefault("next_ns", self.now)

    def gave_up_on(self, server):
        for m in self.moves:
            if m["server"] == server:
                m.setdefault("lost_ns", self.now)

    def left(self, server):
        self.drain_times.setdefault(server.name, self.now - server.leaving)

    # Callers.
    def add_call(self, call, actor, program):
        self.programs[call], self.inputs[call] = program, digest("input", call)
        self.attempts[call] = 0

    def ask(self, call, actor, tries=1, input=None, patience=None):
        self.attempts[call] += 1
        conn = (call, self.attempts[call])
        input = input or self.inputs[call]
        self.sent_at.setdefault(call, self.now)
        self.driver("sent", namespace="n", actor=actor, call=call, attempt=conn[1], input_hash=input)
        self.asks[conn] = (actor, input, tries)
        self.send("callers", "placement", "ask", conn, actor, call, input)
        self.at(patience or self.limits["patience"], self.on_unknown, conn, call)

    def cancel(self, call, actor):
        self.attempts[call] += 1
        conn = (call, self.attempts[call])
        self.driver("sent", namespace="n", actor=actor, call=call, attempt=conn[1])
        self.asks[conn] = (actor, None, 1)
        self.send("callers", "placement", "cancel", conn, actor, call)
        self.at(self.limits["patience"], self.on_unknown, conn, call)

    def on_heard(self, conn, call, value, fault):
        ask = self.asks.pop(conn, None)
        if ask:
            self.driver("heard", namespace="n", actor=ask[0], call=call, attempt=conn[1], value_hash=value, fault=fault)

    def on_unknown(self, conn, call):
        ask = self.asks.pop(conn, None)
        if ask:
            actor, input, tries = ask
            self.driver("gave_up", namespace="n", actor=actor, call=call, attempt=conn[1])
            if tries > 1:
                self.at(self.rng.randint(100 * MS, 1500 * MS), self.ask_again, call, actor, tries - 1, input)

    def ask_again(self, call, actor, tries, input):
        if not getattr(self, "quiet", False):
            self.ask(call, actor, tries, input)

    # Faults.
    def add_server(self):
        self.names += 1
        name = "s%d" % self.names
        self.servers[name] = Server(self, name, self.build)
        return name

    def stop(self, name):
        server = self.servers.pop(name, None)
        if server:
            self.driver("stop", server=name)
            server.die()
            for m in self.moves:
                if m["server"] == name:
                    m.setdefault("stopped_ns", self.now)

    def pause(self, name, length):
        if name in self.servers:
            self.driver("pause", server=name)
            self.servers[name].paused_until = self.now + length

    def split(self, name, others, length):
        if name in self.servers:
            self.driver("split", server=name)
            pairs = {(name, o) for o in others}
            self.splits |= pairs
            self.at(length, self.splits.difference_update, pairs)

    def slow_link(self, name, extra, length):
        self.slow[name] = extra
        self.at(length, self.slow.pop, name, None)

    def leave(self, name, notice=None, cut=None):
        """Told to leave. With `notice`, the machine is gone after that time, ready or not."""
        if name in self.servers:
            server = self.servers[name]
            server.wake(server.on_leave, (cut,))
            if notice is not None:
                self.at(notice, self.stop, name)

    def heal(self):
        self.splits.clear()
        self.slow.clear()
        self.lost_reply = self.lost_message = 0.0
        for s in self.servers.values():
            s.paused_until = min(s.paused_until, self.now)
        self.quiet = True
        self.driver("heal")

    # The run as files for the checker.
    def result(self, versions, expect=(), end_ns=0):
        for conn in list(self.asks):
            self.asks[conn] = self.asks[conn][:2] + (1,)
            self.on_unknown(conn, conn[0])
        final = {"builds": self.builds, "actors": [
            {"namespace": "n", "actor": name, "data": a["data"], "calls": [
                {"call": c, "build": r["build"], "ended": r["state"] == "ended", "value_hash": r["value"], "fault": r["fault"]}
                for c, r in a["rows"].items()]} for name, a in self.storage.actors.items()]}
        known = {"calls": {c: undisturbed(c, p) for c, p in self.programs.items()}, "damaged": [], "moves": self.moves}
        head = H.header(self.rec.lines, "sim", self.seed, versions, expect, end_ns)
        head["ended_ns"] = self.now
        return head, self.rec.lines, final, known
