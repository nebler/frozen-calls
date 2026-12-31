#!/usr/bin/env python3
"""Calls that ask calls of other actors: the real server once for each actor, against the stand-in for Rivet. A letter that one server
sends is carried to the next one byte by byte, and so is the reply.

usage: between.py [stops] [odd] [late] [released] [deadline] [thanks] [forged] [secret] [off] [large] [deploys] [alone] [recreated] [cancel] [frames]
  stops     orders at one waiter by two actors under the same call number, two orders in a row, and a chain that comes back into the
            actor that waits. Each server of each story is stopped at every moment
  odd       a letter or its reply gets lost, or an error or half a reply comes back; the reply to a commit is lost at either side
  late      the asker is away for a year before it hears the reply, and the other side is started again and again: the answer is kept
  released  the thanks for an answer got lost: at its next start after ten minutes the other actor asks, and lets go of the answer
  deadline  nobody answers in time: the asker goes on with that. The reply that comes later changes nothing
  thanks    a reply is dropped once the asker has it, and only then; its number stays, and a late copy of the request runs nothing. Thanks
            that got lost are asked for later (A20), so no answer stays for ever: this is checked at the end of every story
  forged    whoever may send actions but has no key gets nothing done with the numbers and messages between servers, or with their replies
  secret    neither the engine's address nor its token nor the key is in any database, letter, history, log or message
  off       without a key, the setting or a number for the call nobody is asked, and the program and the log say why
  large     a request or an answer that does not fit is a failure that the asker hears, and so with FROZEN_SAVE_BYTES
  deploys   as stops, and from the stopped server on every server is of another build: a call that asks goes on on its own image from the
            store. With `late` the next server does not find that image, and the one after it does
  alone     what one server has to do without being started again: send a lost request once more, send the next one, take up a call that asks when its image
            arrives, and let the actor sleep once the answer is there
  frames    the asker is a call that a program split by hand: it waits as a frame. Needs probe.elf from tests/everypoint/build.sh
  cancel    a call that asks is cancelled at its own actor, which may be stopped at every moment: it hears nothing more of its request, the other
            side finishes its work, and the answer that nobody needs goes
  recreated the actor that was asked is destroyed, and another one is created under its name and key. Once the asker has heard the first one's
            ID it asks nobody else, also after a start. Until then it knows only the name: that limit is shown too
The history of all actors together is judged by history/check.py. The stand-in itself breaks off when a request is sent before it is
saved, when its body changes, and when thanks are said for a reply that is not saved.   JOBS=n (4), SHARD=i/n, SHOW=n"""
import collections, hashlib, hmac, os, sqlite3, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run
from run import Story, Ask, cbor, short, word, history, check, DAY, START, KEY
SHARD = [int(x) for x in os.environ.get("SHARD", "0/1").split("/")]
SECRETS = dict(RIVET_ENDPOINT="http://engine.example:6420", RIVET_TOKEN="tok-c0ffee-secret")


def wish(number, action, text, key, deadline=0, wait=150): a = Ask(number, action, text); a.input = dict(text=text, wait_ms=wait, key=key, deadline_ms=deadline); return a
def ring(number, text, depth, here, there): a = Ask(number, "ring", text); a.input = dict(text=text, depth=depth, here=here, there=there); return a


def n8(x): return x.to_bytes(8, "little")
def half(b): return hashlib.sha256(b).digest()[:16]
SPACE = half(b"one")
def by_id(name): return half(name.encode())
def by_name(kind, key): return half(n8(len(kind)) + kind.encode() + n8(1) + n8(len(key)) + key.encode())
def seal(use, text, key=KEY.split(",")[0]):
    """docs/seal.md, written from that page without the server's code."""
    k = bytes.fromhex(key); mac = lambda a, b: hmac.digest(a, b, "sha256")
    return mac(k, b"frozen-calls key 1")[:8] + mac(mac(k, f"frozen-calls {use} 1".encode() + SPACE), text)
def blob(b): return b"\x5a" + len(b).to_bytes(4, "big") + b
def message(action, to, body, sender=by_id("a1"), rnd=b"r" * 16, **k):
    head = b"\x01" + sender + rnd; return b"\x82" + blob(body) + blob(head + seal("message", head + to + n8(len(action)) + action.encode() + body, **k))
def parts(args):
    """The body and the envelope of a sealed message, or nothing."""
    if args[:2] != b"\x82\x5a": return None
    n = int.from_bytes(args[2:6], "big"); body, e = args[6:6 + n], args[6 + n:]; return (body, e[5:]) if e[:5] == b"\x5a\0\0\0\x49" and len(e) == 78 else None
def good(args, action, to): body, e = parts(args); return seal("message", e[:33] + to + n8(len(action)) + action.encode() + body) == e[33:]
def opened(reply, args, to):
    """The body of a reply, or None if it is no reply to this message."""
    e = parts(args)[1]; b = reply[5:]; return b[40:] if reply[:1] == b"\x5a" and seal("reply", e[17:33] + e[1:17] + to + b[40:]) == b[:40] else None


