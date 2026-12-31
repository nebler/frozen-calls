#!/usr/bin/env python3
"""The stop-at-every-moment test with callers that give each call a number of their own.

usage: run.py [MODE]...        all modes without an argument; exit code 1 if any story goes wrong or cannot be judged
  again    the server is stopped at every moment; after the restart everybody sends the same numbers again, and once more at the end
  stops    the same with a second stop at every moment of the restart (STEP=n: only every n-th of them)
  repeat   no stop; at every moment one number is sent a second time
  other    at every moment one number is sent with another input; then the server is stopped and it is sent once more
  twins    two callers send one number at once; the server is stopped at every moment
  fetch    stopped at every moment; after that nobody sends again: one caller waits for the answer, others look without waiting
  fails    calls that fail after a write (a bug, an error of the author, too much computing), stopped at every moment
  kept     answers are kept for 7 days, and the number is refused after that, at every moment of the restart that forgets
  lost     the reply to every commit is lost or the commit is refused, with the database open or closed after that
  nobody   stopped at every moment, and nobody visits the actor after the restart
  told     stopped at every moment: whatever a caller has heard is in the database at that moment (the other modes check this too)
  copy     stopped at every moment, then the database is opened as another actor or in another namespace, as a fork does
  damaged  stopped at every moment, then one bit of a saved call is changed
  unknown  stopped at every moment, then a saved call becomes one of a kind that this server does not know (its state, its seal, the
           form of its place), as a newer server leaves it: it stays byte for byte, and the actor's other calls go on
  hidden   one value of a row is damaged so that a query might not find it, or the write that ends it might not: an open call, or one that is
           planned, before a start or while the server is awake. It ends as damaged, holds nobody up, and the job goes
  back     stopped at every moment, then an older server (OLDER=file, build/bin/calls-older) has the actor for a minute, and then this one
           again: no sealed row and no planned call is changed by the older one, and every call ends
  fenced   at every moment something else in the same database starts a new life, or changes a saved call: the server that still runs writes nothing over it. This is not two servers on Rivet, see calls/README.md
  clock    a call measures its own wait with the clock that only goes forward, stopped at every moment
  wall     the machine under the computers fails, once, some times or always, at every run of a computer: no call ends because of that
  sleeps   Rivet puts the actor to sleep at every moment, and nobody visits it after that: the job stays if anything is open
  watched  the server is stopped at every moment and the engine never heard of its job: the pool's watcher (played by the stand-in)
           visits the actor, and every accepted call ends. The watcher loses requests and answers, or does not take actors yet
  leaves   the server is told to stop at every moment: the actor goes in order, soon, and its calls go on elsewhere
  large    inputs just below, at and above the most that fits, up to far more than Rivet lets through by itself: each gets a final answer
  planned  a call plans others for later in its own write: they start once and in time, also after a stop at every moment, with nobody there
  later    the program itself plans calls (FROZEN_PLANS): the server's own planning and its repeating job (runner/plan.c, runner/dispatch.c)
           with this table. By calls with a number and without; stopped at every moment, lost commits, a sleeping or leaving actor
  sealed   with FROZEN_KEY every row of the table has a seal. A server without the right key leaves all rows as they are, and the call goes on when
           the key is back; changing the key and switching it on lose no call; a row that is changed, or put in another's place, is not continued
  plain    saved calls without a number (DURABLE=1), stopped at every moment, and nobody visits the actor after the restart
  build    stopped at every moment, then a server with another build of the program gets the database before the right one
  frames   calls that offer frames (docs/frames.md), stopped twice; the later servers want frames or not. Needs probe.elf, which
           tests/everypoint/build.sh makes
  events   an event is saved with a number before it is sent (FROZEN_EFFECTS): stopped at every moment, and with every commit in doubt, it
           is sent again with the same number and the same bytes, or not at all. Without the setting it has no number
  cancel   somebody ends a call by its number, at every moment: before it comes, while it computes, waits, or commits, and when it is over. With
           a stop at every moment, and every commit in doubt, everybody hears one outcome, and a call that was cancelled does nothing more
  refused  a write that the database refuses at its commit (a child without a parent, DEFERRABLE INITIALLY DEFERRED): the program hears it at
           once, and once. If it ends the call, that is the outcome under its number; other calls go on, and the actor does not stop. Stopped
           at every moment and once more in the restart, every commit in doubt, cancelled at every moment
  numbers  a call number that is no text in UTF-8, at every moment: refused, and nobody else notices
  full     Rivet's queue is full for a second, from every moment on: running, stopped, leaving, cancelled; nobody may notice
  crowd    many wait for one long call or fetch answers at once: others get in, a cancel too, nobody waits longer than an action may take
  inputs   ten large inputs at once, where the calls of an actor may hold no more than about four of them (FROZEN_ACTOR_BYTES): the others are
           refused before anything is written, can still ask and cancel, and get in later. Stopped at every moment, leaving, lost commits
  busy     the same with a storage that asks for a pause, also inside a transaction; and a look at the due planned calls that fails
  joined   FROZEN_JOIN_WAIT=1 (docs/join-wait-numbered.md): a wait right after a write is in the commit of that write. Fewer commits, and
           else nothing changes: stopped at every moment and once more in the restart, every commit in doubt, cancelled at every moment, a
           row that is too large, servers with and without the setting and an older one (OLDER) in turn, and commits that take long
  deploys  stopped at every moment, then servers of another build go on with the calls, each on its own image from the store
           (FROZEN_IMAGES): it is there, or arrives late, or the second server is stopped too and the first build comes back. A saved
           place that names another program, or is damaged, ends its call, also when the image comes late
SERVER=file is the program (build/bin/calls), KEEP=folder keeps the histories of the stories that go wrong, TODAY=1 lets a
server without call numbers save its calls. SHARD=i/n does a part of every mode, JOBS=n stories at once (4), SHOW=n stories to print (2). TURNS=1 also judges that no two calls are open at once (turns.sh)."""
import collections, hashlib, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.environ.get("CHECKER", ROOT + "/history")]
import check, history
sys.path.insert(1, ROOT + "/tests/seal")
import seal as sealing  # docs/seal.md in Python, without the server's code

SERVER = os.environ.get("SERVER", ROOT + "/build/bin/calls"); IMAGE = os.environ.get("IMAGE", ROOT + "/build/images/calls.elf"); GUEST = ROOT + "/build/images/probe.elf"
START = 1_800_000_000_000_000_000; DAY = 86_400_000_000_000; WAIT = 150_000_000
STEP = int(os.environ.get("STEP", 9)); SHARD = [int(x) for x in os.environ.get("SHARD", "0/1").split("/")]


def cbor(v):
    def head(kind, n): return bytes([kind << 5 | n]) if n < 24 else bytes([kind << 5 | 24, n]) if n < 256 else bytes([kind << 5 | 25]) + n.to_bytes(2, "big") if n < 1 << 16 else bytes([kind << 5 | 26]) + n.to_bytes(4, "big")
    if isinstance(v, int): return head(0, v)
    if isinstance(v, str): return head(3, len(v)) + v.encode()
    return head(5, len(v)) + b"".join(cbor(k) + cbor(x) for k, x in v.items())


def word(fault): return next((w for w in ("damaged", "deadline", "cancelled") if (fault or "").startswith("call." + w)), fault)  # the reason as the shared history names it
def short(b): return hashlib.sha256(b).hexdigest()[:16]


KEY = "5ec4e7" * 10 + "5ec4," + "0ddba11" * 9 + "0"  # two keys: the first seals, the second is still accepted


class Ask:
    """One call as its caller sees it: a number, an action and an input."""
    def __init__(self, number, action, text, **more):
        self.number, self.action, self.input = number, action, dict(dict(text=text, wait_ms=150), **more)

    def other(self): return Ask(self.number, self.action, self.input["text"] + "x", **{k: v for k, v in self.input.items() if k not in ("text", "wait_ms")})


ORDERS = [Ask("n-a", "order", "a"), Ask("n-b", "tour", "b"), Ask("n-c", "order", "c")]
LONG = [Ask("n-a", "order", "a", wait_ms=70_000), Ask("n-b", "tour", "b", wait_ms=70_000)]  # longer than the repeating job's 60 s: it fires while the call waits
LONGER = [Ask(a.number, a.action, a.input["text"], wait_ms=200_000) for a in LONG]  # it fires while the call waits in the second server too, where no caller waits for an answer
def job(number, text, after, how): return Ask(number, "work", text, after=after, how=how)


def in_log(number): return hashlib.sha256(number.encode(errors="surrogateescape")).hexdigest()[:12]  # how the server's log names a call


