# The shorter ending for calls with a number that wait before they answer

**Considered on 25 December 2026 and not built.** Three reasons:

- **It helps few calls.** Only a call that ends with a wait of at most 100 ms saves a commit, and it saves one. A call that answers right after its last write joins its end already, also if that is its only write.
- **It opens a way to break A11 that no test can close.** Older servers do not know the rule, so it holds only if an operator takes the steps of a rollout and of a rollback in the right order. A mark on the row would not help: an older server then has no answer at all for as long as it has the actor.
- **Other work may gain more.** Where the time of a saved call goes is being measured. The largest part of that comes first.

It is worth coming back to if programs that end with a short wait turn out to be common, and the commit saved is a large part of what their callers wait for. The rest of this page is the design as it would be built. Code read at 80b1222.

A call with a number already records its end in the commit of its last write if it answers right after it (`place_ahead` in `calls/place.c`). If a wait of at most 100 ms stands between the two, it pays one more commit. For calls without a number `runner/ahead.c` joins such an end (`docs/ending.md`, with `FROZEN_JOIN_END`), and `docs/ending-judged.md` says what a call with a number needs besides: the row says when the wait is over, and nobody tells the answer before. This page says how, what older servers do with such a row, and which tests it takes.

Labels: **ran** (stand-in on Linux, no Rivet), **read** (in the code), **inferred**.

## In short

- The end of the wait is saved in the column `ended`, in the commit of the last write. No new column, and no other meaning: that is when the call ends.
- All answers from the table leave through one function, `outcome` in `calls/calls.c`. It holds an answer until `ended`, at most 100 ms. `decide.c` does not change.
- **Recommended: way (a)**, no mark on the row, and the setting on only when every server has the build. If the order is wrong, somebody can hear the right answer up to 100 ms early. With a mark, a wrong order makes a recorded answer unreachable for as long as an older server has the actor.
- It saves one commit and one request for each call that ends this way, and nothing for others.

## The row

**Written** in `save` (`calls/calls.c`), in the transaction of the last write, as today: outcome, state 1 or 2, step + 2. New: `ended` is `saved` plus the waits that the copy of the call passed on the way to its answer. `saved` stays the time at which the server wrote the row. For every other end both are equal, as now.

Why not `due`: it is 0 in every ended row today, so a time there would be a new meaning. An older server ignores both alike (ran, below).

**The copy** passes waits of at most 100 ms together, the same limit up to which a wait is never saved (`runner/dispatch.c`, request 27). Any other request ends the attempt: a write, an event, another actor, a planned call, a clock. So nothing that leaves the actor can be skipped (A22), and a program that measures its wait is not joined (A11).

**Held** in `outcome`: if `ended` lies ahead, the request waits in a list of the table with a copy of the outcome, and one timer wakes the first. The time held is the smaller of "until `ended`" and 100 ms. This limit is no guess: all waits together were at most 100 ms when the row was written, and the row was there before it was read. So a server whose clock is behind does not hold for hours.

### Who reads an ended row

| Reader | Where | What it does while `ended` lies ahead |
|---|---|---|
| The caller of the call itself, and everybody who joined it on this server | `pump`, `A_REPLY` | held |
| The same number again, after a restart or a move | `written` (the row that the insert returns), then `A_REPLY` | held |
| `_attach` | `looked` | held |
| `_peek` | `looked` | not held: `call.running`, "not ended yet", as for any open call. Whoever only looks does not wait |
| `_cancel` | `end_calls`, then `looked` or `A_REPLY` | too late to cancel. It hears the recorded end, held |
| Another actor that asks (`ask:`) | the same ways as the first two, with a seal on the reply | held. So its own step with this answer cannot come early either |
| `_needed` (does the asker still need an answer?) | `needed` | not held. It tells no answer, only that the asker has ended, and that is recorded |
| `_thanks` | `begin` | nothing to do: whoever says thanks has heard the answer |
| Forgetting after 7 days | `sweep` | nothing to do: it asks for `ended` long ago |
| Another input under the number | `A_REPLY`, `conflict` | not held: it says nothing about the outcome |

### What changes in the code

