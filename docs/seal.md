# The seal

One secret for each namespace. With it a server proves that it wrote something: a saved call, a line in the table of calls, or a message between the actors of the system. This page is the reference for all of them. The code is `runner/seal.c`; `tests/seal/seal.py` is a second one, written from this page. The hash itself is `runner/walls/sha256.c`. It uses the instructions that ARMv8 processors have for it, if the processor says so when the server starts, and plain C otherwise. The bytes are the same.

**Built, with tests:** the seal itself, the reading of `FROZEN_KEY`, and its use in rows (`runner/row.c`), in the table of calls (`calls/calls.c`) and in messages (`calls/letter.c`).

## What it is for

The sums in today's rows find accidents. Whoever can write to a database can compute them again, and then a call goes on with other values. A seal needs the secret. It is made and checked by the server, outside the computer in which the actor's code runs.

## The secret

`FROZEN_KEY=<64 hex digits, 0-9 and a-f>[,<64 more>]...`, at most four. Make one with `openssl rand -hex 32`.

- It comes from outside, the same for every server of the namespace, and another one for each namespace. It is **never** in a database, an image, a log or an error message.
- The **first** secret seals. **All** of them are accepted when something is read.
- The **key number** has 8 bytes and is computed: the first 8 bytes of `HMAC(secret, "frozen-calls key 1")`. Nobody hands out numbers. So a server with a wrong secret says "I do not have this key" and leaves the row alone. With numbers given by hand it could have the right number for the wrong secret, take every good row for a forged one and end its call.
- A server does not start with a text it cannot read as keys. It says what is wrong and never prints the text.
- Child processes that need no key get none, and the guest's memory never holds it. A core dump of the server would.

## The seal: 40 bytes

| Bytes | |
|---|---|
| 8 | key number |
| 32 | `HMAC(K, text)` |

`HMAC` is HMAC-SHA-256 and `K = HMAC(secret, name, namespace)`. `name` is the use, `namespace` the first 16 bytes of the SHA-256 of the namespace's name, as in `runner/owner.c`. Both are written one after the other, without a separator: the namespace always has 16 bytes.

| Use | `name` |
|---|---|
| a saved call (a row) | `frozen-calls row 1` |
| a line of the table of calls | `frozen-calls call 1` |
| a message | `frozen-calls message 1` |
| the reply to one | `frozen-calls reply 1` |

So a seal is good for one use in one namespace. All 32 bytes are compared, in a time that does not depend on them.

Examples, with the secret `000102…1f` (64 digits) and the namespace `default`:

| Use | Text | Seal |
|---|---|---|
| row | `frozen` | `2794d726fb4732132378da737c26c3780e66b40ad8b5ce85eb8bc56c12147299365202f6bfab8dec` |
| call | `frozen` | `2794d726fb4732138fbb3dcaac7cf71691d0c9c62f76cdd3af1ab2422c0f5293f9ff4f6f8cb0a9bf` |
| message | `frozen` | `2794d726fb473213b5d2fd05339ec391747b5e4559c41d9de265237dc909191ea0d2a671bfecf1a6` |
| reply | `frozen` | `2794d726fb473213b9e711bb5ffde7bd7be05292c4274617c25870c0a2bb3fa635d885654a76e6cc` |

A verdict is one of three: **good**; **`other_key`**, this server cannot judge it; **`seal`**, it was changed.

## In a row: format 6

Format 5 (`runner/row.c`, `tools/row/ROW5.md`) with two changes:

- The number in the format word is 6. The kind stays above it: `6 | kind << 16`, 0 for memory and 1 for a frame ([frames.md](frames.md)).
- In place of the 8 bytes of the sum come the 40 bytes of the seal. The text is every byte before it. That covers the owner, image, call, due time, computing time, clocks, answer, and the changes or the frame.

A server with a key writes format 6, one without a key format 5. The order of the checks matters:

| | Check | If not | The row |
|---|---|---|---|
| 1 | letters, format | `format` | stays |
| 2 | length | `too_short` | the call ends as `wall.damaged` |
| 3 | namespace | `other_namespace` | stays. **Before the seal**, because the key belongs to a namespace: a fork would else end every call |
| 4 | the key is here | `other_key` | stays, one line in the log |
| | the key is not here, and the row is not as long as its own fields say | `length` | the call ends as `wall.damaged` |
| 5 | the seal | `seal` | the call ends as `wall.damaged` |
| 6 | everything else, as today | as today | as today |

**A row that was cut or made longer is damaged, whatever keys the server has.** Its last 40 bytes are not a seal, so the key number in them is no key's. The length needs no key: it follows from the kind, the number of changes (or the length of the frame) and the length of the answer. A row of format 5 that is refused for having no seal is judged in the same way. A row whose key is here is judged by its seal, as before. A row that names another namespace or actor, or a stage that this build does not know, is not judged by its length: it may be somebody else's, or have another form, so it stays. A call that ended this way does not come back when somebody puts the missing bytes back. This gives nobody a new power: whoever can cut a row can also delete it, or change a byte in its middle, which has always ended the call. What this cannot tell apart is a row of the right length with a damaged key number: it stays as `other_key`.

