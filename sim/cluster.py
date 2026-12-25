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
from decisions import apply  # noqa: E402

MS = 1_000_000
S = 1000 * MS
MINUTE = 60 * S
WALL = 1_800_000_000 * S

LIMITS = {
    "latency": (200_000, 3 * MS),  # one way, for every message
    "commit": 400 * MS,            # wait this long for the reply to a commit, then it is unknown
    "open_again": None,             # (None: as `commit`) a start without a reply is repeated after this time
    "beat": 500 * MS,              # servers report to the placement service
    "lost_after": 3 * S,           # silent for this long: the placement service gives up on a server
    "cut": 1 * S,                  # a drain lets a call compute for this long
    "patience": 4 * S,             # a caller waits this long
    "repeat": 700 * MS,            # a request to another actor is sent again after this time
    "keep": 40 * S,                # an outcome is kept this long
    "watchdog": 3 * S,             # a server whose working thread hangs this long ends itself
    "rest_after": 2 * S,           # an actor that heard nothing for this long may sleep until its first call is due
    "fetch": None,                 # (None: every image is at hand) a server fetches an image that it does not have, and tries again after this time
    "alarm_in": True,              # an alarm is given as "in 60 s", not as "at 14:00"
    "one_clock": False,            # servers use the placement service's time instead of their own wall clock
    "skew": 200 * MS,              # wall clocks of servers differ by up to this much, both ways
}


def digest(*parts):
    return hashlib.blake2b(repr(parts).encode(), digest_size=6).hexdigest()


def undisturbed(call, program):
    """What the call computes when nothing goes wrong. Every value depends on all local values before it."""
    local, out, reply = digest("start", call), {"steps": {}}, None
    effects = {str(i): [op["later"]["call"] if op.get("later") else "%s#%d" % (call, i)] for i, op in enumerate(program, 1) if op["kind"] == "effect" or op.get("later") or op.get("sends")}
    if effects:
        out["effects"] = effects
    for i, op in enumerate(program, 1):
        if op["kind"] in ("incoming", "effect_done"):  # the reply or the confirmation arrives; the call computes nothing in this step
            continue
        local, reply = digest(local, i, reply), None
        if op["kind"] == "saved":
            out["steps"][str(i)] = digest("value", local)
        elif op["kind"] == "outgoing":
            reply = undisturbed(op["child"], op["program"])["outcome"]
        elif op["kind"] == "ended":
            out["outcome"] = [None, op["fault"]] if op.get("fault") else [digest("answer", local), None]
    return out


def from_rows(program):
    """The same program for a server that works from the rows: a request to somebody outside is part of a save, and the next save says that it was sent."""
    return [{"kind": "saved", "compute": op["compute"], "sends": {"how": op["how"], "to": op["to"]}} if op["kind"] == "effect" else op
            for op in program if op["kind"] != "effect_done"]


def where(key):
    """An actor's namespace and ID. `a1` lives in namespace `n`; `n2/a1` is the same ID in a forked namespace."""
    return tuple(key.split("/")) if "/" in key else ("n", key)


def pack(local, kind, image):
    """The saved computation, as the program sees it: a memory image of some KB, or a small frame made by the compiler. Nobody
    else may look inside. It means something only to the image that made it."""
    return "frame:" + local + ":" + image if kind == "frame" else "memory:" + local + ":" + image + ":" + "0" * 4000


def unpack(payload, image):
    _, local, made_by = payload.split(":")[:3]
    return local if made_by == image else digest("misread", local)


def on_record(c):
    """The fields that a commit has in the history."""
    asks = c["kind"] in ("outgoing", "incoming")
    return {"call": c["child"] if asks else c["call"], "parent_call": c["call"] if asks else c.get("parent"), "step": c["step"],
            "value_hash": c.get("value"), "fault": c.get("fault"), "input_hash": c.get("input"), "due_ns": c.get("due"),
            "elapsed_ns": c.get("elapsed"), "successor": c.get("successor"), "effect": c.get("effect"), "kind": c.get("how"),
            "to": c["to"] if c["kind"] == "effect" else None}


def saved_request(s):
    return {"effect": s["effect"], "kind": s["how"], "to": s["to"], "input_hash": s["input"]}


class Storage:
    """One database per actor. A transaction is applied whole, when its message arrives, and checks who sent it."""

    def __init__(self, world):
        self.w, self.actors, self.down = world, {}, False

    def actor(self, name):
        return self.actors.setdefault(name, {"life": 0, "gen": 0, "rows": {}, "data": [], "closed": [], "tables": 1, "made_by": None})

    # Tables of the actor that a new image wants to change. `made_by` is the newest image that was written for the present tables: new
    # calls get it when the default cannot live with them, so it must not be an image that is on its way out.
    def change_tables(self, name, want):
        """The guard and the change, in one transaction. A refusal is no trouble: the actor goes on with the tables it has."""
        a, need = self.actor(name), self.w.needs[want]
        if need == a["tables"] and want not in a["closed"]:
            a["made_by"] = want
        if need > a["tables"] and all(need in self.w.lives[r["build"]] for r in a["rows"].values()
                                      if r["state"] not in ("ended", "forgotten") and r["of"] == where(name)):
            a["tables"], a["made_by"] = need, want

    def choose(self, name, want):
        """The image of a new call: the default if it can live with the tables of this actor, otherwise the one that made them."""
        a = self.actor(name)
        self.change_tables(name, want)
        return want if a["tables"] in self.w.lives[want] else a["made_by"]

    def open(self, name, gen, only_if, server, build, wall, keys=None):
        a = self.actor(name)
        if (only_if is not None and a["life"] != only_if) or gen < a["gen"]:
            return None  # a start that was ordered before a newer one must not take the actor back
        a["gen"] = gen
        a["life"] += 1
        for r in a["rows"].values():  # every start seals the rows anew with the first key. A row with another key is left alone
            if keys and r["key"] in keys:
                r["key"] = keys[0]
        if self.w.releases:
            self.change_tables(name, build)
        self.w.journal("woke", name, a["life"], server, build, wall)
        self.w.moved(name, a["life"], server)
        return a["life"], copy.deepcopy(a["rows"])

    def commit(self, name, life, c, server, wall):
        a = self.actor(name)
        if life != a["life"]:
            return "fenced"
        row, kind = a["rows"].get(c["call"]), c["kind"]
        if kind == "accepted" or not row:  # without a row: a cancel of a number that nobody has seen yet
            if kind == "accepted" and row:
                return "fenced"
            if self.w.releases:
                c["build"] = self.choose(name, c["build"])
            if c["build"] in a["closed"]:
                return "fenced"
            row = self.insert(name, life, c["call"], c.get("input"), c.get("parent"), c["build"], server, wall)
            row["key"] = c["key"]
            if kind == "accepted":
                return "committed"
        if kind == "begun":  # a scheduled call is due: from now on it counts as accepted
            if row["state"] != "later":
                return "fenced"
            row["began"], row["key"] = wall, c["key"]
            apply(row, c)
            self.w.journal("accepted", name, life, server, row["build"], wall, call=c["call"], step=0, input_hash=row["input"], elapsed_ns=0)
            self.w.risky(server)
            return "committed"
        if c["step"] != row["step"] + 1 or (row["state"] == "damaged" and c.get("fault") != "damaged"):
            return "fenced"
        if kind == "taken_over" and not self.take_over(name, row, c):
            return "kept"
        if row["state"] == "later":  # cancelled before it is due, or the first save of a call that a server took from its row
            row["began"] = wall - c.get("elapsed", 0)
            self.w.journal("accepted", name, life, server, row["build"], wall, call=c["call"], step=0, input_hash=row["input"], elapsed_ns=0)
        sent = row["sends"] if self.w.by_rows and kind != "taken_over" else None
        if sent and c.get("fault") not in ("cancelled", "damaged"):  # the call went on, so its request was sent
            self.w.journal("effect_done", name, life, server, c["build"], wall, call=c["call"], step=c["step"], effect=sent["effect"])
        apply(row, c, c.get("due"))
        if c.get("sends"):
            row["sends"] = c["sends"]
            self.w.journal("effect", name, life, server, c["build"], wall, call=c["call"], step=c["step"], **saved_request(c["sends"]))
        row["elapsed"], row["key"] = c.get("elapsed", row["elapsed"]), c["key"]
        if kind == "saved":
            a["data"].append({"call": c["call"], "step": c["step"], "value_hash": c["value"]})
        if c.get("later"):
            self.schedule(name, life, c, server, wall)
        self.w.journal(kind, name, life, server, c["build"], wall, **on_record(c))
        if c.get("later") or c.get("sends"):
            self.w.risky(server)
        self.w.work_done(name, c, kind)
        if c.get("successor"):  # started again on new code: the old call's outcome and the new call's row are one commit
            row["successor"] = c["successor"]
            if self.w.releases:
                c["wants"] = self.choose(name, c["wants"])
            self.insert(name, life, c["successor"], row["input"], None, c["wants"], server, wall, restart_of=c["call"])["key"] = c["key"]
        return "committed"

    def ripe(self, name, life, wall):
        """The rows of scheduled calls whose time has come, for the newest life only. Reading changes nothing."""
        a = self.actor(name)
        if life != a["life"]:
            return None
        return {c: copy.deepcopy(r) for c, r in a["rows"].items() if r["state"] == "later" and r["of"] == where(name) and r["due"] <= wall}

    def cancel_later(self, name, life, call, server, wall):
        """One statement: it ends a call that still waits for its time. Or it finds what became of it."""
        a = self.actor(name)
        if life != a["life"]:
            return None
        row = a["rows"][call]
        if row["state"] == "later":
            self.w.journal("accepted", name, life, server, row["build"], wall, call=call, step=0, input_hash=row["input"], elapsed_ns=0)
            c = {"kind": "ended", "call": call, "step": 1, "value": None, "fault": "cancelled", "elapsed": 0}
            apply(row, c)
            self.w.journal("ended", name, life, server, row["build"], wall, **on_record(c))
            self.w.work_done(name, c, "ended")
        return dict(row)

    def take_over(self, name, row, c):
        """The guards of a takeover, in its transaction: the new image is not on its way out, and it can live with the actor's tables,
        or this call was the last one that held their change back."""
        a, old = self.actor(name), row["build"]
        if c["wants"] in a["closed"]:
            return False
        row["build"] = c["wants"]
        self.change_tables(name, c["wants"])
        if a["tables"] not in self.w.lives[c["wants"]]:
            row["build"] = old
            return False
        c["build"], row["taken"] = c["wants"], row["taken"] + 1
        return True

    def schedule(self, name, life, c, server, wall):
        """A call for later is a row, made by the commit of the call that schedules it."""
        new = c["later"]
        self.actor(name)["rows"][new["call"]] = dict(self.row(name, new["input"], None, c["build"], wall), state="later", due=new["due"], key=c["key"])
        self.w.journal("effect", name, life, server, c["build"], wall, call=c["call"], step=c["step"], effect=new["call"], kind="schedule",
                       to=where(name)[1], input_hash=new["input"], due_ns=new["due"])

    def row(self, name, input, parent, build, wall):
        return {"step": 0, "input": input, "parent": parent, "state": "open", "due": None, "value": None, "fault": None, "payload": None,
               "reply": None, "child": None, "sends": None, "of": where(name), "build": build, "began": wall, "elapsed": 0, "successor": None, "taken": 0, "key": None}

    def insert(self, name, life, call, input, parent, build, server, wall, **f):
        row = self.row(name, input, parent, build, wall)
        self.actor(name)["rows"][call] = row
        self.w.journal("accepted", name, life, server, build, wall, call=call, step=0, input_hash=input, parent_call=parent, elapsed_ns=0, **f)
        return row

    def close_build(self, name, build):
        """One transaction: no open call needs this build, and none can be accepted for it any more."""
        a = self.actor(name)
        if any(r["build"] == build and r["state"] not in ("ended", "forgotten") and r["of"] == where(name) for r in a["rows"].values()):
            return False
        if self.w.releases:
            self.change_tables(name, self.w.build)
            if a["made_by"] == build:
                return False  # new calls still need it: no later image can live with these tables, or change them yet
        if build not in a["closed"]:
            a["closed"].append(build)
            self.w.journal("closed", name, a["life"], None, build, None)
        return True

    def fork(self, name, copy_name):
        """The whole database, at one moment. The rows keep the name of the actor that made them."""
        self.actors[copy_name] = copy.deepcopy(self.actor(name))


