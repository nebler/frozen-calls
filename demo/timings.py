"""Summarise matched pairs. Usage: python3 timings.py [--collect BUILD]."""
import argparse
import json
from pathlib import Path
from statistics import median

OUT=Path(__file__).with_name('timings')


def paired(runs,kind):
    rows=sorted(runs,key=lambda r:r['started'])
    if len(rows)!=(6 if kind=='still' else 20):
        raise ValueError(f'wrong number of {kind} timings')
    if len({r['run'] for r in rows})!=len(rows):
        raise ValueError('repeated result')
    for r in rows:
        if (r['status']!='matched' or r['violations'] or r['missing'] or
            r['photo_sha256']!=rows[0]['photo_sha256'] or
            any(v!=rows[0]['versions'][k] for k,v in r['versions'].items() if k!='repo')):
            raise ValueError('incompatible results')
        if kind=='still':
            if r['counts']['matched']!=3071 or r['counts']['loaded']!=3072:
                raise ValueError('incomplete photo')
        elif (r['counts']['points']!=6144 or r['counts']['loaded']!=1):
            raise ValueError('incomplete path')
    for a,b in zip(rows[::2],rows[1::2]):
        if a['versions']!=b['versions'] or a.get('control_run')!=b.get('control_run'):
            raise ValueError('incompatible controls')
        if a['settings'] | {'keeper':True} != b['settings'] or a['settings']['keeper']:
            raise ValueError('settings differ')
        if kind=='line' and a['seed']!=b['seed']:
            raise ValueError('different cuts')
        pair=[r['counts']['restart'] if kind=='still' else r['restart'] for r in [a,b]]
        if [p['keeper'] for p in pair]!=[False,True] or any(not 0<p['first']<=p['last'] for p in pair):
            raise ValueError('missing or inverted times')
        yield pair


def main(build):
    for kind in ('still','line'):
        target=OUT/kind
        if build:
            target.mkdir(parents=True,exist_ok=True)
            for file in (build/kind).glob('run-*/result.json'):
                r=json.loads(file.read_text())
                if r['versions']['repo'] not in ('9748557','4426dad'): continue
                if kind=='line' and r['seed'] not in range(101,111): continue
                if kind=='still' and r['settings']['wait_ms']!=45000: continue
                (target/(r['run']+'.json')).write_text(file.read_text())
        runs=[json.loads(p.read_text()) for p in target.glob('*.json')]
        pairs=list(paired(runs,kind))
        print(kind,'seconds, busy Mac only. Plain, keeper')
        for pair in pairs:
            print(' '.join(f"{r['first']:.3f}"+(f"/{r['last']:.3f}" if kind=='still' else '') for r in pair))
        print('median first',*(round(median(r['first'] for r in group),3) for group in zip(*pairs)))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--collect',type=Path)
    main(p.parse_args().collect)
