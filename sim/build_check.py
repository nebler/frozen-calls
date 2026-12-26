#!/usr/bin/env python3
"""Builds the servers against the stand-ins for Rivet, as the tests need them. Two parts of the gate.

usage: build_check.py calls|everypoint
  calls        calls/build.sh: the server against tests/calls/standin.c
  everypoint   the server against tests/everypoint/rivet.c, once more with the address checker, the tests of rows, steps and the queue, and
               three images. On a Mac that is tests/everypoint/build.sh, on Linux tools/server/everypoint.sh, which builds the same.
It works in a fresh copy of the sources, so a binary that is there afterwards was built in this run, and the build/ of the checkout stays as
it is. Then it takes one declaration out of the copy: the same build must fail, and name it.

Needs Rivet's C header, at one of the places of HEADERS: `tools/server/header.sh` puts it there (one download of one public file, checked),
and setup.sh does too. The gate itself downloads nothing.
"""
import glob
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADERS = "build/rivet/rivetkit-blood/rivet/native/rivetkit.h", "build/include/rivetkit.h"
SOURCES = "runner", "calls", "tests", "tools", "setup.sh"
TOOLS = ["everypoint", "everypoint-checked", "rowtest", "steptest", "queuetest"]
MADE = {"calls": ["build/bin/calls"], "everypoint": ["build/bin/" + x for x in TOOLS] + ["build/images/%s.elf" % x for x in ("probe", "probe-b", "probe-c")]}
# A declaration that both servers need: (file, its line). On a Mac the system's own SQLite header is taken, so there it is one of ours.
PLANT = {"Linux": ("tools/server/include/sqlite3.h", "sqlite3_total_changes"), "Darwin": ("calls/calls.h", "calls_open")}


def missing(name, root=ROOT, system=None, machine=None, which=shutil.which):
    """Why this cannot be built here, or None."""
    system, machine = system or platform.system(), machine or platform.machine()
    if system not in PLANT or machine not in ("arm64", "aarch64"):
        return "the servers are built on macOS and Linux for ARM64 only, not on %s %s" % (system, machine)
    need = {"calls": ["clang"], "everypoint": ["clang", "ld.lld"] + (["zig"] if system == "Darwin" else ["gcc", "nm", "shasum"])}[name] + (["codesign"] if system == "Darwin" else [])
    lacks = [x for x in need if not which(x)]
    if lacks:
        return "not installed: " + ", ".join(lacks)
    if system == "Linux" and not glob.glob("/usr/lib/*/libsqlite3.so*"):
        return "SQLite's library is not installed"
    if not any(os.path.exists(os.path.join(root, h)) for h in HEADERS):
        return "no build/include/rivetkit.h (Rivet's C header): run tools/server/header.sh once"


def build(name, copy):
    """Runs the build in the copy: (it ended well, what it said)"""
    os.makedirs(copy + "/tmp", exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("OUT", "SRC", "STANDIN", "CC", "KIT", "RIVET", "RIVET_H", "LAB", "JOURNAL", "SHIM", "OPT", "HEAP", "FRAME_PROGRAM", "ORDER_PROGRAM")}
    env.update(TMPDIR=copy + "/tmp", KIT="build/include")
    command = ["calls/build.sh"]
    if name == "everypoint" and platform.system() == "Darwin":
        command = ["tests/everypoint/build.sh"]
    elif name == "everypoint":  # it wants a library from Blood for the image `waiter`. Here a test actor stands in for it; that image is not judged
        command = ["sh", "-c", "clang --target=aarch64-none-elf -O2 -ffreestanding -fno-stack-protector -w -DBUILD=1 -c tests/everypoint/guest.c -o tmp/actor.o && exec tools/server/everypoint.sh tmp/actor.o"]
    p = subprocess.run(command, cwd=copy, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    return p.returncode == 0, p.stdout


def absent(name, copy):
    good = lambda f: os.path.isfile(f) and os.path.getsize(f) and os.access(f, os.X_OK)
    return [f for f in MADE[name] if not good(os.path.join(copy, f))]


def check(name, root=ROOT, say=print):
    """What is wrong, or None."""
    with tempfile.TemporaryDirectory(prefix="build-") as copy:
        for s in SOURCES:
            a = os.path.join(root, s)
            if os.path.isdir(a):
                shutil.copytree(a, os.path.join(copy, s), symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            elif os.path.exists(a):
                shutil.copy(a, copy)
        os.makedirs(copy + "/build/include")
        shutil.copy(next(h for h in (os.path.join(root, h) for h in HEADERS) if os.path.exists(h)), copy + "/build/include/rivetkit.h")
        if subprocess.run(["tools/server/header.sh"], cwd=copy, stdout=sys.stderr).returncode:
            return "rivetkit.h in this checkout is not the file that tools/server/header.sh expects"
        good, text = build(name, copy)
        say(text)
        if not good:
            error = re.search(r"^\S*?([^/\s]+:\d+):.*?error: ([^;\n]*)", text, re.M)  # the line of the gate shows it
            return "%s: %s" % error.groups() if error else "the build failed"
        if absent(name, copy):
            return "the build ended well, but did not make " + ", ".join(absent(name, copy))
        shutil.rmtree(copy + "/build/bin")
        file, word = PLANT[platform.system()]
        with open(os.path.join(copy, file)) as f:
            lines = f.readlines()
        kept = [x for x in lines if not re.search(r"^\w+ %s\(.*\);" % word, x)]
        if len(kept) != len(lines) - 1:
            return "nothing planted: %s has no line of its own for %s" % (file, word)
        with open(os.path.join(copy, file), "w") as f:
            f.writelines(kept)
        good, text = build(name, copy)
        if good or word not in text:
            return "without the declaration of %s it %s" % (word, "is built all the same" if good else "fails for another reason: " + text[-300:])


if __name__ == "__main__":
    if sys.argv[1:] not in (["calls"], ["everypoint"]):
        sys.exit(__doc__)
    name = sys.argv[1]
    if missing(name):
        sys.exit("cannot be built here: " + missing(name))
    wrong = check(name)
    print("NOT BUILT: " + wrong if wrong else "%d files built in this run; without one declaration the build fails" % len(MADE[name]))
    sys.exit(bool(wrong))
