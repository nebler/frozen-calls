"""One real engine, two server processes, one through the lab's remote transport."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BUILD=ROOT/'build/line'


def trial(image,far,control=None):
    env=dict(os.environ,LINE_PORT=os.getenv('LINE_PORT','27910'),
             FAR_PORT=os.getenv('FAR_PORT','27919'),
             LAB_BIN=str(BUILD/'server'),LAB_IMAGE=str(BUILD/'line.elf'))
    env.pop('FAR',None)
    env['TOLD']='on' if far else 'settings'
    args=[str(HERE/'proof'),'one-line',str(image),'--auto','--seed','88','--style','pen']
    if far:
        env['FAR']=far
        args+=['--against',str(control)]
    else:
        args+=['--control']
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        test.bind(('127.0.0.1',int(env['FAR_PORT'])))
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        agent=None
        if far:
            # One connection, no permanent listener or reconnect loop.
            code="""import sys,time
sys.path.insert(0,sys.argv[1])
from far import one_driver
for i in range(120):
    try:
        if one_driver('loopback','127.0.0.1:'+sys.argv[2]): break
    except ConnectionRefusedError: time.sleep(.1)
else: raise SystemExit('driver did not start')
"""
            agent=subprocess.Popen([sys.executable,'-c',code,str(ROOT/'lab'),env['FAR_PORT']],
                                   env=env,cwd=tmp)
        try:
            run=subprocess.run(args,env=env,cwd=tmp,stdout=subprocess.PIPE,text=True,check=True)
            print(run.stdout,flush=True)
            folder=Path(run.stdout.splitlines()[0])
            result=json.loads((folder/'result.json').read_text())
            if result['status']!='matched' or result['counts']['loaded']!=int(bool(far)):
                raise ValueError(result)
            if far:
                if not result['restart']['keeper'] or agent.wait(10)!=0 or result['far']['runs']!=far or result['far']['clock_known_to_ns']<0:
                    raise ValueError('agent or clock failed')
            return folder
        finally:
            if agent and agent.poll() is None:
                agent.terminate()
                agent.wait()


if __name__=='__main__':
    image=Path(sys.argv[1]).resolve()
    control=trial(image,None)
    for name in ('A','B'):
        trial(image,name,control)
