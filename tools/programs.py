#!/usr/bin/env python3
"""Says which saved calls still need which program, and moves a program aside that nobody needs any more.

  programs.py count FILE [--names A,B] [--not C,D] [--pause MS]   asks every actor of the namespace, and writes the answers into FILE
  programs.py show FILE                                           prints FILE once more, and asks nobody
  programs.py remove PROGRAM FILE... [--although WORD]...         moves the program aside: servers do not find it any more
  programs.py back PROGRAM                                        moves it back
  programs.py delete PROGRAM FILE...                              deletes it, 30 days after it was moved aside and after another count

The servers have to run with FROZEN_ADMIN=1 and FROZEN_IMAGES. FROZEN_KEY, FROZEN_IMAGES, RIVET_ENDPOINT, RIVET_NAMESPACE and RIVET_TOKEN are
read from the environment, as the server reads them. docs/saved-calls.md says why it is done like this.

count starts every actor that sleeps, one after the other, with --pause (200) milliseconds between them. Stopped, it goes on with the same FILE. An
actor that did not answer is asked again by the next run; until then nothing is known of the programs that it needs. --names: kinds of actor
that no server serves any more. --not: kinds of actor that are not of this server; they are not asked.
remove only does it if every actor has answered, no call needs the program, and no server has run it since ten minutes before the count began. A mistake
only makes a call wait: `back` is all it needs. The words for --although are `no_note`, for a program whose servers left no note in the
folder because they were older than this tool or ran without FROZEN_ADMIN, and `crashed`, if only kept rows of crashed calls need it.
Exits with 1 if something is not known or was not done."""
import argparse, fcntl, http.client, json, os, re, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import saved
from saved import Wrong, plain, when

ID, SPACE, S = re.compile("[0-9a-f]{16}"), re.compile("[a-z0-9-]{1,63}"), 10**9
QUIET = 600 * S      # a server says every minute that its program runs. After so long without that it has ended
FRESH = 7 * 86400 * S  # an older count is made again
WAIT = 30 * 86400 * S  # between moving aside and deleting
WATCHER = "_frozen_watcher"  # an actor of the servers' own (calls/watching.h): it has no saved calls


class Store:
    """The folder of the images. All times are the folder's, because servers and this tool can have different clocks."""
    def __init__(self, folder):
        if not folder or not os.path.isdir(folder): raise Wrong("FROZEN_IMAGES names no folder")
        self.folder = folder

    def now(self):
        with tempfile.NamedTemporaryFile(dir=self.folder, prefix=".now-") as f: return os.fstat(f.fileno()).st_mtime_ns

    def path(self, name): return f"{self.folder}/{name}"
    def images(self): return {n[:16]: os.stat(self.path(n)).st_size for n in os.listdir(self.folder) if ID.fullmatch(n[:16]) and n[16:] == ".image"}

    def aside(self):
        """Program: (the name of its file, when it was moved)."""
        found = [(m[1], n, int(m[2]) * S) for n in os.listdir(self.folder) if (m := re.fullmatch(r"([0-9a-f]{16})\.image\.aside-([0-9]{1,11})", n))]
        return {p: (n, t) for p, n, t in sorted(found, key=lambda x: x[2])}

    def notes(self):
        """Program: {namespace: (when a server last said that it runs, the names of its actors)}."""
        out = {}
        for n in os.listdir(self.folder):
            m = re.fullmatch(r"([0-9a-f]{16})\.([a-z0-9-]{1,63})\.names", n)
            if not m: continue
            try:
                with open(self.path(n), encoding="utf-8", errors="replace") as f: out.setdefault(m[1], {})[m[2]] = (os.fstat(f.fileno()).st_mtime_ns, f.read(1 << 20).split("\n")[:-1])
            except FileNotFoundError: raise Wrong("the folder has just changed: once more")
        return out


