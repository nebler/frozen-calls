# Roadmap & Project Status

Frozen Calls is a **finished systems prototype** and public technical record, not a production product. This document states honestly what works today, what is experimental/off by default, what is missing before production use, and what is intentionally out of scope. It is not a delivery schedule.

---

## Status at a glance

### 1. What works today

| Area | Current state | Evidence / Docs |
|---|---|---|
| **Apple Silicon reset VM wall** | One Apple Hypervisor VM per server process, software-reset between calls (`11.4 µs` counter call, `15.8 µs` written down, `0.95 ms` one-time VM creation; stand-in DB, no engine). Faults (`div0`, OOM, infinite loop) stay inside the failing call. | [docs/computer.md](docs/computer.md), [tests/computer/results-2026-12-28.json](tests/computer/results-2026-12-28.json), [demo/every-point/](demo/every-point/) |
| **Same-transaction SQLite durability** | With `DURABLE=1` (unnumbered `_frozen`) or caller-chosen call numbers (`_calls`), every SQL write and the frozen call state commit in one SQLite transaction. Verified across `SIGKILL`, pauses, and graceful handovers on Rivet engine 3.1.4. | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [tests/real/RESULTS.md](tests/real/RESULTS.md), [demo/still-here/](demo/still-here/), [demo/one-line/](demo/one-line/), [demo/lights-out/](demo/lights-out/) |
| **Caller-numbered idempotent calls** | `[input, {"frozen_call": N}]`, `_attach`, `_peek`, `_cancel`, and `calls/client.mjs` give one recorded outcome across retries and restarts. | [calls/README.md](calls/README.md) |
| **Keyed row sealing (`FROZEN_KEY`)** | 40-byte HMAC seal over saved rows and server-to-server messages, with key rotation (`FROZEN_UNSEALED=1` rollout path). | [docs/seal.md](docs/seal.md) |
| **Multi-build deploys (`FROZEN_IMAGES`)** | New servers continue older builds' sleeping calls on their original ELF images; newer row formats/seals are preserved by servers from `b83f0d9` onward. | [docs/deploy.md](docs/deploy.md), [runner/README.md](runner/README.md#programs-of-older-builds) |
| **Turns (`Config.one_at_a_time`)** | Actors with `one_at_a_time: true` serialize calls end-to-end across waits and restarts (fixed in `22b02cb`). | [docs/turns.md](docs/turns.md) |
| **SQLite integer bounds** | `u64` bind values above `INT64_MAX` are refused with `sql.integer_too_large` matching Rivet's kit (fixed in `af2f57d`). | [runner/README.md](runner/README.md#what-a-program-can-reach) |
| **Operator, memory, deploy & inspection tools** | `tools/saved.py` (list/end calls), `tools/programs.py` (count/retire old images), `FROZEN_SAVE_BYTES`, `FROZEN_CRASHED`, `GIVE_BACK=1` reusing/zeroing allocator, `tools/rehearse` (offline deploy check), `tools/inside` (inspect paused call). `saved.py`, `programs.py`, size cap, and crash capture ran on engine 3.1.4 (Mac). | [docs/saved-calls.md](docs/saved-calls.md), [docs/memory.md](docs/memory.md), [docs/deploy.md](docs/deploy.md) |
| **Outbound HTTP, >128 KiB memory & durable preset** | Opt-in outbound HTTP (`FROZEN_HTTP=1`, `packages/inside/http.blood`) with deterministic `Idempotency-Key` persisted pre-send and host allowlist (`FROZEN_HTTP_ALLOW`); configurable per-call memory ceiling up to 16 MiB (`FROZEN_CALL_MEMORY_KB`, `GUEST_HEAP`/`GUEST_STACK`); one-flag durable preset (`FROZEN_PROFILE=durable`). Verified on stand-ins (`runtime_features.py`, ASan, every-moment `SIGKILL`); not yet run on a live Rivet engine. | [runner/README.md](runner/README.md#settings), [tests/everypoint/runtime_features.py](tests/everypoint/runtime_features.py) |

### 2. Experimental / off by default

Every setting below defaults to `0`. None are enabled in a stock start:

| Feature / Flag | Why it is off by default |
|---|---|
| `DURABLE=1` / `FROZEN_PROFILE=durable` | Opt-in so benchmarks and non-durable runs pay zero save overhead by default. |
| `FROZEN_HTTP=1` | Explicit opt-in for outbound network access (use `FROZEN_HTTP_ALLOW` to restrict hosts; responses capped at ~64 KiB `WALL_BOX`). |
| `FROZEN_ALARM_STORED=1` | Requires building Rivet's library with `lab/patches/rivet-alarm-stored.patch` until upstream Rivet merges `rivet#6130` ([docs/upstream-alarm-note.md](docs/upstream-alarm-note.md)). |
| `FROZEN_FRAMES=1` | Compact ~200–300 byte frame saves require a patched Blood compiler ([patches/blood/](patches/blood/)) and hand-written adapters; unusable with released Blood ([docs/frames.md](docs/frames.md)). |
| `FROZEN_JOIN_END=1`, `FROZEN_JOIN_WAIT=1`, `FROZEN_SKIP_READS=1` | Speculative commit-folding optimizations with subtle semantics (e.g., `FROZEN_JOIN_END` relies on Rivet fencing old-owner reads; `FROZEN_JOIN_WAIT` can shorten a wait slightly after a crash). |
| `FROZEN_PLANS=1`, `FROZEN_EFFECTS=1`, `FROZEN_WATCHER=1`, `FROZEN_ASKS=1` | Experimental durable scheduling, event deduplication, pool watcher, and actor-to-actor asks; require `FROZEN_KEY` (and libcurl for watcher/asks). |
| `FROZEN_EXAMPLES=N`, `GIVE_BACK=1`, `GUEST_SYMBOLS=1` | Opt-in RAM/build trade-offs documented in [docs/computer.md](docs/computer.md), [docs/memory.md](docs/memory.md), and [runner/README.md](runner/README.md). |
| `FROZEN_LOCK_PAGES=1` | **Disabled permanently unless root-caused:** a Mac running tests with page locking reset itself once; cause unknown. |

### 3. Missing for production

Before anyone could run Frozen Calls in production (especially for real users or untrusted code), all of the following are still missing:

1. **Security review & remaining hardware isolation gaps:**
   - Independent security audit of the hypervisor wall, guest mailbox parsing, and SQLite row loader.
   - Close Apple Silicon's matrix unit (SME) state between calls (`hv_vcpu_set_sme_state`) and run `HOSTILE_PARTS=matrix` and `registers` on real Mac hardware ([docs/leftovers.md](docs/leftovers.md)).
2. **Linux KVM hypervisor wall:**
   - `runner/walls/process.c` is a test-only seccomp/ptrace process wall on ARM64 Linux, not a hypervisor boundary ([docs/process-wall.md](docs/process-wall.md)). Production Linux deployment needs KVM (and x86_64 support if running outside ARM64).
3. **Full Rivet actor surface:**
   - Inbound HTTP handlers, WebSockets, client connections, blobs, streaming HTTP responses (>64 KiB), repeating schedules (`every`/`cron`), and a boundary with Rivet's Blood kit so ordinary actors don't lose half the SDK.
4. **Actor sleep while calls are frozen & mailbox size:**
   - Today a frozen call keeps its Rivet actor awake (`rk_actor_ctx_keep_awake_begin`). Allowing actors to sleep while calls wait (step 4 of the historical [docs/plan.md](docs/plan.md)) is not implemented.
   - Per-request/answer mailbox size is still capped at 64 KiB (`WALL_BOX`), even when per-call working memory is raised above 128 KiB with `FROZEN_CALL_MEMORY_KB`.
5. **Upstream Rivet contracts & current benchmarks:**
   - Replace the 32 inferred engine assumptions ([docs/rivet-assumptions.md](docs/rivet-assumptions.md)) — especially exact error-string matching, internal protocol-14 keeper notices, and the local alarm patch — with documented Rivet guarantees.
   - Run and commit raw logs for a fresh end-to-end comparison against current stock RivetKit on a current Rivet engine, plus power-loss and multi-node engine testing.

### 4. Intentionally out of scope / not planned

- **One virtual machine created per call:** Costs ~0.95 ms per VM creation for no benefit over software reset of a shared VM per process.
- **Claiming or pitching this as a security sandbox for untrusted code:** Rivet's agentOS and Dynamic Apps already isolate whole agents/apps with V8/WebAssembly; Frozen Calls is a durable-execution prototype for your own code.
- **Turning on `FROZEN_LOCK_PAGES`:** Stays off because of the unexplained Mac reset.
- **Competing with Temporal, Restate, DBOS, or Rivet Workflows as a cross-service orchestrator:** External APIs (payments, email, webhooks) always need idempotency keys or sagas regardless of runtime.
- **Adding more off-by-default flags, demos, or unlogged speed claims:** Scope is frozen so the repository stays verifiable and honest.

---

## What happens next

The default plan is to **keep this repository as a finished, honest public record** of the experiment — its code, measurements, tests, and limits.

New feature work (for example, extracting the VM-free "save execution state in the same SQLite transaction" mechanism into a small standalone Rust library) would only make sense if an outside user has a concrete workload where replay-based workflows fall short (e.g., expensive non-repeatable local state) and would start with a fixed benchmark/usability gate against replay and handwritten checkpoints rather than an open-ended build.