What stays keeps the wake-up job, as for another build.

A frame needs its own checks as well. The actor's code hands the frame out, and the server seals whatever it is given. So a seal does not make a frame right, and it is still continued inside a wall.

## In the table of calls

The column `seal` holds the 40 bytes in place of a SHA-256. The text is what `seal()` in `calls/calls.c` hashes today: every other column, texts and blobs with their length before them. The verdicts are as for a row: with `other_key` the line stays and its caller hears "unknown". A row inside the column `place` keeps its own seal.

The length is the mark: a server with the rule of [calls/README.md](../calls/README.md), "Rows of a kind that this server does not know", leaves a line with a seal longer than it knows as it is. One from before that rule ends an open call with such a line as damaged, for good. Whoever changes what the seal covers takes a longer seal.

**Reserved: no kind of seal, now or later, has fewer than 40 bytes, except the plain sum of 32.** So a server may end an open call whose seal is shorter as damaged: something cut it. A length above 40 that a server does not know stays, as a kind that it cannot judge. A keyed seal cut to exactly 32 bytes looks like a plain sum: with a key the line stays as `no_seal`, without one it is damaged.

## In a message

A message is an action that one actor of the system calls on another, such as the watcher's `_store`, `_remove` and `_visit`. Callers from outside can call an action of that name too. The seal tells them apart.

The action gets **two arguments**: the body, a byte string holding what are the arguments today, and the envelope, a byte string of 73 bytes:

| At | Bytes | |
|---|---|---|
| 0 | 1 | 1, the version |
| 1 | 16 | the sender, as in `runner/owner.c` |
| 17 | 16 | random, new for each message |
| 33 | 40 | the seal |

The text of the seal: the first 33 bytes of the envelope; the receiver, 16 bytes; the length of the action's name, 8 bytes, little-endian, and the name; the body.

- The receiver puts **itself** into the text. So a message for one actor is no message for another.
- A bad or missing envelope gets the error `wall.not_allowed` and changes nothing. It never starts a call and never counts as a visit.
- **Whoever sees a message can send it again.** The seal cannot stop that, and there is no time in it, because clocks differ. So the rule for every message: a repeated or a late one must do no harm. `_remove` carries the number of the row it means. A late `_store` or `_visit` costs a visit and nothing else.

**The reply** is a byte string: the seal, then the body. The text of its seal: the random 16 bytes of the request; the sender of the request, 16 bytes; the receiver, 16 bytes; the body. So a reply belongs to one request. This matters: an actor accepts calls because the watcher said "stored". A reply without a good seal counts as no reply, and the sender asks again.

Without a key the watcher (`FROZEN_WATCHER=1`) and requests between actors (`FROZEN_ASKS=1`) stay off. The server starts, and its log says why.

## Changing the secret

1. Give every server `OLD,NEW`. All of them can now read both.
2. Give every server `NEW,OLD`. From now on only the new one seals.
3. Take `OLD` away when nothing sealed with it can come back: after the longest wait plus the days for which answers are kept. An actor that sleeps does not renew its rows. If a row turns up later, it stays with `other_key` and goes on when a server has the old secret again.

Each step must have reached **every** server before the next begins. If step 2 overtakes step 1, calls wait and none are lost.

If the secret was stolen, take it away at once. Calls sealed with it then wait, and somebody has to decide about them.

## Switching it on

This order and "Changing the secret" ran on Rivet's engine as they are written: every call ran once, 2 of 2 runs each, on Linux behind the process wall ([tests/real/RESULTS.md](../tests/real/RESULTS.md), section 24, bb43c74). With step 3 taken while old rows were left, those stood still, 9 of 9, named as `no_seal`.

1. Every server gets a version that knows format 6 and sealed lines in the table of calls, still without a key. A version that does not know sealed lines ends such calls as damaged.
2. Every server gets `FROZEN_KEY` and `FROZEN_UNSEALED=1`. It seals what it writes, and still reads format 5 and lines with a plain SHA-256.
3. When no old rows are left: `FROZEN_UNSEALED=0`, the default. From now on format 5 is refused as `no_seal` and stays.

**Until step 3 the seal protects nothing:** whoever can write a row can write one of format 5. Going back to servers without a key leaves rows of format 6 waiting, as with every newer format.

## What it does not stop

- **An older row of the same call,** put back with its own good seal. The call then does its last steps again. With `FROZEN_CRASHED` such rows lie in the same database, in `_frozen_crashed` ([saved-calls.md](saved-calls.md)): no server reads them as calls, but whoever can write to the database can put one back. Nothing inside the database can notice that when all of it is set back.
- **Removing a row,** or stopping somebody from reading it.
- **An actor's own data.** Only the system's rows are sealed. Whoever can write to the database can still change the tables of the actor.
- **A server that has the secret** and does wrong.

## What to test

Each with a planted mistake that must be noticed: every byte of a sealed row changed; a row of one actor, one namespace or one call put in another's place; a message sent to another actor, under another action's name, or without an envelope; the reply to another request; a server with only the other key, which must leave everything as it is; both orders of changing the secret, with a call that waits across all steps.