class Story:
    """One actor, one database, and one process of the server after another."""
    def __init__(self, folder, actor="waiter"):
        self.image = IMAGE; self.f, self.actor, self.lines, self.clock, self.servers, self.tries, self.log, self.jobs, self.wrong = folder, actor, [], START, 0, collections.Counter(), {}, 0, []; self.refused = []

    def attempt(self, ask): self.tries[ask.number] += 1; return self.tries[ask.number]

    def send(self, ask, when=0, kind="send", numbered=True):
        return "\t".join(map(str, (when, kind, ask.number, self.attempt(ask), ask.action, cbor(ask.input).hex(), ask.number if numbered else "-")))

    def run(self, requests, kill=0, **env):
        """Returns True if the server was stopped at moment `kill`. Everything it wrote is added to the history."""
        self.servers += 1; name = f"s{self.servers}"; hist = f"{self.f}/{name}.hist"; script = f"{self.f}/{name}.script"
        with open(script, "w", errors="surrogateescape") as o: o.write("".join(r + "\n" for r in requests))
        for p in (hist, self.f + "/log"): open(p, "w").close()
        e = dict(os.environ, DB=self.f + "/db", LOG=self.f + "/log", KILL=str(kill), SCRIPT=script, HIST=hist, SERVER=name, CLOCK=str(self.clock), UPTIME=str(10**6 // self.servers ** 2), ACTOR=self.actor, MALLOC_PERTURB_="1", **{k: str(v) for k, v in dict(dict(FROZEN_KEY=KEY), **env).items() if v is not None})
        # Every server is another machine: its clock that only goes forward has started later than the one before.
        if "DURABLE" not in env: e.pop("DURABLE", None)
        for name_ in [k for k, v in env.items() if v is None]: e.pop(name_, None)
        if os.environ.get("TODAY"): e["DURABLE"] = "1"
        p = subprocess.run([self.server, self.image], env=e, capture_output=True, text=True, timeout=120)
        if p.returncode not in (0, 137): raise RuntimeError(f"exit {p.returncode} {p.stderr[-600:]}")
        self.stderr = p.stderr; stopped = p.returncode == 137
        new = [json.loads(l) for l in open(hist)]
        self.log = dict(l.split(" ", 1) for l in open(self.f + "/log").read().splitlines() if " " in l)
        text = open(self.f + "/log").read(); self.ticks = text.count("tick\n")
        if "stuck" in text: self.wrong.append("a caller never got an answer, or a job was never removed")
        self.clock = max([self.clock] + [l["wall_ns"] for l in new]) + 1_000_000_000
        woke = next((i for i, l in enumerate(new) if l["event"] == "woke"), -1)
        db = sqlite3.connect(self.f + "/db"); has = db.execute("SELECT 1 FROM sqlite_master WHERE name = '_calls'").fetchall(); numbers = {str(n) for n, in db.execute("SELECT CAST(number AS TEXT) FROM _calls")} if has else set(); db.close()
        numbers |= {l["call"] for l in self.lines + new if l.get("call")}; marks = {in_log(n): n for n in numbers}
        if self.server != OLDER and any(l.split("saved call ", 1)[1].split()[0] in numbers for l in self.stderr.splitlines() if "one: " in l and "saved call " in l): self.wrong.append("the log shows the number of a call")
        for l in self.stderr.splitlines():  # the server names each saved call that it cannot continue
            if l.startswith("one: saved call ") and " refused: " in l:
                call, why = l[16:].split(" refused: ", 1); call = marks.get(call, call); self.refused.append((call, why))
                if why.startswith("damaged"): new.insert(woke + 1, dict(writer="server", event="refused_row", server=name, call=call, life=new[woke]["life"], wall_ns=new[woke]["wall_ns"], fault="damaged"))
        left = re.search(r"one: ended;.*?(?:, (\d+) actors counted wrong, (\d+) copies left)?$", self.stderr, re.M)
        if not stopped and left and (left[2] or "0" * (self.server != SERVER)) != "0" and "a copy of a call was never freed" not in self.wrong: self.wrong.append("a copy of a call was never freed")  # runner/ahead.h: every call has ended or left by then
        if left and left[1] not in (None, "0"): self.wrong.append("what an actor holds is not 0 at its end")  # a->bytes, for FROZEN_ACTOR_BYTES
        self.lines += new; self.end(name, stopped); self.recorded()
        return stopped

    def recorded(self):
        """Told means recorded: the outcomes that callers heard so far are in the database now, not later."""
        db = sqlite3.connect(self.f + "/db"); q = lambda s: db.execute(s).fetchall(); kept = {}
        if q("SELECT 1 FROM sqlite_master WHERE name = '_calls'"):
            for num, state, ans, g, c, m in q("SELECT number, state, answer, fault_group, fault_code, fault_message FROM _calls"):
                kept[num] = short(ans) if state == 1 else f"{g}.{c}: {m}" if state == 2 else None
        db.close()
        for l in self.heard():
            if l["call"] in self.loose: continue
            if l.get("fault") not in history.TURNED_AWAY + ("gone",) and kept.get(l["call"], "") not in (None, l.get("fault") or l["value_hash"]):
                if "a caller heard an outcome that is not recorded" not in self.wrong: self.wrong.append("a caller heard an outcome that is not recorded")

    def end(self, name, stopped):
        """The process is gone: whoever still waits gives up."""
        heard = {(l["call"], l["attempt"]) for l in self.lines if l["writer"] == "driver" and l["event"] in ("heard", "gave_up")}
        self.lines.append(dict(writer="driver", event="stop", server=name, wall_ns=self.clock, fault="kill" if stopped else "end"))
        for l in [l for l in self.lines if l["writer"] == "driver" and l["event"] == "sent" and (l["call"], l["attempt"]) not in heard]:
            self.lines.append(dict(writer="driver", event="gave_up", call=l["call"], attempt=l["attempt"], wall_ns=self.clock))

    def moments(self): return int(self.log["moments"])

    def heard(self, number=None):
        return [l for l in self.lines if l["writer"] == "driver" and l["event"] == "heard" and number in (None, l["call"])]

    # ---- the judges
    def plain(self, asks):
        """Only the actor's own data and what the callers heard. This judge knows nothing of a table of calls."""
        db = sqlite3.connect(self.f + "/db"); q = lambda s, *a: db.execute(s, a).fetchall(); out = []
        has = {n for n, in q("SELECT name FROM sqlite_master WHERE type = 'table'")}
        ran = {l["call"] for l in self.heard() if not l.get("fault") or l["fault"] not in history.TURNED_AWAY + ("gone",) and not l["fault"].startswith("wall.not_started")}  # not_started: its actor takes turns, and it had none
        ran_why = {l["call"]: l.get("fault") for l in self.heard()}
        for a in asks:
            t = a.input["text"]; n = None
            if a.action == "order" and {"started", "finished"} <= has:
                n = [i for i, in q("SELECT id FROM started WHERE name = ?", t)]; ends = [x for x, in q("SELECT first FROM finished WHERE name = ?", t)]
                if len(n) > 1: out.append("an order ran twice")
                if len(ends) < len(n): out.append("an order stopped halfway")
                if len(n) == 1 and ends[1:]: out.append("an order finished twice")
            if a.action == "tour" and {"finished", "steps"} <= has:
                n = q("SELECT id, step, total FROM steps WHERE name = ? ORDER BY id", t); total = 0; story = ""
                if [s for _, s, _ in n] != list(range(4))[:len(n)]: out.append("a tour ran twice")
                else:
                    if 0 < len(n) < 4: out.append("a tour stopped halfway")
                    for i, s, x in n:
                        if x != total: out.append("a tour went on with wrong variables")
                        total += i * (s + 1); story += f" {total}"
                    if len(n) == 4 and q("SELECT count(*) FROM finished WHERE name = ?", story) != [(1,)]: out.append("a tour ended wrong")
            if a.action == "work" and "done" in has:
                n = [s for s, in q("SELECT step FROM done WHERE name = ? ORDER BY id", t)]
                want = list(range(3 if a.input["how"] in ("fine", "measure") else a.input["after"]))
                if n != want: out.append("a failing call wrote twice" if len(n) > len(want) else "earlier writes of a failed call are missing" if n else "a failing call did not run")
            if a.action == "remind" and "done" in has:
                n = [x for x, in q("SELECT step FROM done WHERE name = ? ORDER BY id", t)]
                if n and n != [0, 1]: out.append("a call that plans wrote twice, or stopped halfway")
            if a.action == "pace" and "done" in has:
                n = [x for x, in q("SELECT step FROM done WHERE name = ? ORDER BY id", t)]
                if n and n != [0, 1, 2]: out.append("a call of three rounds wrote twice, or stopped halfway")
            if a.action == "cry" and "done" in has:
                n = [x for x, in q("SELECT step FROM done WHERE name = ? ORDER BY id", t)]
                if n != [0, 1] and (n != [0] or "refused" not in str(ran_why.get(a.number))): out.append("a call that makes events did not write twice, or wrote again")
            if a.action == "adopt": n = [0]  # m_refused looks itself
            if a.number in ran and not n: out.append("a caller heard an outcome of a call that is not in the data")
        inputs = {(l["call"], l["attempt"]): l.get("input_hash") for l in self.lines if l["event"] == "sent"}; first = {}
        for l in self.lines:
            if l["event"] == "sent" and l.get("input_hash"): first.setdefault(l["call"], l["input_hash"])
        told = collections.defaultdict(set)
        for l in self.heard():
            if l.get("fault") in history.TURNED_AWAY + ("gone",): continue
            mine = inputs[l["call"], l["attempt"]]
            if mine and mine != first[l["call"]] and l["call"] in self.used: out.append("another input under a used number was not refused")
            else: told[l["call"]].add(l.get("fault") or l.get("value_hash"))
        if any(len(v) > 1 for v in told.values()): out.append("one number, two different answers")
        if "_frozen" in has and q("SELECT 1 FROM _frozen"): out.append("a frozen call was left behind")
        db.close()
        return out

    held_ns = 0  # so long a save may be held up after the program asked for its wait
    loose = ()  # numbers that only this test knows: the server was not told them
    used = ()  # numbers whose first request surely arrived before any with another input

    def judge(self, asks, expect=(), waits=True, plain=None):
        """What is wrong, in words. `plain`: values that an undisturbed run saved, by number and step."""
        out = self.wrong + self.plain(asks); db = sqlite3.connect(self.f + "/db"); q = lambda s: db.execute(s).fetchall()
        if q("SELECT count(*) FROM sqlite_master WHERE name = '_calls'") == [(0,)]: db.close(); return sorted(set(out + ["the server keeps no record of its calls"]))
        rec = history.Recorder("calls", 1); at = dict(namespace="n", actor="a")
        for l in self.lines:
            l = dict(l); l.update({"fault": word(l["fault"])} if "fault" in l else {}); w = l.pop("writer"); ev = l.pop("event"); srv = l.pop("server", None)
            if w == "driver": l["mono_ns"] = l["wall_ns"] - START
            if w == "driver" and ev == "stop": rec.add(w, ev, server=srv, **l)
            else: rec.add(w, ev, **(dict(server=srv) if w == "server" else {}), **at, **l)
        for ev, call, step, life, build, ih, vh, fault, ns, due, el, eff, kind, to in q("SELECT event, call, step, life, build, input_hash, value_hash, fault, wall_ns, due_ns, elapsed_ns, effect, kind, dest FROM _sim_journal ORDER BY pos"):
            rec.add("journal", ev, call=call, step=step, life=life, build=build, input_hash=ih, value_hash=vh, fault=word(fault), wall_ns=ns, due_ns=due, elapsed_ns=el, effect=eff, kind=kind if ev == "effect" else None, to=at["actor"] if kind == "schedule" else to, **at)
            # Another image (IMAGE) can commit something that no trigger of the stand-in knows: that looks like a wait until 0.
            if ev == "waiting" and (due or not os.environ.get("IMAGE")) and due - ns < WAIT - self.held_ns: out.append("a wait is shorter than the program asked for")
        h = short; rows = []
        for num, state, ans, g, c, m, build in q("SELECT number, state, answer, fault_group, fault_code, fault_message, build FROM _calls"):
            rows.append(dict(call=num, build=build, ended=state in (1, 2), retired=state == 3, value_hash=h(ans) if state == 1 else None, fault=word(f"{g}.{c}: {m}") if state == 2 else None))
        if os.environ.get("TURNS"): # tests/calls/turns.sh: from the first save of a call to its end no other call saves anything
            now = None; all_ = q("SELECT event, coalesce(parent_call, call) FROM _sim_journal WHERE event IN ('accepted', 'saved', 'waiting', 'outgoing', 'incoming', 'ended') ORDER BY pos"); ran = {c for e, c in all_ if e not in ("accepted", "ended")}
            for ev, call in all_:
                if call not in ran: continue # cancelled before it began, or it ended without a step
                if now not in (None, call): out.append("two calls at once")
                now = None if ev == "ended" else call
        data = [dict(call=c, step=s, value_hash=v) for c, s, v in q("SELECT call, step, value_hash FROM _sim_data")]
        final = dict(builds=sorted({r["build"] for r in rows}) or ["none"], actors=[dict(at, data=data, calls=rows)], keeps_numbers=dict(everybody=False))  # a client of our own does (client.mjs)
        und = dict(calls=plain or {})
        head = history.header(rec.lines, "calls", 1, dict(runner="this checkout", blood="0.0.23", rivet="stand-in"), expect, end_ns=0, ended_wall_ns=max(l["wall_ns"] for l in rec.lines))
        db.close(); v = check.judge(head, rec.lines, final, und); self.moment_names = v.moments
        self.record = (head, rec.lines, final, und)
        for rule, call, message, _ in v.broken: out.append(f"{rule} {message.split(':')[0] if 'steps are' not in message else 'the steps have a gap or a repeat'}")
        out += ["does not count: " + w for w in v.why if not (self.nothing and w == "no call was accepted")]
        return sorted(set(out))

    server = SERVER
    nothing = False  # a story in which no call is ever accepted can be right too


class Mode:
    """A mode is a list of story names (`jobs`) and a function that plays one of them and returns what is wrong."""
    def __init__(self, name): self.name, self.reached = name, collections.Counter()

    def fresh(self, folder, actor="waiter"): return Story(folder, actor)

    def play(self, fn, *a):
        with tempfile.TemporaryDirectory() as f:
            s = Story(f)
            try: bad = fn(s, *a)
            except (RuntimeError, subprocess.TimeoutExpired) as e: bad = ["the server broke off: " + str(e)[-300:]]
            for m in getattr(s, "moment_names", ()): self.reached[m] += 1
            if bad and os.environ.get("KEEP") and hasattr(s, "record"): history.write(f"{os.environ['KEEP']}/{self.name}-{'-'.join('long' if x is LONG else 'longer' if x is LONGER else str(x) for x in a)}", *s.record)
            return bad


def undisturbed(asks, actor="waiter", **env):
    """One run without faults: how many moments and commits it has, and what each call saved."""
    with tempfile.TemporaryDirectory() as f:
        s = Story(f, actor); s.run([s.send(a) for a in asks], **dict(dict(SETTLE=1), **env)); n, commits = s.moments(), int(s.log["commits"]); s.used = ()
        bad = s.judge(asks); known = {}
        if hasattr(s, "record"):
            for l in s.record[1]:
                if l["writer"] != "journal" or not l.get("call"): continue
                k = known.setdefault(l["call"], dict(steps={}))
                if l["event"] == "saved" and l["call"] != "n-b": k["steps"][str(l["step"])] = l["value_hash"]
                if l["event"] == "effect": k.setdefault("effects", {}).setdefault(str(l["step"]), []).append(l["effect"])
                if l["event"] == "ended" and l.get("fault"): k["outcome"] = [None, l["fault"]]
        return n, commits, known, bad


def again(s, asks): return [s.send(a) for a in asks]


# ---- the modes. Each returns (stories, the function that plays one, the moments that must be reached at least once).
def m_again(two=False):
    n, _, known, _ = undisturbed(ORDERS)
    def play(s, a, b):
        s.run(again(s, ORDERS), a)
        if b: s.run(again(s, ORDERS), b)
        s.run(again(s, ORDERS)); s.run(again(s, ORDERS), SETTLE=1)
        return s.judge(ORDERS, plain=known)
    jobs = [(a, b) for a in range(1, n + 1) for b in (range(1, n + 1, STEP) if two else [0])]
    return jobs, play, ["a stop between commit and reply", "a stop during a call", "a repeated call", "a call continued by another life", "a wait that ended in another life"]


def m_stops(): return m_again(True)


def m_repeat():
    n, _, known, _ = undisturbed(ORDERS)
    def play(s, m, i):
        s.run(again(s, ORDERS) + [s.send(ORDERS[i], m or 1)], SETTLE=1)
        return s.judge(ORDERS, plain=known) + ([] if len(s.heard(ORDERS[i].number)) == 2 else ["a repeated request got no answer"])
    return [(m, i) for m in range(1, n) for i in range(3)], play, ["a repeated call"]


def m_other():
    n, _, known, _ = undisturbed(ORDERS)
    def play(s, m, i):
        s.used = {ORDERS[i].number}; o = ORDERS[i].other()
        s.run(again(s, ORDERS) + [s.send(o, max(m, i + 1))], SETTLE=1)
        s.run([s.send(o), s.send(ORDERS[i])], SETTLE=1)
        bad = s.judge(ORDERS + [], plain=known); f = [l.get("fault") for l in s.heard(o.number)]
        db = sqlite3.connect(s.f + "/db")
        for t in ("started", "steps"):
            if db.execute(f"SELECT count(*) FROM {t} WHERE name = ?", (o.input["text"],)).fetchone()[0]: bad.append("another input under a used number ran")
        db.close()
        if f.count("conflict") != 2: bad.append("another input under a used number was not refused")
        return bad
    return [(m, i) for m in range(1, n) for i in range(3)], play, ["another input under a used number"]


def m_twins():
    pair = [ORDERS[0], ORDERS[0], ORDERS[1], ORDERS[1]]; mine = ORDERS[:2]
    n, _, known, _ = undisturbed(pair)
    def play(s, k):
        s.run(again(s, pair), k); s.run(again(s, pair), SETTLE=1)
        return s.judge(mine, plain=known) + ([] if len([l for l in s.lines if l.get("server") == "s2" and l["event"] == "heard"]) == 4 else ["one of two callers got no answer"])
    return [(k,) for k in range(1, n + 1)], play, ["a repeated call", "a stop during a call"]


def m_fetch():
    n, _, known, _ = undisturbed(ORDERS)
    def play(s, k):
        s.run(again(s, ORDERS), k); before = len(s.lines)
        s.run([s.send(a, 0, "attach") for a in ORDERS] + [s.send(a, f"+{t}", "peek") for a in ORDERS for t in (0, 60, 400, 900)], SETTLE=1)
        got = [l for l in s.lines[before:] if l["event"] == "heard"]; answers = collections.defaultdict(list)
        for l in got: answers[l["call"]].append(l.get("fault") or l["value_hash"])
        s.nothing = all(a and set(a) == {"refused"} for a in answers.values()) and len(answers) == 3
        bad = s.judge(ORDERS, plain=known); db = sqlite3.connect(s.f + "/db")
        kept = {x for x, in db.execute("SELECT number FROM _calls")} if db.execute("SELECT 1 FROM sqlite_master WHERE name = '_calls'").fetchall() else set()
        db.close()
        for a in ORDERS:
            x = answers[a.number]
            if a.number not in kept:
                if set(x) != {"refused"} or len(x) != 5: bad.append("fetching an unknown number does not say so")
                if s.heard(a.number) and any(not l.get("fault") for l in s.heard(a.number)): bad.append("an answer that was heard cannot be fetched")
            elif len(set(x)) != 1 or x[0] == "refused" or len(x) < 2: bad.append("the answer cannot be fetched after a restart")
        return bad
    return [(k,) for k in range(1, n + 1)], play, ["a stop between commit and reply"]


FAILS = {
    "bug": [job("n-1", "a", 1, "bug"), job("n-2", "b", 3, "fine"), job("n-3", "c", 3, "bug")],
    "refuse": [job("n-1", "a", 2, "refuse"), job("n-2", "b", 3, "fine"), job("n-3", "c", 3, "refuse")],
    "endless": [job("n-1", "a", 1, "endless"), job("n-2", "b", 3, "fine")]}
REASON = {"bug": "user.actor_crashed: the actor crashed in its own computer", "refuse": "user.no_money: the account is empty", "endless": "user.actor_crashed: the call used up its computing time"}


def m_fails():
    jobs, known = [], {}
    for how, asks in FAILS.items():
        n, _, known[how], _ = undisturbed(asks, "careless")
        jobs += [(how, k) for k in (range(1, n + 1) if how != "endless" else range(1, n + 1, 5))]
    def play(s, how, k):
        s.actor = "careless"; asks = FAILS[how]
        s.run(again(s, asks), k); s.run(again(s, asks)); s.run(again(s, asks) + [s.send(a, 0, "attach") for a in asks], SETTLE=1)
        bad = s.judge(asks, plain=known[how])
        for a in asks:
            want = {None if a.input["how"] == "fine" else REASON[how]}
            if {l.get("fault") for l in s.heard(a.number)} != want: bad.append("a failed call was not told with its reason")
        return bad
    return jobs, play, ["a stop between commit and reply", "a stop during a call"]


def m_kept():
    asks = [ORDERS[0], ORDERS[1]]; keep = 7 * DAY
    with tempfile.TemporaryDirectory() as f:  # how many moments the restart after the time has
        s = Story(f); s.run(again(s, asks), SETTLE=1); s.clock += keep + DAY; s.run(again(s, asks), SETTLE=1); n = s.moments()
    def play(s, k, days):
        s.run(again(s, asks), SETTLE=1); first = {l["call"]: l.get("value_hash") for l in s.heard()}; t = s.clock
        s.clock = t + int(days * DAY); s.run(again(s, asks) + [s.send(a, 0, "attach") for a in asks], k)
        s.run(again(s, asks) + [s.send(asks[0].other()), s.send(asks[0], 0, "peek")], SETTLE=1)
        last = [l for l in s.lines if l.get("server") == f"s{s.servers}" and l["event"] == "heard"]
        bad = s.judge(asks); said = [l.get("fault") or l.get("value_hash") for l in last if l["call"] == "n-a"]
        if days < 7: ok = said.count(first["n-a"]) == 2 and said.count("conflict") == 1
        else: ok = said.count("gone") == 2 and said.count("conflict") == 1 and all(l.get("fault") for l in last)
        if not ok: bad.append("an answer was forgotten too early" if days < 7 else "a number was not refused after its answer was dropped")
        db = sqlite3.connect(s.f + "/db")
        if days > 7 and db.execute("SELECT 1 FROM sqlite_master WHERE name = '_calls'").fetchall() and db.execute("SELECT 1 FROM _calls WHERE answer IS NOT NULL").fetchall(): bad.append("an old answer still takes space")
        db.close()
        return bad
    return [(k, d) for d in (6.99, 7.01) for k in range(0, n + 1)], play, ["a repeated call"]


def m_lost():
    _, commits, known, _ = undisturbed(ORDERS)
    fc = undisturbed(FAILS["refuse"], "careless")
    def play(s, set_, n, how):
        asks = ORDERS if set_ == "orders" else FAILS["refuse"]; s.actor = "waiter" if set_ == "orders" else "careless"
        s.run(again(s, asks), RETRY=1, LOSE=f"{n}:{how}")
        if "dead" not in how:
            for a in asks:
                if not s.heard(a.number): s.wrong.append("a caller that asked again got no answer")
        if any(l.get("fault") == "refused" for l in s.heard()): s.wrong.append("a caller was turned away while nobody knew the outcome")
        s.run(again(s, asks), SETTLE=1)
        return s.judge(asks, plain=known if set_ == "orders" else fc[2])
    hows = ("lost", "refused", "lostdead", "refuseddead")
    return [(w, n, h) for w, c in (("orders", commits), ("fails", fc[1])) for n in range(1, c + 1) for h in hows], play, ["a lost reply to a commit that happened", "a lost reply to a commit that did not happen"]


def m_nobody():
    n, _, known, _ = undisturbed(ORDERS); m, _, long, _ = undisturbed(LONG); r, _, longer, _ = undisturbed(LONGER)
    def play(s, k, k2, asks=ORDERS):
        s.run(again(s, asks), k)
        if k2: s.run([], k2)
        idle = not [r for r in rows(s) if r[1] == 0]  # nothing is open: the job wakes the actor for nothing, and may do so only once
        s.run([], SETTLE=1); jobs = int(s.log["jobs"]); bad = []
        if idle and s.ticks > 1: bad.append("the job woke an actor with nothing to do more than once")
        db = sqlite3.connect(s.f + "/db")
        table = db.execute("SELECT 1 FROM sqlite_master WHERE name = '_calls'").fetchall()
        nothing = not (table and db.execute("SELECT 1 FROM _calls").fetchall())
        db.close()
        if jobs and nothing:  # stopped after the job was set, before the engine heard of it or anything was accepted: the next visit removes it
            s.run([s.send(Ask("n-z", "order", "z"), 0, "peek")], SETTLE=1); jobs = int(s.log["jobs"]); s.lines = [l for l in s.lines if l.get("call") != "n-z"]
        if jobs: bad.append("the repeating job was not removed")
        if nothing and not s.heard():  # stopped before the first accept: then the data must be empty too
            db = sqlite3.connect(s.f + "/db"); has = {n for n, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            ran = [t for t in ("started", "steps", "done") if t in has and db.execute(f"SELECT 1 FROM {t}").fetchall()]; db.close()
            return bad + s.wrong + ["a call ran and nothing of it is recorded"] * bool(ran)
        return bad + s.judge(asks, plain=known if asks is ORDERS else long if asks is LONG else longer)
    return [(a, b) for a in range(1, n + 1) for b in [0] + list(range(1 + a % STEP, n + 1, STEP * 4))] + [(a, 0, LONG) for a in range(1, m + 1)] + [(m // 3, b, LONG) for b in range(1, m + 1)] + [(r // 2, b, LONGER) for b in range(1, r + 1)], play, ["a call finished that nobody heard", "a call continued by another life", "a wait that ended in another life"]


def m_told():
    n, _, known, _ = undisturbed(ORDERS)
    def play(s, k):
        s.run(again(s, ORDERS), k, FROZEN_TURN_US=1000000)  # on a busy machine the run ahead can use up a turn of 5 ms; then the end is a commit of its own, which is right too
        bad = list(s.wrong)  # judged right after the stop
        db = sqlite3.connect(s.f + "/db"); still = [r[0] for r in rows(s) if r[1] == 0]
        for a in ORDERS:  # an order ends right after its second write
            if a.number in still and a.action == "order" and db.execute("SELECT 1 FROM finished JOIN started ON first = started.id WHERE started.name = ?", (a.input["text"],)).fetchall(): bad.append("the last write of a call is saved without its answer")
        db.close()
        s.run(again(s, ORDERS), SETTLE=1)
        return bad + s.judge(ORDERS, plain=known)
    return [(k,) for k in range(1, n + 1)], play, ["a stop between commit and reply"]


def rows(s, what="number, state, step, place, answer, life, input"):
    db = sqlite3.connect(s.f + "/db")
    try: return db.execute(f"SELECT {what} FROM _calls ORDER BY number").fetchall() if db.execute("SELECT 1 FROM sqlite_master WHERE name = '_calls'").fetchall() else []
    finally: db.close()


def m_copy():
    n, _, known, _ = undisturbed(ORDERS); mine = Ask("n-own", "order", "own")
    def play(s, k, who):
        s.run(again(s, ORDERS), k); before = rows(s); keep = list(s.lines); names = [r[0] for r in before]; data = counts(s)
        env = dict(ACTOR_ID="copy") if who == "actor" else dict(NAMESPACE="copy")
        s.run([s.send(a) for a in ORDERS if a.number in names] + [s.send(a, 0, "attach") for a in ORDERS if a.number in names] + [s.send(mine)], SETTLE=1, **env)
        bad = list(s.wrong); said = {l["call"]: l.get("fault") for l in s.lines[len(keep):] if l["event"] == "heard"}
        if [r for r in rows(s) if r[0] != mine.number] != before: bad.append("a copy changed a call that it inherited")
        if any(said.get(x) != "refused" for x in names): bad.append("a copy did not refuse a number that it inherited")
        if said.get(mine.number, 0) is not None: bad.append("a copy does not do its own calls")
        if {k: v for k, v in counts(s).items() if k != "own"} != data: bad.append("a copy went on with a call of the original")
        if not rows(s): bad.append("the server keeps no record of its calls")
        if names: s.moment_names = {"inherited"}
        return bad
    return [(k, w) for k in range(1, n + 1) for w in ("actor", "namespace")], play, ["inherited"]


def counts(s):
    """How often each name occurs in the actor's data."""
    db = sqlite3.connect(s.f + "/db"); out = collections.Counter()
    for t in ("started", "steps", "done"):
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchall(): out.update(x for x, in db.execute(f"SELECT name FROM {t}"))
    db.close()
    return dict(out)


def forge(db, number, image=None, event=False, secret="first"):
    """Breaks the place of a call and puts a right seal on it, as an actor could that writes to its own table. With `image` it names that program instead, with `event` the event in the row has another number."""
    cols = "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended".split(", ")
    row = list(db.execute(f"SELECT {', '.join(cols)} FROM _calls WHERE number = ?", (number,)).fetchone())
    if event: row[6] = row[6].replace(row[6][16:84], b"ask:" + b"0" * 64)
    else: row[6] = forged_place(row[6], image)
    db.execute("UPDATE _calls SET place = ?, seal = ? WHERE number = ?", (row[6], row_seal(row, FIRST if secret == "first" else secret), number))


FIRST, SECOND = (bytes.fromhex(x) for x in KEY.split(",")); SPACE = sealing.space("one")
def row_seal(row, secret=FIRST, use="call"):
    """The seal of a row of _calls, all columns before it in their order. Without a secret: the plain sum of a server that has no key."""
    b = b""
    for v in row:
        if isinstance(v, int): b += v.to_bytes(8, "little", signed=True)
        else: t = v.encode() if isinstance(v, str) else v or b""; b += len(t).to_bytes(8, "little") + t
    return sealing.make(secret, use, SPACE, b) if secret else hashlib.sha256(b).digest()


def forged_place(place, image):
    place = bytearray(place); place[104:108], place[40:48] = (b"\xff\xff\xff\x7f", place[40:48]) if image is None else (place[104:108], image.to_bytes(8, "little"))  # the first change now lies far outside the computer
    if place[4] == 6: place[-40:] = sealing.make(FIRST, "row", SPACE, bytes(place[:-40])); return bytes(place)  # by somebody with the key
    h = len(place) - 8  # the sum at its end is right again (row_sum in runner/row.c)
    for i in range(0, h - h % 8, 8): h = (h ^ int.from_bytes(place[i:i + 8], "little")) * 0x9e3779b97f4a7c15 % 2**64; h ^= h >> 32
    rest = place[(len(place) - 8) // 8 * 8:-8]; h = (h ^ int.from_bytes(rest, "little")) * 0x9e3779b97f4a7c15 % 2**64
    place[-8:] = (h ^ h >> 32).to_bytes(8, "little"); return bytes(place)


def m_damaged():
    n, _, known, _ = undisturbed(ORDERS); fields = ("place", "due", "step", "input", "forged", "cut")
    def play(s, k, field):
        key = {} if k % 2 else dict(FROZEN_KEY=None)  # sealed, or with a plain sum
        s.run(again(s, ORDERS), k, **key); before = counts(s); open_ = [r for r in rows(s) if r[1] == 0]
        if not open_:
            s.run(again(s, ORDERS), SETTLE=1, **key); return s.judge(ORDERS, plain=known)
        hit = open_[k % len(open_)][0]; db = sqlite3.connect(s.f + "/db")
        # Written past the triggers of the stand-in, which belong to the server's connection.
        if field == "forged" and not db.execute("SELECT step FROM _calls WHERE number = ?", (hit,)).fetchone()[0]: field = "place"  # before its first save a call has no computer
        if field == "forged": forge(db, hit, secret="first" if k % 2 else None)
        elif field == "cut":  # the saved computer, or before the first save the input, ends too early
            b = db.execute("SELECT place FROM _calls WHERE number = ?", (hit,)).fetchone()[0]; db.execute("UPDATE _calls SET place = ? WHERE number = ?", (b[:min(len(b) - 1, (len(b) - 1, len(b) - 40, len(b) // 2, 152, 60)[k // 2 % 5])], hit))
        elif field in ("place", "input"):
            b = bytearray(db.execute(f"SELECT {field} FROM _calls WHERE number = ?", (hit,)).fetchone()[0]); b[len(b) * (k % 7) // 7] ^= 1 << k % 8
            db.execute(f"UPDATE _calls SET {field} = ? WHERE number = ?", (bytes(b), hit))
        else: db.execute(f"UPDATE _calls SET {field} = {field} + 1 WHERE number = ?", (hit,))
        db.commit(); db.close()
        s.lines.append(dict(writer="driver", event="damaged", call=hit, wall_ns=s.clock))
        s.run([s.send(a, 0, "attach") for a in ORDERS if a.number in [r[0] for r in open_]], **key); s.run(again(s, [a for a in ORDERS if field != "input" or a.number != hit]), SETTLE=1, **key)
        rest = [a for a in ORDERS if a.number != hit]; bad = s.judge(rest, plain={a.number: known[a.number] for a in rest})
        ask = next(a for a in ORDERS if a.number == hit); after = counts(s); t = ask.input["text"]
        if after.get(t, 0) != before.get(t, 0): bad.append("a damaged call went on, or its earlier writes are gone")
        if not any((l.get("fault") or "").startswith("call.damaged") for l in s.heard(hit)): bad.append("the caller of a damaged call was not told")
        if (hit, "damaged") not in [(c, w.split()[0]) for c, w in s.refused]: bad.append("a damaged row was not reported")
        return bad
    return [(k, f) for k in range(1, n + 1) for f in fields], play, ["a damaged row"]


def m_unknown():
    n, _, known, _ = undisturbed(ORDERS); cols = "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended, seal"; own = Ask("n-own", "order", "own")
    def play(s, k, kind, which):
        key = {} if k % 4 == 1 else dict(FROZEN_KEY=None); s.run(again(s, ORDERS), k, **key); names = {a.number: a for a in ORDERS}
        table = lambda: rows(s, cols); was = {r[0]: r for r in table()}; hits = [r for r in was.values() if (r[3] in (1, 2)) == (which == "ended") and (not kind.startswith("place") or r[4] > 0 and r[3] == 0)]
        if not hits: return s.wrong
        old = hits[k % len(hits)]; hit = old[0]; row = list(old[:-1]); seal = None
        if kind.startswith("state"): row[3] = int(kind.split()[1])
        if kind == "place": row[6] = row[6][:4] + b"\7" + row[6][5:]
        if kind == "place under another key": row[6] = row[6][:4] + b"\6" + row[6][5:-8 if row[6][4] == 5 else -40] + bytes(40)
        elif "seal" in kind: seal = (hashlib.sha512(b"a kind that is not known").digest() * 2)[:int(kind.split()[-1])]
        def put(row, seal):
            db = sqlite3.connect(s.f + "/db"); db.execute(f"UPDATE _calls SET {', '.join(c + ' = ?' for c in cols.split(', '))} WHERE number = ?", (*row, seal, hit)); db.commit(); db.close()
        put(row, seal or row_seal(row, FIRST if not key else None)); mine = lambda: [r for r in table() if r[0] == hit]; before = mine(); data = counts(s).get(names[hit].input["text"], 0); bad = []; at = len(s.lines)
        def look(when):
            if mine() != before: r = mine()[0]; bad.append(f"{when}: a row of a kind that is not known was changed: state {r[3]} {r[9] or ''}")
            if counts(s).get(names[hit].input["text"], 0) != data: bad.append(f"{when}: its call ran")
            if which == "open" and not int(s.log["jobs"]): bad.append(f"{when}: it lost its wake-up")
        s.run([], **key); look("nobody asks")
        if which == "open" and not any(c == hit and not w.startswith("damaged") for c, w in s.refused): bad.append("it is not named in the log, or as damaged")
        if kind == "place under another key" and (hit, "other_key") not in [(c, w.split()[0].strip(";")) for c, w in s.refused]: bad.append("the log does not name the reason")
        others = [a for a in ORDERS if a.number != hit] + [own]; x = names[hit]
        s.run([s.send(x), s.send(x.other()), s.send(x, 0, "attach"), s.send(x, 0, "peek"), s.send(x, 0, "cancel")] + [s.send(a) for a in others], **key); look("asked for")
        said = [l for l in s.lines[at:] if l["event"] == "heard"]
        for l in said:
            if l["call"] == hit and not (l.get("fault") or "").startswith("unknown"): bad.append(f"its caller hears {(l.get('fault') or 'an answer').split(':')[0]}")
        if not {a.number for a in others} <= {l["call"] for l in said if not l.get("fault")}: bad.append("another call of the actor does not end")
        s.clock += 9 * DAY; s.run([s.send(own, 0, "peek")], **key); look("after the time that answers are kept")
        s.moment_names = {f"{kind}, {which}"}
        return bad + s.wrong
    KINDS = ["state 5", "state -1", "state 9 and seal 40", "seal 40", "seal 41", "seal 64", "seal 39", "seal 33", "seal 31", "place", "place under another key"]
    short = ("seal 39", "seal 33", "seal 31")  # too short for any kind: an open call ends as damaged (`sealed`, "cut"). One that has ended stays, because it may not get another outcome
    return [(k, kind, which) for kind in KINDS for which in ("open", "ended") if (which == "open" if kind.startswith("place") else which == "ended" or kind not in short) for k in range(1, n + 1, 2)], play, [f"{kind}, open" for kind in KINDS if kind not in short] + [f"{kind}, ended" for kind in ("seal 40", "seal 41", "state 5", *short)]


OLDER = os.environ.get("OLDER", ROOT + "/build/bin/calls-older")
def m_back():
    n, _, known, _ = undisturbed(ORDERS); all_ = "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended, seal"
    def play(s, k, what, key):  # `key`: the older server has it too, or has none
        on = dict(FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1) if what == "plans" else {}; env = dict(FROZEN_KEY=KEY if key else None); first = dict(on) if what != "plain plans" else dict(FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1, FROZEN_KEY=None)
        asks = [Ask("n-a", "remind", "a", wait_ms=20_000, after=3, how="fine"), Ask("n-b", "remind", "b", wait_ms=40_000, after=3, how="fine")] if "plans" in what else ORDERS
        if "plans" in what: s.actor = "careless"; s.used = ()
        own = Ask("n-own", "work", "own", after=3, how="fine") if "plans" in what else Ask("n-own", "order", "own"); s.run(again(s, asks), k, **first); before = rows(s, all_); s.moment_names = set()
        if not before: return s.wrong
        theirs = [r for r in before if len(r[-1] or b"") == 40 or r[3] == 4]; at = len(s.lines); s.server = OLDER
        s.run([], **env); s.clock += 60 * 10**9; s.run([s.send(own)], **env); s.server = SERVER
        now = {r[0]: r for r in rows(s, all_)}; bad = []
        for r in theirs:
            if now[r[0]] != r: bad.append(f"the older server changed a row: state {r[3]} became {now[r[0]][3]} {now[r[0]][9] or ''}")
        if not any(l["event"] == "heard" and l["call"] == own.number and not l.get("fault") for l in s.lines[at:]): bad.append("the older server does not run a new call")
        if theirs: s.moment_names.add("an older server had " + ("a call for later" if any(r[3] == 4 for r in theirs) else "a sealed row"))
        s.run([], SETTLE=3600 if on or "plain" in what else 1, **{**first, **(dict(FROZEN_UNSEALED=1) if first.get("FROZEN_KEY", 1) else {})})  # the newer one is back, and nobody asks
        left = [r[0] for r in rows(s, all_) if r[3] in (0, 4) or r[9] == "damaged"]
        if left: bad.append("a call did not end after the way back and forth")
        return bad + s.wrong
    return ([(k, what, key) for what in ("orders", "plans") for key in (0, 1) for k in range(1, n + 20, 2)] + [(k, "plain plans", 0) for k in range(1, n + 20, 2)]) if os.path.exists(OLDER) else [], play, ["an older server had a call for later", "an older server had a sealed row"]


# One value of a row is damaged so that a query might not find the row, or the write that ends its call might not. `ends`: some of these read as
# the value that was there, and then the call goes on.
HIDE = {"owner empty": "owner = x''", "owner cut": "owner = substr(owner, 1, 16)", "owner changed": "owner = CAST(substr(owner, 1, 31) || CASE substr(owner, 32) WHEN x'5a' THEN x'a5' ELSE x'5a' END AS BLOB)", "owner of another namespace": "owner = CAST(CASE substr(owner, 1, 1) WHEN x'5a' THEN x'a5' ELSE x'5a' END || substr(owner, 2) AS BLOB)",
        "owner a text": "owner = 'abc'", "build empty": "build = ''", "build a blob": "build = x'01'", "input cut": "input = substr(input, 1, 16)", "due 0": "due = 0", "due before": "due = -5", "due far away": "due = due + 4000000000000000000",
        "due a blob": "due = x'01'", "due a text": "due = 'abc'", "step a blob": "step = x'01'", "step a text": "step = 'abc'", "step changed": "step = step + 1", "life a blob": "life = x'01'", "saved a text": "saved = 'abc'",
        "state a blob": "state = x'01'", "state a text": "state = 'abc'", "ended a blob": "ended = x'01'", "number empty": "number = ''", "number a blob": "number = CAST(number AS BLOB)", "number goes on": "number = number || char(0) || 'x'",
        "number like another": "number = (SELECT number || char(0) FROM _calls o WHERE o.number <> _calls.number ORDER BY number LIMIT 1)", "number like another, at its time": "due = (SELECT max(due) FROM _calls), number = (SELECT number || char(0) FROM _calls o WHERE o.number <> _calls.number ORDER BY due DESC, number LIMIT 1)",
        "owner cut, of another kind": "owner = substr(owner, 1, 16), seal = CAST(seal || zeroblob(41) AS BLOB)", "number a blob like another": "number = (SELECT CAST(number AS BLOB) FROM _calls o WHERE o.number <> _calls.number ORDER BY number LIMIT 1)"}
def m_hidden():
    plans = dict(FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1); at = next(k for k in range(20, 90) if _open_at(k)); table = "SELECT rowid, number, state, fault_code FROM _calls ORDER BY rowid"
    asks = [Ask("n-a", "remind", "a", wait_ms=30_000, after=3, how="fine"), Ask("n-b", "remind", "b", wait_ms=60_000, after=3, how="fine")]
    def ask(s, sql):
        db = sqlite3.connect(s.f + "/db"); r = db.execute(sql).fetchall(); db.commit(); db.close(); return r
    def play(s, when, what, key, k=0):
        env = dict(FROZEN_KEY=KEY if key else None); bad = []
        if when not in ("open", "open, the last"): env.update(plans); s.actor = "careless"; s.used = ()
        if when == "copy":  # another actor has the file. It leaves the calls alone that wait there, and they do not keep it awake, however far their time is
            far = [Ask(f"n-{x}", "remind", x, wait_ms=d * 86_400_000, after=3, how="fine") for x, d in (("a", 10), ("b", 20))]; s.run([s.send(a) for a in far], **env); before = rows(s); other = dict(ACTOR_ID="copy") if what == "actor" else dict(NAMESPACE="copy"); own = Ask("n-own", "remind", "own", wait_ms=1000, after=3, how="fine")
            s.run([s.send(own)], SETTLE=3600, **env, **other); s.run([], SETTLE=3600, **env, **other); s.moment_names = {"copy"}; now = rows(s)
            if [r for r in now if r[0] in [b[0] for b in before]] != before: bad.append("a copy changed a call that it inherited")
            if ask(s, "SELECT 1 FROM _sim_jobs WHERE known = 1"): bad.append("a planned call of the original keeps the job of a copy")
            if len([r for r in now if r[1] == 1]) != len([r for r in before if r[1] == 1]) + 2: bad.append("a copy does not do its own calls")
            return bad
        if when == "awake":  # it happens while the server runs, at the first moment from k on. Then the call may have begun, so it only has to end
            row = "(SELECT min(rowid) FROM _calls WHERE state = 4)"; s.run([s.send(a) for a in asks], SETTLE=3600, MEDDLE=k, MEDDLE_SQL=f"BEGIN IMMEDIATE; CREATE TABLE _sim_met AS SELECT {row} AS r; UPDATE _calls SET {HIDE[what]} WHERE rowid = {row}; COMMIT", **env)
            hit = ask(s, "SELECT r FROM _sim_met")[0][0] if ask(s, "SELECT 1 FROM sqlite_master WHERE name = '_sim_met'") else None
            if hit is None: return []
        else:
            s.run([s.send(a) for a in asks] if when == "planned" else again(s, ORDERS), 0 if when == "planned" else at, **env)
            hit = ask(s, "SELECT rowid FROM _calls WHERE state = 4 ORDER BY due" if when == "planned" else "SELECT rowid FROM _calls WHERE state = 0 ORDER BY step = 0, rowid" if when == "open" else "SELECT rowid FROM _calls WHERE state = 0 ORDER BY rowid DESC")[0][0]; ask(s, f"UPDATE _calls SET {HIDE[what]} WHERE rowid = {hit}")
        was = ask(s, f"SELECT * FROM _calls WHERE rowid = {hit}")
        if what == "owner cut, of another kind":  # it stays, and somebody hears of it
            for _ in range(2): s.run([], SETTLE=3600, **env)
            if ask(s, f"SELECT * FROM _calls WHERE rowid = {hit}") != was: bad.append("a row of a kind that is not known was changed")
            if not any("kind_of_seal" in w for _, w in s.refused): bad.append("a row that stays is not named in the log")
            if not ask(s, "SELECT 1 FROM _sim_jobs WHERE known = 1"): bad.append("a row that stays lost its wake-up")
            if any(r[2] != 1 for r in ask(s, table) if r[0] != hit): bad.append("a row that stays holds up another call")
            s.moment_names = {when}; return bad
        if when == "awake" and [r for r in ask(s, table) if r[0] == hit and r[2] in (0, 4)] and not (key and "namespace" in what): bad.append(f"it waits for the next start ({what})")
        late = dict(env, FROZEN_KEY="77" * 32) if key == 2 else env  # its key is not here. That it was cut shows without
        whole = [a for a in ORDERS if a.number in [r[1] for r in ask(s, table) if r[0] != hit and r[2] == 0]] if when == "open, the last" else []; at_ = len(s.lines)
        s.run([s.send(a, 0, kind) for a in whole for kind in ("attach", "send")], SETTLE=3600, **late)  # nobody asks for the damaged one. Who asks for another hears that one's answer
        if any(l.get("fault") for l in s.lines[at_:] if l["event"] == "heard") or len([l for l in s.lines[at_:] if l["event"] == "heard"]) != 2 * len(whole): bad.append(f"the caller of another call does not hear its answer ({what})")
        if when != "awake" and [r for r in ask(s, table) if r[0] == hit and r[2] in (0, 4)] and "namespace" not in what: bad.append(f"it is not ended at once ({when}, {what})")
        for _ in range(key or 1): s.run([], SETTLE=3600, **env)  # after the other key its neighbours still have to end, and then the job goes
        end = next(r[2:] for r in ask(s, table) if r[0] == hit); s.moment_names = {when}
        if key and what == "owner of another namespace" and when != "awake":  # the key belongs to a namespace, so this may be another one's row
            if ask(s, f"SELECT * FROM _calls WHERE rowid = {hit}") != was: bad.append("a row that may be another namespace's was changed")
        elif end != (2, "damaged") and not (end[0] == 1 and (when == "awake" or what in ("due 0", "due a blob", "due a text", "state a blob", "state a text", "ended a blob") or when == "planned" and what in ("step a blob", "step a text"))) and not (when == "awake" and key and "namespace" in what): bad.append(f"nobody ends the damaged call: state {end[0]} ({when}, {what})")
        if any(r[2] != 1 for r in ask(s, table) if r[0] != hit): bad.append(f"it holds up another call ({when}, {what})")
        if ask(s, "SELECT 1 FROM _sim_jobs WHERE known = 1"): bad.append(f"the job stays for ever ({when}, {what})")
        if end == (2, "damaged") and not any(w.startswith("damaged") for _, w in s.refused): bad.append("the log does not name it")
        return bad
    return ([(when, what, key) for when in ("open", "planned") for what in HIDE for key in (1, 0)] + [(when, what, 2) for when in ("open", "planned") for what in ("owner empty", "owner cut", "build empty", "input cut", "number empty", "number goes on")] + [("open, the last", what, key) for what in ("number like another", "number a blob like another", "number goes on", "owner cut") for key in (1, 0)] + [("copy", who, key) for who in ("actor", "namespace") for key in (1, 0)]
            + [("awake", what, key, k) for what in ("owner empty", "owner changed", "owner of another namespace", "due 0", "due a text", "step a blob", "number empty", "number a blob") for key in (1, 0) for k in range(8, 60, 5)]), play, ["open", "open, the last", "planned", "copy", "awake"]


MEDDLE = dict(life="UPDATE _life SET life = life + 10, who = x'00'", step="UPDATE _calls SET step = step + 100 WHERE state = 0", state="UPDATE _calls SET state = 3 WHERE state = 0")


def m_fenced():
    n, _, known, _ = undisturbed(ORDERS)
    def play(s, k, what):
        if os.environ.get("TODAY"): return ["the server keeps no record of its calls"]
        # Those who come later make the server that was fenced open again: it must not take the newest life from the other.
        s.run(again(s, ORDERS) + ([s.send(ORDERS[0], "+3000", "attach")] if what == "life" else []), MEDDLE=k, MEDDLE_SQL="BEGIN IMMEDIATE; CREATE TABLE _sim_before AS SELECT life FROM _life; " + MEDDLE[what] + "; CREATE TABLE _sim_then AS SELECT number, state, step, saved FROM _calls; COMMIT")
        if s.wrong: return s.wrong
        db = sqlite3.connect(s.f + "/db"); q = lambda t: {r[0]: r[1:] for r in db.execute(f"SELECT number, state, step, saved FROM {t}")}
        met = db.execute("SELECT 1 FROM sqlite_master WHERE name = '_sim_then'").fetchall(); then, now = q("_sim_then") if met else {}, q("_calls"); ours = met and db.execute("SELECT life FROM _sim_before").fetchall(); db.close(); bad = list(s.wrong)
        if what == "life" and ours and then != now: bad.append("a server wrote after another had started")
        if what == "step" and any(now[c][1] < r[1] for c, r in then.items() if r[1] >= 100): bad.append("a save went over a row that was not the one it started from")
        if what == "state" and any(now[c] != r for c, r in then.items() if r[0] == 3): bad.append("a save went over a call that had ended")
        if any(r[0] in (0, 3) for r in then.values()): s.moment_names = {"changed under a running server"}
        return bad
    return [(k, w) for k in range(1, n + 1) for w in MEDDLE], play, ["changed under a running server"]


def m_clock():
    asks = [job("n-1", "a", 3, "measure"), job("n-2", "b", 3, "fine")]; n, _, known, _ = undisturbed(asks, "careless")
    def play(s, k):
        s.actor = "careless"; s.run(again(s, asks), k); s.run(again(s, asks), SETTLE=1); bad = s.judge(asks, plain=known)
        if any(l.get("fault") for l in s.heard("n-1")): bad.append("a call saw its clock go back")
        return bad
    return [(k,) for k in range(1, n + 1)], play, ["a wait that ended in another life", "a call continued by another life"]


MIXED = [ORDERS[0], LONG[1], ORDERS[2]]  # the last one has no number
HELD = [ORDERS[0], Ask("n-w", "order", "w", wait_ms=5000)]  # the second has no number and is not saved: it keeps the actor here after the table has left
STOPS = {"held": HELD, "orders": ORDERS, "long": LONG, "endless": FAILS["endless"], "mixed": MIXED}


def m_leaves():
    how, jobs = {}, []
    def go(s, what, **env):
        s.actor = "careless" if what == "endless" else "waiter"; asks = STOPS[what]; s.loose = ("n-c",) if what == "mixed" else ()
        if what == "held": s.loose = ("n-w",)
        if what == "endless": env.update(FROZEN_CPU_MS=400, FROZEN_TURN_US=500, FROZEN_FINISH_MS=5)  # it would compute much longer than it may
        more = [s.send(asks[0], f"+{t}") for t in range(200, 4000, 400)] if what == "held" and "LEAVE" in env else [s.send(asks[0], f"+{t}", "peek") for t in range(150, 200, 5)] if what == "endless" else []  # who looks in makes moments while it computes
        return s.run([s.send(a, numbered=a.number not in s.loose) for a in asks] + more, **env, **(dict(DURABLE=1) if what == "mixed" else {}))
    for what in STOPS:
        with tempfile.TemporaryDirectory() as f:
            s = Story(f); go(s, what, SETTLE=1); n = s.moments(); how[what] = undisturbed(STOPS[what], "careless")[2] if what == "endless" else undisturbed(STOPS[what])[2] if what != "mixed" and what != "held" else None
        jobs += [(what, k) for k in range(1, n + 1, 2 if what == "endless" else 1)]
    def play(s, what, k):
        asks = STOPS[what]; go(s, what, LEAVE=k); bad = []; text = open(s.f + "/log").read()
        if what == "held":
            db = sqlite3.connect(s.f + "/db"); life = db.execute("SELECT life FROM _life").fetchall() if rows(s) or "left" in s.log else [(1,)]; db.close()
            if life not in ([], [(1,)]): bad.append("a table that had left began a new life")
            s.run([], SETTLE=1); s.run([s.send(asks[0])], SETTLE=1)
            if len({l["value_hash"] for l in s.heard(asks[0].number) if not l.get("fault")}) != 1: bad.append("the numbered call has not one answer")
            return bad + s.plain(asks[:1]) + s.wrong  # the full judge cannot tell the writes of a call without a number from the others
        if "cut\n" in text: bad.append("the actor stayed until Rivet cut it off")
        if "early " in text: bad.append("the actor went while the storage still owed it an answer")
        if "left " in text:
            if int(s.log["left"]) > (20 if what == "endless" else 2100): bad.append(f"the actor left too late: {s.log["left"]} ms")
            if [r for r in rows(s) if r[1] == 0]: s.moment_names = {"left with an open call"}
        open_ = {r[0] for r in rows(s) if r[1] == 0}; env = dict(DURABLE=1) if what == "mixed" else {}
        s.run([], SETTLE=1, **env)  # elsewhere, and nobody asks
        if [r for r in rows(s) if r[0] in open_ and r[1] == 0]: bad.append("a call that was handed on did not go on")
        if what == "mixed": return bad + s.plain(asks) + [w for w in s.wrong if w not in bad]
        mine = getattr(s, "moment_names", set()); s.run(again(s, asks), SETTLE=1); bad += s.judge(asks, plain=how[what]); s.moment_names = set(s.moment_names) | mine
        return bad
    return jobs, play, ["left with an open call"]


def m_wall():
    # "rough": with FROZEN_JOIN_WAIT=1 the computer runs fewer times, because the copy that came to a wait goes on from there. Nine failures then fit only behind the first six runs.
    _, _, known, _ = undisturbed(ORDERS); n = first = 2
    while True:
        with tempfile.TemporaryDirectory() as f:
            s = Story(f)
            try: s.run(again(s, ORDERS), WALL=n)
            except RuntimeError: first = n + 1; n += 1; continue  # the server itself did not start
            if "fault the wall" not in open(f + "/log").read(): break
        n += 1
    def play(s, k, times):
        if times == "rough":  # one call alone: in all more failures than the server bears in a row, but it gets on after every three
            asks = [LONG[1]]; s.run(again(s, asks), ROUGH=k, SETTLE=1); bad = []
            if open(s.f + "/log").read().count("fault the wall") < 9: bad.append("the wall failed too rarely")
            if len(s.heard()) != 1 or not s.heard()[0].get("value_hash"): bad.append("a call that got on was given up")
            return bad + s.judge(asks)
        s.run(again(s, ORDERS), WALL=f"{k}:{times}"); bad = []
        if times < 5 and len([l for l in s.heard() if l.get("value_hash")]) != 3 and k > first:  # the first of them gives the actor its tables
            bad.append("a call did not go on after the wall had failed")
        if [r for r in rows(s) if r[1] == 0]: s.moment_names = {"left open"}
        if any(r[1] == 2 for r in rows(s)) or any(l.get("fault") for l in s.heard()): bad.append("a call ended because the wall failed")
        mine = getattr(s, "moment_names", set()); s.run([], SETTLE=1); s.run(again(s, ORDERS), SETTLE=1); bad += s.judge(ORDERS, plain=known); s.moment_names = set(s.moment_names) | mine
        return bad
    return [(k, t) for k in range(first, n) for t in (1, 3, 100000)] + [(k, "rough") for k in range(first, first + (6 if os.environ.get("FROZEN_JOIN_WAIT") == "1" else 8))], play, ["left open"]


def m_sleeps():
    known = undisturbed(ORDERS)[2]
    with tempfile.TemporaryDirectory() as f: s = Story(f); s.run(again(s, ORDERS)); n = s.moments()  # without the end of the job: these stories do not wait for that
    other = os.environ.get("OTHER", ROOT + "/build/images/calls-other.elf")
    def play(s, k, image=None):
        if image:  # stopped, then a server without the program's image puts the actor to sleep: it cannot go on with the calls, but another server can
            s.run(again(s, ORDERS), k); s.image = other; s.run([s.send(ORDERS[0], 0, "peek")], SLEEP="idle", FROZEN_SLEEP_REMOVES_JOB=1); s.image = IMAGE
        else: s.run(again(s, ORDERS), SLEEP=k, FROZEN_SLEEP_REMOVES_JOB=1)
        bad = []; open_ = [r for r in rows(s) if r[1] == 0]; jobs = int(s.log["jobs"])
        if "slept" not in open(s.f + "/log").read(): return ["the actor was not put to sleep"]
        if open_: s.moment_names = {"asleep with an open call"}
        if open_ and not jobs: bad.append("an actor went to sleep with an open call and without its job")
        if k == "idle" and jobs and not image: bad.append("an actor with nothing open went to sleep and kept its job")
        mine = getattr(s, "moment_names", set())
        s.run([], SETTLE=1); s.run(again(s, ORDERS), SETTLE=1) if open_ == [] else None  # an open call must end with nobody asking
        if [r for r in rows(s) if r[1] == 0]: bad.append("a call was stranded")
        s.run(again(s, ORDERS), SETTLE=1); bad += s.judge(ORDERS, plain=known); s.moment_names = set(s.moment_names) | mine
        return bad
    return [(k,) for k in ["idle"] + list(range(1, n - 1))] + [(k, "elsewhere") for k in range(1, n + 1, 2)], play, ["asleep with an open call"]


def m_watched():
    on = dict(FROZEN_WATCHER=1, WATCHER="ok"); n, _, known, _ = undisturbed(ORDERS, **on)
    with tempfile.TemporaryDirectory() as f: s = Story(f); s.run(again(s, ORDERS), FROZEN_WATCHER=0, WATCHER="ok", SETTLE=1); m = s.moments()
    commits = 9
    def play(s, k, how="ok", k2=0, watcher=1, visit=0, lose=0):
        env = dict(FROZEN_WATCHER=watcher, WATCHER=how)
        if (k, how) == (0, "ok"):
            s.run(again(s, ORDERS), SETTLE=1, **env); return s.judge(ORDERS, plain=known) + ["an actor that said nothing is open was visited"] * ("visit\n" in open(s.f + "/log").read())
        s.run(again(s, ORDERS), k, ALARMLOST=1, **env, **(dict(VISIT=visit, LOSE=f"{lose}:lost") if visit else {})); open_ = [r for r in rows(s) if r[1] == 0]
        if k2: s.run([], k2, ALARMLOST=1, **dict(env, WATCHER="ok"))
        s.run([], SETTLE=1, **dict(env, WATCHER="ok")); left = [r for r in rows(s) if r[1] == 0]; bad = ["a call was stranded"] if left else []
        if not watcher: s.moment_names = {"a call was stranded without a watcher"} if left else set(); return []
        if how != "ok" and not k: s.moment_names = set()
        if int(s.log["watched"]): bad.append("the watcher still has an actor with nothing open")
        s.run(again(s, ORDERS), SETTLE=1, **dict(env, WATCHER="ok")); bad += s.judge(ORDERS, plain=known)
        if open_: s.moment_names = s.moment_names | {"stopped with an open call that the engine knows nothing of"}
        if int(s.log["jobs"]) or int(s.log["watched"]): bad.append("something still wakes an actor with nothing open")
        return bad
    return [(k,) for k in range(n + 1)] + [(k, h) for h in ("deaf:1", "deaf:3", "mute:1", "mute:3", "shy:1", "shy:3") for k in [0] + list(range(1, n + 12, 4))] + [(k, "ok", k2) for k in range(n // 3, n, 9) for k2 in range(1, n, 3)] + [(k, "ok", 0, 0) for k in range(1, m + 1, 2)] + [(v + d, "ok", 0, 1, v, c) for c in range(2, commits + 1, 3) for v in range(n // 4, n, 2) for d in (3, 6)], play, ["stopped with an open call that the engine knows nothing of", "a call was stranded without a watcher"]


def m_large():
    box = 65472; other = len("waiter") + 8 + len("order") + 8 + 8 + 8 + 8 + 1  # what stands around the input: kind, three lengths, two names, a flag, and one byte of CBOR
    def play(s, size, twice):
        a = Ask("n-big", "order", ""); short = size - len(cbor(a.input)); a = Ask("n-big", "order", "x" * (short - (4 if short - 2 > 65535 else 2)))  # a longer text has a longer head
        if len(cbor(a.input)) != size: return ["the test does not make the size that it names"]
        s.run([s.send(a) for _ in range(twice)], SETTLE=1); fits = size + other <= box; got = s.heard(); bad = []
        if len(got) != twice: bad.append("no final answer")
        if s.log.get("told", "").startswith("call.too_large") == fits or any((l.get("fault") == "refused") == fits for l in got): bad.append("a wrong answer at the limit")
        if [r[1] in (1, 2) for r in rows(s)] != [True] * fits: bad.append("something of a refused call was saved" if not fits else "the outcome is not recorded")
        if size == 1000: bad += s.judge([a])  # from about 10 KB on, the program itself runs out of memory: a recorded failure, and as final as a value
        s.moment_names = {"it fits" if fits else "it is too large"}
        return bad
    return [(n, t) for n in (1000, 60000, box - other - 1, box - other, box - other + 1, 65472, 65536, 70000, 200000) for t in (1, 2, 3)], play, ["it fits", "it is too large"]


def m_plain():
    with tempfile.TemporaryDirectory() as f:
        s = Story(f); s.run([s.send(a, numbered=False) for a in ORDERS], SETTLE=1, DURABLE=1); n = s.moments()
        s = Story(f); s.run([s.send(a, numbered=False) for a in LONG], SETTLE=1, DURABLE=1); m = s.moments()
    def play(s, k, asks=ORDERS):
        s.run([s.send(a, numbered=False) for a in asks], k, DURABLE=1); left = sqlite3.connect(s.f + "/db").execute("SELECT count(*) FROM sqlite_master WHERE name = '_frozen'").fetchone()[0] and sqlite3.connect(s.f + "/db").execute("SELECT count(*) FROM _frozen").fetchone()[0]
        s.run([], SETTLE=1, DURABLE=1); bad = s.plain(asks)
        if left: s.moment_names = {"a saved call was left"}
        if left and int(s.log["jobs"]): bad.append("the repeating job was not removed")
        return bad
    return [(k,) for k in range(1, n + 1)] + [(k, LONG) for k in range(1, m + 1)], play, ["a saved call was left"]


def m_build():
    n, _, known, _ = undisturbed(ORDERS); other = os.environ.get("OTHER", ROOT + "/build/images/calls-other.elf")
    def play(s, k):
        s.run(again(s, ORDERS), k); before = [r[:4] for r in rows(s) if r[1] == 0]
        s.image = other; s.run([s.send(ORDERS[0], 0, "peek")]); left = [r[:4] for r in rows(s) if r[1] == 0]; bad = list(s.wrong)
        if left != before: bad.append("a server with another build changed a saved call")
        if sorted(c for c, w in s.refused if w.startswith("build")) != [r[0] for r in before]: bad.append("a call without its image was not named")
        if before and not int(s.log["jobs"]): bad.append("a call without its image lost its wake-up")
        s.image = IMAGE; s.run([], SETTLE=1)  # the image is back, and nobody asks
        if before: s.moment_names = {"left"}
        s.nothing = not rows(s)
        bad += s.judge([a for a in ORDERS if a.number in [r[0] for r in rows(s)]] or ORDERS[:0], plain=known)
        if before: s.moment_names = s.moment_names | {"left"}
        return bad
    return [(k,) for k in range(1, n + 1)], play, ["left"]


def m_cancel():
    n, commits, known, _ = undisturbed(ORDERS); names = [a.number for a in ORDERS]
    def data(s, a):
        db = sqlite3.connect(s.f + "/db"); has = {n for n, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}; t = a.input["text"]
        out = [len(db.execute(f"SELECT 1 FROM {x} WHERE name = ?", (t,)).fetchall()) for x in ("started", "steps") if x in has]; db.close(); return sum(out)
    def play(s, how, k, i, at=0):
        a = ORDERS[i]; rest = [o for o in ORDERS if o is not a]; end = lambda: s.send(a, 0, "cancel")
        if how == "first":  # the wish is there before the call: its request comes later and must not run
            s.run([end()], k); s.run([end()] + ([s.send(o) for o in rest] if at else [])); s.run(again(s, ORDERS)); s.run([end()] + again(s, ORDERS), SETTLE=1)
            if data(s, a): return ["a call that was cancelled before it came ran"]
        elif how == "no image":  # the call cannot go on here, and is ended all the same
            s.run(again(s, ORDERS), k); s.image = os.environ.get("OTHER", ROOT + "/build/images/calls-other.elf"); open_ = {r[0] for r in rows(s) if r[1] == 0}
            s.run([end()]); s.image = IMAGE; s.run(again(s, ORDERS) + [end()], SETTLE=1)
            if a.number in open_ and "call.cancelled" not in str([l.get("fault") for l in s.heard(a.number)]): return ["a call without its image cannot be cancelled"]
            if a.number not in open_: s.judge(ORDERS); return s.wrong
        elif how in ("lost", "refused"): s.run(again(s, ORDERS) + [s.send(a, at, "cancel")], LOSE=f"{k}:{how}"); s.run([end()] + again(s, ORDERS), SETTLE=1)
        elif how == "twice":  # two people cancel one call, and a new call comes too: the second cancel arrives while the commit of the first is on its way, with another commit behind it
            s.run([s.send(a), s.send(a, k, "cancel"), s.send(rest[0], k + at), s.send(a, k + at, "cancel")], SETTLE=1); said = [l.get("fault") or l["value_hash"] for l in s.heard(a.number)]
            bad = (["somebody got no answer to a cancel"] if len(said) != 3 else []) + (["a cancelled call has two outcomes"] if len(set(said)) != 1 else []) + s.judge([rest[0]] if word(said[0]) == "cancelled" else [a, rest[0]], plain={x: v for x, v in known.items() if x == rest[0].number})
            s.moment_names = set(s.moment_names) | {"cancelled twice"}; return bad
        elif how == "when": s.run(again(s, ORDERS) + [s.send(a, k, "cancel")], SETTLE=1)  # nothing is stopped: everybody gets an answer in this server
        else: s.run(again(s, ORDERS) + [s.send(a, at, "cancel")], k); s.run([end()] + again(s, ORDERS)); s.run(again(s, ORDERS) + [end()], SETTLE=1)
        said = {l.get("fault") or l["value_hash"] for l in s.heard(a.number)}; bad = []
        if len(said) != 1: bad.append(f"a cancelled call has {len(said)} outcomes")
        gone = {word(x) for x in said} == {"cancelled"}
        if not gone and how == "first": bad.append("a call that was cancelled before it came has another outcome")
        if how == "when" and len(s.heard(a.number)) != 2: bad.append("somebody got no answer to a cancel")
        if gone and rows(s) and (a.number, 2) not in [(r[0], r[1]) for r in rows(s)]: bad.append("a cancel that was told is not recorded")
        judged = s.judge(rest if gone else ORDERS, plain={x: v for x, v in known.items() if x != a.number or not gone})
        early = data(s, a) if gone else 0; s.moment_names = set(s.moment_names) | ({"cancelled before it came"} if how == "first" else {"cancelled after a write"} if early else {"cancelled before a write"} if gone else {"it had ended"})
        return bad + judged
    return ([("no image", k, k % 3) for k in range(20, n + 1, 5)] + [("when", k, i) for k in range(1, n + 1) for i in range(3)] + [("twice", k, 0, d) for k in range(10, 60, 4) for d in (1, 2, 3, 4, 6, 8)] + [("first", k, i, t) for k in range(0, 40, 2) for i in (0, 1) for t in (0, 1)] + [("stop", k, k % 3, t) for t in (3, 8, 15, 25, 40, 60) for k in range(t, n + 1, 3)]
            + [(h, c, c % 3, t) for h in ("lost", "refused") for c in range(1, commits + 2) for t in (8, 25, 60)]), play, ["cancelled before it came", "cancelled after a write", "cancelled before a write", "it had ended", "cancelled twice"]


ACTOR_ID = "a1"  # what the stand-in calls its actor
CRIES = [Ask("n-a", "cry", "a", after=9, how="fine"), Ask("n-b", "cry", "b", after=9, how="fine")]
def event_number(call, step):  # calls/README.md, "The bytes of the number", without the server's code
    n = lambda x: x.to_bytes(8, "little"); half = lambda b: hashlib.sha256(b).digest()[:16]
    return "ask:" + hashlib.sha256(half(b"one") + half(ACTOR_ID.encode()) + n(len(call)) + call.encode() + n(step)).hexdigest()
def cried(s, asks, ended=True):
    """What everybody has heard. Steps of a call: write, event, wait, write, event, event."""
    db = sqlite3.connect(s.f + "/db"); q = lambda x, *a: db.execute(x, a).fetchall(); bad = []; heard = q("SELECT number, args FROM _sim_events ORDER BY n"); times = collections.Counter(n for n, _ in heard); right = set()
    for a in asks:
        t = a.input["text"]; ids = [i for i, in q("SELECT id FROM done WHERE name = ? ORDER BY id", t)]
        if len(ids) != 2 and ended: bad.append("a call that makes events did not write twice")
        for step, i in ((2, 0), (5, ids[1] if len(ids) > 1 else -1), (6, ids[0] if ids else -1)):
            number = event_number(a.number, step); right.add(number); got = {b for n, b in heard if n == number}
            want = b"\x82" + cbor(dict(text=t, n=i)) + cbor(dict(frozen_ask=number)) if i >= 0 else None
            if not got and ended: bad.append("an event was never sent")
            if len(got) > 1: bad.append("an event under one number changed")
            if got and got != {want}: bad.append("an event says something else, or in another form")
    if any(n and n not in right for n in times): bad.append("an event has a new number")
    if any(not n for n in times): bad.append("an event has no number")
    db.close(); return bad, times
def m_events():
    on = dict(FROZEN_EFFECTS=1); n, commits, known, bad0 = undisturbed(CRIES, "careless", **on); m, _, _, _ = undisturbed(CRIES, "careless")
    def play(s, k, how=""):
        s.actor = "careless"
        if how == "off":  # the control: the same story without the setting
            s.run(again(s, CRIES), k); s.run(again(s, CRIES), SETTLE=1); bad, times = cried(s, CRIES); x = s.judge(CRIES)
            s.moment_names = {"an event without a number was sent twice"} if times[""] > 6 else set(); return x + (["an event has a number although that is off"] if set(times) != {""} else [])
        if how == "denied":  # the refusal is the answer that the program gets
            s.run(again(s, CRIES), SETTLE=1, DENY=1, **on); return s.judge(CRIES) + ["the program does not hear that its event was refused"] * ({l.get("fault") for l in s.heard()} != {"actor.no_events: refused"})
        if how == "forged":  # an event under a number that is not the one of this call and step ends its call, and nobody hears it
            s.run(again(s, CRIES), k, **on)
            try: db = sqlite3.connect(s.f + "/db"); hit = [n for n, in db.execute("SELECT number FROM _calls WHERE state = 0 AND substr(place, 1, 8) = X'46525A4EE9030000'")]
            except sqlite3.OperationalError: return s.wrong  # it was stopped before there was a table
            for n in hit: forge(db, n, event=True)
            db.commit(); db.close()
            if not hit: return s.wrong
            s.run([s.send(a, 0, "attach") for a in CRIES if a.number in hit], SETTLE=1, **on); s.moment_names = {"a forged number"}
            bad = [] if all(any((l.get("fault") or "").startswith("call.damaged") for l in s.heard(n)) for n in hit) else ["an event with a forged number went on"]
            return bad + s.wrong + ["a forged number was sent"] * ("ask:" + "0" * 64 in cried(s, CRIES, False)[1])
        if how in ("lost", "refused"): s.run(again(s, CRIES), LOSE=f"{k}:{how}", SETTLE=1, **on)
        else: s.run(again(s, CRIES), k, **on)
        _, first = cried(s, CRIES, False) if [1 for r in rows(s)] and sqlite3.connect(s.f + "/db").execute("SELECT 1 FROM sqlite_master WHERE name = 'done'").fetchone() else (0, collections.Counter())
        s.run(again(s, CRIES), SETTLE=1, **({} if how == "then off" else on))  # a request that is saved keeps its number, whatever this server is told
        bad, times = cried(s, CRIES); times.pop("", None) if how == "then off" else 0; bad = [b for b in bad if not (how == "then off" and b in ("an event has no number", "an event was never sent"))]
        if sum(times.values()) > 6 + len(CRIES) or max(times.values(), default=0) > 2: bad.append("events are sent more often than one stop explains")
        if how in ("", "lost") and k == 0 and set(times.values()) != {1}: bad.append("an event is sent twice though nothing happened")
        x = s.judge(CRIES, plain=known if how != "then off" else None); s.moment_names = set(s.moment_names) | ({"an event was sent again with its number"} if max(times.values(), default=0) > 1 else set()); return bad + x
    return [(k,) for k in range(0, n + 1)] + [(k, h) for k in range(1, commits + 1) for h in ("lost", "refused")] + [(k, "then off") for k in range(1, n + 1, 3)] + [(k, "off") for k in range(1, m + 1)] + [(0, "denied")] + [(k, "forged") for k in range(1, n + 1, 2)], play, ["a forged number", "an event was sent again with its number", "an event without a number was sent twice"]


def planned_number(call, i): return "due:" + event_number(call, i)[4:]
def m_planned():
    PLANS = ("0", "400", "400,30000", "100000"); base = {p: undisturbed(ORDERS, PLAN=p) for p in PLANS}; MEDDLED = "BEGIN IMMEDIATE; UPDATE _life SET life = life + 10, who = x'00'; CREATE TABLE _sim_then AS SELECT number, state, step FROM _calls WHERE (SELECT count(*) FROM _life) > 0; COMMIT"
    def later(p, names=("a", "c")): return [Ask(planned_number("n-" + t, i + 1), "order", f"{t} later{i + 1}") for t in names for i in range(p.count(",") + 1)]
    def play(s, how, p, k, k2=0):
        on = dict(PLAN=p); known = base[p][2]; bad = []; mine = set(); ms = [int(x) for x in p.split(",")]; dues = {}
        def note(end=False):
            log = open(s.f + "/log").read(); s.unplanned = getattr(s, "unplanned", []) + [l.split()[1] for l in log.splitlines() if l.startswith("unplanned")]
            if "stranded" in log: bad.append("a row that waits is in neither answer, and the job may go")
            for r in rows(s, "number, state, due"):
                if r[1] == 4: dues[r[0]] = r[2]; mine.add("stopped while a row waits")
        if how == "number":  # a caller cannot use the number of a planned call, nor ask for one
            x = Ask(planned_number("n-a", 1), "order", "mine"); s.run([s.send(x, 0, kind) for kind in ("send", "attach", "peek", "cancel")] + again(s, ORDERS), SETTLE=1, **on)
            if any(l.get("fault") != "refused" for l in s.heard(x.number)) or len(s.heard(x.number)) != 4: bad.append("a caller may use the number of a planned call")
            s.moment_names = {"refused"}; return bad + s.wrong
        if how == "fenced":  # somebody else has started this actor: the old server cancels nothing
            s.run(again(s, ORDERS), MEDDLE=k, MEDDLE_SQL=MEDDLED, UNPLAN=k, **on); db = sqlite3.connect(s.f + "/db"); q = lambda x: db.execute(x).fetchall()
            if q("SELECT 1 FROM sqlite_master WHERE name = '_sim_then'") and q("SELECT 1 FROM _sim_then") and q("SELECT number, state, step FROM _calls ORDER BY 1") != q("SELECT * FROM _sim_then ORDER BY 1"): bad.append("a server wrote after another had started")
            if "unplanned 0" in open(s.f + "/log").read(): s.moment_names = {"cancelled by an old server"}
            db.close(); return bad + s.wrong
        if how in ("lost", "refused"): s.run(again(s, ORDERS), LOSE=f"{k}:{how}", **on)
        elif how == "probe": s.run(again(s, ORDERS), PROBE=k, SETTLE=1, **on)
        elif how == "phantom":  # the table hears of a row that was never written: one look, and nothing else changes
            s.run(again(s, ORDERS), PHANTOM=f"{k}:{200 if k % 2 else 0}", SETTLE=1, **on); mine |= {"told of a row that is not there"} if "phantom" in open(s.f + "/log").read() else set()
            if int(s.log["jobs"]): bad.append("a row that is not there keeps the job")
        elif how == "leave": s.run(again(s, ORDERS), LEAVE=k, **on)
        elif how == "sleep": s.run(again(s, ORDERS), SLEEP=k, FROZEN_SLEEP_REMOVES_JOB=1, **on)
        elif how == "cancel":
            s.run(again(s, ORDERS), UNPLAN=k, **on)
            if {l["call"] for l in s.heard() if not l.get("fault")} != {a.number for a in ORDERS}: bad.append("a cancel stops the other calls")
        elif how == "live": s.run(again(s, ORDERS), SETTLE=1, **on)
        else: s.run(again(s, ORDERS), k, **on)
        note()
        if how == "live":  # an awake actor starts its planned calls in time
            took = {l["call"]: l["wall_ns"] for l in s.lines if l["event"] == "accepted"}
            if any(not 0 <= took[planned_number(a, i + 1)] - START - m * 10**6 < 10**9 for a in ("n-a", "n-c") for i, m in enumerate(ms)): bad.append("a planned call of an awake actor starts too late or too early")
        if how == "copy":  # a copy does not run what the original has planned
            if not dues: return bad + s.wrong
            old = rows(s); s.run([s.send(Ask("n-own", "order", "own"))], SETTLE=1, ACTOR_ID="copy", PROBE=1)
            if [r for r in rows(s) if r[0] != "n-own"] != old or any("later" in x for x in counts(s)): bad.append("a copy went on with what the original has planned")
            if "page 1" in open(s.f + "/log").read(): bad.append("a copy lists what the original has planned")
            s.moment_names = {"a copy with a planned row"}; return bad + s.wrong
        hit = None
        if how in ("due", "place", "input") and dues:
            hit = sorted(dues)[k % len(dues)]; db = sqlite3.connect(s.f + "/db")
            if how == "due": db.execute("UPDATE _calls SET due = due - 1 WHERE number = ?", (hit,))
            else: db.execute(f"UPDATE _calls SET {how} = CAST(substr({how}, 1, 10) || x'07' || substr({how}, 12) AS BLOB) WHERE number = ?", (hit,))
            db.commit(); db.close(); s.lines.append(dict(writer="driver", event="damaged", call=hit, wall_ns=s.clock)); mine.add("a damaged planned row")
        if how == "early":  # the first question of a start, before the table has read anything
            if not dues: return bad + s.wrong
            s.run([], EARLY=1, DURABLE=1, **on); said = open(s.f + "/log").read(); mine.add("asked before the start")
            if "early " + min(dues, key=lambda x: (dues[x], x)) not in said: bad.append("the earliest row is not found before the start")
            s.run([], EARLY=1, DURABLE=1, ACTOR_ID="copy", **on)
            if "early none" not in open(s.f + "/log").read(): bad.append("a copy finds a row of the original before its start")
        # Nobody visits any more. A call that has not planned yet does so now.
        if how == "elsewhere" and not [r for r in rows(s) if r[1] == 0]: s.image = os.environ.get("OTHER", ROOT + "/build/images/calls-other.elf"); mine.add("taken up by another image") if dues else 0
        if k2: s.run([], k2, SETTLE=1, **on); note()
        s.run([], SETTLE=1, **on); note(); left = [r for r in rows(s) if r[1] in (0, 4)]
        if left: bad.append("a planned call was stranded" if any(r[0].startswith("due:") for r in left) else "a call was stranded")
        if int(s.log["jobs"]) and rows(s): bad.append("the repeating job was not removed")
        s.image = IMAGE; s.run(again(s, ORDERS), SETTLE=1, **on); note(); ran = counts(s); then = {r[0]: r[1] for r in rows(s)}
        asks = later(p); took = {l["call"]: l["wall_ns"] for l in s.lines if l["event"] == "accepted" and l["call"].startswith("due:")}
        for a in asks:
            n = ran.get(a.input["text"], 0); st = then.get(a.number)
            if st == 3 and "1" in s.unplanned:
                mine.add("cancelled")
                if n: bad.append("a planned call that was cancelled ran")
            elif a.number == hit:
                if n or st != 2: bad.append("a damaged planned call ran, or its end is not recorded")
                if (hit, "damaged") not in [(c, w.split()[0]) for c, w in s.refused]: bad.append("a damaged row was not reported")
            elif n != 1 or st != 1: bad.append(f"a planned call ran {n} times")
            if a.number in took and a.number in dues and took[a.number] < dues[a.number]: bad.append("a planned call started before its time")
        if how == "cancel":
            if "1" in s.unplanned and 3 not in then.values(): bad.append("a cancel was told and is not recorded")
            if "0" in s.unplanned: mine.add("cancelled too late"); bad += ["a cancel was refused and the call did not run"] * (3 in then.values())
        if set(then) - {a.number for a in asks + ORDERS}: bad.append("a planned call has another number")
        judged = s.judge(ORDERS + [a for a in asks if then.get(a.number) == 1], plain={x: v for x, v in known.items() if then.get(x) == 1}); s.moment_names = set(s.moment_names) | mine; return bad + judged
    n = {p: base[p][0] for p in PLANS}; c = base["400"][1]; w = "400,30000"
    return ([("number", "0", 0)] + [("live", p, 0) for p in PLANS] + [("stop", p, k) for p in PLANS for k in range(1, n[p] + 1)] + [("twice", p, k, j) for p in ("400", "100000") for k in range(1, n[p] + 1, 13) for j in range(1 + k % 11, n[p] + 1, 11)]
            + [(h, "400", k) for h in ("lost", "refused") for k in range(1, c + 1)] + [("probe", p, k) for p in PLANS for k in range(1, n[p] + 1, 2)] + [(h, w, k) for h in ("leave", "sleep", "cancel", "phantom") for k in range(1, n[w] + 1)] + [("sleep", w, "idle")] + [("elsewhere", "100000", n["100000"] * 4 // 5, j) for j in range(1, n["100000"] - 80)] + [("cancel", "0", k) for k in range(1, n["0"] + 1, 2)]
            + [(h, "100000", k) for h in ("early", "copy", "due", "place", "input", "elsewhere", "fenced") for k in range(1, n["100000"] + 1, 3)]), play, ["asked before the start", "told of a row that is not there", "stopped while a row waits", "cancelled", "cancelled too late", "a damaged planned row", "a copy with a planned row", "taken up by another image", "cancelled by an old server", "refused"]


def m_later():
    WAITS = (0, 400, 30_000, 100_000, 900_000); on = dict(FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1)
    def asks(ms, plain): return [Ask("n-a", "remind", "a", wait_ms=ms, after=3, how="fine"), Ask("n-b", "remind", "b", wait_ms=ms * 2, after=3, how="fine")]
    def go(s, ms, plain, ask=True, **env): return s.run([s.send(a, numbered=not plain) for a in asks(ms, plain)] if ask else [], **on, **(dict(DURABLE=1) if plain else {}), **env)
    def play(s, how, ms, plain, k, k2=0):
        if how == "told":  # the test actor of tests/everypoint goes on after every refusal, and writes down what it hears
            s.actor = "probe"; s.image = ROOT + "/build/images/probe.elf"; s.loose = ("n-p",); a = Ask("n-p", "badplan" if k == 9 else "plan", ""); a.input = "400"
            s.run([s.send(a, numbered=not plain)], SETTLE=3600, **on, **({"TURNDOWN": k} if k in (1, 2) else {}), **(dict(DURABLE=1) if plain else {}))
            db = sqlite3.connect(s.f + "/db"); said = [w for w, in db.execute("SELECT what FROM log ORDER BY id")]; db.close(); no = "told sqlite.remote_execution_failed"; s.moment_names = {"a plan that is refused"}
            want = ["P0"] + (["told wall.bad_arguments", "told wall.not_offered", "told wall.bad_time", "told wall.bad_time"] if k == 9 else [no if k == 1 else "P1", no if k == 2 else "P2"])
            table = {r[0] for r in rows(s) if r[0].startswith("due:")}; numbers = {w[3:] for w in said if w[:2] in ("P1", "P2")}
            db = sqlite3.connect(s.f + "/db"); lives = db.execute("SELECT max(life) FROM _life").fetchone()[0]; db.close()
            return s.wrong + ["a refusal is taken for a failure of the storage"] * (lives != 1) + ["a refusal is not heard, or not as one"] * ([w if w[0] == "t" else w[:2] for w in said] != want) + ["the program has another number than the table"] * (table != numbers)
        if how == "just due":  # others are planned at the moment when the first becomes due. Each starts in time by the table's own timer, wherever the job has gone
            s.actor = "careless"; s.used = (); s.loose = tuple(f"n-{i}" for i in range(4)) if plain else (); start = {}
            a = [Ask(f"n-{i}", "remind", f"p{i}", wait_ms=ms if i == 0 else 60_000 * i, after=3, how="fine") for i in range(4)]
            s.run([s.send(x, "+0" if i == 0 else f"+{max(0, ms + k + (i - 1) * k2)}", numbered=not plain) for i, x in enumerate(a)], SETTLE=3600, **on, **(dict(DURABLE=1) if plain else {}))
            first = sorted((l["wall_ns"] - START) / 1e6 for l in s.lines if l["event"] == "accepted" and l["call"].startswith("due:")); s.moment_names = {"planned just as another is due"}
            want = sorted([ms] + [max(0, ms + k + (i - 1) * k2) + 60_000 * i for i in (1, 2, 3)])
            if len(first) != 4: return s.wrong + [f"{len(first)} of 4 planned calls started"]
            return s.wrong + ["a planned call started before its time"] * any(f < w - 1 for f, w in zip(first, want)) + [f"a due call waited while others were planned"] * any(f > w + 200 for f, w in zip(first, want))
        if how == "due dies":  # the server dies while a call is due and others are planned: the job may not have moved on, so it starts within one shortest period
            s.actor = "careless"; s.used = (); s.loose = tuple(f"n-{i}" for i in range(4)) if plain else ()
            a = [Ask(f"n-{i}", "remind", f"p{i}", wait_ms=ms if i == 0 else 60_000 * i, after=3, how="fine") for i in range(4)]
            s.run([s.send(x, "+0" if i == 0 else f"+{ms + k}", numbered=not plain) for i, x in enumerate(a)], k2, **on, **(dict(DURABLE=1) if plain else {}))
            due = [r[2] for r in rows(s, "number, state, due") if r[1] == 4]; died = s.clock - 1_000_000_000
            if not due or min(due) > died + 1_000_000_000: return s.wrong  # nothing was due when it died
            s.run([], SETTLE=3600, **on, **(dict(DURABLE=1) if plain else {})); s.moment_names = {"died while a call was due"}
            took = min((l["wall_ns"] for l in s.lines if l["event"] == "accepted" and l["call"].startswith("due:")), default=None)
            return s.wrong + (["a call that was due was stranded"] if took is None else [f"a call that was due started more than 8 s late"] * (took - min(due) > 8 * 10**9))
        if how in ("page late", "page late, more"):  # nothing is open and the server asks for the earliest row; the answer comes when that row has begun and is on no page any more
            s.actor = "careless"; s.used = (); s.loose = ("n-a", "n-b", "n-c") if plain else (); more = dict(on, **(dict(LATER=1) if "more" in how else {}), **(dict(DURABLE=1) if plain else {}))
            s.run([s.send(Ask("n-a", "remind", "a", wait_ms=400, after=3, how="fine"), 0, numbered=not plain), s.send(Ask("n-b", "remind", "b", wait_ms=ms, after=3, how="fine"), 0, numbered=not plain)] + ([s.send(Ask("n-c", "remind", "c", wait_ms=900_000, after=3, how="fine"), 0, numbered=not plain)] if "more" in how else []), k, PAGELATE=1, SETTLE=3600, **more); log = open(s.f + "/log").read()
            if "page late" in log: s.moment_names = {"a call began while the server asked for the earliest"}
            bad = ["the job went while a call was open"] * ("gone while open" in log) + ["the job got a long period while a call was open"] * ("slow while open" in log); s.run([], SETTLE=3600, **more)
            return s.wrong + bad + ["a call was stranded"] * bool([r for r in rows(s) if r[1] in (0, 4)])
        if how == "answer late":  # the rows that are due are read, and the answer comes when one of these calls has ended, or when another was planned since
            s.actor = "careless"; s.used = (); s.loose = tuple(f"n-{i}" for i in range(3)) if plain else (); until = ms if ms == "end" else str(ms); waits = (0, 0, 300)
            s.run([s.send(Ask(f"n-{i}", "remind", f"p{i}", wait_ms=w, after=3, how="fine"), f"+{i * k}", numbered=not plain) for i, w in enumerate(waits)], SETTLE=3600, ANSWERLATE=f"{k2}:{until}", **on, **(dict(DURABLE=1) if plain else {}))
            if "answer late" not in open(s.f + "/log").read(): return s.wrong
            s.moment_names = {"an answer that is older than " + ("the end of its call" if ms == "end" else "a new plan")}; first = sorted((l["wall_ns"] - START) / 1e6 for l in s.lines if l["event"] == "accepted" and l["call"].startswith("due:"))
            db = sqlite3.connect(s.f + "/db"); ran = collections.Counter(n for n, in db.execute("SELECT name FROM done")); lives = db.execute("SELECT max(life) FROM _life").fetchone()[0]; db.close(); bad = []
            if any(ran[f"p{i} later"] != 3 for i in range(3)) or len(first) != 3: bad.append(f"a planned call did not run once: {sorted(ran.items())}")
            if lives != 1: bad.append("the server gave the actor up")
            if len(first) == 3 and first[-1] > 2 * k + 300 + (6000 if ms == "end" else ms) + 200: bad.append("a call that was planned while the table was read was forgotten until the next beat")
            return s.wrong + bad
        if how in ("forgotten", "forgotten, one open"):  # the server's memory has lost the time of a due row: its job finds the row in the table, also while another call is open
            s.actor = "careless"; s.used = (); s.loose = ("n-a", "n-b", "n-c") if plain else (); busy = "open" in how
            s.run([s.send(a, numbered=not plain) for a in asks(ms, plain)] + ([s.send(Ask("n-c", "work", "c", wait_ms=200_000, after=3, how="fine"), 0, numbered=not plain)] if busy else []), FORGET=1, SETTLE=3600, **on, **(dict(DURABLE=1) if plain else {}))
            if "forgot" in open(s.f + "/log").read(): s.moment_names = {"a due row that the memory has lost"}
            began = collections.Counter(l["call"] for l in s.lines if l["event"] == "accepted" and l["call"].startswith("due:")); at = {l["call"]: l["wall_ns"] for l in s.lines if l["event"] == "accepted" and l["call"].startswith("due:")}
            db = sqlite3.connect(s.f + "/db"); ran = collections.Counter(n for n, in db.execute("SELECT name FROM done")); db.close()
            if busy and ran["c"] != 3: s.wrong.append("the call beside it did not end")
            return s.wrong + ["a planned call whose time was forgotten never started"] * (len(at) < 2) + ["a planned call ran twice"] * any(ran[t + " later"] != 3 for t in "ab" if len(at) == 2) + ["it started too late"] * any(t > START + (ms * 2 + 22_000) * 10**6 for t in at.values())
        bad = []; mine = set(); dues = {}; period = 0; s.actor = "careless"; s.used = (); s.loose = ("n-a", "n-b") if plain else ()
        def note():
            db = sqlite3.connect(s.f + "/db"); q = lambda x: db.execute(x).fetchall()
            waits = [r for r in rows(s, "number, state, due") if r[1] == 4]; dues.update({r[0]: r[2] for r in waits}); jobs = q("SELECT every, next FROM _sim_jobs")
            if waits and len(jobs) != 1: bad.append("a call waits for later and there is no job")
            if waits: mine.add("stopped while a call waits")
            if any(j[0] > 60_000 for j in jobs): mine.add("a job for much later")
            nonlocal period; period = max([period] + [j[0] for j in jobs])
            db.close()
        if how in ("lost", "refused"): go(s, ms, plain, LOSE=f"{k}:{how}")
        elif how == "leave": go(s, ms, plain, LEAVE=k)
        elif how == "sleep": go(s, ms, plain, SLEEP=k)
        elif how == "live": go(s, ms, plain, SETTLE=3600)
        else: go(s, ms, plain, kill=k)
        note()
        if k2: go(s, ms, plain, False, kill=k2, SETTLE=3600); note()
        go(s, ms, plain, False, SETTLE=3600); note()  # nobody visits: only the job wakes the actor
        db = sqlite3.connect(s.f + "/db"); q = lambda x: db.execute(x).fetchall()
        if [r for r in rows(s) if r[1] in (0, 4)] or (plain and q("SELECT 1 FROM sqlite_master WHERE name = '_frozen'") and q("SELECT 1 FROM _frozen")): bad.append("a call was stranded")
        if q("SELECT 1 FROM _sim_jobs WHERE known = 1"): bad.append("the repeating job was not removed")
        db.close()
        if not plain: go(s, ms, plain, SETTLE=3600); note()
        ran = collections.defaultdict(list); db = sqlite3.connect(s.f + "/db")
        for name, step in db.execute("SELECT name, step FROM done ORDER BY id").fetchall() if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'done'").fetchall() else []: ran[name].append(step)
        db.close(); begun = [a for a in asks(ms, plain) if ran[a.input["text"]]]
        if not plain and len(begun) < 2: bad.append("a call that plans did not run")
        for a in begun:
            if ran[a.input["text"]] != [0, 1]: bad.append("a call that plans did not end")
            if ran[a.input["text"] + " later"] != [0, 1, 2]: bad.append(f"a planned call wrote {ran[a.input['text'] + ' later']}")
        table = {r[0]: r[1] for r in rows(s)}; planned = {x for x in table if x.startswith("due:")}
        if len(planned) != len(begun) or any(table[x] != 1 for x in planned): bad.append("not one planned row that has ended for each call that plans")
        if not plain and planned != {planned_number(a.number, 2) for a in begun}: bad.append("a planned call has another number")
        for l in s.lines:
            if l["event"] == "accepted" and l["call"] in dues:
                late = (l["wall_ns"] - dues[l["call"]]) / 1e9; s.late = max(getattr(s, "late", 0), late)
                if late < 0: bad.append("a planned call started before its time")
                most = 1 if how == "live" else max(34, period / 1000 + 2) if k2 else 17  # a server that dies just when the job has fired costs one period of the job, and that can be a long one
                if late > most: bad.append(f"a planned call started more than {most} s late")
        if not plain: bad += s.judge(asks(ms, plain) + [Ask(planned_number(a.number, 2), "work", a.input["text"] + " later", after=3, how="fine") for a in begun])
        s.moment_names = set(getattr(s, "moment_names", ())) | mine; return bad + s.wrong
    jobs = [("just due", ms, plain, k, gap) for plain in (0, 1) for ms in (400, 9_000, 20_000) for k in (-20, -3, -2, -1, 0, 1, 2, 3, 20) for gap in (0, 1, 5000)]
    jobs += [("due dies", 4_000, plain, k, m) for plain in (0, 1) for k in (-1, 0, 1) for m in range(1, 200, 2)]
    jobs += [("page late", ms, plain, k) for plain in (0, 1) for ms in (5_200, 10_300) for k in range(0, 200)]
    jobs += [("page late, more", ms, plain, k) for plain in (0, 1) for ms in (5_200, 10_300) for k in range(0, 260, 2)]
    jobs += [(h, ms, plain, 0) for h in ("forgotten", "forgotten, one open") for plain in (0, 1) for ms in (400, 5_200, 9_000, 30_000)]
    jobs += [("answer late", ms, plain, k, nth) for ms in ("end", 50, 150) for plain in (0, 1) for k in (0, 1, 3, 6, 10, 20) for nth in (1, 2, 3)]
    jobs += [("told", 0, plain, k) for plain in (0, 1) for k in (0, 1, 2, 9)]
    for plain in (0, 1):
        for ms in WAITS:
            with tempfile.TemporaryDirectory() as f: s = Story(f, "careless"); go(s, ms, plain, SETTLE=3600); n, c = s.moments(), int(s.log["commits"])
            with tempfile.TemporaryDirectory() as f: s = Story(f, "careless"); go(s, ms, plain); n1 = s.moments()
            jobs += [("live", ms, plain, 0)] + [("stop", ms, plain, k) for k in range(1, n1 + 1, 3 if ms in (30_000, 900_000) else 1)]
            if ms in (400, 100_000): jobs += [(h, ms, plain, k) for h in ("lost", "refused") for k in range(1, c + 1)] + [(h, ms, plain, k) for h in ("leave", "sleep") for k in range(1, n1 + 1)] + [("sleep", ms, plain, "idle")] + [("twice", ms, plain, k, j) for k in range(1, n1 + 1, 7) for j in range(1 + k % 5, 60, 5)]
    return jobs, play, ["an answer that is older than the end of its call", "an answer that is older than a new plan", "a call began while the server asked for the earliest", "a due row that the memory has lost", "planned just as another is due", "a plan that is refused", "stopped while a call waits", "a job for much later"]


COLUMNS = "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended"
def m_sealed():
    n, _, known, _ = undisturbed(ORDERS); other = "77" * 32; first, second = KEY.split(","); names = {a.number: a for a in ORDERS}
    everything = lambda s: rows(s, COLUMNS + ", seal")
    def lengths(s): return {len(r[-1]) for r in everything(s) if r[-1]}
    def play(s, how, k, x=0):
        bad = []; mine = set(); plain = how in ("switched on", "no seal")
        if how == "changed":  # one byte or one number of a row in an open call: all of the seal and of the owner, and some of the rest
            s.run(again(s, ORDERS), k); hit = next((r for r in everything(s) if r[3] == 0 and r[4] > 0), None)
            if not hit: return ["no open call to change"]
            sizes = [(i, len(v.encode() if isinstance(v, str) else v)) if isinstance(v, (bytes, str)) else (i, 0 if v is None else 8) for i, v in enumerate(hit)]; places = [(i, at) for i, m in sizes if i not in (0, 3) for at in range(0, m, 1 if m < 70 else m // 40)]
            for i, at in places[x::12]:
                v = hit[i]
                if isinstance(v, int): new = v ^ 1 << 8 * at if at < 7 else v ^ 1
                else: b = bytearray(v.encode() if isinstance(v, str) else v); b[at] ^= 1 << (at + i) % 7; new = b.decode("latin1") if isinstance(v, str) else bytes(b)
                shutil.copy(s.f + "/db", s.f + "/keep"); db = sqlite3.connect(s.f + "/db"); name = (COLUMNS + ", seal").split(", ")[i]
                db.execute(f"UPDATE _calls SET {name} = ? WHERE number = ?", (new, hit[0])); db.commit(); db.close(); before = everything(s)
                s.run([], SETTLE=1); after = next(r for r in everything(s) if r[0] == hit[0]); was = next(r for r in before if r[0] == hit[0])
                stays = (name == "owner" and at < 16) or (name == "seal" and at < 8)  # another namespace, or a key that is not here
                if stays and after != was: bad.append(f"a row that this server cannot judge was changed ({name})")
                if not stays and (after[3], after[9]) != (2, "damaged"): bad.append(f"a changed row is not recorded as damaged ({name})")
                for f in ("/db-wal", "/db-shm"):
                    if os.path.exists(s.f + f): os.remove(s.f + f)
                shutil.move(s.f + "/keep", s.f + "/db")
            s.moment_names = {"changed"}; return bad + s.wrong
        if how == "cut":  # one text or blob of an open call is cut short, to nothing, to its half or by its last byte: the call ends as damaged, whoever asks hears that, and its neighbours go on
            env = dict(FROZEN_KEY=None) if x else {}; s.run(again(s, ORDERS), k, **env); hit = next((r for r in everything(s) if r[3] == 0 and r[4] > 0), None)
            if not hit: return ["no open call to cut"]
            for i, v in enumerate(hit):
                name = (COLUMNS + ", seal").split(", ")[i]
                if i == 0 or not isinstance(v, (bytes, str)) or not v: continue
                for size in sorted({0, len(v) // 2, len(v) - 1}) if name != "seal" else [0, 1, 20, 31, 33, 39]:  # no kind of seal has fewer than 40 bytes, but the plain sum of 32: docs/seal.md
                    shutil.copy(s.f + "/db", s.f + "/keep"); db = sqlite3.connect(s.f + "/db"); db.execute(f"UPDATE _calls SET {name} = ? WHERE number = ?", ((v + bytes(40))[:size] if name == "seal" else v[:size], hit[0])); db.commit(); db.close(); at = len(s.lines)
                    try: s.run([s.send(names[hit[0]])], SETTLE=1, **env)
                    except RuntimeError as e: bad.append(f"the server died of a row whose {name} is cut to {size} bytes: {str(e)[:8]}")
                    else:
                        if {r[0]: (r[3], r[9]) for r in everything(s)} != {r[0]: (2, "damaged") if r[0] == hit[0] else (1, None) for r in everything(s)}: bad.append(f"a cut row is not recorded as damaged, or a neighbour did not end ({name}, {size})")
                        if [(l.get("fault") or "")[:12] for l in s.lines[at:] if l["event"] == "heard" and l["call"] == hit[0]] != ["call.damaged"]: bad.append(f"its caller does not hear that it was damaged ({name}, {size})")
                    for f in ("/db-wal", "/db-shm"):
                        if os.path.exists(s.f + f): os.remove(s.f + f)
                    shutil.move(s.f + "/keep", s.f + "/db")
            s.moment_names = {"cut"}; return bad
        if how == "moved":  # a good row under another number, or of another actor
            s.run(again(s, ORDERS), k, **(dict(ACTOR_ID="else") if x == "actor" else dict(NAMESPACE="else") if x == "namespace" else {})); open_ = [r for r in everything(s) if r[3] == 0 and r[4] > 0]
            if not open_: return s.wrong
            hit = open_[0]; row = list(hit[:-1]); db = sqlite3.connect(s.f + "/db")
            if x == "number": row[0] = "n-z"; db.execute("UPDATE _calls SET number = 'n-z' WHERE number = ?", (hit[0],))
            else: row[2] = sealing.space("one") + sealing.space("a1"); db.execute("UPDATE _calls SET owner = ? WHERE number = ?", (row[2], hit[0]))
            db.commit(); db.close(); data = counts(s); s.run([], SETTLE=1); after = next(r for r in everything(s) if r[0] == row[0]); s.moment_names = {"moved"}
            if (after[3], after[9]) != (2, "damaged"): bad.append("a row in another's place is not recorded as damaged")
            t = names[hit[0]].input["text"]
            if counts(s).get(t, 0) != data.get(t, 0): bad.append("a row in another's place went on")
            return bad + s.wrong
        if how == "resealed":  # by the format of docs/seal.md, from here: the test knows it, and only the right use of the right key counts
            s.run(again(s, ORDERS), k); open_ = [r for r in everything(s) if r[3] == 0 and r[4] > 0]
            if not open_: return s.wrong
            hit = open_[0]; db = sqlite3.connect(s.f + "/db")
            if row_seal(hit[:-1]) != hit[-1]: bad.append("a row is not sealed as docs/seal.md says")
            db.execute("UPDATE _calls SET seal = ? WHERE number = ?", (row_seal(hit[:-1], SECOND if x == "second key" else FIRST, "row" if x == "as a row" else "call"), hit[0])); db.commit(); db.close(); s.run([], SETTLE=1)
            after = next(r for r in everything(s) if r[0] == hit[0]); s.moment_names = {"resealed"}
            if after[3] != (2 if x == "as a row" else 1): bad.append(f"sealed with the {x}: the call has state {after[3]}")
            return bad + s.wrong
        if how == "planned":  # a call that waits for later, under a key that is not here when its time comes
            on = dict(PLAN="100000"); s.run(again(s, ORDERS), k, **on); before = [r for r in everything(s) if r[3] == 4]; data = counts(s)
            if not before: return s.wrong
            s.run([], SETTLE=500, FROZEN_KEY=other, **on)  # the job fires more than once after that time
            if [r for r in everything(s) if r[0] in [b[0] for b in before]] != before or counts(s) != data: bad.append("a planned row that this server cannot judge was changed, or its call ran")
            if not int(s.log["jobs"]): bad.append("a planned row that this server cannot judge lost its wake-up")
            s.run([], SETTLE=1, **on)
            if any(r[3] != 1 for r in everything(s) if r[0] in [b[0] for b in before]): bad.append("a planned call does not start when the key is back")
            s.moment_names = {"planned"}; return bad + s.wrong
        start = dict(FROZEN_KEY=None) if plain else {}
        s.run(again(s, ORDERS), k, **start); before = everything(s); open_ = [r[0] for r in before if r[3] == 0]; closed = [r[0] for r in before if r[3] in (1, 2)]; data = counts(s)
        if before and lengths(s) != {32 if plain else 40}: bad.append(f"rows have seals of {lengths(s)} bytes")
        if how in ("other key", "no key", "no seal"):  # nothing is written and nothing goes on, whoever asks
            env = dict(FROZEN_KEY={"other key": other, "no key": None, "no seal": KEY}[how]); held = open_ + closed; why = "no_seal" if plain else "other_key"
            at = len(s.lines)
            s.run([s.send(names[c], 0, kind) for c in held for kind in ("send", "attach", "peek", "cancel")], **env)
            if everything(s) != before or counts(s) != data: bad.append("a server that cannot judge the rows changed something")
            if held and any(not (l.get("fault") or "").startswith("unknown") for l in s.lines if l["event"] == "heard" and l["wall_ns"] > START + 0 and l["call"] in held and l["server"] == f"s{s.servers}"): bad.append("a caller heard something about a row that this server cannot judge")
            sent = {(l["call"], l["attempt"]): l["wall_ns"] for l in s.lines[at:] if l["event"] == "sent"}; got = {(l["call"], l["attempt"]): l["wall_ns"] for l in s.lines[at:] if l["event"] in ("heard", "gave_up")}
            if any(got[w] - t > 10**10 for w, t in sent.items()): bad.append("who asks about a row that stays hears it only when the wait is over")  # "unknown" too is an answer that is due at once
            if open_ and not int(s.log["jobs"]): bad.append("a row that this server cannot judge lost its wake-up")
            if any((c, why) not in [(a, w.split(":")[0].split(";")[0]) for a, w in s.refused] for c in held): bad.append("a row that stays is not named in the log")
            if how == "no key" and any("No FROZEN_KEY is set here" not in w for c, w in s.refused if c in held): bad.append("the log does not say that the key is missing")
            if held: mine.add(how)
            if plain: s.run([], SETTLE=1, FROZEN_UNSEALED=1)
            elif x: s.run([], x); s.run([], SETTLE=1)
            else: s.run([], SETTLE=1)  # the key is back, and nobody asks
        elif how == "switched on":
            s.run([], x, FROZEN_UNSEALED=1); s.run([], SETTLE=1, FROZEN_UNSEALED=1)
            if open_: mine.add("switched on")
            if any(len(r[-1]) != 40 for r in everything(s) if r[0] in open_): bad.append("a call that ends under the key has no seal")
        elif how == "rotated":  # every server gets OLD,NEW, then NEW,OLD, then NEW. Both ways round nothing is lost
            old, new = first, other; order = {"in order": (f"{old},{new}", f"{new},{old}"), "too early": (new, f"{new},{old}")}[x[0]]
            s.run([], x[1], FROZEN_KEY=order[0]); s.run([], SETTLE=1, FROZEN_KEY=order[1])
            if any(r[3] == 0 for r in everything(s)): bad.append("a call does not go on after the key was changed")
            s.run([s.send(a, 0, "peek") for a in ORDERS if a.number in open_], FROZEN_KEY=f"{new},{old}"); s.run(again(s, ORDERS), SETTLE=1, FROZEN_KEY=f"{new},{old}")
            if any(sealing.key_id(bytes.fromhex(new)) != r[-1][:8] for r in everything(s) if r[0] not in open_ + closed): bad.append("a new row is not sealed with the first key")
            if open_: mine.add("rotated")
            judged = s.judge(ORDERS, plain=known); s.moment_names = set(s.moment_names) | mine; return bad + judged
        left = [r[0] for r in everything(s) if r[3] == 0]
        if left: bad.append("a call was stranded")
        s.run(again(s, ORDERS), SETTLE=1, **(dict(FROZEN_UNSEALED=1) if plain else {})); judged = s.judge(ORDERS, plain=known); s.moment_names = set(s.moment_names) | mine; return bad + judged
    middle = next(k for k in range(n // 4, n) if _open_at(k))
    return ([(h, k) for h in ("other key", "no key", "no seal") for k in range(1, n + 1, 2)] + [("other key", k, j) for k in range(2, n + 1, 16) for j in range(3, 40, 9)] + [("switched on", k, j) for k in range(1, n + 1, 5) for j in range(1 + k % 7, 60, 14)]
            + [("rotated", k, (o, j)) for o in ("in order", "too early") for k in range(1, n + 1, 5) for j in range(1 + k % 7, 60, 14)] + [("moved", k, x) for x in ("number", "actor", "namespace") for k in range(1, n + 1, 9)]
            + [("resealed", k, x) for x in ("first key", "second key", "as a row") for k in range(1, n + 1, 9)] + [("planned", 0)] + [("planned", k) for k in range(1, n + 60, 9)] + [("changed", middle, x) for x in range(12)] + [("cut", middle, x) for x in (0, 1)]), play, ["cut", "planned", "other key", "no key", "no seal", "switched on", "rotated", "moved", "resealed", "changed"]


def _open_at(k):
    """Whether a stop at this moment leaves an open call that has saved something."""
    with tempfile.TemporaryDirectory() as f:
        s = Story(f); s.run(again(s, ORDERS), k); return any(r[1] == 0 and r[2] > 0 for r in rows(s))


REFUSED = "wall.not_committed: the database refused to commit this write: a deferred foreign key is broken; nothing of it is there"
TOO_BIG = "wall.not_committed: the database refused to commit this write: it changes more than one commit can hold; nothing of it is there; split it into smaller ones"
def m_refused():
    kinds = [("ends", 0), ("ends", 1), ("ends", 2), ("goes on", 0), ("goes on", 2), ("first", 9)]; size = {}; known = {}
    def asks(kind): return [Ask("n-a", "adopt", "a", after=kind[1], how=kind[0]), Ask("n-b", "work", "b", after=3, how="fine")]
    for x in kinds: n, c, known[x], _ = undisturbed(asks(x), "careless"); size[x] = (n, c)
    def play(s, what, kind, k, k2=0):
        if what == "big":  # refused for its size: the program hears that reason, and not the other
            x = Ask("n-x", "work", "x", after=3, how="fine"); s.actor = "careless"; s.run([s.send(x)], LOSE=f"{k}:big", SETTLE=1); hit = "refused\n" in open(s.f + "/log").read(); bad = []
            s.run([s.send(x)], SETTLE=1); said = {l.get("fault") for l in s.heard() if l.get("fault") != "unknown"}; db = sqlite3.connect(s.f + "/db"); wrote = [i for i, in db.execute("SELECT step FROM done ORDER BY id")]; db.close()
            at = ({4: 0, 5: 1, 6: 2} if os.environ.get("FROZEN_JOIN_WAIT") == "1" else {4: 0, 6: 1, 7: 2}).get(k)  # its three writes. The others are a start, the accept or the save of a wait: no transaction of a write, so a doubt
            if said != {None if at is None else TOO_BIG}: bad.append(f"the caller heard {sorted(map(str, said))}")
            if wrote != list(range(3 if at is None else at)): bad.append(f"it wrote {wrote}")
            s.moment_names = {"a commit was refused for its size"} if hit else (); return bad + s.wrong
        s.actor = "careless"; s.used = (); mine = asks(kind); how, after = kind; first = again(s, mine); env = dict(LOSE=f"{k}:{what}") if what in ("lost", "refused", "disk", "wrong", "lostdead", "refuseddead") else dict(LEAVE=k) if what == "leave" else {}
        if what == "cancel": first.append(s.send(mine[0], k, "cancel"))
        if what == "moved": env = dict(MEDDLE=k, MEDDLE_SQL="BEGIN IMMEDIATE; CREATE TABLE _sim_before AS SELECT life FROM _life; " + MEDDLE["life"] + "; CREATE TABLE _sim_then AS SELECT number, state, step FROM _calls; COMMIT")  # the actor has another owner from this moment on. This server still hears the refusal of its own SQLite
        s.run(first, k if what == "stop" else 0, **env); hit = "refused\n" in open(s.f + "/log").read()
        def ask(q): db = sqlite3.connect(s.f + "/db"); r = db.execute(q).fetchall(); db.close(); return r
        bad = []
        if what == "moved" and ask("SELECT 1 FROM sqlite_master WHERE name = '_sim_then'") and ask("SELECT 1 FROM _sim_before"):
            then = {r[0]: r[1:] for r in ask("SELECT * FROM _sim_then")}; now = {r[0]: r[1:] for r in ask("SELECT number, state, step FROM _calls")}
            if then != now: bad.append("an old owner wrote")
            if any(l.get("fault") == REFUSED for l in s.heard("n-a")) and now.get("n-a", (0,))[0] != 2: bad.append("an old owner told a refusal that is not saved")
            if hit and now.get("n-a", (0,))[0] == 0: s.moment_names = {"an old owner's commit was refused"}
        named = getattr(s, "moment_names", set())
        if what == "live":
            if ask("SELECT life FROM _life") != [(1,)]: bad.append("the actor's calls began a new life")
            if any(l.get("fault") == "unknown" for l in s.heard()) or len(s.heard()) != 2: bad.append("a caller got no answer")
        if k2: s.run([], k2)
        s.run([], SETTLE=1); bad += ["a call was stranded"] * bool([r for r in rows(s) if r[1] == 0])
        late = Ask("n-c", "work", "c", after=3, how="fine"); s.run(again(s, mine) + [s.send(late)], SETTLE=1); s.run(again(s, mine) + [s.send(mine[0], 0, "attach")], SETTLE=1)
        said = {l.get("fault") for l in s.heard("n-a") if l.get("fault") not in history.TURNED_AWAY}; gone = what == "cancel" and any((f or "").startswith("call.cancelled") for f in said)
        if not gone and said != {None if how == "goes on" else REFUSED}: bad.append(f"the caller heard {sorted(map(str, said))}")
        for a in (mine[1], late):
            if {l.get("fault") for l in s.heard(a.number) if l.get("fault") not in history.TURNED_AWAY} != {None}: bad.append("the call beside it got no answer")
        wrote = [x for x, in ask("SELECT step FROM done WHERE name = 'a' ORDER BY id")]; want = [] if how == "first" else list(range(after + 1)) if how == "ends" else [0, 1, 2]; children = ask("SELECT parent FROM children")
        if wrote != want and not (gone and wrote == want[:len(wrote)]): bad.append(f"it wrote {wrote}")
        if children != ([(7,)] if how == "goes on" else []) and not (gone and not children): bad.append(f"{len(children)} children")
        s.moment_names = set(); judged = s.judge(mine[1:] + [late] if gone else mine + [late], plain={} if gone else known[kind]); s.moment_names = set(s.moment_names) | named | ({"a commit was refused"} if hit else set())
        return bad + judged
    jobs = []
    for x in kinds:
        n, c = size[x]; few = 1 if x in (("ends", 1), ("goes on", 0)) else 3
        jobs += [("live", x, 0)] + [("stop", x, k) for k in range(1, n + 1)] + [("stop", x, k, j) for k in range(8, n + 1, few) for j in range(1 + k % STEP, 50, STEP)]
        jobs += [(h, x, k) for h in ("lost", "refused", "disk", "wrong", "lostdead", "refuseddead") for k in range(1, c + 1)] + [(h, x, k) for h in ("cancel", "leave") for k in range(1, n + 1, few)] + [("moved", x, k) for k in range(1, n + 1)]
    jobs += [("big", ("", 0), k) for k in range(1, 8)]
    return jobs, play, ["a commit was refused for its size", "a commit was refused", "an old owner's commit was refused", "a stop between commit and reply"]


FULL_AT = {"BEGIN": "a write found the queue full", "INSERT INTO _life": "a start found the queue full", "INSERT INTO _calls": "a new call found the queue full",
           "UPDATE _calls SET state = ?": "a step without a transaction found the queue full", "FROM _calls LEFT JOIN": "the open rows found the queue full",
           "FROM _calls WHERE state = 4": "the due rows found the queue full", "FROM _calls WHERE number": "somebody who fetches found the queue full"}
NO_WORDS = "wall.bad_error: the call failed, and Rivet does not accept the text of its error"
def m_numbers():
    # A number that Rivet's library would not take: the caller hears so, and nobody else notices anything.
    n, _, known, _ = undisturbed(ORDERS); bad_ones = ("\udcff", "x\udcc3", "\udcc0\udc80", "\udced\udca0\udc80", "\udcf4\udc90\udc80\udc80", "\udce2\udc82"); good = ("\u00e9", "\u20ac", "\U0001f600", "\ud7ff", "\U0010ffff")
    def play(s, k, kind):
        if kind == "words":  # Rivet refuses the words of a failure, whatever the reason: that call ends all the same, and alone
            mine = FAILS["refuse"]; s.actor = "careless"; s.run(again(s, mine), SETTLE=1, NOTEXT="account"); hit = "no text" in open(s.f + "/log").read()
            s.run(again(s, mine), SETTLE=1, NOTEXT="account"); said = {a.number: {l.get("fault") for l in s.heard(a.number)} for a in mine}; bad = list(s.wrong)
            if said != {"n-1": {NO_WORDS}, "n-2": {None}, "n-3": {NO_WORDS}}: bad.append(f"the callers heard {said}")
            if "the actor stops" in s.stderr or [r for r in rows(s) if r[1] == 0]: bad.append("the actor stopped, or a call was stranded")
            s.moment_names = ["the words of a failure were refused"] * hit; return bad
        odd = [Ask(x, "order", f"q{i}") for i, x in enumerate(bad_ones)]
        if kind == "good":
            mine = [Ask(x, "order", f"q{i}") for i, x in enumerate(good)]; s.run(again(s, mine), SETTLE=1); s.run([s.send(a, 0, "attach") for a in mine], SETTLE=1)
            return ["a good number was refused"] * (len([l for l in s.heard() if not l.get("fault")]) != 2 * len(good)) + s.wrong
        def line(i, a):  # the test calls it by another name: its own notes are texts
            p = s.send(a, k, kind).split("\t"); p[2] = f"odd{i}"; return "\t".join(p)
        s.run(again(s, ORDERS) + [line(i, a) for i, a in enumerate(odd)], SETTLE=1); told = open(s.f + "/log").read().count("told call.bad_number"); bad = list(s.wrong)
        if told != len(odd): bad.append(f"{told} of {len(odd)} heard that their number is no text")
        s.lines = [l for l in s.lines if not str(l.get("call")).startswith("odd")]; s.wrong = []
        if rows(s, "count(*)") != [(len(ORDERS),)]: bad.append("such a number has a row")
        db = sqlite3.connect(s.f + "/db"); bad += ["the actor's calls began a new life"] * (db.execute("SELECT life FROM _life").fetchall() != [(1,)]); db.close()
        return bad + s.judge(ORDERS, plain=known)
    return [(k, h) for h in ("send", "attach", "cancel", "peek") for k in range(1, n + 1, 2)] + [(0, "good"), (0, "words")], play, ["the words of a failure were refused"]


BUSY_AT = {"COMMIT": "a commit found the storage busy", "the save": "a save in a transaction found the storage busy", "the statement": "a statement of the program found the storage busy"}
def m_busy(): return m_full(":slow")  # the storage asks for a pause, for a second: the same, and also inside a transaction
def m_full(slow=""):
    # Rivet takes no more than 128 requests of an actor at a time and refuses the next. Nothing has happened then and nothing is broken, so
    # nobody may notice, however often it is said: here for a second, which is far more often than a storage may fail.
    sets = {"orders": (ORDERS, "waiter", {}), "planned": (ORDERS, "waiter", dict(PLAN="400")), "fails": (FAILS["refuse"], "careless", {}), "tells": (paced("tells"), "careless", dict(FROZEN_EFFECTS=1))}; base = {x: undisturbed(a, w, **e) for x, (a, w, e) in sets.items()}
    def play(s, what, set_, k, k2=0):
        asks, s.actor, env = sets[set_]; s.held_ns = 10**9 + (1700 if slow else 25) * 10**6; known = base[set_][2]; found = set(); bad = []
        def look():
            for l in open(s.f + "/log"):
                found.update(w for q, w in (FULL_AT | BUSY_AT).items() if l.startswith("full " + q))
        def all_told(): return len(s.heard()) == sum(l["event"] == "sent" for l in s.lines)  # on a busy machine the undisturbed run has more moments than this one, and then a cancel comes too late to be sent at all
        def quiet(n):
            db = sqlite3.connect(s.f + "/db"); life = db.execute("SELECT life FROM _life").fetchall(); db.close()
            if life != [(n,)]: bad.append("the actor's calls began a new life")
            if "the actor stops" in s.stderr: bad.append("the actor stopped")
            if any(l.get("fault") == "unknown" for l in s.heard()): bad.append("a caller heard that nobody knows")
        first = again(s, asks)
        if what == "cancel": first.append(s.send(asks[0], k + 1, "cancel"))
        if what == "look":  # only a read fails: whoever waits does not notice, unless it fails for ever
            s.run(first, SETTLE=1, LOOKFAIL=f"{k}:{k2}", **env); hit = "look failed" in open(s.f + "/log").read()
            if hit: found.add("a look at the due rows failed")
            if k2 < 7: quiet(1); bad += ["a caller got no answer"] * (not all_told())
            elif hit and "the actor stops" not in s.stderr: bad.append("it asks for ever")
        elif what == "leaves":  # the storage refuses for longer than Rivet waits for an actor that leaves: it gives up in time, and its callers hear that
            s.run(first, FULL=f"{k}:600000{slow}", LEAVE=k + k2, **env); look(); log = open(s.f + "/log").read()
            if "cut\n" in log: bad.append("Rivet cut the actor off")
            if "left " in log and "full " in log: found.add("told to leave while the storage refuses")
        elif what not in ("fetch", "gone"): s.run(first, k + k2 if what == "stop" else 0, FULL=f"{k}:1000{slow}", **env, **(dict(SETTLE=1) if what in ("live", "cancel") else {}), **(dict(LEAVE=k + k2, GRACE=(15000, 300)[k % 2]) if what == "leave" else {})); look()  # cut off while a request is put off, or not
        if what in ("live", "cancel"):
            quiet(1)
            if not all_told(): bad.append("a caller got no answer")
        if what in ("live", "leave"):  # those who fetch, at a start whose queue is full
            seen = len(s.heard()); s.run([s.send(a, 0, h) for a in asks for h in ("attach", "peek")] + [s.send(asks[0], 0, "cancel")] * (what == "live"), FULL=f"{k2}:1000{slow}", SETTLE=1, **env); look()
            if what == "live" and len(s.heard()) != seen + 2 * len(asks) + 1 or {l["call"] for l in s.heard()[seen:]} != {a.number for a in asks}: bad.append("somebody who fetches got no answer")  # "running" is not written down
            if what == "live": quiet(2)
        elif what == "fetch":  # somebody fetches an answer from an actor that is told to leave meanwhile: the answer, or at once that it is not known
            s.run(again(s, asks), SETTLE=1); seen = len(s.lines); s.run([s.send(a, 0, "attach") for a in asks], FULL=f"{k2}:1000{slow}", LEAVE=k2 + k, GRACE=300, PLAN="400"); look()
            new = [l["event"] for l in s.lines[seen:] if l["writer"] == "driver"]; unknown = open(s.f + "/log").read().count("told call.unknown")
            if new.count("heard") + unknown != new.count("sent"): bad.append("somebody who fetches got no answer")
            if unknown: found.add("told to leave while somebody fetches")
        elif what == "gone":  # the actor is destroyed while somebody fetches, and the server lives on: it asks nothing more of that actor
            s.run(again(s, asks), SETTLE=1); s.run([s.send(a, 0, "attach") for a in asks], FULL=f"{k2}:1000{slow}", GONE=k2 + k); look(); log = open(s.f + "/log").read()
            if "destroyed" in log: found.add("destroyed while somebody fetches")
            if "after_end" in log: bad.append("it asks something of an actor that has ended")
        elif what == "stop": s.run(again(s, asks), FULL=f"1:1000{slow}", **env); look(); bad += ["the actor stopped"] * ("the actor stops" in s.stderr)
        s.run([], SETTLE=1, **env); s.run(again(s, asks), SETTLE=1, **env)
        bad += ["a call was stranded"] * bool([r for r in rows(s) if r[1] in (0, 4)])
        planned = [Ask(planned_number("n-" + t, 1), "order", t + " later1") for t in "ac"] if set_ == "planned" else []
        if what == "cancel" and any((l.get("fault") or "").startswith("call.cancelled") for l in s.heard(asks[0].number)): asks = asks[1:]
        judged = s.judge(asks + planned, plain={} if what in ("cancel", "leave", "leaves") else known)
        s.moment_names = set(s.moment_names) | found; return bad + judged
    jobs = []
    n = base["tells"][0]; jobs += [(h, "tells", k, 1 + k % 48) for h in ("live", "leave") for k in range(1, n + 1)]  # an event after each wait: its save, and that of the end, have no write to go with, also with FROZEN_JOIN_WAIT=1
    for x in ("orders", "planned", "fails"):
        n = base[x][0]
        jobs += [("live", x, k, 1 + k % 48) for k in range(1, n + 1)] + [("stop", x, k, j) for k in range(1, n + 1) for j in range(1 + k % STEP, 45, STEP)] + [("leave", x, k, 1 + k // 2 % 5) for k in range(1, n + 1)] + [("cancel", x, k) for k in range(8, n + 1, 3)]
    jobs += [("fetch", "orders", j, k) for k in range(28, 48) for j in (1, 2, 4)]
    jobs += [("gone", "orders", j, k) for k in range(28, 48) for j in (1, 2, 4)]
    if slow: jobs += [("leaves", x, k, j) for x in ("orders", "planned", "fails") for k in range(1, base[x][0] + 1, 2) for j in (1, 4)]
    if slow: jobs += [("look", "planned", k, j) for k in (1, 2) for j in (1, 2, 6, 1000)]
    return jobs, play, list(FULL_AT.values()) + ["told to leave while somebody fetches", "destroyed while somebody fetches"] + (list(BUSY_AT.values()) + ["a look at the due rows failed", "told to leave while the storage refuses"]) * bool(slow)


def m_crowd():
    # What one caller can do to the others (docs/callers-judged.md): many wait for one long call, or fetch answers all at once.
    long = Ask("n-a", "order", "a", wait_ms=400_000); new = Ask("n-new", "order", "new"); few = dict(FROZEN_ACTOR_CALLS=20)
    def crowd(s, n): return [s.send(long)] + [s.send(long, "+1000", "attach") for _ in range(n)]
    def play(s, what, k=0):
        bad = []; found = set(); said = lambda w: open(s.f + "/log").read().count(w)
        def answered(a, n=None):
            got = [l for l in s.heard(a.number) if l.get("fault") != "busy"]
            if not got or n not in (None, len(got)) or any(l.get("fault") for l in got): bad.append(f"{a.number} was not answered")
        if what in ("later", "stop", "leave", "gone"):  # whoever waits for longer than an action may take (300 s here) is let go, and somebody else gets in
            s.run(crowd(s, 30) + [s.send(new, "+335000")], k if what == "stop" else 0, **few, **(dict(LEAVE=k, GRACE=(15000, 300)[k % 2]) if what == "leave" else dict(GONE=k) if what == "gone" else dict(SETTLE=900)))
            if said("told wall.too_many_calls"): found.add("the actor was full")
            if said("told call.unknown") > 5: found.add("somebody was let go")
            if what == "gone" and said("after_end"): bad.append("it asks something of an actor that has ended")
            if what == "later":
                answered(new, 1)
                if s.heard(long.number) and any(not l.get("fault") for l in s.heard(long.number)): bad.append("somebody was not let go")
        elif what == "cancel":  # a full actor takes a cancel, and has room again
            none = Ask("n-none", "order", "none"); s.run(crowd(s, 30) + [s.send(none, f"+{1500 + 20 * i}", "cancel") for i in range(20)] + [s.send(long, "+2500", "cancel"), s.send(new, "+3000")], SETTLE=900, **few); answered(new, 1); found.add("a full actor was asked to cancel")
            if not any((l.get("fault") or "").startswith("call.cancelled") for l in s.heard(long.number)): bad.append("the cancel did not get in")
            if any(l.get("fault") == "busy" for l in s.heard("n-none")): bad.append("a cancel was turned away although none was on its way")
            bad += s.judge([new]); s.moment_names = found; return bad
        elif what == "cancels":  # but not any number of them
            s.run(crowd(s, 30) + [s.send(long, "+2000", "cancel") for _ in range(60)], SETTLE=900, **few); n = said("told wall.too_many_calls"); found.add("many cancels")
            if not 40 <= n <= 60: bad.append(f"{n} were turned away")
            s.moment_names = found; return bad + s.wrong
        elif what == "many":  # at one call no more than 100 wait, also when the actor has room
            s.run(crowd(s, 130) + [s.send(new, "+2000")], SETTLE=900); answered(new, 1); n = said("told wall.too_many_calls"); found.add("too many at one call")
            if n != 31: bad.append(f"{n} of 131 were turned away")
        elif what == "early":  # they come before the rows are read
            s.run([s.send(long)], 60); s.run([s.send(long, 0, "attach") for _ in range(130)] + [s.send(new)], SETTLE=900); answered(new, 1)
            if said("told wall.too_many_calls") not in (0, 30): bad.append("the early ones were not counted")
        elif what == "looks":  # many fetch at once: they do not fill Rivet's queue, and all are answered
            s.run(again(s, ORDERS), SETTLE=900); before = len(s.heard()); s.run([s.send(a, 0, h) for _ in range(k) for a in ORDERS for h in ("attach", "peek")] + [s.send(new), s.send(ORDERS[0], 0, "cancel")], SETTLE=900); answered(new, 1); found.add("many fetched at once")
            if said("queue full"): bad.append("those who fetch filled Rivet's queue")
            if len(s.heard()) != before + 6 * k + 2: bad.append("somebody who fetches got no answer")
            bad += s.judge(ORDERS + [new]); s.moment_names = found; return bad
        elif what == "closes":  # a commit in doubt closes the table while they stand in line: all of them hear something
            s.run(again(s, ORDERS), SETTLE=1); s.run([s.send(new)] + [s.send(a, 0, h) for _ in range(40) for a in ORDERS for h in ("attach", "peek")], LOSE=f"{k}:lost", SETTLE=1)
            if said("told call.unknown") > 40: found.add("the table closed while many stood in line")
            s.run([s.send(new)], SETTLE=1); bad += s.judge(ORDERS + [new]); s.moment_names = found; return bad
        elif what == "held":  # the time is over before the call is accepted: it needs this request, so it stays
            s.held_ns = 311 * 10**9; s.run([s.send(new)] + [s.send(new, "+1") for _ in range(5)], FULL=f"{k}:310000", SETTLE=900)
            if said("full INSERT INTO _calls"):
                found.add("the time was over before the row was written")
                if len(s.heard(new.number)) != 6 or said("told call.unknown"): bad.append("a request that the accept needs was let go")
        s.run([s.send(long), s.send(new)], SETTLE=900); s.run([s.send(long, 0, "attach"), s.send(new, 0, "attach")], SETTLE=900); answered(long); answered(new)
        bad += s.judge([long, new]); s.moment_names = set(s.moment_names) | found; return bad
    with tempfile.TemporaryDirectory() as f: s = Story(f); s.run(crowd(s, 30) + [s.send(new, "+335000")], SETTLE=900, **few); n = s.moments()
    return ([("later",), ("cancel",), ("cancels",), ("many",), ("early",), ("looks", 8), ("looks", 40)] + [("closes", k) for k in range(1, 6)] + [("held", k) for k in range(8, 40)] + [(w, k) for i, w in enumerate(("stop", "leave", "gone")) for k in range(1 + i, n + 1, 3)], play,
            ["the actor was full", "somebody was let go", "a full actor was asked to cancel", "many cancels", "too many at one call", "many fetched at once", "the time was over before the row was written", "the table closed while many stood in line"])


# Three rounds of a write and a wait (`pace` in careless.blood). saves: so many commits fewer with the setting on.
PACE = {"clock": (0, 0), "steady": (0, 3), "tells": (0, 3), "plans": (0, 3), "naps 40": (40, 3), "naps 41": (41, 0), "cries": (0, 0)}
JOINS = dict(FROZEN_JOIN_WAIT=1, FROZEN_EFFECTS=1, FROZEN_PLANS=1, FROZEN_SLEEP_REMOVES_JOB=1); APART = dict(JOINS, FROZEN_JOIN_WAIT=None)
def paced(how): return [Ask(f"n-{t}", "pace", t, after=PACE[how][0], how=how.split()[0]) for t in "ab"]


INPUT = 4_000  # with much more the program itself runs out of memory
HOLDS = dict(FROZEN_ACTOR_BYTES=4 * INPUT)
def m_inputs():
    """Story 1 of docs/callers-judged.md. What an actor holds counts the inputs of numbered calls, from the request to the end of the call."""
    asks = [Ask(f"n-{i}", "order", f"{i}" + "x" * INPUT) for i in range(10)]; small = Ask("n-small", "order", "s"); late = [Ask(f"m-{i}", "order", f"{i}" + "y" * INPUT) for i in range(3)]
    n, commits, _, _ = undisturbed(asks[:5], **dict(HOLDS, SETTLE=900))
    def waves(s): return [s.send(a, f"+{3000 * t}") for t in range(1, 6) for a in asks]  # whoever was refused asks again, and the others too
    def play(s, what, k=0):
        found = set(); bad = []; said = lambda w: open(s.f + "/log").read().count("told " + w); FULL_ = "wall.too_much_memory"
        if what == "fill":
            s.run(again(s, asks) + [s.send(a, "+60000") for a in late], SETTLE=900, **HOLDS); no = sum(l.get("fault") == "busy" for a in asks for l in s.heard(a.number)); took = len([r for r in rows(s) if r[0].startswith("n-")]); found.add("the actor held too much")
            if not 3 <= took <= 5 or took + no != 10: bad.append(f"{took} of 10 were taken and {no} refused")
            bad += ["what has ended still counts"] * (said(FULL_) != no)  # they come to the same server, when nothing is open any more
            bad += s.judge([a for a in asks if a.number in {r[0] for r in rows(s)}] + late); s.moment_names = set(s.moment_names) | found; return bad
        if what == "known":  # the full actor takes the same number again, tells an outcome and takes a cancel
            s.run([s.send(small)], SETTLE=1, **HOLDS); s.run(again(s, asks) + [s.send(small, "+1", "attach"), s.send(asks[0], "+1"), s.send(asks[0], "+1", "attach"), s.send(asks[1], "+1", "peek"), s.send(asks[1], "+2", "cancel")], SETTLE=900, **HOLDS)
            if said(FULL_) < 5: bad.append("the actor was not full")
            if any(l.get("fault") == "busy" for a in asks[:2] + [small] for l in s.heard(a.number)): bad.append("somebody whose call was taken is turned away")
            return bad + s.wrong
        if what == "many":  # the same number again and again brings nothing that stays
            s.run([s.send(asks[0])] + [s.send(asks[0], "+50") for _ in range(60)] + [s.send(asks[1], "+51")], SETTLE=900, FROZEN_ACTOR_BYTES=45 * INPUT)  # the one call holds about a third of that while it waits, and all these inputs would be more
            return ["the repeats of one input fill the actor"] * bool(said(FULL_)) + s.judge(asks[:2])
        if what == "twins":  # the same before the call is accepted: once it is, one input is enough
            s.run([s.send(asks[0]) for _ in range(31)] + [s.send(asks[1], "+51")], SETTLE=900, FROZEN_ACTOR_BYTES=40 * INPUT)
            return ["those who sent one input together fill the actor"] * bool(said(FULL_)) + s.judge(asks[:2])
        if what == "turns":  # four calls are accepted and fill the actor. While they wait for their turn their inputs are in their rows only: whoever comes now is turned away
            s.run(again(s, asks[:4]) + [s.send(late[0], k)], SETTLE=900, **HOLDS); full_ = lambda a: any(l.get("fault") == "busy" for l in s.heard(a.number))
            if any(map(full_, asks[:4])): bad.append("four inputs do not fit")
            if not full_(late[0]): bad.append("an input in a row does not count")
            return bad + s.judge(asks[:4])
        if what == "rows":  # 100 small calls that wait: about 6 KB of each is its computer, and 8.7 KB is all: its saved place is not there a second time
            many = [Ask(f"s-{i}", "order", str(i), wait_ms=60_000) for i in range(100)]
            s.run(again(s, many) + [s.send(small, "+50000")], SETTLE=900, FROZEN_ACTOR_BYTES=k)
            if (said(FULL_) == 1) != (k == low): bad.append("their rows do not count" if k == low else "they count for more than they need")
            return bad + s.judge(many)
        first = again(s, asks) + waves(s)
        if what == "stop": s.run(first, k, **HOLDS)
        elif what == "leave": s.run(first, LEAVE=k, **HOLDS)
        elif what == "full": s.held_ns = 10**9 + 1700 * 10**6; s.run(first, FULL=f"{k}:1000:slow", **HOLDS)
        else: s.run(first, LOSE=f"{k}:{what}", **HOLDS)
        if said(FULL_): found.add("stopped with a full actor" if what == "stop" else "the actor held too much")
        s.run([], SETTLE=900, **HOLDS); s.run(first, SETTLE=900, **HOLDS); s.run(again(s, asks[:5]), SETTLE=900, **HOLDS); s.run(again(s, asks[5:]), SETTLE=900, **HOLDS)
        bad = s.judge(asks); s.moment_names = set(s.moment_names) | found; return bad
    low, high = (250_000, 450_000) if int(os.environ.get("FROZEN_EXAMPLES", 0)) else (750_000, 1_000_000)  # 100 calls count for 870,000, with examples for 320,000
    jobs = [("fill",), ("known",), ("many",), ("twins",), ("rows", low), ("rows", high)] + [("turns", k) for k in range(20, 56)] + [(h, k) for h in ("stop", "leave", "full") for k in range(1, n + 1, 1 if h == "stop" else 3)] + [(h, k) for h in ("lost", "refused", "lostdead", "refuseddead") for k in range(1, commits + 1)]
    return jobs, play, ["the actor held too much", "stopped with a full actor"]


def m_joined():
    how_long = {}; known = {}; waits = lambda how: 3 * (150 + (60 + PACE[how][0] if "naps" in how else 0))
    for how in PACE:
        asks = paced(how); n, c1, _, worse = undisturbed(asks, "careless", SETTLE=3600, **JOINS); m, c0, known[how], bad = undisturbed(asks, "careless", SETTLE=3600, **APART); how_long[how] = (max(n, m), c0, c1, bad + worse, n)
        if bad + worse: break  # wrong with nothing in its way: the other stories would say no more, and may each take a minute
    def numbers(s, asks, how):
        """The numbers of events and planned calls follow from the step: they must be those of a server that does not join."""
        db = sqlite3.connect(s.f + "/db"); q = lambda x: db.execute(x).fetchall(); bad = []
        sent = collections.Counter(n for n, in q("SELECT number FROM _sim_events")); step = {"tells": (3, 6, 9), "cries": (2, 5, 8)}.get(how, ()); want = {event_number(a.number, x) for a in asks for x in step}
        if set(sent) != want: bad.append("an event has another number than without the setting")
        plans = {r[0] for r in rows(s) if r[0].startswith("due:")}
        if plans != {planned_number(a.number, x) for a in asks for x in ((2, 5, 8) if how == "plans" else ())}: bad.append("a planned call has another number than without the setting")
        db.close(); return bad
    def in_time(s):
        """While the server lives, a wait counts from the reply to its commit. Otherwise from what the row says (A11 of history/check.py)."""
        told = {(l["call"], l["step"]): l["wall_ns"] for l in s.lines if l["writer"] == "server" and l["event"] == "waiting"}; db = sqlite3.connect(s.f + "/db"); last = {}; bad = []
        for ev, call, step, life, ns in db.execute("SELECT CASE WHEN event = 'waiting' AND due_ns = 0 THEN 'refused' ELSE event END, call, step, life, wall_ns FROM _sim_journal WHERE parent_call IS NULL AND kind IS NULL ORDER BY pos"):
            a = last.get(call)
            if a and a[0] == "waiting" and a[2] == life and (call, a[1]) in told and ev != "ended" and ns < told[call, a[1]] + WAIT and not call.startswith("due:"): bad.append("a wait ended early, counted from the reply to its commit")
            last[call] = (ev, step, life)
        db.close(); return bad
    def done(s, asks, how, cancelled=()):
        """Nobody visits, then everybody asks again."""
        s.run([], SETTLE=3600, **JOINS); bad = ["a call was stranded"] * bool([r for r in rows(s) if r[1] in (0, 4)])
        s.run(again(s, asks), SETTLE=3600, **JOINS); mine = getattr(s, "moment_names", set()); on = [a for a in asks if a.number not in cancelled]; db = sqlite3.connect(s.f + "/db")
        for a in asks:
            wrote = [x for x, in db.execute("SELECT step FROM done WHERE name = ? ORDER BY id", (a.input["text"],))]
            if a in on and wrote != [0, 1, 2]: bad.append(f"it wrote {wrote}")
            if a not in on and wrote != [0, 1, 2][:len(wrote)]: bad.append(f"a cancelled call wrote {wrote}")
        db.close()
        for a in on:
            if {l.get("fault") for l in s.heard(a.number) if l.get("fault") not in history.TURNED_AWAY} != {None}: bad.append("a caller did not hear the answer")
        if how == "plans": on = on + [Ask(planned_number(a.number, x), "work", f"{a.input['text']} later {i}", after=3, how="fine") for a in on for i, x in enumerate((2, 5, 8))]
        if not cancelled: bad += numbers(s, asks, how) + s.judge(on, plain=known[how])
        s.moment_names = set(getattr(s, "moment_names", ())) | mine
        return bad + in_time(s) + s.wrong
    def play(s, what, how, k, k2=0):
        asks = paced(how); s.actor = "careless"; s.used = (); s.moment_names = set(); first = again(s, asks)
        if what == "budget":
            _, c0, c1, bad, _ = how_long[how]; return bad + ([] if c0 - c1 == 2 * PACE[how][1] else [f"{c0} commits without the setting and {c1} with it, the budget is {2 * PACE[how][1]} fewer"])
        if what == "slow commits":  # each takes 60 ms: with one call at a time, the caller hears the answer at the same time with and without the setting
            took = []
            for on in (APART, JOINS):
                with tempfile.TemporaryDirectory() as f: t = Story(f, "careless"); t.run([t.send(asks[0])], SETTLE=3600, COMMIT_MS=60, **on); took.append((t.heard()[0]["wall_ns"] - START) // 10**6); early = in_time(t)
            return early + ([f"an answer after {took[0]} ms without the setting, after {took[1]} with it"] if abs(took[0] - took[1]) > 10 or took[1] < waits(how) + 180 else [])
        if what == "large":  # the write is undone, the program hears that, and waits all the same. The writes that worked stay
            s.run(first[:1], SETTLE=3600, LARGE=k, **JOINS); db = sqlite3.connect(s.f + "/db"); wrote = [x for x, in db.execute("SELECT step FROM done ORDER BY id")]; waited = db.execute("SELECT count(*) FROM _sim_journal WHERE event = 'waiting' AND due_ns > 0").fetchone()[0]; db.close()
            s.moment_names = {"a row that was too large"} if "large\n" in open(s.f + "/log").read() else set()
            return s.wrong + in_time(s) + [f"row {k} was too large: it wrote {wrote} and waited {waited} times"] * (wrote != [x for x in (0, 1, 2) if x != k - 1] or waited != 3) + ["the caller heard an error"] * any(l.get("fault") for l in s.heard())
        if what == "cancel":  # at every moment, also between the commit of a write and its wait
            s.run(first + [s.send(asks[0], k, "cancel")], k2, SETTLE=3600, **JOINS); ended = [l.get("fault") for l in s.heard("n-a")]; r = {x[0]: x for x in rows(s)}.get("n-a")
            if any((f or "").startswith("call.cancelled") for f in ended) and (not r or r[1] != 2): s.wrong.append("a cancel that was told is not recorded")
            if not k2 and len(ended) != 2: s.wrong.append("somebody got no answer to a cancel")
            s.run([s.send(asks[0], 0, "cancel")], **JOINS); r = {x[0]: x for x in rows(s)}["n-a"]
            if r[1] == 2 and r[2] > 1: s.moment_names = {"cancelled after a write"}
            return done(s, asks, how, ("n-a",) if r[1] == 2 else ()) + ["a call is still open after it was cancelled"] * (r[1] in (0, 4))
        if what in ("lost", "refused", "lostdead", "refuseddead"): s.run(first, LOSE=f"{k}:{what}", **JOINS)
        elif what == "leave": s.run(first, LEAVE=k, **JOINS)
        elif what == "busy storage": s.run(first, FULL=f"{k}:1000:slow", **JOINS)  # nothing is carried out for a second, not even a commit: the write and its wait are tried again together
        elif what == "sleep": s.run(first, SLEEP=k, **JOINS)
        else: s.run(first, k, **(APART if what == "off, on" else JOINS))
        due = {r[0]: r[2] for r in rows(s, "number, state, due") if r[1] == 0 and r[2]}
        if due: s.moment_names.add("stopped while a call waits")
        s.wrong += ["a call that waits is saved with an answer"] * any(r[1] == 0 and r[2] and r[3][64] for r in rows(s, "number, state, due, place"))  # `answered` of runner/row.c: the wait has not ended
        if what == "stop" and k2: s.run([], k2, **JOINS)
        if what == "on, off": s.run([], k2, **APART)
        if what == "older": s.server = OLDER; s.run([], k2, **{k: v for k, v in JOINS.items() if k != "FROZEN_JOIN_WAIT"}); s.server = SERVER; s.moment_names.add("an older server went on")
        return done(s, asks, how)
    if how_long[how][3]: return [("budget", how, 0)], play, []
    ends = lambda how: range(1, how_long[how][0] + 1); jobs = [("budget", how, 0) for how in PACE] + [("slow commits", how, 0) for how in PACE] + [("large", "steady", k) for k in (1, 2, 3)]
    for how in PACE:
        dense = how in ("steady", "tells"); jobs += [("stop", how, k) for k in ends(how)] + [("stop", how, k, j) for k in list(ends(how))[8::1 if dense else 5] for j in range(1 + k % STEP, 60, STEP)]
        jobs += [(h, how, k) for h in ("lost", "refused", "lostdead", "refuseddead") for k in range(1, how_long[how][2] + 1)]
        if not dense: continue
        jobs += [(h, how, k) for h in ("leave", "sleep", "busy storage", "off, on", "on, off") for k in ends(how)] + ([("older", how, k, j) for k in ends(how) for j in (0, 1 + k % 40)] if os.path.exists(OLDER) else [])
        jobs += [("cancel", how, k) for k in range(1, how_long[how][4] + 1)] + [("cancel", how, k, j) for k in list(ends(how))[::3] for j in range(k + 1, k + 8, 2)]
    return jobs, play, ["stopped while a call waits", "a stop between commit and reply", "a row that was too large", "cancelled after a write"] + ["an older server went on"] * os.path.exists(OLDER)


def m_deploys():
    n, _, known, _ = undisturbed(ORDERS); other = os.environ.get("OTHER", ROOT + "/build/images/calls-other.elf"); new = Ask("n-new", "order", "new")
    with tempfile.TemporaryDirectory() as f: s = Story(f); s.image = other; s.run([s.send(new)], SETTLE=1); theirs = int(sqlite3.connect(f + "/db").execute("SELECT build FROM _calls").fetchone()[0], 16)
    def play(s, k, way, j=0):
        store = s.f + "/store"; aside = s.f + "/aside"; bad = []; env = dict(FROZEN_IMAGES=store); s.run(again(s, ORDERS), k, **env)
        def open_calls(what):
            db = sqlite3.connect(s.f + "/db"); there = db.execute("SELECT 1 FROM sqlite_master WHERE name = '_calls'").fetchone()
            return db.execute(f"SELECT {what} FROM _calls WHERE state = 0").fetchall() if there else []
        def places():  # the program that a row names is the one that its saved place is for
            for step, place, build in open_calls("step, place, build"):
                if step and f"{int.from_bytes(place[40:48], 'little'):016x}" != build: bad.append("a call was saved for another program than its row says")
        def arrives():  # a server that lived too short for ARRIVE, as with TURNS=1: the next one finds the image
            if os.path.exists(aside): os.rename(aside, f"{store}/{file}")
        before = dict(open_calls("number, build"))
        if not before: return list(s.wrong)
        file, = os.listdir(store); s.image = other; more = [s.send(new)]
        if way in ("names mine", "names none", "late damage"):  # a place that cannot be continued ends its call, whichever images are there, and also when the image comes late
            saved = sorted(c for c, step in open_calls("number, step") if step); s.moment_names = set()
            if not saved: return list(s.wrong)
            hit = saved[k % len(saved)]; ask = next(a for a in ORDERS if a.number == hit); wrote = counts(s).get(ask.input["text"], 0)
            db = sqlite3.connect(s.f + "/db"); forge(db, hit, {"names mine": theirs, "names none": 12345}.get(way)); db.commit(); db.close(); s.lines.append(dict(writer="driver", event="damaged", call=hit, wall_ns=s.clock))
            if way == "late damage": os.rename(f"{store}/{file}", aside); env.update(ARRIVE=j, ARRIVE_FROM=aside, ARRIVE_AS=f"{store}/{file}")
            s.run(more, SETTLE=1, **env)
            if way == "late damage" and (os.path.exists(aside) or (hit, "build") not in [(c, w.split()[0]) for c, w in s.refused]): return list(s.wrong)  # the image came before the rows were read, or never
            if open_calls("number"): bad.append("a damaged call was neither ended nor continued")
            for e in ("ARRIVE", "ARRIVE_FROM", "ARRIVE_AS"): env.pop(e, None)
            s.run([s.send(a, 0, "attach") for a in ORDERS if a.number in before], SETTLE=1, **env)
            if not any((l.get("fault") or "").startswith("call.damaged") for l in s.heard(hit)): bad.append("the caller of a damaged call was not told")
            if counts(s).get(ask.input["text"], 0) != wrote: bad.append("a damaged call went on, or its earlier writes are gone")
            rest = [a for a in ORDERS if a.number in before and a.number != hit] + [new]; bad += s.judge(rest, plain={a.number: known[a.number] for a in rest[:-1]}); s.moment_names = s.moment_names | {"left " + way}; return bad
        if way == "reopened":  # the image comes while the server runs, and the table is read once more before the repeating job fires
            os.rename(f"{store}/{file}", aside); s.run(more, ARRIVE=j[0], ARRIVE_FROM=aside, ARRIVE_AS=f"{store}/{file}", LOSE=f"{j[1]}:lost", FOR=4000, **env); log = open(s.f + "/log").read(); s.moment_names = set()
            if not [c for c, w in s.refused if w.startswith("build")]: return bad  # it was there before the rows were read
            if sum(l["event"] == "woke" for l in s.lines if l.get("server") == f"s{s.servers}") > 1:
                s.moment_names = {"left reopened"}
                if "loaded image" not in s.stderr: bad.append("a table that is read again does not look for a missing image")
            mine = s.moment_names; arrives(); s.run([], SETTLE=1, **env); bad += s.judge([a for a in ORDERS if a.number in before], plain=known); s.moment_names = set(s.moment_names) | mine; return bad
        if way == "late":
            os.rename(f"{store}/{file}", aside); s.run(more, SETTLE=1, ARRIVE=j, ARRIVE_FROM=aside, ARRIVE_AS=f"{store}/{file}", **env)
            named = sorted(c for c, w in s.refused if w.startswith("build"))  # none if the image came before the rows were read
            if named not in ([], sorted(before)): bad.append("a call without its image was not named")
            if not os.path.exists(aside) and open_calls("number"): bad.append("a call did not go on when its image had arrived")
        elif way == "back": s.run(more, j, **env); places(); s.image = IMAGE
        arrives(); s.run([], SETTLE=1, **env); places()  # nobody asks for the old calls
        if way == "there" and "loaded image" not in s.stderr: bad.append("the old image was not loaded")
        asks = [a for a in ORDERS if a.number in [r[0] for r in rows(s)]]; builds = dict(sqlite3.connect(s.f + "/db").execute("SELECT number, build FROM _calls"))
        if any(builds[c] != b for c, b in before.items()): bad.append("a call changed its build")
        if builds.get("n-new") in before.values(): bad.append("a new call did not start on the server's own image")
        bad += s.judge(asks + [new] * ("n-new" in [r[0] for r in rows(s)]), plain=known)
        if way != "late" or named: s.moment_names = s.moment_names | {"left " + way}
        return bad
    ks = range(1, n + 1)
    return [(k, "there") for k in ks] + [(k, "late", j) for k in ks[::2] for j in (4, 40)] + [(k, "back", j) for k in ks[::4] for j in range(3, 60, 6)] + [(k, w) for k in ks[::3] for w in ("names mine", "names none")] + [(k, "late damage", j) for k in ks[::3] for j in (20, 30, 40)] + [(k, "reopened", (at, n)) for k in ks[::8] for at in (8, 20, 32, 38) for n in (3, 4, 5)], play, ["left " + w for w in ("there", "late", "back", "names mine", "names none", "late damage", "reopened")]

def m_frames():
    # `hand` of tests/everypoint/guest.c is split by hand: a write, a wrong statement, a wait and a write, each saved as a frame of a few
    # bytes. Its total holds what each of them answered, so an answer that is lost or comes twice is seen.
    asks = [Ask("n-a", "hand", "a"), Ask("n-b", "hand", "b")]
    def begin(s): s.image, s.actor = GUEST, "probe"
    with tempfile.TemporaryDirectory() as f:
        s = Story(f); begin(s); s.run(again(s, asks), FROZEN_FRAMES=1); n = s.moments()
    def play(s, k, k2, then):
        begin(s); bad = []; s.run(again(s, asks), k, FROZEN_FRAMES=1)
        saved = [bytes(r[3]) for r in rows(s) if r[1] == 0 and r[2] > 0]
        if any(p[6] != 1 for p in saved): bad.append("a place that could be a frame is memory")
        if any(len(p) > 400 for p in saved): bad.append("a frame is not small")
        if k2: s.run([], k2, FROZEN_FRAMES=then)
        s.run(again(s, asks), FROZEN_FRAMES=then); s.run(again(s, asks), SETTLE=1, FROZEN_FRAMES=then)
        db = sqlite3.connect(s.f + "/db"); log = sorted(x for x, in db.execute("SELECT what FROM log")); db.close()
        if log != ["H0 0"] * 2 + ["H3 173"] * 2: bad.append(f"the calls wrote {log}")
        for a in asks:
            if not s.heard(a.number) or any(l.get("fault") for l in s.heard(a.number)): bad.append("a call has no answer, or a failure")
        s.moment_names = ["a call saved as a frame"] * bool(saved)
        return sorted(set(bad + s.wrong + ["a saved call was refused: " + why for _, why in s.refused]))
    return [(a, b, then) for then in (1, 0) for a in range(1, n + 1) for b in [0] + list(range(1 + a % STEP, n + 1, STEP))], play, ["a call saved as a frame"]


MODES = dict(again=m_again, stops=m_stops, repeat=m_repeat, other=m_other, twins=m_twins, fetch=m_fetch, fails=m_fails, kept=m_kept, lost=m_lost, nobody=m_nobody, told=m_told, copy=m_copy, damaged=m_damaged, unknown=m_unknown, hidden=m_hidden, back=m_back, fenced=m_fenced, clock=m_clock, leaves=m_leaves, watched=m_watched, wall=m_wall, sleeps=m_sleeps, large=m_large, plain=m_plain, build=m_build, numbers=m_numbers, full=m_full, busy=m_busy, deploys=m_deploys, crowd=m_crowd, inputs=m_inputs, refused=m_refused, events=m_events, planned=m_planned, later=m_later, sealed=m_sealed, cancel=m_cancel, frames=m_frames, joined=m_joined)


def main(name):
    t = time.time(); m = Mode(name); jobs, play, expect = MODES[name](); all_ = len(jobs); jobs = jobs[SHARD[0]::SHARD[1]]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool: found = list(pool.map(lambda j: (j, m.play(play, *j)), jobs))
    bad = [(j, p) for j, p in found if p]; kinds = collections.Counter(x for _, p in bad for x in set(p))
    missing = [e for e in expect if not m.reached[e]]
    word = "RED" if bad else "DOES NOT COUNT" if missing else "green"
    print(f"{name}: {word}, {len(jobs)}{f' of {all_}' if all_ > len(jobs) else ''} stories, {len(bad)} went wrong in {time.time() - t:.0f} s", flush=True)
    for x, c in kinds.most_common(int(os.environ.get("KINDS", 7))): print(f"    {c} x {x}")
    if missing and not bad: print("    never reached:", ", ".join(missing))
    for j, p in bad[:int(os.environ.get("SHOW", 2))]: print("    story", *["long" if x is LONG else "longer" if x is LONGER else x for x in j], "->", "; ".join(p)[:400])
    return bool(bad or missing)


if __name__ == "__main__": sys.exit(max([main(m) for m in sys.argv[1:] or MODES]))
