# Frozen calls

An experiment in running every call of a [Rivet](https://github.com/rivet-dev/rivet) actor written in [Blood](https://github.com/anomalyco/blood) inside a reset Apple Hypervisor virtual machine, freezing the call when it waits, and saving its state in the **exact same SQLite transaction** as its database write.

## What this is / What this is not

| What this is | What this is not |
|---|---|
| A heavily tested systems prototype where Blood actor calls run in a fresh address space (one Apple Hypervisor VM per server process, reset between calls) and ordinary actor functions survive `SIGKILL` without being rewritten into replayable steps. | **Not a production security sandbox.** No outside security review has been done, Apple's CPU matrix unit (SME) state is still open between calls ([docs/leftovers.md](docs/leftovers.md)), and Linux has only a test-only process wall, not KVM ([docs/process-wall.md](docs/process-wall.md)). Run only your own code. |
| **One VM per server process**, reset in software between calls (0.95 ms once at process start). Each call gets fresh memory and registers, and a divide-by-zero, OOM, or infinite loop ends only that call. | **Not one VM created per call.** Creating a VM per call would cost ~0.95 ms per call; software reset of one VM per process is what keeps per-call overhead in microseconds. |
| **Microsecond wall numbers** (`11.4 µs` counter call, `15.8 µs` written down) measured on the VM wall alone with a stand-in in-memory database and no Rivet engine. | **Not end-to-end Rivet engine speed.** Through Rivet's engine, calls take milliseconds (disk syncs and network dominate). There is **no fresh speed comparison against stock RivetKit** on current versions. |
| **Exactly-once for the actor's own SQLite database.** With `DURABLE=1` (or a caller-chosen call number), each SQL write and the frozen call state commit in one SQLite transaction. | **Not exactly-once for the outside world.** Events and requests to external services (payments, email, webhooks) can still repeat and need idempotency keys. |
| **Transparently built with coding agents.** The C runner, Blood bindings, tests, and commit messages were written by coding agents under the owner's direction, matching the git history. | **Not an official Rivet or Blood project** and not a production actor runtime (inbound HTTP handlers, WebSockets, connections, and user-written transactions are missing). |

---

## Navigation

| Document | What it covers |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 5-minute walkthrough tracing one numbered call from request to VM, SQLite commit, `SIGKILL`, restore, and answer fetch (plus why the runner is in C) |
| [docs/SIDE-BY-SIDE.md](docs/SIDE-BY-SIDE.md) | Concrete order example (`write -> wait 1h -> ship`) compared across normal Rivet actions, Rivet Workflows, and Frozen Calls |
| [ROADMAP.md](ROADMAP.md) | What works today, what is off by default, what is missing for production, and what is intentionally not planned |
| [docs/computer.md](docs/computer.md) | Full 2026-12-28 microbenchmark methodology, every round, and Wasmtime comparison |
| [docs/rivet-assumptions.md](docs/rivet-assumptions.md) | 32 Rivet engine behaviours our guarantees rest on (and what breaks if they change) |
| [docs/upstream-alarm-note.md](docs/upstream-alarm-note.md) | Draft note with verified measurements for Rivet's schedule alarm acknowledgement race (`rivet#6128` / `rivet#6130`) |
| [docs/leftovers.md](docs/leftovers.md) & [docs/process-wall.md](docs/process-wall.md) | Processor state between calls on Apple Silicon, and the Linux test-only process wall |
| [docs/saved-calls.md](docs/saved-calls.md), [docs/deploy.md](docs/deploy.md), [docs/memory.md](docs/memory.md), [docs/turns.md](docs/turns.md) | Operator tools, live deploys while calls sleep, `GIVE_BACK=1` memory reuse, and `one_at_a_time` turns |
| [runner/README.md](runner/README.md) & [calls/README.md](calls/README.md) | Full runner settings, SQL connection rules, kit coverage, and caller-numbered call protocol |

---

## How it works in four steps

1. **One reset VM per server process.** Each server process boots one Apple Hypervisor VM once (`0.95 ms`) and lends it to one call at a time. Before a different call runs, modified memory blocks are restored from the clean snapshot and the processor flushes address translations and pointer-signing keys.
2. **Requests cross a single mailbox.** Inside the VM there is no OS, no threads, and no syscalls. To touch SQLite, broadcast an event, read the clock, or sleep, the Blood actor writes a request into a 64 KiB mailbox, parks its callee-saved registers on the stack, zeroes all CPU registers, and traps out via `hvc`.
3. **Waiting calls hold no VM and no thread.** While a call waits for SQLite or `Clock.sleep`, only the 64-bit words that differ from its fresh image are kept in memory (`6,824 bytes` counted for a short waiting call, or `334 bytes` with `FROZEN_EXAMPLES=8`).
4. **Database write and call state share one SQLite transaction.** With `DURABLE=1` (or a caller-chosen call number), each SQL write and the serialized frozen call row commit together. After `SIGKILL`, a new server reloads the changed words into its VM and resumes the Blood function right after the write or wait.

For the full line-by-line C/assembly trace with an ASCII diagram, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Settings at a glance

**Important:** Most durability, security-hardening, and optimization features are **off by default**. Starting the server with no environment variables runs calls in the reset VM, but unnumbered calls are **not saved** across crashes.

### Minimum settings to turn durability on

```sh
# 1. Recommended preset for durable runs (turns on DURABLE, EFFECTS, PLANS, JOIN_END, JOIN_WAIT, SKIP_READS, FRAMES, EXAMPLES=16)
FROZEN_PROFILE=durable

# 2. Or turn on minimal durability explicitly (unnumbered calls saved to _frozen; numbered calls always use _calls)
DURABLE=1

# 3. Recommended minimum for durable deploys + tamper detection on saved rows
FROZEN_PROFILE=durable \
FROZEN_KEY="$(openssl rand -hex 32)" \
FROZEN_IMAGES=/shared/path/to/images \
FROZEN_ADMIN=1

# 4. Also close Rivet's first-save alarm race (requires building Rivet's library with lab/patches/rivet-alarm-stored.patch)
FROZEN_ALARM_STORED=1
```

### Key environment variables and build flags

| Setting | Default | Status | What it does |
|---|---:|---|---|
| `FROZEN_PROFILE` | `default` | Core | `durable`: preset enabling `DURABLE`, `FROZEN_EFFECTS`, `FROZEN_PLANS`, `FROZEN_JOIN_END`, `FROZEN_JOIN_WAIT`, `FROZEN_SKIP_READS`, `FROZEN_FRAMES`, and `FROZEN_EXAMPLES=16` (individual flags override; keeps `FROZEN_HTTP=0` and `FROZEN_LOCK_PAGES=0`). In `build.sh`, defaults `GIVE_BACK=1`. |
| `DURABLE` | `0` | Core | `1`: save every unnumbered call with each SQL write and before waits > 100 ms (`_frozen`). `0`: only caller-numbered calls (`_calls`) are saved. |
| `FROZEN_HTTP` | `0` | Opt-in | `1`: enables outbound HTTP (`GET`/`POST`/`PUT`/`PATCH`/`DELETE`/`HEAD`, via `inside.Http` + `libcurl`) with an automatic deterministic `Idempotency-Key` saved before sending and no VM held while waiting. Restrict hosts with `FROZEN_HTTP_ALLOW`; tune timeout with `FROZEN_HTTP_TIMEOUT_MS` (default 30,000 ms). Stand-in tested; response capped at ~64 KiB. |
| `FROZEN_CALL_MEMORY_KB` | `0` | Opt-in | Override guest working memory per call up to `16384` KiB (16 MiB); `0` uses the image default (`128 KiB`, or build-time `GUEST_HEAP` / `GUEST_STACK`). |
| `FROZEN_KEY` | unset | Core | 64-hex-digit namespace secret (up to 4 comma-separated for rotation). Adds a 40-byte keyed HMAC seal to saved rows and server messages instead of a plain checksum ([docs/seal.md](docs/seal.md)). |
| `FROZEN_IMAGES` | unset | Core | Shared folder of `<image-id>.image` files so new builds continue saved calls from older builds ([docs/deploy.md](docs/deploy.md)). |
| `FROZEN_ADMIN` | `0` | Core | `1` (needs `FROZEN_KEY`): enables `tools/saved.py` (list/end stuck calls) and `tools/programs.py` (find/retire unused old images) ([docs/saved-calls.md](docs/saved-calls.md)). |
| `FROZEN_ALARM_STORED` | `0` | Patch required | `1`: wait for Rivet's engine to acknowledge the wake-up alarm before accepting a call. Needs `lab/patches/rivet-alarm-stored.patch` (see [docs/upstream-alarm-note.md](docs/upstream-alarm-note.md)). |
| `FROZEN_EXAMPLES` | `0` | Stable opt-in | Keep up to `N` (max 64) waiting calls per actor as templates so similar waiting calls store only diffs in RAM (`6,824` -> `334` bytes counted). Does not change SQLite row size. |
| `FROZEN_SAVE_BYTES` | `0` | Stable opt-in | Cap saved call row size in bytes; oversized steps roll back and fail with `wall.save_too_large` ([docs/saved-calls.md](docs/saved-calls.md)). |
| `FROZEN_CRASHED` | `0` | Stable opt-in | Keep last saved row of up to `N` crashed unnumbered calls in `_frozen_crashed` (unencrypted memory snapshot — see warning in [docs/saved-calls.md](docs/saved-calls.md)). |
| `GIVE_BACK=1` (build flag) | `0` | Stable opt-in | Build guest images with a reusing/zeroing heap allocator (`runner/memory.h`) so long loops with > 4 KB strings don't OOM and don't retain freed text in saved rows ([docs/memory.md](docs/memory.md)). |
| `GUEST_SYMBOLS=1` (build flag) | `0` | Stable opt-in | Emit `build/debug/<image>/` debug info for `tools/inside` to inspect where a sleeping call is paused and its local variables ([tools/inside/README.md](tools/inside/README.md)). |
| `FROZEN_PLANS` | `0` | Experimental | `1`: transactional single-shot scheduled calls (`after`, `at_time`, `background`) stored in `_calls`. |
| `FROZEN_EFFECTS` | `0` | Experimental | `1`: persist an event with a deterministic ID before broadcasting so clients can deduplicate repeats (`onceEach` in `calls/client.mjs`). |
| `FROZEN_JOIN_END` / `FROZEN_JOIN_WAIT` | `0` / `0` | Experimental | Speculatively fold a call's final delete or > 100 ms wait into the preceding write's commit (1 fewer commit per call/wait; see [docs/ending.md](docs/ending.md), [docs/join-wait.md](docs/join-wait.md)). |
| `FROZEN_SKIP_READS` | `0` | Experimental | `1` (needs `FROZEN_EFFECTS=1`): skip committing after plain `SELECT` statements ([docs/skip-reads.md](docs/skip-reads.md)). |
| `FROZEN_WATCHER` / `FROZEN_ASKS` | `0` / `0` | Experimental | `1` (needs `FROZEN_KEY` + libcurl): watcher actor for numbered calls / durable actor-to-actor asks ([calls/README.md](calls/README.md)). |
| `FROZEN_FRAMES` | `0` | Experimental | `1`: compact compiler-split frame saves (~200–300 bytes). Requires a patched Blood compiler ([patches/blood/](patches/blood/)) not usable with stock Blood ([docs/frames.md](docs/frames.md)). |
| `FROZEN_LOCK_PAGES` | `0` | **Do not enable** | Write-protects untouched guest pages for faster resets. **Off because a test Mac reset itself once while running tests with it; cause unknown.** |

Every limit and default is documented in [runner/README.md](runner/README.md#settings) and defined in `runner/settings.c`.

---

## Verified measurements

### 1. What the VM wall costs (no Rivet engine, stand-in in-memory database)

Measured on 2026-12-28 on an Apple M4 Pro (macOS 26.6.1, mains power, **low power mode on**, load 2.1–3.4, Blood 0.0.23, 5 rounds, medians reported). Raw data: [tests/computer/results-2026-12-28.json](tests/computer/results-2026-12-28.json). Full method and ranges: [docs/computer.md](docs/computer.md).

**Scope:** These numbers measure the VM wall and runner overhead only — **no Rivet engine, no network, and no disk**.

| Metric | Logged 2026-12-28 result |
|---|---|
| One counter call (`increment`), fresh computer, not saved | **11.4 µs** (`4.0 µs` guest work) |
| Same counter call, written down at its statement (as `DURABLE=1` requires; DB time excluded) | **15.8 µs** |
| Creating the VM + vCPU + warm snapshot | **0.95 ms** once per server process (not per call) |
| A call that divides by zero | **7.9 µs**; 2,000 of 20,000 calls crashed, all 18,000 neighbours answered rightly, 1 VM / 1 vCPU total |
| Memory per running computer (`waiter`) | **272 KiB** private + **432 KiB** shared code |
| Waiting short call in server RAM (7-letter text; DB row is extra) | **6,824 bytes** counted (**7,150 bytes** / `~7.15 KB` process growth); **334 bytes** counted with `FROZEN_EXAMPLES=8` (at 20,000 calls: `328` counted / `420` process growth) |
| Throughput, 1 server process (in-memory stand-in DB) | **37,100 calls/s** (`36,500`–`37,400`), or **20,300 calls/s** with every call saved |
| Throughput, 4 server processes (in-memory stand-in DB) | **138,000 calls/s** (`136,900`–`144,000`), or **76,700 calls/s** with every call saved |
| Overhead of closing processor leftovers per computer start | **~0.95 µs** (`~0.85 µs` TLB flush + `~0.1 µs` pointer-auth keys and newer system registers) |

**Comparison with Wasmtime (same Mac, 2026-12-28):** The same counter written in C took **9.4 µs** in this VM wall vs **10.0 µs** in a fresh pooled Wasmtime 52.0.1 instance (**11.4 µs** in Blood in this VM wall). Most of Wasmtime's time went into instance creation (`4.4 µs`) and teardown (`3.5 µs`) on macOS. Linux was not measured, longer-running calls amortize startup cost, and Wasmtime runs on platforms and languages this prototype does not ([docs/computer.md](docs/computer.md#beside-wasmtime-testscomputerwasmrunsh)).

> **Note on retired earlier numbers:** An earlier version of this README quoted a 2026-12-23 `5.02 ms` engine parity row with saving on, an unlogged `2,000`-order kill table on Blood 0.0.19 / kit `cfa0e60`, and a `4,356`-byte frozen-call figure. Those have been retired: `5.02 ms` was measured before a saved call's end was committed ahead of its answer and no longer holds; the `2,000`-order table had no committed raw log; and the 2026-12-28 logged memory measurement is `6,824 bytes` counted (`~7.15 KB` process growth), not `4,356 bytes`. Through Rivet's real engine, each commit waits for a disk sync (~2.8 ms on one actor), and no fresh head-to-head speed comparison against stock RivetKit exists today.

### 2. What ran on Rivet's real engine

Logged fault, recovery, deploy, and operator runs on Rivet engine 3.1.4 (with ownership/keeper checks also repeated on 3.1.5) are recorded in [tests/real/RESULTS.md](tests/real/RESULTS.md) and the demo result files:

- **Crash recovery under random faults** (`tests/real/RESULTS.md` §0): `154` calls under random kills/faults, `31` resumed on another server, all ended once.
- **Caller-numbered calls & retries** (`tools/pool/README.md`, `tests/real/RESULTS.md` §0, §7, §11): `42/42` kill scenarios returned the single recorded outcome to callers; `72/72` actor-to-actor ask kill scenarios completed once at both ends (`FROZEN_ASKS=1`, commit `80f49eb`).
- **Multi-build deploys (`FROZEN_IMAGES`)** (`tests/real/RESULTS.md` §0, §7): builds A -> B -> C -> B completed `16/16` unnumbered calls in 3/3 rounds (graceful and killed) and `12/12` numbered calls (graceful and killed).
- **Alarm race measurement** (`tests/real/RESULTS.md` §0, §13, §32): `8/8` stranded in controlled alarm-drop runs; `13/41` stranded under 32-way load with default settings vs **`0/128`** (`0/64` two-commit + `0/64` joined wait) with `FROZEN_ALARM_STORED=1` + `lab/patches/rivet-alarm-stored.patch`.
- **Operator tools on engine 3.1.4 (Mac)** (`tests/everypoint/operators.py`, 2026-12-31): `tools/saved.py` (list/end calls), `FROZEN_CRASHED`, `FROZEN_SAVE_BYTES`, `tools/programs.py` (count 1,029 actors and safely retire unused images), and deploying `FROZEN_ADMIN=1` on and off all ran on engine 3.1.4 ([docs/saved-calls.md](docs/saved-calls.md)).

---

## Demos

### 1,000,000 isolated calls (`demo/every-point/`)

[demo/every-point/](demo/every-point/) renders 1,000,000 points where every point is one Blood actor call in a reset VM. Three words in the image are deliberate bugs in our own actor code: `21,200` divide by zero, `8,330` exhaust memory, and `1,450` loop forever (stopped at 5 ms). Each fault ends only its own point.

![A recorded run: the points appear as the calls are answered, and three words form from the calls that fail](demo/every-point/film.gif)

In five logged runs on one M4 Pro (2026-12-28, battery, low power mode off, load 7.2–8.3, stand-in in-memory database, no Rivet engine, saving off): **5.0 s median** (`5.0`–`8.1 s`, `199,000 calls/s` across 4 server processes / 4 VMs). Every run verified all `969,020` healthy points against a C control (`0` wrong), all `30,980` marked faults, and compared VM memory against a fresh snapshot `46,098` times (`0` differences). The GIF records one real `6.45 s` run (low power mode on). Full logs: [demo/every-point/results-2026-12-28.json](demo/every-point/results-2026-12-28.json).

### Three crash-recovery demos on Rivet's real engine (3.1.4, Blood 0.0.19)

- **[demo/still-here/](demo/still-here/):** 3,072 waiting Blood calls (one per dot across 48 actors, brightness and coordinates held only in local variables). After `SIGKILL` and a fresh server, all `3,072` saved calls resumed in 3 of 3 runs and `3,071` dots matched the source (the 1 clicked dot divided by zero on purpose after restart). Deleting saved rows before the kill left noise. Every original caller received an error after the kill. A Chrome 159.0.8154.113 browser rehearsal ([demo/still-here/browser.json](demo/still-here/browser.json)) loaded all 3,072 calls and verified the single black hole at slot 1504.
- **[demo/one-line/](demo/one-line/):** One Blood call draws a 3,072-point continuous line with its pen state only in local variables. Killed mid-line, a second server continues from the exact point in another colour: `20/20` runs matched an uninterrupted control point-for-point on one Mac (cuts between points 67 and 2,587, loaded once each). Across two machines (Mac Apple Hypervisor <-> Linux test process wall), all `26/26` kills completed point-for-point: `10/10` each way with the keeper's notice (shared-machine rehearsal medians `3.6 s` Mac->Linux and `5.3 s` Linux->Mac, though the notice did not help in 2 of 20 runs at `14.8 s` and `15.5 s`) and `3/3` each way without it (`15.0 s` and `17.4 s`) ([demo/TIMINGS.md](demo/TIMINGS.md)).
- **[demo/lights-out/](demo/lights-out/):** Five server processes draw 2,000 short lines (`write -> wait -> write`) while four processes are killed one by one. In `20/20` kill orders, all `2,000` lines (`8,000` points) matched the uninterrupted control and all four restarted processes returned to draw new lines. Engine and database stayed up on the same Mac.

---

## Operator, memory, deploy, and inspection tools

The repository includes five tools for operating saved calls in practice:

- **`tools/saved.py`** (`FROZEN_ADMIN=1` + `FROZEN_KEY`): list an actor's saved/planned calls (with start/save/due timestamps and byte sizes) and forcibly end a stuck call (`wall.ended_by_operator`) ([docs/saved-calls.md](docs/saved-calls.md)). Tested on Rivet engine 3.1.4 (Mac).
- **`tools/programs.py`** (`FROZEN_ADMIN=1` + `FROZEN_KEY` + `FROZEN_IMAGES`): scan actors to find which old build images are still needed by sleeping calls, and safely move unused images aside (`remove` / `back` / `delete`) ([docs/saved-calls.md](docs/saved-calls.md)). Tested on Rivet engine 3.1.4 (Mac, 1,029 actors).
- **`tools/rehearse`** ([tools/rehearse/README.md](tools/rehearse/README.md)): dry-run a deploy against copied SQLite databases before shipping, verifying that sleeping calls from old builds still finish under the new version's migrations ([docs/deploy.md](docs/deploy.md)). Tested against stand-in databases; not yet run on databases pulled from a live Rivet engine.
- **`tools/inside`** ([tools/inside/README.md](tools/inside/README.md)): inspect a sleeping call's saved row (requires a `GUEST_SYMBOLS=1` build) to see the Blood source file, line number, and live local variables where it is paused. Tested against stand-in databases; not yet run on live engine data.
- **`GIVE_BACK=1`** ([docs/memory.md](docs/memory.md)): opt-in build flag enabling a reusing, zero-on-free guest allocator (`runner/memory.h`). Keeps long loops with > 4 KB strings from hitting `wall.out_of_memory` and prevents freed strings from bloating saved rows (`~5.9 KB` steady row size vs OOM after 1–6 rounds; adds `~2 µs` guest compute per short call).

---

## Experimental features (off by default)

These exist in the server and test suite behind flags that default to `0`. They are documented as experiments, not production features:

- **Compact compiler frames (`FROZEN_FRAMES=1`):** Saves ~200–300 bytes of live values instead of 5–7 KB of changed memory, enabling cross-architecture resume. Needs a patched Blood compiler ([patches/blood/](patches/blood/)) and hand-written adapters; not usable with released Blood ([docs/frames.md](docs/frames.md)).
- **Commit folding (`FROZEN_JOIN_END=1`, `FROZEN_JOIN_WAIT=1`, `FROZEN_SKIP_READS=1`):** Speculatively runs a copy of the VM ahead to merge the final row deletion or a > 100 ms wait into the preceding SQL write commit, or skips commits on plain `SELECT`s. `FROZEN_JOIN_END` cut 3-round commits from 4 to 3; `FROZEN_JOIN_WAIT` cut 3-round write+wait(150 ms) commits from 7 to 4 (raising 64-way throughput on a single Linux ARM CPU from `42.87` to `64.73 calls/s`, at the cost of a wait potentially ending slightly early after a crash). See [docs/ending.md](docs/ending.md), [docs/join-wait.md](docs/join-wait.md), and [docs/skip-reads.md](docs/skip-reads.md).
- **Transactional planned calls (`FROZEN_PLANS=1`):** `after`, `at_time`, and `background` write a `state = 4` row into `_calls` in the same SQLite transaction as the planning call's step (`114/114` scenarios passed on Mac Hypervisor, `115/115` on Linux process wall, engine 3.1.4; `tests/real/RESULTS.md` §23). Repeating schedules (`every`, `cron`) and programmatic cancel/list are not implemented.
- **Numbered broadcasts & actor-to-actor asks (`FROZEN_EFFECTS=1`, `FROZEN_ASKS=1`, `FROZEN_WATCHER=1`):** Saves events/requests before sending so repeats carry the same deterministic ID (`ask:...`), with client deduplication (`onceEach`) and a pool-wide watcher actor ([calls/README.md](calls/README.md), [docs/effects.md](docs/effects.md)).

---

## How this fits Rivet & Related Work

Frozen Calls is **not a competing actor platform**. It is an alternative runner under Rivet's experimental Blood kit: its C server links the kit's own `librivetkit_ffi.a`, speaks Rivet's actor registry protocol, and stores actor data in Rivet's per-actor SQLite database.

| System | Execution & durability model | How Frozen Calls relates |
|---|---|---|
| **Rivet Blood kit** ([rivet#6112](https://github.com/rivet-dev/rivet/pull/6112)) | OS thread per running/waiting call; full kit surface (HTTP, WebSockets, connections, user transactions, blobs); does not resume calls after a crash. | Frozen Calls links the same C library and runs ordinary Blood actors, trading away inbound HTTP/WS/connections/user transactions to get single-thread waiting calls, fault containment, and crash-resumable functions. |
| **Rivet Workflows** ([docs](https://rivet.dev/docs/actors/workflows)) | Replayable TypeScript `run` function with named `ctx.step` boundaries and version gates; steps must be idempotent because failed attempts are not rolled back. | Workflows is Rivet's production answer for multi-step durable work. Frozen Calls explores avoiding named steps and replay by saving raw call state in the same SQLite transaction as each write ([docs/SIDE-BY-SIDE.md](docs/SIDE-BY-SIDE.md)). |
| **Rivet agentOS & Dynamic Apps** ([agentOS](https://rivet.dev/agentos/docs), [Dynamic Apps](https://rivet.dev/dynamic-apps/docs)) | V8/WebAssembly VMs (~5 ms cold start, ~22 MB active) isolating whole untrusted agents or AI-generated apps with full filesystems and processes. | Much broader and actually built for untrusted workloads. Frozen Calls is narrower and smaller (272 KiB private RAM, native Blood only, Apple Silicon only) and is **not** a security boundary. |
| **DBOS** | Commits step checkpoints in the same Postgres transaction as application writes; requires annotated workflows/steps and replay. | Shares the key idea of committing execution state with application data; Frozen Calls applies it to unannotated functions on per-actor SQLite without replay. |
| **Temporal, Restate, Cloudflare Workflows** | Event-sourced / journaled replay at named Activity or `step.do` / `ctx.run` boundaries; external calls still need idempotency keys. | Production-grade orchestrators across services. Frozen Calls does not compete with them and only guarantees exactly-once inside one actor's SQLite DB. |
| **Cloudflare Agents SDK (fibers), Trigora, Trigger.dev, Golem** | Fibers checkpoint explicitly without automatic closure replay; Trigora (Sept 2026) compiles TS/Python/Rust to ~4 KB resumable continuations; Trigger.dev snapshots whole processes/VMs; Golem replays Wasm logs. | Closest in spirit to saving execution position; Frozen Calls combines unchanged Blood code, a reset hypervisor VM, and same-transaction SQLite commits. |

---

## Limits and known problems

Read this before trusting any behaviour of the prototype.

### Actor & SQLite limits
- **Missing Rivet kit features:** Inbound HTTP handlers, WebSockets, client connections, blobs, streaming responses, repeating schedules (`every`/`cron`), and user-written transactions (`BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `rivet.transaction()`) are refused (`wall.no_transactions` or `wall.not_offered`). Opt-in outbound HTTP (`FROZEN_HTTP=1`, `packages/inside/http.blood`) exists for non-streaming requests up to ~64 KiB (`WALL_BOX`) and attaches a deterministic `Idempotency-Key` saved before sending (tested on stand-ins, not yet on a live Rivet engine). Two kit methods that cannot fail in Blood's kit are silent no-ops: `Context.cancelled()` is always `false`, and `Context.allow_sleep()` does nothing. Full table: [runner/README.md](runner/README.md#what-a-program-can-reach).
- **Connection-scoped SQLite functions:** In saved calls, `last_insert_rowid()`, `changes()`, and `total_changes()` are refused with `wall.use_returning` (use `RETURNING`), because the runner writes `_frozen`/`_calls` on the same connection between statements. Most connection-scoped `PRAGMA`s are also refused (`wall.no_such_setting`); foreign keys remain enforced. Note that the SQL text scanner cannot see those three functions inside views or column defaults, and temporary tables/triggers vanish silently across server restarts.
- **What is now fixed (as of commit `22b02cb`):**
  - `Config.one_at_a_time: true` now works end-to-end across waits and restarts ([docs/turns.md](docs/turns.md)); a call that sleeps for an hour holds out other calls to that actor for an hour.
  - `u64` SQLite bind parameters above `9,223,372,036,854,775,807` are now refused with `sql.integer_too_large` (matching Rivet's kit) instead of being silently stored as `NULL`.
- **Memory and waits:** Each call defaults to `128 KiB` working heap (configurable at runtime via `FROZEN_CALL_MEMORY_KB` up to 16 MiB, or at build time via `GUEST_HEAP`/`GUEST_STACK`), `64 KiB` max request/answer (`WALL_BOX`), and `1 hour` max single wait (`FROZEN_MAX_WAIT_MS`, else `wall.wait_too_long`). Without `GIVE_BACK=1`, allocations over ~4 KB are not freed until the call ends ([docs/memory.md](docs/memory.md)). Use `std.sys.Clock.sleep`, not `std.tasks.sleep`.
- **A frozen call keeps its actor awake.** Actors with sleeping calls do not hibernate in Rivet today.
- **Caller disconnect on crash:** After `SIGKILL` or shutdown, callers get an error even though the call continues. Only caller-numbered calls (`[input, {"frozen_call": "..."}]`) can be retried idempotently or fetched via `_attach`/`_peek` ([calls/README.md](calls/README.md)). Unnumbered retries re-run (`84/111` cases in `run.py retry`).

### Security, isolation, and operational gaps
- **Not safe for untrusted code:** No external security audit. Our own hostile guest ([tests/hostile/](tests/hostile/README.md)) previously broke isolation three ways on an M4 Pro (including guest page tables leaking TLB translations into `94`–`99.6%` of subsequent calls) — those three are fixed, along with debug registers and pointer-auth keys. **Still open:** Apple's matrix unit (SME) state probably persists across calls and could crash an honest next call; the matrix test and full system-register sweep have not yet run on a Mac; caches/timing are out of scope ([docs/leftovers.md](docs/leftovers.md)). The Linux process wall (`runner/walls/process.c`) passed 18 escape attempts on one host but relies on seccomp + the host kernel and is for testing only ([docs/process-wall.md](docs/process-wall.md)).
- **32 unconfirmed Rivet engine assumptions:** Correctness depends on engine behaviours read in Rivet's Rust source rather than public API contracts (including fencing old owners, exact error-string matching for refused commits, and an internal protocol-14 message in `tools/keeper/`). Most were tested only on engine 3.1.4 ([docs/rivet-assumptions.md](docs/rivet-assumptions.md)).
- **Schedule alarm race (`rivet#6128` / `rivet#6130`):** Rivet confirms a repeating wake-up job before the engine acknowledges its alarm; a `SIGKILL` in that window stranded `13/41` saved calls under heavy load (`0/128` with `FROZEN_ALARM_STORED=1` and `lab/patches/rivet-alarm-stored.patch`). See [docs/upstream-alarm-note.md](docs/upstream-alarm-note.md).
- **Rolling back below commit `b83f0d9` destroys sealed/planned calls:** Never enable `FROZEN_KEY` or `FROZEN_PLANS=1` while any server older than `b83f0d9` can still receive actors (older servers mark unknown formats/seals as `damaged` permanently).
- **Call-number operational traps:** Numbers are bearer secrets (use 16 random bytes, not `order-17`), stay in `_calls` forever (answers expire after 7 days), and a long numbered call blocks other numbered calls to the same actor until it finishes or waits > 100 ms ([calls/README.md](calls/README.md)).
- **Other limits:** An actor's commits serialize (`1,000` simultaneous saved calls with a 25 ms distant engine took ~4 minutes for the last caller, capped at 64 in-flight DB ops per actor; [docs/many-calls.md](docs/many-calls.md)); `_frozen_failed` grows unbounded unless `FROZEN_FAILED_KEEP_MS` or `FROZEN_FAILED_MOST` is set; power loss and multi-machine engine clusters were never tested.

---

## Run it

Requires an **Apple Silicon Mac**, [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23), Rust, Zig 0.16 or 0.17, LLVM and LLD (`brew install llvm lld`), Python 3, and ~10 GB free disk space.

```sh
tools/blood.sh install    # installs Blood 0.0.23 + verify into build/blood-0.0.23 (SHA-256 checked)
./setup.sh                # downloads Rivet's kit and builds librivetkit_ffi.a
tools/blood.sh ./build.sh
build/bin/hello           # no engine or database needed: one call freezes & resumes, 1/1001 crashes
```

Stand-in tests (no Rivet engine needed):

```sh
tools/blood.sh ./check.sh          # full offline check suite (~5 minutes)
build/bin/standalone calls 1e5     # counter loop; check for "wrong 0" and "crashed: 0"
python3 tests/everypoint/run.py    # stop/restart at every step (~4 min; STEP=9 is faster)
```

Real Rivet engine tests (run any Blood kit example once with `RIVETKIT_ENGINE_AUTO_DOWNLOAD=1` to fetch the engine):

```sh
./start-engine.sh                                      # terminal 1
DURABLE=1 python3 tests/chaos.py server 600 20 3       # terminal 2: 600 orders, 20 actors, 3 kills
```

---

## Where things are

| Path | What it is |
|---|---|
| `runner/wall.c`, `runner/forget.h` | Apple Hypervisor VM lifecycle, software reset, changed-word diffing, TLB/key flush |
| `runner/kernel.c`, `runner/boot.S`, `runner/link.ld` | Bare-metal guest runtime, register parking (`PARK`), `hvc` mailbox |
| `runner/server.c`, `runner/dispatch.c`, `runner/step.c`, `runner/store.c`, `runner/row.c` | Single-threaded Rivet server, state machine, same-transaction SQLite persistence, row checksum/HMAC seal |
| `calls/` | Caller-numbered calls (`_calls`), idempotent retries, `_attach`/`_peek`/`_cancel`, watcher, actor-to-actor asks |
| `runner/walls/process.c` | Linux ARM64 test-only seccomp/ptrace process wall |
| `packages/inside/`, `packages/outside/` | Blood guest bindings to mailbox doors, and host bindings |
| `tools/` | `saved.py`, `programs.py`, `rehearse/`, `inside/`, `keeper/`, `pool/`, `blood.sh` |
| `tests/` | `computer/` (benchmarks), `everypoint/` (fault & mutant suites), `hostile/` (isolation attacks), `real/` (Rivet engine runs) |
| `demo/` | `every-point/`, `still-here/`, `one-line/`, `lights-out/` |

---

## Licence

[Apache License 2.0](LICENSE). `packages/inside/raw.blood` contains conversion code adapted from Rivet's kit under the same licence ([licenses/rivet-Apache-2.0.txt](licenses/rivet-Apache-2.0.txt)). `patches/` holds small patches applied to a fresh download of Rivet's kit by `setup.sh`.
