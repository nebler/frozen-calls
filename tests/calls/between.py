#!/usr/bin/env python3
"""Calls that ask calls of other actors: the real server once for each actor, against the stand-in for Rivet. A letter that one server
sends is carried to the next one byte by byte, and so is the reply.

usage: between.py [stops] [odd] [late] [deadline] [thanks] [forged] [secret] [off] [large]
  stops     orders at one waiter by two actors under the same call number, two orders in a row, and a chain that comes back into the
            actor that waits. Each server of each story is stopped at every moment
  odd       a letter or its reply gets lost, or an error or half a reply comes back; the reply to a commit is lost at either side
  late      the asker is away for a year before it hears the reply, and the other side is started again and again: the answer is kept
  deadline  nobody answers in time: the asker goes on with that. The reply that comes later changes nothing
  thanks    a reply is dropped once the asker has it, and only then; its number stays, and a late copy of the request runs nothing
  forged    whoever may send actions but has no key gets nothing done with the numbers and messages between servers
  secret    neither the engine's address nor its token nor the key is in any database, letter, history, log or message
  off       without a key, the setting or a number for the call nobody is asked, and the program and the log say why
  large     a request or an answer that does not fit is a failure that the asker hears
The history of all actors together is judged by history/check.py. The stand-in itself breaks off when a request is sent before it is
saved, when its bytes change, and when thanks are said for a reply that is not saved.   JOBS=n (4), SHARD=i/n, SHOW=n"""
import collections, hashlib, hmac, os, sqlite3, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run
from run import Story, Ask, cbor, short, word, history, check, DAY, START, KEY
SHARD = [int(x) for x in os.environ.get("SHARD", "0/1").split("/")]
SECRETS = dict(RIVET_ENDPOINT="http://engine.example:6420", RIVET_TOKEN="tok-c0ffee-secret")


def wish(number, action, text, key, deadline=0, wait=150): a = Ask(number, action, text); a.input = dict(text=text, wait_ms=wait, key=key, deadline_ms=deadline); return a
def ring(number, text, depth, here, there): a = Ask(number, "ring", text); a.input = dict(text=text, depth=depth, here=here, there=there); return a


