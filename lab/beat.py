#!/usr/bin/env python3
"""What it costs when an actor's own beat falls between its server's death and the notice of the keeper, on Rivet's engine. Both servers here.

usage: beat.py [NAME...]    names as `lost-1500-0` or `plain-*`; without one: all, five at a time, about eight minutes
The engine waits 7 s for a lost server. A saved call waits 40 s, so nothing but the beat (FROZEN_WAKE_MS=5000) and the requests named here
reaches the actor. Server A is killed so that its next beat is due DUE ms after its death; server B is there all the time.
  lost-DUE-i    the notice comes about half a second after the beat, nobody asks         the actor must be back late
  none-DUE-i    nobody tells and nobody asks                                             late
  once-DUE-i    as lost; the caller hears its error, sends its call again and gives up after 0.5 s, before the notice    late
  after-DUE-i   the notice comes before the beat, nobody asks                            soon
  ask-DUE-i     as lost, and one request (this program, over HTTP) right after the notice     soon
  retry-DUE-i   as lost; the caller sends its numbered call again as soon as it hears its error, and waits     soon
  short-DUE-i   as retry, but it gives up each request after 2 s and sends the next      soon
  plain-...     the same without the quick settings (resend and start polls), so with the engine's own
Late: more than 10 s after the beat. Soon: less than 5 s after the beat and the notice. Every call must end once, at B, and every kill is told once.
BEAT_MISTAKE=early gives the notice before the beat in all of them, BEAT_MISTAKE=deaf leaves the caller's repeats out: both must turn red."""
import asyncio, fnmatch, os, sys, time, urllib.parse
sys.dont_write_bytecode = True; ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT + "/tests/real", ROOT + "/tools/keeper", ROOT + "/lab", ROOT + "/tools"]
import atmost, run, told, lab
PLAIN = run.FAST; FAST = dict(run.FAST, **run.QUICK); run.FAST = None    # one engine at a time, always at the ports of run.QUICK
MISTAKE, AT_ONCE, MOST, S, now = os.environ.get("BEAT_MISTAKE"), 5, 60, 1e9, time.time_ns
LATE, REPEATS = ("lost", "none", "once"), () if MISTAKE == "deaf" else ("once", "retry", "short")


