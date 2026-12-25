# The keeper

It runs one server, starts it again whenever it ends, and tells Rivet's engine when the server died. Without that message the engine waits: a silent server may only be slow, so its actors stay with it for `node_lost_threshold` and 5 s more, 45 s with Rivet's defaults. The keeper started the process, so the operating system tells it when the process has ended.

```sh
RIVET_ENDPOINT=... RIVET_TOKEN=... RIVET_POOL=... python3 tools/keeper/keeper.py build/bin/waiter-server ...
python3 tools/keeper/test.py      # ten stories with a pretended engine, then six mistakes planted in the keeper; about 10 s
```

It takes the server's own settings and needs Python 3 and nothing else. Set `actor_stop_resend_ms` and the two `gateway_start_poll` times on the engine as in [SETTINGS.md](../../tests/real/SETTINGS.md), or the notice saves less time.

## What it does

1. Before each start it asks the engine which servers of this pool are connected.
2. It starts the server and keeps looking which new name appears.
3. When `wait` has returned, and never before, it starts the next server at once. At the same time it finds the name that is new and has now gone, and tells the engine that this server stops.
4. The next request for an actor of the dead server moves it. A saved call that nobody asks for goes on when the watcher asks.

| What happens | What the keeper does |
|---|---|
| The server ends with code 0 | Tells nothing: a server that leaves in order has told the engine itself |
| The engine is not version 3.1.4 | Only starts the server again |
| The engine cannot be reached, or refuses | Says so in one line and goes on. The engine's wait applies |
| No name fits, or two servers of the pool went at the same moment | Tells nothing |
| The server dies again and again | Waits longer before each start, up to 10 s |
| SIGTERM or SIGINT | Passes it on, waits, and ends with the server's code |
| `KEEPER_TELL=0` | Only starts it again |

## What it rests on

- **An internal message of one engine version.** The keeper connects under the dead server's name with protocol 14 and says what a leaving server says. Rivet does not document this for others. The keeper compares the engine's version before each notice, and `notice.py` asks for protocol 14 by number.
- **A new name for every process.** Rivet's library makes a random name at every start (read in its source), so an old notice never meets a new server. The name is not handed to the server or its parent, which is why the keeper has to find it by what appears and what goes. A function in Rivet's C library that returns the name would replace that.
- **The two rules that hold without it.** The engine gives an actor to one server at a time, and it refuses the commits of the one before. A wrong notice costs a move or a reconnection, and does not end a call twice. The runs are in [RESULTS.md](../../tests/real/RESULTS.md).

## Limits

- If another server of the pool loses its connection in the moment when ours dies, and ours is no longer listed as new, the wrong one can be named. That is the wrong notice above. If both are seen to go, nothing is told.
- If the keeper dies alone, its server goes on without one. If both die, nothing is told and the old wait applies.
- A server that splits itself into several processes has several names, and the keeper knows one process. Run one keeper for each server.
- A machine that loses power or its network tells nobody anything. This is for processes that die.
