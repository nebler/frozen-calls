#!/usr/bin/env python3
"""calls/watch.c in the simulator: the watcher and the watched actor's side of it, in place of those in sim/watcher.py and sim/wake.py.

usage: watch.py [SEEDS [PROGRAM]]
  dance    events in any order, to the program and to the reference at once: the same actions, one by one
  stories  sim/wake.py with a watcher, while servers die at the worst moment: no accepted call is stranded; and the same with the
           rules of the reference gives the same story. As a control, today's way without a watcher must strand some
  away     the watcher's server dies: every new call is still saved in the end
ONLY=dance leaves the stories out. JOBS=n stories at once (2)"""
import json, os, random, sys, multiprocessing
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path[:0] = [ROOT + "/sim", ROOT + "/history"]
import cluster, remote, rivet, wake, watcher
from cluster import S
seeds = int(sys.argv[1]) if sys.argv[1:] else 10; PROGRAM = sys.argv[2] if sys.argv[2:] else ROOT + "/build/bin/decide"
far = None; count = 1 << 19


def call(message):
    global far
    far = far or remote.Remote(PROGRAM, True); return far.call(message)


def fresh():
    global count
    count += 1; return count


class Reference(watcher.Watcher):
    """sim/watcher.py breaks off when the removal of one row waits twice for the same commit. The second one says nothing new."""
    def on_remove(self, whom, nr):
        if (None, whom, nr) not in self.waiting: super().on_remove(whom, nr)


class Watcher:
    """Looks like watcher.Watcher."""
    def __init__(self, life, rows, last, ready):
        self.id = fresh(); self.flight = None
        call({"actor": self.id, "watcher": {"last": last, "ready": ready, "rows": [{"whom": a, "nr": n, "due": d} for a, (n, d) in rows.items()]}})

    def on(self, event, **f):
        if event == "remove": f = dict(whom=f["whom"], nr=f["nr"])
        if event in ("committed", "unknown", "fenced"): self.flight = None
        out = [tuple(a) for a in call(dict(f, actor=self.id, event=event))]
        for i, a in enumerate(out):
            if a[0] == "keep": out[i] = ("keep", a[1], {w: tuple(r) if r else None for w, r in a[2]}, a[3]); self.flight = (a[1],)
            if a[0] == "stored": out[i] = ("stored", tuple(a[1]), a[2], a[3])
        return out


class Watched:
    """The rules of wake.Server for one life of a watched actor, as the reference to compare with."""
    def __init__(self): self.nr = self.gone = 0; self.job = self.stored = False; self.ok = True
    def on(self, event, nr=0, idle=False):
        out = []
        if event == "alarm": self.nr, self.job, self.stored, self.ok = 0, False, False, False; out.append(["store"])
        elif event == "again" and not self.stored and not self.ok: out.append(["store"])
        elif event == "job": self.job = True
        elif event == "stored" and nr > max(self.gone, self.nr):
            self.nr = nr
            if self.ok: self.leave(idle, out)
            else: self.stored = True
        elif event == "visit":
            if nr == self.gone: self.gone = 0
            self.nr = max(nr, self.nr); self.leave(idle, out)
        elif event == "idle": self.leave(True, out)
        if self.job and self.stored and not self.ok: self.ok = True; out.append(["alarm_set"])
        return out
    def leave(self, idle, out):
        if self.nr and idle: out.append(["remove", self.nr]); self.gone, self.nr = self.nr, 0


class FarWatched:
    def __init__(self): self.id = fresh(); call({"actor": self.id, "watched": {}})
    def on(self, event, **f): return call(dict(f, actor=self.id, event=event))


class Server(wake.Server):
    """wake.Server, whose watched side is decided by the program."""
    def open(self, actor, gen, only_if):
        super().open(actor, gen, only_if); self.actors[actor]["far"] = FarWatched()

    def do(self, actor, slot, event, **f):
        for a in slot["far"].on(event, idle=self.idle(slot), **f):
            if a[0] == "store": self.w.send(self.name, "placement", "store", (self.name, slot["id"]), actor, self.w.now + (wake.VISIT if slot["until"] is None else max(0, slot["until"] - self.wall()) + wake.VISIT))
            if a[0] == "remove": self.w.send(self.name, "placement", "remove", actor, a[1])
            if a[0] == "alarm_set": slot.update(ok=True, watched=True); self.tell(actor, slot["id"], "alarm_set")

    def register(self, actor, slot, token, due):
        if self.actors.get(actor) is slot and slot["token"] == token and not slot["ok"] and not slot["watched"]:
            first = slot.get("asked") != token; slot["asked"] = token
            self.do(actor, slot, "alarm" if first else "again"); self.after(2 * S, self.register, actor, slot, token, due)

    def maybe_set(self, actor, slot):
        if actor == wake.WATCH: super().maybe_set(actor, slot)
        elif slot["job"]: self.do(actor, slot, "job")

    def on_stored(self, conn, actor, nr):
        slot = self.slot(actor, conn[1])
        if slot: self.do(actor, slot, "stored", nr=nr)

    def leave_watcher(self, actor, slot, idle): self.do(actor, slot, "idle")

    def on_visit(self, actor, nr):
        slot = self.actors.get(actor)
        if slot and slot["mind"]: self.do(actor, slot, "visit", nr=nr)


