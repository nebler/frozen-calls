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
import evidence, results, restart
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
    deadline=time.monotonic()+ms/1000
    for start in range(0,len(keys),8):
        group=keys[start:start+8]
        await scan(l,group,'SELECT count(*) FROM started')
        jobs=[]
        for k in group:
            base=64*int(k)
            homes=list(range(base,base+64))
            secrets.SystemRandom().shuffle(homes)
            for i,h in enumerate(homes,base):
                jobs.append((k,i,h*256+image[h]))
        for offset in range(0,64,8):
            for row in range(len(group)):
                for k,i,p in jobs[row*64+offset:row*64+offset+8]:
                    delay=int(1000*(deadline-time.monotonic()))
                    require(delay>500,'missed the wake deadline')
                    tasks.append(asyncio.create_task(send(l,k,i,p,delay)))
            await asyncio.sleep(.075)
        await asyncio.sleep(.2)
        for _ in range(80):
            if all(r==[[64]] for r in await scan(l,group,'SELECT count(*) FROM _frozen WHERE due>0')): break
            await asyncio.sleep(.1)
        page['saved']+=await barrier(l,group)
        page['pixels'],_=await frame(l,keys[:start+len(group)])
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

async def wait_events(l,event,n,server,timeout=80,refresh=None):
    end=time.monotonic()+timeout
    seen=set()
    next_frame=0
    with open(l.h.path) as log:
        while time.monotonic()<end:
            for line in log:
                x=json.loads(line)
                if x['event']==event and x.get('server')==server:
                    seen.add((x['key'],x['row']))
            if len(seen)>=n: return len(seen)
            if refresh and time.monotonic()>next_frame:
                await refresh()
                next_frame=time.monotonic()+1
            await asyncio.sleep(.25)
    raise RuntimeError(f'{event}: {len(seen)}/{n}')

async def scenario(l,opt,page,counts,tasks):
    keys=list(map(str,range(opt.rows)))
    n=64*len(keys)
    pair=restart.Restart(l,opt.keeper)
    a=await pair.start()
    counts['source']=a.name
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
    server=a.name
    if not opt.control:
        if opt.saving=='off':
            deadlines=await scan(l,keys,'SELECT MAX(due) FROM _frozen')
            last_due=max(r[0][0] for r in deadlines)
            await scan(l,keys,'DELETE FROM _frozen')
            require(all(r==[[0]] for r in await scan(l,keys,'SELECT COUNT(*) FROM _frozen')),'delete failed')
        noise=hashlib.sha256(bytes(updated)).digest()
        del updated
        pid=pair.stop()
        page.update(phase='dark',pixels=[],saved=0)
        print('SIGKILL',pid)
        if not opt.auto: await asyncio.sleep(2)
        server=(await pair.replacement()).name
        counts['destination']=server
        page.update(phase='restarting')
        counts['woken']=await wait_events(l,'tick',len(keys),server)
        print('own jobs',counts['woken'])
        if opt.saving=='off':
            await asyncio.sleep(max(0,(last_due-time.time_ns())/1e9)+1)
            counts['after_last_due_ns']=time.time_ns()-last_due
            require(counts['after_last_due_ns']>0,'observation before the last wake')
            require(all(r==[[0]] for r in await scan(l,keys,'SELECT COUNT(*) FROM _frozen')),'calls reappeared')
    if opt.saving=='on':
        async def refresh():
            pixels,_=await frame(l,keys)
            remaining=await scan(l,keys,'SELECT COUNT(*) FROM _frozen')
            page.update(phase='running',pixels=pixels,saved=sum(r[0][0] for r in remaining))
        counts['ended']=await wait_events(l,'ended',n,server,refresh=None if opt.auto else refresh)
    pixels,done=await frame(l,keys)
    if opt.saving=='off':
        require(hashlib.sha256(bytes(pixels)).digest()==noise,'noise changed')
        counts['noise_unchanged']=True
    page.update(pixels=pixels,phase='finished',saved=0)
    counts['finished']=done
    await asyncio.gather(*tasks)
    for key,rows in zip(keys,await scan(l,keys,'SELECT name,destination FROM arrivals')):
        l.h.write('arrivals',key=key,rows=rows)
    if not opt.control and opt.saving=='on':
        counts['restart']=pair.measure('saved',4)
    await l.collect(keys)
    return pixels

async def main(opt):
    folder=Path(tempfile.mkdtemp(dir=BUILD,prefix='run-'))
    print(folder)
    engine=lab.Engine(str(folder),27860,node_lost_threshold=7000,actor_stop_threshold=7000,**restart.QUICK)
    page=dict(pixels=[],saved=0,phase='starting')
    tasks=[]
    web=None if opt.auto else await display.serve(page,27864)
    counts={}
    result=results.start(opt,folder,engine,counts)
    results.save(folder,result)
    try:
        await engine.start()
        l=lab.Lab(str(folder),'dots',engine)
        try:
            pixels=await asyncio.wait_for(scenario(l,opt,page,counts,tasks),150)
            print(counts)
            raw=l.h.lines()
            reference=read_image(opt.image)[:len(pixels)]
            if opt.against:
                previous=json.loads((opt.against/'result.json').read_text())
                require(previous['status']=='matched' and previous['settings']['control'],'invalid control')
                require(previous['versions']==result['versions'],'control version mismatch')
                require(previous['photo_sha256']==result['photo_sha256'],'control photo mismatch')
                require((opt.against/'control.bin').read_bytes()==reference,'control differs from photo')
                result['control_run']=previous['run']
            off=opt.saving=='off'
            v=evidence.history(folder,raw,reference,counts['clicked'],off)
            result.update(v)
            evidence.validate(raw,counts,len(pixels),off,opt.control)
            require(not v['missing'],'insufficient history')
            if off:
                require(v['violations']=={'A1':len(pixels)},'negative control failed')
                result['status']='noise'
            else:
                require(not v['violations'],'unexpected history failure')
                counts['matched']=compare(reference,pixels,counts['clicked'])
                if opt.control: (folder/'control.bin').write_bytes(bytes(pixels))
                result['status']='matched'
            counts.update(right=counts.get('matched',0)+counts['failed'],wrong=0,
                          lost=len(pixels) if off else 0,still_waiting=0)
            print(result['status'],counts)
            if web: await asyncio.sleep(10)
        finally:
            l.close()
            for t in tasks: t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    finally:
        results.save(folder,result)
        if web: web.close()
        if hasattr(engine,'p'): engine.stop()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('demo',choices=['still-here'])
    parser.add_argument('image')
    parser.add_argument('--keeper',action='store_true')
    parser.add_argument('--auto',action='store_true')
    parser.add_argument('--control',action='store_true')
    parser.add_argument('--rows',type=int,choices=range(1,49),default=48)
    parser.add_argument('--wait-ms',type=int,default=45000)
    parser.add_argument('--saving',choices=['on','off'],default='on')
    parser.add_argument('--against',type=Path)
    opt=parser.parse_args()
    if opt.control and (opt.saving=='off' or opt.against): parser.error('incompatible control settings')
    asyncio.run(main(opt))