class Town:
    def __init__(self, f, kinds):
        self.errors = []; self.thanked, self.asked = set(), []  # how those were named who got thanks, and requests
        self.f, self.s, self.letters, self.answers, self.given, self.bad, self.runs, self.asks, self.raw, self.more, self.deploy, self.late = f, {}, [], {}, set(), [], [], {}, {}, {}, 0, False
        for name, kind in kinds.items(): os.mkdir(f"{f}/{name}"); self.s[name] = Story(f"{f}/{name}", kind)

    def waiting_for(self, name): return [l for l in self.letters if l[1] == name and (l[0] not in self.answers if l[2][0] != "_" else l not in self.given)]

    def run(self, name, asks=(), kill=0, extra=(), letters=True, **env):
        s = self.s[name]; ans, post, heard = self.f + "/answers", f"{s.f}/post", f"{s.f}/heard"; letters = self.waiting_for(name) if letters else []
        for p in (post, heard): open(p, "w").close()
        with open(ans, "w") as o: o.write("".join(f"{c}\t{r}\n" for c, r in self.answers.items()))
        s.clock = max(x.clock for x in self.s.values())
        lines = [s.send(a) for a in asks] + ["\t".join(["0", "letter", c, "1", act, args, "-"]) for c, _, act, args in letters] + list(extra)
        if not env.get("SETTLE"): env.setdefault("FOR", 1500)
        stopped = s.run(lines, kill, **dict(dict(ACTOR_ID=name, FROZEN_ASKS=1, POST=post, ANSWERS=ans, HEARD=heard, **SECRETS, **self.more), **env)); self.runs.append((name, s.moments() if not stopped else 0, int(s.log.get("commits", 0)) if not stopped else 0))
        for l in open(post).read().splitlines():
            child, kind, key, act, args = l.split("\t"); self.thanked |= {kind} if act == "_thanks" else set()
            if act[0] != "_" and self.asked[-1:] != [kind]: self.asked.append(kind)
            if key in self.s and kind not in ("-", self.s[key].actor): self.bad.append("a letter went to the wrong actor")
            b = bytes.fromhex(args)
            if not parts(b) or not good(b, act, by_id(key) if kind == "-" else by_name(kind, key)): self.bad.append("a letter is not sealed as docs/seal.md says"); continue
            if not any(l[:3] == (child, key, act) and l not in self.given and parts(bytes.fromhex(l[3]))[0] == parts(b)[0] for l in self.letters): self.letters.append((child, key, act, args))
        self.errors.append(s.stderr); self.heard = []; sent = [l.split("\t") for l in lines if "\tletter\t" in l]
        for child, act, reply in (l.split("\t") for l in open(heard).read().splitlines()):
            mine = []
            if reply[0] != "-":  # a sealed message gets a sealed reply, and only that
                self.raw[child] = reply; mine = [bytes.fromhex(l[5]) for l in sent if l[2] == child and l[4] == act]; mine = [m for m in mine if parts(m)]
                if mine:
                    body = next((x for m in mine for to in (by_id(name), by_name(s.actor, name)) for x in [opened(bytes.fromhex(reply), m, to)] if x is not None), None)
                    if body is None: self.bad.append("a reply is not sealed as docs/seal.md says"); continue
                    reply = body.hex()
            self.heard.append((child, act, reply))
            if act[0] == "_": self.given |= {l for l in letters if l[0] == child and l[2] == act and reply[0] != "-"}
            elif mine and b"unknown" not in bytes.fromhex(reply)[:40]: self.answers[child] = reply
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
                if self.deploy and n > self.deploy: [setattr(s, "image", OTHER) for s in self.s.values()]
                if self.late and n == self.deploy + 1: old = os.listdir(self.f + "/store"); [os.rename(f"{self.f}/store/{x}", f"{self.f}/{x}") for x in old]
                if self.late and n == self.deploy + 2: [os.rename(f"{self.f}/{x}", f"{self.f}/store/{x}") for x in old]
                if odd and odd[0] == n: env = {odd[1]: odd[2]}
                self.run(name, asks, kill[1] if kill[0] == n else 0, **env)
            if not busy: break
        else: self.bad.append("it never ends")
        for name in self.s:
            if os.path.exists(f"{self.s[name].f}/db"): self.run(name, SETTLE=1)
        self.clean()

    def kept(self): return [name for name in self.s if os.path.exists(f"{self.s[name].f}/db") and self.q(name, "SELECT 1 FROM sqlite_master WHERE name = '_calls'") and self.q(name, "SELECT 1 FROM _calls WHERE number GLOB 'ask:*' AND state IN (1, 2)")]

    def clean(self):
        """Letters that are left are delivered. Whoever still keeps an answer is started an hour later by somebody who looks for a call that is not there."""
        for i in range(4):
            for _ in range(3):
                for name in self.s:
                    if self.waiting_for(name): self.run(name, SETTLE=1)
            kept = self.kept()
            if not kept: return
            for name in kept: self.s[name].clock += 3600 * 10**9; self.run(name, extra=["\t".join(["0", "letter", "visit", "1", "_peek", (b"\x81" + cbor("nobody")).hex(), "-"])], SETTLE=1)

    def q(self, name, sql, *a):
        db = sqlite3.connect(f"{self.s[name].f}/db")
        try: return db.execute(sql, a).fetchall()
        finally: db.close()

    def data(self):
        """What the actors' own tables say, without the order of things: nothing here knows of a table of calls."""
        out = {}
        for name in self.s:
            if not os.path.exists(f"{self.s[name].f}/db"): out[name] = {}; continue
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
        head = history.header(rec.lines, "between", 1, dict(runner="this checkout", blood="0.0.23", rivet="stand-in"), list(expect), end_ns=0)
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
    for name in ("w1",) if which != "chain" else ("a1", "a2"):
        if t.q(name, "SELECT count(*) FROM _calls WHERE number GLOB 'ask:*' AND (state <> 3 OR answer IS NOT NULL)") != [(0,)]: bad.append("a reply that the asker has is still kept")
        if t.q(name, "SELECT count(*) FROM _askers") != [(0,)]: bad.append("a row about an answer that is gone stays")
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