def dance(seed):
    r = random.Random(seed); names = [f"a{i}" for i in range(5)]; ready = r.random() < .7; last = r.randrange(9); now = 100
    rows = {n: (r.randrange(1, last + 1), now + r.randrange(-50, 50)) for n in names if last and r.random() < .4}
    a, b, told = Reference(1, dict(rows), last, ready), Watcher(1, dict(rows), last, ready), []; ticket = 0; todo = ("opened", {})
    for i in range(80):
        event, f = todo; told.append(todo); x, y = a.on(event, **dict(f)), b.on(event, **dict(f))
        x = [("keep", q[1], dict(q[2]), q[3]) if q[0] == "keep" else q for q in x]
        if x != y or [list(q[2]) for q in x if q[0] == "keep"] != [list(q[2]) for q in y if q[0] == "keep"]: return f"watcher, after {told[-3:]}: {x} against {y}"
        for q in x: ticket = q[1] if q[0] == "keep" else ticket
        if x and x[-1][0] in ("reopen", "gone", "empty", "asleep"): break
        now += r.randrange(20); known = [q[0] for q in a.rows.values()] or [1]
        can = [("store", dict(conn=("s", i), whom=r.choice(names), due=now + r.randrange(60)))] * 3 + [("remove", dict(whom=r.choice(names), nr=r.choice(known + [r.randrange(20)])))] * 3 + [("tick", dict(now=now, again=r.randrange(1, 40)))] * 2
        if a.flight: can += [("committed", dict(ticket=ticket))] * 4 + ([("unknown", dict(ticket=ticket)), ("fenced", dict(ticket=ticket))] if r.random() < .05 else [])
        todo = r.choice(can) if i != 78 else ("drain", dict(limit=5))
    a, b, told = Watched(), FarWatched(), []
    for i in range(60):
        event = r.choice(["alarm", "again", "job", "stored", "stored", "visit", "idle"]); f = dict(idle=r.random() < .5, nr=r.randrange(1, 4 + i // 4)); told.append((event, f)); x, y = a.on(event, **f), b.on(event, **f)
        if x != y: return f"watched, after {told[-3:]}: {x} against {y}"
    return ""


def story(job):
    seed, kind = job; keep = wake.Watcher, wake.Server; way = dict(wake.WAYS["c: a watcher"])
    try:
        if kind == "today": return kind, seed, wake.story(seed, wake.WAYS["today: the job is confirmed"], 6)
        if kind != "reference": wake.Watcher, wake.Server = Watcher, Server
        if kind == "away": return kind, seed, len(wake.watcher_away(seed))
        return kind, seed, wake.story(seed, way, 6)
    finally: wake.Watcher, wake.Server = keep


if __name__ == "__main__":
    n = 300 * seeds; bad = [(s, w) for s in range(n) for w in [dance(s)] if w]; far and far.close(); far = None
    print(f"dance: {n} orders, {len(bad)} differ" + (f". Seed {bad[0][0]} {bad[0][1][:600]}" if bad else ""), flush=True)
    if os.environ.get("ONLY") == "dance": print("RED" if bad else "green"); sys.exit(bool(bad))
    with multiprocessing.Pool(int(os.environ.get("JOBS", 2))) as pool: got = pool.map(story, [(s, k) for s in range(1, seeds + 1) for k in ("program", "reference", "today", "away")], chunksize=4)
    of = lambda kind: [g for k, _, g in sorted(got, key=lambda g: g[1]) if k == kind]; mine = of("program")
    lost, control = sum(g["stranded"] for g in mine), sum(g["stranded"] for g in of("today")); differ = sum(a != b for a, b in zip(mine, of("reference"))); away = sum(of("away"))
    print(f"stories: {sum(g['accepted'] for g in mine)} calls, {lost} stranded; {differ} of {seeds} differ from the reference; without a watcher {control} stranded\naway: {away} of {20 * seeds} new calls were saved")
    red = bool(bad or lost or differ or not control or away != 20 * seeds); print("RED" if red else "green"); sys.exit(red)