class Rivet:
    """The engine's list of actors (GET /actors). It has those that sleep too, and starts none."""
    def __init__(self, env):
        a = saved.Actor(env, id="nobody"); self.env, self.space, self.base, self.token = env, a.space, a.base, a.token

    def get(self, path, **query):
        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_): return None  # the token goes to the endpoint only
        r = urllib.request.Request(f"{self.base}{path}?" + urllib.parse.urlencode(dict(query, namespace=self.space)), headers={"authorization": "Bearer " + self.token} if self.token else {})
        try:
            with urllib.request.build_opener(Stay).open(r, timeout=60) as f: b = f.read(saved.MOST_REPLY * 8 + 1)
            out = json.loads(b)
        except urllib.error.HTTPError as e: raise Wrong(f"Rivet does not list the actors: status {e.code}")
        except (urllib.error.URLError, OSError) as e: raise Wrong(f"Rivet did not answer: {plain(str(getattr(e, 'reason', e)))}")
        except (ValueError, http.client.HTTPException): raise Wrong("Rivet's list cannot be read")
        if not isinstance(out, dict): raise Wrong("Rivet's list cannot be read")
        return out

    def names(self):
        """Only the kinds that a server serves right now (engine, api-public-shim/src/routes.rs, actor_names)."""
        n = self.get("/actors/names").get("names")
        if not isinstance(n, dict): raise Wrong("Rivet's list of names cannot be read")
        return set(n)

    def actors(self, name):
        """ID: when it was created, of all actors of this kind."""
        out, cursor = {}, None
        while True:
            page = self.get("/actors", name=name, limit=100, **({"cursor": cursor} if cursor else {})); rows, then = page.get("actors"), (page.get("pagination") or {}).get("cursor")
            if not isinstance(rows, list): raise Wrong("Rivet's list cannot be read")
            for r in rows:
                i, t = (r.get("actor_id"), r.get("create_ts")) if isinstance(r, dict) else (None, None)
                if not isinstance(i, str) or not re.fullmatch("[0-9A-Za-z_-]{1,128}", i) or not isinstance(t, int): raise Wrong("Rivet's list cannot be read")
                out[i] = t * 10**6
            if then is None: return out
            if not isinstance(then, str) or then == cursor: raise Wrong("the pages of Rivet's list do not go on")
            cursor = then

    def gone(self, actor): return self.get("/actors", actor_id=actor).get("actors") == []

    def ask(self, actor):
        out = saved.Actor(self.env, id=actor).ask("_programs", [1]); own, needs = out.get("own"), out.get("needs")
        good = isinstance(own, str) and ID.fullmatch(own) and isinstance(needs, list) and all(isinstance(n, dict) and n.get("kind") in ("call", "numbered", "planned", "crashed") and isinstance(n.get("calls"), int)
               and isinstance(n.get("program"), str) and (not n["program"] or ID.fullmatch(n["program"])) and isinstance(n.get("copied"), bool) and all(n.get(k) is None or isinstance(n[k], int) for k in ("oldest", "due", "dated")) for n in needs)
        if not good: raise Wrong("the reply is no answer to this")
        return out


