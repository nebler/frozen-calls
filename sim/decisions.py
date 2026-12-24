"""What a server decides for one actor, as a function of events. No input, output, clock or randomness.

This is the reference for the rules proved in model/table and model/handover. The simulator only knows this interface, so the
decision functions of the real runner can take its place:

    actor = Actor(life, rows, limits)
    actions = actor.on(event, **fields)

Events:   opened; ask(conn, call, input); alarm_set; effect(call, run, op); committed(ticket, due); fenced(ticket);
          unknown(ticket); due(call); cancel(conn, call); drain(limit); cut
Actions:  ("commit", ticket, change)     send one transaction: checks life and place, writes, moves the place
          ("run", call, run, row)        let the call compute from its saved place until its next request
          ("kill", call, run)            throw the computing away
          ("reply", conn, call, value, fault)   the kept outcome, or "conflict"
          ("unknown", conn, call)        "I don't know, or I am moving: ask again with this number"
          ("wake_at", call, due, step)   tell me `due` at this wall time
          ("set_alarm",) ("drop_alarm",) the alarm outside the actor's storage
          ("cut_at", limit)              tell me `cut` after this time
          ("reopen",)                    start a new life of this actor here, if this life is still the newest
          ("gone",)                      another life exists: stop acting
          ("empty",)                     nothing of this actor is left here
"""


