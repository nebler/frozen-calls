"""Check the evidence summaries. The full audit runs in lights.py for every run."""
import json
from pathlib import Path
import random


def verify(records):
    if len({r['run'] for r in records})!=len(records):
        raise ValueError('missing or repeated run')
    controls={r['run']:r for r in records if r['order']==['A']}
    if not controls: raise ValueError('no control')
    orders=set()
    for r in records:
        control=controls.get(r.get('control_run',r['run']))
        if control is None: raise ValueError('missing control')
        if any(r[k]!=control[k] for k in ('versions','settings','photo_sha256')):
            raise ValueError('different version, settings or input')
        if (r['status']!='matched' or r['lines']!=2000 or r['points']!=8000
            or r['missing'] or r['violations'] or sum(r['known'].values())!=2000):
            raise ValueError('unexpected verdict or incomplete drawing')
        for rule,count in dict(A1=2000,A3=8000,A4=12000,A11=2000).items():
            if r['checked'][rule]!=count: raise ValueError(f'coverage of {rule}')
        if r==control: continue
        order=r['order']
        if r['control_run']!=control['run'] or order!=random.Random(r['seed']).sample('ABCDE',5):
            raise ValueError('different control or stop order')
        if set(r['moved'])!=set(order[:-1]) or min(r['moved'].values())<1 or sum(r['moved'].values())>2000:
            raise ValueError('missing colour transfer')
        if not {n+'2' for n in order[:-1]}.issubset(r['back']):
            raise ValueError('missing new work')
        orders.add(tuple(order))
    if len(orders)!=20 or len(records)!=len(controls)+20: raise ValueError('repeated order')


if __name__=='__main__':
    records=[json.loads(f.read_text()) for f in Path(__file__).with_name('results').glob('*.json')]
    verify(records)
    print('Verified 20 distinct stop orders, the control and the returning workers')
