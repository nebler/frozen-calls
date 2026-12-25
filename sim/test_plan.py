#!/usr/bin/env python3
"""Stories for plan.py: one actor, its rows, one repeating job and an engine that starts the actor when the job fires. Servers stop at
any moment; questions and changes take time and overtake each other. A row that waits for later must begin on time.

  sim/test_plan.py [STORIES]"""
import heapq
import random
import sys

import plan

MS = 1_000_000
S = 1000 * MS
USUAL, SLOW, TRIP = 15_000, 60_000, 400 * MS  # periods in ms; the longest trip of a message
NOTICED = S  # at most this long until the engine has started the actor for its job
SLACK = plan.LEAST * MS + NOTICED + 8 * TRIP  # the least period can move a job past a row by itself


class Story:
    def __init__(self, seed):
        self.rng, self.now, self.heap, self.order = random.Random(seed), 0, [], 0
        self.rows = {}         # nr: [due, state, may begin until]. States: later, open, done
        self.job = None        # (fires at, period in ns)
        self.fires = 0
        self.life, self.mind, self.computing, self.waiting = 0, None, {}, []
        self.saving, self.risky = 0, self.rng.random() < 0.5
        self.tight = 0
        self.wrong, self.slept, self.stops, self.gone, self.again = [], 0, 0, 0, 0

    def at(self, delay, fn, *args):
        self.order += 1
        heapq.heappush(self.heap, (self.now + delay, self.order, fn, args))

    def trip(self):
        return self.rng.randrange(1, TRIP if self.rng.random() < 0.3 else 5 * MS)

    # The engine and the actor's database.
    def set_job(self, ms, fired=False):
        if ms and self.job and self.job[1] == ms * MS and not fired:
            return  # the same period keeps the next time (seen on the real engine, tests/real/RESULTS.md, 15)
        self.job = ms and (self.now + ms * MS, ms * MS)
        self.gone += not ms
        self.fires += 1
        if ms:
            self.at(ms * MS, self.fire, self.fires)
        if self.risky and self.stops < 4 and self.rng.random() < 0.1:
            self.at(self.rng.randrange(TRIP), self.stop)

    def fire(self, nr):
        if nr != self.fires or not self.job:
            return
        self.set_job(self.job[1] // MS, True)
        if self.mind:
            self.tell("rest", now=self.now)
        else:
            self.at(self.rng.randrange(NOTICED), self.start)

    def start(self):
        if not self.mind:
            self.life += 1
            self.mind, self.computing, self.waiting = plan.Job(USUAL, SLOW), {}, []
            self.tell("opened")

    def stop(self):
        if self.mind:
            # A stop costs one beat: for a call that is open or due now, and for a row that the job was just about to be moved to.
            # For any other row the job must be right already. In the middle of a start the beat can be a long one, for every row: the slow
            # job has just fired, nobody has changed it yet, and Rivet has moved it on by its own period.
            moving = self.mind.up and (self.mind.changing or self.mind.asked or self.saving)
            wait = max(self.job[0] - self.now if self.job and (moving or not self.mind.up) else 0, USUAL * MS)
            for row in self.rows.values():
                if row[1] == "later" and row[0] <= self.now and not moving and self.mind.up:  # it is due, begun or not: the shortest beat
                    row[2], self.tight = self.now + SLACK, self.tight + 1
                    continue
                if row[1] == "open" or row[0] <= self.now + plan.LEAST * MS or moving or not self.mind.up:
                    row[2] = max(row[0], self.now) + wait + SLACK
            self.mind, self.stops = None, self.stops + 1

    # The server.
    def tell(self, event, **f):
        if self.mind:
            for a in self.mind.on(event, **f):
                getattr(self, "do_" + a[0])(*a[1:])

    def back(self, life, fn, *args):
        if life == self.life and self.mind:
            fn(*args)

    def answer(self, look, then):
        """A question: the table is read when it arrives, and the answer takes time too."""
        life = self.life

        def arrive():
            if life == self.life and self.mind:
                self.at(self.trip(), self.back, life, then, look())
        self.at(self.trip(), arrive)

    def do_ask_later(self, nr):
        look = lambda: min((r[0] for r in self.rows.values() if r[1] == "later"), default=None)
        self.answer(look, lambda due: self.tell("later", nr=nr, due=due, now=self.now))

    def do_ask_open(self, nr):
        look = lambda: any(r[1] == "open" or r[1] == "later" and r[0] <= self.now for r in self.rows.values())
        self.answer(look, lambda any: self.tell("open", nr=nr, any=any, now=self.now))

    def do_set(self, ms):
        if not plan.LEAST <= ms <= SLOW:
            self.wrong.append("a period of %d ms" % ms)
        self.answer(lambda: self.set_job(ms), lambda _: self.changed())

    def do_remove(self):
        self.answer(lambda: self.set_job(0), lambda _: self.changed())

    def changed(self):
        first = not self.mind.up
        self.tell("changed", good=self.rng.random() > (0.2 if self.risky else 0.02), now=self.now)
        if first and self.mind.up:
            for nr, row in self.rows.items():
                if row[1] == "open":
                    self.begin(nr)
        self.look_for_due()

    def do_sleep(self):
        if not self.waiting and not self.computing and self.rng.random() < 0.8:
            self.mind, self.slept = None, self.slept + 1

    def do_compute(self):
        for nr in self.waiting:
            self.compute(nr)
        self.waiting = []

    def look_for_due(self):
        """What a server that is awake does with a timer of its own. It has to read the rows first."""
        self.at(self.trip(), self.back, self.life, self.read_due)

    def read_due(self):
        if self.mind and self.mind.up:
            for nr, row in self.rows.items():
                if row[1] == "later" and row[0] <= self.now and nr not in self.waiting and nr not in self.computing:
                    self.begin(nr)
            left = [r[0] for r in self.rows.values() if r[1] == "later" and r[0] > self.now]
            if left:
                self.at(min(left) - self.now, self.back, self.life, self.look_for_due)

    def begin(self, nr):
        self.waiting.append(nr)
        self.tell("wants", now=self.now)

    def compute(self, nr):
        row = self.rows.setdefault(nr, [self.now, "open", self.now])
        if self.now > row[2]:
            self.wrong.append("%s goes on %.1f s late" % (nr, (self.now - row[2]) / S))
        self.computing[nr] = True
        self.at(self.rng.randrange(1, 3 * S if self.rng.random() < 0.5 else 100 * MS), self.back, self.life, self.end, nr)

    def end(self, nr):
        """Half of the calls schedule another one, in the commit that ends them."""
        others = [r[0] for r in self.rows.values() if r[1] == "later" and r[0] > self.now]
        new = None
        if self.rng.random() < 0.6 and self.now < 300 * S:  # often close to another row or to the next beat
            kind = self.rng.random()
            due = self.rng.choice(others) if others and kind < 0.4 else self.job[0] if self.job and kind < 0.7 else self.now + self.rng.choice([S, 8 * S, 20 * S, 90 * S, 200 * S])
            new = len(self.rows) + 1, due + self.rng.randrange(TRIP)
            self.tell("writing")
        self.saving = 1

        def commit():
            self.rows[nr][1] = "done"
            if new:
                self.rows["r%d" % new[0]] = [new[1], "later", new[1] + SLACK]

        def saved(_):
            self.saving = 0
            if new:
                self.tell("written", due=new[1], now=self.now)
            del self.computing[nr]
            self.tell("over")
            self.look_for_due()
        self.answer(commit, saved)

    def come(self, nr):
        """Somebody asks. A call that was not accepted because of a stop does not matter here."""
        self.start()
        if self.mind.up:
            self.begin(nr)
        else:
            self.at(TRIP, self.come, nr)

    def near_a_beat(self, nr):
        self.at(max(0, self.job[0] - self.now) + self.rng.randrange(TRIP) if self.job else 0, self.come, nr)

    def tale(self):
        for i in range(self.rng.randrange(1, 9)):
            self.at(self.rng.randrange(150 * S), self.near_a_beat if i % 2 else self.come, "c%d" % i)
        for _ in range(self.rng.choice([0, 0, 1, 3])):
            self.at(self.rng.randrange(300 * S), self.stop)
        while self.heap and self.now < 1500 * S:
            self.now, _, fn, args = heapq.heappop(self.heap)
            fn(*args)
        for nr, row in self.rows.items():
            if row[1] != "done":
                self.wrong.append("row %s: %s, due %.0f s ago, %s" % (nr, row[1], (self.now - row[0]) / S, "a job" if self.job else "no job"))
        return self


def table():
    """The two functions at their edges, with the numbers written out."""
    good = [plan.period(*x) for x in ((0, 0, 60_000), (6 * S, 0, 60_000), (6 * S + 1, 0, 60_000), (S, 5 * S, 60_000), (61 * S, 0, 60_000), (5 * S - 1, 0, 60_000))] == [5000, 6000, 6001, 5000, 60_000, 5000]
    return good and [plan.beat(*x, 15_000) for x in ((None, True, 0), (S, True, 2 * S), (S, False, 2 * S), (9 * S, True, 0), (99 * S, True, 0))] == [15_000, 5000, 5000, 9000, 15_000]


def main(stories=6000):
    told, bad = [], 0
    for seed in range(1, stories + 1):
        s = Story(seed).tale()
        told.append(s)
        if s.wrong:
            bad += 1
            if bad <= 3:
                print("story %d: %s" % (seed, "; ".join(s.wrong[:3])))
    if not table():
        bad += 1
        print("a period is wrong")
    count = {"rows for later": sum(len([n for n in s.rows if n[0] == "r"]) for s in told), "stops": sum(s.stops for s in told), "sleeps": sum(s.slept for s in told), "jobs removed": sum(s.gone for s in told), "stops with a due row": sum(s.tight for s in told)}
    if not all(count.values()):
        bad += 1
    print("%d stories, %s: %s" % (stories, ", ".join("%d %s" % (n, k) for k, n in count.items()), "%d wrong" % bad if bad else "all rows began on time"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*map(int, sys.argv[1:])))
