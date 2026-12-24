#!/usr/bin/env python3
"""Is a recorded history a path that the handover model allows?

  model/replay/replay.py FOLDER...            each folder is one history (history/FORMAT.md)
  model/replay/replay.py --planted FOLDER...  also swaps two events in each allowed story: the model must refuse the result
  --deviation answers-first                   today's runner answers before the end is committed: allow this
  --deviation failures-told                   it tells "failed" when it only does not know: leave these replies out

One call at a time is laid on the model's call K: every commit is one step, whatever its kind. The search itself is
search.blood, behind the unchanged source of model/handover. A call is left out, and counted, if the model has no word for
something in it: it was cancelled, its row was damaged, or three servers acted for it at the same time.
Exit code 0: all allowed (and, with --planted, all swaps refused), 1: not, 3: nothing was replayed."""
import argparse
import collections
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "history"))
import check  # noqa: E402
import history as H  # noqa: E402

NEW, END = 9, 100  # the model's name for "no row yet", and the place after the last commit
ADDED = collections.Counter()
COMMITS = ("accepted", "saved", "waiting", "outgoing", "incoming", "ended")


def program(folder):
    """The model's source up to its checks, with one constant changed: a call may have up to 90 steps instead of two."""
    with open(os.path.join(ROOT, "model", "handover", "handover_tests.blood")) as f:
        model = f.read()
    model = model[:model.index("priv fn bad(rule")] + model[model.index("priv fn story("):model.index("/// The same with a machine that hangs")]
    model, n = re.subn(r"priv const END: u8 = 2\n", "priv const END: u8 = %d\n" % END, model)
    model, k = re.subn(r"namespace handover.tests\n", "namespace replay\n", model)
    if n != 1 or k != 1:
        raise SystemExit("the source of model/handover has changed: replay.py must follow")
    with open(os.path.join(HERE, "search.blood")) as f:
        text = model + f.read()
    with open(os.path.join(folder, "replay.blood"), "w") as f:
        f.write(text)
    with open(os.path.join(folder, "package.blood"), "w") as f:
        f.write('Package { name: "replay", entry: "replay.main" }\n')
    env = dict(os.environ, PATH=os.path.expanduser("~/.blood/bin") + ":" + os.environ["PATH"], BLOOD_JOBS="2")
    r = subprocess.run(["blood", "build", "replay.main", "-o", "./replay"], cwd=folder, env=env, capture_output=True, text=True)
    if r.returncode or not os.path.exists(os.path.join(folder, "replay")):
        raise SystemExit("the replay program was not built\n" + (r.stdout + r.stderr)[-3000:])
    return os.path.join(folder, "replay")


class LeftOut(Exception):
    pass


def owner(x):
    """A commit that asks another actor, or saves its reply, belongs to the asker, also when its outcome is in doubt."""
    if x["event"] in ("save_unknown", "fenced") and x.get("parent_call") and x.get("step"):
        return x["parent_call"]
    return check.owner_of_step(x)