def stop(kind, due):
    async def go(l):
        l.plan(end_s=0, expect=[], guard_gone=False); more = dict(FROZEN_WAKE_MS="5000")
        t = await asyncio.to_thread(told.Told, lab.settings(l, "A", "", **more)); a = await lab.Server(l, "A", **more).ready()
        async def tell(beat):
            t.look.cancel()    # as the keeper does at the death; a look during the delay below would forget the dead server's name
            if kind != "after" and MISTAKE != "early": await asyncio.sleep(max(0, (beat - now()) / S + 0.4))    # the keeper itself needs 0.1 to 1 s
            said = await asyncio.to_thread(t.ended, a.p.returncode); return l.h.write("keeper", server="A", said=said)["wall_ns"]
        async def caller():
            q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{l.name}-k", "rvt-pool": l.name})
            args = [{"text": "#o-1#", "wait_ms": 40000}, {"frozen_call": "o-1", "frozen_reply": "value"}]; l.h.write("sent", key="k", call="o-1", action="order", input=args)
            for tries in range(400):
                try:
                    code, b = await lab.http(l.engine.port, "POST", f"/gateway/waiter/action/order?{q}", {"args": args}, {"short": 2, "once": 0.5}.get(kind, 90) if tries else 90)
                    l.h.write("heard", key="k", call="o-1", ok=code == 200, http=code, value=b)
                    if code == 200 and b["output"].get("frozen_call") == "answered": return True
                except (asyncio.TimeoutError, OSError) as e: l.h.write("gave_up", key="k", call="o-1", why=type(e).__name__)
                if kind not in REPEATS or kind == "once" and tries: return False
                await asyncio.sleep(0.02)
        job = asyncio.create_task(caller())
        if not await l.h.until("row", 20, call="o-1"): raise RuntimeError("the call was not accepted")
        await lab.Server(l, "B", **more).ready(); start = now(); ticks = []
        while len(ticks) < 2:
            await asyncio.sleep(0.02); ticks = [x["wall_ns"] for x in l.h.lines() if x["event"] == "tick" and x.get("own") and x["wall_ns"] > start]
            if now() - start > 20e9: raise RuntimeError("no beats")
        beat = 2 * ticks[1] - ticks[0]
        await asyncio.sleep((beat - now()) / S - due / 1000); at = now(); a.fault("stop")
        notice = None if kind == "none" else await tell(beat)
        if kind == "ask": await l.visit("k", each=60)
        while not (back := next((x["wall_ns"] for x in l.h.lines() if x["event"] == "starting" and x["server"] == "B" and x["wall_ns"] > at), None)):
            if now() - at > 60e9: raise RuntimeError("the actor did not come back in 60 s")
            await asyncio.sleep(0.05)
        r = lambda x: None if x is None else round((x - at) / S, 2)
        l.h.write("gap", kind=kind, beat_due=r(beat), told=r(notice), back=r(back)); heard = await job
        if not await l.h.until("row", 60, server="B", call="o-1", state=1): raise RuntimeError("the call did not end at B")
        await asyncio.sleep(1); l.h.write("watch_over", keys=["k"], visited=None); await l.judge_numbered(["k"], answered=kind in ("retry", "short"))
        said, lines = [x["said"] for x in l.h.lines() if x["event"] == "keeper"], l.h.lines()
        print(f"GAP {l.name:18} beat due {r(beat):5} told {r(notice)} back {r(back):6}, {(back - beat) / S:.2f} s after the beat" + (f", {(back - notice) / S:.2f} s after the notice" if notice else ""), flush=True)
        if [s.startswith("told the engine") for s in said] != ([] if kind == "none" else [True]): raise RuntimeError(f"said {said}")
        if [x["server"] for x in lines if x["event"] == "row" and x.get("state") == 1] != ["B"]: raise RuntimeError("the call did not end exactly once, at B")
        if notice and (notice < beat) != (kind == "after"): raise RuntimeError("the notice came on the wrong side of the beat")
        if kind in ("retry", "short") and not heard: raise RuntimeError("the caller never heard the outcome")
        if not (back - beat > 10e9 if kind in LATE else back - max(beat, notice) < 5e9): raise RuntimeError(f"back {(back - beat) / S:.1f} s after the beat")
    return go


kinds = dict(lost=(300, 300, 1500, 1500, 3000, 3000), none=(300, 3000), once=(300, 300, 1500, 3000, 3000), after=(3000,) * 3, **dict.fromkeys(("ask", "retry", "short"), (300, 300, 1500, 3000, 3000)))
plain = dict(lost=(1500,), after=(3000,), ask=(300, 1500, 3000), retry=(300, 1500, 1500, 3000, 3000))
MINE = {}
for word, set_, many in ("", FAST, kinds), ("plain-", PLAIN, plain):
    for kind, dues in many.items():
        for i, due in enumerate(dues): MINE[f"{word}{kind}-{due}-{dues[:i].count(due)}"] = (set_, stop(kind, due), "pass")
run.ALL.update(MINE)


def main():
    names = [n for a in sys.argv[1:] or ["*"] for n in fnmatch.filter(MINE, a)]
    if not names or len(names) > MOST: raise SystemExit(f"{len(names)} stops: at least one and at most {MOST}")
    rounds = [s[i:i + AT_ONCE] for s in ([n for n in names if MINE[n][0] is e] for e in (FAST, PLAIN)) for i in range(0, len(s), AT_ONCE)]
    # An engine for each round; for each stop two servers and four commands that ask for versions. Python reports the start of the engine and
    # of its version command twice (a full path, no folder), and both reports count.
    atmost.programs(2 * len(rounds) + 7 * len(names))
    bad = 0
    for r in rounds:
        run.QUICK, sys.argv[1:] = MINE[r[0]][0], r; time.sleep(1)    # the folder of a round has the second in its name
        try: asyncio.run(run.main())
        except SystemExit as e: bad |= e.code != 0
    print(f"{len(names)} stops, {atmost.count()} starts counted: " + ("something is wrong" if bad else "all as expected")); return int(bad)


if __name__ == "__main__": sys.exit(main())
