# The keeper

It runs one server, starts it again whenever it ends, and tells Rivet's engine when the server died. Without that message the engine waits: a silent server may only be slow, so its actors stay with it for `node_lost_threshold` and 5 s more, 45 s with Rivet's defaults. The keeper started the process, so the operating system tells it when the process has ended.

```sh
RIVET_ENDPOINT=... RIVET_TOKEN=... RIVET_POOL=... python3 tools/keeper/keeper.py build/bin/waiter-server ...
python3 tools/keeper/test.py      # twenty-one stories with a pretended engine, then twelve mistakes planted in the keeper; about 20 s
```

It takes the server's own settings and needs Python 3 and nothing else. Set `actor_stop_resend_ms` and the two `gateway_start_poll` times on the engine as in [SETTINGS.md](../../tests/real/SETTINGS.md), or the notice saves less time.

**It speaks to Rivet's engine 3.1.4 and 3.1.5, and to no other version.** On any other engine it still starts your server again, but tells nothing: every death then costs the engine's full wait, 45 s and more with Rivet's defaults. Its log says so each time a server dies: `nothing told: this engine is version ..., and only 3.1.4 and 3.1.5 are known`. Look for that line after every update of the engine.

## What it does

1. Before each start it asks the engine which servers of this pool are connected.
2. It starts the server and keeps looking which new name appears.
3. When `wait` has returned, and never before, it starts the next server at once. At the same time it finds the name that is new and has now gone, and tells the engine that this server stops.
4. The next request for an actor of the dead server moves it. A saved call that nobody asks for goes on when the watcher asks.

| What happens | What the keeper does |
|---|---|
| The server ends with code 0 | Tells nothing: a server that leaves in order has told the engine itself |
| The engine is neither 3.1.4 nor 3.1.5 | Only starts the server again, and says so in one line |
| The engine cannot be reached, or refuses | Says so in one line and goes on. The engine's wait applies |
| No name fits, or two servers of the pool went at the same moment | Tells nothing |
| The server dies again and again | Waits longer before each start, up to 10 s |
| SIGTERM or SIGINT | Passes it on, waits, and ends with the server's code |
| `KEEPER_TELL=0` | Only starts it again |

## What it rests on

- **An internal message of two engine versions.** The keeper connects under the dead server's name with protocol 14 and says what a leaving server says. Rivet does not document this for others. The keeper compares the engine's version before each notice, and `notice.py` asks for protocol 14 by number. In 3.1.5 the protocol's files and the engine's code for this message are the same, letter for letter, as in 3.1.4 (*read*), and the kills were run on both ([RESULTS.md](../../tests/real/RESULTS.md), sections 12 and 28). To add a version, do the same: compare `engine/sdks/rust/envoy-protocol` and what `pegboard-envoy/src/connection.rs` does with `ToRivetStopping`, run `tests/real/run.py 'kept-*' 'wrongly-told-*'` on it, and only then add it to `KNOWN` in `keeper.py`.
- **A new name for every process.** Rivet's library makes a random name at every start (read in its source), so an old notice never meets a new server. The name is not handed to the server or its parent, which is why the keeper has to find it by what appears and what goes. A function in Rivet's C library that returns the name would replace that.
- **The two rules that hold without it.** The engine gives an actor to one server at a time, and it refuses the commits of the one before. A wrong notice costs a move or a reconnection, and does not end a call twice. The runs are in [RESULTS.md](../../tests/real/RESULTS.md).

## Python or C

It stays Python while it is a tool of this repository. It is on no call's path, it takes about 30 MB, and if it fails the engine's own wait applies. Before it is shipped to others it should be C like the runner, so that nobody needs Python beside a single binary. A C version needs:

- `fork`, `exec`, `waitpid` and signals: start, pass on SIGTERM, wait longer after each quick death
- two HTTP requests with a small JSON reader: the version, and the pool's servers page by page
- a WebSocket client that sends one binary message, with TLS. libcurl has both only if it is built with `ws` and `wss`; the one that macOS brings (8.7.1) is not
- the same twenty-one stories and twelve planted mistakes of `test.py`, run against the C program

