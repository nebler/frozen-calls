"""The history of one actor, from what the server really did: for history/check.py, with the lines of outward requests (A22).

With STORY=1 the stand-in (rivet.c) keeps two records. Triggers write every change of a saved call, of a planned call and of the
actor's own table `log` into `_trace`, in the same transaction, so only what is committed is there. And DB.story holds what the server
did outside the database; each line begins with the last committed line of `_trace` at that moment. Together they have one order.
A journal line comes from the saved row, a `sending` line from the bytes that the server handed out: neither is copied from the other.

Calls without a number of their caller have no row before their first save. So `accepted` stands right before that save, as from the
same commit, and the caller's request is named after the action. One call in one story."""
import hashlib, os, sqlite3, struct, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT + "/history")
import check, history

AT = dict(namespace="n", actor="a"); BUILD = "b1"
# What the call answers is not in its row: it goes to the caller only. All calls here answer the same.
ANSWER = "the answer"


def short(*b): return hashlib.sha256(b"\0".join(b)).hexdigest()[:16]


def request(row):
    """The event in a row that is still to be sent, as (name, arguments): the last text of the row, before the sum."""
    for p in range(112, len(row) - 15):
        if row[p:p + 8] == struct.pack("<Q", 25) and row[p - 8:p] == struct.pack("<Q", len(row) - 8 - p):
            n, = struct.unpack_from("<Q", row, p + 8); name = row[p + 16:p + 16 + n]
            return name, row[p + 24 + n:-8]
    raise ValueError("a row says that a request is to be sent, and holds none")


def state(row):
    """(stage, how many requests the call has made)."""
    if not row or not row[6] & 2: return 0, 0
    v, = struct.unpack_from("<Q", row, 64); return v & 255, v >> 8


def commits(trace):
    """The changes in the order of their commits, as (last number, wall, [(event, fields)]). Only the lines of the call, without its steps."""
    out, extra, data, was, begun = [], [], None, None, False
    for seq, what, key, row, due, wall in trace:
        if what == "log": data = key; continue
        if what == "plan":
            extra.append(("effect", dict(effect=key, kind="schedule", to="a", input_hash=short(row), due_ns=due))); continue
        lines = [] if begun else [("accepted", dict(input_hash="i"))]; begun = True
        if was and was[0] == 2: lines.append(("effect_done", dict(effect=was[2])))
        stage, count = state(row); number = None
        if data is not None and stage == 2: raise ValueError("a commit that this page does not know")
        if stage == 2:
            name, args = request(row); number = args[-68:].decode()
            lines += extra + [("effect", dict(effect=number, kind="broadcast", to="a", input_hash=short(name, args)))]
        elif what == "delete": lines += extra + ([("saved", dict(value_hash=short(data.encode())))] if data is not None else []) + [("ended", dict(value_hash=ANSWER))] # its last write can be in this commit (docs/ending.md)
        elif data is not None: lines += extra + [("saved", dict(value_hash=short(data.encode())))]
        elif extra: lines += extra
        elif due: lines.append(("waiting", dict(due_ns=due)))
        else: raise ValueError("a commit that this page does not know")
        out.append((seq, wall, lines)); extra, data, was = [], None, (stage, count, number)
    return out