class Town:
    def __init__(self, f, kinds):
        self.f, self.s, self.letters, self.answers, self.given, self.bad, self.runs, self.asks = f, {}, [], {}, set(), [], [], {}
        for name, kind in kinds.items(): os.mkdir(f"{f}/{name}"); self.s[name] = Story(f"{f}/{name}", kind)

    def waiting_for(self, name): return [l for l in self.letters if l[1] == name and (l[0] not in self.answers if l[2] != "_thanks" else l not in self.given)]

    def run(self, name, asks=(), kill=0, extra=(), letters=True, **env):
        s = self.s[name]; ans, post, heard = self.f + "/answers", f"{s.f}/post", f"{s.f}/heard"; letters = self.waiting_for(name) if letters else []
        for p in (post, heard): open(p, "w").close()
        with open(ans, "w") as o: o.write("".join(f"{c}\t{r}\n" for c, r in self.answers.items()))
        s.clock = max(x.clock for x in self.s.values())
        lines = [s.send(a) for a in asks] + ["\t".join(["0", "letter", c, "1", act, args, "-"]) for c, _, act, args in letters] + list(extra)
        if not env.get("SETTLE"): env.setdefault("FOR", 1500)
        stopped = s.run(lines, kill, **dict(dict(ACTOR_ID=name, FROZEN_ASKS=1, POST=post, ANSWERS=ans, HEARD=heard, **SECRETS), **env)); self.runs.append((name, s.moments() if not stopped else 0, int(s.log.get("commits", 0)) if not stopped else 0))
        for l in open(post).read().splitlines():
            child, kind, key, act, args = l.split("\t")
            if key in self.s and self.s[key].actor != kind: self.bad.append("a letter went to the wrong actor")
            if (child, key, act, args) not in self.letters: self.letters.append((child, key, act, args))
        self.heard = [l.split("\t") for l in open(heard).read().splitlines()]
        for child, act, reply in self.heard:
            if act == "_thanks": self.given |= {l for l in letters if l[0] == child and l[2] == act and reply[0] != "-"}
            elif reply[0] != "-" and b"unknown" not in bytes.fromhex(reply)[:40]: self.answers[child] = reply
        self.bad += [b for b in s.wrong if b not in self.bad]; s.wrong = []
        return stopped

    def first(self, name, asks): self.asks[name] = asks
    def told(self, name): return {l["call"] for l in self.s[name].heard()}

    def play(self, kill=(0, 0), odd=None):
        """Until everybody who asked has heard an outcome and nobody waits for anything. `kill`: which run, at which moment."""
        n = 0
        for _ in range(12):
            busy = False
            for name in self.s:
                asks = [a for a in self.asks.get(name, []) if a.number not in self.told(name)]
                if not asks and not self.waiting_for(name): continue
                n += 1; busy = True; env = {}
                if odd and odd[0] == n: env = {odd[1]: odd[2]}
                self.run(name, asks, kill[1] if kill[0] == n else 0, **env)
            if not busy: break
        else: self.bad.append("it never ends")
        for name in self.s:
            if os.path.exists(f"{self.s[name].f}/db"): self.run(name, SETTLE=1)
        for name in self.s:
            if self.waiting_for(name): self.run(name, SETTLE=1)

    def q(self, name, sql, *a):
        db = sqlite3.connect(f"{self.s[name].f}/db")
        try: return db.execute(sql, a).fetchall()
        finally: db.close()

    def data(self):
        """What the actors' own tables say, without the order of things: nothing here knows of a table of calls."""
        out = {}
        for name in self.s:
            has = {n for n, in self.q(name, "SELECT name FROM sqlite_master WHERE type = 'table'")}
            out[name] = {t: sorted(x for x, in self.q(name, f"SELECT name FROM {t}")) for t in ("started", "finished", "steps") if t in has}
        return out

    def judge(self, expect=()):
        """The history of all actors as one, for history/check.py."""
        rec = history.Recorder("between", 1); final = []; builds = set(); parents = {}; lines = []; ran = [n for n in self.s if any(r[0] == n for r in self.runs)]
        for name in ran:
            for c, p in self.q(name, "SELECT call, parent_call FROM _sim_journal WHERE event = 'outgoing'"): parents[c] = p
        for name, s in self.s.items():
            for l in s.lines: lines.append((l["wall_ns"], name, l))
        for _, name, l in sorted(lines, key=lambda x: x[0]):
            l = dict(l); l.update({"fault": word(l["fault"])} if "fault" in l else {}); w = l.pop("writer"); ev = l.pop("event"); at = dict(namespace="n", actor=name); srv = l.pop("server", None)
            if srv: srv = name + "-" + srv
            if l.get("call") in parents and "parent_call" not in l and ev in ("accepted", "accepting"): l["parent_call"] = parents[l["call"]]
            if w == "driver": l["mono_ns"] = l["wall_ns"] - START
            if w == "driver" and ev == "stop": rec.add(w, ev, server=srv, **l)
            else: rec.add(w, ev, **(dict(server=srv) if w == "server" else {}), **at, **l)
        for name in ran:
            at = dict(namespace="n", actor=name)
            for ev, call, parent, step, life, build, ih, vh, fault, ns, due in self.q(name, "SELECT event, call, parent_call, step, life, build, input_hash, value_hash, fault, wall_ns, due_ns FROM _sim_journal ORDER BY pos"):
                rec.add("journal", ev, call=call, parent_call=parent or (parents.get(call, "?") if ev == "accepted" and call.startswith("ask:") else None), step=step, life=life, build=build, input_hash=ih, value_hash=vh, fault=word(fault), wall_ns=ns, due_ns=due, **at)
            rows = []
            for num, state, ans, g, c, m, build in self.q(name, "SELECT number, state, answer, fault_group, fault_code, fault_message, build FROM _calls"):
                builds.add(build); rows.append(dict(call=num, build=build, ended=state in (1, 2), retired=state == 3, value_hash=short(ans) if state == 1 else None, fault=word(f"{g}.{c}: {m}") if state == 2 else None))
            final.append(dict(at, data=[dict(call=c, step=s, value_hash=v) for c, s, v in self.q(name, "SELECT call, step, value_hash FROM _sim_data")], calls=rows))
        head = history.header(rec.lines, "between", 1, dict(runner="this checkout", blood="0.0.19", rivet="stand-in"), list(expect), end_ns=0)
        fin = dict(builds=sorted(builds) or ["none"], actors=final); v = check.judge(head, rec.lines, fin, dict(calls={})); self.moments = v.moments; self.checked = v.checked
        if os.environ.get("KEEP") and v.broken: history.write(f"{os.environ['KEEP']}/{os.getpid()}-{time.time_ns()}", head, rec.lines, fin, dict(calls={}))
        return sorted(set(self.bad + [f"{r} {m.split(':')[0]}" for r, _, m, _ in v.broken] + ["does not count: " + w for w in v.why]))