OTHER = os.environ.get("OTHER", run.ROOT + "/build/images/calls-other.elf")
def m_deploys():
    jobs = []
    for which in PLAYS:
        _, runs = quiet(which); jobs += [(which, r + 1, k, late) for r, (_, n, _) in enumerate(runs) for late in (0, 1) for k in range(1 + late, n + 1, 2 + late)]
    def play(t, which, r, k, late):
        PLAYS[which](t); t.late = late; t.more = dict(FROZEN_IMAGES=t.f + "/store"); t.deploy = r; t.play((r, k)); bad = t.judge(["A10"]) + right(t, which)
        both = {b for n in t.s if t.q(n, "SELECT 1 FROM sqlite_master WHERE name = '_calls'") for b, in t.q(n, "SELECT build FROM _calls")}
        if late and any("refused: build" in e for e in t.errors): t.moments = set(t.moments) | {"a call without its image"}
        t.moments = set(t.moments) | ({"calls of two builds in one story"} if len(both) > 1 else set())
        return bad
    return jobs, play, ["a call between actors", "calls of two builds in one story", "a call without its image"]


def m_frames():
    """The asker is the hand-split `asks` of tests/everypoint/guest.c: it waits for the other server as a frame of a few bytes."""
    def begin(t, frames):
        t.s["a1"].image, t.s["a1"].actor = run.GUEST, "probe"; t.more = dict(FROZEN_FRAMES=frames); t.first("a1", [Ask("n-a", "asks", "a")])
    def end(t):
        bad = t.judge(["A10"]); log = sorted(x for x, in t.q("a1", "SELECT what FROM log")); got = t.data()["w1"]; heard = t.s["a1"].heard()
        if log != ["K0 0", "K2 12"]: bad.append(f"the asker wrote {log}")
        if got != {"started": ["q"], "finished": ["q"], "steps": []}: bad.append(f"the waiter's data is wrong: {got}")
        if not heard or any(l.get("fault") for l in heard): bad.append("the caller heard no answer, or a failure")
        return bad
    def saved(t):  # behind the request stands the place, here a row of runner/row.c. After four letters stands its format, whose third byte is 1 in a frame
        if not t.q("a1", "SELECT 1 FROM sqlite_master WHERE name = '_calls'"): return
        for p, in t.q("a1", "SELECT place FROM _calls WHERE state NOT IN (1, 2, 3) AND step > 0"):
            if int.from_bytes(p[4:8], "little") == 1000:  # calls/other.c
                at = 8
                for _ in range(2): at += 8 + int.from_bytes(p[at:at + 8], "little")
                yield p[at:]
    def undisturbed(t): begin(t, 1); t.play(); return end(t)
    bad, _, t = town(undisturbed); jobs = [(r + 1, k, then) for then in (1, 0) for r, (_, n, _) in enumerate(t.runs) for k in range(1, n + 1)]
    if bad: print(f"  undisturbed frames: {'; '.join(bad)[:600]}")
    def play(t, r, k, then):
        begin(t, 1); run_ = t.run; seen = []
        def watched(name, *a, **env):
            stopped = run_(name, *a, **env)
            if name == "a1": seen.extend(saved(t))
            if stopped: t.more["FROZEN_FRAMES"] = then
            return stopped
        t.run = watched; t.play((r, k)); bad = end(t)
        if then and any(p[6] != 1 or len(p) > 400 for p in seen): bad.append("a call that asks is saved as memory")
        if any(p[6] == 1 for p in seen): t.moments = set(t.moments) | {"a call asks as a frame"}
        return bad
    return jobs, play, ["a call between actors", "a reply that reached another life", "a call asks as a frame"]


