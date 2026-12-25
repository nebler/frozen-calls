import unittest
from still import compare

class TestProof(unittest.TestCase):
    def test_picture(self):
        self.assertEqual(compare([23,45,67], [23,0,67],1),2)
        for wrong in ([23,45,67],[23,0,66],[23,0],[0,0,67]):
            with self.assertRaises(ValueError):
                compare([23,45,67],wrong,1)

    def test_records(self):
        import json
        from pathlib import Path
        from verify import verify
        runs=[json.loads(f.read_text()) for f in Path(__file__).with_name('results').glob('*.json')]
        verify(runs)
        with self.assertRaises(ValueError): verify(runs[:-1])
        runs[0]['versions']['kit']='different'
        with self.assertRaises(ValueError): verify(runs)

    def test_deadline(self):
        import json
        from pathlib import Path
        from verify import verify_late
        base=Path(__file__).parent
        control=json.loads((base/'results/1b6jg6yn.json').read_text())
        late=json.loads((base/'late-deletion.json').read_text())
        verify_late(control,late)
        late['counts']['after_last_due_ns']=-1
        with self.assertRaises(ValueError): verify_late(control,late)
