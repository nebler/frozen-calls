#!/usr/bin/env python3
"""Turns histories of the lab (lab/README.md: Rivet's real engine) into the format of history/FORMAT.md, for model/replay.

  history/real/lab.py OUT HISTORY.jsonl...

What the lab's format does not say, and what is done here instead:
- Its journal has the two writes of an order, not the wait between them and not the deletion at the end. The second write counts
  as the end of the call. The wait is left out.
- `loaded` says how many calls were read, not which and from where. Here it is the place that the journal had at that moment, so
  a server that loads an old place would not be noticed.
- The journal numbers only the lives that wrote something. Here every start of an actor is a life, in the order of the one clock.
- An error that the server told after a doubtful commit is no recorded outcome. Those replies are left out and counted."""
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import history as H  # noqa: E402


def key_of(x):
    """The driver writes `k`, the server writes the actor's whole key."""
    return re.sub(r"\W", "", x["key"].replace('"%s-' % x["run"], "")) if x.get("key") else None


def convert(lines, seed):
    run = lines[0]["run"]
    r, told = H.Recorder(run, seed), 0
    confirmed = collections.defaultdict(list)
    for x in lines:
        if x["writer"] == "server" and x["event"] == "saved":
            confirmed[key_of(x), x["life"], x["row"]].append(x["mono_ns"])
    offset = lines[0]["wall_ns"] - lines[0]["mono_ns"]
    events, journal = [], collections.Counter()
    for x in lines:
        at = x["mono_ns"]
        if x["event"] == "commit":
            # A server that stood still confirms late. So its own time counts, if that is earlier, and the journal's order.
            known = confirmed[key_of(x), x["server"], x["row"]]
            at = x["at_ms"] * 10**6 + 10**6 - offset
            at = journal[x["key"]] = max(journal[x["key"]] + 1, min(at, known.pop(0) - 1) if known else at)
        events.append((at, x))
    events.sort(key=lambda e: e[0])
    lives, count, steps, calls, server_steps = {}, collections.Counter(), collections.Counter(), {}, {}
    for at, x in events:
        e, key = x["event"], key_of(x)
        where = dict(namespace="n", actor=key)
        call = x.get("call") if x.get("call") not in ("visit", "probe") else None
        if x["writer"] == "driver":
            if e in ("sent", "heard", "gave_up"):
                f = {"value_hash": str(x["value"].get("asked"))} if e == "heard" and x["ok"] else {"fault": "error"} if e == "heard" else {}
                if e == "heard" and not x["ok"]:
                    e, f = "gave_up", {}  # an error says nothing about the call
                r.add("driver", e, mono_ns=at, call=call, attempt=1, **where, **f)
            elif e == "fault":
                r.add("driver", {"go": "heal"}.get(x["fault"], x["fault"]), mono_ns=at, server=x.get("server"))
        elif e == "commit" and call:
            life = lives.get((key, x["server"]))
            if life is None:
                raise SystemExit("%s: a commit of the unknown life %s" % (run, x["server"]))
            f = dict(where, life=life, server=x["server"].split("/")[0], build="b1", call=call)
            if x["step"] == 1:
                r.add("journal", "accepted", step=0, **f)
            steps[key, call] = x["step"]
            r.add("journal", "saved" if x["step"] == 1 else "ended", step=x["step"], value_hash="ok", **f)
            calls[key, call] = x["step"] > 1
        elif x["writer"] == "server" and key:
            if e == "woke":
                count[key] += 1
                lives[key, x["life"]] = count[key]
                for w in ("journal", "server"):
                    r.add(w, "woke", server=x["server"], life=count[key], build="b1", **where)
                continue
            f = dict(where, server=x["server"], life=lives.get((key, x["life"])), build="b1", call=call)
            mine = (key, x["life"], call)
            if e == "loaded" and x.get("rows"):
                for (k, c), over in list(calls.items()):
                    if k == key and not over:
                        server_steps[key, x["life"], c] = steps[key, c]
                        r.add("server", "loaded", step=steps[key, c], **dict(f, call=c))
            elif e == "saving" and call:
                server_steps[mine] = server_steps.get(mine, 0) + 1
                r.add("server", "saving", step=server_steps[mine], **f)
            elif e in ("saved", "save_unknown") and call:
                n = server_steps[mine]
                r.add("server", {"saved": "saved" if n == 1 else "ended"}.get(e, e), step=n, **f)
            elif e == "replied" and call:
                if x.get("ok"):
                    r.add("server", "replied", attempt=1, value_hash="ok", **f)
                else:
                    told += 1
            elif e == "fault":
                r.add("driver", "stop" if x["fault"] == "kill" else "pause", mono_ns=at, server=x["server"])
    if not any(x["writer"] == "journal" for x in r.lines):
        return None, told
    rows = [{"call": c, "build": "b1", "ended": over} for (_, c), over in calls.items()]
    head = H.header(r.lines, run, seed, dict(lines[0]["versions"], recorder=1))
    return (head, r.lines, {"builds": ["b1"], "actors": [dict(namespace="n", actor="k", data=[], calls=rows)]}, {"calls": {}, "moves": []}), told


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    done = errors = 0
    for i, path in enumerate(sys.argv[2:]):
        with open(path) as f:
            story, told = convert([json.loads(x) for x in f], i)
        errors += told
        if story:
            done += 1
            H.write(os.path.join(sys.argv[1], "%s-%d" % (os.path.basename(path)[:-6], i)), *story)
    print("%d of %d histories hold a saved call; %d errors told after a doubtful commit were left out" % (done, len(sys.argv) - 2, errors))
    return 0 if done else 3


if __name__ == "__main__":
    sys.exit(main())
