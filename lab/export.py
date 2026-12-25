#!/usr/bin/env python3
"""Turns the lab's raw notes of one run into the shared history format (history/FORMAT.md).

usage: export.py NOTES.jsonl FOLDER      writes history.jsonl, final.json and undisturbed.json

What the raw notes have and the format has not (alarms, probes, ticks) stays in the notes, for lab/judge.py.
Three things are translated, because today's runner has no call numbers and keeps only the outcomes of calls that failed:
  - the call number is the one in the order's text; `accepted` is the first commit of a call, together with its first write;
  - the journal is the lab's own table. The runner keeps the outcome of a call that
    failed, and final.json has it. It keeps none of a call that succeeded: such a call is missing from `calls`, which the checker reports as A2 (see KNOWN in judge.py);
  - a run that asks "did it finish without a visit?" ends at the raw line `watch_over`. Later commits are left out, together
    with the data they wrote, because reading the database is itself a visit."""
import hashlib, json, os, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + "/history")
import history as H

UNKNOWN = ("request_outcome_unknown", "shutdown_timeout", "remote_indeterminate_result", "consumer_closed", "unknown")    # answers that say "may have happened"; the last is the server's own
TURNED_AWAY = ("actor_stopped_while_waiting", "not_saved")    # Rivet: "stopped before accepting the request"; the server: "nothing of it was written". The format calls that refused
hashed = lambda v: hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()[:12]


def cbor(b):
    """The part of CBOR that Rivet uses for arguments and answers."""
    def item(i):
        t, n = b[i] >> 5, b[i] & 31; i += 1
        if n in (24, 25, 26, 27) and t != 7: w = 1 << (n - 24); n = int.from_bytes(b[i:i + w], "big"); i += w
        elif t == 7:
            if n == 27: return struct.unpack(">d", b[i:i + 8])[0], i + 8
            return {20: False, 21: True, 22: None, 23: None}[n], i
        if t == 0: return n, i
        if t == 1: return -1 - n, i
        if t in (2, 3): return (b[i:i + n].decode() if t == 3 else b[i:i + n].hex()), i + n
        if t == 4:
            o = []
            for _ in range(n): v, i = item(i); o.append(v)
            return o, i
        if t == 5:
            o = {}
            for _ in range(n): k, i = item(i); o[k], i = item(i)
            return o, i
        raise ValueError(f"CBOR type {t}")
    return item(0)[0]


def value(text):
    """A value from the journal: hex of JSON or CBOR."""
    b = bytes.fromhex(text)
    if not b: return "nothing at all"    # no answer has no bytes
    try: return json.loads(b)
    except ValueError: return cbor(b)


def read(path): return [json.loads(l) for l in open(path)]