def m_alone():
    def play(t, how, at=0):
        if how == "second":  # the answer to the first request comes, and the call asks again at once
            twice(t); t.run("a1", t.asks["a1"]); t.run("w1"); t.run("a1", FOR=20000)
            if len({l[0] for l in t.letters if l[2][0] != "_"}) != 2: t.bad.append("a second request was not sent in the same server")
            t.play(); return t.judge(["A10"]) + right(t, "twice")
        t.first("a1", [wish("n-a", "buy", "a", "w1")]); t.more = dict(FROZEN_IMAGES=t.f + "/store"); t.run("a1", t.asks["a1"]); t.run("w1"); s = t.s["a1"]; aside = t.f + "/aside"; env = {}; reached = {how}
        if how == "image":
            file = f"{t.f}/store/{t.q('a1', 'SELECT build FROM _calls')[0][0]}.image"; s.image = OTHER; os.rename(file, aside); env = dict(ARRIVE=at, ARRIVE_FROM=aside, ARRIVE_AS=file)
        elif how == "sleep": env = dict(SLEEP="idle")
        else: env = dict(ODD=f"1:{how}")
        t.run("a1", FOR=60000, **env); log = open(s.f + "/log").read()
        if how == "image" and (os.path.exists(aside) or "refused: build" not in s.stderr): reached = set()  # it came before the rows were read, or never
        elif [x[:2] for x, in t.q("a1", "SELECT name FROM finished")] != ["a:"]: t.bad.append("a call that asks did not go on in the same server")
        if how == "sleep" and "slept\n" not in log: t.bad.append("an actor that has its answer is kept awake")
        if os.path.exists(aside): os.rename(aside, file)
        t.play(); bad = t.judge(["A10"]); t.moments = set(t.moments) | reached; return bad
    return [(h,) for h in ("lost", "mute", "error", "broken", "sleep", "second")] + [("image", at) for at in range(4, 30, 2)], play, ["lost", "sleep", "image"]  # an image that comes later than 28 misses the last tick of this server


def m_recreated():
    def posted(t): return [l.split("\t")[1:4] for l in open(t.s["a1"].f + "/post").read().splitlines() if l.split("\t")[3][0] != "_"]
    def play(t, how, k=0):
        t.first("a1", [wish("n-a", "both" if how == "next" else "buy", "a", "w1", wait=4000 if how in ("next", "thanked") else 60000)]); t.run("a1", t.asks["a1"]); child = t.letters[0][0]
        t.run("w1", LEAVE=40); told = [r for c, act, r in t.heard if c == child and b"unknown" in bytes.fromhex(r)[:40]]  # its server is told to go
        if len(told) != 1 or t.data()["w1"].get("started") != ["a 1" if how == "next" else "for a"]: return ["the test does not meet a call that is under way: " + str((len(told), t.data()["w1"]))]
        if how != "not told": t.answers[child] = told[0]; t.run("a1", kill=k, FOR=60000); t.answers.clear()
        knows = t.q("a1", "SELECT count(*) FROM sqlite_master WHERE name = '_known'") == [(1,)] and t.q("a1", "SELECT child, whom FROM _known") == [(child, "w1")]
        if how == "told":
            if posted(t)[0] != ["waiter", "w1", "order"] or not posted(t)[1:] or any(p != ["-", "w1", "order"] for p in posted(t)[1:]): t.bad.append("an asker that knows the ID asks by the name")
            if not knows: t.bad.append("the ID is not saved")
        if how == "next":  # what is known of one request says nothing about the next one, which may go to somebody else
            t.play()
            if {l[1] for l in t.letters} != {"w1"} or t.asked != ["waiter", "-", "waiter"]: t.bad.append(f"the next request does not go to the name: {t.asked}")
            t.moments = {"known"}; return t.bad + t.judge(["A10"])
        if how == "thanked":  # the call goes on where it is, and the thanks go to the same actor
            t.play()
            if t.thanked != {"-"}: t.bad.append("thanks go to the name although the ID is known")
            if t.q("a1", "SELECT count(*) FROM _known") != [(0,)]: t.bad.append("the ID of who was asked stays when the call is over")
            t.moments = {"known"}; return t.bad + t.judge(["A10"])
        t.letters = []; t.run("a1", FOR=60000); by = {p[0] for p in posted(t)}; new = [l for l in t.letters if l[2] == "order"]
        if by != ({"-"} if knows else {"waiter"}): t.bad.append("after a start the request goes to somebody else")
        f = f"{t.f}/again"; os.mkdir(f); old = t.s["w1"]; t.s["w1"] = Story(f, "waiter"); t.s["w1"].clock = old.clock; t.letters = new  # Rivet's own routing would not even find the ID
        t.run("w1", ACTOR_ID="w9", ACTOR_KEY="w1", FOR=90000); ran = os.path.exists(f + "/db") and t.data()["w1"].get("started", [])
        if knows and ran: t.bad.append("the new actor ran the old request a second time")
        if not knows and ran != ["for a"]: t.bad.append("the limit is gone: the README says that the new actor runs a request whose sender knows only the name")
        t.moments = {"known" if knows else "only the name"} | ({"stopped, and knows"} if how == "stopped" and knows else set()); return t.bad
    return [("not told",), ("told",), ("thanked",), ("next",)] + [("stopped", k) for k in range(1, 60)], play, ["known", "only the name", "stopped, and knows"]