class Count:
    """What a file holds: a line of JSON for each thing that happened. A line that is cut off, because the tool was stopped, did not happen."""
    def __init__(self, path):
        self.path, self.answers, self.failed, self.names, self.skip, self.began, self.space, self.done = path, {}, {}, set(), set(), 0, None, 0
        try: text = open(path, "rb").read()
        except FileNotFoundError: return
        self.whole = text.rfind(b"\n") + 1
        for line in text[:self.whole].splitlines():
            try: self.take(json.loads(line))
            except (ValueError, KeyError, TypeError, AttributeError): raise Wrong(f"{path} is no count, or damaged")
        if self.whole and not self.began: raise Wrong(f"{path} is no count, or damaged")

    @classmethod
    def read(cls, path):
        c = cls(path)
        if not c.began: raise Wrong(f"there is no count in {path}")
        return c

    def take(self, x):
        if "began" in x: self.began, self.space = int(x["began"]), str(x["namespace"])
        if "names" in x: self.names |= set(x["names"]); self.skip |= set(x["not"])
        if "actor" in x:
            self.failed.pop(x["actor"], None)
            if "answer" in x: self.answers[x["actor"]] = x["answer"]
            else: self.failed[x["actor"]] = x["error"]
        self.done = int(x["done"]) if "done" in x else 0  # whatever comes after the end belongs to the next run

    def lock(self):
        self.file = open(self.path, "ab")
        try: fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: raise Wrong(f"another run is at work on {self.path}")
        self.file.truncate(getattr(self, "whole", 0))

    def unlock(self): fcntl.flock(self.file, fcntl.LOCK_UN); self.file.close()  # closing alone is not enough: a process that was just started may still hold it

    def add(self, **x): self.take(x); self.file.write(json.dumps(x).encode() + b"\n"); self.file.flush()

    def complete(self): return bool(self.done and not self.failed)

    def owns(self): return {a["own"] for a in self.answers.values()}

    def needs(self):
        """Program: what needs it. The program "" is one that could not be read: it may be any."""
        out = {}
        for actor, a in self.answers.items():
            for n in a["needs"]:
                if n["copied"] or n["kind"] == "planned": continue  # it never goes on in this actor; or it starts in whatever program is there then
                p = out.setdefault(n["program"], dict(calls=0, actors=set(), oldest=None, undated=0, due=None, crashed=0))
                if n["kind"] == "crashed": p["crashed"] += n["calls"]; continue
                p["calls"] += n["calls"]; p["actors"].add(actor); p["undated"] += n["calls"] - (n["dated"] or 0)
                if n["oldest"]: p["oldest"] = min(p["oldest"] or n["oldest"], n["oldest"])
                if n["due"]: p["due"] = max(p["due"] or 0, n["due"])
        return out


def count(env, store, path, names, skip, pause):
    rivet = Rivet(env); c = Count(path); c.lock()
    try: return fill(c, rivet, store, path, names, skip, pause)
    finally: c.unlock()


def fill(c, rivet, store, path, names, skip, pause):
    if not c.began: c.add(began=store.now(), namespace=rivet.space)
    if c.space != rivet.space: raise Wrong(f"{path} is a count of the namespace {plain(c.space)}")
    known = rivet.names() | {n for spaces in store.notes().values() if rivet.space in spaces for n in spaces[rivet.space][1]} | set(names) | c.names
    c.add(names=sorted(known - {WATCHER}), **{"not": sorted(skip)}); seen = set(c.answers); n = 0
    for turn in range(100):
        listed = {i: (name, t) for name in sorted(c.names - c.skip) for i, t in rivet.actors(name).items()}
        # A list is read at many moments, so whoever is in none before is asked too, until there is nobody. Those that were made since the
        # count began need no program that has not run since then: after three turns nobody runs after them.
        todo = [i for i in listed if i not in seen and (turn < 3 or listed[i][1] < c.began + QUIET)]
        if not todo: break
        for i in todo:
            seen.add(i); n += 1
            try: c.add(actor=i, name=listed[i][0], answer=rivet.ask(i))
            except (Wrong, http.client.HTTPException) as e: c.add(actor=i, name=listed[i][0], error=str(e)[:300])
            if n % 100 == 0: print(f"{n} asked, {len(c.failed)} of them did not answer", flush=True)
            time.sleep(pause / 1000)
    else: raise Wrong("there are always new actors: the count does not end")
    for i in [i for i in c.failed if i not in listed and rivet.gone(i)]: c.add(actor=i, answer=dict(own="0" * 16, needs=[]))  # and so is its database
    if not c.failed: c.add(done=store.now())
    return c


