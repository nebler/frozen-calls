# Architecture: Tracing One Numbered Call End-to-End

A 5-minute walkthrough of what happens inside `frozen-calls` when a caller sends a **numbered call** (`[input, {"frozen_call": "..."}]`) that writes to SQLite, waits, survives `SIGKILL`, and returns its single recorded answer after restart.

Every file path and function name below matches commit `22b02cb`.

---

## The big picture

```
Caller (calls/client.mjs)
   │  [input, {"frozen_call": N, "frozen_reply": "value"}]
   ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ Host server process (single thread, C, linked to librivetkit_ffi.a)          │
│                                                                              │
│  1. runner/server.c: main() -> rk_cq_wait()                                  │
│        └─► runner/dispatch.c: event() -> handle(RK_EV_ACTION)                │
│              ├─► calls/calls.c: calls_action() -> enter() -> pump()          │
│              │     └─► inserts open row into _calls (state=0, step=0)        │
│              └─► (unnumbered DURABLE=1 calls instead use _frozen via         │
│                   runner/step.c: next_step() + runner/store.c: store_send()) │
│                                                                              │
│  2. runner/dispatch.c: go() -> runner/wall.c: wall_step()                    │
│        ├─► wall_leave() / reset() restores modified 128-word blocks in W     │
│        ├─► loads c->c[] (changed 64-bit words) into guest RAM W              │
│        ├─► copies input/reply into mail.box (64 KiB mailbox at start of W)   │
│        └─► hv_vcpu_run() enters guest via runner/forget.h (TLBI + clear PAC) │
│                     │                                                        │
│                     ▼  (EL1 guest inside the 1 Apple Hypervisor VM)          │
│             ┌───────────────────────────────────────────────────────┐        │
│             │ runner/boot.S: wall_resume -> Blood actor cell_call() │        │
│             │   actor runs SQLite write -> packages/inside          │        │
│             │   -> runner/kernel.c: wall_door() writes mail.box     │        │
│             │   -> runner/boot.S: wall_ask() (PARK regs, zero regs) │        │
│             │   -> hvc #2  (traps back to host)                     │        │
│             └───────────────────────────────────────────────────────┘        │
│                     │                                                        │
│                     ▼                                                        │
│  3. wall_step() returns W_DOOR; note() diffs W against base, clears dead     │
│     stack below wall_parked (below_stack()), leaving only changed words.     │
│                                                                              │
│     runner/dispatch.c: serve(op=26 SQL) -> calls/calls.c: calls_write()      │
│       └─► ONE SQLite transaction (k->tx):                                    │
│             (a) rk_sql_begin_transaction()          [send_commit -> begun]   │
│             (b) actor's SQL write                   [store.c:send_statement] │
│             (c) serialize changed words + answer    [place.c:place_save      │
│                 -> row.c:row_write() + seal_line()]                          │
│             (d) UPDATE _calls SET step=step+1, place=?, seal=?               │
│                 WHERE number=? AND step=? AND (SELECT life FROM _life)=?     │
│             (e) rk_sql_tx_commit()                  [written -> committed]   │
│                                                                              │
│     Actor then calls Clock.sleep(1h) -> serve(op=27) -> calls_wait():        │
│       └─► UPDATE _calls SET due=T, place=?, seal=?  (VM dropped; no thread)  │
└──────────────────────────────────────────────────────────────────────────────┘
                              │
                   ═══════ SIGKILL ═══════  (VM, RAM, TCP socket vanish)
                              │
┌──────────────────────────────────────────────────────────────────────────────┐
│ New server process starts (same FROZEN_KEY & FROZEN_IMAGES)                  │
│                                                                              │
│  4. Rivet notices old server died (after node_lost_threshold + 5 s, or       │
│     sooner via tools/keeper/). Repeating job _frozen (or a caller retry)     │
│     wakes the actor -> RK_EV_ON_WAKE.                                        │
│                                                                              │
│  5. runner/dispatch.c: handle(RK_EV_ON_WAKE)                                 │
│       ├─► _frozen path: beat() -> AT_LOAD -> store.c:from_row()/row_judge()  │
│       └─► _calls path:  calls_opening() -> bump _life -> read_rows()         │
│             └─► opened() -> known() -> line_whole() + place.c:place_check()  │
│                   └─► runner/row.c: row_read() verifies:                     │
│                         • "FRZN" magic, format, namespace + actor owner      │
│                         • 40-byte FROZEN_KEY HMAC seal (or 8-byte row_sum)   │
│                         • build image ID (images_get() from FROZEN_IMAGES)   │
│                         • wall_fits() bounds on every changed-word index     │
│                                                                              │
│     When `due` arrives: calls_due() -> pump(A_RUN) -> computer()             │
│       -> place.c:place_resume() reloads c->c[] -> go() -> wall_step()        │
│       -> boot.S:wall_resume pops parked regs -> Blood resumes right after    │
│          the sleep, runs final write, calls conclude() -> calls_over()       │
│       -> commits outcome into _calls (state=1 answered, answer=<CBOR>)       │
│                                                                              │
│  6. Caller retries same action with {"frozen_call": N} (or _attach / _peek)  │
│       └─► calls_action() -> insert()/look() finds state=1 -> outcome()       │
│           returns the exact recorded answer without re-running the call.     │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## Step-by-step walkthrough

### 1. Request enters the server (`runner/server.c` -> `runner/dispatch.c` -> `calls/calls.c`)

At startup, `main()` in `runner/server.c` reads environment settings (`settings_read()`), boots the single hypervisor VM (`wall_boot()`), queries the Blood ELF for its actor types and SQLite migrations, appends the runner's internal tables (`_frozen`, `_frozen_failed`, `_frozen_crashed`, plus `_life`, `_calls`, `_askers`, `_known` via `calls_tables()`), registers the factories with `librivetkit_ffi.a`, and loops on `rk_cq_wait()`.

Every Rivet completion is passed to `event()` -> `handle()` in `runner/dispatch.c`. When `RK_EV_ACTION` arrives:
- `handle()` checks for the internal wake-up cron (`_frozen` with `has_scheduled_fire`), optional admin actions (`admin_action()`), and then calls `calls_action()` in `calls/calls.c`.
- Because the caller sent `[input, {"frozen_call": N}]`, `calls_action()` takes ownership:
  - Validates the number (`1`–`200` UTF-8 bytes, not prefixed with `ask:` or `due:`), checks `FROZEN_ACTOR_CALLS` and `FROZEN_ACTOR_BYTES`, hashes `action_name + input` with SHA-256 into `w->input`, and packs the guest start payload via `place_start()` in `calls/place.c`.
  - Feeds the request into the pure-C decision state machine (`calls/decide.c` via `enter()` -> `pump()`).
  - First ensures the actor's repeating wake-up job `_frozen` is confirmed (`A_SET_ALARM` -> `need_job()` in `runner/dispatch.c`), then executes a single `INSERT INTO _calls (...) ... ON CONFLICT (number) DO UPDATE ... RETURNING ...` (`insert()` in `calls/calls.c`). If the number already exists, SQLite returns the existing row instead of starting a duplicate call.

*(Unnumbered calls with `DURABLE=1` skip `calls_action()`, receive a random `k->id`, and use `runner/step.c` + `runner/store.c` to persist rows in `_frozen` instead of `_calls`.)*

### 2. Running in the reset VM (`runner/wall.c`, `runner/kernel.c`, `runner/boot.S`)

There is **one Apple Hypervisor VM and one vCPU per server process**, created once in `wall_boot()` (`hv_vm_create`, `hv_vcpu_create`, `no_debug_registers`). During `wall_boot()`, `warm()` runs the guest ELF's `_start` (`runner/boot.S`) -> `kmain()` (`runner/kernel.c`), which initializes TLS and Blood's runtime, wipes unused stack space (`wipe()`), and traps via `wall_ready()` (`hvc #1`). `warm()` copies the resulting writable RAM into `im->base` and registers into `im->regs` (`regs0`), computes the 64-bit `im->id` hash, and patches the entry PC through `enter_through_us()` (`runner/forget.h`).