class Actor:
    def __init__(self, life, rows, limits=None):
        self.life, self.rows = life, rows
        self.running = None      # the call that has the turn, and its run number
        self.runs = self.tickets = 0
        self.flight = None       # the one commit on its way: (ticket, change)
        self.queue = []          # changes that wait for the flight
        self.ready = []          # calls that may have the turn
        self.waiting = {}        # call -> connections that wait for its outcome
        self.held = []           # asks that wait for the alarm or for a commit of the same number
        self.alarm = "none"      # none, asked, set
        self.draining = self.over = False

    def on(self, event, **f):
        if self.over:
            return [("unknown", f["conn"], f["call"])] if "conn" in f else []
        self.out = []
        getattr(self, "on_" + event)(**f)
        return self.out

    # The start of a life: every open call goes on from its row, asked for or not.
    def on_opened(self):
        self.alarm = "asked"
        self.out.append(("set_alarm",))
        for call, row in self.rows.items():
            if row["state"] == "waiting":
                self.out.append(("wake_at", call, row["due"], row["step"]))
            elif row["state"] == "open":
                self.ready.append(call)
        self.go_on()

    def on_ask(self, conn, call, input):
        if self.draining:
            self.out.append(("unknown", conn, call))
            return
        row = self.rows.get(call)
        if row:
            if row["input"] is not None and row["input"] != input:
                self.out.append(("reply", conn, call, None, "conflict"))
            elif row["state"] == "ended":
                self.out.append(("reply", conn, call, row["value"], row["fault"]))
            else:
                self.waiting.setdefault(call, []).append(conn)
            return
        self.held.append((conn, call, input))
        if self.alarm == "none":
            self.alarm = "asked"
            self.out.append(("set_alarm",))
        self.accept_held()

    def accept_held(self):
        """First the alarm, then the row. One accept per number; everybody else with this number looks again afterwards."""
        if self.alarm != "set":
            return
        coming = {c["call"] for c in self.queue + ([self.flight[1]] if self.flight else [])}
        for conn, call, input in self.held:
            if call not in coming and call not in self.rows:
                coming.add(call)
                self.change("accepted", call, 0, input=input)

    def on_alarm_set(self):
        if self.alarm == "asked":
            self.alarm = "set"
        self.accept_held()
        self.go_on()

    def change(self, kind, call, step, **f):
        self.queue.append(dict(f, kind=kind, call=call, step=step))
        self.send()

    def send(self):
        if not self.flight and self.queue:
            self.tickets += 1
            self.flight = (self.tickets, self.queue.pop(0))
            self.out.append(("commit",) + self.flight)

    def on_effect(self, call, run, op):
        if self.running != (call, run):
            return
        row = self.rows[call]
        self.change(op["kind"], call, row["step"] + 1, **{k: v for k, v in op.items() if k != "kind"})

    def on_committed(self, ticket, due=None):
        if not self.flight or self.flight[0] != ticket:
            return
        c, self.flight = self.flight[1], None
        call, kind = c["call"], c["kind"]
        if kind == "accepted":
            self.rows[call] = {"step": 0, "input": c["input"], "state": "open", "due": None, "value": None, "fault": None, "local": None}
            self.ready.append(call)
            again, self.held = [h for h in self.held if h[1] == call], [h for h in self.held if h[1] != call]
            for h in again:
                self.on_ask(*h)
        else:
            row = self.rows.setdefault(call, {"input": None, "due": None, "value": None, "fault": None, "local": None})
            row.update(step=c["step"], state={"saved": "open", "waiting": "waiting", "ended": "ended"}[kind])
            row["local"] = c.get("local")
            if kind == "ended":
                row.update(value=c.get("value"), fault=c.get("fault"))
            row["due"] = due
            if kind == "saved" and self.running and not self.draining:
                self.start(call)
            else:
                self.running = None if self.running and self.running[0] == call else self.running
            if kind == "waiting":
                self.out.append(("wake_at", call, due, c["step"]))
            if kind == "ended":
                self.tell(call, ("reply", call, c.get("value"), c.get("fault")))
                for h in [h for h in self.held if h[1] == call]:
                    self.held.remove(h)
                    self.on_ask(*h)
        self.go_on()

    def tell(self, call, what):
        for conn in self.waiting.pop(call, []):
            self.out.append((what[0], conn) + what[1:])

    def tell_all_unknown(self):
        for call in list(self.waiting):
            self.tell(call, ("unknown", call))
        for conn, call, _ in self.held:
            self.out.append(("unknown", conn, call))
        self.held = []

    def on_fenced(self, ticket):
        self.leave("gone")

    def on_unknown(self, ticket):
        """The commit may have happened and may still arrive. Forget everything and read the rows again under a new life."""
        if self.flight and self.flight[0] == ticket:
            self.leave("empty" if self.draining else "reopen")

    def leave(self, how):
        if self.running:
            self.out.append(("kill",) + self.running)
        self.tell_all_unknown()
        self.over = True
        self.out.append((how,))

    def on_due(self, call):
        row = self.rows.get(call)
        if row and row["state"] == "waiting" and not self.draining and call not in self.ready:
            self.ready.append(call)
            self.go_on()

    def on_cancel(self, conn, call):
        row = self.rows.get(call)
        if row and row["state"] == "ended":
            self.out.append(("reply", conn, call, row["value"], row["fault"]))
        elif self.draining or self.flight or self.queue or self.alarm != "set":
            self.out.append(("unknown", conn, call))
        else:
            if self.running and self.running[0] == call:
                self.out.append(("kill",) + self.running)
                self.running = None
            if call in self.ready:
                self.ready.remove(call)
            self.waiting.setdefault(call, []).append(conn)
            self.change("ended", call, row["step"] + 1 if row else 1, value=None, fault="cancelled")

    def start(self, call):
        self.runs += 1
        self.running = (call, self.runs)
        self.out.append(("run", call, self.runs, dict(self.rows[call])))

    def go_on(self):
        self.send()
        if self.draining:
            if not self.running and not self.flight and not self.queue:
                self.leave("empty")
            return
        if not self.running and self.ready:
            self.start(self.ready.pop(0))
        if (self.alarm == "set" and not self.running and not self.flight and not self.held
                and all(r["state"] == "ended" for r in self.rows.values())):
            self.alarm = "none"
            self.out.append(("drop_alarm",))

    def on_drain(self, limit):
        """Take nothing new. What waits is in its row already; what computes has until the next save or the cut."""
        self.draining = True
        self.tell_all_unknown()
        self.queue = [c for c in self.queue if self.running and c["call"] == self.running[0]]
        self.ready = []
        self.out.append(("cut_at", limit))
        self.go_on()

    def on_cut(self):
        saving = [c["call"] for c in self.queue + ([self.flight[1]] if self.flight else [])]
        if self.running and self.running[0] not in saving:
            self.out.append(("kill",) + self.running)
            self.running = None
        self.go_on()
