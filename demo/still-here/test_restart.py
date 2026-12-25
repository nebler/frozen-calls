import unittest
from restart import elapsed

class TestRestart(unittest.TestCase):
    def test_timing(self):
        stop=dict(event='fault',fault='stop',server='K101',mono_ns=100)
        point=dict(event='ink',server='K202',mono_ns=1000000100)
        self.assertEqual(elapsed([stop,point], 'K101','K202','ink'),(1,1))
        for bad in ([stop], [stop,stop,point], [stop,dict(point,server='K101')],
                    [stop,dict(point,mono_ns=99)]):
            with self.assertRaises(ValueError): elapsed(bad,'K101','K202','ink')
