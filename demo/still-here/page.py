"""One loopback-only readout. No route accepts image data or SQL."""
import asyncio, json
from pathlib import Path

async def serve(state,port,index=Path(__file__).with_name('index.html')):
    host=f'127.0.0.1:{port}'
    async def request(r,w):
        try:
            headers=(await asyncio.wait_for(r.readuntil(b'\r\n\r\n'),3)).decode('ascii')
            line,*fields=headers.split('\r\n')
            method,path,_=line.split()
            h={k.lower():v.strip() for k,v in (f.split(':',1) for f in fields if ':' in f)}
            if h.get('host')!=host: return
            if (method,path)==('GET','/'):
                data=index.read_bytes()
                mime='text/html'
            else:
                if 'pixels' in state and method=='POST' and path.startswith('/click/') and h.get('origin')=='http://'+host:
                    i=int(path.split('/')[-1])
                    if state['phase']=='click' and 0<=i<len(state['pixels']):
                        state.setdefault('clicked',i)
                elif (method,path)!=('GET','/state'): return
                data=json.dumps(state).encode()
                mime='application/json'
            w.write(f'HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nCache-Control: no-store\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n'.encode()+data)
            await w.drain()
        except (ValueError,ConnectionError,asyncio.IncompleteReadError,TimeoutError): pass
        finally: w.close()
    server=await asyncio.start_server(request,'127.0.0.1',port)
    print(f'http://{host}')
    return server
