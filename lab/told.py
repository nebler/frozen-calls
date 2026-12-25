"""The keeper's notice without the keeper's next server: for a lab server whose test itself decides who comes after it.

Only for a process that this very process started: `ended` may be called with the exit code that the system gave for it, and with nothing
else. A connection that broke, a pause or silence is no exit code. The finding of the name and the notice are the keeper's own (tools/keeper)."""
import asyncio, os, sys, threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "keeper"))
import keeper


class Told:
    def __init__(self, env):    # before the server starts: the names that are there now belong to others
        self.loop = asyncio.new_event_loop(); threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.engine = keeper.Engine(env); self.watch = keeper.Watch(self.engine)
        asyncio.run_coroutine_threadsafe(self.watch.start(), self.loop).result()
        self.look = asyncio.run_coroutine_threadsafe(self.watch.look(), self.loop)

    def follow(self, p):
        """Ends the looking in the moment when `p` ends, however late `ended` comes: one look after the death, and its name is forgotten."""
        threading.Thread(target=lambda: (p.wait(), self.look.cancel()), daemon=True).start()

    def ended(self, code):
        """Blocks until the engine was told, or it is clear that it is not. Returns what the keeper says."""
        self.look.cancel()
        if type(code) is not int: raise ValueError("that is no exit code: nobody knows whether the server has ended")
        said = "nothing to tell: it left in good order" if code == 0 else asyncio.run_coroutine_threadsafe(keeper.report(self.engine, self.watch, code), self.loop).result(30)
        self.loop.call_soon_threadsafe(lambda: self.loop.call_soon(self.loop.stop)); return said


def near(l, name, **more):
    """A lab.Server on this machine with the notice. What was said goes into the history as `keeper`."""
    import lab
    told = Told(lab.settings(l, name, "", **more)); s = lab.Server(l, name, **more)
    threading.Thread(target=lambda: l.h.write("keeper", server=name, said=told.ended(s.p.wait())), daemon=True).start(); return s
