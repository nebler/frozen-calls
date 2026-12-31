# Deploying a new version while calls sleep

Sleeping calls go on in the program they began in. The tables are changed by the new version. So a deploy is safe only if the old programs are still there **and** the new tables still fit them.

## Write migrations that fit

- **Every start of an actor runs all migrations again**, from the first (`rivet/rivet.blood`, `Config`). `ALTER TABLE ... ADD COLUMN` works once; at the second start it fails, and the actor cannot start any more. `UPDATE accounts SET total = total * 100` multiplies again at every start.
- **Do not rename or drop** what a sleeping call may still use. Put new things into a new table (`CREATE TABLE IF NOT EXISTS`), and drop the old one in a later version, when no call of an old build is left. Until then old calls still write to the old table: the new version has to read those rows too, or they are lost to it.
- **Do not let a column mean something else.** Give it a new name. No tool can see this one.
- To convert rows, mark which ones are done: `UPDATE accounts SET total = total * 100, unit = 'cent' WHERE unit = 'euro'`. An old call that adds euros still adds the wrong amount.

## The steps

1. **Keep the old programs.** All servers have `FROZEN_IMAGES` set to the same folder, since before the calls began. Delete nothing in it.
2. **Build the new version** and keep `build/images/NAME.elf` and `NAME.elf.map`. With `GUEST_SYMBOLS=1` you can later see where a call of this version waits ([tools/inside](../tools/inside/README.md)).
3. **Get copies** of the actors' databases, all that have sleeping calls (below).
4. **Rehearse** ([tools/rehearse](../tools/rehearse/README.md)), with the servers' `FROZEN_` settings:

       tools/rehearse/build.sh
       python3 tools/rehearse/rehearse.py COPIES IMAGES build/images/NAME.elf

   - Exit code 1, something gets worse: do not deploy. Change the migrations, or wait until the calls have ended.
   - Exit code 3, something is different or could not be tried: look at it with `--details` and decide.
   - Exit code 0: these calls end as they would today. The README of the tool says what that does not cover.
   - To see where in the source a call waits: `python3 tools/inside/inside.py COPY.db`.
5. **Deploy soon after.** Calls that began after the copies were made are not rehearsed. New servers start with the same `FROZEN_IMAGES`, `FROZEN_KEY` and settings.
6. **Look afterwards.** With `FROZEN_ADMIN=1`, `tools/saved.py list NAME KEY` shows an actor's saved calls and whether they can go on. One that nothing can finish can be ended there ([saved-calls.md](saved-calls.md)).
7. **Delete the copies.** They are your customers' data. The rehearsal removes its own.

**Going back** to the old version is not rehearsed: its migrations then run on the new tables. If the new version only added tables, the old one does not notice them.

## How to get a copy

**None of this was tried.** It is what we found in the source of the Rivet version that `setup.sh` fetches; paths are below `build/rivet/`. Neither the engine nor the inspector seems to have a command that hands out the file.

- **Fork the namespace first.** `POST /namespaces?wait=settled` with `{"name": "staging-copy", "fork_from": "production"}` and the admin token copies every actor with its ID, key and database. Nothing runs in the copy as long as no node is connected to it, and production goes on (`docs/actors/content/docs/actors/fork.mdx:117`). The fork holds real data and has to be archived afterwards.
- **Then read the file.** An actor's database is one ordinary SQLite file, `/actor/sqlite/main.db`, in its volume (`engine/packages/sqlite-embedded-filesystem/src/page_protocol/database.rs:1`). The operator command `rivet-engine storage volume read` prints pieces of it as hex (`engine/packages/engine/src/depot_command.rs:371`). It opens the volume as its only owner (`engine/packages/depot-client/src/lib.rs:149`), so do not point it at a running actor. We did not find how to get from an actor's ID to the address it wants. If there are files beside `main.db` (`-wal`, `-journal`), copy them too.
- **Or ask with SQL.** The inspector answers `GET /inspector/database/schema`, `GET /inspector/database/rows` (at most 500 rows at a time) and `POST /inspector/database/execute` (`rivetkit-rust/packages/rivetkit-core/src/registry/inspector.rs:255`). That wakes the actor, so its calls go on meanwhile, and you have to build the file from the answers yourself, with every table, index and trigger.

**Do not connect servers to the fork to try it there.** They would send real requests to whatever your program talks to.
