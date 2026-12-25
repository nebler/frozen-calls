"""One point per saved write. Match actual SQL rows, journal and independent path."""
import json
import export,check,judge
from export import H,hashed

def write_step(n):
    # dispatch.c keeps waits up to 100 ms in memory. Only the insert commits.
    return n

async def collect(l):
    l.h.write('end')
    t=dict(started=[],finished=[])
    for table,cols in [('journal','pos,event,call,number,step,life,server,value,due,wall'),
                       ('frozen','id,due'),('failed','id,code'),('ink','n,x,y')]:
        name={'ink':'ink','journal':'_journal','frozen':'_frozen','failed':'_frozen_failed'}[table]
        t[table]=[]
        while True:
            rows=await l.sql('pen',f'SELECT {cols} FROM {name} ORDER BY 1 LIMIT 200 OFFSET {len(t[table])}')
            if not isinstance(rows,list): raise ValueError(rows)
            t[table].extend(rows)
            if len(rows)<200: break
    l.h.write('final',key='pen',tables=t)
    return t

def history(folder,l,t,expected,result,off):
    raw=l.h.lines()
    h,lines,final,plain=export.convert(raw)
    def value(n,x,y): return hashed(f'{n}|{x}|{y}')
    final['actors'][0]['data']=[dict(call='1',step=write_step(n),value_hash=value(n,x,y)) for n,x,y in t['ink']]
    plain['calls']['1']=dict(steps={str(write_step(i)):value(i,x,y) for i,(x,y) in enumerate(expected,1)},
                             outcome=[hashed(len(expected)),None])
    h['expect']=['A1','A3','A4']
    H.write(str(folder),h,lines,final,plain)
    verdict=check.judge(*H.read(str(folder)))
    new,known=judge.split(verdict)
    result.update(history=verdict.word,known=dict(known),checked=dict(verdict.checked),
                  violations=[x[0] for x in new],missing=verdict.why)
    if verdict.why or [x[0] for x in new]!=(['A1'] if off else []):
        raise ValueError((verdict.text(2),new[:1]))
    journal=[x for x in t['journal'] if x[1]=='saved']
    accepted=[x for x in t['journal'] if x[1]=='accepted']
    if len(accepted)!=1 or any(x[2]!=accepted[0][2] for x in journal):
        raise ValueError('not one call')
    if t['frozen'] or t['failed']: raise ValueError('residual call or trap')
    return [[*row,j[6].split('/')[0]] for row,j in zip(t['ink'],journal,strict=True)]
