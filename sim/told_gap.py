#!/usr/bin/env python3
"""A server was killed and the engine was told. How often does an actor still wait for the engine's threshold, and how long?

Read in the engine's source, version 3.1.4, and as in 41 stops on the engine by the machines team: when a lost actor's alarm comes due, or a
request for it arrives, the engine looks at its server. If the notice is there, the actor moves. If not, it looks again only after the
threshold and 5 s. The notice itself starts no look, but a request that is still open when it comes is served. Then the engine needs a while
until the actor starts elsewhere: that is measured, not read, and not explained. Beats are taken as equally likely at every moment.
All times in ms after the death.

usage: told_gap.py          the tables, and what the runs on the engine say about it
       told_gap.py --test   the same rule by hand and with planted mistakes
"""
import sys

MARGIN = 5000  # the engine adds this to its threshold
# Measured when nobody waits for the actor, from the engine's decision to its start elsewhere: after the threshold, and at a beat after the notice.
RESTART, AT_BEAT = (1100, 2800), (1400, 2600)
# What the keeper adds if it saw other new servers: 3 times its last request to the engine, at least and at most this, in place of ALONE.
ALONE, AMONG = 30, (100, 1000)


def moved(beat, told, requests=(), threshold=40000, notice_looks=False):
    """When the engine gives the actor away. `beat`: the first alarm after the death, None if none. `told`: when the notice is there.
    A request is a moment, or (from, until) if it stays open."""
    waiting = any(type(r) is tuple and r[0] < told <= r[1] for r in requests)
    requests = [r[0] if type(r) is tuple else r for r in requests]
    looks = sorted([t for t in (beat, *requests) if t is not None] + ([told] if notice_looks else []))
    if not looks: return None  # nobody looks, and the engine never starts it by itself
    good = [t for t in looks if t >= told] + [told] * waiting
    return min(good + [looks[0] + threshold + MARGIN])


def back(*args, restart=RESTART, **more):
    """From when to when the actor can be back, after the death."""
    t = moved(*args, **more)
    return t and (t + restart[0], t + restart[1])


def every(period, told, step=1, **more):
    """`moved` for a beat at every moment of one period."""
    return [moved(b, told, **more) for b in range(0, period, step)]


def among(alone, asked):
    """When the notice is there if other new servers were seen. `alone`: when it would be there without them. `asked`: how long the keeper's request took."""
    return alone - ALONE + min(max(AMONG[0], 3 * asked), AMONG[1])


def share(period, told, threshold=40000, requests=()):
    """The part of the kills that wait for the threshold."""
    x = every(period, told, threshold=threshold, requests=requests)
    return sum(t >= threshold for t in x) / len(x)


def at_least(k, chances):
    """The chance of k or more, if each kill has its own chance."""
    p = [1.0]
    for c in chances: p = [(p[i] if i < len(p) else 0) * (1 - c) + (p[i - 1] * c if i else 0) for i in range(len(p) + 1)]
    return sum(p[k:])


