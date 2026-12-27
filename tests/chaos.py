# usage: chaos.py POOL ORDERS ACTORS KILLS : sends orders that write, wait up to 6 s and write again, while the server is killed (kill -9) and started again.
# Exits with 1 if an actor gives no answer in the end, because its orders are then missing from the count (tests/chaos_test.py).
import asyncio,sys,json,time,random,subprocess,os,collections
pool,n,actors,kills=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]);run=str(int(time.time()*1000));random.seed(7);res=collections.Counter()
port=int(os.environ.get('ENGINE_PORT','6420'));program=os.environ.get('SERVER','./build/bin/'+pool)
env=dict(os.environ,RIVET_ENDPOINT=f'http://127.0.0.1:{port}',RIVET_TOKEN='default',RIVET_POOL=pool);log=open('build/logs/'+pool+'-chaos.log','wb')
def start(): return subprocess.Popen([program],env=env,stdout=log,stderr=log)
async def call(k,action,arg,limit=40):
    body=json.dumps({"args":[arg] if arg else []}).encode()
    r,w=await asyncio.open_connection('127.0.0.1',port);w.write(f"POST /gateway/waiter/action/{action}?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={k}&rvt-pool={pool} HTTP/1.1\r\nHost: x\r\nConnection: close\r\nx-rivet-token: default\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode()+body);await w.drain()
    d=await asyncio.wait_for(r.read(),limit);w.close();h,b=d.split(b"\r\n\r\n",1)
    if b"chunked" in h.lower(): b=b.split(b"\r\n",1)[1].rsplit(b"\r\n0\r\n",1)[0]
    return json.loads(b)
async def order(i,at):
    await asyncio.sleep(at)
    try: res['answered' if 'output' in await call(f"{pool}-{run}-{i%actors}",'order',{"text":f"o{i}","wait_ms":random.randint(200,6000)}) else 'caller got an error']+=1
    except Exception as e: res['caller got an error']+=1
async def totals():
    async def one(a):
        for _ in range(60):
            try:
                j=await call(f"{pool}-{run}-{a}",'check',None,20)
                if 'output' in j: return j['output']
            except Exception: pass
            await asyncio.sleep(0.5)
        return None
    t=await asyncio.gather(*(one(a) for a in range(actors)));bad=t.count(None);t=[x for x in t if x];return {k:sum(x[k] for x in t) for k in ('started','finished','twice')}|({'no answer':bad} if bad else {})
async def main():
    global server
    server=start();await asyncio.sleep(3);span=kills*4.0
    jobs=[asyncio.create_task(order(i,random.random()*span)) for i in range(n)]
    for _ in range(kills): await asyncio.sleep(random.uniform(2.5,4.5));server.kill();server.wait();server=start()
    await asyncio.gather(*jobs);end=time.time()+25;last=None
    while time.time()<end:
        t=await totals();print(f"  {pool}: {t}") if t!=last else None;last=t
        if t['started']==t['finished'] and 'no answer' not in t: break
        await asyncio.sleep(2)
    missing=t.get('no answer',0)
    print(f"{pool}: killed {kills} times. {dict(res)}. Orders started {t['started']}, finished {t['finished']}, stopped halfway {t['started']-t['finished']}, written twice {t['twice']}"+(f". NOT COMPLETE: {missing} of {actors} actors gave no answer, their orders are not counted" if missing else f", all {actors} actors counted"))
    server.terminate();server.wait(10)
    return missing>0
sys.exit(asyncio.run(main()))