class Placement:
    """Stands in for Rivet: knows which server has which actor, gives up on silent servers, keeps the alarms.
    When it restarts it knows the alarms and its last number, and nothing about servers."""

    def __init__(self, world):
        self.w, self.seen, self.leaving, self.at, self.alarms, self.gen = world, {}, set(), {}, {}, 0
        # Alarms by time, and the actors that must be started now. No tick looks at an actor whose time has not come.
        self.later, self.wanted, self.looked, self.starts = [], {}, 0, 0
        self.schedules, self.down, self.wait_until, self.knows = {}, False, 0, {}
        self.needs_start = False
        self.full = {}  # actor -> (token, does it have calls that only a machine with a hypervisor can continue). Kept like the alarms
        world.at(world.limits["beat"], self.tick)

    def crash(self, length):
        self.down = True
        self.w.at(length, self.restart)

    def restart(self):
        for name in list(self.seen):
            self.w.gave_up_on(name)
        self.seen, self.leaving, self.at, self.down = {}, set(), {}, False
        self.wanted = {a: True for a in self.alarms if self.ripe(a)}
        self.wait_until = self.w.now + 2 * self.w.limits["beat"]  # let the servers report first

    def closed(self, name):
        """The connection of a server broke because its process ended. This stand-in waits for the silence instead."""

    def on_schedule(self, actor, when):
        """The actor's own one-time schedule. It has a place of its own beside the alarm."""
        self.schedules[actor] = when

    def tick(self):
        self.w.at(self.w.limits["beat"], self.tick)
        if self.down or self.w.now < self.wait_until:
            return
        for actor in [a for a, t in self.schedules.items() if t <= self.w.now]:
            del self.schedules[actor]
            self.ensure(actor)
        for name in [n for n, t in self.seen.items() if self.w.now - t > self.w.limits["lost_after"]]:
            del self.seen[name]
            self.w.gave_up_on(name)
            for actor in [a for a, p in self.at.items() if p["server"] == name]:
                del self.at[actor]
                self.want(actor)
        while self.later and self.later[0][0] <= self.w.now + WALL:
            self.looked += 1
            _, actor, token = heapq.heappop(self.later)
            if self.alarms.get(actor, (None,))[0] == token:
                self.want(actor)
        for actor in list(self.wanted):
            self.looked += 1
            self.ensure(actor)
        for actor, p in self.at.items():
            if not p["started"]:
                self.w.send("placement", p["server"], "start", actor, p["gen"], self.default())

    def ripe(self, actor):
        """Is it time for this actor's alarm? By the clock of the placement service."""
        return actor in self.alarms and (self.alarms[actor][1] is None or self.alarms[actor][1] <= self.w.now + WALL)

    def want(self, actor):
        if self.ripe(actor) and actor not in self.at:
            self.wanted[actor] = True

    def ensure(self, actor):
        if actor in self.at:
            self.wanted.pop(actor, None)
        if actor in self.at or actor in self.w.nowhere or self.w.now < self.wait_until:
            return
        able = sorted(n for n in self.seen if n not in self.leaving)
        if self.w.releases:  # like Rivet: only the newest version of the server program that is there
            newest = max((self.w.program_of[n] for n in able), default=0)
            able = [n for n in able if self.w.program_of[n] == newest]
        if self.full.get(actor, (None, False))[1]:
            able = [n for n in able if n not in self.w.only_frames]
        if able:
            self.gen += 1
            self.starts += 1
            self.wanted.pop(actor, None)
            self.at[actor] = {"server": self.w.rng.choice(able), "gen": self.gen, "started": False}
            self.w.send("placement", self.at[actor]["server"], "start", actor, self.gen, self.default())

    def default(self):
        """Every order to start an actor carries the default image, so that a server that was away cannot use an old one."""
        return (self.w.build, self.w.release_nr) if self.w.releases else None

    def on_beat(self, server, leaving, asked=None, knows=0):
        self.seen[server], self.knows[server] = self.w.now, knows
        if self.w.releases:
            self.w.send("placement", server, "default", *self.default())
        if self.w.limits["one_clock"] and asked is not None:
            self.w.send("placement", server, "time", self.w.now, asked)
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
            if self.ripe(actor):
                self.ensure(actor)
            self.want(actor)
        self.w.send("placement", server, "released_ok", actor, gen)

    def on_alarm(self, server, actor, token, due=None):
        if token > self.alarms.get(actor, ((0, 0),))[0]:
            due = None if due is None else self.w.now + WALL + due
            self.alarms[actor] = (token, due)
            self.want(actor)
            if due is not None:
                heapq.heappush(self.later, (due, actor, token))
        self.w.send("placement", server, "alarm_ok", actor, token)

    def on_full(self, server, actor, token, full):
        if token > self.full.get(actor, ((0, 0),))[0]:
            self.full[actor] = token, full
        self.w.send("placement", server, "full_ok", actor, token)

    def on_drop_alarm(self, server, actor, token):
        if self.alarms.get(actor, (None,))[0] == token:
            del self.alarms[actor]
            self.wanted.pop(actor, None)

    def on_ask(self, conn, actor, call, input, parent=None, *seal):
        p = self.at.get(actor)
        if p and p["started"]:
            self.w.send("placement", p["server"], "ask", conn, actor, call, input, parent, *seal)
        else:
            self.ensure(actor)
            self.w.answer("placement", "unknown", conn, call)

    def on_thanks(self, actor, call, *seal):
        p = self.at.get(actor)
        if p and p["started"]:
            self.w.send("placement", p["server"], "thanks", actor, call, *seal)

    def on_needed(self, actor, call, child, to, *seal):
        p = self.at.get(actor)
        if p and p["started"]:
            self.w.send("placement", p["server"], "needed", actor, call, child, to, *seal)
        else:
            self.ensure(actor)  # the question comes again

    def on_cancel(self, conn, actor, call):
        p = self.at.get(actor)
        if p:
            self.w.send("placement", p["server"], "cancel", conn, actor, call)

    def on_again(self, conn, actor, call, successor):
        p = self.at.get(actor)
        if p:
            self.w.send("placement", p["server"], "again", conn, actor, call, successor)
        else:
            self.ensure(actor)


class Slot(dict):
    """What a server knows of one actor that it has. The tables are made when they are first asked for: most actors never use most of them."""
    tables = dict.fromkeys(("runs", "commits", "parked", "needs", "calls", "places", "wants", "requests", "sends", "later", "events", "unsent", "sending", "asked"), dict)
    tables.update(locked=set, ending=set)

    def __missing__(self, name):
        table = self[name] = self.tables[name]()
        return table


