"""Extend the stock waiter export with the dot actor's extra write and outcome."""
from collections import Counter
import json
import export, check, judge
from export import hashed, H

def history(folder,raw,reference,clicked,off):
    head,lines,final,plain=export.convert(raw)
    tables={x['key']:x['tables'] for x in raw if x['event']=='final'}
    arrivals={x['key']:x['rows'] for x in raw if x['event']=='arrivals'}
    destinations={}
    for actor in final['actors']:
        key=actor['actor']
        actual=tables[key]
        actor['data']=[d for d in actor['data'] if d['step']==1]
        for step,pairs in [(3,arrivals[key]),(4,[(name,p) for _,name,p in actual['finished']])]:
            for name,v in pairs:
                number=name.strip('#')
                actor['data'].append(dict(call=number,step=step,value_hash=hashed(f'{name}|{v}')))
                if step==3: destinations[number]=v
    for number in plain['calls']:
        name=f'#{number}#'
        steps={'1':hashed(name)}
        expected=plain['calls'][number]=dict(steps=steps)
        if number in destinations:
            home=destinations[number]
            steps['3']=hashed(f'{name}|{home}')
            if home==clicked:
                expected['outcome']=[None,'user.actor_crashed']
            else:
                pixel=home*256+reference[home]
                steps['4']=hashed(f'{name}|{pixel}')
                expected['outcome']=[hashed(pixel),None]
    head['expect']=['A1','A3','A4']+(['a failed call'] if clicked is not None and not off else [])
    H.write(str(folder),head,lines,final,plain)
    verdict=check.judge(*H.read(str(folder)))
    new,known=judge.split(verdict)
    result=dict(history=verdict.word,known=dict(known),checked=dict(verdict.checked),
                violations=dict(Counter(b[0] for b in new)),missing=verdict.why[:3])
    print(result)
    if verdict.why or new and not off: print(verdict.text(2),new[:1])
    return result

def validate(raw,counts,total,off,control):
    from collections import Counter
    events=Counter((x.get('server'),x['event']) for x in raw)
    heard=[x for x in raw if x['event']=='heard']
    counts.update(sent=sum(x['event']=='sent' for x in raw),heard=len(heard),
                  caller_errors=sum(not x['ok'] for x in heard),
                  loaded=events[counts.get('destination','B'),'loaded'],accepted=events[counts.get('source','A'),'accepting'],
                  failed=sum(len(x['tables']['failed']) for x in raw if x['event']=='final'))
    if counts['sent']!=total or counts['accepted']!=total or counts['waiting']!=total:
        raise ValueError('incomplete call set')
    if not control and counts['loaded']!=(0 if off else total):
        raise ValueError('wrong restored count')
    if counts['failed']!=(0 if control or off else 1):
        raise ValueError('unexpected number of crashes')
    if counts['finished']!=(0 if off else total-int(not control)):
        raise ValueError('unexpected completion count')
    if not control and not counts['caller_errors']:
        raise ValueError('no original caller observed an error')
