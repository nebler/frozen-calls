# usage: latency.py : one counter call after another, for the servers waiter-plain, all-walled, one and durable (start them first)
import http.client,json,time,random,statistics as st
pools=['waiter-plain','all-walled','one','durable'];run=str(int(time.time()*1000));T={p:[] for p in pools};want={p:0 for p in pools};bad=0
C=http.client.HTTPConnection('127.0.0.1',6420,timeout=20)
def call(p):
    global bad
    t=time.perf_counter();C.request('POST',f"/gateway/counter/action/increment?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={p}-{run}&rvt-pool={p}",json.dumps({"args":[{"amount":1}]}),{'x-rivet-token':'default','Content-Type':'application/json'});j=json.loads(C.getresponse().read());d=(time.perf_counter()-t)*1000;want[p]+=1;bad+=j.get('output')!={'count':want[p]};return d
for p in pools:
    for _ in range(30): call(p)
end=time.time()+45
while time.time()<end:
    random.shuffle(pools)
    for p in pools: T[p].append(call(p))
for p in ['waiter-plain','all-walled','one','durable']:
    x=sorted(T[p]);print(f"{p:12} {len(x)} calls, median {x[len(x)//2]:.3f} ms, 99% under {x[len(x)*99//100]:.3f} ms")
print('wrong answers',bad)