When `pump()` dispatches `A_RUN`, `calls/calls.c` calls `go()` in `runner/dispatch.c`, which calls `wall_step()` in `runner/wall.c`:
1. **Reset & load:** If another call was sitting in the VM (`stays != c`), `wall_leave()` -> `out()` -> `reset()` restores every modified 128-word block of `W` back to `base`. Then `wall_step()` writes the call's saved 64-bit word deltas (`c->c[]`) into `W`, copies the input or reply into `mail.box`, and loads `regs0`.
2. **Forget leftovers & enter:** Entering through the host-owned read-only page from `runner/forget.h` (`forget_code()`) clears all 10 pointer-authentication key halves and executes `TLBI VMALLE1IS; DSB ISH; ISB` before re-enabling guest translation and jumping to `wall_resume`. A background `ticker` thread calls `hv_vcpus_exit()` if a turn exceeds `FROZEN_TURN_US` (5 ms), returning `W_PREEMPTED`.
3. **Guest execution & trapping out:** `wall_resume` in `runner/boot.S` pops callee-saved registers (`x19`–`x30`, `d8`–`d15`, `fpcr`, `fpsr`) off the stack and returns into `kmain()` -> `cell_call()` (the compiled Blood actor). When the Blood code runs a SQLite query or `Clock.sleep`, `packages/inside` calls `wall_door()` in `runner/kernel.c`:
   - Copies the request bytes into `mail.box`, records `mail.low = __stack_low` and `mail.parked = &wall_parked`, and calls `wall_ask()` in `runner/boot.S`.
   - The `PARK` macro in `runner/boot.S` pushes `x19`–`x30`, `d8`–`d15`, `fpcr`, `fpsr` onto the stack, saves `sp` to `wall_parked`, zeroes every general and SIMD register, and executes `hvc #2`.
   - Because all live registers are now parked on the stack and every hardware register is zero, **the entire live execution state of the call is just its changed RAM words** (`W[i] != base[i]`).