KINDS = {"a1": "buyer", "a2": "buyer", "w1": "waiter"}
def orders(t): t.first("a1", [wish("n-a", "buy", "a", "w1")]); t.first("a2", [wish("n-a", "buy", "b", "w1")])
def twice(t): t.first("a1", [wish("n-a", "both", "c", "w1")])
def chain(t): t.first("a1", [ring("n-r", "r", 3, "a1", "a2")])
PLAYS = dict(orders=orders, twice=twice, chain=chain)
WANT = dict(orders={"a1": {"started": ["a"], "finished": ["a: order for a was number"]}, "a2": {"started": ["b"], "finished": ["b: order for b was number"]}},
            twice={"a1": {"started": ["order c 1 was number 1, order c 2 was number 2"]}},
            chain={"a1": {"started": ["r 1", "r 3"], "finished": ["r 1", "r 3"]}, "a2": {"started": ["r 0", "r 2"], "finished": ["r 0", "r 2"]}})


def right(t, which):
    got = t.data(); bad = []
    for name, tables in WANT[which].items():
        for table, names in tables.items():
            x = got[name].get(table, [])
            if len(x) != len(names) or not all(a.startswith(b) for a, b in zip(x, names)): bad.append(f"the data of an asker is wrong: {table} {x}"[:120])
    if which != "chain":
        n = sorted(got["w1"].get("started", [])); want = ["for a", "for b"] if which == "orders" else ["c 1", "c 2"]
        if n != want or sorted(got["w1"].get("finished", [])) != want: bad.append(f"the waiter's data is wrong: {n}")
    for name in t.asks:
        if any(l.get("fault") for l in t.s[name].heard()): bad.append("a caller heard a failure: " + str(next(l["fault"] for l in t.s[name].heard() if l.get("fault"))))
    if t.q("w1" if which != "chain" else "a2", "SELECT count(*) FROM _calls WHERE number GLOB 'ask:*' AND state <> 3") != [(0,)]: bad.append("a reply that the asker has is still kept")
    return bad


def town(fn, *a):
    with tempfile.TemporaryDirectory() as f:
        t = Town(f, KINDS)
        try: return fn(t, *a), getattr(t, "moments", ()), t
        except (RuntimeError, Exception) as e:
            if not isinstance(e, RuntimeError) and "timed out" not in str(e): raise
            return ["a server broke off: " + str(e).strip().splitlines()[-1][-200:]], (), t


def quiet(which, **k):
    def fn(t): PLAYS[which](t); t.play(**k); return t.judge(["A10"]) + right(t, which)
    bad, _, t = town(fn)
    if bad: print(f"  undisturbed {which}: {'; '.join(bad)[:600]}")
    return bad, t.runs


def m_stops():
    jobs = []
    for which in PLAYS:
        _, runs = quiet(which); jobs += [(which, r + 1, k) for r, (_, n, _) in enumerate(runs) for k in range(1, n + 1)]
    def play(t, which, r, k): PLAYS[which](t); t.play((r, k)); return t.judge(["A10"]) + right(t, which)
    return jobs, play, ["a call between actors", "a reply that reached another life"]


