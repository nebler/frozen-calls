"""Re-read the three automatic runs. The lab records confirmations, not repaints."""
import json
from pathlib import Path

def times(folder):
    run=json.loads((folder/'result.json').read_text())
    lines=[json.loads(line) for line in (folder/'dots.jsonl').open()]
    kill,=[x['mono_ns'] for x in lines if x['event']=='fault' and x['fault']=='stop']
    offsets=[(x['mono_ns']-kill)/1e9 for x in lines if x['event']=='saved' and x['step']==4 and x['server']=='B']
    ticks={}
    for x in lines:
        if x['event']=='tick' and x.get('own') and x['server']=='B':
            ticks.setdefault(x['key'],(x['mono_ns']-kill)/1e9)
    assert len(offsets)==run['counts']['matched']==3071 and len(ticks)==48
    return dict(run=run['run'],first=min(offsets),last=max(offsets),all_jobs=max(ticks.values()))

if __name__=='__main__':
    root=Path(__file__).resolve().parents[2]/'build/still'
    print(json.dumps([times(root/('run-'+name)) for name in ('evliiyde','p2lpycgs','8dzbfcel')],indent=2))