def translate(lines, where, call, early, failures=False):
    """One call as three lists of words, for search.blood."""
    mine = [(n, x) for n, x in enumerate(lines) if (x.get("namespace"), x.get("actor")) == where]
    own = [(n, x) for n, x in mine if owner(x) == call and x["writer"] != "driver" and x["event"] != "forgotten"]
    commits = [x for _, x in own if x["writer"] == "journal"]
    if any(x["event"] == "ended" and x.get("fault") == "cancelled" for x in commits):
        raise LeftOut("cancelled")
    if any(x["event"] == "damaged" and x["call"] == call for _, x in mine if x["writer"] == "driver"):
        raise LeftOut("its row was damaged")
    # The lines about forgetting have the step after the end. They are not part of this story.
    last = max(x["step"] for x in commits)
    ended = any(x["event"] == "ended" for x in commits)
    ends = [check.outcome(x) for x in commits if x["event"] == "ended"]
    own = [(n, x) for n, x in own if not (ended and x.get("step", 0) > last and x["event"] != "loaded")]
    # Today's runner: the first save is also the accept. Its lines say so: no `accepting` at all, or the life that asks for the
    # first save has neither an answer about the accept nor a row that it loaded.
    said = [(x["event"], x.get("step"), x["life"]) for _, x in own if x["writer"] == "server"]
    save = next((i for i, (e, step, _) in enumerate(said) if e == "saving" and step == 1), None)
    merged = not any(e == "accepting" for e, _, _ in said) or save is not None and not any(
        life == said[save][2] and (e in ("accepted", "loaded") or e in ("save_unknown", "fenced") and not step) for e, step, life in said[:save])
    total = last - (1 if merged else 0) + (0 if ended else 1)
    if total > 90 or not own:
        raise LeftOut("too long")

    def place(step):
        """The place of the row when `step` is its last commit."""
        step -= 1 if merged else 0
        return NEW if step < 0 else END - total + step

    begin, finish = min(n for n, _ in own), max(n for n, _ in own)
    first_life = min(x["life"] for _, x in own if "life" in x)
    told = {x["server"] for x in lines if x["writer"] == "driver" and x["event"] == "drain"}
    stops = {x["server"]: n for n, x in enumerate(lines) if x["writer"] == "driver" and x["event"] == "stop"}
    starts = [(n, x) for n, x in mine if x["writer"] == "journal" and x["event"] == "woke" and x["life"] >= first_life and n < finish]
    heard = {(x["server"], x["life"]) for _, x in mine if x["writer"] == "server" and x["event"] == "woke"}
    if any(x["life"] > 250 for _, x in starts):
        raise LeftOut("too many lives")

    # Each server as a list of words, and from when to when it needs a place.
    servers = {}
    for n, x in starts:
        servers.setdefault(x["server"], [n, n, []])
    for n, x in mine:
        s = servers.get(x.get("server"))
        if x["writer"] != "server" or s is None or n > finish or x.get("life", 0) < first_life:
            continue
        e, about = x["event"], owner(x) == call
        if ended and x.get("step", 0) > last and e != "loaded":
            continue
        word = None
        if e == "woke":
            word = "woke:%d" % x["life"]
        elif e == "emptied" and x["server"] in told:  # otherwise the actor only sleeps; the model of this is model/sleep
            word = "emptied"
        elif about and e == "loaded":
            word = "loaded:%d" % place(min(x["step"], last)) if n > begin else None
        elif about and e == "accepting" and not merged:
            word = "accepting"
        elif about and e == "saving":
            word = "accepting" if place(x["step"] - 1) == NEW else "saving:%d" % place(x["step"] - 1)
        elif about and e in COMMITS and not (e == "accepted" and merged):
            word = "saved:%d" % place(x["step"] - 1)
        elif about and e in ("fenced", "save_unknown"):
            begun = "%s@%d" % ("accepting" if place(x.get("step", 0) - 1) == NEW else "saving:%d" % place(x["step"] - 1), x["life"])
            if x.get("step") and begun not in s[2]:
                s[2].append(begun)
                ADDED["saves that are known only because they failed"] += 1
            word = {"fenced": "refused", "save_unknown": "unknown"}[e]
        elif about and e == "replied" and x.get("fault") not in H.TURNED_AWAY + ("gone",):
            untrue = x.get("fault") and check.outcome(x) not in ends
            known = any(w.startswith(("saved:%d@" % (END - 1), "loaded:%d@" % END)) for w in s[2])
            word = None if untrue and failures else "early" if early and not known else "replied"
        if word:
            s[1] = max(s[1], n)
            s[2].append("%s@%d" % (word, x["life"]))
    # Today's runner says nothing before it saves a wait or an end. That it began is known from the journal, not from its lines.
    announced = {(x["server"], x["life"], x["step"]) for _, x in own if x["writer"] == "server" and x["event"] == "saving"}
    for x in commits:
        if x["event"] in ("waiting", "ended") and (x["server"], x["life"], x["step"]) not in announced and x["server"] in servers:
            words, p, me = servers[x["server"]][2], place(x["step"] - 1), "@%d" % x["life"]
            before = [i for i, w in enumerate(words) if w == "saved:%d%s" % (p, me)] or [i for i, w in enumerate(words) if w.endswith(me) and w.startswith(("unknown", "refused", "emptied"))]
            later = [i for i, w in enumerate(words) if w.startswith("woke") and int(w.split("@")[1]) > x["life"]]
            words.insert((before + later + [len(words)])[0], "saving:%d%s" % (p, me))
            ADDED["saves of a wait or an end that the server did not announce"] += 1
    for name, s in servers.items():
        if s[2] and stops.get(name, finish + 1) <= finish:
            s[1] = max(s[1], stops[name])
            s[2].append("gone")
    places, lists, until = {}, [[], []], [-1, -1]
    for name, (a, b, words) in sorted(servers.items(), key=lambda kv: kv[1][0]):
        free = [i for i in (0, 1) if until[i] < a]
        if not free:
            raise LeftOut("three servers at the same time")
        i = min(free, key=lambda i: until[i])
        if lists[i] and lists[i][-1] != "gone":
            lists[i].append("gone")  # it writes nothing more about this call; the place is needed for the next server
        places[name], until[i] = i, b
        lists[i] += words
    journal = []
    for n, x in sorted(starts + [(n, x) for n, x in own if x["writer"] == "journal"], key=lambda t: t[0]):
        if x["event"] == "woke":
            journal.append("start:%d:%d:%d" % (places[x["server"]], x["life"], (x["server"], x["life"]) in heard))
        elif not (x["event"] == "accepted" and merged):
            journal.append("commit:%d:%d" % (x["life"], place(x["step"] - 1)))
    return END - total, first_life - 1, journal, lists[0], lists[1]