4. **Diff & stack scrub:** `wall_step()` sees `hvc #2` (`W_DOOR`), calls `below_stack()` to zero unused stack words below `wall_parked`, and `note()` records the `(word_index, low32, high32)` changes (`struct chg`) into `c->c[]`.

### 3. SQLite write + frozen call committed in ONE transaction

`go()` calls `serve()` in `runner/dispatch.c`. For op `26` (SQL):

- **Numbered call path (`_calls`):**
  1. `serve()` calls `calls_write()` in `calls/calls.c`, which notifies `calls/decide.c` (`on_effect(..., SAVED)`) and runs `pump()` -> `commit()` -> `send_commit(..., O_BEGIN)` (`rk_sql_begin_transaction`).
  2. When the transaction handle arrives (`calls_done()` -> `begun()`), `calls/calls.c` executes the actor's SQL inside `k->tx` by calling **`send_statement()` in `runner/store.c`** (which first runs `query_refused()` in `runner/query.c` to reject `BEGIN`/`COMMIT`/`last_insert_rowid()`/`changes()`/`total_changes()`/disallowed `PRAGMA`s and refuses `u64` values above `INT64_MAX` with `sql.integer_too_large`).
  3. When the SQL statement completes (`completed_one()` -> `calls_written()` -> `save()` in `calls/calls.c`), it serializes the frozen call state + the statement's answer into a `"FRZN"` blob via `place_save()` (`calls/place.c`) -> **`row_write()` in `runner/row.c`** (appending an 8-byte `row_sum` or 40-byte `FROZEN_KEY` HMAC seal via `seal_make()`).
  4. `save()` seals all columns of the `_calls` row (`seal_line()`), runs `UPDATE _calls SET ... WHERE number=? AND step=? AND state=0 AND (SELECT life FROM _life)=?` inside the **same `k->tx`**, and `written()` calls `rk_sql_tx_commit()`.
  5. When the actor next calls `Clock.sleep(...)` (op `27`, > 100 ms), `serve()` calls `calls_wait()`, committing `due` and the parked `place` blob to `_calls` and dropping the VM. (With `FROZEN_JOIN_WAIT=1`, `goes_to()` -> `place_ahead()` -> `look_ahead()` in `runner/ahead.c` speculatively runs a copy ahead during step 3 and folds the wait directly into the write's commit.)

- **Unnumbered durable call path (`DURABLE=1`, `_frozen`):**
  Runs the exact same single-transaction invariant through **`runner/step.c` (`next_step()`)** and **`runner/store.c` (`store_send()` + `save()`)**: `AT_BEGIN` (`rk_sql_begin_transaction`) -> `AT_STATEMENT` (`send_statement()`) -> `AT_SAVE` (`save()` -> `row_write()` -> `INSERT INTO _frozen ... ON CONFLICT DO UPDATE` on `k->tx`) -> `AT_COMMIT` (`rk_sql_tx_commit`).

In both paths, **the actor's SQL write and its updated execution state either commit together or roll back together**.

### 4. `SIGKILL`

When the server process is killed with `SIGKILL`:
- The VM, RAM, and open HTTP/WebSocket connection to the caller disappear immediately.
- The caller sees a transport/unknown error (`request_outcome_unknown` / `ups.consumer_closed`).
- The SQLite database holds the exact last committed state: the actor's SQL write and the matching `_calls` (or `_frozen`) row.

### 5. New server wakes the actor, verifies the row, and resumes

Rivet detects the dead server after `node_lost_threshold + 5 s` (or faster if `tools/keeper/` notifies the engine). Either the actor's repeating `_frozen` cron job or a caller retry wakes the actor on a new server process (`RK_EV_ON_WAKE`):

1. `handle(RK_EV_ON_WAKE)` in `runner/dispatch.c` verifies actor ownership (`owner_ask()`), loads `_frozen` rows (`AT_LOAD` -> `hold_page()` -> **`from_row()` / `row_judge()` in `runner/store.c`**), and opens the `_calls` table (`calls_opening()` in `calls/calls.c`).
2. `calls_opening()` increments `_life` and reads open rows (`read_rows()` -> `opened()` -> `known()`).
3. For every row, `line_whole()` verifies the `_calls` row seal (`FROZEN_KEY` HMAC or SHA-256) and `place_check()` (`calls/place.c`) calls **`row_read()` in `runner/row.c`** (the same function `from_row()` calls for `_frozen`):
   - Checks `"FRZN"` magic and format version; unknown future formats/keys are left untouched in the DB (`row_stays()`) so rollbacks don't destroy them.
   - Verifies the 40-byte `FROZEN_KEY` seal (`seal_check()`) or 8-byte checksum (`row_sum()`).
   - Verifies the 32-byte `owner` (namespace + actor ID) so a copied database never resumes another actor's calls.
   - Resolves the 64-bit build image ID via `wall_image_find()` / `images_get()` (loading older build ELFs on demand from `FROZEN_IMAGES`).
   - Runs `wall_fits()` to prove every saved word index lies strictly inside the guest's writable RAM `[BOXALL/8, words)`.
   - A damaged row of a known format is rejected cleanly as `call.damaged` / `wall.damaged` without touching any other call.
4. When `due` arrives (`calls_due()` -> `pump(A_RUN)` -> `computer()` -> `place_resume()` in `calls/place.c`), the call's `c->c[]` word deltas are loaded back into the reset VM by `wall_step()`, `mail.box` receives `0` (the return of `Clock.sleep`), and `wall_resume` restores the Blood stack and registers right after the wait.
5. The Blood actor runs its remaining SQL writes and returns its value. `conclude()` -> `calls_over()` commits the final outcome (`state = 1` answered, `answer = <CBOR>`, or `state = 2` failed with `fault_group`/`fault_code`/`fault_message`) into `_calls` (or folds it directly into the final write's commit via `goes_to()` / `place_ahead()`).

### 6. Caller fetches the recorded answer

The caller (or `calls/client.mjs`) either retries the original action with the same `{"frozen_call": N, "frozen_reply": "value"}` or calls `_attach [N]` / `_peek [N]`:
- `calls_action()` sees `state = 1` (answered) or `state = 2` (failed) in `_calls` (via `insert()` returning the existing row, or `look()` -> `looked()`).
- `outcome()` replies with `{"frozen_call": "answered", "value": ...}` (or `"failed"` with group/code/message). The action never runs a second time. Answers are retained for 7 days (`CALL_KEEP_MS`), while the used number stays in `_calls` permanently (`state = 3` forgotten) to prevent accidental replay.

---

## Why the runner is written in C (and what a Rust rewrite would involve)

### Why C
- **Zero-layer FFI to both sides:** The host links Rivet's C API (`rivetkit.h` / `librivetkit_ffi.a`) on one side and Apple's `Hypervisor/Hypervisor.h` C framework on the other. Writing the glue in C avoided double FFI boundaries and kept compile-test cycles under a second.
- **Explicit single-threaded state machines:** All scheduling, commit tracking, and retry logic lives in plain synchronous C functions (`runner/step.c`, `calls/decide.c`, `runner/queue.c`) with no async runtime, executor tasks, or allocator overhead on the hot path (`~7.4 µs` host overhead around `4.0 µs` guest work in `tests/computer`).
- **Tiny bare-metal guest:** `runner/boot.S` + `runner/kernel.c` give the compiled Blood ELF just enough libc/mailbox stubs (~480 lines of C, ~150 lines of assembly) without pulling in an OS or standard runtime.

### What rewriting the host runner in Rust would involve
If someone wanted to harden or integrate the host runner into Rivet's Rust codebase:
- **Guest side stays untouched:** The VM ABI (`mail.box` layout, `hvc #1..#9` trap codes, `PARK` stack layout, and `"FRZN"` row format) is language-agnostic; `runner/boot.S` and `runner/kernel.c` do not need to change.
- **Host side (~7,300 lines in `runner/` + `calls/`):**
  - Replace `librivetkit_ffi.a` C FFI by linking `rivetkit-core` directly in Rust — eliminating the C completion queue loop, exact error-string matching for refused commits (`commit_refused()` in `runner/store.c`), and the FFI glue in `lab/patches/rivet-alarm-stored.patch`.
  - Keep a small `unsafe` FFI wrapper for `Hypervisor.framework` (`hv_vm_*`, `hv_vcpu_*`) and the `forget.h` instruction page.
  - Port the deterministic state machines (`runner/step.c`, `calls/decide.c`, `calls/watch.c`) and binary codecs (`runner/row.c`, `calls/cbor.c`, `calls/other.c`, `calls/letter.c`) to safe Rust — which would substantially reduce memory-safety risk when parsing CBOR, SQLite rows, and guest mailbox buffers.
  - Re-verify the ported runner against the existing model-checked and fault-injection suites (`sim/`, `tests/everypoint/`, `tests/calls/`, `tests/hostile/`, and `tests/real/`).
