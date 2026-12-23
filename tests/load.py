# usage: load.py POOL CALLS ACTORS WAIT_MS : sends CALLS at the same time and checks every answer
import asyncio,sys,json,time,collections,resource
pool,n,actors,ms=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]);run=str(int(time.time()*1000));resource.setrlimit(resource.RLIMIT_NOFILE,(min(60000,n+500),resource.getrlimit(resource.RLIMIT_NOFILE)[1]))
gate=asyncio.Semaphore(400);res=collections.Counter();lat=[];ids=collections.defaultdict(list)
async def one(i,ms=ms,wait=0):
    await asyncio.sleep(wait)
    k=f"{pool}-{run}-{i%actors}";body=json.dumps({"args":[{"text":f"question {i}","wait_ms":ms}]}).encode();t=time.time()
    try:
        async with gate: r,w=await asyncio.open_connection('127.0.0.1',6420)
        w.write(f"POST /gateway/waiter/action/ask?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={k}&rvt-pool={pool} HTTP/1.1\r\nHost: x\r\nConnection: close\r\nx-rivet-token: default\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode()+body);await w.drain()
        d=await asyncio.wait_for(r.read(),100);w.close();h,b=d.split(b"\r\n\r\n",1)
        if b"chunked" in h.lower(): b=b.split(b"\r\n",1)[1].rsplit(b"\r\n0\r\n",1)[0]
        j=json.loads(b)
        if "output" in j:
            ok=j["output"]["text"]==f"you asked: question {i}";res["right" if ok else "WRONG"]+=1;ids[k].append(j["output"]["asked"]);lat.append(time.time()-t)
        else:
            if j.get('group')=='guard' and not res['x']: res['x']=1;print(j)
            res[j.get("group","?")+"."+j.get("code","?")]+=1
    except Exception as e: res[type(e).__name__]+=1
async def main():
    # wake the actors one after another, then send RATE calls a second
    for i in range(actors): await one(i,0)
    warm=dict(res);res.clear();lat.clear();ids.clear()
    if set(warm)!={'right'}: print('waking:',warm)
    rate=int(sys.argv[5]) if len(sys.argv)>5 else 1000
    t=time.time();await asyncio.gather(*(one(i,ms,i/rate) for i in range(n)));el=time.time()-t;lat.sort();dup=sum(len(v)-len(set(v)) for v in ids.values())
    print(f"{pool}: {n} calls at once to {actors} actors, each waits {ms/1000:g} s: { {k:v for k,v in res.items() if k!='x'} } in {el:.1f} s; median {lat[len(lat)//2]:.1f} s, slowest {lat[-1]:.1f} s; repeated row numbers {dup}" if lat else f"{pool}: { {k:v for k,v in res.items() if k!='x'} } in {el:.1f} s")
asyncio.run(main())