| Place | Change |
|---|---|
| `calls/place.c`, `place_ahead` | goes on over short waits and returns their sum, with `runner/ahead.c` as the model. Unlike there, a failure counts as an end too, as it does today for calls with a number |
| `calls/calls.c`, `ends_here`, `save`, `end_line` | take the sum into `ended` |
| `calls/calls.c`, `outcome`, `looked` | the hold; `running` for `_peek` |
| `calls/calls.c`, `calls_due` | a second timer beside the one for planned calls |
| `calls/calls.c`, `shut`, `calls_closing` | who is still held when the actor closes here hears "unknown" and asks again. The next server holds the rest |
| `runner/ahead.h` | the limit of 100 ms in one place, also for request 27 |
| `runner/settings.c` | nothing: `FROZEN_JOIN_END` counts for both kinds of calls. Joining **without** a wait stays as it is, without a setting |
| `calls/README.md`, `docs/contract.md` | the row, the transitions, the order of steps below |

**Reading does not depend on the setting.** Every server of the new build holds, whether it writes such rows or not. Otherwise switching the setting off would be a rollback too.

**`decide.c` stays as it is.** For the decisions the call is over with the commit. The next call of the actor starts at once and not after the wait. Two things have to be kept in mind: a held request counts in `a->calls`, so the server does not remove the job meanwhile (read; that Rivet lets an actor with an open request stay awake is not checked here), and leaving a server can take up to 100 ms longer (A17).

## Servers from before the build

Three forms of an ended row were put before two older builds, the one with the rule for unknown rows (c7467c5, without a key) and 8cdbf0a (with a key and without). All gave the same (ran):

| Row | The same number again, `_peek`, `_cancel` | The row | The job | Nine days later |
|---|---|---|---|---|
| `ended` 100 ms ahead | the right answer, 100 ms early | unchanged | goes | forgotten, as usual |
| `due` 100 ms ahead | the same | unchanged | goes | the same |
| a new state (5) | "unknown", every time | unchanged | **stays** | **still there, still "unknown", the job still set** |

With 500 rows of state 5 in one actor, one start read and named all 500 (ran). An older server counts them as open calls, and it reads open calls whole, with their answers.

### (a) No mark. The setting is on only when every server has the build

| | |
|---|---|
| **To switch on** | 1. The new build on every server, setting off. 2. Make sure that no older server is left. 3. The setting on, in any order of servers |
| **To go back** | 1. The setting off on every server. 2. Wait until the last server that had it on has stopped or restarted, and then a second. 3. The older build |
| **On too early, or back without step 1** | If an actor moves to an older server within 100 ms after such an end, and somebody asks there within these 100 ms, they hear the recorded answer early. It is the right answer, and it is the same for everybody. A11 is broken for them; A1 to A10 and A22 hold (inferred from the table above). A server that dies cannot cause it with Rivet's default settings: the actor moves only after some 45 s. An orderly move, or a quick restart, can |
| **How long the harm lasts** | 100 ms for each call. No row stays behind that an older server cannot read, so nobody has to repair anything |
| **Can a test catch the wrong order?** | A test can show what it does: the mode `back` with the setting on. Whether an operator kept the order no test can see, and neither can a server: older ones do not say what they know |

### (b) A mark that an older build cannot judge

The mark has to be a new state, 5 and 6 for answered and failed. Another length of the seal will not do: a build from before the rule for unknown rows says "unknown" to it but forgets the answer (ran on ebea085, `calls/README.md`).

| | |
|---|---|
| **To switch on** | The same first step as in (a), or answers are unreachable while both builds run. The order is no less important, only the harm of a wrong one is another |
| **To go back** | 1. The setting off. 2. Turn every row with the mark into a plain one: each actor that has some must be started by a server of the new build. 3. The older build |
| **The wrong order** | A call that has ended, and perhaps has told its first caller so, is "unknown" to everybody else until a newer server has the actor. Another actor that asked for it waits until its deadline, an hour by default, and then goes on with `call.deadline` although the answer is there. The job of the actor stays and starts it every 15 s |
| **How long the harm lasts** | after a rollback: until somebody goes forward again. Such rows are not forgotten either |
| **Can a test catch the wrong order?** | The same as in (a) |

Its costs without any mistake:

- **The mark stays.** Taking it off after 100 ms is a commit of its own, the one that was to be saved. It could be taken off with the next commit of the actor. But the seal covers the state, so the server has to seal the row again, with one more statement in that transaction, and the last call of an actor keeps its mark until the actor has something to write.
- **More places know states.** The index and the query of open rows (`state NOT IN (1, 2, 3)`) would take these rows for open ones, so the new build needs another index. So do the sweep, `_thanks`, `known`, `cell`, the checkers of the final database and the tests.

### Recommendation: (a)

The rule "a change must show" (`calls/README.md`) protects rows that an older server would harm for good. This one it does not harm: it reads the right outcome, writes nothing, and the difference is over after 100 ms. (b) trades up to 100 ms too early for an answer that does not come at all, and it does not free the operator from an order of steps: going back even needs one more.

