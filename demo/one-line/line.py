"""A single call. Only committed SQL writes reach the browser."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = ROOT/'build/line'
sys.path[:0] = [str(ROOT/'lab'), str(HERE.parent/'still-here')]
import lab
import collect
import page
import restart


def path(shades):
    width = len(shades)//48
    points = []
    for i, digit in enumerate(shades):
        row, x = divmod(i, width)
        stride = 1280//width
        points.append([(width-1-x if row%2 else x)*stride+stride//2, 20*row+10+int(digit)*(1 if i%2 else -1)])
    return points


def validate(rows, expected, servers, cuts):
    if len(rows) != len(expected) or len(servers) != len(cuts)+1:
        raise ValueError('wrong length')
    start = 0
    for end, server in zip([*cuts, len(rows)], servers):
        if not start < end <= len(rows):
            raise ValueError('empty section')
        for i in range(start, end):
            if rows[i] != [i+1, *expected[i], server]:
                raise ValueError(f'wrong point or owner at {i+1}')
        start = end


def digest(arg):
    # Rivet forwards a CBOR array of one map with sorted string keys.
    def encode(v):
        if isinstance(v, str):
            n = len(v)
            return (bytes([96+n]) if n < 24 else b'\x79'+n.to_bytes(2,'big')) + v.encode()
        return b'\x1a'+v.to_bytes(4,'big')
    return hashlib.sha256(b'\x81\xa3'+b''.join(encode(k)+encode(v) for k,v in sorted(arg.items()))).hexdigest()


async def draw(l, shades):
    arg = dict(call='#1#', shades=shades, pause=1000000)
    l.h.write('sent', key='pen', call='1', action='draw', input=digest(arg))
    try:
        code, reply = await l.action('pen', 'draw', arg, 900)
        ok = isinstance(reply, dict) and 'output' in reply
        l.h.write('heard', key='pen', call='1', ok=ok, http=code,
                  value=reply['output'] if ok else reply)
    except (TimeoutError, OSError) as exc:
        l.h.write('gave_up', key='pen', call='1', why=type(exc).__name__)


async def follow(log, state, server, event, colour):
    while True:
        for line in log:
            row = json.loads(line)
            if row.get('server') != server.name:
                continue
            if row['event'] == 'ink':
                state['points'].append([*row['point'], colour])
            if row['event'] == event and (event != 'tick' or row.get('own')):
                return row
        if server.p.poll() is not None:
            raise RuntimeError(f'{server.name} exited')
        await asyncio.sleep(.03)


async def scenario(l, state, result, shades, expected):
    opt = result['settings']
    cut, src, dst = opt['cut'], opt['from'], opt['to']
    off = opt['saving'] == 'off'
    pair = restart.Restart(l, opt['keeper'], src, dst)
    hold = dict(LAB_HOLD=f'after_commit:{cut}:stuck') if cut else {}
    first = await pair.start(**hold)
    if off:
        # Erase the checkpoint in the same transaction as the planted stop.
        for op in ('INSERT','UPDATE'):
            sql = (f'CREATE TRIGGER lose_{op} AFTER {op} ON _frozen '
                   f'WHEN (SELECT max(n) FROM ink)={cut} BEGIN DELETE FROM _frozen; END')
            if await l.sql('pen', sql) != []:
                raise ValueError('failed to install deletion')
    task = asyncio.create_task(draw(l, shades))
    try:
        with open(l.h.path) as log:
            server = first
            if cut:
                fault = await follow(log, state, first, 'fault', src)
                if fault['fault'] != 'stuck' or len(state['points']) != cut:
                    raise ValueError('missed stop')
                pair.stop()
                print(f'SIGKILL {src} at {cut}')
                state['phase'] = f'{src} stopped'
                server = await pair.replacement()
                state['phase'] = dst
            await follow(log, state, server, 'tick' if off else 'ended', dst if cut else src)
            if off:
                await asyncio.sleep(1)
        await task
        tables = await collect.collect(l)
        rows = collect.history(Path(l.folder), l, tables, expected, result, off)
        owners = {first.name:src}
        if cut:
            owners[server.name] = dst
            if not off:
                result['restart'] = pair.measure('ink')
        for row in rows:
            row[-1] = owners[row[-1]]
        validate(rows, expected[:cut] if off else expected,
                 [src,dst] if cut and not off else [src], [cut] if cut and not off else [])
        if rows != state['points']:
            raise ValueError('display differs from SQL')
        loaded = sum(r['event']=='loaded' and r.get('server')!=first.name for r in l.h.lines())
        if loaded != int(bool(cut and not off)):
            raise ValueError(f'unexpected loads {loaded}')
        result['counts'] = dict(points=len(rows), loaded=loaded, segments=len(rows)-1)
        if not cut:
            (Path(l.folder)/'control.json').write_text(json.dumps([r[1:3] for r in rows]))
        state['phase'] = result['status'] = 'unfinished' if off else 'matched'
        print(result['status'], result['counts'])
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def run(opt):
    pixels = subprocess.check_output([BUILD/'image', opt.image])
    if len(pixels) != 3072:
        raise ValueError('need 64 by 48 samples')
    shades = ''.join(str((255-p)*9//229) for i in range(0,len(pixels),64)
                     for p in (pixels[i:i+64][::-1] if i//64%2 else pixels[i:i+64]))
    if opt.style == 'hatch':
        shades = ''.join(v*2 for v in shades)
    expected = path(shades)
    seed = random.getrandbits(32) if opt.seed is None else opt.seed
    cut = None if opt.control else random.Random(seed).randrange(2,len(expected)-1)
    folder = Path(tempfile.mkdtemp(dir=BUILD, prefix='run-'))
    print(folder)
    engine = lab.Engine(str(folder),27870,node_lost_threshold=7000,actor_stop_threshold=7000,**restart.QUICK)
    state = dict(points=[], phase=opt.src)
    result = dict(run=folder.name, started=time.time(), status='incomplete', seed=seed,
                  timing='busy Mac, not publishable',
                  photo_sha256=hashlib.sha256(opt.image.read_bytes()).hexdigest(),
                  settings={'keeper':opt.keeper,'style':opt.style,'from':opt.src,'to':opt.dst,'cut':cut,'saving':opt.saving,
                            'engine':engine.pegboard,'pause_ns':1000000,'wake_ms':5000})
    web = None
    try:
        await engine.start()
        l = lab.Lab(str(folder),'line',engine)
        try:
            result['versions'] = dict(l.h.lines()[0]['versions'],blood=lab.out(['blood','--version']))
            if opt.against:
                other = json.loads((opt.against/'result.json').read_text())
                if (other['status']!='matched' or other['settings']['cut'] is not None
                    or any(result[k]!=other[k] for k in ('photo_sha256','versions'))
                    or json.loads((opt.against/'control.json').read_text())!=expected):
                    raise ValueError('control mismatch')
                result['control_run'] = other['run']
            l.plan(seed=seed)
            if not opt.auto:
                web = await page.serve(state,27874,HERE/'index.html')
            await asyncio.wait_for(scenario(l,state,result,shades,expected),900)
            if web:
                await asyncio.sleep(10)
        finally:
            l.close()
    finally:
        if web:
            web.close()
        if hasattr(engine,'p'):
            engine.stop()
        result['seconds'] = round(time.time()-result['started'],3)
        (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('demo', choices=['one-line'])
    parser.add_argument('image', type=Path)
    parser.add_argument('--from', dest='src', choices='AB', default='A')
    parser.add_argument('--to', dest='dst', choices='AB', default='B')
    parser.add_argument('--keeper',action='store_true')
    parser.add_argument('--auto', action='store_true')
    parser.add_argument('--control', action='store_true')
    parser.add_argument('--against', type=Path)
    parser.add_argument('--saving', choices=['on','off'], default='on')
    parser.add_argument('--style',choices=['pen','hatch'],default='hatch')
    parser.add_argument('--seed', type=int)
    args = parser.parse_args()
    if args.src == args.dst or args.control and (args.against or args.saving=='off'):
        parser.error('incompatible settings')
    asyncio.run(run(args))