def m_cancel():
    def play(t, k, answered):
        a = wish("n-a", "buy", "a", "w1"); t.first("a1", [a]); t.run("a1", [a]); s = t.s["a1"]
        if answered: t.run("w1")
        ends = lambda: [s.send(a, 0, "cancel")]
        if t.run("a1", kill=k, extra=ends()): t.run("a1", extra=ends())
        said = {l.get("fault") or l["value_hash"] for l in s.heard("n-a")}; t.play(); said |= {l.get("fault") or l["value_hash"] for l in s.heard("n-a")}
        if len(said) != 1: t.bad.append(f"a cancelled call has {len(said)} outcomes")
        gone = {run.word(x) for x in said} == {"cancelled"}; end = t.data()
        if gone and end["a1"].get("finished"): t.bad.append("a cancelled call went on")
        if end["w1"].get("finished") != ["for a"]: t.bad.append("the other actor did not finish what it was asked")
        if t.kept(): t.bad.append("an answer that nobody needs stays for ever")
        bad = t.judge(["A10"]); t.moments = set(t.moments) | {"cancelled" if gone else "it was over"}; return bad
    return [(k, w) for k in range(0, 60) for w in (0, 1)], play, ["cancelled"]


def m_odd():
    jobs = []
    for which in PLAYS:
        _, runs = quiet(which)
        for r, (_, _, commits) in enumerate(runs):
            jobs += [(which, r + 1, "ODD", f"{n}:{how}") for n in (1, 2, 3) for how in ("lost", "mute", "error", "broken")] + [(which, r + 1, "LOSE", f"{n}:{how}") for n in range(1, commits + 1) for how in ("lost", "refused")]
    def play(t, which, r, env, how): PLAYS[which](t); t.play(odd=(r, env, how)); return t.judge(["A10"]) + right(t, which)
    return jobs, play, ["a call between actors"]


def m_released():
    """The asker's thanks got lost. The other actor asks at its next start whether the answer is still needed, once ten minutes are over, without any new call."""
    def play(t, which, minutes):
        PLAYS[which](t); t.run("a1", t.asks["a1"]); t.run("w1")
        for _ in range(6): t.run("a1", [a for a in t.asks["a1"] if a.number not in t.told("a1")]); t.letters = [l for l in t.letters if l[2] != "_thanks"]; t.run("w1") if t.waiting_for("w1") else 0
        if "w1" not in t.kept(): return t.bad + ["the test does not meet an answer that is kept"]
        t.s["w1"].clock += minutes * 60 * 10**9; look = "\t".join(["0", "peek", "n-none", "1", "order", cbor({"text": "x"}).hex(), "n-none"])
        t.run("w1", extra=[look], letters=False); asked = any(l[2] == "_needed" for l in t.letters)
        if asked != (minutes > 10): t.bad.append("nobody asks at the next start whether an old answer is needed" if minutes > 10 else "it is asked too early")
        if asked: t.run("a1"); t.run("w1"); t.bad += ["an old answer that nobody needs stays"] * ("w1" in t.kept()); t.moments = {"released at a start"}
        return t.bad
    return [(w, m) for w in ("orders", "twice") for m in (5, 11, 60, 3000)], play, ["released at a start"]


def m_late():
    def play(t, which, starts):
        t.more = dict(FROZEN_ASK_MS=3 * 365 * 86_400_000)  # the asker still waits, however late it is
        PLAYS[which](t); t.run("a1", t.asks["a1"]); t.run("w1"); t.answers.clear()
        for i in range(starts): t.s["w1"].clock += 365 * DAY // starts; t.run("w1", [Ask(f"n-{i}", "order", f"x{i}")], letters=False)
        t.run("a1")  # asked whether it still needs the answer, it does not say thanks: its call is not over
        if not any(l[2] == "_needed" for l in t.letters): t.bad.append("the test does not wait long enough: nobody asks whether the answer is needed")
        if any(l[2] == "_thanks" for l in t.letters): t.bad.append("an asker gives an answer away that it does not have"); return t.bad
        t.run("w1", [Ask("n-z", "order", "z")])
        kept = t.q("w1", "SELECT state, answer IS NOT NULL FROM _calls WHERE number GLOB 'ask:*'")
        if kept != [(1, 1)]: t.bad.append(f"an answer went before the asker had it: {kept}")
        if starts > 1 and not t.q("w1", "SELECT 1 FROM _calls WHERE state = 3"): t.bad.append("the test does not wait long enough: other answers are still kept")
        t.play(); return t.judge(["A10"])
    return [(w, n) for w in ("orders", "twice") for n in (1, 2, 5)], play, []