class Server:
    """One process. Holds the actors placed here and carries out their decisions."""

    def __init__(self, world, name, build):
        self.w, self.name, self.build, self.knows, self.program = world, name, build, world.release_nr, world.program
        world.program_of[name] = world.program
        self.alive, self.leaving, self.paused_until, self.hung_at = True, None, 0, None
        self.skew = world.rng.randint(-world.limits["skew"], world.limits["skew"])
        self.actors, self.releases, self.serial, self.offset = {}, {}, 0, None
        self.keys = world.keys  # the first one seals, all of them are accepted. For new ones a new process is started
        self.held, self.fetching = {world.build}, {}  # images on this machine; images that are being fetched, and how often that was tried
        self.beat()

    def wall(self):
        return WALL + self.w.now + (self.skew if self.offset is None else self.offset)

    def on_time(self, theirs, asked):
        """The placement service's time, in the middle between asking and hearing. A slow answer says little: keep the old one."""
        took = self.w.now - asked
        if self.offset is None or took < 20 * MS:
            self.offset = theirs + took // 2 - self.w.now

    def after(self, delay, fn, *args):
        self.w.at(delay, self.wake, fn, args)

    def while_there(self, delay, fn, actor, slot, *args):
        """A timer that means nothing once this actor has left the server. It holds the number of the actor's record, not the record:
        some of these timers are long, and with many actors the records of those that left would fill the memory."""
        self.after(delay, self.if_there, fn, actor, slot["id"], args)

    def if_there(self, fn, actor, id, args):
        slot = self.slot(actor, id)
        if slot:
            fn(actor, slot, *args)

    def hang(self):
        """The working thread stops for good. The thread that reports to the placement service goes on."""
        self.hung_at = self.w.now

    def wake(self, fn, args):
        if self.alive and (self.hung_at is None or fn == self.beat):
            if self.w.now < self.paused_until:
                self.w.at(self.paused_until - self.w.now, self.wake, fn, args)
            else:
                fn(*args)

    def line(self, event, actor, **f):
        ns, name = where(actor)
        self.w.rec.add("server", event, server=self.name, mono_ns=self.w.now, wall_ns=self.wall(), namespace=ns, actor=name,
                       **dict({"build": self.build}, **f))

    def beat(self):
        self.w.send(self.name, "placement", "beat", self.name, self.leaving is not None, self.w.now, self.knows)
        if self.hung_at is not None and self.w.now - self.hung_at > self.w.limits["watchdog"]:
            self.w.stop(self.name)
            self.w.add_server()
            return
        if self.hung_at is None:
            for actor, slot in list(self.actors.items()):
                if self.w.sleeps and slot["mind"] and self.w.now - slot["heard"] > self.w.limits["rest_after"]:
                    self.tell(actor, slot["id"], "rest", now=self.wall())
                    if self.actors.get(actor) is not slot:
                        continue
                self.unpark(actor, slot)
        self.after(self.w.limits["beat"], self.beat)

    def image(self, build):
        """The image a call of this build runs in, if this server can get it. Its own it has in memory."""
        if self.w.limits["fetch"]:
            if build not in self.held:
                self.fetch(build)
            return build if build in self.held else None
        if self.w.releases:  # the server program is one thing, the image another: it runs whatever is kept
            return build if build in self.w.images else None
        return build if build == self.build or build in self.w.images else None

    def fetch(self, build):
        if build not in self.fetching:
            self.fetching[build] = 0
            self.try_fetch(build)

    def try_fetch(self, build):
        """From the store beside the actors. It can be cut off from this machine, or have a bad moment."""
        self.fetching[build] += 1
        if build in self.w.images and not self.w.cut(self.name, "images") and self.w.rng.random() > 0.1:
            self.w.fetched += 1
            self.after(self.w.rng.randint(20, 500) * MS, self.fetched, build)
        else:
            self.after(self.w.limits["fetch"] * min(60, 2 ** self.fetching[build] // 2), self.try_fetch, build)
            if self.fetching[build] % 5 == 0:  # it does not come: whoever needs it may start somewhere else. The calls stay as they are
                for actor, slot in list(self.actors.items()):
                    if slot["mind"] and (build in slot["parked"].values() or any(build == b for b, _ in slot["needs"].values())):
                        self.w.given_back += 1
                        self.drop(actor)

    def fetched(self, build):
        self.held.add(build)
        self.fetching.pop(build, None)
        for actor, slot in list(self.actors.items()):
            for (call, run), (b, row) in list(slot["needs"].items()):
                if b == build:
                    slot["needs"].pop((call, run))
                    self.start_run(actor, slot, call, run, row)
            self.unpark(actor, slot)

    def unpark(self, actor, slot):
        for call, build in list(slot["parked"].items()):
            if self.actors.get(actor) is slot and slot["mind"] and self.image(build):
                slot["parked"].pop(call)
                self.tell(actor, slot["id"], "image_back", call=call)

    # Starting an actor here: one transaction raises the life and reads the rows.
    def on_default(self, build, nr):
        if nr > self.knows:
            self.build, self.knows = build, nr
            for actor, slot in list(self.actors.items()):
                for call in list(slot["places"]):
                    self.convert(actor, slot, call)

    def on_start(self, actor, gen, default=None):
        if default:
            self.on_default(*default)
        have = self.actors.get(actor)
        if have and gen > have["gen"]:
            # Placed here again: somebody else may have had the actor in between, so what this server remembers is worth nothing.
            self.forget(actor)
            have = None
        if self.w.limits["one_clock"] and self.offset is None:
            return  # without the time nothing is started; the order comes again
        if have:
            if have["mind"]:
                self.w.send(self.name, "placement", "started", self.name, actor, have["gen"])
        elif self.leaving is not None:
            self.release(actor, gen)
        else:
            self.open(actor, gen, None)

    def open(self, actor, gen, only_if):
        self.serial += 1
        slot = self.actors[actor] = Slot(gen=gen, mind=None, id=self.serial, life=None, token=None, heard=0, full=False, read=0, since=self.w.now)
        self.w.transaction(self, lambda: self.w.storage.open(actor, gen, only_if, self.name, self.build, self.wall(), self.keys), self.opened, actor, slot["id"], only_if)
        self.after(self.w.limits["open_again"] or self.w.limits["commit"], self.open_again, actor, slot["id"], only_if)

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
            if self.keys and row["key"] not in self.keys:  # this server cannot judge the row: not damaged, not over, not known. It stays
                self.w.locked += 1
                slot["locked"].add(call)
                row.update(state="waiting", due=None, child=None, sends=None)
            elif row["state"] != "damaged":
                self.line("loaded", actor, life=slot["life"], call=call, step=row["step"], value_hash=row["value"], fault=row["fault"], build=row["build"])
            image = self.image(row["build"])
            slot["calls"][call] = {"build": image or row["build"], "began": row["began"], "elapsed": row["elapsed"], "taken": row["taken"]}
            if row["payload"] and row["of"] == where(actor):
                slot["places"][call] = row["step"], row["payload"]
            row["runnable"] = image is not None and call not in slot["locked"]
            if not image and call not in slot["locked"] and row["state"] not in ("ended", "forgotten", "damaged"):
                slot["parked"][call] = row["build"]
            for key in ("build", "began", "elapsed", "successor", "taken", "key"):  # not the decisions' business
                del row[key]
        if self.w.by_rows:
            self.keep_rows(actor, slot, rows)
        slot["full"] = any(self.w.is_memory(c) and r["state"] not in ("ended", "forgotten") for c, r in rows.items())
        if slot["full"] and self.name in self.w.only_frames:  # must not happen: the placement was told before the row was made
            return self.drop(actor)
        slot["mind"] = self.w.decisions.Actor(slot["life"], where(actor), rows)
        self.w.send(self.name, "placement", "started", self.name, actor, slot["gen"])
        self.tell(actor, id, "opened")
        self.next_later(actor, slot)
        if slot["locked"]:  # perhaps another server has the key
            self.after(2 * self.w.limits["beat"], self.give_back, actor, slot)
        for call in list(slot["places"]):
            self.convert(actor, slot, call)

    # A server that works from the rows (`by_rows`), as calls/ does. Its decisions hear of a scheduled call only when it is due, and never of
    # a request to somebody outside: the server sends it from the saved row, before the call computes on.
    def keep_rows(self, actor, slot, rows):
        for call, row in list(rows.items()):
            if row["state"] == "later" and row["of"] == where(actor):
                slot["later"][call] = rows.pop(call)["due"]
            elif row["sends"]:
                slot["unsent"][call], row["sends"] = row["sends"], None

    def next_later(self, actor, slot):
        """One timer for the scheduled call that is due first."""
        if slot["later"]:
            slot["timer"] = nr = slot.get("timer", 0) + 1
            self.while_there(max(0, min(slot["later"].values()) - self.wall()), self.read_ripe, actor, slot, nr)

    def read_ripe(self, actor, slot, nr):
        if self.actors.get(actor) is slot and slot["timer"] == nr:
            if slot["ending"]:  # a cancel is on its way. Reading waits for its answer, so that no call is ended after it was read to start it
                return self.after(MS, self.read_ripe, actor, slot, nr)
            wall = slot["read"] = self.wall()
            self.w.transaction(self, lambda: self.w.storage.ripe(actor, slot["life"], wall), self.ripe, actor, slot)
            self.after(self.w.limits["commit"], self.read_ripe, actor, slot, nr)  # if no answer comes

    def ripe(self, rows, actor, slot):
        if self.actors.get(actor) is not slot or rows is None:
            return
        for call, row in rows.items():
            if call in slot["later"] and self.actors.get(actor) is slot:
                del slot["later"][call]
                image = self.image(row["build"])
                slot["calls"][call] = {"build": image or row["build"], "began": self.wall(), "elapsed": 0, "taken": row["taken"]}
                if not image:
                    slot["parked"][call] = row["build"]
                row.update(state="open", due=None, runnable=image is not None)
                self.line("due", actor, life=slot["life"], call=call, step=0)
                self.tell(actor, slot["id"], "planned", call=call, row={k: v for k, v in row.items() if k not in ("build", "began", "elapsed", "successor", "taken", "key")})
        if self.actors.get(actor) is slot:
            for call in [c for c, due in slot["later"].items() if due <= slot["read"]]:
                del slot["later"][call]  # it was cancelled, and the answer to that was lost
            slot["timer"] += 1
            self.next_later(actor, slot)

    def cancel_later(self, conn, actor, slot, call):
        if call in slot["ending"] or slot["later"][call] <= slot["read"]:  # it is being read to start it: then the decisions are to end it
            return self.do_unknown(actor, slot, conn, call)
        slot["ending"].add(call)
        wall = self.wall()
        self.w.transaction(self, lambda: self.w.storage.cancel_later(actor, slot["life"], call, self.name, wall), self.cancelled_later, actor, slot, conn, call)
        self.after(self.w.limits["commit"], self.cancelled_later, None, actor, slot, conn, call)

    def cancelled_later(self, row, actor, slot, conn, call):
        """It ended while it waited for its time. Or nobody knows: then the caller asks again."""
        if self.actors.get(actor) is not slot or call not in slot["ending"]:
            return
        slot["ending"].remove(call)
        if row and row["state"] in ("ended", "forgotten"):
            if slot["later"].pop(call, None) is not None:
                self.line("ended", actor, life=slot["life"], build=row["build"], call=call, step=row["step"], fault=row["fault"])
                self.next_later(actor, slot)
                if not slot["later"] and slot.get("own_alarm") == slot["token"]:
                    self.do_drop_alarm(actor, slot)
            self.do_reply(actor, slot, conn, call, row["value"], row["fault"] if row["state"] == "ended" else "gone")
        else:
            self.do_unknown(actor, slot, conn, call)

    def give_back(self, actor, slot):
        if self.actors.get(actor) is slot:
            self.drop(actor)

    def convert(self, actor, slot, call):
        """The author of the newest image may have declared how it takes over a frame of an older one at this place. Its function only
        reads the frame, takes a moment (or some seconds, on a busy machine), and may refuse."""
        old, new, (step, payload) = slot["calls"][call]["build"], self.build, slot["places"][call]
        if not self.w.takes or old not in self.w.takes.get(new, ()) or not payload.startswith("frame:") or not self.image(new):
            return
        if not self.w.refuses(new, call, step):
            slow = self.w.rng.random() < 0.25
            self.after(self.w.rng.randint(1, 50) * MS, self.late_converted if slow else self.converted, *([self.w.now + 12 * S] if slow else []), actor, slot, call, step, pack(unpack(payload, old), "frame", new), new)

    def late_converted(self, until, *args):
        """A busy machine is done at the worst moment: when the image that it converts to has just been closed in this actor."""
        if args[-1] in self.w.storage.actor(args[0])["closed"] or self.w.now > until:
            self.converted(*args)
        else:
            self.after(50 * MS, self.late_converted, until, *args)

    def converted(self, actor, slot, call, step, payload, new):
        if self.actors.get(actor) is slot and slot["mind"] and getattr(self.w.decisions, "TAKES", False):
            slot["wants"][call] = new
            self.tell(actor, slot["id"], "converted", call=call, step=step, payload=payload)

    def forget(self, actor):
        slot = self.actors.pop(actor)
        if self.leaving is not None and slot["mind"]:
            self.say_empty(actor, slot)
        for key in list(slot["runs"]):
            self.stop_run(slot, key)
        return slot

    def say_empty(self, actor, slot):
        self.line("emptied", actor, life=slot["life"])
        self.w.emptied(self.name, actor)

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
            if event not in ("rest", "alarm_set"):
                slot["heard"] = self.w.now
            for action in slot["mind"].on(event, **f):
                getattr(self, "do_" + action[0])(actor, slot, *action[1:])

    # What the decisions ask for.
    def do_commit(self, actor, slot, ticket, c):
        c, wall = dict(c), self.wall()
        if c["kind"] == "saved" and slot["events"].get(c["call"], (0,))[0] == c["step"]:
            c.update(slot["events"].pop(c["call"])[1])
        if c.get("wait") is not None:  # the end of a wait is a wall time, computed once and saved
            c["due"] = wall + c.pop("wait")
        if c.get("later"):
            c["later"] = dict(c["later"], due=wall + c["later"]["wait"])
        # Clocks of servers differ, so the elapsed time a call has seen is saved with it and never falls.
        about = self.about(slot, c["call"])
        if c["kind"] == "begun":
            about["began"] = wall
        c["elapsed"] = about["elapsed"] = max(about["elapsed"], wall - about["began"])
        c["build"] = about["build"]
        if c.get("successor"):
            c["wants"] = self.build
        c["key"] = self.keys and self.keys[0]
        if c["kind"] == "taken_over":
            c["wants"] = slot["wants"][c["call"]]
        slot["commits"][ticket] = c
        self.line("accepting" if c["kind"] in ("accepted", "begun") else "saving", actor, life=slot["life"], call=c["call"], step=c["step"], build=c["build"])
        self.w.transaction(self, lambda: self.w.storage.commit(actor, slot["life"], c, self.name, self.wall()),
                           self.committed, actor, slot, ticket)
        self.while_there(self.w.limits["commit"], self.unanswered, actor, slot, ticket)

    def unanswered(self, actor, slot, ticket):
        self.committed("unknown", actor, slot, ticket)

    def committed(self, result, actor, slot, ticket):
        c = slot["commits"].pop(ticket, None)
        if not c or self.actors.get(actor) is not slot:
            return
        if result == "fenced" and self.w.vague:
            result = "unknown"  # Rivet's kit says "internal error" and not whether the commit happened
        if result == "kept":
            return self.tell(actor, slot["id"], "kept", ticket=ticket)
        event = {"committed": "accepted" if c["kind"] == "begun" else c["kind"], "fenced": "fenced", "unknown": "save_unknown"}[result]
        slot["calls"][c["call"]]["build"] = c["build"]  # the transaction chose the image of a new call
        if c.get("successor") and result == "committed":
            slot["calls"][c["successor"]] = {"build": c["wants"], "began": self.wall(), "elapsed": 0, "taken": 0}
        if result == "committed":
            self.note_place(slot, c)
            if c.get("later"):
                slot["calls"][c["later"]["call"]] = {"build": c["build"], "began": self.wall(), "elapsed": 0, "taken": 0}
            if self.w.by_rows:
                self.saved_row(actor, slot, c)
        self.line(event, actor, life=slot["life"], build=c["build"], **on_record(c))
        more = {"due": c.get("due")} if result == "committed" else {}
        if more and c.get("later") and not self.w.by_rows:
            more["later"] = c["later"]["due"]
        self.tell(actor, slot["id"], result, ticket=ticket, **more)
        if c["kind"] in ("waiting", "outgoing", "effect") and result == "committed" and self.actors.get(actor) is slot:
            self.convert(actor, slot, c["call"])  # it stands still now, and may have begun on an older image

    def saved_row(self, actor, slot, c):
        """What the server itself keeps of the rows, after a commit."""
        done = slot["unsent"].pop(c["call"], None) if c["kind"] != "taken_over" else None
        if done:
            slot["sends"].pop(done["effect"], None)
            if c.get("fault") not in ("cancelled", "damaged"):
                self.line("effect_done", actor, life=slot["life"], call=c["call"], step=c["step"], effect=done["effect"])
        if c.get("sends"):
            slot["unsent"][c["call"]] = c["sends"]
            self.line("effect", actor, life=slot["life"], call=c["call"], step=c["step"], effect=c["sends"]["effect"])
        if c.get("later"):
            slot["later"][c["later"]["call"]] = c["later"]["due"]
            self.next_later(actor, slot)

    def note_place(self, slot, c):
        """The saved places of the open calls, for `convert`."""
        call = c["call"]
        if c["kind"] in ("ended", "forgotten"):
            slot["places"].pop(call, None)
        elif c.get("payload"):
            slot["places"][call] = c["step"], c["payload"]
        elif call in slot["places"]:
            slot["places"][call] = c["step"], slot["places"][call][1]
        if c["kind"] == "taken_over":
            slot["calls"][call]["taken"] += 1
            slot["parked"].pop(call, None)

    def do_run(self, actor, slot, call, run, row):
        slot["runs"][call, run] = self.w.now
        self.start_run(actor, slot, call, run, row)

    def about(self, slot, call):
        """What the server knows of a call beside the decisions. today.py runs a call before it has a row."""
        return slot["calls"].setdefault(call, {"build": self.build, "began": self.wall(), "elapsed": 0, "taken": 0})

    def start_run(self, actor, slot, call, run, row):
        if self.actors.get(actor) is not slot or (call, run) not in slot["runs"]:
            return
        if self.w.limits["fetch"]:
            build = slot["calls"][call]["build"]
            if not self.image(build):  # the transaction gave this new call an image that is not here yet
                slot["needs"][call, run] = build, row
                return
        s = slot["unsent"].get(call)
        if s and not s.get("sent"):  # first what the saved row asks for, then the rest of the call. `sent` comes back here
            slot["sending"][s["effect"]] = call, run, row
            if s["effect"] not in slot["sends"]:
                self.do_send(actor, slot, call, s["effect"], s["how"], s["to"], s["input"])
            return
        ops, at = self.w.programs[call], row["step"] - self.about(slot, call)["taken"]
        op = ops[min(at, len(ops) - 1)]  # a call that is over must not be here. If it is, it ends again, and the checker sees that
        self.after(op["compute"], self.computed, actor, slot, call, run, row, op)

    def computed(self, actor, slot, call, run, row, op):
        if self.actors.get(actor) is not slot or (call, run) not in slot["runs"]:
            return
        self.stop_run(slot, (call, run))
        image, taken = self.about(slot, call)["build"], self.about(slot, call)["taken"]  # a takeover is a step of the call, but none of its program
        local = digest(unpack(row["payload"], image) if row["payload"] else digest("start", call), row["step"] + 1 - taken, row["reply"])
        out = {"kind": op["kind"]}
        if op["kind"] != "ended":
            out["payload"] = pack(local, self.w.payloads(call, row["step"]), image)
        if op["kind"] == "waiting":
            out["wait"] = op["wait"]
        elif op["kind"] == "outgoing":  # a call that runs again may ask for something else
            out.update(child=op["child"], to=op["to"], wait=op.get("within"), input=digest("input", op["child"], self.w.rng.randrange(1000)))
        elif op["kind"] == "effect":
            number = "%s#%d" % (call, row["step"] + 1)
            out.update(effect=number, how=op["how"], to=op["to"], input=digest("input", number, self.w.rng.randrange(1000)))
        elif op["kind"] == "saved":
            out["value"] = digest("value", local)
            if op.get("sends"):
                number = "%s#%d" % (call, row["step"] + 1)
                slot["events"][call] = row["step"] + 1, {"sends": dict(op["sends"], effect=number, input=digest("input", number, self.w.rng.randrange(1000)))}
            if op.get("later"):
                number = op["later"]["call"]
                later = {"later": {"call": number, "wait": op["later"]["wait"], "input": digest("input", number, self.w.rng.randrange(1000))}}
                if self.w.by_rows:
                    slot["events"][call] = row["step"] + 1, later
                else:
                    out.update(later)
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
        self.w.answer(self.name, "heard", conn, call, value, fault)

    def do_unknown(self, actor, slot, conn, call):
        self.w.answer(self.name, "unknown", conn, call)

    def do_refuse_row(self, actor, slot, call):
        self.line("refused_row", actor, life=slot["life"], call=call, fault="checksum")

    def do_forget_at(self, actor, slot, call):
        self.while_there(self.w.limits["keep"], self.forget_call, actor, slot, call)

    def forget_call(self, actor, slot, call):
        self.tell(actor, slot["id"], "forget", call=call)

    # Requests to other actors: the same saved bytes, until the decisions say that the reply is saved.
    def do_request(self, actor, slot, call, child, to, input):
        slot["requests"][child] = True
        self.w.parents[child] = actor
        self.say_request(actor, slot, call, child, to, input)

    def say_request(self, actor, slot, call, child, to, input):
        if self.actors.get(actor) is slot and child in slot["requests"]:
            conn = "request", self.name, actor, call
            self.w.send(self.name, "placement", "ask", conn, to, child, input, call, *self.seal("ask", to, conn, child, input, call))
            self.after(self.w.limits["repeat"], self.say_request, actor, slot, call, child, to, input)

    # Requests to somebody outside. A broadcast is handed over once in each life. Other receivers confirm, so these are repeated.
    def do_send(self, actor, slot, call, effect, how, to, input):
        slot["sends"][effect] = "new"
        self.say_send(actor, slot, call, effect, how, to, input)

    def say_send(self, actor, slot, call, effect, how, to, input):
        if self.actors.get(actor) is not slot or effect not in slot["sends"]:
            return
        if how == "request" or slot["sends"][effect] == "new":
            slot["sends"][effect] = "handed over"
            self.line("sending", actor, life=slot["life"], call=call, effect=effect, to=to, input_hash=input)
            for name in [to] if how == "request" else sorted(self.w.clients.get(actor, ())):
                self.w.send(self.name, "outside", "outward", self.name, actor, call, effect, name, input)
            self.w.risky(self.name)
        if how == "broadcast":
            self.after(MS, self.sent, actor, slot, call, effect)
        self.after(self.w.limits["repeat"], self.say_send, actor, slot, call, effect, how, to, input)

    def sent(self, actor, slot, call, effect):
        if self.actors.get(actor) is slot:
            if self.w.by_rows:
                return self.sent_from_row(actor, slot, call, effect)
            self.tell(actor, slot["id"], "sent", call=call, effect=effect)

    def on_confirmed(self, actor, call, effect):
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            self.sent(actor, slot, call, effect)

    def sent_from_row(self, actor, slot, call, effect):
        slot["sends"].pop(effect, None)
        s = slot["unsent"].get(call)
        if s and s["effect"] == effect:
            slot["unsent"][call] = dict(s, sent=True)
            if effect in slot["sending"]:
                self.start_run(actor, slot, *slot["sending"].pop(effect))

    def do_send_done(self, actor, slot, effect):
        slot["sends"].pop(effect, None)

    # Only servers may send requests, answers, thanks and questions. The seal covers all that gives a message its meaning. It is made
    # when the message is sent and never saved. What has no right seal is dropped, as if it had been lost.
    def seal(self, *message):
        return [(self.keys[0], digest(self.keys[0], *message))] if self.keys else []

    def true(self, seal, *message):
        good = not self.keys or bool(seal) and seal[0][0] in self.keys and seal[0][1] == digest(seal[0][0], *message)
        self.w.dropped += not good
        return good

    def closed_number(self, conn, actor, call):
        """The numbers of requests are not for ordinary callers."""
        if self.keys and self.w.of_a_request(call):
            slot = self.actors.get(actor)
            if slot and slot["mind"]:
                self.line("replied", actor, life=slot["life"], call=call, attempt=conn[1], fault="refused")
                self.w.answer(self.name, "heard", conn, call, None, "refused")
            else:
                self.w.answer(self.name, "unknown", conn, call)
            return True

    def on_answered(self, actor, call, child, value, fault, *seal):
        if not self.true(seal, "answered", actor, call, child, value, fault):
            return
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            self.tell(actor, slot["id"], "answer", call=call, child=child, value=value, fault=fault)

    def do_request_done(self, actor, slot, child):
        slot["requests"].pop(child, None)

    def do_thanks(self, actor, slot, child, to):
        self.w.send(self.name, "placement", "thanks", to, child, *self.seal("thanks", to, child))

    def on_thanks(self, actor, call, *seal):
        if not self.true(seal, "thanks", actor, call):
            return
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            slot["asked"].pop(call, None)
            self.tell(actor, slot["id"], "thanks", call=call)

    def do_ask_needed(self, actor, slot, call, parent):
        """The row knows the asker's address (here: the world does). Five tries, because the asker may have to be started first."""
        slot["asked"][call] = 5
        self.say_needed(actor, slot, call, parent)

    def say_needed(self, actor, slot, call, parent):
        if self.actors.get(actor) is slot and slot["asked"].get(call):
            slot["asked"][call] -= 1
            asker = self.w.parents[call]
            self.w.send(self.name, "placement", "needed", asker, parent, call, actor, *self.seal("needed", asker, parent, call, actor))
            self.after(self.w.limits["repeat"], self.say_needed, actor, slot, call, parent)

    def on_needed(self, actor, call, child, to, *seal):
        if not self.true(seal, "needed", actor, call, child, to):
            return
        slot = self.actors.get(actor)
        if slot and slot["mind"]:
            self.tell(actor, slot["id"], "needed", call=call, child=child, to=to)

    def do_wake_at(self, actor, slot, call, due, step):
        self.while_there(max(0, due - self.wall()), self.due, actor, slot, call, due, step)

    def due(self, actor, slot, call, due, step):
        if self.actors.get(actor) is slot:
            if self.wall() < due:  # the clock was set back meanwhile
                return self.do_wake_at(actor, slot, call, due, step)
            self.line("due", actor, life=slot["life"], call=call, step=step)
            self.tell(actor, slot["id"], "due", call=call, step=step)

    def do_alarm_at(self, actor, slot, due):
        if slot["later"]:  # the decisions do not know of these calls
            due = min(due, *slot["later"].values())
        self.do_set_alarm(actor, slot, due)

    def do_asleep(self, actor, slot):
        if self.leaving is None:
            self.line("emptied", actor, life=slot["life"])
        self.drop(actor)

    def do_set_alarm(self, actor, slot, due=None):
        self.serial += 1
        slot["token"] = (slot["life"], self.serial)
        slot["alarm_ok"] = False
        self.say_alarm(actor, slot, slot["token"], due)

    def say_alarm(self, actor, slot, token, due):
        if self.actors.get(actor) is slot and slot["token"] == token and not slot["alarm_ok"]:
            self.w.send(self.name, "placement", "alarm", self.name, actor, token, self.alarm_time(due))
            self.while_there(self.w.limits["commit"], self.say_alarm, actor, slot, token, due)

    def alarm_time(self, due):
        """The placement service has a clock of its own. So it is told how long from now, not a time on this machine's clock."""
        return None if due is None else due - self.wall() if self.w.limits["alarm_in"] else due - WALL - self.w.now

    def on_alarm_ok(self, actor, token):
        slot = self.actors.get(actor)
        if slot and slot["token"] == token and not slot["alarm_ok"]:
            slot["alarm_ok"] = True
            if slot.get("own_alarm") == token:
                return
            self.tell(actor, slot["id"], "alarm_set")

    def do_drop_alarm(self, actor, slot):
        if slot["later"]:  # nothing is open, but a call waits for its time. The same place holds an alarm for that
            self.do_set_alarm(actor, slot, min(slot["later"].values()))
            slot["own_alarm"] = slot["token"]
            return
        self.w.send(self.name, "placement", "drop_alarm", self.name, actor, slot["token"])
        if self.w.full is not None:  # nothing is open: any machine will do. A newer "full" counts, whatever arrives later
            self.serial += 1
            slot["full"], slot["full_token"] = False, None
            self.w.send(self.name, "placement", "full", self.name, actor, (slot["life"], self.serial), False)

    def do_cut_at(self, actor, slot, limit):
        self.after(limit, self.tell, actor, slot["id"], "cut")

    def on_ring(self, actor, token):
        """The placement service rings for a repeating job. The library answers by setting the next time."""
        if actor in self.actors:
            self.w.send(self.name, "placement", "engine_alarm", actor, self.w.now + self.w.limits["every"], token)

    def do_reopen(self, actor, slot):
        if self.w.placement.needs_start:  # the actor's handle is dead for good; only the placement service gives a new one
            return self.drop(actor)
        for key in list(slot["runs"]):
            self.stop_run(slot, key)
        self.open(actor, slot["gen"], slot["life"])

    def do_gone(self, actor, slot):
        self.drop(actor)

    def do_empty(self, actor, slot):
        self.drop(actor)

    def fits(self, actor, slot, call):
        """Before a call is accepted that only some machines can continue, the placement must know this about its actor. Otherwise a
        stop right after the accept could bring the actor to a machine where the call stands still."""
        if not self.w.is_memory(call) or slot["full"]:
            return True
        self.serial += 1
        slot["full_token"] = slot["life"], self.serial
        self.w.send(self.name, "placement", "full", self.name, actor, slot["full_token"], True)
        return False

    def on_full_ok(self, actor, token):
        slot = self.actors.get(actor)
        if slot and slot["mind"] and slot.get("full_token") == token:
            slot["full"] = True
            if self.name in self.w.only_frames:
                self.drop(actor)  # the caller asks again and finds it on another machine

    def on_ask(self, conn, actor, call, input, parent, *seal):
        if self.closed_number(conn, actor, call) if parent is None else not self.true(seal, "ask", actor, conn, call, input, parent):
            return
        slot = self.actors.get(actor)
        if slot and call in slot["locked"] or slot and slot["mind"] and not self.fits(actor, slot, call):
            self.w.answer(self.name, "unknown", conn, call)
        elif slot and slot["mind"]:
            self.tell(actor, slot["id"], "ask", conn=conn, call=call, input=input, parent=parent)
        else:
            self.w.answer(self.name, "unknown", conn, call)

    def on_left(self, conn, actor, call):
        slot = self.actors.get(actor)
        if self.w.sleeps and slot and slot["mind"]:
            self.tell(actor, slot["id"], "left", conn=conn, call=call)

    def on_cancel(self, conn, actor, call):
        if self.closed_number(conn, actor, call):
            return
        slot = self.actors.get(actor)
        if slot and slot["mind"] and call in slot["later"]:
            self.cancel_later(conn, actor, slot, call)
        elif slot and slot["mind"] and call not in slot["locked"]:
            self.tell(actor, slot["id"], "cancel", conn=conn, call=call)

    def on_again(self, conn, actor, call, successor):
        if self.closed_number(conn, actor, call):
            return
        slot = self.actors.get(actor)
        if slot and slot["mind"] and call not in slot["locked"] and self.fits(actor, slot, successor):
            self.tell(actor, slot["id"], "again", conn=conn, call=call, successor=successor)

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


class Stranger:
    """Somebody who can send messages to every actor and server, sees all of the system's messages, and knows all names and numbers. It makes
    messages up, changes some, repeats some, and takes the numbers of requests for ordinary calls. After the change it gets hold of
    the old key. It cannot stop or delay messages, and it cannot guess a seal: that is an input here, not a result."""
    SYSTEM = ("ask", "answered", "thanks", "needed")

    def __init__(self, world, every, until):
        self.w, self.every, self.until, self.seen, self.sent = world, every, until, [], 0
        self.rng = random.Random(world.seed + 10**6)
        self.requests = {}  # number -> the actor that it goes to
        world.stranger = self
        world.at(every, self.act)

    def see(self, a, b, what, args):
        if what in self.SYSTEM and a != "placement" and not (what == "ask" and args[4] is None):
            self.seen = self.seen[-200:] + [(what, args)]

    def act(self):
        if self.w.now > self.until or getattr(self.w, "quiet", False):
            return
        self.w.at(self.rng.randrange(2 * self.every), self.act)
        kind = self.rng.random()
        if kind < 0.1:
            self.take_number()
        elif self.seen:
            what, args = self.rng.choice(self.seen)
            if kind > 0.3:
                what, args = self.change(what, list(args))
            to = next((n for n, s in self.w.servers.items() if args[0] in s.actors), "nobody") if what == "answered" else "placement"
            self.sent += 1
            self.w.at(self.w.travel("callers", "placement"), self.w.deliver, "callers", to, what, tuple(args))

    def change(self, what, args):
        """Other names, numbers and values, or another kind of message. The seal stays, or it is made with the old key once that has leaked."""
        n = {"ask": 5, "answered": 5, "thanks": 2, "needed": 4}[what]
        seal, other = args[n:], self.rng.choice(self.seen)
        args = args[:n]
        kind = self.rng.random()
        if what == "answered" and kind < 0.4:
            args[3:5] = [digest("forged"), None] if self.rng.random() < 0.5 else [None, "refused"]
        elif what == "answered" and kind < 0.7:  # as thanks for this request, although nobody has recorded the answer
            what, args = "thanks", [self.w.programs_to.get(args[2], "nowhere"), args[2]]
        elif what == "ask" and kind < 0.5:
            args[3] = digest("forged")
        elif what == "ask" and kind < 0.8:  # its answer before there is one
            what, args = "answered", [args[0][2], args[4], args[2], digest("forged"), None]
        elif other[0] == what:  # a true message, for somebody else
            i = self.rng.randrange(n)
            args[i] = other[1][i]
        if self.w.keys_done and all(s.keys == self.w.keys for s in self.w.servers.values()):
            to, rest = (args[1], [args[0]] + args[2:]) if what == "ask" else (args[0], args[1:])
            seal = [("k1", digest("k1", what, to, *rest))]
        return what, args + list(seal)

    def take_number(self):
        call = self.rng.choice(sorted(c for c in self.w.programs if self.w.of_a_request(c)) or [None])
        if call:
            if self.rng.random() < 0.8:
                self.w.ask(call, self.w.programs_to[call], 1, digest("forged"))
            else:
                self.w.cancel(call, self.w.programs_to[call])


class World:
    def __init__(self, seed, decisions, servers=3, limits=None, lost_reply=0.0, lost_message=0.0, vague=False, payloads="memory", placement=Placement, server=Server, releases=False, full=None, keys=None, by_rows=False):
        self.by_rows = by_rows  # the server keeps scheduled calls and outward requests from its decisions
        self.rng, self.seed, self.decisions = random.Random(seed), seed, decisions
        self.limits = dict(LIMITS, **(limits or {}))
        self.lost_reply, self.lost_message = lost_reply, lost_message
        self.now, self.heap, self.order = 0, [], 0
        self.rec = H.Recorder("sim", seed)
        self.programs, self.inputs, self.asks, self.attempts = {}, {}, {}, {}
        self.splits, self.slow, self.fetched, self.given_back = set(), {}, 0, 0
        self.keeping, self.kept = set(), []  # servers whose cut link keeps the messages, and those messages
        self.servers, self.names = {}, 0
        self.computed_ns = self.useful_ns = 0
        self.nowhere = set()  # actors that no server ever starts
        self.moves, self.drain_times, self.ended_at, self.sent_at = [], {}, {}, {}
        self.build, self.images, self.forced = "b1", {"b1"}, set()
        # Releases: images apart from the server program. The number of the default, which tables an image needs and can live with.
        self.releases, self.release_nr, self.program, self.program_of = releases, 1, 1, {}
        self.needs, self.lives, self.replaced, self.retired, self.released = {"b1": 1}, {"b1": {1}}, {}, set(), ["b1"]
        self.programs_to = {}  # call -> its actor
        self.takes = {}  # image -> the older images whose frames its author has declared to take over
        self.vague, self.payload_kind, self.parents, self.over_at = vague, payloads, {}, {}  # parents: request -> the asker's actor; over_at: call -> its end
        self.server_class, self.sleeps = server, getattr(decisions, "SLEEPS", False)
        # Machines of two kinds, if `full` says how many have a hypervisor. The others continue frames, but no memory images.
        self.full, self.only_frames, self.no_full_until = full, set(), 0
        # Who gets outward requests: services that confirm, and clients of an actor that hear its broadcasts while they are connected.
        self.keeps_numbers, self.clients, self.away, self.performed = {}, {}, set(), set()
        self.risky = lambda server: None  # called at the moments at which a story likes to stop a server
        self.keys_done = False  # the last step of a change of keys has begun
        self.keys, self.stranger, self.locked, self.dropped = keys, None, 0, 0  # keys: of new servers. locked: rows read without their key
        self.storage, self.placement = Storage(self), placement(self)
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
        if self.stranger:
            self.stranger.see(a, b, what, args)
        if self.rng.random() >= self.lost_message:
            self.at(self.travel(a, b), self.deliver, a, b, what, args)

    def blocked(self, a, b, again):
        """Does the cut link swallow this message, or keep it and deliver it when the link is back? Real connections keep."""
        if not self.cut(a, b):
            return False
        if a in self.keeping or b in self.keeping:
            self.kept.append((a, b, again))
        return True

    def unsplit(self, pairs):
        self.splits.difference_update(pairs)
        self.keeping -= {a for a, _ in pairs}
        kept, self.kept = self.kept, []
        for a, b, again in kept:
            if self.cut(a, b):
                self.kept.append((a, b, again))
            else:
                self.at(0, again)

    def deliver(self, a, b, what, args):
        if self.blocked(a, b, lambda: self.deliver(a, b, what, args)) or (self.placement.down and "placement" in (a, b)):
            return
        if b == "placement":
            getattr(self.placement, "on_" + what)(*args)
        elif b in ("callers", "outside"):
            getattr(self, "on_" + what)(*args)
        elif b in self.servers:
            self.servers[b].wake(getattr(self.servers[b], "on_" + what), args)

    def transaction(self, server, act, then, *args):
        """To the storage and back. The act happens when the message arrives, also if its sender is gone by then."""
        def arrive():
            if self.blocked(server.name, "storage", arrive) or self.storage.down:
                return
            result = act()
            if self.rng.random() >= self.lost_reply:
                self.at(self.travel(server.name, "storage"), back, result)

        def back(result):
            if not self.blocked(server.name, "storage", lambda: back(result)) and not self.storage.down:
                server.wake(then, (result,) + args)
        self.at(self.travel(server.name, "storage"), arrive)

    def answer(self, a, what, conn, call, *args):
        """To whoever asked: a caller outside, or an actor. An actor just asks again when it hears nothing."""
        if conn[0] != "request":
            self.send(a, "callers", what, conn, call, *args)
        elif what == "heard":
            seal = self.servers[a].seal("answered", conn[2], conn[3], call, *args) if a in self.servers else []
            self.send(a, conn[1], "answered", conn[2], conn[3], call, *args, *seal)

    def refuses(self, image, call, step):
        """The function that takes a frame over finds some frames that it cannot take."""
        return int(digest("refuses", image, call, step), 16) % 5 == 0

    def of_a_request(self, call):
        """The form of a number that only a server gives: the asking call and the step at which it asks."""
        return "." in call

    # A new key for all servers, in steps. Servers get a list of keys only when their process begins, so each step replaces them all.
    def change_keys(self, steps, strict):
        """`strict`: a step begins when every server has made the one before. The last step, which takes the old key away, waits in any
        case: until all servers seal with the new one and every row has been sealed anew. An actor that sleeps is started for that."""
        if len(steps) == 1:
            behind = [n for n, s in self.servers.items() if s.keys[0] != steps[0][0]]
            old = [a for a, x in self.storage.actors.items() if any(r["key"] != steps[0][0] for r in x["rows"].values())]
            for actor in old:
                self.placement.ensure(actor)
            if behind:  # also a server that somebody started with the old list
                self.replace_keys(MINUTE)
            if behind or old:
                return self.at(S, self.change_keys, steps, strict)
        elif strict and any(s.keys != self.keys for s in self.servers.values()):
            return self.at(S, self.change_keys, steps, strict)
        self.keys = steps[0]
        self.keys_done = len(steps) == 1
        self.replace_keys(700 * MS if strict else 5 * S)
        if len(steps) > 1:
            self.at(S if strict else 100 * MS, self.change_keys, steps[1:], strict)

    def replace_keys(self, every):
        behind = [n for n, s in sorted(self.servers.items()) if s.keys != self.keys and s.leaving is None]
        if behind:
            self.leave(behind[0], 5 * S)
            self.add_server()
            self.at(every, self.replace_keys, every)

    def full_ones(self):
        return sum(s.leaving is None and name not in self.only_frames for name, s in self.servers.items())

    def is_memory(self, call):
        return self.full is not None and int(digest("kind", call), 16) % 3 == 0

    def payloads(self, call, step):
        if self.full is not None:
            return "memory" if self.is_memory(call) else "frame"
        if self.payload_kind == "mixed":
            return "frame" if (int(digest(call), 16) + step) % 2 else "memory"
        return self.payload_kind

    # What happened.
    def journal(self, event, actor, life, server, build, wall, **f):
        tables = self.storage.actor(actor)["tables"] if self.releases else None
        self.rec.add("journal", event, namespace=where(actor)[0], actor=where(actor)[1], life=life, server=server, build=build, wall_ns=wall, tables=tables, **f)

    def driver(self, event, **f):
        self.rec.add("driver", event, mono_ns=self.now, **f)

    def work_done(self, actor, c, kind):
        if c["call"] in self.over_at:
            return
        if c.get("fault") not in ("cancelled", "damaged") and kind not in ("incoming", "forgotten", "taken_over", "effect_done"):
            self.useful_ns += self.programs[c["call"]][c["step"] - 1 - self.storage.actor(actor)["rows"][c["call"]]["taken"]]["compute"]
        if kind == "ended":
            self.over_at[c["call"]] = self.now
            self.ended_at.setdefault(c["call"], self.now)

    # Moves on purpose, for A15 to A17.
    def told(self, server, actor, cut):
        self.moves.append({"server": server, "actor": where(actor)[1], "namespace": where(actor)[0], "told_ns": self.now,
                           "limit_ns": cut + self.limits["commit"] * 2 + 50 * MS})
        place = self.placement.at.get(actor)
        if server not in self.placement.seen or not place or place["server"] != server:
            self.moves[-1]["lost_ns"] = self.now  # given up earlier; what this server still has is an old copy

    def move(self, server, actor):
        return next((m for m in reversed(self.moves) if m["server"] == server and (m["namespace"], m["actor"]) == where(actor) and "empty_ns" not in m), None)

    def emptied(self, server, actor):
        m = self.move(server, actor)
        if m:
            m["empty_ns"] = self.now

    def moved(self, actor, life, server):
        for m in self.moves:
            if (m["namespace"], m["actor"]) == where(actor) and m["server"] != server:
                m.setdefault("next_ns", self.now)

    def gave_up_on(self, server):
        for m in self.moves:
            if m["server"] == server:
                m.setdefault("lost_ns", self.now)

    def left(self, server):
        self.drain_times.setdefault(server.name, self.now - server.leaving)

    # Callers.
    def add_call(self, call, actor, program):
        self.programs[call], self.inputs[call] = from_rows(program) if self.by_rows else program, digest("input", call)
        self.attempts[call], self.programs_to[call] = 0, actor
        for op in program:
            if op["kind"] == "outgoing":
                self.add_call(op["child"], op["to"], op["program"])
            if op.get("later"):
                self.add_call(op["later"]["call"], actor, op["later"]["program"])

    # The world outside.
    def on_outward(self, server, actor, call, effect, to, input):
        if to in self.away:
            return  # this client is not connected now: it misses the broadcast
        if not (self.keeps_numbers[to] and (to, actor, effect) in self.performed):
            self.performed.add((to, actor, effect))
            self.rec.add("receiver", "performed", receiver=to, mono_ns=self.now, namespace=where(actor)[0], actor=where(actor)[1], effect=effect, input_hash=input)
        if to not in self.clients.get(actor, ()):
            self.send("outside", server, "confirmed", actor, call, effect)

    def ask(self, call, actor, tries=1, input=None, patience=None, server="placement"):
        """`server`: this caller has a connection to that server already."""
        self.attempts[call] += 1
        conn = (call, self.attempts[call])
        input = input or self.inputs[call]
        self.sent_at.setdefault(call, self.now)
        self.driver("sent", namespace=where(actor)[0], actor=where(actor)[1], call=call, attempt=conn[1], input_hash=input)
        self.asks[conn] = (actor, input, tries)
        self.send("callers", server, "ask", conn, actor, call, input, None)
        self.at(patience or self.limits["patience"], self.on_unknown, conn, call)

    def cancel(self, call, actor):
        self.attempts[call] += 1
        conn = (call, self.attempts[call])
        self.driver("sent", namespace=where(actor)[0], actor=where(actor)[1], call=call, attempt=conn[1])
        self.asks[conn] = (actor, None, 1)
        self.send("callers", "placement", "cancel", conn, actor, call)
        self.at(self.limits["patience"], self.on_unknown, conn, call)

    def again(self, call, actor, program):
        """A person starts this call again on new code. Its successor has a number that follows from the old one."""
        successor = call + "+"
        self.programs.setdefault(successor, program)  # the wish may come twice
        self.inputs[successor] = self.inputs[call]
        self.attempts.setdefault(successor, 0)
        self.attempts[call] += 1
        conn = (call, self.attempts[call])
        self.driver("sent", namespace=where(actor)[0], actor=where(actor)[1], call=call, attempt=conn[1])
        self.asks[conn] = (actor, None, 1)
        self.send("callers", "placement", "again", conn, actor, call, successor)
        self.at(self.limits["patience"], self.on_unknown, conn, call)

    def on_heard(self, conn, call, value, fault):
        ask = self.asks.pop(conn, None)
        if ask:
            self.driver("heard", namespace=where(ask[0])[0], actor=where(ask[0])[1], call=call, attempt=conn[1], value_hash=value, fault=fault)
            if fault == "busy" and ask[2] > 1:
                self.at(self.rng.randint(100 * MS, 1500 * MS), self.ask_again, call, ask[0], ask[2] - 1, ask[1])

    def on_unknown(self, conn, call):
        ask = self.asks.pop(conn, None)
        if ask:
            actor, input, tries = ask
            self.at(self.travel("callers", "placement"), self.hang_up, conn, actor, call)
            self.driver("gave_up", namespace=where(actor)[0], actor=where(actor)[1], call=call, attempt=conn[1])
            if tries > 1:
                self.at(self.rng.randint(100 * MS, 1500 * MS), self.ask_again, call, actor, tries - 1, input)

    def hang_up(self, conn, actor, call):
        """A closed connection is noticed by whoever holds the other end. This is not a message that can be lost."""
        for s in self.servers.values():
            if actor in s.actors:
                s.wake(s.on_left, (conn, actor, call))

    def ask_again(self, call, actor, tries, input):
        if not getattr(self, "quiet", False):
            self.ask(call, actor, tries, input)

    # Faults.
    def add_server(self):
        self.names += 1
        name = "s%d" % self.names
        if self.full is not None and (self.now < self.no_full_until or self.full_ones() >= self.full):
            self.only_frames.add(name)
        self.servers[name] = self.server_class(self, name, self.build)
        return name

    def stop(self, name):
        server = self.servers.pop(name, None)
        if server:
            self.driver("stop", server=name)
            server.die()
            self.placement.closed(name)
            for m in self.moves:
                if m["server"] == name:
                    m.setdefault("stopped_ns", self.now)

    def pause(self, name, length):
        if name in self.servers:
            self.driver("pause", server=name)
            self.servers[name].paused_until = self.now + length

    def hang(self, name):
        if name in self.servers:
            self.driver("pause", server=name, fault="its working thread hangs, it still reports")
            self.servers[name].hang()

    def storage_out(self, length):
        self.driver("pause", fault="storage")
        self.storage.down = True
        self.at(length, setattr, self.storage, "down", False)

    def placement_out(self, length):
        self.driver("pause", fault="placement")
        self.placement.crash(length)

    def damage(self, call, actor):
        """A row goes bad while its server is stopped: the next start must read it."""
        row = self.storage.actor(actor)["rows"].get(call)
        if row and row["state"] in ("open", "waiting", "asking", "sending"):
            for name, server in list(self.servers.items()):
                if actor in server.actors:
                    self.stop(name)
                    self.add_server()
            row["state"] = "damaged"
            self.driver("damaged", namespace=where(actor)[0], actor=where(actor)[1], call=call)

    def fork(self, actor, copy_name):
        self.storage.fork(actor, copy_name)
        self.driver("fork", namespace=where(copy_name)[0], actor=where(copy_name)[1], fault="copy of " + actor)

    def deploy(self, build):
        """From now on new servers run this build. The old ones leave one by one, then the old image is cleaned away."""
        old, self.build = self.build, build
        self.images.add(build)
        self.driver("deploy", build=build)
        self.replace_one(old)
        self.at(2 * S, self.clean, old)

    # Releases: a new image becomes the default. No server ends for it.
    def release(self, image, needs, lives, also=(), takes=()):
        """`also`: older images that somebody has shown to live with the new tables. `takes`: those whose frames it takes over."""
        self.takes[image] = set(takes)
        self.needs[image], self.lives[image] = needs, set(lives)
        for old in also:
            self.lives[old].add(needs)
        self.images.add(image)
        self.released.append(image)
        self.set_default(image)

    def set_default(self, image):
        if image in self.retired or image not in self.images:
            return False  # an image that is on its way out can never be the default again; it may be released under a new name
        self.replaced[self.build] = self.release_nr = self.release_nr + 1
        self.build = image
        self.driver("deploy", build=image)
        return True

    def retire(self, image, every):
        """Four steps: never the default again; every server that gets actors knows a newer default; list all actors; close it in each."""
        if image != self.build:
            self.retired.add(image)
            self.at(every, self.list_actors, image, every)

    def list_actors(self, image, every):
        if self.placement.down or any(self.placement.knows[n] < self.replaced[image] for n in self.placement.seen):
            return self.at(every, self.list_actors, image, every)
        self.close_in(image, list(self.storage.actors), every)

    def close_in(self, image, actors, every):
        actors = [a for a in actors if not self.storage.close_build(a, image)]
        if actors:
            return self.at(every, self.close_in, image, actors, every)
        self.images.discard(image)
        self.driver("image_deleted", build=image)

    def new_program(self):
        """A new version of the server program. Rivet starts actors only on it from now on; the old servers leave one by one."""
        self.program += 1
        for i, name in enumerate(sorted(self.servers)):
            self.at(i * 700 * MS, self.leave, name, 5 * S)
            self.add_server()

    def replace_one(self, old):
        names = [n for n, s in sorted(self.servers.items()) if s.build == old and s.leaving is None]
        if names:
            self.leave(names[0], 5 * S)
            self.add_server()
            self.at(700 * MS, self.replace_one, old)

    def clean(self, old):
        """The image goes when no server of that build exists any more and every actor has said, in one transaction, that no
        open call needs it and none will come."""
        if any(s.build == old for s in self.servers.values()) or not all([self.storage.close_build(a, old) for a in list(self.storage.actors)]):
            self.at(2 * S, self.clean, old)
        else:
            self.images.discard(old)

    def delete_by_force(self, build):
        self.images.discard(build)
        self.forced.add(build)

    def restore(self, build):
        self.images.add(build)
        self.forced.discard(build)

    def split(self, name, others, length, keep=None):
        if name in self.servers:
            self.driver("split", server=name)
            pairs = {(name, o) for o in others}
            self.splits |= pairs
            if self.rng.random() < 0.5 if keep is None else keep:
                self.keeping.add(name)
            if length is not None:
                self.at(length, self.unsplit, pairs)

    def jump(self, name, delta):
        """Somebody sets the wall clock of this machine. Its running time goes on evenly."""
        if name in self.servers:
            self.driver("pause", server=name, fault="its clock jumps by %d s" % (delta // S))
            self.servers[name].skew += delta

    def slow_link(self, name, extra, length):
        self.slow[name] = extra
        self.at(length, self.slow.pop, name, None)

    def leave(self, name, notice=None, cut=None):
        """Told to leave. With `notice`, the machine is gone after that time, ready or not."""
        if name in self.servers:
            server = self.servers[name]
            self.driver("drain", server=name)
            server.wake(server.on_leave, (cut,))
            if notice is not None:
                self.at(notice, self.stop, name)

    def heal(self):
        self.unsplit(set(self.splits))
        self.slow.clear()
        self.lost_reply = self.lost_message = 0.0
        self.storage.down = False
        for s in self.servers.values():
            s.paused_until = min(s.paused_until, self.now)
        self.quiet = True
        self.driver("heal")

    # The run as files for the checker.
    def answers_left(self):
        """Answers for other actors that are still stored, although their askers are over and somebody had the time to find that out."""
        long_ago = self.now - 2 * self.limits["keep"] - 10 * S
        at = {name: slot for s in self.servers.values() if s.alive for name, slot in s.actors.items() if slot["mind"]}
        return sorted(c for name, slot in at.items() if slot["since"] < long_ago for c, r in self.storage.actor(name)["rows"].items()
                      if r["parent"] and r["state"] == "ended" and r["of"] == where(name) and self.over_at.get(r["parent"], self.now) < long_ago)

    def result(self, versions, expect=(), end_ns=0):
        for conn in list(self.asks):
            self.asks[conn] = self.asks[conn][:2] + (1,)
            self.on_unknown(conn, conn[0])
        # A build counts as available unless somebody deleted it by force: cleaning must never strand a call.
        final = {"builds": sorted((set(self.released) if self.releases else {"b1", "b2"}) - self.forced), "actors": [
            {"namespace": where(name)[0], "actor": where(name)[1], "data": a["data"], "calls": [
                {"call": c, "build": r["build"], "ended": r["state"] == "ended", "value_hash": r["value"], "fault": r["fault"]}
                for c, r in a["rows"].items()]} for name, a in self.storage.actors.items()]}
        if getattr(self.decisions, "CLEANS", False):
            final["answers_left"] = self.answers_left()
        if self.full is not None:
            final["frame_machines"] = sorted(self.only_frames)
            final["memory_calls"] = sorted(c for a in self.storage.actors.values() for c in a["rows"] if self.is_memory(c))
        if self.keeps_numbers:
            final["keeps_numbers"] = self.keeps_numbers
        if self.releases:
            final["lives_with"] = {b: sorted(t) for b, t in self.lives.items()}
        if self.takes:
            final["takes"] = {b: sorted(t) for b, t in self.takes.items()}
        known = {"calls": {c: undisturbed(c, p) for c, p in self.programs.items()}, "moves": self.moves}
        head = H.header(self.rec.lines, "sim", self.seed, versions, expect, end_ns)
        head["ended_ns"], head["ended_wall_ns"] = self.now, WALL + self.now
        return head, self.rec.lines, final, known
