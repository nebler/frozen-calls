"""What runner/server.c of today decides, in the interface of INTERFACE.md. For comparing the simulator with the real engine
(sim/as_lab.py), not as an example: it has the known gaps that the reference in decisions.py closes.

- No accept is saved: the first save makes the row. No number is looked up.
- All calls of an actor go on at the same time, and after a start all of them go on from their rows.
- The caller hears the answer before the end is saved.
- An error at a commit is told to the program as "your step failed", whatever became of the commit."""
from decisions import apply


class Actor:
    def __init__(self, life, me, rows):
        self.life, self.me, self.rows, self.conns, self.flights = life, me, rows, {}, {}
        self.runs = self.tickets = 0

    def on(self, event, **f):
        self.out = []
        getattr(self, "on_" + event, lambda **f: None)(**f)
        return self.out

    def on_opened(self):
        for call, row in self.rows.items():
            if row["state"] == "waiting":
                self.out.append(("wake_at", call, row["due"], row["step"]))
            elif row["state"] == "open":
                self.run(call)

    def on_ask(self, conn, call, input, parent=None):
        self.conns[call] = conn
        self.rows[call] = {"step": 0, "input": input, "state": "open", "due": None, "payload": None, "reply": None, "child": None}
        self.run(call)

    def run(self, call):
        self.runs += 1
        self.out.append(("run", call, self.runs, dict(self.rows[call])))

    def commit(self, call, kind, **f):
        self.tickets += 1
        c = self.flights[self.tickets] = dict(f, kind=kind, call=call, step=self.rows[call]["step"] + 1)
        self.out.append(("commit", self.tickets, c))

    def on_effect(self, call, run, op):
        if op["kind"] == "ended":
            self.reply(call, op.get("value"), op.get("fault"))
        self.commit(call, op["kind"], **{k: v for k, v in op.items() if k != "kind"})

    def reply(self, call, value, fault):
        if call in self.conns:
            self.out.append(("reply", self.conns.pop(call), call, value, fault))

    def on_committed(self, ticket, due=None):
        c = self.flights.pop(ticket)
        apply(self.rows[c["call"]], c, due)
        if c["kind"] == "saved":
            self.run(c["call"])
        elif c["kind"] == "waiting":
            self.out.append(("wake_at", c["call"], due, c["step"]))

    def on_unknown(self, ticket):
        c = self.flights.pop(ticket)
        if c["kind"] == "saved":
            self.reply(c["call"], None, "the step could not be saved")
            self.commit(c["call"], "ended", fault="the step could not be saved")
        elif c["kind"] == "waiting":  # not looked at: the call waits anyway
            self.out.append(("wake_at", c["call"], c["due"] if "due" in c else 0, c["step"]))

    on_fenced = on_unknown

    def on_due(self, call, step):
        self.rows[call].update(state="open", step=step)
        self.run(call)