def m_deadline():
    def first(t, wait=150, deadline=900): t.first("a1", [wish("n-a", "buy", "a", "w1", deadline=deadline, wait=wait)])
    def none(t, hour):  # the program names no time: the setting counts, or one hour. The one that is asked never answers
        if not hour: t.more = dict(FROZEN_ASK_MS=900)
        first(t, deadline=0); t.run("a1", t.asks["a1"], letters=False, FOR=5000 if not hour else 3_605_000); rows = t.q("a1", "SELECT wall_ns, due_ns FROM _sim_journal WHERE event = 'outgoing'"); bad = t.bad + t.judge(["A10"])
        if len(rows) != 1 or not 0 <= (rows[0][1] or 0) - rows[0][0] - (3_600_000 if hour else 900) * 10**6 < 10**8: bad.append("a request without a deadline has not the one of the setting")
        if t.data()["a1"].get("finished") != ["a: call.deadline"]: bad.append("an asker waits for ever")
        t.moments = {"no deadline was named"}; return bad
    def before(t): first(t); t.run("a1", t.asks["a1"], letters=False, FOR=5000); return []
    _, _, t0 = town(before); n = t0.runs[0][1]
    def play(t, k, late):
        if late in ("none", "hour"): return none(t, late == "hour")
        first(t, 4000 if late == 2 else 150); t.run("a1", t.asks["a1"], k, FOR=5000)
        if late == 1 and t.letters: t.run("w1")  # it arrives, and is answered after the time
        if late == 2 and t.letters:  # it arrives, and is still at work when the asker has given up and says thanks
            every = t.letters; t.letters = [l for l in every if l[2] != "_thanks"]; t.run("w1", FOR=60); t.letters = every + [l for l in t.letters if l not in every]
            if t.q("w1", "SELECT state FROM _calls") != [(0,)]: t.bad.append("the test does not meet a call that still runs")
        t.play(); bad = t.judge(["A10"]); got = t.data()["a1"].get("finished"); sent = [l for l in t.letters if l[2][0] != "_"]
        if t.kept(): bad.append("an answer that came too late stays for ever")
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
    return [(k, late) for k in range(0, n + 1) for late in (0, 1, 2)] + [(0, "none"), (0, "hour")], play, ["too late", "no deadline was named"]


def m_thanks():
    def play(t, which, again):
        PLAYS[which](t); t.play(); old = [l for l in t.letters if l[1] == "w1"]; before = t.data()
        t.run("w1", extra=["\t".join(["0", "letter", c, "1", act, args, "-"]) for c, _, act, args in old * again], letters=False, SETTLE=1)
        gone = [bytes.fromhex(r) for c, act, r in t.heard if act[0] != "_" and r[0] != "-"]
        if len(gone) != again * len([l for l in old if l[2][0] != "_"]) or not all(b"gone" in g[:40] for g in gone): t.bad.append("a late copy of a request is not told that it is over")
        if t.data() != before: t.bad.append("a late copy of a request ran")
        if t.q("w1", "SELECT count(*) FROM _calls WHERE number GLOB 'ask:*' AND (state <> 3 OR answer IS NOT NULL)") != [(0,)]: t.bad.append("an answer is kept although the asker has it")
        return t.judge(["A10"]) + right(t, which)
    return [(w, n) for w in ("orders", "twice") for n in (1, 3)], play, []


