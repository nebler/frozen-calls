import copy
import json
from pathlib import Path
import unittest

from verify_series import verify


class TestSeries(unittest.TestCase):
    def test_records(self):
        folder = Path(__file__).with_name('results')
        runs = [json.loads(p.read_text()) for p in folder.glob('*.json')]
        verify(runs)
        with self.assertRaises(ValueError):
            verify(runs[:-1])
        for key, value in [('control_run','unrelated'), ('violations',['A3']),
                           ('photo_sha256','changed'), ('seed',-1)]:
            copy_runs = copy.deepcopy(runs)
            recovery = next(r for r in copy_runs if r['counts']['loaded'])
            recovery[key] = value
            with self.assertRaises(ValueError):
                verify(copy_runs)
        deletion = next(r for r in runs if r['status']=='unfinished')
        deletion['counts']['loaded'] = 1
        with self.assertRaises(ValueError):
            verify(runs)
