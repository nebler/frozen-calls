#!/usr/bin/env python3
"""What callers with a number hear over Rivet's real HTTP route, through calls/client.mjs: every outcome is told as what it is, and
none is taken for "ask again".

usage: outcomes.py [-e ENGINE_PORT] [-p PORT]      waits for two machines (agent.py) that run a server without the journal
(SERVER=build/bin/server) and the program of tests/calls (IMAGE=build/images/calls.elf)

Three calls of the actor `careless` wait 3 s and then succeed, fail with an error of the author, or crash. Meanwhile their server
is killed (kill -9), so all three go on on the other one, where the callers get their outcome. Then the same numbers are used
again, and each word of the table that can be had here is asked for. `gone` needs seven days and `refused` a copied actor:
tests/calls has those, against the stand-in. The control is a client that takes an error for an outcome (CLIENT=file)."""
import argparse, asyncio, sys, time
sys.dont_write_bytecode = True
import pool


async def main(a):
    t = pool.Test(a.e, "", 7, True); t.stamp = t.first; server = await asyncio.start_server(t.machine, "127.0.0.1", a.p, limit=1 << 20)
    x, y = await t.two(); r = pool.Run(t, "outcomes", x, y); first = await r.start(x); bad = 0

    async def ask(number, how="ok", text=None, action="work", way="call", seconds=60):
        """(what the caller was told, how many requests that took, how many of them ended without an outcome)"""
        lost = 0
        async for m in t.caller.ask(r.url("c", "careless"), action, dict(text=text or number, wait_ms=3000, after=1, how=how), number, way, seconds):
            lost += "lost" in m
        return (("answer", m["value"]) if "value" in m else (m["error"], m["group"], m["code"], m["message"])), m["done"], lost

    def check(what, got, want, once=True, open_=""):
        nonlocal bad
        told, requests, lost = got; ok = told[:len(want)] == want and (not once or (requests, lost) == (1, 0)); bad += not ok and not open_
        print(f"{'ok ' if ok else 'OPEN: ' + open_ + chr(10) + '   ' if open_ else 'BAD'} {what:58}{' '.join(map(str, told))[:110]}  ({requests} requests, {lost} without an outcome)", flush=True)

    good, no_money, crash = ("answer", {"text": "n-ok", "total": 6}), ("CallFailed", "user", "no_money", "the account is empty"), ("CallFailed", "user", "actor_crashed")
    numbers = [("n-ok", "ok", good), ("n-refuse", "refuse", no_money), ("n-bug", "bug", crash)]
    jobs = [asyncio.create_task(ask(n, h)) for n, h, _ in numbers]
    await asyncio.sleep(1.5); second = await r.start(y); r.do("stop", first)  # while all three wait
    for (n, h, want), j in zip(numbers, jobs):
        got = await j; check(f"{n}: its server is killed while it waits", got, want, once=False)
        if not got[2]: bad += 1; print("BAD the caller lost no answer: this proves nothing")
    for n, h, want in numbers:
        check(f"{n}: the same number once more", await ask(n, h), want)
        check(f"{n}: its outcome is fetched", await ask(n, h, way="answer"), want)
    check("another input under a used number", await ask("n-ok", text="other"), ("CallRefused", "call", "conflict"))
    check("fetching a number nobody has sent", await ask("n-never", way="answer"), ("CallRefused", "call", "not_found"))
    check("a number of 201 characters", await ask("n" * 201), ("CallRefused", "call", "bad_number"))
    check("an input that is too large", await ask("n-large", text="x" * 65472, seconds=5), ("CallRefused", "call", "too_large"),
          open_="Rivet's library refuses it before the table sees it, so the client asks again until its time is up; nothing runs")
    r.do("stop", second); t.caller.p.stdin.close()
    for m in t.machines.values(): m.tell(bye="the test is over")
    await asyncio.sleep(0.5); server.close(); print("OUTCOMES", "FAILED" if bad else "passed"); return bad


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-e", type=int, default=7640); p.add_argument("-p", type=int, default=7610); a = p.parse_args(); sys.exit(1 if asyncio.run(main(a)) else 0)