def tables():
    s = lambda ms: f"{ms / 1000:.1f} s"
    span = lambda x, r=RESTART: f"{s(min(x) + r[0])} to {s(max(x) + r[1])}"
    print("Nobody asks for the actor; it beats every 5 s.\n")
    print("| told after | wait for the threshold | at least one of 100 such actors does | the others are back after | these, threshold 7 s | threshold 40 s |\n|---|---|---|---|---|---|")
    for told in (66, 100, 170, among(170, 10), among(170, 100), 321, 429, among(170, 1000)):
        x = every(5000, told); rest = [t for t in x if t < 40000]; gap = [t for t in x if t >= 40000]; low = [t for t in every(5000, told, threshold=7000) if t >= 7000]
        print(f"| {told} ms | {100 * len(gap) / len(x):.1f}% | {100 * at_least(1, [len(gap) / len(x)] * 100):.0f}% | {span(rest, AT_BEAT)} | {span(low)} | {span(gap)} |")
    print("\nThe keeper that tells after 170 ms if its server was the only new one, and has seen others: " + "; ".join(f"its request takes {a} ms: told after {among(170, a)} ms" for a in (10, 33, 100, 200, 334)) + ".")
    print(f"\nThe restart (measured, {s(RESTART[0])} to {s(RESTART[1])} after the threshold, {s(AT_BEAT[0])} to {s(AT_BEAT[1])} at a beat) is in these times, the first saved step is not. In the next table neither is.\n\nTold after 170 ms, threshold 40 s:\n")
    print("| who asks | wait for the threshold | latest move |\n|---|---|---|")
    ways = [("nobody", ()), ("one request from 100 ms after the death, given up before the notice", ((100, 160),)), ("the same, but it stays open", ((100, 60000),)), ("one request, 30 ms after the notice", (200,)), ("a caller, every second from 500 ms on", range(500, 60000, 1000))]
    for name, r in ways:
        x = every(5000, 170, requests=r); print(f"| {name} | {100 * share(5000, 170, requests=r):.1f}% | {s(max(x))} |")
    print(f"\nIf the notice made the engine look: latest move {s(max(every(5000, 170, notice_looks=True)))}.\n")
    far = [[lo / 5000] * 10 + [hi / 5000] * 10 for lo, hi in ((66, 321), (100, 429))]
    print("Runs on the engine in which nobody asked:")
    print(f"- One line, two machines: 2 of 20 waited; expected {sum(far[0]):.2f} to {sum(far[1]):.2f}; two or more in {100 * at_least(2, far[0]):.0f} to {100 * at_least(2, far[1]):.0f}% of such series.")
    print(f"  One of the ten told after 66 to 100 ms waited: one or more in {100 * at_least(1, [66 / 5000] * 10):.0f} to {100 * at_least(1, [.02] * 10):.0f}%.")
    dots = [170 / 5000] * 48
    print(f"- Still here, 48 actors in one kill, told after 160 to 180 ms: 0 of 48 waited; expected {sum(dots):.1f}; none in {100 * (1 - at_least(1, dots)):.0f}%, if their beats are independent.")
    most = far[1] + dots
    print(f"- Both: 2 of 68; expected {sum(far[0]) + sum(dots):.1f} to {sum(most):.1f}.")
    print("- What is left for restart and first step in the two long pauses, whose beats are known (threshold 7 s): " + "; ".join(f"{p / 1000} s - 12 s - {b / 1000} s = {(p - 12000 - b) / 1000:.1f} s" for p, b in ((14800, 100), (15500, 80))))


def test(rule):
    """By hand: (beat, told, requests, threshold) and when it moves."""
    for (b, t, r, th), want in {(50, 100, (), 7000): 12050, (100, 100, (), 7000): 100, (4999, 100, (), 7000): 4999, (50, 100, (60,), 40000): 45050, (50, 100, (60, 130), 40000): 130,
                                (4000, 100, (60,), 40000): 4000, (None, 100, (), 40000): None, (None, 100, (200,), 40000): 200, (50, 60000, (), 40000): 45050,
                                (50, 1000, ((100, 600),), 7000): 12050, (50, 1000, ((100, 9000),), 7000): 1000}.items():
        if rule(b, t, r, th) != want: return f"beat {b}, told {t}, asked {r}: {rule(b, t, r, th)} and not {want}"


def seen(when):
    """Stops on the engine with the beat 0.3 and 1.5 s after the death and the notice later (threshold 7 s): the actor was back after about so long."""
    for beat, was in ((300, 14500), (1500, 15800)):
        lo, hi = when(beat, 5000, threshold=7000)
        if not lo <= was <= hi: return f"beat {beat}: back after {was}, and not within {lo} to {hi}"


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        moments = lambda r: tuple(x[0] if type(x) is tuple else x for x in r)
        planted = {"the notice makes the engine look": lambda b, t, r, th: moved(b, t, r, th, notice_looks=True),
                   "a request before the notice is enough": lambda b, t, r, th: min(moments(r)) if r else moved(b, t, r, th),
                   "an open request does not help": lambda b, t, r, th: moved(b, t, moments(r), th),
                   "the margin is forgotten": lambda b, t, r, th: moved(b, t, r, th - MARGIN),
                   "the engine looks again at the next beat": lambda b, t, r, th: moved(b, t, r + (() if b is None else (b + 5000,)), th)}
        slow = {"the restart is forgotten": lambda b, t, **k: back(b, t, restart=(0, 0), **k),
                "the threshold counts from the death": lambda b, t, **k: back(0, t, **k)}
        wrong = test(moved) or seen(back) or next((f"not found: {n}" for n, f in slow.items() if not seen(f)), None) or next((f"not found: {n}" for n, f in planted.items() if not test(f)), None)
        if [among(170, a) for a in (1, 100, 1000)] != [240, 440, 1140] or not share(5000, 170) < share(5000, 240) < share(5000, 1140): wrong = wrong or "the keeper's longer wait does not show"
        print(wrong or f"11 kills as by hand, {len(planted) + len(slow)} planted mistakes, all found"); sys.exit(bool(wrong))
    if sys.argv[1:]: sys.exit(__doc__)
    tables()
