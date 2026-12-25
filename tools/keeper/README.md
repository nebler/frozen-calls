# The keeper

It runs one server, starts it again whenever it ends, and tells Rivet's engine when the server died. Without that message the engine waits: a silent server may only be slow, so its actors stay with it for `node_lost_threshold` and 5 s more, 45 s with Rivet's defaults. The keeper started the process, so the operating system tells it when the process has ended.

```sh
RIVET_ENDPOINT=... RIVET_TOKEN=... RIVET_POOL=... python3 tools/keeper/keeper.py build/bin/waiter-server ...
python3 tools/keeper/test.py      # twelve stories with a pretended engine, then seven mistakes planted in the keeper; about 15 s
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

## Python or C

It stays Python while it is a tool of this repository. It is on no call's path, it takes about 30 MB, and if it fails the engine's own wait applies. Before it is shipped to others it should be C like the runner, so that nobody needs Python beside a single binary. A C version needs:

- `fork`, `exec`, `waitpid` and signals: start, pass on SIGTERM, wait longer after each quick death
- two HTTP requests with a small JSON reader: the version, and the pool's servers page by page
- a WebSocket client that sends one binary message, with TLS. libcurl has both only if it is built with `ws` and `wss`; the one that macOS brings (8.7.1) is not
- the same twelve stories and seven planted mistakes of `test.py`, run against the C program

If Rivet's library returned the server's name, the search for the name, its page reader and the case "two went at once" would fall away. That is worth waiting for before writing the C version.

## Limits

- **A living server that loses its connection when ours dies.** If other servers have come after ours, the keeper waits 1 s after the first name has gone. If a second one goes in that time, nothing is told. So the wrong one is named only if the engine takes more than 1 s to notice that our dead server's connection is closed, for example behind a slow tunnel. Until 25 December it waited 0.03 s; with a pretended engine that was too short (2 of 2). If ours is the only new one it still tells after 0.03 s.
- If the keeper dies alone, its server goes on without one (*seen*, 3 of 3). A new keeper does not adopt it: it starts a second server beside it, and when the old one dies the engine's own wait applies. If both die, nothing is told and the old wait applies.
- A server that splits itself into several processes has several names, and the keeper knows one process. Run one keeper for each server.
- A machine that loses power or its network tells nobody anything. This is for processes that die.
