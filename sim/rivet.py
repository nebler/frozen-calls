"""The placement service with the habits that the lab saw on Rivet's real engine (tests/real/RESULTS.md). Times are what was
measured there; they are put in here, not predicted.

- A stopped server is known to be gone at once, a silent one after 15 s. Then the engine waits `threshold` and about 6 s more.
- Then the actors of the lost server sleep. Nobody starts them but a visit or a wake-up.
- An actor has one alarm in the engine. Whatever sets it, replaces it. After a loss it fires about 5 s later than a visit.
- A schedule or cron job is confirmed when it is in the actor's database. The engine hears of it in a message of its own.
- An alarm that comes due in an actor that is awake must be acknowledged, or the engine stops the actor. Only schedules are.
- A request to a sleeping actor starts it and waits.
- After the first error at a commit the actor's handle is dead. The server must give the actor back and be started again.

For the reference decisions the alarm is a repeating job (`rk_cron_every`), the smallest thing that worked there. What nobody
has seen yet is a choice here: does an alarm that has started an actor still exist if that start fails? `forgetful` says no."""
from cluster import MS, S, Placement

TIMES = {"beat": 2 * S, "commit": 5 * S, "silent": 15 * S, "threshold": 40 * S, "extra": 6 * S, "late_alarm": 5 * S,
         "ack": 300 * S, "move": 7 * S, "every": 5 * S}


class Rivet(Placement):
    forgetful = False

    def __init__(self, world):
        super().__init__(world)
        self.needs_start = True
        self.gone_at, self.slept, self.wakes, self.asks, self.newest = {}, {}, {}, {}, {}

    def tick(self):
        now, t = self.w.now, self.w.limits
        self.w.at(200 * MS, self.tick)
        for name, seen in list(self.seen.items()):
            if now - seen > t["silent"]:
                self.closed(name)
            if name in self.gone_at and now - self.gone_at[name] > t["threshold"] + t["extra"]:
                del self.seen[name], self.gone_at[name]
                self.w.gave_up_on(name)
                for actor in [a for a, p in self.at.items() if p["server"] == name]:
                    self.sleep(actor)
        for actor in list(self.asks):
            self.ensure(actor)
        for actor, (due, token) in list(self.wakes.items()):
            p = self.at.get(actor)
            if due > now:
                continue
            if not p:
                if now >= self.slept.get(actor, 0) + t["late_alarm"] and self.ensure(actor):
                    if self.forgetful or token is None:
                        del self.wakes[actor]
                    else:
                        self.wakes[actor] = (now + t["every"], token)
            elif p["started"] and p["server"] not in self.gone_at:
                since = p.setdefault("rang", {}).setdefault((due, token), now)
                if now - since > t["ack"]:
                    self.stop_actor(actor)
                elif (now - since) % S < 200 * MS:
                    self.w.send("placement", p["server"], "ring", actor, token)

        for actor, p in self.at.items():
            if not p["started"] and now >= p["again"] and p["server"] not in self.gone_at:
                p["again"] = now + S
                self.w.send("placement", p["server"], "start", actor, p["gen"])

    def closed(self, name):
        if name in self.seen:
            self.gone_at.setdefault(name, self.w.now)

    def sleep(self, actor):
        del self.at[actor]
        self.slept[actor] = self.w.now

    def stop_actor(self, actor):
        p = self.at[actor]
        self.wakes.pop(actor, None)
        self.sleep(actor)
        self.w.send("placement", p["server"], "stopped", actor, p["gen"])

    def move(self, actor):
        """Moved by hand: the old server gets some time, then the least busy server gets the actor, also the old one."""
        self.w.at(self.w.limits["move"], self.moved, actor, self.at[actor]["gen"])

    def moved(self, actor, gen):
        if actor in self.at and self.at[actor]["gen"] == gen:
            self.stop_actor(actor)
            self.ensure(actor)

    def ensure(self, actor):
        able = sorted(n for n in self.seen if n not in self.gone_at and n not in self.leaving)
        if actor in self.at or not able:
            return False
        self.gen += 1
        name = min(able, key=lambda n: sum(p["server"] == n for p in self.at.values()))
        self.at[actor] = {"server": name, "gen": self.gen, "started": False, "again": self.w.now + S}
        self.w.send("placement", name, "start", actor, self.gen)
        return True

    def on_beat(self, server, leaving, asked=None, knows=0):
        super().on_beat(server, leaving, asked, knows)
        self.gone_at.pop(server, None)

    def on_started(self, server, actor, gen):
        super().on_started(server, actor, gen)
        if self.at.get(actor, {}).get("started"):
            for ask in self.asks.pop(actor, []):
                self.on_ask(*ask)

    def on_ask(self, conn, actor, call, input, parent=None):
        p = self.at.get(actor)
        if p and p["started"]:
            super().on_ask(conn, actor, call, input, parent)
        else:
            self.asks.setdefault(actor, []).append((conn, actor, call, input, parent))
            self.ensure(actor)

    def on_engine_alarm(self, actor, due, token):
        if due is None:
            self.wakes.pop(actor, None)
        else:
            self.wakes[actor] = (due, token)

    # The reference's alarm: a repeating job, confirmed when the engine knows it.
    def on_alarm(self, server, actor, token, due=None):
        if token > self.newest.get(actor, (0, 0)):
            self.newest[actor] = token
            self.wakes[actor] = (self.w.now + self.w.limits["every"] if due is None else self.w.now + due, token)
        self.w.send("placement", server, "alarm_ok", actor, token)

    def on_drop_alarm(self, server, actor, token):
        if self.wakes.get(actor, (0, 0))[1] == token:
            del self.wakes[actor]

    def on_released(self, server, actor, gen):
        if self.at.get(actor, {}).get("gen") == gen:
            del self.at[actor]
        self.w.send("placement", server, "released_ok", actor, gen)