def m_odd():
    jobs = []
    for which in PLAYS:
        _, runs = quiet(which)
        for r, (_, _, commits) in enumerate(runs):
            jobs += [(which, r + 1, "ODD", f"{n}:{how}") for n in (1, 2, 3) for how in ("lost", "mute", "error", "broken")] + [(which, r + 1, "LOSE", f"{n}:{how}") for n in range(1, commits + 1) for how in ("lost", "refused")]
    def play(t, which, r, env, how): PLAYS[which](t); t.play(odd=(r, env, how)); return t.judge(["A10"]) + right(t, which)
    return jobs, play, ["a call between actors"]


def m_late():
    def play(t, which, starts):
        PLAYS[which](t); t.run("a1", t.asks["a1"]); t.run("w1"); t.answers.clear()
        for i in range(starts): t.s["w1"].clock += 365 * DAY // starts; t.run("w1", [Ask(f"n-{i}", "order", f"x{i}")], letters=False)
        kept = t.q("w1", "SELECT state, answer IS NOT NULL FROM _calls WHERE number GLOB 'ask:*'")
        if kept != [(1, 1)]: t.bad.append(f"an answer went before the asker had it: {kept}")
        if starts > 1 and not t.q("w1", "SELECT 1 FROM _calls WHERE state = 3"): t.bad.append("the test does not wait long enough: other answers are still kept")
        t.play(); return t.judge(["A10"])
    return [(w, n) for w in ("orders", "twice") for n in (1, 2, 5)], play, []


def m_deadline():
    def first(t, wait=150): t.first("a1", [wish("n-a", "buy", "a", "w1", deadline=900, wait=wait)])
    def before(t): first(t); t.run("a1", t.asks["a1"], letters=False, FOR=5000); return []
    _, _, t0 = town(before); n = t0.runs[0][1]
    def play(t, k, late):
        first(t, 4000 if late == 2 else 150); t.run("a1", t.asks["a1"], k, FOR=5000)
        if late == 1 and t.letters: t.run("w1")  # it arrives, and is answered after the time
        if late == 2 and t.letters:  # it arrives, and is still at work when the asker has given up and says thanks
            every = t.letters; t.letters = [l for l in every if l[2] != "_thanks"]; t.run("w1", FOR=60); t.letters = every
            if t.q("w1", "SELECT state FROM _calls") != [(0,)]: t.bad.append("the test does not meet a call that still runs")
        t.play(); bad = t.judge(["A10"]); got = t.data()["a1"].get("finished"); sent = [l for l in t.letters if l[2] != "_thanks"]
        ok = [["a: call.deadline"]] + ([["a: order for a was number 1"]] if k and late else [])  # stopped before its time was over, and the answer came first
        if got not in ok: bad.append(f"the asker did not go on as it should: {got}")
        if len({l[0] for l in sent}) != 1 or len(sent) != 1: bad.append("not one request")
        rows = t.q("a1", "SELECT count(*) FROM _sim_journal WHERE event = 'incoming'")
        if rows != [(1,)]: bad.append("the end of a request was recorded more than once")
        if t.data()["w1"].get("finished", []) != ["for a"]: bad.append("the other actor did not finish what it was asked")
        (asked, due), = t.q("a1", "SELECT wall_ns, due_ns FROM _sim_journal WHERE event = 'outgoing'"); (over, woke), = t.q("a1", "SELECT wall_ns, (SELECT max(wall_ns) FROM _sim_journal w WHERE w.event = 'woke' AND w.pos < j.pos) FROM _sim_journal j WHERE event = 'incoming'")
        if not 0 <= (due or 0) - asked - 900 * 10**6 < 10**8: bad.append("the deadline is not the one that was asked for")
        if got == ok[0] and over > max(due or 0, woke) + 5 * 10**8: bad.append("the deadline came late")
        t.moments = set(t.moments) | {"too late" if got == ok[0] else "in time"}
        return bad
    return [(k, late) for k in range(0, n + 1) for late in (0, 1, 2)], play, ["too late"]


