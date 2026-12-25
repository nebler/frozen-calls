"""A small, path-free result beside each raw lab notebook, including failed runs."""
import hashlib, json, platform, subprocess, time
from pathlib import Path
import lab

def start(opt,folder,engine,counts):
    versions=dict(blood=lab.out(['blood','--version']),python=platform.python_version(),
                  commit=lab.out(['git','-C',lab.ROOT,'rev-parse','HEAD']),
                  kit=lab.out(['git','-C',lab.BUILD+'/rivet','rev-parse','HEAD']),
                  engine=lab.out([lab.ENGINE,'--version']),engine_sha=lab.sha(lab.ENGINE),
                  image_sha=lab.sha(lab.IMAGE),server_sha=lab.sha(lab.SERVER),
                  repo=lab.out(['git','-C',lab.ROOT,'describe','--always','--dirty']))
    machine=dict(chip=lab.out(['sysctl','-n','machdep.cpu.brand_string']),os=platform.mac_ver()[0],
                 arch=platform.machine(),memory=lab.out(['sysctl','-n','hw.memsize']))
    return dict(run=folder.name,versions=versions,machine=machine,counts=counts,
                photo_sha256=hashlib.sha256(Path(opt.image).read_bytes()).hexdigest(),
                settings=dict(keeper=opt.keeper,rows=opt.rows,width=64,wait_ms=opt.wait_ms,wake_ms=5000,
                              engine=engine.pegboard,saving=opt.saving,control=opt.control,auto=opt.auto),
                started=time.time(),status='incomplete',timing='busy Mac, not publishable')

def save(folder,result):
    result['seconds']=round(time.time()-result['started'],3)
    (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n')
