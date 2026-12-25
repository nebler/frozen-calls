import unittest
from still import compare

class TestProof(unittest.TestCase):
    def test_picture(self):
        self.assertEqual(compare([23,45,67], [23,0,67],1),2)
        for wrong in ([23,45,67],[23,0,66],[23,0],[0,0,67]):
            with self.assertRaises(ValueError):
                compare([23,45,67],wrong,1)
