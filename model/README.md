# Models: every order of events, before code

Written for `verify`, the model checker in Blood's packages (Blood 0.0.19).

```sh
BLOOD_VERIFY=/path/to/pkg/verify model/run.sh                 # everything, about a minute
model/run.sh table:planted "handover:short notice"            # some parts
```

A proof here means: all reachable states of a **small** setting were visited. It says nothing about larger settings or about the code. Each planted mistake must be found, and by the named rule. Rule names are those of [docs/contract.md](../docs/contract.md); A15 to A17 are proposals.

| Model | Setting | Rules for the code that came out of it |
|---|---|---|
| `first` | One call, two servers, stops, takeovers, a lost commit reply | Fence, save the write and the place together, record before replying |
| `table` | Two calls, up to three callers, repeats, other input, late requests, cancel, two ways to forget | See below |
| `handover` | Two machines, one computing call and one waiting call, late commits, loss, drains, stops during a drain, alarms outside the actor's storage | See below |

**Table of calls**
1. Look up and insert a number in one transaction.
2. After a doubtful commit of an accept, tell the waiting caller "unknown". The row may not exist, and the next request may bring another input: a caller left waiting then gets a stranger's answer.
3. Cancelling an unknown number leaves a record. Otherwise its delayed request runs later.
4. An answer may be forgotten if a marker with the number stays, or if every request carries a deadline that the server checks and the row is kept until then. The model has one clock for this deadline; two servers whose clocks differ are not covered.
5. A recorded failure is an outcome. A repeat hears it and starts nothing.

**Handover**
1. Every save checks two things in its transaction: the life number, and that the saved place is the one the call started from. The second is needed even with one server: a commit whose reply was given up on can still arrive after the call was read again.
2. The storage's fence and our life number are each enough alone.
3. Register the alarm before the accept is committed. Keep it when it fires. Remove it only under the current life, with nothing open.
4. After a doubtful commit, start a new life and read the rows again before removing the alarm. Otherwise a late accept lands after it, and nothing wakes that call.

5. When an actor is placed on a server again, the server starts a new life, whatever it still remembers of an older one. Every start carries the placement's number, and the storage refuses a start older than the last. The simulator found both; the first is in the model.

**Moving on purpose (drain).** The machine takes no new call and loads none. A waiting call is already in its row, so it can go at once. A computing call goes at its next save, or is cut back to its last one. The machine says "empty" when it holds no call and has given up on or heard about every commit. Only then may another machine start the actor.
- *How long?* For each running call at most one save or one cut, then the report. In time: the limit before a cut, plus the limit for a commit reply, plus the report. Without a cut there is no limit.
- *What does the caller see?* "Moving, ask again with this number", never "failed".
- *The machine stops during the drain.* The same as a loss: the rows are enough. A drain only makes it cheaper.
- *A commit still on its way at the end.* It lands before the new life starts, or is refused.
