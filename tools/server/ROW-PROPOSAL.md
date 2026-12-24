# Proposal: what a saved call's row must say

Written for the server before format 4. **Now built** (`runner/row.c`, `tools/row/ROW5.md`): the letters and format, namespace, actor, call number, `due`, checked lengths, a name for each refusal, foreign rows stay as they are, and since format 5 a sum over the row (64 bits, against mistakes, not against intent). **Not built, and why it matters:** the build number is still a 64-bit sum (fine against mistakes, not against intent), no life number and no save counter (an old copy of the same row is not noticed; Rivet's rule of one owner has to prevent it). What follows is the proposal as it was.

## Then
The row in `_frozen` is `(id, due, computer)`. `computer` starts with an 8-byte build number, then: answered, computing time, changes, answer. The server compares the build number and nothing else. So it cannot notice:

| Case | What happens today (read in the code, not run) |
|---|---|
| A fork copied the database: another actor, same build | The copy continues the original's calls, so they run twice |
| A copied namespace: even the actor's ID is the same | The same |
| A damaged row | Only a wrong count of changes is noticed. A patch, now in the runner, also checks the changed words |
| Another build | Refused with a log line that does not say which call or which build |

The build number is also a 64-bit sum that is easy to forge or hit by design. That is fine against mistakes, not against intent.

## The row
Keep the table and put labels in front of the content. Fixed sizes, little-endian:

| Field | Bytes | Why |
|---|---|---|
| Letters `FRZN` and format number | 8 | An older server refuses a newer row by name |
| Program number: SHA-256 of the program's memory as loaded, entry point, addresses | 32 | Another build. The same on every kind of machine |
| Start number: SHA-256 of the memory after the start | 32 | Same program, but it started into another state |
| Namespace: SHA-256 of its name | 32 | A copied namespace |
| Actor: SHA-256 of its ID | 32 | A forked actor |
| Call number | 8 | Must equal `id`: a row cannot stand in for another |
| Life number of the actor | 8 | The life that wrote it (rule R1 of the contract) |
| Save counter | 8 | An old copy of the same row |
| Answered, computing time, lengths | 32 | As today, with lengths that are checked before use |
| Changes, request, answer | | As today |
| SHA-256 of everything before | 32 | Damage |

Hashes of the names, because Rivet gives both as text of any length. This is close to row format 1 in `tools/row/ROW.md`, which has 16 bytes each for namespace and actor. If this is accepted, that format gets a second version, so that one reader serves both.

`due` stays a column of its own. It must also be under the seal, or a changed `due` goes unnoticed.

## Where the names come from
`rk_actor_ctx_actor_id` gives the ID. `rk_actor_ctx_client_config_json` gives the namespace's name. That text can hold a token: take the name out and never log the text. Ask for both once, when the actor starts. If either is missing, continue nothing. (Read in the public header, not run.)

An open point: this is the namespace's *name*. If a namespace is deleted and another gets the same name, only the actor's ID tells them apart. The C interface has no namespace ID.

## Order of the checks, one name each
`damaged` (letters, lengths, seal), `format`, `namespace`, `actor`, `build`, `start_state`, `call`. The namespace and actor come before the build, because "this is not your call" matters more than "you cannot run it".

The life number is not a reason to refuse a load. After every restart the row comes from an older life. It is for the save: a server whose life is over must not write.

## What a refusal does
1. The row stays as it is, byte for byte. Nothing else of the actor is stopped.
2. One log line with the reason, the call number and the start of both numbers, for example `one: saved call 41 refused: build 5ae64d5d, this server runs 7c044969`.
3. The call is counted as waiting, so that rule P12 (never skipped in silence) can be checked from outside.
4. `namespace` and `actor`: the copy must never continue them. Whether it may delete them is a decision for the owner of the contract; until then they stay.

## Tests that must turn red first
Run today by `move.py refuse`: another build with the same layout. Three planted faults were noticed: number not compared, refused row deleted, refused in silence.

To add: the same database opened as another actor, and as another namespace; one flipped bit in each field and in `due`; the content of one row under the `id` of another; a cut row. The stand-in (`tests/everypoint/rivet.c`) needs the two functions above for this, with the names taken from the environment.
