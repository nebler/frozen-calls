"""Check the five result files behind the demo. Usage: python3 verify.py [directory]"""
import json,sys
from pathlib import Path

def check(ok,why):
    if not ok: raise ValueError(why)

def verify(runs):
    check(len(runs)==5,'need one control, three kills and one deletion')
    check(len({r['run'] for r in runs})==5,'repeated run')
    ordered=sorted(runs,key=lambda r:r['started'])
    control,= [r for r in ordered if r['settings']['control']]
    negatives=[r for r in ordered if r['settings']['saving']=='off']
    check(len(negatives)==1,'need one deletion')
    checks=[r for r in ordered if r!=control and r not in negatives]
    check(ordered.index(checks[-1])-ordered.index(checks[0])==2,'interrupted series')
    for r in ordered:
        c=r['counts']
        check(r['versions']==control['versions'],'version mismatch')
        check(r['photo_sha256']==control['photo_sha256'],'different picture')
        check(c['accepted']==c['waiting']==c['sent']==3072,'incomplete save')
        check(not r['missing'],'missing history')
        if r in negatives:
            check(r['status']=='noise' and c['noise_unchanged'] and c['finished']==c['loaded']==0,'negative control')
            check(r['violations']=={'A1':3072},'history missed deletion')
        else:
            check(r['status']=='matched' and not r['violations'],'unexpected failure')
            check(c['matched']==c['finished']==3072-int(r!=control),'wrong pixels')
            check(sum(r['known'].values())==c['finished'],'missing known A2 count')
            if r!=control:
                check(r['control_run']==control['run'],'unrelated control')
                check(c['ended']==c['loaded']==3072 and c['failed']==1 and c['woken']==48,'recovery')
                check(c['caller_errors']>0,'no original caller error')

def verify_late(control,late):
    for key in ('engine_sha','image_sha','server_sha','blood','kit'):
        check(control['versions'][key]==late['versions'][key],'different runtime')
    check(control['photo_sha256']==late['photo_sha256'],'different picture')
    c=late['counts']
    check(c['after_last_due_ns']>0,'observation before the last wake')
    check(c['waiting']==3072 and c['woken']==48 and c['finished']==c['loaded']==0,'restored deleted call')
    check(late['status']=='noise' and c['noise_unchanged'] and late['violations']=={'A1':3072},'late deletion')

if __name__=='__main__':
    folder=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name('results')
    runs=[json.loads(f.read_text()) for f in folder.glob('*.json')]
    verify(runs)
    if len(sys.argv)==1:
        verify_late(runs[0],json.loads((folder.parent/'late-deletion.json').read_text()))
    print('verified the uninterrupted control, three recoveries and the deletion')