def table(c, store):
    needs, images, notes, aside, now = c.needs(), store.images(), store.notes(), store.aside(), store.now(); full = c.complete()
    print(f"Namespace {plain(c.space)}, counted from {when(c.began)} on: {len(c.answers)} actors answered, {len(c.failed)} did not. Times are UTC.")
    print("Kinds of actor: " + ", ".join(plain(n) for n in sorted(c.names - c.skip)) + ". A kind that is missing here was not counted: --names.")
    for p in sorted(set(images) | set(needs) - {""}, key=lambda p: (p in images, p)):
        x = needs.get(p, dict(calls=0, actors=(), oldest=None, undated=0, due=None, crashed=0)); note = notes.get(p, {})
        runs = max((t for t, _ in note.values()), default=0); state = "runs" if runs > now - QUIET else "ran during the count" if p in c.owns() else f"last ran {when(runs)}" if runs else "no server has said that it ran it"
        print(f"{p}  {state}" if p in images else f"{p}  NOT IN THE FOLDER: its calls wait" + (f". `programs.py back {p}` brings it back" if p in aside else ""))
        if x["calls"]: print(f"    {x['calls']} saved call{'s' * (x['calls'] != 1)} in {len(x['actors'])} actor{'s' * (len(x['actors']) != 1)}{'' if full else ', or more'}; the oldest started {when(x['oldest'])}; the last is due {when(x['due']) if not x['undated'] else 'not known'}")
        else: print("    no saved call needs it" if full else "    not known: no actor that has answered needs it")
        if x["crashed"]: print(f"    {x['crashed']} kept row{'s' * (x['crashed'] != 1)} of crashed calls can only be read with it")
    if "" in needs: print(f"{needs['']['calls'] + needs['']['crashed']} rows are of a form that the servers do not know. They may need any program, so none can be removed. `saved.py list` shows them.")
    for i, why in list(c.failed.items())[:20]: print(f"did not answer: {i}: {plain(why)}")
    if len(c.failed) > 20: print(f"and {len(c.failed) - 20} more")
    if not full: print("THE COUNT IS NOT COMPLETE. The same command goes on with it.")


def objections(program, counts, store, although=(), rivet=None):
    """Why this program may not go, each with its word if somebody can answer for it."""
    out = []; now = store.now(); notes = store.notes(); mine = notes.get(program, {}); by = {}
    for c in counts:
        where = f"namespace {plain(c.space)}: "
        if c.space in by: raise Wrong(f"two counts of the namespace {plain(c.space)}")
        by[c.space] = c; needs = c.needs(); x = needs.get(program)
        if not c.complete(): out.append((where + f"the count is not complete, {len(c.failed)} actors did not answer", ""))
        if now - c.began > FRESH: out.append((where + "the count is older than 7 days", ""))
        if x and x["calls"]: out.append((where + f"{x['calls']} saved calls need it", ""))
        if x and x["crashed"]: out.append((where + f"{x['crashed']} kept rows of crashed calls can only be read with it", "crashed"))
        if "" in needs: out.append((where + "there are rows that may need any program", ""))
        if program in c.owns(): out.append((where + "a server that answered runs it", ""))
        if c.skip: out += [(where + f"a server of this program has actors {plain(n)}, and --not left them out", "") for n in sorted(c.skip & set(mine.get(c.space, (0, []))[1]))]
    for space, (at, names) in mine.items():
        if space not in by: out.append((f"it has run in the namespace {space}, which is not counted", "")); continue
        if at > by[space].began - QUIET: out.append((f"namespace {space}: a server has run it at {when(at)}, which is not ten minutes before the count began", ""))
        out += [(f"namespace {space}: its actors {plain(n)} are not counted", "") for n in names if n not in by[space].names]
    if not mine:
        out.append(("no server has left a note that it ran it, so nobody knows in which namespaces it did, with which actors, or whether one still does", "no_note"))
        out += [(f"namespace {s}: servers of this folder run there, and it is not counted", "") for s in sorted({s for x in notes.values() for s in x} - set(by))]
    if rivet and rivet.space in by: # actors that no list had before
        c = by[rivet.space]; new = [i for n in sorted(c.names - c.skip) for i, t in rivet.actors(n).items() if i not in c.answers and i not in c.failed and (not mine or t < c.began + QUIET)]
        if new: out.append((f"namespace {plain(c.space)}: {len(new)} actors are not counted yet: count once more", ""))
    return [(why, word) for why, word in out if not word or word not in although]


