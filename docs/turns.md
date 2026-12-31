# Actors whose actions take turns

`Config.one_at_a_time: true` in Rivet's kit means: the actor's actions run one after another, in the order in which they came. Until 31 December 2026 this server read the setting and ignored it, without a word. Now it holds here too, and it reaches further than in the kit, because a call can live longer than its server.

**What counts as one turn:** a call from its first step to its end. Also while it waits, for a second or for a day, and also after its server has died and another one goes on with it. The next call begins only when the caller of the one before has its answer.

**Who stands in the line:** calls without a number, new calls with a number of their caller, planned calls whose time has come, and actions of Rivet's own schedule. One line for all, in the order in which they came. A planned call comes at the time for which it was planned.

| What | What happens |
|---|---|
| The server dies | Saved calls go on first. Calls in the line had written nothing: their callers hear that the server is gone, as for any call that had not begun, and nothing of them ever runs. With a number the caller asks again |
| The server is told to leave | The line moves on for as long as the call before it can still end here. Then who still waits hears `wall.not_started`: nothing of it was run. With a number: `call.unknown`, ask again |
| A caller has waited longer than `action_timeout_ms` | It hears so, and its call never begins. Rivet tells it if the call has no number |
| Somebody asks again with the number of a call that is over | Gets its answer at once, also while another call is under way |
| Somebody asks again with the number of a call in the line | Both wait for that one call |
| A saved call cannot go on here: its program or its key is missing, or a newer server has written it | **It holds the line up**, because it is half done and the next call would see that. The log names it. Bring the program back ([deploy.md](deploy.md)) or end it ([saved-calls.md](saved-calls.md)) |
| Several calls are open when a program with the setting starts for the first time | All of them go on together. New ones wait for all of them |
| A call asks its own actor | It waits for itself, until its deadline. The kit says the same of its own turns |

**What it costs.** An actor with the setting does one call at a time, waits included: one call that waits an hour keeps all others out for an hour, and most of their callers will be told that their time is over. Use it for short calls. Without it, one SQL statement is still always whole. An actor without the setting is served as before, with no request more. With it, a new call with a number that has to wait asks the database one question first: whether the number is new.

The limits of an actor count its line too: `FROZEN_ACTOR_CALLS`, and `FROZEN_ACTOR_BYTES` with the inputs that wait there. Several requests with one number and a large input each hold theirs until the call begins.

**Where it is:** `runner/dispatch.c` ("actors whose actions take turns"), `calls/calls.c` (`calls_busy`, `calls_turn`, `calls_take_turn`). `calls/decide.c` and the models know nothing of it: a call in the line does not exist for them yet.

**How it is tested:** `tests/everypoint/turns.py` against the stand-in. And `tests/calls/turns.sh` builds a server that gives every actor the setting; `TURNS=1 SERVER=build/bin/calls-turns tests/calls/run.py` then plays the stories of numbered and planned calls and also judges that no two calls are open at once. Four modes have stories that go wrong there and have to, because they ask for the opposite: `unknown` and `hidden` (a row that cannot be judged must hold nobody up), `crowd` (others get in beside a long call), `inputs` (one input many times counts once) and in `later` those where a planned call must start while another is open. Everything else is green. `TURNS=1` with the ordinary server must go wrong nearly everywhere: that is the control.
