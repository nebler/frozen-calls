"""Planned calls in the shared history format (history/FORMAT.md, "Scheduled calls").

The server keeps them in its table `_calls` and knows nothing of the lab. RECORD puts triggers on that table and on the test program's own
table `log`. They write into the lab's journal inside the transaction of the commit they tell about, so a line is there exactly if its commit is.
`convert` makes the shared history from that journal, the servers' notes and the tables at the end. history/check.py judges it.

Two things to know when reading a verdict:
  - the time of a line is the clock of the database statement, which counts whole milliseconds, plus one. So a call that began up to 1 ms too early is not noticed;
  - a call without a number keeps its outcome nowhere if it succeeds: the gap KNOWN in judge.py."""
import base64, json, os, sys
import export
from export import H, UNKNOWN, TURNED_AWAY, hashed, value

NOW = "CAST((julianday('now') - 2440587.5) * 86400000.0 + 1.5 AS INTEGER) * 1000000"
WHO = "(SELECT life FROM _journal WHERE event = 'woke' ORDER BY pos DESC LIMIT 1), (SELECT server FROM _journal WHERE event = 'woke' ORDER BY pos DESC LIMIT 1)"
def _line(event, val="NULL", due="NULL", where=""):    # `call` stays empty: the lab's own triggers look at it. `computer`: the life that the server wrote into the row, and its build
    return ("INSERT INTO _journal (event, number, step, life, server, value, due, computer, wall) "
            f"SELECT {event}, NEW.number, NEW.step, {WHO}, {val}, {due}, NEW.life || ' ' || NEW.build, {NOW} {where}; ")
RECORD = [
    f"CREATE TRIGGER IF NOT EXISTS _lab_planned AFTER INSERT ON _calls WHEN NEW.state = 4 BEGIN {_line(chr(39) + 'effect' + chr(39), 'hex(NEW.input)', 'NEW.due')}END",
    f"CREATE TRIGGER IF NOT EXISTS _lab_accepted AFTER INSERT ON _calls WHEN NEW.state = 0 BEGIN {_line(chr(39) + 'row accepted' + chr(39), 'hex(NEW.input)')}END",
    "CREATE TRIGGER IF NOT EXISTS _lab_step AFTER UPDATE ON _calls WHEN NEW.state <> OLD.state OR NEW.step <> OLD.step BEGIN "
    + _line("'row accepted'", "hex(NEW.input)", where="WHERE OLD.state = 4")    # a planned call begins with its first commit
    + _line("CASE NEW.state WHEN 0 THEN 'row step' WHEN 3 THEN 'row forgotten' ELSE 'row ended' END",
            "CASE NEW.state WHEN 1 THEN hex(NEW.answer) WHEN 2 THEN '!' || NEW.fault_group || '.' || NEW.fault_code END", "NEW.due") + "END",
    "CREATE TRIGGER IF NOT EXISTS _lab_wrote AFTER INSERT ON log BEGIN "
    f"INSERT INTO _journal (event, step, life, server, value, wall) SELECT 'wrote', NEW.id, {WHO}, NEW.what, {NOW}; END"]
READ = ("SELECT 'journal', pos, event, call, number, step, life, server, value, due, wall, computer FROM _journal"
        " UNION ALL SELECT 'calls', number, state, due, accepted, ended, build, CASE state WHEN 1 THEN hex(answer) WHEN 2 THEN '!' || fault_group || '.' || fault_code END, step, life, NULL, NULL FROM _calls"
        " UNION ALL SELECT 'log', id, what, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL FROM log"
        " UNION ALL SELECT 'frozen', id, due, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL FROM _frozen")
OPEN = "image"    # the build of a call that has no number, which the server writes nowhere


def tables(rows):
    width = dict(journal=11, calls=9, log=2, frozen=2)
    return {n: sorted((r[1:1 + w] for r in rows if r[0] == n), key=lambda r: r[0]) for n, w in width.items()}


def fault(code):
    """A reason as the shared history names it."""
    return next((w for w in ("damaged", "deadline", "cancelled") if code == "call." + w), code)


def bare(v):
    """Rivet's JSON writes bytes as ["$Uint8Array", base64]; the journal has them as hex (export.cbor)."""
    return base64.b64decode(v[1]).hex() if isinstance(v, list) and len(v) == 2 and v[0] == "$Uint8Array" else v


def answer(b):
    """What a caller got: (value, fault), or None if it heard nothing that counts."""
    if isinstance(b, dict) and "output" in b:
        o = b["output"]
        if isinstance(o, dict) and "frozen_call" in o:
            if o["frozen_call"] == "answered": return hashed(bare(o.get("value"))), None
            return None if o["frozen_call"] in ("unknown", "waiting") else (None, str(o["frozen_call"]))
        return hashed(bare(o)), None
    code = b.get("code") if isinstance(b, dict) else None
    if code in TURNED_AWAY: return None, "refused"
    return None if code in UNKNOWN or code is None else (None, "%s.%s" % (b.get("group"), code))


