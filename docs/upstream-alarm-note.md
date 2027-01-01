# Draft Upstream Note: Rivet Schedule Alarm Acknowledgement Race (`rivet#6128` / `rivet#6130`)

> **Context:** While testing crash recovery on Rivet engine 3.1.4 in late December 2026, this project independently hit the same alarm acknowledgement race later filed as [`rivet-dev/rivet#6128`](https://github.com/rivet-dev/rivet/issues/6128) with open fix PR [`rivet-dev/rivet#6130`](https://github.com/rivet-dev/rivet/pull/6130). Our local workaround lives in [`lab/patches/rivet-alarm-stored.patch`](../lab/patches/rivet-alarm-stored.patch).
>
> Below is a short, factual draft comment the repository owner can optionally post on `#6130` (or `#6128`) as independent test evidence.

---

### Copy-paste draft comment

We independently hit this same race while fault-testing repeating cron schedules (`rk_cron_every`) on engine `3.1.4` (with `rivetkit-rust` / `envoy-client` at `cfa0e60`), and our measurements back up the approach in `#6130`:

- **Controlled alarm-drop test** (`alarm-lost`, `alarm-lost-first`, engine `3.1.4`): killing the actor process after `rk_cron_every` completed but before `EventActorSetAlarm` reached the engine stranded **8 of 8** actors in each run (until an external request visited them).
- **Unassisted under load** (engine `3.1.4`, Linux ARM64, 32 concurrent kill scenarios on one machine): killing the server right after an actor's first commit/wait stranded **13 of 41** saved calls with default settings (and **4 of 24** in a second mode). In the stranded runs, `rk_cron_every` had been confirmed **2.0 to 3.2 seconds** before `SIGKILL` — so under load the unacknowledged window can be seconds, not milliseconds. At lower concurrency (10 scenarios), we saw **0 of 45** stranded.
- **Waiting for the engine's `ToEnvoyAckEvents` checkpoint before proceeding**: we tested a local patch in `envoy-client` / `rivetkit-core` ([`rivet-alarm-stored.patch`](https://github.com/nebler/frozen-calls/blob/main/lab/patches/rivet-alarm-stored.patch)) that tracks per-actor `PendingActorEvents` ack waiters on `handle_ack_events` and exposes `wait_alarm_stored()` (`rk_actor_ctx_wait_alarm_stored`). Under the exact same 32-way load, stranding dropped from **13/41** (and **4/24**) to **0 of 128** (`0/64` + `0/64`), and **0 of 43** across 43 targeted kill points.

One extra note: the experimental Blood kit (`#6112`, e.g. its Reminders example) links the same `rivetkit-core` schedule path, so fixing this at the `rivetkit-core` / `envoy-client` layer as in `#6130` covers it too.

Raw test logs and methodology: [`tests/real/RESULTS.md`](https://github.com/nebler/frozen-calls/blob/main/tests/real/RESULTS.md) (sections 0, 13, and 32).