If Rivet's library returned the server's name, the search for the name, its page reader and the case "two went at once" would fall away. That is worth waiting for before writing the C version.

## Limits

- **A living server that loses its connection when ours dies.** If other servers have come after ours, the keeper waits a moment after the first name has gone. If a second one goes in that time, nothing is told. The wait is three times what its last request to the engine took, at least 0.1 s and at most 1 s: the closing of our server's connection normally takes the same way as the keeper's requests and leaves before them. If ours is the only new one, the wait is 0.03 s. *Seen* on the engine with this wait and two more new servers in the pool: five kills, the engine told 131 to 150 ms after the server's end, each call ended once (Linux, process wall, [RESULTS.md](../../tests/real/RESULTS.md), section 12).
- **A look between the death and its handling.** A process closes its connections before the system says that it has ended. If the keeper's periodic look falls between the two, it no longer finds our name. A new name that has gone therefore stays a candidate for 1 s. If the keeper hears of the death later than that, nothing is told and the engine's own wait applies. If another new server left in that second, nothing is told either.
- **A proxy or a tunnel that holds the closing back longer than it holds requests** breaks that reasoning. Then the living server can be named, and our dead one is not told: the engine's own wait applies to it. The same is true if the closing needs more than 1 s. What a wrong notice does is described above.
- **An actor whose alarm comes due between the death and the notice, and for which nobody asks,** waits as long as without a keeper: the engine's `node_lost_threshold` and 5 s, counted from that alarm, and then the engine's own time to start the actor again (about 46 to 48 s with the engine's defaults, *computed* from the 1.1 to 2.7 s of restart seen with a shorter threshold; nobody has run it at the default). The engine looks for the actor's server once when the alarm is due, and then not again for that time (*read* in the engine's source). *Seen* by another team on the engine with a shorter threshold: such stops take as long as those without any notice (14.5 and 14.7 s after the alarm, 2 stops); with the notice before the alarm it is 1.7 to 2.6 s (3 stops).
  - **How often:** the time until the notice divided by the time between two alarms. With an alarm every 5 s and a notice after 0.17 s that is 3.4 % of the deaths for one actor. It counts for each actor: with 100 actors and 0.1 s, 87 % of the deaths leave at least one waiting (*computed*).
  - **What helps:** the caller that got an error asks again, with the same call number, and keeps asking until it is answered. A request that is open when the notice comes, or comes after it, makes the engine look at once. One that was given up before the notice does not.

  *Seen* by the same team with `lab/beat.py` and the keeper's present wait (Linux, both servers on one machine, `node_lost_threshold` 7 s): 41 stops, and each call ended once. Except in the second row the alarm came due between the death and the notice. Quick settings are those of [SETTINGS.md](../../tests/real/SETTINGS.md): a waiting request looks every 100 ms.

  | | Stops | The actor is back |
  |---|---|---|
  | nobody asks, or the request ended before the notice | 14 | 13.3 to 14.7 s after the alarm |
  | the notice came before the alarm | 4 | 1.2 to 2.0 s after the alarm |
  | a request after the notice, or still open when it comes; quick settings | 15 | 0.1 to 0.6 s after the notice |
  | the same with the engine's own polling times | 8 | 1.6 to 2.3 s after the notice |

  Not run: the engine's default threshold, and this case made on purpose between two machines. Where the time beyond the threshold and the 5 s goes when nobody asks (1 to 3 s) is not known.
- If the keeper dies alone, its server goes on without one (*seen*, 3 of 3). A new keeper does not adopt it: it starts a second server beside it, and when the old one dies the engine's own wait applies. If both die, nothing is told and the old wait applies.
- A server that splits itself into several processes has several names, and the keeper knows one process. Run one keeper for each server.
- A machine that loses power or its network tells nobody anything. This is for processes that die.
