"""What a server decides for one actor, as a function of events. No input, output, clock or randomness.

This is the reference for the rules proved in model/table and model/handover. The simulator only knows this interface, so the
decision functions of the real runner can take its place:

    actor = Actor(life, me, rows)
    actions = actor.on(event, **fields)

INTERFACE.md describes every event, action and row field exactly.

Events:   opened; ask(conn, call, input, parent); alarm_set; effect(call, run, op); committed(ticket, due, later); fenced(ticket);
          unknown(ticket); due(call, step); answer(call, child, value, fault); thanks(call); needed(call, child, to); forget(call); image_back(call);
          sent(call, effect); planned(call, row); converted(call, step, payload); kept(ticket);
          cancel(conn, call); again(conn, call, successor); drain(limit); cut; rest(now);
          left(conn, call)
Actions:  ("commit", ticket, change)     send one transaction: checks life and place, writes, moves the place
          ("run", call, run, row)        let the call compute from its saved place until its next request
          ("kill", call, run)            throw the computing away
          ("reply", conn, call, value, fault)   the kept outcome, "conflict", "refused", "gone" or "busy"
          ("unknown", conn, call)        "I don't know, or I am moving: ask again with this number"
          ("wake_at", call, due, step)   tell me `due` at this wall time
          ("forget_at", call)            tell me `forget` when the outcome has been kept long enough
          ("request", call, child, to, input)   send this saved request to another actor, again and again
          ("request_done", child)        stop sending it
          ("send", call, effect, how, to, input)   send this saved outward request; say `sent` until `send_done`
          ("send_done", effect)          stop that
          ("thanks", child, to)          its reply is saved here: the other actor may forget it
          ("ask_needed", call, parent)   does the call `parent` still need this old answer?
          ("refuse_row", call)           report a damaged row
          ("set_alarm",) ("drop_alarm",) the alarm outside the actor's storage: always keep this actor on a server
          ("alarm_at", due)              the same alarm, but only from this wall time on
          ("asleep",)                    that alarm is set and nothing else is to do: give the actor back
          ("cut_at", limit)              tell me `cut` after this time
          ("reopen",)                    start a new life of this actor here, if this life is still the newest
          ("gone",)                      another life exists: stop acting
          ("empty",)                     nothing of this actor is left here
"""

OVER = ("ended", "forgotten")
SLEEPS = True  # understands `rest` and `left`, so its actors may sleep
AGAIN = True   # understands `again`
TAKES = True   # understands `converted`, so a newer image can take a call over
CLEANS = True  # asks with `ask_needed`, so no answer is kept for ever


