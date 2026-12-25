"""Audit the writer changes separately from the point-for-point comparison."""
from collections import defaultdict


def path(slot,depth):
    x=slot%50*24+1
    y=slot//50*22+11
    return [[x+i*7,y+(depth if i%2 else -depth)] for i in range(4)]


def check_line(slot,rows,expected):
    if len(rows)!=4 or [row[:3] for row in rows]!=[[slot*4+i,*xy] for i,xy in enumerate(expected)]:
        raise ValueError(f'wrong points for {slot}')


def check_owners(events,exits):
    """The driver must have reaped the previous process before another works."""
    previous=None
    for server,when in events:
        if server in exits and exits[server]<=when:
            raise ValueError('work after exit')
        if previous and previous!=server and exits.get(previous,when)>=when:
            raise ValueError('overlapping owners')
        previous=server


async def tables(l,key):
    t=dict(started=[],finished=[])
    for table,cols in [('journal','pos,event,call,number,step,life,server,value,due,wall'),
                       ('frozen','id,due'),('failed','id,code'),('ink','n,x,y')]:
        name={'ink':'ink','journal':'_journal','frozen':'_frozen','failed':'_frozen_failed'}[table]
        rows=await l.sql(key,f'SELECT {cols} FROM {name} ORDER BY 1')
        if not isinstance(rows,list): raise ValueError(rows)
        t[table]=rows
    if t['frozen'] or t['failed']: raise ValueError('residual call or trap')
    l.h.write('final',key=key,tables=t)
    return t


def audit(folder,raw,expected,order,result):
    import export,check,judge
    from export import H,hashed
    h,lines,final,plain=export.convert(raw)
    exits={x['server']:x['mono_ns'] for x in raw if x['event']=='reaped'}
    if list(exits)!=order[:-1]: raise ValueError('wrong stops')
    owners=defaultdict(list)
    display={}
    for x in raw:
        if x['event'] in ('loaded','saving','saved','waiting','ending','ended','ink'):
            owners[str(x['row'])].append((x['server'],x['mono_ns']))
        if x['event']=='ink':
            n=x['point'][0]
            if n in display: raise ValueError('repeated point')
            display[n]=[*x['point'],x['server']]
    if len(display)!=8000: raise ValueError('incomplete display')
    ink={}
    ids={}
    commits={}
    steps=[1,2,4,5]
    def data(n,x,y):
        return dict(call=str(n//4),step=steps[n%4],value_hash=hashed(f'{n}|{x}|{y}'))
    db={a['actor']:a for a in final['actors']}
    for f in raw:
        if f['event']!='final': continue
        t=f['tables']
        db[f['key']]['data']=[data(*r) for r in t['ink']]
        for n,x,y in t['ink']:
            if n in ink or str(n//4%50)!=f['key']: raise ValueError('wrong actor or duplicate')
            ink[n]=[n,x,y]
        for j in t['journal']:
            if j[1]=='accepted':
                if j[3] in ids: raise ValueError('accepted twice')
                ids[j[3]]=str(j[2])
            if j[1]=='saved':
                commits[j[3],j[4]]=j[6].split('/')[0]
    if len(ids)!=2000 or len(ink)!=8000 or len(set(ids.values()))!=2000:
        raise ValueError('wrong call or point count')
    moved=defaultdict(int)
    waves=defaultdict(int)
    for slot,points in enumerate(expected):
        call=str(slot)
        rows=[[*ink[slot*4+i],commits[call,s]] for i,s in enumerate(steps)]
        check_line(slot,rows,points)
        if rows!=[display[r[0]] for r in rows]: raise ValueError('screen differs from SQL')
        events=owners[ids[call]]
        check_owners(events,exits)
        if [s for s,_ in events if s not in order]: raise ValueError('unknown owner')
        if rows[0][-1]!=rows[-1][-1]: moved[rows[0][-1]]+=1
        waves[slot//500,rows[-1][-1]]+=1
        plain['calls'][call]=dict(steps={str(steps[i]):data(4*slot+i,*xy)['value_hash']
                                         for i,xy in enumerate(points)},outcome=[hashed(slot),None])
    if len(order)>1:
        if set(moved)!=set(order[:-1]) or waves[3,order[-1]]!=500:
            raise ValueError('missing colour transfer or survivor')
    h['expect']=['A1','A3','A4','A11']
    H.write(str(folder),h,lines,final,plain)
    verdict=check.judge(*H.read(str(folder)))
    new,known=judge.split(verdict)
    result.update(history=verdict.word,known=dict(known),checked=dict(verdict.checked),
                  violations=[x[0] for x in new[:10]],missing=verdict.why[:3],moved=dict(moved))
    if verdict.why or new or sum(known.values())!=2000:
        raise ValueError(verdict.text(2))
    return [[ink[4*i+k][1:] for k in range(4)] for i in range(2000)]