def m_thanks():
    def play(t, which, again):
        PLAYS[which](t); t.play(); old = [l for l in t.letters if l[1] == "w1"]; before = t.data()
        t.run("w1", extra=["\t".join(["0", "letter", c, "1", act, args, "-"]) for c, _, act, args in old * again], letters=False, SETTLE=1)
        gone = [bytes.fromhex(r) for c, act, r in t.heard if act != "_thanks"]
        if len(gone) != again * len([l for l in old if l[2] != "_thanks"]) or not all(b"gone" in g[:40] for g in gone): t.bad.append("a late copy of a request is not told that it is over")
        if t.data() != before: t.bad.append("a late copy of a request ran")
        if t.q("w1", "SELECT count(*) FROM _calls WHERE number GLOB 'ask:*' AND (state <> 3 OR answer IS NOT NULL)") != [(0,)]: t.bad.append("an answer is kept although the asker has it")
        return t.judge(["A10"]) + right(t, which)
    return [(w, n) for w in ("orders", "twice") for n in (1, 3)], play, []


def sealed(key, what, *words):
    """The seal as calls/seal.h describes it, made without the server's code. `key`: which of KEY."""
    n = lambda x: x.to_bytes(8, "little"); t = lambda b: n(len(b)) + b; nr, k = KEY.split(",")[key].split(":")
    return nr + "." + hmac.digest(bytes.fromhex(k), b"frozen seal 1" + n(int(nr)) + t(what.encode()) + t(b"".join(t(w) if isinstance(w, bytes) else n(w) for w in words)), "sha256").hex()


