"""Still here. The only route from a sleeping call to the display is through SQL."""
import argparse, asyncio, hashlib, json, os, platform, secrets, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = ROOT/'build/still'
sys.path.insert(0,str(ROOT/'lab'))
import lab
import export
import check
import page as display

def require(test, message):
    if not test:
        raise ValueError(message)

def compare(control, pixels, clicked):
    require(len(control)==len(pixels), 'wrong frame size')
    for i, (a,b) in enumerate(zip(control,pixels)):
        require(b==(0 if i==clicked else a), f'wrong pixel {i}: {a} -> {b}')
    return len(pixels)-(clicked is not None)

def read_image(path):
    pixels = subprocess.check_output([BUILD/'image',path])
    require(len(pixels)==3072,'expected 64 by 48')
    return pixels

def digest(arg):
    # Lab sends a JSON argument, Rivet forwards a CBOR array of one map.
    def encode(v):
        if isinstance(v,str):
            n=len(v)
            return (bytes([96+n]) if n<24 else bytes([120,n]))+v.encode()
        if v<24: return bytes([v])
        for i,width in enumerate((1,2,4,8)):
            if v<256**width: return bytes([24+i])+v.to_bytes(width,'big')
    return hashlib.sha256(b'\x81\xa4'+b''.join(encode(k)+encode(v) for k,v in sorted(arg.items()))).hexdigest()

async def send(l,key,i,pixel,ms):
    arg=dict(call=f'#{i}#',packed=pixel,wait_ms=ms,salt=secrets.token_hex(16))
    l.h.write('sent',key=key,call=str(i),action='order',input=digest(arg))
    try:
        code,b=await l.action(key,'order',arg,120)
        ok=isinstance(b,dict) and 'output' in b
        l.h.write('heard',key=key,call=str(i),ok=ok,http=code,value=b['output'] if ok else b)
    except (TimeoutError,OSError) as exc:
        l.h.write('gave_up',key=key,call=str(i),why=type(exc).__name__)

async def sql(l,key,q):
    rows=await l.sql(key,q)
    require(isinstance(rows,list),str(rows))
    return rows

async def scan(l,keys,q):
    return await asyncio.gather(*(sql(l,k,q) for k in keys))

COUNT = """SELECT COUNT(*),COUNT(DISTINCT j.number),MIN(f.due),
 (SELECT COUNT(*) FROM finished),(SELECT COUNT(*) FROM started)
 FROM _frozen f JOIN _journal j ON f.id=j.call AND j.event='waiting' AND f.due=j.due
 WHERE length(f.computer)>0"""

async def barrier(l,keys):
    rows=await scan(l,keys,COUNT)
    for k,[(count,n,due,done,begun)] in zip(keys,rows):
        require(count==n==begun==64 and not done and due>time.time_ns(), f'row {k} missed barrier {count,n,due,done,begun}')
    l.h.write('barrier',rows=rows)
    return sum(r[0][0] for r in rows)

async def submit(l,keys,image,tasks,ms,page):
    for start in range(0,len(keys),6):
        group=keys[start:start+6]
        for k in group:
            base=64*int(k)
            homes=list(range(base,base+64))
            secrets.SystemRandom().shuffle(homes)
            for i,h in enumerate(homes,base):
                tasks.append(asyncio.create_task(send(l,k,i,h*256+image[h],ms)))
        await asyncio.sleep(.2)
        for _ in range(80):
            if all(r==[[64]] for r in await scan(l,group,'SELECT count(*) FROM _frozen WHERE due>0')): break
            await asyncio.sleep(.1)
        page['saved']=await barrier(l,keys[:start+len(group)])
        print('waiting',page['saved'],flush=True)

FRAME="""SELECT CAST(trim(name,'#') AS INTEGER), NULL, NULL FROM started
 UNION ALL SELECT NULL,first,NULL FROM finished UNION ALL SELECT NULL,NULL,home FROM bug"""

