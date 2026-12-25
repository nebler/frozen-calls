"""Five processes, one engine, four waves of 500 calls."""
import argparse
import asyncio
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BUILD=ROOT/'build/lights'
sys.path[:0]=[str(ROOT/'lab'),str(HERE.parent/'still-here')]
import lab
import keeper
import page
import restart
from still import digest
from audit import audit,path,tables

KEYS=list(map(str,range(50)))
SERVERS='ABCDE'


async def draw(l,slot,depth,delay):
    key,call=str(slot%50),str(slot)
    arg=dict(call=f'#{slot}#',slot=slot,depth=depth,delay=delay)
    l.h.write('sent',key=key,call=call,action='draw',input=digest(arg))
    try:
        code,reply=await l.action(key,'draw',arg,180)
        ok=isinstance(reply,dict) and 'output' in reply
        l.h.write('heard',key=key,call=call,ok=ok,http=code,value=reply['output'] if ok else reply)
    except (TimeoutError,OSError) as exc:
        l.h.write('gave_up',key=key,call=call,why=type(exc).__name__)


class Screen:
    def __init__(self,state,stream):
        self.state,self.log=state,stream
        self.counts=Counter()
        self.colours=set()

    async def until(self,event,count,limit):
        end=time.monotonic()+limit
        while True:
            for line in self.log:
                row=json.loads(line)
                self.counts[row['event']]+=1
                if row['event']=='ink':
                    self.state['points'].append([*row['point'],row['server']])
                    self.colours.add(row['server'])
            if self.counts[event]>=count: return
            if time.monotonic()>=end:
                raise TimeoutError(f'{event}: {self.counts[event]} of {count}')
            await asyncio.sleep(.2)


async def server(l,engine,name):
    watch=keeper.Watch(engine)
    await watch.start()
    before=watch.before
    if before is None: raise RuntimeError("no pool snapshot")
    s=await lab.Server(l,name,FROZEN_WAKE_MS='5000').ready()
    for _ in range(60):
        new=(await engine.names())-before
        if new:
            identity,=new
            return s,identity
        await asyncio.sleep(.05)
    raise RuntimeError('missing server identity')


async def stop(l,engine,s,identity):
    s.fault('stop')
    if s.p.returncode!=-9: raise ValueError('server survived SIGKILL')
    l.h.write('reaped',server=s.name)
    # The driver is the parent here. Only a reaped process may be announced.
    for _ in range(60):
        if identity not in await engine.names(): break
        await asyncio.sleep(.05)
    else: raise RuntimeError('server still connected')
    await engine.tell(identity)
    l.h.write('notified',server=s.name)


async def handback(l,engine,order,state):
    state['phase']='Restarting'
    for name in order[:-1]:
        await server(l,engine,name+'2')
        state['live'].append(name)
    # A finished call cannot move again. Offer new work on fresh actor keys.
    async def probe(i):
        slot=2000+i
        code,reply=await l.action('back'+str(i),'draw',
                                  dict(call=f'#{slot}#',slot=slot,depth=5,delay=0),20)
        if code!=200 or reply.get('output')!=slot: raise ValueError(reply)
    with open(l.h.path) as log:
        log.seek(0,2)
        active=set()
        for start in range(0,160,10):
            await asyncio.gather(*(probe(i) for i in range(start,start+10)))
            for line in log:
                row=json.loads(line)
                if row['event']=='ink' and row['point'][0]>=8000:
                    active.add(row['server'])
            if all(name+'2' in active for name in order[:-1]):
                return sorted(active)
    raise ValueError(f'not all restarted workers drew: {active}')


