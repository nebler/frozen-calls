"""Remote driver regressions. Real lab transport is exercised by loopback.py."""
import asyncio
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import line


class TestFar(unittest.IsolatedAsyncioTestCase):
    async def test_split_record(self):
        record=json.dumps(dict(server='B',event='ink',point=[1,5,10]))+'\n'
        end=json.dumps(dict(server='B',event='ended'))+'\n'
        class Log:
            reads=iter([[record[:11]],[record[11:],end]])
            def __iter__(self): return iter(next(self.reads))
        state=dict(points=[])
        server=SimpleNamespace(name='B',p=SimpleNamespace(poll=lambda:None))
        await line.follow(Log(),state,server,'ended','B')
        self.assertEqual(state['points'],[[1,5,10,'B']])

    def test_ports(self):
        with patch.dict('os.environ',{'FAR':'B','LINE_PORT':'27600','FAR_PORT':'27601'}):
            with self.assertRaises(ValueError): line.placement(False)
        with patch.dict('os.environ',{'FAR':'B','LINE_PORT':'27600','FAR_PORT':'27610'}):
            self.assertEqual(line.placement(False),('B',27600,27610))
            self.assertEqual(line.placement(True),('B',27600,27610))

    def test_png(self):
        import image_linux
        card=subprocess.check_output([line.sys.executable,line.HERE.parent/'still-here/sample.py'])
        data=image_linux.decode(card)
        self.assertEqual(len(data),3072)
        self.assertEqual(set(data),{26+v*229//255 for v in [15,235]})
        for bad in [card[:25],card[:-5],card[:60]+b'x'+card[61:]]:
            with self.assertRaises(ValueError): image_linux.decode(bad)

    def test_notice(self):
        good=dict(event='keeper',server='A',said='told the engine that example is dead, 80 ms after its end')
        line.require_notice([good],'A')
        for bad in [[],[good,good],[dict(good,server='B')],[dict(good,said='nothing told')]]:
            with self.assertRaises(ValueError): line.require_notice(bad,'A')
