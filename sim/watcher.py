"""The watcher: one small actor for each pool. It knows every actor that has open calls, and visits those that it has not heard of in
time. Only its rules are here, without input, output or clock, like decisions.py. Proved for one watched actor in model/wake.

1. It says "stored" only after its own commit.
2. Every request to be stored gets a new number, also when the actor has a row already. A row is removed only by its present number.
3. A visit removes nothing. Only the visited actor may say that nothing is open.
4. It takes no request until its own alarm has started it once. That shows that the engine has this alarm. Its job is never removed."""


class Watcher:
    def __init__(self, life, rows, last, ready):
        self.life, self.rows, self.last, self.ready = life, rows, last, ready  # rows: actor -> (number, time of the visit)
        self.waiting, self.flight, self.tickets, self.asked = [], None, 0, {}

    def on(self, event, **f):
        self.out = []
        getattr(self, "on_" + event)(**f)
        return self.out

    def on_opened(self):
        self.out.append(("set_alarm",))

    def on_alarm_set(self):
        if not self.ready:
            self.out.append(("asleep",))  # now its own alarm has to start it

    def on_store(self, conn, whom, due):
        if self.ready:
            self.waiting.append((conn, whom, due))
            self.send()

    def on_remove(self, whom, nr):
        if self.rows.get(whom, (None,))[0] == nr:
            self.waiting.append((None, whom, nr))
            self.send()

    def send(self):
        """Everything that has come meanwhile goes into one commit."""
        if self.flight or not self.waiting:
            return
        rows, last, replies = {}, self.last, []
        for conn, actor, x in self.waiting:
            if conn:
                last += 1
                rows[actor] = (last, x)
                replies.append((conn, actor, last))
            elif (rows.get(actor, self.rows.get(actor)) or (None,))[0] == x:  # None: this commit removes it already
                rows[actor] = None
        self.waiting = []
        self.tickets += 1
        self.flight = (self.tickets, rows, last, replies)
        self.out.append(("keep", self.tickets, rows, last))

    def on_committed(self, ticket):
        _, rows, self.last, replies = self.flight
        self.flight = None
        for actor, row in rows.items():
            self.asked.pop(actor, None)
            if row:
                self.rows[actor] = row
            else:
                self.rows.pop(actor, None)
        for conn, actor, nr in replies:
            self.out.append(("stored", conn, actor, nr))
        self.send()

    def on_fenced(self, ticket):
        self.out.append(("gone",))

    def on_unknown(self, ticket):
        self.out.append(("reopen",))

    def on_tick(self, now, again):
        """Visits whoever is overdue, and again after a while if nothing has changed."""
        for actor, (nr, due) in list(self.rows.items()):
            if max(due, self.asked.get(actor, 0)) <= now:
                self.asked[actor] = now + again
                self.out.append(("visit", actor, nr))

    def on_drain(self, limit):
        self.out.append(("empty",))  # whoever got no answer asks again

    def on_rest(self, now):
        pass
