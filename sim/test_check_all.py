#!/usr/bin/env python3
"""The gate must be red for every way in which a part can go wrong, also for the quiet ones."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

import build_check
from check_all import PY, ROOT, Part, gate_proof, no_limit, parts, run_all


def python(code):
    return PY, "-c", code


class Gate(unittest.TestCase):
    def gate(self, *todo):
        lines = []
        with tempfile.TemporaryDirectory() as logs:
            self.word = run_all(todo, 2, logs, lines.append, lambda: "about this run")
        self.assertTrue(lines[-1].startswith(self.word + ": "), "the verdict is not the last line")
        return self.word == "GREEN", "\n".join(lines)

    fine = Part("fine", 20, "3 checked", *python("print('3 checked')"))

    def test_green(self):
        good, text = self.gate(self.fine)
        self.assertTrue(good, text)

    def test_a_failed_part(self):
        good, text = self.gate(self.fine, Part("bad", 20, "3 checked", *python("print('3 checked'); raise SystemExit(1)")))
        self.assertFalse(good, text)
        self.assertRegex(text, "FAILED +bad")

    def test_a_part_that_did_nothing(self):
        good, text = self.gate(self.fine, Part("idle", 20, "[1-9] checked", *python("print('0 checked')")))
        self.assertFalse(good, text)
        self.assertIn("nothing shows", text)

    def test_a_part_with_a_row_too_few(self):
        rows = python("print('| 0 | 0 | x\\n' * 26 + '| 0 | 1 | x\\n')")
        self.assertFalse(self.gate(Part("rows", 20, (r"^\| 0 \| 0 .*$", 27), *rows))[0])
        self.assertTrue(self.gate(Part("rows", 20, (r"^\| 0 \| 0 .*$", 26), *rows))[0])

    def test_a_part_that_hangs_ends_with_its_children(self):
        with tempfile.TemporaryDirectory() as d:
            mark = os.path.join(d, "alive")
            child = "import time\nwhile True:\n open(%r, 'a').write('x'); time.sleep(.05)" % mark
            good, text = self.gate(self.fine, Part("hangs", 1.5, "x", *python("import subprocess, sys; subprocess.run([sys.executable, '-c', %r])" % child)))
            self.assertFalse(good, text)
            self.assertIn("did not end", text)
            size = os.path.getsize(mark)
            time.sleep(0.4)
            self.assertEqual(size, os.path.getsize(mark), "the child of the part still runs")

    @unittest.skipIf(no_limit(), no_limit())
    def test_a_part_that_takes_all_the_memory_fails_as_that_part(self):
        good, text = self.gate(self.fine, Part("greedy", 20, "x", *python("x = []\nwhile True: x.append('x' * 10**7)")))
        self.assertFalse(good, text)
        self.assertRegex(text, "FAILED +greedy .*exit 1")

    def test_a_gate_that_is_stopped_names_the_part(self):
        os.makedirs(os.path.join(ROOT, "model", ".blood"), exist_ok=True)
        used = tempfile.mkdtemp(prefix="in-use-", dir=os.path.join(ROOT, "model", ".blood"))
        self.addCleanup(os.rmdir, used)
        code = "import sys; sys.path.insert(0, %r)\nfrom check_all import *\nstop_when_told()\nown_folder()\nprint(MADE[0], flush=True)\nrun_all([Part('slow', 60, 'x', 'sleep', '60'), Part('later', 60, 'x', 'sleep', '60')], 1, sys.argv[1])"
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.Popen([sys.executable, "-c", code % os.path.dirname(os.path.abspath(__file__)), d], stdout=subprocess.PIPE, text=True)
            text = p.stdout.readline()  # from here on it listens
            while not os.path.exists(os.path.join(d, "slow.log")):
                time.sleep(0.05)
            time.sleep(0.3)
            p.terminate()
            p.terminate()
            text += p.communicate(timeout=45)[0]  # it takes less than a second; a busy machine took more than 20
        self.assertEqual(p.returncode, 1)
        self.assertRegex(text, "FAILED +slow .*still ran")
        self.assertRegex(text, "RED: .*Not run: later")
        self.assertRegex(text.splitlines()[0], "/gate-")
        self.assertFalse(os.path.exists(text.splitlines()[0]), "the stopped gate left its files behind")
        self.assertTrue(os.path.isdir(used), "the stopped gate removed the store of another run")

    def test_a_quiet_story_among_new_ones(self):
        """In this one no machine happens to stop during a call. That is no fault, but only the parts with new seeds may let it pass."""
        run = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "run.py"), "leaving", "--first", "739975887", "--seeds", "2", "--jobs", "1"]
        strict, new = [subprocess.run(run + more, capture_output=True, text=True) for more in ([], ["--quiet", "1"])]
        self.assertIn("1 pass, 0 broken, 1 do not count;", strict.stdout)
        self.assertIn("1 pass, 0 broken, 0 do not count, 1 too quiet;", new.stdout)
        self.assertEqual((strict.returncode, new.returncode), (3, 0))

    def test_only_the_named_test_may_be_skipped(self):
        """What the test of the gate itself prints where memory has no limit (macOS), and where it has one."""
        def prints(*reasons):
            code = "import unittest\nclass T(unittest.TestCase):\n def test_fine(self): pass\n" + "".join(
                " @unittest.skip(%r)\n def test_%d(self): pass\n" % (r, i) for i, r in enumerate(reasons)) + "unittest.main(verbosity=2)"
            return python(code)

        why = "memory has no limit (`ulimit -v`) here"
        for limited, skipped, good in ((why, [why], True), (why, ["another"], False), (why, [why, "another"], False), (why, [], False),
                                       (None, [], True), (None, [why], False), (None, ["another"], False)):
            self.assertEqual(self.gate(Part("itself", 20, gate_proof(limited), *prints(*skipped)))[0], good, (limited, skipped))

    def test_a_model_is_timed_with_and_without_gnu_time(self):
        """macOS has a `time` without -f. The result of the model must come through in both cases."""
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(home + "/.blood/bin")
            fake = home + "/.blood/bin/blood"
            for code in (0, 3):
                with open(fake, "w") as f:
                    f.write("#!/bin/sh\necho executed=1\nexit %d\n" % code)
                os.chmod(fake, 0o755)
                for plain in ("", "1"):
                    r = subprocess.run([os.path.join(ROOT, "model", "run.sh"), "--part", "timed:x y"], capture_output=True, text=True, env=dict(os.environ, HOME=home, PLAIN_TIME=plain))
                    self.assertEqual(r.returncode, code, r.stderr)
                    self.assertIn("executed=1", r.stdout)
                    self.assertRegex(r.stderr, r"(?m)^timed x y: [\d.]+s wall,")

    def test_a_command_that_is_not_there(self):
        good, text = self.gate(self.fine, Part("missing", 20, "x", "/no/such/program"))
        self.assertFalse(good, text)

    def test_a_skipped_part_is_not_green(self):
        self.gate(self.fine, Part("mac", 20, "x", *python(""), needs=lambda: "needs a Mac"))
        self.assertEqual(self.word, "NOT COMPLETE")
        _, text = self.gate(self.fine, Part("mac", 20, "x", *python(""), needs=lambda: "needs a Mac"))
        self.assertRegex(text, "SKIPPED +mac .*needs a Mac")
        self.assertRegex(text.splitlines()[-1], r"^NOT COMPLETE: 1 of 2 parts passed, .* 1 skipped \(mac\)$")
        self.assertNotIn("GREEN", text)

    def test_only_skipped_is_not_green(self):
        self.assertFalse(self.gate(Part("mac", 20, "x", *python(""), needs=lambda: "needs a Mac"))[0])

    def test_a_failure_counts_more_than_a_skipped_part(self):
        self.gate(Part("mac", 20, "x", *python(""), needs=lambda: "needs a Mac"), Part("bad", 20, "x", *python("raise SystemExit(1)")))
        self.assertEqual(self.word, "RED")

    def test_a_useless_setting_stops_the_gate(self):
        gate = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check_all.py")
        with tempfile.TemporaryDirectory() as empty:
            for value, words in (("1", "not a folder"), (empty, "a folder without package.blood")):
                r = subprocess.run([sys.executable, gate, "history-checker"], capture_output=True, text=True, env=dict(os.environ, BLOOD_VERIFY=value))
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertRegex(r.stdout, "^NOT RUN: BLOOD_VERIFY is set to .*" + words)

    def test_a_server_that_cannot_be_built_here_is_skipped_with_the_reason(self):
        with tempfile.TemporaryDirectory() as d:
            why = lambda name="calls", has=lambda x: x, **k: build_check.missing(name, d, k.get("system", "Linux"), k.get("machine", "aarch64"), has)
            self.assertIn("not installed: clang", why(has=lambda x: None if x == "clang" else x))
            self.assertIn("not installed: zig", why("everypoint", lambda x: None if x == "zig" else x, system="Darwin", machine="arm64"))
            self.assertIn("ARM64 only", why(machine="x86_64"))
            self.assertIn("header.sh", why(system="Darwin", machine="arm64"))
            os.makedirs(d + "/build/include")
            open(d + "/build/include/rivetkit.h", "w").close()
            self.assertIsNone(why(system="Darwin", machine="arm64"))

    def test_an_old_binary_is_no_build(self):
        """A build that ends well and makes nothing, in a checkout where the server of last week still stands."""
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("calls/build.sh", "#!/bin/sh\necho built\n"), ("tools/server/header.sh", "#!/bin/sh\n"), ("build/bin/calls", "old"), ("build/include/rivetkit.h", "")):
                os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
                os.chmod(os.path.join(d, name), 0o755)
            self.assertEqual(build_check.check("calls", d, lambda _: None), "the build ended well, but did not make build/bin/calls")

    def test_every_kind_of_check_is_a_part(self):
        for full in (False, True):
            names = [p.name for p in parts(full)]
            self.assertEqual(len(names), len(set(names)))
            for kind in ("history-checker", "sim-leaving", "planted-0", "planted-1", "model-handover-planted", "pipe-to-calls-c", "build-calls", "build-everypoint"):
                self.assertIn(kind, names)
            for model in os.listdir(os.path.join(ROOT, "model")):
                if os.path.exists(os.path.join(ROOT, "model", model, model + "_tests.blood")):
                    found = {n for n in names if n.startswith("model-" + model)}
                    self.assertTrue("model-" + model in found or {"model-%s-%s" % (model, x) for x in ("proof", "planted")} <= found
                                    or model == "handover" and len(found) >= 2 or model == "first" and not full, (model, found))
        self.assertIn("model-handover-only-our-life", names)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1], verbosity=2)  # so that a skipped test tells its reason
