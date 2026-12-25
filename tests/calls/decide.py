#!/usr/bin/env python3
"""calls/decide.c against the reference sim/decisions.py, with sleeping actors and with a low limit of open calls: both give the
same history, line by line. Only the order of "unknown" replies that are given at once is free (sim/INTERFACE.md).
sim/test_remote.py does the same for programs that cannot sleep.   usage: decide.py [SEEDS [PROGRAM]]   (0: only events in any order)"""
import copy, itertools, json, os, random, sys, types
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, ROOT + "/sim")
import remote, run
seeds = int(sys.argv[1]) if sys.argv[1:] else 2; program = sys.argv[2] if sys.argv[2:] else ROOT + "/build/bin/decide"
os.environ["LIKE_THE_REFERENCE"] = "1"; bad = n = 0; seen = set()



class Reference(run.decisions.Actor):
    """sim/decisions.py and one rule that it does not have yet: a call that asks while its program's image is missing stands still like any
    other. Without the program its answer cannot be saved, so it neither asks nor counts the time (between.py deploys)."""
    def take_up(self, call, row):
        if row["state"] != "asking" or row["runnable"]: super().take_up(call, row)
    def on_image_back(self, call):
        row = self.rows.get(call); asks = row and row["state"] == "asking" and not row["runnable"]; super().on_image_back(call)
        if asks and self.mine(row) and not self.draining: self.take_up(call, row); self.go_on()


class Sorted:
    """An actor of either side, whose "unknown" replies that follow each other come in the order of their callers."""
    def __init__(self, actor): self.actor = actor
    def __getattr__(self, name): return getattr(self.actor, name)
    def on(self, event, **f):
        out = []
        for unknown, some in itertools.groupby(self.actor.on(event, **f) or [], lambda a: a[0] == "unknown"): out += sorted(some, key=json.dumps) if unknown else some
        seen.update([event] + [a[0] for a in out] + [a[4] for a in out if a[0] == "reply" and a[4] == "busy"] + ["deadline" for a in out if a[0] == "commit" and a[2].get("fault") == "deadline"])
        return out