def convert(raw):
    head = raw[0]
    plan = next((l for l in raw if l["event"] == "plan"), {})
    versions = dict(head["versions"], engine_settings=next((l["settings"] for l in raw if l["event"] == "engine"), {}))
    end = next((l for l in raw if l["event"] == "watch_over"), None) or raw[-1]
    finals = {l["key"]: l["tables"] for l in raw if l["event"] == "planned_tables"}
    lines, seqs, problems = [], {}, []

    def add(writer, event, **f):
        l = {"run": head["run"], "seed": plan.get("seed", 0), "writer": writer, "event": event, **{k: v for k, v in f.items() if v is not None}}
        w = H.source(l); l["seq"] = seqs[w] = seqs.get(w, 0) + 1
        lines.append(l)

    actors, lives, knows, begun, ends, undisturbed = [], {}, {}, {}, {}, {}    # knows: (server's life, number, step in the table) -> the lines of that commit
    for key, t in finals.items():
        steps, names, waits, late, wrote, own, where, empty = {}, {}, [], set(), [], {}, {}, []
        for pos, event, row, number, step, life, server, val, due, wall, more in t["journal"]:
            if event == "woke": lives[server] = life
            if event == "accepted" and row is not None: names[row] = number if number and number != "visit" else f"row-{row}"
        for pos, event, row, number, step, life, server, val, due, wall, more in t["journal"]:
            call = names.get(row) if row is not None else number
            if wall > end["wall_ns"]:
                late |= {call} if call else set()
                if event == "wrote": late.add(("log", step))
                continue
            f = dict(server=server.split("/")[0], namespace="default", actor=key, life=life, wall_ns=wall)
            if event == "woke": add("journal", "woke", build=OPEN, **f); continue
            if event == "wrote": wrote.append((step, val)); continue
            if event == "effect": waits.append(dict(effect=number, kind="schedule", to=key, input_hash=hashed(val), due_ns=due)); continue
            f["build"] = build = more.split(" ", 1)[1] if more else OPEN
            if more:    # the server's own number of its life must name the same start as the lab's
                if own.setdefault(int(more.split(" ", 1)[0]), life) != life: problems.append(("L6", call, f"{key}: a row of life {more.split(' ', 1)[0]} was written after a later start", []))
            if event in ("accepted", "row accepted"):
                add("journal", "accepted", call=call, step=0, input_hash=hashed(val) if call.startswith("due:") else None, **f); steps[call] = 0
                knows.setdefault((server, call, step), []).append(dict(event="accepted", call=call, step=0, life=life, build=build, input_hash=hashed(val) if call.startswith("due:") else None))
                begun.setdefault(call, (key, wall)); continue
            # One commit can hold a write and what comes after it, a wait or the end. The format has a line and a step for each.
            parts, at = [], steps.get(call, 0)
            told = [v.partition("due:")[2] for _, v in wrote if v[:1] == "P" and "due:" in v]
            wrote_ = [i for i, _ in wrote] + [x["effect"] for x in waits]
            if event in ("ended", "row ended"):
                g = dict(fault=fault(val[1:])) if val.startswith("!") else dict(value_hash=hashed(value(val))); parts = [("ended", g)]; ends[call] = g
            elif event == "row forgotten": parts = [("forgotten", {})]
            elif event == "waiting" or event == "row step" and due: parts = [("waiting", dict(due_ns=due))]
            if wrote_ or not parts: parts.insert(0, ("saved", dict(value_hash=hashed([v for _, v in wrote] + [x["effect"] for x in waits]))))
            for x in waits: add("journal", "effect", call=call, step=at + 1, **x, **f)    # planned in the same commit
            for i in wrote_: where[i] = call, at + 1
            if not wrote_ and parts[0][0] == "saved": empty.append((call, at + 1))    # a commit without a write, as after a statement that the database refused
            for word, g in parts:
                steps[call] = n = steps.get(call, 0) + 1
                add("journal", word, call=call, step=n, **g, **f)
                knows.setdefault((server, call, step), []).append(dict(event=word, call=call, step=n, life=life, build=build, **g))
            # A program that plans tells the lab the number it was given, in its own next write. So the effect must be one commit earlier.
            u = undisturbed.setdefault(call, {"steps": {}})
            if told: u.setdefault("effects", {}).setdefault(str(at), []).append("due:" + told[0])
            if call.startswith("due:"): u["steps"] = plan.get("planned_steps", {})
            waits, wrote = [], []
        if waits or wrote: problems.append(("L7", None, f"{key}: writes that belong to no commit: {waits} {wrote}", []))
        data = {x: [] for x in empty}
        for i, what in t["log"]:
            if ("log", i) in late: continue
            data.setdefault(where.get(i, ("nobody", 0)), []).append(what)
        for n, *_ in t["calls"]:    # the row of a planned call is what the step that plans it wrote; it stays when the call has ended
            if n[:4] == "due:" and n not in late or n in where: data.setdefault(where.get(n, ("nobody", 0)), []).append(n)
        calls = [dict(call=n, build=build, ended=state in (1, 2) and ended <= end["wall_ns"] and n not in late, retired=state == 3 or None,
                      **(dict(value_hash=hashed(value(val))) if state == 1 else dict(fault=fault(val[1:])) if state == 2 else {}))
                 for n, state, due, accepted, ended, build, val, step, life in t["calls"] if state != 4 and n in steps]
        calls += [dict(call=names.get(i, str(i)), build=OPEN, ended=False) for i, _ in t["frozen"]]
        actors.append(dict(namespace="default", actor=key, calls=calls, data=[dict(call=c, step=s, value_hash=hashed(v)) for (c, s), v in data.items()]))

    last = {}    # (server, actor) -> its newest start
    keyname = lambda k: json.loads(k)[0][len(head["run"]) + 1:] if k else None
    at = {x: key for x, (key, _) in begun.items()}
    for l in sorted(raw, key=lambda l: l["mono_ns"]):
        if l["mono_ns"] > end["mono_ns"]: break
        e, w, t = l["event"], l["writer"], dict(mono_ns=l["mono_ns"], wall_ns=l["wall_ns"])
        if w == "driver":
            c = dict(namespace="default", actor=l.get("key"), call=l.get("call"), attempt=l.get("attempt", 1))
            if e == "asks": add(w, "sent", input_hash=hashed(l["input"]), **c, **t)
            elif e == "asked":
                a = answer(l["value"]) if l["value"] is not None else None
                if a: add(w, "heard", value_hash=a[0], fault=a[1], **c, **t)
                else: add(w, "gave_up", **c, **t)
            elif e == "fault" and l["fault"] in ("stop", "pause", "split", "go", "drain", "deploy"): add(w, {"go": "heal"}.get(l["fault"], l["fault"]), server=l.get("server"), **t)
            continue
        key = keyname(l["key"]) or at.get(l["call"])
        if e == "woke" and not l["status"]: last[l["server"], key] = l["life"]
        life = l["life"] or last.get((l["server"], key))
        f = dict(server=l["server"], namespace="default", actor=key, life=lives.get(life), **t)
        if e == "fault": add("driver", {"kill": "stop", "stop": "pause", "stuck": "pause"}[l["fault"]], server=l["server"], fault=f"itself, {l['fault']} {l['point']}", **t)
        elif key not in finals or f["life"] is None: continue
        elif e == "woke" and not l["status"]: add(w, e, build=OPEN, **f)
        elif e == "row" and not l["status"]:    # the server was told that this commit of its table happened
            if l["state"] == 4: continue    # the row of a planned call is part of its planner's commit, which is told as such
            known = knows.get((life, l["call"], l["step"]))
            for x in known or [dict(event="saved", call=l["call"], step=1000 + l["step"], build=OPEN)]: add(w, x["event"], **{k: v for k, v in x.items() if k not in ("event", "life", "due_ns")}, **f)
        elif e in ("saved", "waiting", "ended") and l["row"] != "0":
            name = next((n for tt in finals.values() for _, ev, row, n, *_ in tt["journal"] if ev == "accepted" and str(row) == l["row"]), None)
            known = knows.get((life, name if name and name != "visit" else f"row-{l['row']}", l["step"]))
            for x in known or [dict(event=e, call=l["row"], step=1000 + l["step"], build=OPEN)]: add(w, x["event"], **{k: v for k, v in x.items() if k not in ("event", "life", "due_ns")}, **f)
        elif e == "replied" and l["call"] != "visit" and l["ok"]:
            a = answer({"output": value(l["value"])})
            if a: add(w, e, call=l["call"], attempt=1, value_hash=a[0], fault=a[1], **f)
    builds = {OPEN} | {c["build"] for a in actors for c in a["calls"]} | {l["build"] for l in lines if l.get("build")}
    h = H.header(lines, head["run"], plan.get("seed", 0), versions, plan.get("expect", ()), int(plan.get("end_s", 0) * 10**9))
    h.update(ended_ns=end["mono_ns"], ended_wall_ns=end["wall_ns"])
    return h, lines, dict(builds=sorted(builds), actors=actors), dict(calls=undisturbed), problems
