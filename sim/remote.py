#!/usr/bin/env python3
"""Decisions in another program, over a pipe, as INTERFACE.md describes. `Remote` is the simulator's side.

Started as a program, this file is the other side and answers with the reference in decisions.py."""
import json
import shlex
import subprocess
import sys

import decisions


class Remote:
    def __init__(self, command, sleeps=False, cleans=False, takes=False):
        self.SLEEPS = self.AGAIN = sleeps
        self.CLEANS, self.TAKES = cleans, takes
        self.process = subprocess.Popen(shlex.split(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.command, self.actors, self.payloads = command, 0, []

    def call(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise SystemExit("the decisions ended without an answer: %s\nafter %s" % (self.command, json.dumps(message)))
        return json.loads(line)

    def close(self):
        self.process.stdin.close()
        self.process.stdout.close()
        self.process.wait(10)

    # The decisions get a handle in place of a payload, so they cannot depend on what is in it.
    def hide(self, x):
        if x.get("payload") is None:
            return x
        self.payloads.append(x["payload"])
        return dict(x, payload="p%d" % (len(self.payloads) - 1))

    def show(self, x):
        return dict(x, payload=self.payloads[int(x["payload"][1:])]) if x.get("payload") is not None else x

    def Actor(self, life, me, rows):
        self.actors += 1
        return Far(self, self.actors, life, me, rows)


class Far:
    """Looks like decisions.Actor."""

    def __init__(self, remote, id, life, me, rows):
        self.remote, self.id = remote, id
        remote.call({"actor": id, "new": {"life": life, "me": me, "rows": [dict(remote.hide(r), call=c) for c, r in rows.items()]}})

    def on(self, event, **f):
        if "op" in f:
            f["op"] = self.remote.hide(f["op"])
        f = self.remote.hide(f)
        if "row" in f:  # in the form of the rows of `new`
            f["row"] = dict(self.remote.hide(f["row"]), call=f["call"])
        actions = self.remote.call(dict(f, actor=self.id, event=event))
        for a in actions:
            if a[0] in ("reply", "unknown"):
                a[1] = tuple(a[1])
            elif a[0] == "commit":
                a[2] = self.remote.show(a[2])
            elif a[0] == "run":
                a[3] = self.remote.show(a[3])
        return actions


def serve():
    actors = {}
    for line in sys.stdin:
        m = json.loads(line)
        id = m.pop("actor")
        if "new" in m:
            n = m["new"]
            for r in n["rows"]:
                r["of"] = tuple(r["of"])
            actors[id] = decisions.Actor(n["life"], tuple(n["me"]), {r.pop("call"): r for r in n["rows"]})
            out = []
        else:
            if "conn" in m:
                m["conn"] = tuple(m["conn"])
            if "row" in m:
                m["row"]["of"] = tuple(m["row"]["of"])
                del m["row"]["call"]
            out = actors[id].on(m.pop("event"), **m)
        print(json.dumps(out), flush=True)


if __name__ == "__main__":
    serve()
