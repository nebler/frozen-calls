# Saved calls that hang, and calls that crashed

For whoever runs the server. Everything here is off by default. It was tested with the stand-in for Rivet, not on Rivet's engine.

## The list

A call whose program is gone stays saved, and its actor is woken for it again and again. With `FROZEN_ADMIN=1` the server says which calls an actor has saved:

    export FROZEN_KEY=... RIVET_ENDPOINT=... RIVET_NAMESPACE=... RIVET_TOKEN=...     # as the server has them
    tools/saved.py list counter my-key

    call:5120984460195561233:0c4f...
        can go on here  no: its program is not here  [other_build]
        started 2026-12-30 09:12:44   last saved 2026-12-30 09:12:45   due 2026-12-30 09:22:45
        program 38b7e7f16f2731e6   5416 bytes

- It needs `FROZEN_KEY`. Without a key it stays off, and the log says so. Only whoever has the key can ask: question and answer are sealed ([seal.md](seal.md)).
- It shows calls without a number (`_frozen`) and open and planned calls with one (`_calls`). Of a number it shows only the SHA-256, because whoever knows a number can fetch the answer.
- Asking changes nothing that is saved. It does wake the actor, and never creates one.
- "Can go on here" speaks of the server that has the actor now.
- `unknown` is a time that nobody wrote down: a row of an older server, or of a server without the setting. The times are for people. They have no seal, so whoever can write to the database can change them.
- At most 50 calls in one answer. The tool fetches the next ones by itself.

With the setting on, an actor's first start adds the column `noted` to `_frozen`: when the call came, when it was saved, and the end of the row that this belongs to. Older servers read, continue and write such rows. What they write over shows no time of its last save. Switched off again, the column stays and is not used.

## Ending a call

    tools/saved.py end call:5120984460195561233:0c4f... counter my-key

The first line of a call in the list names it **in the state that was shown**. If it has gone on since, nothing happens and the tool says so.

- What the call wrote before stays. Nothing brings the call back.
- Whoever waits for it hears an error: `wall.ended_by_operator`, or `call.ended_by_operator` for a call with a number.
- The database keeps the same words, in `_frozen_failed` or in the line of the number. They say that a person did it, not who.
- A call that this server cannot judge (another build, another key, a newer form) may still end well on another server. It is ended only with the word that the list shows: `--although other_build`.
- A call that is computing or writing, or is about to start, answers `busy`. A call of another actor, in a copied database, is not ended.
- After the last such call the repeating job goes, and the actor is not woken any more.
- When the tool says that it is not known, list again.

## Why a call crashed

With `FROZEN_CRASHED=n` (1 to 100) each actor keeps the last saved row of its latest n calls that crashed: a trap, the computing time used up, no memory left, a damaged row. Not of calls that failed with an error of their own, and not of those that a person ended.

    _frozen_crashed (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, computer BLOB NOT NULL)

- `computer` is the row as it was in `_frozen`, byte for byte ([seal.md](seal.md)). It is the state of the last save **before** the crash. The copy is made in the commit that removes the call.
- `id` is also the `id` in `_frozen_failed`. `at` is in nanoseconds since 1970.
- No server continues anything from this table.
- If the storage does not take the copy, the call ends without it.
- **Calls with a number are not kept.** Neither is a call that crashed before its first save: there is no row.

The message in `_frozen_failed` then also says what Blood says about the crash:

    the actor crashed in its own computer: division_by_zero in careless:careless.go_wrong at wall/careless/careless.blood:46

It has at most 1,018 letters, and every byte that is not a plain letter becomes `?`. The program has to be built with this version. The caller does not hear it, because such a text can hold data. For a call with a number the record is what callers get, so there the text is only in the server's log.

## Who can read this, and how long it stays

**A crashed call is a copy of the program's memory: inputs, answers of the database, anything that it had read, secrets too.** It is not encrypted. The seal only shows changes.

- Whoever can read the actor's database can read it: whoever Rivet lets query the actor's database, whoever has the engine's storage or a backup or a fork, and **the actor's own program**, which can select from the table like from any other. So do not switch it on where the program shows tables to its callers.
- `tools/saved.py` does not show it, and `FROZEN_KEY` is not needed to read it.
- The text of a crash in the server's log can be read by whoever reads the log, for as long as the log is kept.
- It stays for 7 days (`FROZEN_CRASHED_KEEP_MS`), or until n newer ones came. **An actor that nobody uses keeps it longer:** no actor is woken to delete something.
- Deleting removes the row. The bytes can stay in free pages of the database file until SQLite uses them again, and in backups for as long as those are kept.
- Setting `FROZEN_CRASHED` back to 0 keeps no new ones, and does not delete the old ones. Leave `FROZEN_CRASHED_KEEP_MS` set until they are gone.

## Limits for old records

| Setting | Usual | |
|---|---|---|
| `FROZEN_FAILED_KEEP_MS` | 0: for ever | lines of `_frozen_failed` that are older go |
| `FROZEN_FAILED_MOST` | 0: all | only so many lines stay, the newest |
| `FROZEN_CRASHED_KEEP_MS` | 7 days with `FROZEN_CRASHED`, else 0: no limit | the same for `_frozen_crashed` |

An actor looks when it starts, and after that when a call ends or its job fires, at most once a minute. It removes at most 500 failures and 10 crashed calls each time for each limit, so a long list takes some minutes in which the actor is used. Between two looks there can be more than the limit. No actor is woken for this. Calls with a number have their own time, `CALL_KEEP_MS`.

## The messages

For other tools. The seal and the envelope are those of [seal.md](seal.md), "In a message". The sender is the first 16 bytes of SHA-256("an operator"). Bodies are CBOR.

| Action | Body | Answer |
|---|---|---|
| `_saved` | `[table, after, limit]`. table 0: `_frozen`, 1: `_calls`. limit: 1 to 50 | `{rows, after}`. `after` is null on the last page |
| `_end_saved` | `[table, id, state, number, word]`. number: its hash, or "" | `{end}`, and `here` with `needs_word` and `not_ours` |

A row has `id`, `started`, `saved`, `due`, `build`, `size`, `state`, `here`; one of `_calls` also `number` and `planned`. `here` is `yes`, `stopped`, `damaged`, or the reason in the log for a row that stays. `end` is `ended`, `not_there`, `changed`, `busy`, `needs_word`, `not_ours` or `unknown`.

A message that is sent again by somebody who has recorded it does no harm: the list is sealed for its first sender, and ending needs the same state, which is gone.