def m_forged():
    """From an honest letter, everything that somebody without the key could make of it."""
    def text(s): return cbor(s)
    def play(t, how):
        orders(t); t.run("a1", t.asks["a1"]); child, _, act, args = t.letters[0]; raw = bytes.fromhex(args); at = raw.index(b"frozen_seal"); seal = raw[at + 11:]; line = lambda c, a, b: "\t".join(["0", "letter", c, "1", a, b.hex(), "-"])
        plain = raw[:raw.index(b"\xa3", raw.index(b"wait_ms"))]
        other = raw.replace(b"for a", b"for z")
        made = {"no seal": [line(child, act, plain + b"\xa1" + text("frozen_call") + text(child))], "empty seal": [line(child, act, raw[:at + 11] + text(""))], "changed seal": [line(child, act, raw[:-1] + bytes([raw[-1] ^ 1]))],
                "other input": [line(child, act, other)], "other action": [line(child, "tour", raw)], "other number": [line(child, act, raw.replace(child.encode()[-8:], b"00000000"))],
                "old key": [line(child, act, raw.replace(b"7." + raw[raw.rindex(b"7.") + 2:], b"3." + raw[raw.rindex(b"7.") + 2:]))], "fetch": [line(child, "_attach", b"\x81" + text(child)), line(child, "_peek", b"\x81" + text(child))]}
        if how in made:
            t.run("w1", extra=made[how], letters=False)
            if not t.heard or any(r[0] != "-" and b"bad_number" not in bytes.fromhex(r) for _, _, r in t.heard): t.bad.append(f"a forged request was not refused: {t.heard}"[:200])
            if t.q("w1", "SELECT count(*) FROM _calls") != [(0,)] or t.data()["w1"].get("started"): t.bad.append("a forged request left something behind")
        elif how in ("made by the format", "sealed with the next key"):  # the control: somebody with a key gets in
            hashed = hashlib.sha256(len(act).to_bytes(8, "little") + act.encode() + plain[1:]).hexdigest(); mine = [sealed(i, "ask", hashlib.sha256(b"one").digest()[:16], f"{child} {hashed}".encode(), 0) for i in (0, 1)]
            if raw[at + 11:] != b"\x7a" + len(mine[0]).to_bytes(4, "big") + mine[0].encode(): t.bad.append("the seal is not made as it is described")
            t.run("w1", extra=[line(child, act, raw[:at + 11] + text(mine[how != "made by the format"]))], letters=False)
            if b"answered" not in bytes.fromhex(t.answers.get(child, "")): t.bad.append("a good seal was refused")
        elif how.startswith("visit"):
            nr = b"\x1b" + (999).to_bytes(8, "big"); mine = hashlib.sha256(b"one").digest()[:16]
            word_ = {"visit": text("7." + "0" * 64), "visit without": b"\xf6", "visit for another": text(sealed(0, "visit", mine, b"a1", 999)), "visit by another number": text(sealed(0, "visit", mine, b"w1", 998)), "visit with the seal of another message": text(sealed(0, "remove", mine, b"w1", 999)), "visit by the format": text(sealed(0, "visit", mine, b"w1", 999))}[how]
            t.run("w1", extra=[line("visit", "_visit", b"\x82" + nr + word_)], letters=False, FROZEN_WATCHER=1, WATCHER="ok")
            if [r[:1] for _, _, r in t.heard] != (["f"] if how == "visit by the format" else ["-"]): t.bad.append(f"a visit was answered wrongly: {t.heard}"[:200])
        elif how == "a saved request with another number":  # the row's own seal is right: that one needs no key
            db = sqlite3.connect(t.s["a1"].f + "/db"); cols = "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended"; row = list(db.execute(f"SELECT {cols} FROM _calls").fetchone())
            n8 = lambda x: x.to_bytes(8, "little"); raw_ = lambda v: n8(v) if isinstance(v, int) else n8(len(v or b"")) + (v.encode() if isinstance(v, str) else v or b"")
            if db.execute("SELECT seal FROM _calls").fetchone()[0] != hashlib.sha256(b"".join(map(raw_, row))).digest(): t.bad.append("the test does not know how a row is sealed")
            thief = "ask:" + "ab" * 32; row[6] = row[6].replace(child.encode(), thief.encode())
            db.execute("UPDATE _calls SET place = ?, seal = ?", (row[6], hashlib.sha256(b"".join(map(raw_, row))).digest())); db.commit(); db.close()
            t.run("a1", SETTLE=1)
            if any(l[0] == thief for l in t.letters): t.bad.append("a request went out in the name of another call")
            if t.q("a1", "SELECT state, fault_code FROM _calls") != [(2, "damaged")]: t.bad.append("a request with a number of another call is not refused")
            return t.bad
        else:  # the answer is there, the asker does not have it yet
            t.run("w1"); before = t.q("w1", "SELECT * FROM _calls"); t.run("w1", extra=[line(child, "_thanks", b"\x82" + text(child) + (seal if how == "the seal of the request" else text("7." + "0" * 64) if how == "thanks" else b"\xf6"))], letters=False)
            if t.q("w1", "SELECT * FROM _calls") != before: t.bad.append("forged thanks dropped an answer")
            if [r[:1] for _, _, r in t.heard] != ["-"]: t.bad.append("forged thanks were not refused")
        t.play(); return t.judge(["A10"]) + right(t, "orders")
    return [(h,) for h in ("no seal", "empty seal", "changed seal", "other input", "other action", "other number", "old key", "fetch", "thanks", "thanks without", "the seal of the request", "made by the format", "sealed with the next key",
        "visit", "visit without", "visit for another", "visit by another number", "visit with the seal of another message", "visit by the format", "a saved request with another number")], play, []


def m_secret():
    words = [SECRETS["RIVET_TOKEN"], "engine.example"] + [k.split(":")[1][:20] for k in KEY.split(",")]; words = [w.encode() for w in words] + [bytes.fromhex(w) for w in words[2:]]
    def play(t, which, kill):
        PLAYS[which](t); said = []; real = t.run
        def spy(name, *a, **k):  # also what a later row replaces
            x = real(name, *a, **k); said.append(t.s[name].stderr.encode()); look(); return x
        t.run = spy; n = 0
        def look():
            nonlocal n
            for folder, _, files in os.walk(t.f):
                for x in files:
                    b = open(f"{folder}/{x}", "rb").read(); n += 1
                    if any(w in b or w.hex().encode() in b for w in words): t.bad.append(f"a secret is in {x}")
        t.play((2, kill))
        if any(w in b for w in words for b in said): t.bad.append("a secret is in a message of the server")
        if n < 10: t.bad.append("the test looked at nothing")
        return t.judge(["A10"])
    return [(w, k) for w in PLAYS for k in (0, 20, 40)], play, []


