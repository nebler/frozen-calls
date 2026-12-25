"""Verify one control, one deletion and twenty recoveries."""
from collections import Counter
import json
from pathlib import Path
import random
import sys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify(records):
    require(len(records)==len({r['run'] for r in records})==22, 'missing or repeated run')
    control, = [r for r in records if r['settings']['cut'] is None]
    directions = Counter()
    seeds = set()
    for r in records:
        settings = r['settings']
        cut = settings['cut']
        off = settings['saving']=='off'
        require(r['versions']==control['versions'] and r['photo_sha256']==control['photo_sha256'],
                'different build or image')
        require(not r['missing'] and r['checked']['A1']==1, 'incomplete history')
        require(r['violations']==(['A1'] if off else []), 'unexpected verdict')
        require(sum(r['known'].values())==int(not off), 'unexpected known failures')
        require(r['status']==('unfinished' if off else 'matched'), 'wrong outcome')
        n = cut if off else 3072
        require(r['counts']==dict(points=n, segments=n-1, loaded=int(bool(cut and not off))),
                'point or load count')
        require(r['checked']['A3']==n and r['checked']['A4']==n+int(not off), 'unchecked writes')
        if cut is None:
            require(not off, 'missing positive control')
            continue
        require(r['control_run']==control['run'], 'wrong control')
        require(cut==random.Random(r['seed']).randrange(2,3071), 'stop differs from seed')
        require(r['seed'] not in seeds, 'repeated seed')
        seeds.add(r['seed'])
        if not off:
            directions[settings['from'],settings['to']] += 1
    require(directions=={('A','B'):10,('B','A'):10}, 'wrong directions')


if __name__=='__main__':
    folder = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name('results')
    records = [json.loads(p.read_text()) for p in folder.glob('*.json')]
    verify(records)
    print('Verified the control, the deletion and ten recoveries each way')
