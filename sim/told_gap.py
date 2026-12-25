#!/usr/bin/env python3
"""A server was killed and the engine was told. How often does an actor still wait for the engine's threshold, and how long?

Taken as given (read in the engine's source, version 3.1.4, not run by us): when a lost actor's alarm comes due, or a request for it
arrives, the engine looks at its server. If the notice is there, the actor moves. If not, it looks again only after the threshold and
5 s. The notice itself starts no look. Beats are taken as equally likely at every moment. All times in ms after the death.

usage: told_gap.py          the tables, and what the runs on the engine say about it
       told_gap.py --test   the same rule by hand and with planted mistakes
"""
import sys

MARGIN = 5000  # the engine adds this to its threshold


def moved(beat, told, requests=(), threshold=40000, notice_looks=False):
    """When the engine gives the actor away. `beat`: the first alarm after the death, None if none. `told`: when the notice is there."""
    looks = sorted([t for t in (beat, *requests) if t is not None] + ([told] if notice_looks else []))
    if not looks: return None  # nobody looks, and the engine never starts it by itself
    good = [t for t in looks if t >= told]
    return min(good + [looks[0] + threshold + MARGIN])


def every(period, told, step=1, **more):
    """`moved` for a beat at every moment of one period."""
    return [moved(b, told, **more) for b in range(0, period, step)]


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
    print("Nobody asks for the actor; it beats every 5 s.\n")
    print("| told after | wait for the threshold | one of 100 such actors does | the others move after, mean and most | these, threshold 7 s | threshold 40 s |\n|---|---|---|---|---|---|")
    for told in (66, 100, 170, 321, 429, 1170):
        x = every(5000, told); rest = [t for t in x if t < 40000]; gap = [t for t in x if t >= 40000]; low = [t for t in every(5000, told, threshold=7000) if t >= 7000]
        print(f"| {told} ms | {100 * len(gap) / len(x):.1f}% | {100 * at_least(1, [len(gap) / len(x)] * 100):.0f}% | {s(sum(rest) / len(rest))}, {s(max(rest))} | {s(min(low))} to {s(max(low))} | {s(min(gap))} to {s(max(gap))} |")
    print("\nTo each time comes the start of the actor and its first saved step.\n\nTold after 170 ms, threshold 40 s:\n")
    print("| who asks | wait for the threshold | latest move |\n|---|---|---|")
    ways = [("nobody", ()), ("one request, 100 ms after the death: before the notice", (100,)), ("one request, 30 ms after the notice", (200,)), ("a caller, every second from 500 ms on", range(500, 60000, 1000))]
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
    print("- What is left for start and first step in the two long pauses (threshold 7 s): " + "; ".join(f"{p / 1000} s - 12 s - 0 to {hi / 1000} s = {(p - 12000 - hi) / 1000:.1f} to {(p - 12000) / 1000:.1f} s" for p, hi in ((14800, 429), (15500, 100))))


def test(rule):
    """By hand: (beat, told, requests, threshold) and when it moves."""
    for (b, t, r, th), want in {(50, 100, (), 7000): 12050, (100, 100, (), 7000): 100, (4999, 100, (), 7000): 4999, (50, 100, (60,), 40000): 45050, (50, 100, (60, 130), 40000): 130,
                                (4000, 100, (60,), 40000): 4000, (None, 100, (), 40000): None, (None, 100, (200,), 40000): 200, (50, 60000, (), 40000): 45050}.items():
        if rule(b, t, r, th) != want: return f"beat {b}, told {t}, asked {r}: {rule(b, t, r, th)} and not {want}"


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        planted = {"the notice makes the engine look": lambda b, t, r, th: moved(b, t, r, th, notice_looks=True),
                   "a request before the notice is enough": lambda b, t, r, th: min(r) if r else moved(b, t, r, th),
                   "the margin is forgotten": lambda b, t, r, th: moved(b, t, r, th - MARGIN),
                   "the engine looks again at the next beat": lambda b, t, r, th: moved(b, t, r + (() if b is None else (b + 5000,)), th)}
        wrong = test(moved) or next((f"not found: {n}" for n, f in planted.items() if not test(f)), None)
        if abs(share(5000, 1170) / share(5000, 170) - 1170 / 170) > .01: wrong = wrong or "waiting 1 s more does not show"
        print(wrong or f"9 kills as by hand, {len(planted)} planted mistakes, all found"); sys.exit(bool(wrong))
    if sys.argv[1:]: sys.exit(__doc__)
    tables()