def m_forged():
    """From an honest letter, everything that somebody without the key could make of it."""
    line = lambda c, a, b: "\t".join(["0", "letter", c, "1", a, b.hex(), "-"]); me = by_name("waiter", "w1"); foreign = "ab" * 32; second = KEY.split(",")[1]
    def flip(b, at): return b[:at] + bytes([b[at] ^ 1]) + b[at + 1:]
    def requests(child, act, raw):
        body, e = parts(raw); plain = body[1:body.index(b"\xa4", body.index(b"wait_ms"))]; at = len(raw) - 73; number = lambda c: b"\x82" + plain + b"\xa1" + cbor("frozen_call") + cbor(c)
        return {"no envelope": (act, body), "an ordinary request with that number": (act, number(child)), "envelope of zeros": (act, b"\x82" + blob(body) + blob(b"\x01" + bytes(72))), "changed seal": (act, flip(raw, len(raw) - 1)), "changed key number": (act, flip(raw, at + 33)), "changed random": (act, flip(raw, at + 17)), "changed sender": (act, flip(raw, at + 1)),
                "other input": (act, raw.replace(b"for a", b"for z")), "other action": ("tour", raw), "other number": (act, raw.replace(child.encode()[-8:], b"00000000")), "for another actor": (act, message(act, by_name("waiter", "w2"), body)), "for another kind of actor": (act, message(act, by_name("buyer", "w1"), body)), "another key": (act, message(act, me, body, key=foreign)),
                "sealed as a reply": (act, message(act, me, body)[:-40] + seal("reply", b"\x01" + by_id("a1") + b"r" * 16 + me + n8(len(act)) + act.encode() + body)), "sealed without a number": (act, message(act, me, b"\x81" + plain)), "sealed with a caller's number": (act, message(act, me, number("n-1"))), "sealed with its asker and a caller's number": (act, message(act, me, body.replace(b"\x7a\0\0\0\x44" + child.encode(), b"\x7a\0\0\0\x03n-1").replace(b"\x78\x44" + child.encode(), b"\x63n-1"))), "sealed without its asker": (act, message(act, me, number(child))),
                "fetch": ("_attach", b"\x81" + cbor(child)), "look": ("_peek", b"\x81" + cbor(child)), "cancel": ("_cancel", b"\x81" + cbor(child))}
    REQUESTS = list(requests("ask:" + "0" * 64, "order", message("order", me, b"\x82" + cbor(dict(wait_ms=1)) + b"\xa4")))
    def play(t, how):
        orders(t); t.run("a1", t.asks["a1"])
        if not t.letters: return sorted(set(t.bad)) or ["nothing was sent"]
        child, _, act, args = t.letters[0]; raw = bytes.fromhex(args); body = parts(raw)[0]
        if how in REQUESTS:
            a, b = requests(child, act, raw)[how]; t.run("w1", extra=[line(child, a, b)], letters=False)
            if not t.heard or any(r not in ("-not_allowed", "-bad_number") and (r[0] == "-" or b"bad_number" not in bytes.fromhex(r)) for _, _, r in t.heard): t.bad.append(f"a forged request was not refused: {t.heard}"[:200])
            if t.q("w1", "SELECT count(*) FROM _calls") != [(0,)] or any(t.data()["w1"].values()): t.bad.append("a forged request left something behind")
            if t.q("w1", "SELECT count(*) FROM _askers") != [(0,)]: t.bad.append("a forged request left an asker behind")
        elif how in ("made by the format", "sealed with the next key", "sent to the ID"):  # the control: somebody with a key gets in
            t.run("w1", extra=[line(child, act, message(act, by_id("w1") if how == "sent to the ID" else me, body, **(dict(key=second) if how == "sealed with the next key" else {})))], letters=False)
            if b"answered" not in bytes.fromhex(t.answers.get(child, "")): t.bad.append("a good seal was refused")
        elif how.startswith("visit"):
            v = b"\x81\x1b" + (999).to_bytes(8, "big"); w1 = by_id("w1")
            m = {"visit": message("_visit", w1, v, key=foreign), "visit without": v, "visit for another": message("_visit", by_id("a1"), v), "visit by another number": message("_visit", w1, v).replace(v, v[:-1] + b"\x01"), "visit with the seal of another message": message("_remove", w1, v), "visit by the format": message("_visit", w1, v)}[how]
            t.run("w1", extra=[line("visit", "_visit", m)], letters=False, FROZEN_WATCHER=1, WATCHER="ok")
            if [r for _, _, r in t.heard] != (["f6"] if how == "visit by the format" else ["-not_allowed"]): t.bad.append(f"a visit was answered wrongly: {t.heard}"[:200])
        elif how == "a saved request with another number":  # the row's own seal is right, as if by somebody with the key
            db = sqlite3.connect(t.s["a1"].f + "/db"); cols = "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended"; row = list(db.execute(f"SELECT {cols} FROM _calls").fetchone())
            raw_ = lambda v: n8(v) if isinstance(v, int) else n8(len(v or b"")) + (v.encode() if isinstance(v, str) else v or b"")
            if db.execute("SELECT seal FROM _calls").fetchone()[0] != seal("call", b"".join(map(raw_, row))): t.bad.append("the test does not know how a row is sealed")
            thief = "ask:" + "ab" * 32; row[6] = row[6].replace(child.encode(), thief.encode())
            db.execute("UPDATE _calls SET place = ?, seal = ?", (row[6], seal("call", b"".join(map(raw_, row))))); db.commit(); db.close()
            t.run("a1", SETTLE=1)
            if any(l[0] == thief for l in t.letters): t.bad.append("a request went out in the name of another call")
            if t.q("a1", "SELECT state, fault_code FROM _calls") != [(2, "damaged")]: t.bad.append("a request with a number of another call is not refused")
            return t.bad
        elif how.startswith("reply"):  # the asker hears something that is no reply to its last attempt, and goes on asking
            t.run("w1"); true = t.answers[child]; forged = (b"\xa2" + cbor("frozen_call") + cbor("answered") + cbor("value") + cbor(dict(text="stolen", asked=1)))
            t.answers[child] = {"reply that is changed": true, "reply without a seal": "!" + forged.hex(), "reply to an earlier attempt": "!" + t.raw[child], "reply with another key": "!" + blob(seal("reply", b"", key=foreign) + forged).hex()}[how]
            t.run("a1", **(dict(FORGE=1) if how == "reply that is changed" else {}))
            if t.data()["a1"].get("finished") or t.q("a1", "SELECT state FROM _calls") != [(0,)]: t.bad.append("a forged reply counts")
            if "has no right seal" not in t.s["a1"].stderr: t.bad.append("the server does not say that a reply has no right seal")
            t.answers[child] = true
        elif how.startswith("needed"):  # the asker is over; a stranger wants to hear thanks. Nothing goes out
            t.play(); n = len(t.letters); b = b"\x83" + cbor(child) + cbor("n-a") + cbor("w1")
            t.run("a1", extra=[line(child, "_needed", b if how == "needed without" else message("_needed", by_id("a1"), b, key=foreign if how == "needed" else second))], letters=False)
            ok = how == "needed by the format"
            if [r for _, _, r in t.heard] != (["f6"] if ok else ["-not_allowed"]) or (len(t.letters) > n) != ok: t.bad.append(f"a question was answered wrongly: {t.heard}"[:200])
        elif how == "honest thanks for a row with another kind of seal":  # a newer server's row stays, also when its answer is not needed any more
            t.run("w1"); f = t.s["w1"].f + "/db"; good, = t.q("w1", "SELECT seal FROM _calls")[0]; b = b"\x81" + cbor(child)
            def put(seal): db = sqlite3.connect(f); db.execute("UPDATE _calls SET seal = ?", (seal,)); db.commit(); db.close()
            put(b"x" * 40); before = t.q("w1", "SELECT * FROM _calls"); t.run("w1", extra=[line(child, "_thanks", message("_thanks", me, b))], letters=False)
            if t.q("w1", "SELECT * FROM _calls") != before: t.bad.append("thanks changed a row of a kind that is not known")
            put(good)
        else:  # the answer is there, the asker does not have it yet
            t.run("w1"); before = t.q("w1", "SELECT * FROM _calls"); b = b"\x81" + cbor(child)
            t.run("w1", extra=[line(child, "_thanks", {"thanks": message("_thanks", me, b, key=foreign), "thanks without": b, "thanks to another": message("_thanks", by_name("waiter", "w2"), b), "the envelope of the request": b"\x82" + blob(b) + raw[-78:]}[how])], letters=False)
            if t.q("w1", "SELECT * FROM _calls") != before: t.bad.append("forged thanks dropped an answer")
            if [r for _, _, r in t.heard] != ["-not_allowed"]: t.bad.append("forged thanks were not refused")
        t.play(); return t.judge(["A10"]) + right(t, "orders")
    return [(h,) for h in REQUESTS + ["made by the format", "sealed with the next key", "sent to the ID", "thanks", "thanks without", "thanks to another", "the envelope of the request", "needed", "needed without", "needed by the format",
        "reply that is changed", "reply without a seal", "reply to an earlier attempt", "reply with another key", "visit", "visit without", "visit for another", "visit by another number", "visit with the seal of another message", "visit by the format", "a saved request with another number", "honest thanks for a row with another kind of seal"]], play, []