def m_off():
    def play(t, why):
        orders(t); env = {"no key": dict(FROZEN_KEY=""), "no setting": dict(FROZEN_ASKS=0), "watcher without a key": dict(FROZEN_KEY="", FROZEN_WATCHER=1, FROZEN_ASKS=0, WATCHER="ok"), "no number": {}}[why]; asks = t.asks["a1"]; extra = [t.s["a1"].send(asks[0], numbered=False)] if why == "no number" else []
        if extra: t.s["a1"].loose = {"n-a"}  # nothing is recorded of it, and nothing was promised
        t.run("a1", [] if extra else asks, extra=extra, SETTLE=1, **env); got = t.data()["a1"].get("finished"); said = t.s["a1"].stderr
        if got != ["a: wall.not_offered"]: t.bad.append(f"the program does not hear that it cannot ask: {got}")
        if t.letters: t.bad.append("a request was sent although that is off")
        if why not in ("no setting", "no number") and "stay off: FROZEN_KEY is not set" not in said: t.bad.append("the server does not say why")
        return t.bad
    return [(w,) for w in ("no key", "no setting", "watcher without a key", "no number")], play, []


def m_large():
    def play(t, how):
        t.first("a1", [wish("n-a", "buy", "a", "w1")]); t.run("a1", t.asks["a1"]); child, _, _, _ = t.letters[0]
        if how == "answer": t.answers[child] = (b"\xa2" + cbor("frozen_call") + cbor("answered") + cbor("value") + cbor(dict(text="x" * 66000, asked=1))).hex(); want = ["a: wall.too_large"]
        if how == "error": t.answers[child] = (b"\xa4" + b"".join(cbor(k) + cbor(v) for k, v in dict(frozen_call="failed", group="user", code="no", message="x" * 70000).items())).hex(); want = ["a: wall.too_large"]
        if how == "refused": t.answers[child] = (b"\xa4" + b"".join(cbor(k) + cbor(v) for k, v in dict(frozen_call="too_large", group="call", code="too_large", message="no").items())).hex(); want = ["a: call.too_large"]
        if how == "old server": t.answers[child] = cbor(dict(text="done", asked=1)).hex(); want = ["a: call.not_kept"]
        t.run("a1", SETTLE=1); got = t.data()["a1"].get("finished")
        return t.bad + ([] if got == want else [f"the asker does not hear it: {got}"])
    return [(h,) for h in ("answer", "error", "refused", "old server")], play, []


MODES = dict(stops=m_stops, odd=m_odd, late=m_late, deadline=m_deadline, thanks=m_thanks, forged=m_forged, secret=m_secret, off=m_off, large=m_large)


def main(name):
    t = time.time(); jobs, play, expect = MODES[name](); every = len(jobs); jobs = jobs[SHARD[0]::SHARD[1]]; reached = collections.Counter()
    with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool: found = list(pool.map(lambda j: (j, town(play, *j)), jobs))
    for _, (_, moments, _) in found: reached.update(set(moments))
    bad = [(j, b) for j, (b, _, _) in found if b]; missing = [e for e in expect if not reached[e]]
    print(f"{name}: {'RED' if bad else 'DOES NOT COUNT' if missing or not jobs else 'green'}, {len(jobs)}{f' of {every}' if every > len(jobs) else ''} stories, {len(bad)} went wrong in {time.time() - t:.0f} s", flush=True)
    for x, c in collections.Counter(x for _, b in bad for x in set(b)).most_common(int(os.environ.get("KINDS", 7))): print(f"    {c} x {x}")
    if missing and not bad: print("    never reached:", ", ".join(missing))
    for j, b in bad[:int(os.environ.get("SHOW", 2))]: print("    story", *j, "->", "; ".join(b)[:500])
    return bool(bad or missing or not jobs)


if __name__ == "__main__": sys.exit(max([main(m) for m in sys.argv[1:] or MODES]))
