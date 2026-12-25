#!/usr/bin/env python3
"""The document names what the code has, and the pipe changes nothing: the reference, asked over it, gives the same history as when it is called directly.

  sim/test_remote.py [SEEDS] [COMMAND]     compares any other program with the reference, story by story"""
import os
import re
import sys
import types

import remote
import run


def documented():
    """Every event and action of decisions.py has its row in INTERFACE.md, and no other has one."""
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "INTERFACE.md")) as f:
        text = f.read()
    with open(os.path.join(here, "decisions.py")) as f:
        code = f.read()
    part = lambda a, b: set(re.findall(r"^\| `(\w+)` \|", text[text.index(a):text.index(b)], re.M))
    events, actions = set(re.findall(r"def on_(\w+)", code)), set(re.findall(r'self\.(?:out\.append|tell)\((?:call, )?\("(\w+)"', code))
    actions |= set(re.findall(r'\("(kill|commit)",\)', code)) 
    actions |= {name for args in re.findall(r"self\.leave\((.+)\)", code) for name in re.findall(r'"(\w+)"', args)}
    wrong = sorted(events ^ part("## Events", "## Actions")) + sorted(actions ^ part("## Actions", "## The transaction"))
    print("the document and the code differ: " + ", ".join(wrong) if wrong else "%d events and %d actions, all documented" % (len(events), len(actions)))
    return not wrong


def stands_still():
    """A call that asks another actor sends nothing while its image is missing, and its request once when the image comes, or a takeover."""
    row = {"step": 3, "state": "asking", "input": "i", "parent": None, "of": ("n", "a"), "runnable": False, "due": 50, "child": {"call": "c.3", "to": "b", "input": "x"},
           "reply": None, "sends": None, "value": None, "fault": None, "payload": "p"}
    good = True
    for way in ("image_back", "converted"):
        a, sent = run.decisions.Actor(1, ("n", "a"), {"c": dict(row)}), []
        sent.append(a.on("opened"))
        if way == "image_back":
            sent.append(a.on("image_back", call="c") + a.on("image_back", call="c"))
        else:
            ticket = a.on("converted", call="c", step=3, payload="q")[0][1]
            sent.append(a.on("image_back", call="c") + a.on("committed", ticket=ticket))
        good &= [sum(x[0] == "request" for x in out) for out in sent] == [0, 1] and any(x[0] == "wake_at" for x in sent[1])
    print("a call without its image %s" % ("asks nobody, and asks once when it can go on" if good else "ASKS AT THE WRONG TIME"))
    return good


def main(seeds=2, command=None, without=()):
    reference = run.decisions if not command else types.SimpleNamespace(Actor=run.decisions.Actor)  # another program may not know how to sleep
    sleeps = not command
    command = command or "%s %s" % (sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "remote.py"))
    bad = 0
    scenarios = sorted(set(run.SCENARIOS) - set(without))
    for scenario in scenarios:
        for seed in range(1, seeds + 1):
            far = remote.Remote(command, sleeps, sleeps, sleeps)
            a, b = run.SCENARIOS[scenario](seed, reference), run.SCENARIOS[scenario](seed, far)
            far.close()
            if a != b:
                bad += 1
                at = next((i for i, (x, y) in enumerate(zip(a[1], b[1])) if x != y), "the end")
                print("%s, seed %d: the histories differ from line %s" % (scenario, seed, at))
    print("%d stories, called directly and over a pipe: %s" % (seeds * len(scenarios), "%d differ" % bad if bad else "all the same"))
    return 1 if not all([not bad, stands_still(), documented()]) else 0


if __name__ == "__main__":
    sys.exit(main(*([int(sys.argv[1])] if len(sys.argv) > 1 else []), *sys.argv[2:3], sys.argv[3:]))  # seeds, the command ("" for the reference), scenarios to leave out