class Actor:
    most = 1000  # open calls of one actor. Whoever comes then is turned away before anything is saved

    def __init__(self, life, me, rows):
        self.life, self.me, self.rows = life, me, rows
        self.running = None      # the call that has the turn, and its run number
        self.runs = self.tickets = 0
        self.flight = None       # the one commit on its way: (ticket, change)
        self.queue = []          # changes that wait for the flight
        self.ready = []          # calls that may have the turn
        self.waiting = {}        # call -> connections that wait for its outcome
        self.held = []           # asks that wait for the alarm or for a commit of the same number
        self.asked = set()       # requests that the server repeats now
        self.alarm = "none"      # none, asked, set
        self.draining = self.over = self.resting = False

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
            if row["state"] == "damaged":
                self.out.append(("refuse_row", call))
                if self.mine(row):
                    self.change("ended", call, row["step"] + 1, value=None, fault="damaged")
            elif self.mine(row):
                self.take_up(call, row)
        self.go_on()

    def mine(self, row):
        """A copy of an actor stands still for what it inherited. The namespace counts too: a forked one keeps the IDs."""
        return row["of"] == self.me

    def take_up(self, call, row):
        if row["state"] == "ended":
            self.out.append(("forget_at", call))
        elif not row["runnable"]:
            pass  # the image of its build is gone: it stays, is listed, and keeps the alarm. It asks nobody either
        elif row["state"] == "asking":
            self.ask_child(call, row)
            if row["due"] is not None:
                self.out.append(("wake_at", call, row["due"], row["step"]))
        elif row["state"] == "sending":
            self.send_out(call, row)
        elif row["state"] in ("waiting", "later"):
            self.out.append(("wake_at", call, row["due"], row["step"]))
        elif row["state"] == "open":
            self.ready.append(call)

    def send_out(self, call, row):
        """A request to somebody outside: the saved number, receiver and content. Once in each life; the server repeats it if somebody
        confirms it. Another life may have sent it before, and nobody can know: so it goes out again under the same number."""
        s = row["sends"]
        if s["effect"] not in self.asked:
            self.asked.add(s["effect"])
            self.out.append(("send", call, s["effect"], s["how"], s["to"], s["input"]))

    def on_planned(self, call, row):
        """For a server that keeps the rows of scheduled calls to itself until they are due (INTERFACE.md, "A server that works from the
        rows"). Nothing is saved for this: until the first save of the call the row waits for later, and another life reads it again."""
        if self.draining or call in self.rows:
            return
        self.rows[call] = row
        self.stay()
        if self.alarm == "none":
            self.alarm = "asked"
            self.out.append(("set_alarm",))
        if row["state"] == "damaged":
            self.out.append(("refuse_row", call))
            self.change("ended", call, row["step"] + 1, value=None, fault="damaged")
        else:
            self.take_up(call, row)
        self.go_on()

    def ask_child(self, call, row):
        """Once in each life: the server repeats it."""
        child = row["child"]
        if child["call"] not in self.asked:
            self.asked.add(child["call"])
            self.out.append(("request", call, child["call"], child["to"], child["input"]))

    def on_image_back(self, call):
        row = self.rows.get(call)
        if row and not row["runnable"]:
            row["runnable"] = True
            if row["state"] not in OVER + ("damaged",) and self.mine(row) and not self.draining and not self.busy(call):
                self.take_up(call, row)
                self.go_on()

    def on_converted(self, call, step, payload):
        """The newest image has made a frame of its own from the saved one. Taking over is one more step of the same call: its number,
        its open request, its wait and its caller's connection stay. What moved on meanwhile, or computes, is left alone."""
        row = self.rows.get(call)
        if (row and row["step"] == step and row["state"] in ("open", "waiting", "asking", "sending") and self.mine(row) and not self.draining
                and not self.busy(call) and not self.computes(call)):
            if call in self.ready:
                self.ready.remove(call)
            self.change("taken_over", call, step + 1, payload=payload)

    def on_kept(self, ticket):
        """The transaction refused the takeover and changed nothing: the actor's tables or the image do not allow it."""
        if self.flight and self.flight[0] == ticket:
            call, self.flight = self.flight[1]["call"], None
            self.resume(call)
            self.go_on()

    def resume(self, call):
        """After a takeover, or its refusal. What came for the call while the commit was on its way was dropped, so ask for its time again."""
        row = self.rows[call]
        if self.draining or not row["runnable"]:
            return
        if row["state"] == "open":
            self.ready.append(call)
            return
        if row["state"] == "asking":  # its request has not gone out if its image came only now, or not at all
            self.ask_child(call, row)
        if row["state"] == "sending":
            self.send_out(call, row)
        if row["due"] is not None:
            self.out.append(("wake_at", call, row["due"], row["step"]))

    def on_ask(self, conn, call, input, parent=None):
        if self.draining:
            self.out.append(("unknown", conn, call))
            return
        self.stay()
        row = self.rows.get(call)
        if row:
            if not self.mine(row):
                self.out.append(("reply", conn, call, None, "refused"))
            elif row["input"] is not None and row["input"] != input:
                self.out.append(("reply", conn, call, None, "conflict"))
            elif row["state"] == "ended":
                self.out.append(("reply", conn, call, row["value"], row["fault"]))
            elif row["state"] == "forgotten":
                self.out.append(("reply", conn, call, None, "gone"))
            elif conn not in self.waiting.setdefault(call, []):
                self.waiting[call].append(conn)
            return
        if self.full(call, parent):
            self.out.append(("unknown", conn, call) if parent else ("reply", conn, call, None, "busy"))
            return
        self.held.append((conn, call, input, parent))
        if self.alarm == "none":
            self.alarm = "asked"
            self.out.append(("set_alarm",))
        self.accept_held()

    def full(self, call, parent):
        """Requests of other actors get twice the room: their callers were accepted already, and one of them may be a call of
        ours that waits for this answer. They never hear "busy", which they would record; they just ask again."""
        coming = {h[1] for h in self.held}
        if call in coming:
            return False
        mine = sum(r["state"] not in OVER + ("later",) and self.mine(r) for r in self.rows.values()) if len(self.rows) + len(coming) >= self.most else 0
        return mine + len(coming) >= self.most * (2 if parent else 1)

    def accept_held(self):
        """First the alarm, then the row. One accept per number; everybody else with this number looks again afterwards."""
        if self.alarm != "set":
            return
        coming = {c["call"] for c in self.queue + ([self.flight[1]] if self.flight else [])}
        for conn, call, input, parent in self.held:
            if call not in coming and call not in self.rows:
                coming.add(call)
                self.change("accepted", call, 0, input=input, parent=parent)

    # An actor whose calls all wait needs no server until the first of them is due.
    def on_rest(self, now):
        mine = [r for r in self.rows.values() if self.mine(r) and r["state"] not in OVER]
        if self.alarm == "set" and self.idle() and mine and all(r["state"] in ("waiting", "later") and r["runnable"] and r["due"] > now for r in mine):
            self.alarm, self.resting = "asked", True
            self.out.append(("alarm_at", min(r["due"] for r in mine)))

    def on_left(self, conn, call):
        """Nobody waits on this connection any more. The call goes on."""
        if conn in self.waiting.get(call, []):
            self.waiting[call].remove(conn)

    def idle(self):
        return not (self.running or self.flight or self.queue or self.ready or self.held or self.draining or any(self.waiting.values()))

    def stay(self):
        if self.resting:
            self.alarm, self.resting = "asked", False
            self.out.append(("set_alarm",))

    def on_alarm_set(self):
        if self.resting:
            if self.idle():
                return self.leave("asleep")
            self.stay()
            return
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

    def on_committed(self, ticket, due=None, later=None):
        if not self.flight or self.flight[0] != ticket:
            return
        c, self.flight = self.flight[1], None
        call, kind = c["call"], c["kind"]
        if kind == "accepted":
            self.rows[call] = self.new_row(c["input"], c["parent"])
            self.ready.append(call)
            again, self.held = [h for h in self.held if h[1] == call], [h for h in self.held if h[1] != call]
            for h in again:
                self.on_ask(*h)
        else:
            row = self.rows.setdefault(call, self.new_row(None, None))
            before, sent = row["child"], row["sends"]
            apply(row, c, due)
            if kind == "taken_over":
                self.resume(call)
            elif before:
                self.out.append(("request_done", before["call"]))
            elif sent:
                self.out.append(("send_done", sent["effect"]))
            if c.get("later"):  # the row of a scheduled call was made in the same commit
                self.rows[c["later"]["call"]] = dict(self.new_row(c["later"]["input"], None), state="later", due=later)
                self.out.append(("wake_at", c["later"]["call"], later, 0))
            if kind == "saved" and self.running and not self.draining:
                self.start(call)
            else:
                self.running = None if self.running and self.running[0] == call else self.running
            if kind == "waiting":
                self.out.append(("wake_at", call, due, c["step"]))
            if kind == "outgoing":
                self.ask_child(call, row)
                if due is not None:
                    self.out.append(("wake_at", call, due, c["step"]))
            if kind == "effect":
                self.send_out(call, row)
            if kind == "incoming":
                self.out.append(("thanks", before["call"], before["to"]))
            if kind in ("incoming", "effect_done", "begun") and row["runnable"]:
                self.ready.append(call)
            if kind == "ended":
                self.out.append(("forget_at", call))
                self.tell(call, ("reply", call, c.get("value"), c.get("fault")))
                if c.get("successor"):
                    self.rows[c["successor"]] = self.new_row(row["input"], None)
                    self.ready.append(c["successor"])
                for h in [h for h in self.held if h[1] == call]:
                    self.held.remove(h)
                    self.on_ask(*h)
        self.go_on()

    def new_row(self, input, parent):
        return {"step": 0, "input": input, "parent": parent, "state": "open", "due": None, "value": None, "fault": None, "payload": None,
                "reply": None, "child": None, "sends": None, "of": self.me, "runnable": True}

    def computes(self, call):
        return bool(self.running) and self.running[0] == call

    def busy(self, call):
        return any(c["call"] == call for c in self.queue + ([self.flight[1]] if self.flight else []))

    def on_answer(self, call, child, value, fault):
        """The reply to a request. It counts once it is saved; a second one finds the call past this place."""
        row = self.rows.get(call)
        if row and row["state"] == "asking" and row["child"]["call"] == child and not self.draining and not self.busy(call):
            self.change("incoming", call, row["step"] + 1, child=child, value=value, fault=fault)

    def on_sent(self, call, effect):
        """A broadcast was handed over, or the receiver of a request has confirmed it. Only now is it over, and only once that is saved."""
        row = self.rows.get(call)
        if row and row["state"] == "sending" and row["sends"]["effect"] == effect and not self.draining and not self.busy(call):
            self.change("effect_done", call, row["step"] + 1, effect=effect)

    def on_thanks(self, call):
        self.forget(call)

    def on_forget(self, call):
        """An answer for another actor goes only after its thanks. That was said once and can be lost, or came before the answer: so ask."""
        row = self.rows.get(call)
        if row and row["state"] == "ended" and row["parent"] and self.mine(row):
            if not self.draining:
                self.out.append(("ask_needed", call, row["parent"]))
                self.out.append(("forget_at", call))
        else:
            self.forget(call)

    def on_needed(self, call, child, to):
        """Only a call that is over needs no answers any more. That it does not wait for this one says nothing: another server may have
        this actor by now, and its row may be further than what is in memory here."""
        row = self.rows.get(call)
        if row and row["state"] in OVER and self.mine(row):
            self.out.append(("thanks", child, to))

    def forget(self, call):
        """Drops the answer and keeps the number. For a request from another actor only after its thanks."""
        row = self.rows.get(call)
        if row and row["state"] == "ended" and self.mine(row) and not self.draining and not self.busy(call):
            self.change("forgotten", call, row["step"] + 1)

    def tell(self, call, what):
        for conn in self.waiting.pop(call, []):
            self.out.append((what[0], conn) + what[1:])

    def tell_all_unknown(self):
        for call in list(self.waiting):
            self.tell(call, ("unknown", call))
        for conn, call, _, _ in self.held:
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

    def on_due(self, call, step):
        row = self.rows.get(call)
        if row and row["step"] != step:
            return  # the time of an earlier wait
        if row and row["state"] == "asking" and row["due"] is not None:  # the deadline: the asker records its own outcome
            if not self.draining and not self.busy(call):
                self.change("incoming", call, row["step"] + 1, child=row["child"]["call"], value=None, fault="deadline")
        elif self.busy(call):
            return  # somebody cancels it: that commit is on its way. If it fails, this life is over, and the next one asks for the time again
        elif row and row["state"] == "later" and row["runnable"] and not self.draining:
            self.stay()
            self.change("begun", call, 0, input=row["input"])  # from here on it is a call like any other
        elif row and row["state"] == "waiting" and row["runnable"] and not self.draining and call not in self.ready and not self.computes(call):
            self.stay()
            self.ready.append(call)
            self.go_on()

    def on_again(self, conn, call, successor):
        """Ends the call and starts its successor, in one commit. A repeat finds the outcome and starts nothing."""
        if call not in self.rows or successor in self.rows and self.rows[call]["state"] not in OVER:
            self.out.append(("unknown", conn, call))
        else:
            self.on_cancel(conn, call, successor)

    def on_cancel(self, conn, call, successor=None):
        row = self.rows.get(call)
        if row and row["state"] == "ended":
            self.out.append(("reply", conn, call, row["value"], row["fault"]))
        elif row and row["state"] == "forgotten":
            self.out.append(("reply", conn, call, None, "gone"))
        elif row and (row["state"] == "damaged" or not self.mine(row)):
            self.out.append(("unknown", conn, call))
        elif self.draining or self.flight or self.queue or self.alarm != "set":
            self.out.append(("unknown", conn, call))
        else:
            if self.running and self.running[0] == call:
                self.out.append(("kill",) + self.running)
                self.running = None
            if call in self.ready:
                self.ready.remove(call)
            self.waiting.setdefault(call, []).append(conn)
            self.change("ended", call, row["step"] + 1 if row else 1, value=None, fault="cancelled", **({"successor": successor} if successor else {}))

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
                and all(r["state"] in OVER or not self.mine(r) for r in self.rows.values())):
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


STATES = {"saved": "open", "waiting": "waiting", "outgoing": "asking", "incoming": "open", "ended": "ended", "forgotten": "forgotten",
          "effect": "sending", "effect_done": "open", "begun": "open"}


def apply(row, c, due=None):
    """What a commit makes of its row. The storage and the memory of the server use the same rule."""
    if c["kind"] == "taken_over":  # the wait, the request and the reply stay as they are
        row.update(step=c["step"], payload=c["payload"], runnable=True)
        return
    row.update(step=c["step"], state=STATES[c["kind"]], due=due, child=None, reply=None, sends=None)
    if "payload" in c:
        row["payload"] = c["payload"]
    if c["kind"] == "outgoing":
        row["child"] = {"call": c["child"], "to": c["to"], "input": c["input"]}
    elif c["kind"] == "effect":
        row["sends"] = {k: c[k] for k in ("effect", "how", "to", "input")}
    elif c["kind"] == "incoming":
        row["reply"] = [c["value"], c["fault"]]
    elif c["kind"] in OVER:
        row.update(value=c.get("value"), fault=c.get("fault"), payload=None)