def collect(folder, call, plain=None, name="everypoint"):
    """Returns (first line, lines, final, undisturbed). `plain`: `undisturbed` of a run without faults."""
    db = sqlite3.connect(folder + "/db"); db.text_factory = lambda b: b.decode(errors="replace"); trace = db.execute("SELECT seq, what, key, row, due, wall FROM _trace ORDER BY seq").fetchall()
    todo = commits(trace); known = []; rec = history.Recorder(name, 1); life = step = 0; heard = False; steps, effects, data = {}, {}, []
    def driver(what, **f): rec.add("driver", what, mono_ns=len(rec.lines), **f) # nobody measures time here: only the order counts
    driver("sent", call=call, attempt=1, input_hash="i", **AT); wall = 0
    def journal(upto):
        nonlocal step
        while todo and todo[0][0] <= upto:
            _, at, lines = todo.pop(0)
            if lines[0][0] == "accepted": rec.add("journal", "accepted", call=call, step=0, life=life, build=BUILD, wall_ns=at, **lines[0][1], **AT); known.append(("accepted", dict(lines.pop(0)[1], step=0)))
            step += 1
            for i, (ev, f) in enumerate(lines):
                step += ev == "ended" and i > 0 and lines[i - 1][0] == "saved" # two steps, as in the table of calls/, though it is one commit
                rec.add("journal", ev, call=call, step=step, life=life, build=BUILD, wall_ns=at, **f, **AT)
                if f.get("kind") != "schedule": known.append((ev, dict({k: v for k, v in f.items() if k in ("effect", "value_hash", "due_ns")}, step=step)))
                if ev == "effect": effects.setdefault(str(step), []).append(f["effect"])
                if ev == "saved": steps[str(step)] = f["value_hash"]; data.append(step)
    for l in open(folder + "/db.story"):
        mark, what, *rest = l.split(); journal(int(mark)); server = f"s{life}"
        if what == "start":
            if life: driver("stop", server=server, fault="kill")
            life += 1; known.clear(); wall = int(rest[0])
            rec.add("journal", "woke", life=life, build=BUILD, wall_ns=wall, **AT); rec.add("server", "woke", server=f"s{life}", life=life, build=BUILD, wall_ns=wall, **AT)
            if step: rec.add("server", "loaded", server=f"s{life}", call=call, step=step, life=life, build=BUILD, **AT)
        elif what == "known":
            for ev, f in known: rec.add("server", ev, server=server, call=call, life=life, build=BUILD, **f, **AT)
            known.clear()
        elif what in ("sending", "performed"):
            name_, args = (bytes.fromhex(x) for x in rest); number = args[-68:].decode(errors="replace")
            f = dict(effect=number, input_hash=short(name_, args), **AT)
            if what == "sending": rec.add("server", "sending", server=server, call=call, life=life, to="a", **f)
            else: rec.add("receiver", "performed", receiver="client", **f)
        elif what == "told" and rest[0] == "ok":
            heard = True; rec.add("server", "replied", server=server, call=call, attempt=1, value_hash=ANSWER, life=life, **AT); driver("heard", call=call, attempt=1, value_hash=ANSWER, **AT)
    journal(1 << 62)
    if not heard: driver("gave_up", call=call, attempt=1, **AT)
    driver("stop", server=f"s{life}", fault="end")
    wrote = [w for w, in db.execute("SELECT what FROM log ORDER BY id")]; left = db.execute("SELECT count(*) FROM _frozen").fetchone()[0]; db.close()
    rows = [dict(call=call, step=s, value_hash=short(w.encode())) for s, w in zip(data + [None] * len(wrote), wrote)]
    final = dict(builds=[BUILD], keeps_numbers={"client": False}, actors=[dict(data=rows, calls=[dict(call=call, build=BUILD, ended=not left, **({} if left else dict(value_hash=ANSWER)))] if step else [], **AT)])
    mine = dict(calls={call: dict(steps=steps, outcome=[ANSWER, None], effects=effects)})
    head = history.header(rec.lines, name, 1, dict(runner="this checkout", rivet="stand-in"), [], end_ns=0, ended_wall_ns=wall)
    return head, rec.lines, final, plain or mine


def judge(folder, call, plain=None):
    run = collect(folder, call, plain); v = check.judge(*run)
    if os.environ.get("KEEP"): history.write(f"{os.environ['KEEP']}/{call}-{os.path.basename(folder)}-{len(os.listdir(os.environ['KEEP']))}", *run)
    return [f"{rule} {why}" for rule, _, why, _ in v.broken] + ["does not count: " + w for w in v.why], v, run
