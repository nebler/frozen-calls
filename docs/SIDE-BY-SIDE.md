# Side-by-Side: Normal Actor Action vs. Rivet Workflow vs. Frozen Calls

One concrete example — **record an order, charge payment, wait 1 hour, mark shipped** — written three ways so you can see where local variables live, what survives a `SIGKILL` at each line, and what **still** needs idempotency keys.

> **Important:** In **all three** designs, external API calls (Stripe charges, emails, shipping webhooks) can execute more than once if the server crashes right after the remote API succeeds and before the actor saves the result. **Exactly-once in Frozen Calls applies only to the actor's own SQLite database.** Always pass an idempotency key to external services.

---

## The three implementations

### 1. Normal Rivet actor action (TypeScript or Blood kit)

In-flight actions are not waited on at shutdown and are not resumed after a crash. Local variables exist only in process RAM.

```ts
// Normal Rivet actor action (illustrative TypeScript)
async function fulfillOrder(c, orderId: string, amountCents: number) {
  // Line 1: write order to actor SQLite
  const [{ id }] = await c.sql`
    INSERT INTO orders (order_id, amount_cents, status)
    VALUES (${orderId}, ${amountCents}, 'created')
    RETURNING id
  `;

  // Line 2: call external payment API (MUST pass idempotency key)
  const receipt = await chargeStripe(amountCents, { idempotencyKey: orderId });

  // Line 3: wait 1 hour — holds this action/thread open; lost on SIGKILL or sleep
  await sleep(60 * 60 * 1000);

  // Line 4: mark shipped using local variables `id` and `receipt`
  await c.sql`
    UPDATE orders SET status = 'shipped', receipt = ${receipt.id}
    WHERE id = ${id}
  `;
  return { id, receiptId: receipt.id };
}
```

### 2. Rivet Workflow (`ctx.step` + `ctx.sleep` + replay)

Rivet's production model for crash-safe multi-step work ([Rivet Workflows docs](https://rivet.dev/docs/actors/workflows)). The function replays from the top on recovery, skipping completed named steps by returning their recorded outputs from workflow history. Actor APIs/SQLite may only be touched inside `ctx.step`, step bodies must be idempotent (failed attempts are not rolled back), and code changes require version gates.

```ts
// Rivet Workflow (illustrative TypeScript)
async function fulfillOrder(ctx, orderId: string, amountCents: number) {
  // Step 1: recorded in workflow history; body must be idempotent if retried
  const id = await ctx.step("record-order", async () => {
    const [row] = await ctx.sql`
      INSERT INTO orders (order_id, amount_cents, status)
      VALUES (${orderId}, ${amountCents}, 'created')
      ON CONFLICT (order_id) DO UPDATE SET order_id = excluded.order_id
      RETURNING id
    `;
    return row.id;
  });

  // Step 2: external API call still needs an idempotency key
  const receiptId = await ctx.step("charge-stripe", async () => {
    const receipt = await chargeStripe(amountCents, { idempotencyKey: orderId });
    return receipt.id;
  });

  // Step 3: durable sleep — actor can sleep; workflow replays from top when due
  await ctx.sleep("wait-before-ship", 60 * 60 * 1000);

  // Step 4: idempotent update
  await ctx.step("mark-shipped", async () => {
    await ctx.sql`
      UPDATE orders SET status = 'shipped', receipt = ${receiptId}
      WHERE id = ${id}
    `;
  });
  return { id, receiptId };
}
```

### 3. Frozen Calls (ordinary Blood actor function + `DURABLE=1` / call number)

Ordinary Blood actor code (matching `packages/waiter/waiter.blood`). No `ctx.step` wrappers and no replay: each SQLite write and the function's changed memory (including local variables `begun.n`, `amount_cents`, and the stack frame) commit in **one SQLite transaction**.

*(Note: With `FROZEN_HTTP=1`, the payment step can use `inside.Http.post_json` — which automatically saves and attaches a deterministic `Idempotency-Key` header — or `FROZEN_ASKS=1` for an actor-to-actor call. Either way, any external payment service still requires respecting that idempotency key.)*