def dance(seed, far, most):
    """Events in any order that a server could send, to both sides at once: also those that no scenario reaches, such as a due time during a cancel."""
    r = random.Random(seed); me = ("n", "a"); now = 1000; plain = lambda x: json.loads(json.dumps(x))
    row = lambda i, state: dict(step=r.randrange(1, 5), state=state, input=f"i{i}", parent=r.choice([None, None, "p"]), of=me if r.random() < .9 else ("n", "b"), runnable=r.random() < .9,
        due=now + r.randrange(1, 90) if state == "waiting" or state == "asking" and r.random() < .5 else None, child=dict(call=f"c{i}.1", to="b", input="x") if state == "asking" else None,
        reply=None, value="v" if state == "ended" else None, fault=None, payload="p" if state in ("open", "waiting", "asking") else None)
    rows = {f"c{i}": row(i, r.choice(["open", "waiting", "waiting", "asking", "ended", "forgotten", "damaged"])) for i in range(r.randrange(4))}
    a = type("Actor", (Reference,), {"most": most})(1, me, copy.deepcopy(rows)); b = far.Actor(1, me, copy.deepcopy(rows)); told = []; wakes = set(); flight = running = None; conn = 0; alarm = False
    todo = ("opened", {})
    for _ in range(60):
        event, f = todo; told.append((event, f)); x, y = (Sorted(z).on(event, **copy.deepcopy(f)) for z in (a, b))
        x = plain(x); [q[3].pop("of", None) for q in x if q[0] == "run"]; y = plain(y); [q[3].pop("of", None) for q in y if q[0] == "run"]
        for q in x + y:
            if q[0] == "commit": q[2] = {k: v for k, v in q[2].items() if v is not None}
        if x != y: return f"after {told[-3:]}: {x} against {y}"
        for q in x:
            if q[0] == "commit": flight = q[1:]
            if q[0] == "run": running = q[1:3]
            if q[0] == "kill": running = None
            if q[0] == "wake_at": wakes.add((q[1], q[3]))
            if q[0] in ("set_alarm", "alarm_at"): alarm = True
            if q[0] in ("reopen", "gone", "empty", "asleep"): return ""
        can = [("ask", dict(conn=["k", conn], call=f"c{r.randrange(5)}", input=f"i{r.randrange(5)}", parent=r.choice([None, None, "p"]))), ("cancel", dict(conn=["k", conn], call=f"c{r.randrange(5)}"))] * 2 + [("again", dict(conn=["k", conn], call=f"c{r.randrange(5)}", successor=f"c{r.randrange(5, 9)}"))]
        can += [("due", dict(call=c, step=s)) for c, s in sorted(wakes)] * 2 + [("rest", dict(now=now)), ("thanks", dict(call=f"c{r.randrange(5)}")), ("forget", dict(call=f"c{r.randrange(5)}")), ("needed", dict(call=f"c{r.randrange(5)}", child="p.1", to="b")), ("image_back", dict(call=f"c{r.randrange(5)}")), ("left", dict(conn=["k", r.randrange(conn + 1)], call=f"c{r.randrange(5)}"))]
        i = r.randrange(5); can.append(("answer", dict(call=f"c{i}", child=f"c{i}.1", value="w", fault=None)))
        if r.random() < .03: can = [("drain", dict(limit=5))]
        if told[-1][0] == "drain" or a.draining: can.append(("cut", {}))
        if alarm: can += [("alarm_set", {})] * 4
        if flight: can += [("committed", dict(ticket=flight[0], due=now + 50 if flight[1]["kind"] == "waiting" or flight[1].get("wait") else None))] * 4 + ([("unknown", dict(ticket=flight[0])), ("fenced", dict(ticket=flight[0]))] if r.random() < .1 else [])
        if running: can += [("effect", dict(call=running[0], run=running[1], op=op)) for op in (dict(kind="saved", value="s", payload="p"), dict(kind="waiting", wait=50, payload="p"), dict(kind="ended", value="e", fault=None), dict(kind="outgoing", child=running[0] + ".1", to="b", input="x", wait=r.choice([None, 50]), payload="p"))]
        todo = r.choice(can)
        if todo[0] == "ask" and rows.get(todo[1]["call"], {}).get("state") == "damaged": todo[1]["input"] = rows[todo[1]["call"]]["input"]  # with another input both `conflict` and `damaged` are right
        conn += 1; now += 1
        if todo[0] == "alarm_set": alarm = False
        if todo[0] == "committed": flight = None
        if todo[0] == "effect": running = None  # at most once for each run
    return ""


for most in (1000, 3):
    os.environ["MOST"] = str(most); far = remote.Remote(program, True, True); found = [(s, w) for s in range(400 * seeds or 400) for w in [dance(s, far, most)] if w]; far.close(); n += 400 * seeds or 400; bad += len(found)
    if found: print(f"events in any order, at most {most} calls: {len(found)} of {400 * seeds or 400} differ. Seed {found[0][0]} {found[0][1][:700]}")
for most in (1000, 3) if seeds else ():
    os.environ["MOST"] = str(most); reference = type("Actor", (Reference,), {"most": most})
    for scenario in sorted(run.SCENARIOS):
        for seed in range(1, seeds + 1):
            far = remote.Remote(program, True, True); n += 1
            a, b = (run.SCENARIOS[scenario](seed, types.SimpleNamespace(Actor=lambda *x, new=new: Sorted(new(*x)), SLEEPS=True, AGAIN=True, CLEANS=True)) for new in (reference, far.Actor)); far.close()
            if a != b: bad += 1; print(f"{scenario} seed {seed}, at most {most} calls: differs")
missing = {"rest", "left", "alarm_at", "asleep", "again", "busy", "deadline", "needed", "ask_needed"} - seen if seeds else set()
print(f"{n} stories, {bad} differ" + (f"; never reached: {', '.join(sorted(missing))}" if missing else "")); sys.exit(bool(bad or missing))
