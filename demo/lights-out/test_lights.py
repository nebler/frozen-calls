import unittest
from audit import check_line, path, check_owners

class TestLights(unittest.TestCase):
    def test_change(self):
        points=path(1,8)
        rows=[[4+i,x,y,'A' if i<2 else 'B'] for i,(x,y) in enumerate(points)]
        check_line(1,rows,points)
        for bad in [rows[:-1],rows+rows[-1:],rows[:1]+rows[2:],rows[::-1],
                    rows[:3]+[[7,0,0,'B']]]:
            with self.assertRaises(ValueError): check_line(1,bad,points)

    def test_exclusive(self):
        events=[('A',1),('A',2),('B',5),('C',9)]
        exits={'A':3,'B':7}
        check_owners(events,exits)
        for bad in [events+[('A',10)], [('A',1),('B',2)], [('A',1),('C',3)]]:
            with self.assertRaises(ValueError): check_owners(bad,exits)
        with self.assertRaises(ValueError): check_owners(events,{})