def refused(program, why):
    print(f"{program} stays where it is:")
    for text, word in why: print(f"    {text}" + (f"  [--although {word}]" if word else ""))
    return 1


def remove(env, store, program, files, although):
    if program not in store.images(): raise Wrong(f"{program} is not in the folder")
    counts = [Count.read(f) for f in files]; rivet = Rivet(env); why = objections(program, counts, store, although, rivet)
    if why: return refused(program, why)
    image = store.path(program + ".image"); to = f"{image}.aside-{store.now() // S}"
    try: os.rename(image, to)
    except FileNotFoundError: raise Wrong(f"{program} has just been moved by somebody else")
    # A server of it that starts now leaves its note first and then looks for its image (runner/images.c).
    try: why = objections(program, counts, store, although)
    except BaseException: os.rename(to, image); raise
    if why: os.rename(to, image); return refused(program, why)
    print(f"{program} is moved aside, to {to}\nServers that have it in memory keep it until they end. If a call waits for it after all: programs.py back {program}\nIt is deleted by nobody but `programs.py delete`, from {when(store.now() + WAIT)} on.")
    return 0


def back(store, program):
    aside = store.aside().get(program); there = program in store.images()
    if not aside: raise Wrong(f"{program} is " + ("in its place already" if there else "not here: nobody has moved it aside, or it is deleted"))
    os.rename(store.path(aside[0]), store.path(program + ".image"))  # over another copy of the same bytes, if a server has put its own back
    print(f"{program} is back. Calls that wait for it go on when their actor is woken: by its repeating job, or by whoever calls it."); return 0


def delete(store, program, files, although):
    aside = store.aside().get(program); counts = [Count.read(f) for f in files]
    if not aside: raise Wrong(f"{program} is not moved aside: only that can be deleted")
    why = objections(program, counts, store, although); left = aside[1] + WAIT - store.now()
    if left > 0: why.append((f"it was moved aside at {when(aside[1])}, and can go from {when(aside[1] + WAIT)} on", ""))
    if any(c.began < aside[1] for c in counts): why.append(("a count began before it was moved aside: count once more", ""))
    if why: return refused(program, why)
    os.remove(store.path(aside[0])); print(f"{program} is deleted."); return 0


def main(argv, env=os.environ):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); s = p.add_subparsers(dest="what", required=True)
    for what in ("count", "show", "remove", "back", "delete"):
        c = s.add_parser(what)
        if what in ("remove", "back", "delete"): c.add_argument("program")
        if what in ("count", "show"): c.add_argument("file")
        if what in ("remove", "delete"): c.add_argument("file", nargs="+"); c.add_argument("--although", action="append", default=[], choices=["no_note", "crashed"])
        if what == "count": c.add_argument("--names", default=""); c.add_argument("--not", default="", dest="skip"); c.add_argument("--pause", type=int, default=200)
    o = p.parse_args(argv); words = lambda s: {w for w in s.split(",") if w}
    try:
        store = Store(env.get("FROZEN_IMAGES"))
        if o.what in ("remove", "back", "delete") and not ID.fullmatch(o.program): raise Wrong("PROGRAM has to be the 16 letters that `show` prints")
        if o.what == "count": c = count(env, store, o.file, words(o.names), words(o.skip), max(o.pause, 0)); table(c, store); return not c.complete()
        if o.what == "show":
            c = Count.read(o.file); table(c, store); return not c.complete()
        if o.what == "remove": return remove(env, store, o.program, o.file, o.although)
        if o.what == "back": return back(store, o.program)
        return delete(store, o.program, o.file, o.although)
    except (Wrong, OSError) as e:
        print(f"programs.py: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