async def scenario(l,state,depths,expected,order,result,tasks):
    engine=keeper.Engine(lab.settings(l,'lights','unused'))
    if await engine.version()!=keeper.KNOWN: raise ValueError('unsupported engine')
    workers={}
    for name in sorted(order):
        workers[name]=await server(l,engine,name)
        state['live'].append(name)
    await asyncio.gather(*(l.sql(k,'SELECT count(*) FROM ink') for k in KEYS))
    state['phase']='Drawing'
    with open(l.h.path) as log:
        screen=Screen(state,log)
        start=time.monotonic()
        # Interleave the waves across all actors. Every actor has ten calls per wave.
        for i in range(40):
            for j in range(50):
                wave=i%4
                slot=wave*500+(i//4)*50+j
                delay=int(1000*(start+30+12*wave-time.monotonic()))
                if delay<500: raise TimeoutError('submission too slow')
                tasks.append(asyncio.create_task(draw(l,slot,depths[slot],delay)))
            await asyncio.sleep(.18)
        await screen.until('waiting',2000,22)
        if screen.colours!=set(order) or screen.counts['ink']!=4000:
            raise ValueError(f'missed initial barrier: {screen.colours} {screen.counts}')
        print('2,000 waiting',screen.colours)
        for i,name in enumerate(order[:-1]):
            await stop(l,engine,*workers[name])
            state['live'].remove(name)
            state['phase']=f'{name} stopped'
            print(state['phase'])
            await asyncio.gather(*(l.sql(k,'SELECT count(*) FROM ink') for k in KEYS))
            await screen.until('ended',(i+1)*500,45)
            print(screen.counts['ended'],'finished')
        await screen.until('ended',2000,100)
    await asyncio.gather(*tasks)
    l.h.write('end')
    await asyncio.gather(*(tables(l,k) for k in KEYS))
    points=audit(Path(l.folder),l.h.lines(),expected,order,result)
    if len(order)>1:
        result['back']=await handback(l,engine,order,state)
    else:
        (Path(l.folder)/'control.json').write_text(json.dumps(points))
    result.update(lines=len(points),points=len(state['points']),status='matched')
    state['phase']='Finished'
    print(result['status'],result.get('moved'),result.get('back'))


async def run(opt):
    pixels=subprocess.check_output([BUILD/'image',opt.image])
    depths=[(255-pixels[(i//50*48//40)*64+i%50*64//50])*10//229 for i in range(2000)]
    expected=[path(i,d) for i,d in enumerate(depths)]
    seed=opt.seed if opt.seed is not None else random.getrandbits(32)
    order=['A'] if opt.control else random.Random(seed).sample(SERVERS,5)
    folder=Path(tempfile.mkdtemp(dir=BUILD,prefix='run-'))
    print(folder,order)
    engine=lab.Engine(str(folder),27880,node_lost_threshold=7000,actor_stop_threshold=7000,**restart.QUICK)
    result=dict(run=folder.name,started=time.time(),seed=seed,order=order,status='incomplete',
                settings=engine.pegboard,photo_sha256=hashlib.sha256(opt.image.read_bytes()).hexdigest(),
                timing='busy Mac, not publishable')
    state=dict(points=[],phase='Starting',live=[])
    tasks=[]
    web=None
    try:
        await engine.start()
        l=lab.Lab(str(folder),'lights',engine)
        try:
            l.plan(seed=seed)
            result['versions']=dict(l.h.lines()[0]['versions'],blood=lab.out(['blood','--version']),
                                    driver=lab.sha(__file__),audit=lab.sha(HERE/'audit.py'))
            if opt.against:
                previous=json.loads((opt.against/'result.json').read_text())
                if (previous['status']!='matched' or previous['order']!=['A']
                    or previous['photo_sha256']!=result['photo_sha256']
                    or previous['versions']!=result['versions']
                    or json.loads((opt.against/'control.json').read_text())!=expected):
                    raise ValueError('wrong control')
                result['control_run']=previous['run']
            if not opt.auto: web=await page.serve(state,27884,HERE/'index.html')
            await asyncio.wait_for(scenario(l,state,depths,expected,order,result,tasks),240)
            if web: await asyncio.sleep(10)
        finally:
            l.close()
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    finally:
        if web: web.close()
        if hasattr(engine,'p'): engine.stop()
        result['seconds']=round(time.time()-result['started'],3)
        (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n')
        if opt.compress:
            for name in ['lights.jsonl','history.jsonl','final.json','undisturbed.json','engine.log']:
                f=folder/name
                if f.exists():
                    with f.open('rb') as src,gzip.open(str(f)+'.gz','wb',compresslevel=2) as dst:
                        shutil.copyfileobj(src,dst)
                    f.unlink()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('demo',choices=['lights-out'])
    p.add_argument('image',type=Path)
    p.add_argument('--auto',action='store_true')
    p.add_argument('--compress',action='store_true')
    p.add_argument('--seed',type=int)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--control',action='store_true')
    mode.add_argument('--against',type=Path)
    asyncio.run(run(p.parse_args()))
