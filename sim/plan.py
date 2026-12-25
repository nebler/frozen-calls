"""When the repeating job of an actor has to fire, as a function of events: for a server that wakes its actors with one repeating job
on Rivet and keeps scheduled calls as rows. No input, output, clock or randomness. Proved apart from this in model/later (small times);
the runner's own functions are compared with this file by sim/plan_check.py.

    job = Job(usual, slow)
    actions = job.on(event, **fields)

Events:   opened                      a server has this actor. Nothing is known about its rows and its job
          wants(now)                  a call is to compute here, new or taken from its row
          over()                      it does not any more: it ended, or its row says all
          writing()                   a commit with a row for later is sent
          written(due, now)           it happened
          rest(now)                   the job has fired and nothing computes here
          later(nr, due, now)         the answer to `ask_later`: the earliest time of a row that waits for later, or None. A row counts as
                                      waiting until its call has saved something, so also when its time has come
          open(nr, any, now)          the answer to `ask_open`: is any row open, or due
          changed(good, now)          the answer to `set` or `remove`. Not good: nobody knows
Actions:  ("ask_later", nr, after)    one question to the table of calls. `after`: only rows that are due after this time, or None. While calls
                                      compute, a row that has begun and has not saved anything would hide the next one
          ("ask_open", nr)            the same. Always after `ask_later`: a row goes from "waits" to "open", never back
          ("set", ms)                 the job fires after this time, and then again and again. The time counts from now
          ("remove",)                 no job
          ("compute",)                the calls that wait for the job may compute
          ("sleep",)                  the job is right, and nothing is to do here

All times in ns, periods in ms."""
LEAST = 5000  # the shortest period that Rivet takes


def period(due, now, longest):
    """Until `due`, rounded up to a ms: a job that fires just before it would find nothing to do."""
    ms = max(0, due - now + 999_999) // 1_000_000
    return longest if ms > longest else max(ms, LEAST)


def beat(earliest, up, now, usual):
    """While a call is open, and at a start. Another period counts from the moment it is set. So the job may not simply get its usual one:
    that would push it past a call that is due sooner. `up`: what is due has started here already."""
    return usual if earliest is None or up and earliest <= now else period(earliest, now, usual)


class Job:
    def __init__(self, usual, slow):
        self.usual, self.slow = usual, slow
        self.earliest = None   # when the first row for later is due, as far as this server knows
        self.written = 0       # counts what this server writes about such rows
        self.asked = None      # the question on its way: its number, and what it is for
        self.stamp = 0         # `written` when it was asked
        self.numbers = 0
        self.computing = 0
        self.job = "unknown"   # unknown, usual, slow, gone
        self.up = False        # the start is over
        self.changing = None   # the one change on its way: what the job is then
        self.next = None       # what to change to afterwards. The period is computed only then

    def on(self, event, **f):
        self.out = []
        getattr(self, "on_" + event)(**f)
        return self.out

    def ask(self, what, why, now):
        self.numbers += 1
        self.stamp, self.asked = self.written, (self.numbers, why)
        self.out.append((what, self.numbers) + ((now if why == "beat" else None,) if what == "ask_later" else ()))

    def look(self, why, now):
        if self.asked:  # the answer on its way is from before this: ask again when it is there
            self.written, self.asked = self.written + 1, (self.asked[0], "beat" if self.asked[1] == "rest" else self.asked[1])
        else:
            self.ask("ask_later", why, now)

    def change(self, to, now):
        """One at a time: Rivet gives two changes on their way together no order, so the older one could win."""
        if self.changing:
            self.next = to
            return
        self.changing = to
        if to == "gone":
            self.out.append(("remove",))
        elif to == "slow":
            self.out.append(("set", period(self.earliest, now, self.slow)))
        else:
            self.out.append(("set", beat(self.earliest, self.up, now, self.usual)))

    def passed(self, now):
        """The first row for later has become due. Which one is next only the table knows: so far this server knew the first."""
        return self.earliest is not None and self.earliest <= now

    def nearer(self, now):
        if self.up and beat(self.earliest, True, now, self.usual) < self.usual:
            self.change("usual", now)

    def on_opened(self):
        """First the rows, then the job. The other way round the job could be pushed past a row that is due sooner."""
        self.ask("ask_later", "start", None)

    def on_wants(self, now):
        self.computing += 1
        if self.job == "usual" and not self.changing:
            self.out.append(("compute",))
        elif self.up:
            self.change("usual", now)
        if self.up and self.passed(now):
            self.look("beat", now)

    def on_over(self):
        self.computing -= 1

    def on_writing(self):
        self.written += 1

    def on_written(self, due, now):
        """Counted at the commit's sending and at its answer: a question asked between the two may have seen the row or not."""
        self.written += 1
        if self.up and self.passed(now):
            self.look("beat", now)
        if self.earliest is None or due < self.earliest:
            self.earliest = due
            self.nearer(now)

    def on_rest(self, now):
        if self.up and not self.computing and not self.changing and not self.asked:
            self.ask("ask_later", "rest", now)

    def on_later(self, nr, due, now):
        if not self.asked or self.asked[0] != nr:
            return
        why, self.asked = self.asked[1], None
        if self.stamp != self.written:  # a row was written since: this answer may not know it
            return self.ask("ask_later", "beat" if self.computing and why == "rest" else why, now)
        self.earliest = due
        if why == "start":
            self.change("usual", now)
        elif why == "beat" or self.computing or self.changing:
            self.nearer(now)  # to rest is for the next beat
        elif due is None:
            self.ask("ask_open", why, now)
        else:
            self.change("slow", now)

    def on_open(self, nr, any, now):
        if self.asked and self.asked[0] == nr:
            self.asked = None
            if self.stamp != self.written:
                self.ask("ask_later", "beat", now)
            elif not any and not self.computing and not self.changing:
                self.change("gone", now)

    def on_changed(self, good, now):
        self.job, self.changing = self.changing if good else "unknown", None
        self.up |= good
        if self.next or not good or self.computing and self.job != "usual":
            self.next = None
            if self.computing or not self.up or self.job == "usual":
                self.change("usual", now)
            else:
                self.look("rest", now)
        elif self.computing:
            self.out.append(("compute",))
        elif self.job != "usual" and not self.asked:
            self.out.append(("sleep",))