What makes the unchecked order in (a) bearable:

1. The build comes with the setting off. The default changes only in a later version, so whoever goes from one version to the next has the right order without knowing of it.
2. A server says in its first lines of log that it writes such ends, so an operator can search for it.
3. The contract says the exception where it belongs: A11 holds for held answers if every server has the build. With an older one beside it, a recorded end may be heard up to 100 ms early.

If that exception is not acceptable at all, the better choice than (b) is not to build this: one commit for the calls that wait shortly before they answer is all there is to gain.

## Tests and planted faults

All of them before the code. New mode `ending` in `tests/calls/run.py`, with a test program that writes, waits for a short time and answers, and variants of it: two waits together below and above 100 ms, a failure after the wait, a clock, an event or a write after the wait.

| Test | Planted fault that must turn it red |
|---|---|
| Stopped at every moment, and with every commit lost or refused; then the same number, `_attach`, `_peek`, `_cancel` at a second server, at 0, 50, 99, 100 and 101 ms. Nobody hears the answer before `ended`, everybody hears the same one | **`RecordedEndIsToldAtOnce`**, as in the model: `outcome` does not look at `ended` |
| The same, and the first caller on the same server | the end is told right after the commit |
| `_peek` during the hold hears "running" | it hears the answer; it waits |
| `_cancel` during the hold hears the recorded end, and the row does not change | the cancel is written over the end |
| Two callers held at once, two calls with different times | the timer is set for the last one only; a held request is lost |
| The answer is held but the actor's next call starts at once | the hold blocks the actor |
| Waits of 60 and 60 ms are not joined; 60 and 40 are | the limit counts for each wait alone |
| A clock, an event, a planned call, another actor after the write: not joined | the copy goes on over any request |
| `ended` is `saved` plus the waits, and the history has the same time | `ended` is the same as `saved` |
| A second server whose clock is an hour behind answers within 100 ms | the hold has no limit |
| Sleep and leaving during the hold: the job stays while a call is open, who is held hears the answer or "unknown", never nothing | the actor goes to sleep with a held request; held requests are forgotten when it closes |
| Setting off: no end after a wait is joined, but such a row from another server is held | the hold depends on the setting |
| Too large for one transaction: the program hears it as today, `ended` is not kept from the attempt | the time of the attempt stays |
| Mode `back`: such rows before the older build. It answers, changes nothing, and is early by 100 ms at most | none, it runs an old build. It fails if the answer is another one, or the row changes |
| Between actors (`between.py`, mode `ending`): the asked call ends this way and is stopped, moved, or its reply is lost. The asker's row with the answer is not written before `ended` | the hold leaves out sealed requests |

**In the checker** (`history/`, not ours): the line `ended` gets `due_ns`, the end of the wait, and A11 also says that no `replied` of this call stands before it. Without that a history cannot show the fault, only the mode's own test can. **In the model:** `model/ending` has the row, the hold and `RecordedEndIsToldAtOnce` already. It does not have `_peek`, a cancel, or an asking actor. The first two change nothing in the table, and the third should be added before the code.

## What it saves

Commits of one more call in an actor that is awake, and requests to the library in brackets. The first five rows were counted in the stand-in at 52d100c, the others follow from the code. Not a measurement of time, and not Rivet's engine.

| Call with a number | Now | After |
|---|---:|---:|
| three writes, answer (a wait of up to 100 ms between writes changes nothing) | 4 (13) | 4 (13) |
| the same with a wait of 150 ms after the first write | 5 (14) | 5 (14) |
| three writes, then a crash | 5 (14) | 5 (14) |
| two writes and three numbered events, events last | 7 (13) | 7 (13) |
| a write, a planned call, a write; and that call with its three writes | 7 (26) | 7 (26) |
| **three writes, a wait of up to 100 ms, answer** | **5 (14)** | **4 (13)** |
| **one write, a wait of up to 100 ms, answer** | **3 (6)** | **2 (5)** |
| **a planned call with three writes and such a wait** | **4 (13)** | **3 (12)** |
| three writes, a wait of more than 100 ms, answer | 6 (15) | 6 (15) |
| a write, a question to another actor whose first reply is the answer, a write, answer (the asker's side) | 5 (11) | 5 (11) |

So it only helps programs that end with a short wait. The price: after **every** write that a short wait follows, the copy now computes up to the next request, and if that is another write, the work is thrown away.
