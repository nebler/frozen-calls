"""Loopback rehearsal of the manual click path. No browser or recording required."""
import http.client,json,subprocess,sys,time

host='127.0.0.1:27864'
def request(method,path):
    c=http.client.HTTPConnection(host,timeout=4)
    try:
        c.request(method,path,headers={'Origin':'http://'+host})
        r=c.getresponse()
        if r.status!=200 or r.getheader('Cache-Control')!='no-store':
            raise ValueError('bad response or cache enabled')
        return r.read()
    finally: c.close()

def rehearse():
    process=subprocess.Popen(['./proof','still-here',sys.argv[1]])
    seen=set()
    clicked=False
    try:
        while process.poll() is None:
            try: state=json.loads(request('GET','/state'))
            except ConnectionRefusedError:
                time.sleep(.2)
                continue
            phase=state['phase']
            if phase not in seen:
                print(phase,state['saved'],flush=True)
                seen.add(phase)
            if phase=='click' and not clicked:
                assert state['saved']==3072 and len(state['pixels'])==3072
                assert b'<canvas' in request('GET','/')
                request('POST','/click/901')
                clicked=True
            if phase in ('dark','restarting'): assert state['pixels']==[]
            if phase in ('armed','finished'): assert state['pixels'][901]==0
            time.sleep(.2)
        assert process.returncode==0 and {'click','armed','dark','restarting','finished'}<=seen
    finally:
        # The driver owns cleanup of the engine and servers, even on a failed assertion.
        process.wait()

if __name__=='__main__': rehearse()
