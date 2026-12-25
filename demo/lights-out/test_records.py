import copy
import json
from pathlib import Path
import unittest
from verify import verify


class TestRecords(unittest.TestCase):
    def test_faults(self):
        runs=[json.loads(f.read_text()) for f in Path(__file__).with_name('results').glob('*.json')]
        verify(runs)
        for key,value in [('points',7999),('back',[]),('moved',{}),('control_run','wrong'),
                          ('violations',['A3']),('order',[])]:
            changed=copy.deepcopy(runs)
            next(r for r in changed if len(r['order'])==5)[key]=value
            with self.assertRaises(ValueError): verify(changed)
