# Engine settings that matter for tests

For Rivet's engine 3.1.4. Each is an environment variable of the engine; the defaults were read in the source, the effects marked *seen* were seen in our runs. Everything not in these tables is as in `start-engine.sh`.

## Times that decide what a test sees

| Variable (`RIVET__PEGBOARD__...`) | Default | We use | What it does |
|---|---|---|---|
| `NODE_LOST_THRESHOLD` | 40000 ms | 7000 | A server that has said nothing for so long is lost, and its actors may start elsewhere. *Seen*: after a kill, the next start elsewhere came after 13 s with 7000, after 46 s with the default; after a pause 27 s and 60 s |
| `ACTOR_STOP_THRESHOLD` | 30000 ms | 7000 | How long an actor may take to stop when it is told to |
| `ALARM_ACK_TIMEOUT_MS` | 300000 ms | 300000; 10000 in the `awake-` scenarios | A busy actor must answer a raw alarm (`rk_actor_ctx_set_alarm`) within this time, or the engine stops it. *Seen* with 10000. The smallest value allowed is 1000 |
| `ACTOR_STOP_RESEND_MS` | 5000 ms | 200 in the scenarios `steps-low*`, `steps-told-quick`, `steps-told-alone`, `kept*`, `wrongly-told*`; needed for a quick move after the [keeper's](../../tools/keeper/README.md) notice | How often the engine repeats its order to stop an actor. The order to a dead server is lost, and the actor moves when the repeated one is refused. *Cost* (read): one small message per 200 ms for each actor that is asked to stop and has not answered. It must stay below `ACTOR_STOP_THRESHOLD`. Its own effect was not measured |
| `GATEWAY_START_POLL_AFTER_MS`, `GATEWAY_START_POLL_INTERVAL_MS` | 2000 ms | 100 in the same scenarios | How soon, and how often, a waiting request looks whether the actor has started. *Seen*: 2 s less after a notice. *Cost* (read): one read of the actor's state per 100 ms for each request that waits for a start, instead of one per 2 s. 100 is the smallest value allowed |
| `NODE_PING_TIMEOUT` | 15000 ms | default | How old the last sign of life may be for a server to get new actors |

To the larger of the first two the engine adds a fixed 5 s (read), so settings alone do not get below about 6 s (*seen*).

`start-engine.sh` sets only the first of these. Without `ACTOR_STOP_THRESHOLD=7000`, a hung server that still answers the engine keeps its actors for longer.

## Not settings, but they matter as much

- An actor sleeps after 30 s with nothing to do. A repeating job more often than that keeps it awake for ever.
- The shortest repeating job is 5 s.
- One pool name for each test (`RIVET_POOL`), so that tests on one engine do not take each other's actors.
- The first start of a new actor goes to the emptier server. To move an actor with `POST /actors/ID/reschedule`, give the old server more actors first (*seen*: otherwise it may come back to the same one).
- After a server is "ready", wait 3 s before you move an actor to it.

## Only so that several engines fit on one machine

`RIVET__GUARD__PORT`, `RIVET__API_PEER__PORT`, `RIVET__METRICS__PORT` (three free ports), `RIVET__STORAGE__LOG_DIRECTORY` and `RIVET__OBJECT_STORAGE__PRIMARY__FILE_SYSTEM__PATH` (a data folder for each engine), `RIVET__STORAGE__LOG_SHARD__MAX_DISK_BYTES=1073741824`, and in the configuration file `peer_url` and `public_url` with the same ports.
