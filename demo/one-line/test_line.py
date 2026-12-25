import unittest
from line import path, validate

class TestLine(unittest.TestCase):
    def test_control(self):
        points=path('09'*1536)
        self.assertEqual(len(points),3072)
        rows=[[i+1,x,y,'A'] for i,(x,y) in enumerate(points)]
        validate(rows,points,['A'],[])
        for fault in [rows[:200]+rows[201:],rows[:200]+[rows[199]]+rows[200:],
                      rows[:200]+[[201,90,90,'A']]+rows[201:]]:
            with self.assertRaises(ValueError): validate(fault,points,['A'],[])
        with self.assertRaises(ValueError): validate(rows,points,['A','B'],[200])

    def test_journal(self):
        from collect import write_step
        self.assertEqual([write_step(i) for i in [1,2,3072]], [1,2,3072])

    def test_page(self):
        import asyncio
        import page
        from pathlib import Path
        async def read():
            server=await page.serve(dict(points=[],phase='A'),27874,Path(__file__).with_name('index.html'))
            async with server:
                r,w=await asyncio.open_connection('127.0.0.1',27874)
                w.write(b'GET / HTTP/1.1\r\nHost: 127.0.0.1:27874\r\n\r\n')
                self.assertIn(b'<title>One line</title>',await r.read())
                w.close()
                await w.wait_closed()
        asyncio.run(read())

    def test_dense(self):
        points=path('09'*3072)
        self.assertEqual(points[127:129],[[1275,19],[1275,30]])
        self.assertEqual(points[-1],[5,959])
