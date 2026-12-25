import copy
import json
import unittest
from timings import OUT, paired


class TestPair(unittest.TestCase):
    def test_compare(self):
        for kind in ['line','still']:
            rows=sorted((json.loads(p.read_text()) for p in (OUT/kind).glob('*.json')),
                        key=lambda r:r['started'])
            list(paired(rows,kind))
            with self.assertRaises(ValueError): list(paired(rows[1:],kind))
            for field,value in [('photo_sha256','changed'),('violations',['A1']),('status','incomplete')]:
                broken=copy.deepcopy(rows)
                broken[1][field]=value
                with self.assertRaises(ValueError): list(paired(broken,kind))
            rows[1]['settings']['keeper']=False
            with self.assertRaises(ValueError): list(paired(rows,kind))
