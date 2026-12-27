#!/usr/bin/env python3
"""The proof at the end of the demo has to notice every way in which a run can be wrong. No server, no computers: about a second."""
import struct, unittest

import picture
from picture import POINT, SAYS, START, WHY

SIDE = 200


class Proof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planned = picture.mistakes(SIDE)
        cls.control = [n * 7 % 501 for n in range(SIDE * SIDE)]  # which numbers does not matter here

    def run_of(self, processes=4):
        """What a run without a mistake leaves."""
        self.why, files, rows = list(SAYS.values()), [], []
        for i in range(processes):
            places = range(i, SIDE * SIDE, processes)
            points = b"".join(POINT.pack(n, self.planned[n], bool(self.planned[n]), 0 if self.planned[n] else self.control[n]) for n in places)
            looked = sum(1 for n in places if self.planned[n])
            good = [n for n in places if not self.planned[n]]
            files.append(bytearray(struct.pack("<10Q", len(places), 10**9, 2 * 10**9, len(places), 1, 1, len(places), looked, 0, len(good)) + b"".join(w.encode().ljust(WHY, b"\0") for w in self.why).ljust(16 * WHY, b"\0") + points))
            rows.append(bytearray(b"".join(struct.pack("<II", n, self.control[n]) for n in good)))
        return files, rows

    def judge(self, files, rows): return picture.prove(SIDE, self.planned, self.control, files, rows)

    def at(self, marked):
        """Where the first point of process 0 lies that is marked, or not."""
        return START + next(i for i in range(SIDE * SIDE // 4) if bool(self.planned[i * 4]) == marked) * POINT.size

    def test_a_right_run(self):
        wrong, r = self.judge(*self.run_of())
        self.assertEqual(wrong, [])
        self.assertEqual((r["divided"], r["stopped"], r["no_memory"]), tuple(self.planned.count(k) for k in (1, 2, 3)))
        self.assertEqual(r["right"] + r["divided"] + r["stopped"] + r["no_memory"], SIDE * SIDE)
        self.assertTrue(all((r["divided"], r["stopped"], r["no_memory"])))

    def test_every_mistake_is_noticed(self):
        def number(k, by): return lambda f, r: struct.pack_into("<Q", f[0], k * 8, struct.unpack_from("<Q", f[0], k * 8)[0] + by)
        def steps(f, r): f[0][self.at(False) + 6] ^= 1
        def twice(f, r): f[0][START:START + 4] = f[0][START + POINT.size:START + POINT.size + 4]
        def fails(f, r): f[0][self.at(False) + 4] = 1
        def lives(f, r): f[0][self.at(True) + 4] = 0
        def other(f, r): f[0][self.at(True) + 4] = f[0][self.at(True) + 4] % 3 + 1
        def unknown(f, r): f[0][80 + 3 * WHY:80 + 3 * WHY + 5] = b"other"; f[0][self.at(True) + 4] = 4
        def outside(f, r): struct.pack_into("<I", f[0], START, SIDE * SIDE)
        def no_row(f, r): del r[0][:8]
        def other_row(f, r): r[0][4] ^= 1
        def double_row(f, r): r[0].extend(r[0][:8])
        planted = {
            "one point has other steps": (steps, "wrong steps"), "a point is answered twice and another never": (twice, "no answer"),
            "a good point failed": (fails, "failed without a mark"), "a marked point ended well": (lives, "ok among the marked"),
            "a marked point failed for another reason": (other, "marked, other reason"), "for a reason nobody knows": (unknown, "marked, other reason"),
            "an answer for a point that is none": (outside, "wrong steps"), "a call has no answer": (number(0, -1), "of 10000 calls"),
            "a second virtual machine": (number(4, 1), "virtual machines"), "a second processor": (number(5, 1), "processors"),
            "a computer was used twice": (number(6, -1), "fresh computers"), "nobody looked at the memory": (number(7, -1), "looked at"),
            "something was left in the memory": (number(8, 1), "left in the memory"),
            "a row is missing": (no_row, "databases"), "a row is another": (other_row, "databases"), "a row is there twice": (double_row, "databases"),
        }
        for name, (plant, says) in planted.items():
            with self.subTest(name):
                files, rows = self.run_of()
                plant(files, rows)
                wrong, _ = self.judge(files, rows)
                self.assertTrue(any(says in w for w in wrong), wrong)

    def test_the_words_fit(self):
        for side in (200, 400, 500, 600, 800, 1000):
            points = picture.mistakes(side)
            self.assertEqual(len(points), side * side)
            for kind, word, left, top, dot in picture.WORDS:
                size, dots = max(1, dot * side // 1000), sum(picture.LETTERS[c].count("1") for c in word)
                self.assertEqual(points.count(kind), dots * size * size, (side, word))


if __name__ == "__main__": unittest.main()