def m_secret():
    words = [SECRETS["RIVET_TOKEN"], "engine.example"] + [k[:20] for k in KEY.split(",")]; words = [w.encode() for w in words] + [bytes.fromhex(w) for w in words[2:]]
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
        t.first("a1", [wish("n-a", "buy", "a", "w1")]); t.run("a1", t.asks["a1"]); child, _, _, _ = t.letters[0]; more = {}
        if how == "answer": t.answers[child] = (b"\xa2" + cbor("frozen_call") + cbor("answered") + cbor("value") + cbor(dict(text="x" * 66000, asked=1))).hex(); want = ["a: wall.too_large"]
        if how == "error": t.answers[child] = (b"\xa4" + b"".join(cbor(k) + cbor(v) for k, v in dict(frozen_call="failed", group="user", code="no", message="x" * 70000).items())).hex(); want = ["a: wall.too_large"]
        if how == "refused": t.answers[child] = (b"\xa4" + b"".join(cbor(k) + cbor(v) for k, v in dict(frozen_call="too_large", group="call", code="too_large", message="no").items())).hex(); want = ["a: call.too_large"]
        if how.startswith("limit"):  # FROZEN_SAVE_BYTES: the answer would make the saved asker too large; and one that was larger before goes on
            text = 30000 if how == "limit" else 1000
            t.answers[child] = (b"\xa2" + cbor("frozen_call") + cbor("answered") + cbor("value") + cbor(dict(text="x" * text, asked=1))).hex(); want = ["a: wall.save_too_large"]
            size = max(n for n, in t.q("a1", "SELECT length(place) FROM _calls")); more = dict(FROZEN_SAVE_BYTES=size + 20000 if how == "limit" else size - 1)
            if how != "limit": want = ["a: " + "x" * text]
        t.run("a1", SETTLE=1, **more); got = t.data()["a1"].get("finished"); got = [g[:len(want[0])] for g in got] if how == "limit before" else got
        return t.bad + ([] if got == want else [f"the asker does not hear it: {str(got)[:200]}"])
    def asks(t, how):  # the write before the request fits, and the request does not: nobody is asked, and that is the end of the call
        t.first("a1", [wish("n-a", "buy", "a", "w1")]); low, high = 1000, 1 << 18; seen = set(); t.s["a1"].loose = {"n-a"}
        while high - low > 1:
            half_ = (low + high) // 2; x = Town(tempfile.mkdtemp(dir=t.f), KINDS); x.first("a1", t.asks["a1"]); x.run("a1", x.asks["a1"], FROZEN_SAVE_BYTES=half_); row = x.q("a1", "SELECT state, fault_code FROM _calls"); asked = len([l for l in x.letters if l[1] == "w1"])
            seen.add((asked, *row)); low, high = (low, half_) if asked else (half_, high)
        want = {(0, (2, "save_too_large")), (1, (0, None))}; return [] if seen == want else [f"what came of it: {seen}"]
    return [(h,) for h in ("answer", "error", "refused", "limit", "limit before", "asks")], lambda t, how: asks(t, how) if how == "asks" else play(t, how), []


MODES = dict(stops=m_stops, odd=m_odd, late=m_late, released=m_released, deadline=m_deadline, thanks=m_thanks, forged=m_forged, secret=m_secret, off=m_off, large=m_large, deploys=m_deploys, alone=m_alone, recreated=m_recreated, cancel=m_cancel, frames=m_frames)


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
