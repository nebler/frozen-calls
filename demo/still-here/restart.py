"""One kill on a lab server, optionally supervised by the repository's keeper."""
from pathlib import Path
from types import SimpleNamespace

QUICK = dict(actor_stop_resend_ms=200, gateway_start_poll_after_ms=100,
             gateway_start_poll_interval_ms=100)


def elapsed(lines, src, dst, event, step=None):
    stop, = [x['mono_ns'] for x in lines if x['event']=='fault' and
             x['fault']=='stop' and x['server']==src]
    seconds = [(x['mono_ns']-stop)/1e9 for x in lines
               if x['event']==event and x['server']==dst and
               (step is None or x['step']==step)]
    if not seconds or min(seconds)<0:
        raise ValueError('missing or early replacement writes')
    return min(seconds),max(seconds)


class Restart:
    def __init__(self,l,enabled,src='A',dst='B'):
        self.l,self.enabled,self.src,self.dst=l,enabled,src,dst
        self.cfg=dict(FROZEN_WAKE_MS='5000')

    async def start(self,**hold):
        import lab
        if self.enabled:
            self.keeper=lab.Kept(self.l,'K',**self.cfg,**hold)
            self.first=SimpleNamespace(name=await self.keeper.up(),p=self.keeper.p)
        else:
            self.first=await lab.Server(self.l,self.src,**self.cfg,**hold).ready()
        return self.first

    def stop(self):
        if self.enabled:
            self.keeper.kill(self.first.name)
            return self.first.name
        self.first.fault('stop')
        if self.first.p.returncode!=-9:
            raise ValueError('expected SIGKILL')
        return self.first.p.pid

    async def replacement(self):
        import lab
        if self.enabled:
            self.second=SimpleNamespace(name=await self.keeper.up(2),p=self.keeper.p)
            # The keeper inherits the same test hook. Never hold the new server.
            Path(self.l.folder,f'{self.l.name}.K.go').touch()
        else:
            self.second=await lab.Server(self.l,self.dst,**self.cfg).ready()
        return self.second

    def measure(self,event,step=None):
        src,dst=self.first.name,self.second.name
        first,last=elapsed(self.l.h.lines(),src,dst,event,step)
        if self.enabled:
            said=self.keeper.said()
            if (self.keeper.lives()!=[src,dst] or f'server {src[1:]} ended with -9' not in said
                or sum(s.startswith('told the engine') for s in said)!=1):
                raise ValueError(f'keeper restart not confirmed: {said}')
        return dict(first=first,last=last,source=src,destination=dst,keeper=self.enabled)