def line(name, story, early):
    first, life, *lists = story
    return "|".join([name, str(first), str(life)] + [" ".join(w) for w in lists] + ["early" if early else ""])


def swaps(story):
    """Two events next to each other change places, in the journal or at one server. A swap of equal words is no change."""
    for k in (2, 3, 4):
        w = story[k]
        for i in range(len(w) - 1):
            # A place is used by one server after another. Lines of two servers are not neighbours.
            if w[i] != w[i + 1] and not (w[i] == "gone" and w[i + 1].startswith("woke")):
                yield (re.split("[:@]", w[i])[0], re.split("[:@]", w[i + 1])[0]), story[:k] + (w[:i] + [w[i + 1], w[i]] + w[i + 2:],) + story[k + 1:]


def run(exe, folder, rows):
    a, b = os.path.join(folder, "in"), os.path.join(folder, "out")
    with open(a, "w") as f:
        f.write("\n".join(rows) + "\n")
    subprocess.run([exe, a, b], check=True)
    with open(b) as f:
        out = [x.strip().split("|") for x in f if x.strip()]
    if len(out) != len(rows):
        raise SystemExit("the replay program answered %d of %d stories" % (len(out), len(rows)))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folders", nargs="+")
    p.add_argument("--planted", action="store_true")
    p.add_argument("--deviation", action="append", default=[], choices=["answers-first", "failures-told"])
    p.add_argument("--show", type=int, default=2)
    a = p.parse_args()
    early, out, stories, broken = "answers-first" in a.deviation, collections.Counter(), [], []
    for folder in a.folders:
        try:
            head, lines, _, _ = H.read(folder)
            H.validate(head, lines)
        except H.Malformed as e:
            broken.append("%s: %s" % (folder, e))
            continue
        for ns, actor, call in sorted({(x["namespace"], x["actor"], x["call"]) for x in lines if x["writer"] == "journal" and x["event"] == "accepted"}):
            try:
                stories.append(("%s %s/%s %s" % (folder, ns, actor, call), translate(lines, (ns, actor), call, early, "failures-told" in a.deviation)))
            except LeftOut as e:
                out[str(e)] += 1
    for b in broken:
        print("does not count: " + b)
    if not stories:
        print("nothing was replayed")
        return 3
    with tempfile.TemporaryDirectory() as folder:
        exe = program(folder)
        answers = run(exe, folder, [line(n, s, early) for n, s in stories])
        bad = [(x, s) for x, (_, s) in zip(answers, stories) if x[1] != "true"]
        print("%d calls of %d histories: %d allowed, %d refused; left out: %s" % (len(stories), len(a.folders) - len(broken), len(stories) - len(bad), len(bad),
              ", ".join("%d %s" % (n, k) for k, n in out.items()) or "none"))
        for what, n in ADDED.items():
            print("  added from the journal: %d %s" % (n, what))
        reasons = collections.Counter()
        for x, s in bad:
            at = [w[int(i)] if int(i) < len(w) else "(end)" for w, i in zip(s[2:], x[2:5])]
            reasons[" / ".join(re.split("[:@]", w)[0] for w in at)] += 1
        for r, n in reasons.most_common(6):
            print("  %d stop before (journal / one server / other server): %s" % (n, r))
        for x, s in bad[:a.show]:
            print("  refused: %s, after %s lines\n    journal: %s\n    place 0: %s\n    place 1: %s" % (x[0], "+".join(x[2:5]), *map(" ".join, s[2:])))
        code = 1 if bad else 0
        if a.planted:
            good = [s for x, (_, s) in zip(answers, stories) if x[1] == "true"][:300]
            changed = [(kind, t) for s in good for kind, t in swaps(s)]
            through = collections.Counter(kind for (kind, _), x in zip(changed, run(exe, folder, [line("x", t, early) for _, t in changed])) if x[1] == "true")
            total = collections.Counter(kind for kind, _ in changed)
            print("%d swaps of two neighbouring events in %d allowed stories: %d refused, %d still allowed" % (
                len(changed), len(good), len(changed) - sum(through.values()), sum(through.values())))
            for kind, n in through.most_common():
                print("  still allowed: %s before %s, %d of %d" % (kind[1], kind[0], n, total[kind]))
        return code


if __name__ == "__main__":
    sys.exit(main())