```blood
// Frozen Calls (Blood actor, ordinary function — no steps, no replay)
fn fulfill_order(input: OrderInput) -> OrderResult fails { rivet.Error } {
    // Line 1: SQLite INSERT + frozen call state commit in ONE SQLite transaction
    let begun: Row = rivet.sql"""
        INSERT INTO orders (order_id, amount_cents, status)
        VALUES (${input.order_id}, ${input.amount_cents}, 'created')
        RETURNING id AS n
    """.one()?

    // Line 2: external work (e.g., another actor with FROZEN_ASKS=1, or future HTTP).
    //         External services STILL need an idempotency key (input.order_id).
    let receipt = Billing.at("stripe").charge(Charge {
        key: input.order_id,
        amount_cents: input.amount_cents,
    })?

    // Line 3: wait 1 hour (up to FROZEN_MAX_WAIT_MS). VM is dropped; no thread held.
    //         `begun.n` and `receipt.id` stay in the saved _calls / _frozen row.
    std.sys.Clock.sleep(std.time.millis(3_600_000))

    // Line 4: SQLite UPDATE + final call outcome commit in ONE SQLite transaction
    rivet.sql"""
        UPDATE orders SET status = 'shipped', receipt = ${receipt.id}
        WHERE id = ${begun.n}
    """.exec()?

    OrderResult { id: begun.n, receipt_id: receipt.id }
}
```

---

## What survives `SIGKILL` at each line

| Crash point (`SIGKILL`) | 1. Normal Rivet action | 2. Rivet Workflow | 3. Frozen Calls (`DURABLE=1` + call number) |
|---|---|---|---|
| **Before Line 1** (before SQLite `INSERT`) | Lost. Caller gets error. | Restarts from Step 1 on wake. | Nothing written yet; restarts from Line 1 on wake (for a numbered call already accepted in `_calls`). |
| **Right after Line 1 SQLite commit, before Line 2** | **Stranded halfway:** `'created'` row stays in SQLite, order never ships unless retried manually. | Step 1's SQL write may have committed before workflow history saved the step output -> on replay, Step 1 runs again (must be idempotent, e.g. `ON CONFLICT`). | **SQLite `INSERT` and call position committed in the same transaction.** Resumes directly at Line 2 with `begun.n` already in memory; Line 1 never runs twice. |
| **During Line 2** (external payment API) | Lost; Stripe may or may not have charged. | Step 2 replays on recovery -> **Stripe may be called twice**; idempotency key prevents double charge. | Line 2 repeats on recovery -> **external service may be called twice**; idempotency key prevents double charge. *(With `FROZEN_ASKS=1` to another Frozen Calls actor, the ask carries a deterministic `ask:` number so the target actor runs it once.)* |
| **During Line 3** (1-hour wait) | **Lost.** Local variables `id` and `receipt` vanish; order stays `'created'` forever. | Survives. Actor can sleep; when timer fires, workflow replays Steps 1–2 from saved step results and continues at Step 4. | Survives (`_frozen` / `_calls` row stores changed memory + `due`). VM is dropped and no thread is held; resumes directly at Line 4. *(Current limit: actor stays awake while a frozen call is open.)* |
| **Right after Line 4 SQLite commit, before caller receives HTTP response** | Caller gets error; retrying re-runs the whole action (duplicate row unless guarded). | Workflow records completion; caller retry semantics depend on caller/actor design. | Outcome (`state = 1`, `answer`) committed in the same transaction as Line 4. Caller retries with the same `frozen_call` number (or calls `_attach`/`_peek`) and receives `{ id, receipt_id }` without re-running. |

---

## Where local variables live (and the trade-offs)

| Dimension | Normal Rivet action | Rivet Workflow | Frozen Calls |
|---|---|---|---|
| **Where local variables live** | Process RAM only (lost on crash/sleep). | Recomputed by replay from top; only `ctx.step` return values are persisted. | Serialized directly in the actor's SQLite (`_frozen` or `_calls`) as changed VM memory words (~5–7 KB per call). |
| **Code changes required** | None. | Split into named `ctx.step` calls, keep replay deterministic, write idempotent step bodies, add version gates on deploy. | None for normal control flow, **but** no `BEGIN`/`COMMIT`, no `last_insert_rowid()`/`changes()`, no inbound HTTP/WS/connections, `64 KiB` request/answer mailbox (`128 KiB` default heap, expandable via `FROZEN_CALL_MEMORY_KB`), and old build images must stay in `FROZEN_IMAGES` while calls sleep. |
| **External APIs (Stripe, email, webhooks)** | Needs idempotency keys. | Needs idempotency keys. | **Still needs idempotency keys.** |
| **Best fit today** | Short, stateless, or easily retried actions. | **Production durable multi-step workflows** (especially TypeScript, external APIs, sleeping actors, long-lived versioned workflows). | Systems experiment exploring crash-safe stateful Blood actions with multi-write SQLite state and no replay boilerplate. |