def convert(raw):
    head = raw[0]
    run, versions = head["run"], dict(head["versions"], engine_settings=next((l["settings"] for l in raw if l["event"] == "engine"), {}))
    build = versions["image_sha"]
    plan = next((l for l in raw if l["event"] == "plan"), {})
    over = next((l for l in raw if l["event"] == "watch_over"), None)
    end = over or next((l for l in raw if l["event"] == "end"), raw[-1])
    finals = {l["key"]: l["tables"] for l in raw if l["event"] == "final"}
    lines, seqs, lives, numbers = [], {}, {}, {}

    def add(writer, event, **f):
        l = {"run": run, "seed": plan.get("seed", 0), "writer": writer, "event": event, **{k: v for k, v in f.items() if v is not None}}
        w = H.source(l); l["seq"] = seqs[w] = seqs.get(w, 0) + 1
        lines.append(l)
        return l
    def end_of(v): return dict(fault=v[1:]) if v.startswith("!") else dict(value_hash=hashed(value(v)))

    # the journals first, because the servers' lines take the life number and the call number from them
    actors, ends, commits, cut = [], {}, {}, set()
    for key, t in finals.items():
        for pos, event, row, number, step, life, server, val, due, wall in t["journal"]:
            if event == "woke": lives[server] = life
            if event == "accepted": numbers[str(row)] = number
        for pos, event, row, number, step, life, server, val, due, wall in t["journal"]:
            if wall > end["wall_ns"]: cut.add((key, number, step)); continue
            f = dict(server=server.split("/")[0], namespace="default", actor=key, life=life, build=build, wall_ns=wall)
            if event != "woke": f.update(call=number, step=step)
            if event == "accepted": f["input_hash"] = hashed(value(val)[0])
            if event == "saved": f["value_hash"] = hashed(val)
            if event == "ended": f.update(end_of(val)); ends[str(row)] = end_of(val)
            if event == "waiting": f["due_ns"] = due
            commits[server, str(row), step] = f
            add("journal", event, **f)

    # Rivet keeps what a new actor writes while it starts in memory and stores it when the actor is ready. A server that dies before
    # that takes the start with it, although Rivet had confirmed it. That is no broken promise as long as no call was saved.
    startup_only = {l["life"] for l in raw if l["event"] == "starting" and l["new"]} - {l["life"] for l in raw if l["event"] in ("saved", "waiting", "ended")}

    leaving = {}    # server -> what is known about its departure; moving on purpose, rules A15 to A17
    moves, owner, unanswered, ended, left = {}, {}, {}, set(), None
    keyname = lambda k: json.loads(k)[0][len(run) + 1:] if k else None
    for l in sorted(raw, key=lambda l: l["mono_ns"]) + [dict(end, writer="none")]:
        if left:    # after the line that was the last one
            left[0]["empty_ns"] = left[1]["mono_ns"]
            add("server", "emptied", server=left[0]["server"], namespace="default", actor=left[0]["actor"], life=lives.get(left[1]["life"]), mono_ns=left[1]["mono_ns"], wall_ns=left[1]["wall_ns"])
            left = None
        if l["mono_ns"] > end["mono_ns"]: break
        e, w = l["event"], l["writer"]
        t = dict(mono_ns=l["mono_ns"], wall_ns=l["wall_ns"])
        if w == "driver":
            c = dict(namespace="default", actor=l.get("key"), call=l.get("call"), attempt=l.get("attempt", 1))
            if e == "sent": add(w, e, input_hash=hashed(l["input"]), **c, **t)
            elif e == "gave_up": add(w, e, **c, **t)
            elif e == "heard":
                if l["ok"]: add(w, e, value_hash=hashed(l["value"]), **c, **t)
                elif isinstance(l["value"], dict) and l["value"].get("code") in TURNED_AWAY: add(w, e, fault="refused", **c, **t)
                elif isinstance(l["value"], dict) and l["value"].get("code") not in UNKNOWN: add(w, e, fault="%s.%s" % (l["value"].get("group"), l["value"].get("code")), **c, **t)
                else: add(w, "gave_up", **c, **t)
            elif e == "fault" and l["fault"] == "drain":
                leaving[l["server"]] = l["mono_ns"]
                add(w, "drain", server=l["server"], **t)
                for key in finals:
                    if owner.get(key) == l["server"]: moves[key] = dict(server=l["server"], namespace="default", actor=key, told_ns=l["mono_ns"], limit_ns=int(plan.get("limit_s", 8) * 1e9))
            elif e == "exited" or e == "fault" and l["fault"] in ("stop", "pause") and l["server"] in leaving:
                for m in moves.values():
                    if m["server"] == l["server"] and l.get("fault") != "pause": m.setdefault("stopped_ns", l["mono_ns"])
                    # A hung server is given up when the engine's time for it is over, not earlier.
                    elif m["server"] == l["server"]: m.update(disturbed=True, lost_ns=l["mono_ns"] + versions["engine_settings"].get("node_lost_threshold", 40000) * 10**6)
            if e == "fault" and l["fault"] != "drain": add(w, {"go": "heal"}.get(l["fault"], l["fault"]), server=l.get("server"), **t)
        elif w == "server":
            row, life = l["row"], lives.get(l["life"])
            f = dict(server=l["server"], namespace="default", actor=keyname(l["key"]), life=life, build=build, **t)
            m = moves.get(f["actor"])
            if e == "starting":
                owner[f["actor"]] = l["server"]
                if m and l["server"] != m["server"]: m.setdefault("next_ns", l["mono_ns"])
            # Empty: Rivet has ended the actor here, and every commit that the server sent for it has been answered.
            at = (l["server"], f["actor"])
            unanswered[at] = unanswered.get(at, 0) + {"saving": 1, "ending": 1, "saved": -1, "save_unknown": -1, "ended": -1, "end_failed": -1}.get(e, 0)
            if e == "starting": ended.discard(at); unanswered[at] = 0
            if e == "actor_ended": ended.add(at)
            if m and l["server"] == m["server"] and "empty_ns" not in m and at in ended and unanswered[at] <= 0: left = m, l
            if e in ("waiting", "ended") and l["step"] < 0:    # the server tried again, and the first try had been stored
                l["step"] = max((s for (srv, r, s), x in commits.items() if r == row and srv == l["life"]), default=0)
            known = commits.get((l["life"], row, l["step"]))
            c = dict(call=numbers.get(row) or l["call"] or None, step=l["step"])
            if e == "fault":    # what a server did to itself on the driver's order is the driver's fault
                add("driver", {"kill": "stop", "stop": "pause", "stuck": "pause"}[l["fault"]], server=l["server"], fault=f"itself, {l['fault']} {l['point']}", **t)
            elif not f["actor"] or f["actor"] not in finals: continue
            elif life is None and l["life"] in startup_only: continue
            elif e == "woke" and l["status"] == 0: add(w, e, **f)
            elif e == "loaded":
                j = [s for (srv, r, s), x in commits.items() if r == row and x["life"] < (life or 0)]
                add(w, e, **f, **dict(c, step=max(j, default=0)))
            elif e == "accepting" and l["call"] != "visit": add(w, e, **f, call=l["call"], step=0)
            elif e == "saving": add(w, e, **f, **c)
            elif e == "saved":
                first = commits.get((l["life"], row, 0))
                if l["step"] == 1 and first: add(w, "accepted", **f, call=c["call"], step=0, input_hash=first["input_hash"])
                add(w, e, **f, **c, value_hash=known and known.get("value_hash"))
            elif e == "waiting": add(w, e, **f, **c, due_ns=known and known["due_ns"])
            elif e == "save_unknown": add(w, e, **f, **c)
            elif e == "ended": add(w, e, **f, **c, **ends.get(row, {}))
            elif e == "replied" and l["call"] != "visit" and l.get("told") != "wall.unknown":    # "unknown" is no answer
                add(w, e, **f, call=l["call"], attempt=1, **(dict(value_hash=hashed(value(l["value"]))) if l["ok"] else dict(fault="refused" if l["told"] == "wall.not_saved" else l["told"])))

    # the databases. An order writes `started` with its first commit and `finished` with its third. A build of it whose plan says `reads`
    # reads the number of its row after the wait and saves that answer as its third commit; `finished` is the fourth. A read leaves nothing in
    # the database, so what the journal says stands in for it, and it must be the number that the row has.
    fin = 4 if plan.get("reads") else 3
    for key, t in finals.items():
        data = []
        for step, table in ((1, [(n, n) for _, n in t["started"]]), (fin, [(n, f"{n}|{first}") for _, n, first in t["finished"]]),
                            *([(3, [(j[3], j[7]) for j in t["journal"] if j[1] == "saved" and j[4] == 3])] if fin == 4 else [])):
            for n, v in table:
                if (key, n.strip("#"), step) not in cut: data.append(dict(call=n.strip("#"), step=step, value_hash=hashed(v)))
        done = {n for (k, n, s) in cut if k == key}
        calls = [dict(call=numbers.get(str(i), str(i)), build=build, ended=False) for i, _ in t["frozen"]]
        calls += [dict(call=numbers.get(str(i), str(i)), build=build, ended=True, fault=code) for i, code in t.get("failed", ())]
        calls += [dict(call=n, build=build, ended=False) for n in sorted(done, key=str) if n and n not in {c["call"] for c in calls}]
        actors.append(dict(namespace="default", actor=key, data=data, calls=calls))
    # What an undisturbed run gives: an order remembers the number of its own row in `started` over its wait,
    # and answers with it and with the number of its row in `finished`.
    first = {n.strip("#"): i for t in finals.values() for i, n in t["started"]}
    last = {n.strip("#"): i for t in finals.values() for i, n, _ in t["finished"]}
    words = next((l["words"] for l in raw if l["event"] == "builds"), {})    # after a deploy: the text of the call's own build (lab/variants.sh)
    calls = {}
    for l in raw:
        if l["event"] == "sent":
            n, u = f"#{l['call']}#", {"steps": {}}
            u["steps"]["1"] = hashed(n)
            if l["call"] in first:
                u["steps"][str(fin)] = hashed(f"{n}|{first[l['call']]}")
                if fin == 4: u["steps"]["3"] = hashed(str(first[l["call"]]))
                if l["call"] in last: u["outcome"] = [hashed(dict(text=f"order {n}{words.get(l['call'], ' was number ')}{first[l['call']]}", asked=last[l["call"]])), None]
            calls[l["call"]] = u
    undisturbed = dict(calls=calls, moves=list(moves.values()))
    h = H.header(lines, run, plan.get("seed", 0), versions, plan.get("expect", ()), int(plan.get("end_s", 0) * 10**9))
    h["ended_ns"] = end["mono_ns"]
    return h, lines, dict(builds=[build], actors=actors), undisturbed


if __name__ == "__main__":
    if len(sys.argv) != 3: sys.exit(__doc__)
    H.write(sys.argv[2], *convert(read(sys.argv[1])))
