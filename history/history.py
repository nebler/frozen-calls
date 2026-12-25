"""The history format of docs/contract.md, section 6: writing, reading and collecting it. FORMAT.md explains each field."""
import json
import os

FIELDS = ("run", "seed", "writer", "seq", "mono_ns", "wall_ns", "server", "namespace", "actor", "life", "build",
          "call", "attempt", "event", "step", "parent_call", "input_hash", "value_hash", "fault", "due_ns", "elapsed_ns", "tables", "successor", "restart_of",
          "effect", "kind", "to", "receiver")
DRIVER = ("sent", "heard", "gave_up", "image_deleted")
FAULTS = ("stop", "pause", "split", "heal", "deploy", "fork", "drain", "damaged")
SERVER = ("woke", "loaded", "refused_row", "accepting", "accepted", "saving", "saved", "save_unknown", "fenced", "trapped",
          "ended", "replied", "waiting", "due", "outgoing", "incoming", "forgotten", "emptied", "taken_over", "effect", "sending", "effect_done")
# What a commit can be. One journal line for each, in the order in which the commits happened.
JOURNAL = ("woke", "accepted", "saved", "waiting", "due", "outgoing", "incoming", "ended", "forgotten", "taken_over", "closed", "effect", "effect_done")
# Whoever gets an outward request writes each time that it takes effect. Only runs with such requests have this writer.
EVENTS = {"driver": DRIVER + FAULTS, "server": SERVER, "journal": JOURNAL, "receiver": ("performed",)}
OPTIONAL = {"receiver"}
# A caller may hear these words in `fault` without a recorded outcome: the request was turned away, nothing ran.
TURNED_AWAY = ("conflict", "refused", "busy")


class Malformed(Exception):
    """The file cannot be judged: it breaks the format or lines are missing."""


def source(line):
    """The one numbered sequence a line belongs to."""
    if line["writer"] == "server":
        return "server/%s" % line.get("server")
    if line["writer"] == "journal":
        return "journal/%s/%s" % (line.get("namespace"), line.get("actor"))
    if line["writer"] == "receiver":
        return "receiver/%s" % line.get("receiver")
    return line["writer"]


class Recorder:
    """Collects the lines of all writers in one program (a simulation, a test). Real writers each append to a file of their own."""

    def __init__(self, run, seed):
        self.run, self.seed, self.lines, self.last = run, seed, [], {}

    def add(self, writer, event, **fields):
        line = {"run": self.run, "seed": self.seed, "writer": writer, "event": event}
        line.update((k, v) for k, v in fields.items() if v is not None)
        where = source(line)
        line["seq"] = self.last[where] = self.last.get(where, 0) + 1
        self.lines.append(line)
        return line


def header(lines, run, seed, versions, expect=(), end_ns=0, forks_continue=(), **more):
    """The first line of a history. `lines` holds the number of lines per writer, so that a lost tail is noticed."""
    count = {}
    for line in lines:
        count[source(line)] = count.get(source(line), 0) + 1
    return {"run": run, "seed": seed, "versions": versions, "lines": count, "expect": list(expect), "end_ns": end_ns,
            "forks_continue": list(forks_continue), **more}


def write(folder, head, lines, final, undisturbed):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "history.jsonl"), "w") as f:
        for line in [head] + list(lines):
            f.write(json.dumps(line, separators=(",", ":")) + "\n")
    for name, value in (("final.json", final), ("undisturbed.json", undisturbed)):
        with open(os.path.join(folder, name), "w") as f:
            json.dump(value, f, indent=1)


def read(folder):
    try:
        with open(os.path.join(folder, "history.jsonl")) as f:
            rows = [json.loads(text) for text in f if text.strip()]
        parts = []
        for name in ("final.json", "undisturbed.json"):
            with open(os.path.join(folder, name)) as f:
                parts.append(json.load(f))
    except (OSError, ValueError) as e:
        raise Malformed("cannot read the run: %s" % e)
    if not rows:
        raise Malformed("the history is empty")
    return rows[0], rows[1:], parts[0], parts[1]


def validate(head, lines):
    """Raises Malformed unless every line follows the format and none is missing."""
    if not isinstance(head, dict) or not head.get("versions") or not isinstance(head.get("lines"), dict):
        raise Malformed("the first line must hold the versions and the number of lines per writer")
    last, writers = {}, set()
    for line in lines:
        writer = line.get("writer")
        if writer not in EVENTS:
            raise Malformed("unknown writer %r" % writer)
        unknown = set(line) - set(FIELDS)
        if unknown:
            raise Malformed("unknown fields %s" % sorted(unknown))
        if line.get("event") not in EVENTS[writer]:
            raise Malformed("a %s cannot write %r" % (writer, line.get("event")))
        if line.get("run") != head.get("run") or line.get("seed") != head.get("seed"):
            raise Malformed("a line of another run")
        where = source(line)
        if line.get("seq") != last.get(where, 0) + 1:
            raise Malformed("%s: line %s follows line %s" % (where, line.get("seq"), last.get(where, 0)))
        last[where] = line["seq"]
        writers.add(writer)
    for where in sorted(set(last) | set(head["lines"])):
        if last.get(where, 0) != head["lines"].get(where, 0):
            raise Malformed("%s: %d lines, %d expected" % (where, last.get(where, 0), head["lines"].get(where, 0)))
    if set(EVENTS) - writers - OPTIONAL:
        raise Malformed("nothing from %s" % ", ".join(sorted(set(EVENTS) - writers - OPTIONAL)))