async def frame(l,keys):
    pixels=[None]*(64*len(keys))
    rows=await scan(l,keys,FRAME)
    homes=set()
    for row in rows:
        for i,p,b in row:
            if i is not None:
                pixels[i]=60+hashlib.sha256(str(i).encode()).digest()[0]%160
            elif p is not None:
                home,light=divmod(p,256)
                require(home not in homes,'duplicate destination')
                homes.add(home)
                pixels[home]=light
            else:
                pixels[b]=0
    require(None not in pixels,'missing dot')
    return pixels,len(homes)

async def wait_events(l,event,n,server,timeout=80):
    end=time.monotonic()+timeout
    seen=set()
    with open(l.h.path) as log:
        while time.monotonic()<end:
            for line in log:
                x=json.loads(line)
                if x['event']==event and x.get('server')==server:
                    seen.add((x['key'],x['row']))
            if len(seen)>=n: return len(seen)
            await asyncio.sleep(.25)
    raise RuntimeError(f'{event}: {len(seen)}/{n}')

async def scenario(l,opt,page,counts,tasks):
    keys=list(map(str,range(opt.rows)))
    n=64*len(keys)
    settings=dict(FROZEN_WAKE_MS='5000')
    a=await lab.Server(l,'A',**settings).ready()
    await submit(l,keys,read_image(opt.image),tasks,opt.wait_ms,page)
    page['pixels'],_=await frame(l,keys)
    page['phase']='click'
    clicked=None
    if not opt.control:
        if opt.auto: page['clicked']=n//2
        while 'clicked' not in page: await asyncio.sleep(.05)
        clicked=page['clicked']
        await sql(l,str(clicked//64),f'INSERT INTO bug VALUES ({clicked})')
        updated,_=await frame(l,keys)
        compare(page['pixels'],updated,clicked)
        page.update(pixels=updated,phase='armed')
        if not opt.auto: await asyncio.sleep(1)
    counts['clicked']=clicked
    counts['waiting']=await barrier(l,keys)
    server='A'
    if not opt.control:
        if opt.saving=='off':
            await scan(l,keys,'DELETE FROM _frozen')
            require(all(r==[[0]] for r in await scan(l,keys,'SELECT COUNT(*) FROM _frozen')),'delete failed')
        a.fault('stop')
        require(a.p.returncode==-9,'server did not die by SIGKILL')
        page.update(phase='dark',pixels=[],saved=0)
        print('SIGKILL',a.p.pid)
        if not opt.auto: await asyncio.sleep(2)
        await lab.Server(l,'B',**settings).ready()
        server='B'
        counts['woken']=await wait_events(l,'tick',len(keys),'B')
        print('own jobs',counts['woken'])
    if opt.saving=='on':
        counts['ended']=await wait_events(l,'ended',n,server)
    pixels,done=await frame(l,keys)
    page.update(pixels=pixels,phase='finished',saved=0)
    counts['finished']=done
    await asyncio.gather(*tasks)
    await l.collect(keys)
    return pixels

async def main(opt):
    folder=Path(tempfile.mkdtemp(dir=BUILD,prefix='run-'))
    print(folder)
    engine=lab.Engine(str(folder),27860,node_lost_threshold=7000,actor_stop_threshold=7000)
    page=dict(pixels=[],saved=0,phase='starting')
    tasks=[]
    web=None if opt.auto else await display.serve(page,27864)
    counts={}
    try:
        await engine.start()
        l=lab.Lab(str(folder),'dots',engine)
        try:
            pixels=await asyncio.wait_for(scenario(l,opt,page,counts,tasks),150)
            print(counts)
            if web: await asyncio.sleep(10)
            if opt.saving=='on':
                counts['matched']=compare(read_image(opt.image)[:len(pixels)],pixels,counts['clicked'])
        finally:
            l.close()
            for t in tasks: t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    finally:
        if web: web.close()
        if hasattr(engine,'p'): engine.stop()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('demo',choices=['still-here'])
    parser.add_argument('image')
    parser.add_argument('--auto',action='store_true')
    parser.add_argument('--control',action='store_true')
    parser.add_argument('--rows',type=int,choices=range(1,49),default=48)
    parser.add_argument('--wait-ms',type=int,default=30000)
    parser.add_argument('--saving',choices=['on','off'],default='on')
    asyncio.run(main(parser.parse_args()))
