"""Measure both layouts with the lab's stock waiter."""
import asyncio, os, sys, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'lab'))
from lab import Engine, Lab, Server

async def main():
    folder = str(Path('build/probe').resolve())
    engine = await Engine(folder, 27860).start()
    try:
        for actors in (1,256):
            l = Lab(folder, f'shape{actors}',engine)
            try:
                await Server(l,'A').ready()
                start = time.monotonic()
                tasks = [asyncio.create_task(l.order(str(i%actors),str(i),120000,limit=90)) for i in range(256)]
                while time.monotonic()-start < 65:
                    await asyncio.sleep(.5)
                    waits = sum(x['event']=='waiting' for x in l.h.lines())
                    if waits==256 or all(t.done() for t in tasks): break
                print(actors, 'actors', waits,'waiting',sum(t.done() for t in tasks),'returned', round(time.monotonic()-start,2), 'busy Mac seconds',flush=True)
                for t in tasks: t.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
            finally: l.close()
    finally: engine.stop()
    if any(sum(x['event']=='waiting' for x in l.h.lines())!=256 for l in engine.labs): raise SystemExit(1)

asyncio.run(main())
