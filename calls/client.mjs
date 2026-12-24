// A caller that may ask as often as it likes and gets one recorded answer. No dependencies.
//
//   import { call, answer, look, newNumber } from "./client.mjs";
//   const ask = (name, args) => handle.action({ name, args });      // how one request reaches the actor, e.g. a RivetKit handle
//   const number = newNumber();                                     // save it first, if the caller itself may stop
//   const out = await call(ask, "order", { text: "a" }, { number });
//
// An error counts only if it carries the table's mark, `metadata.frozen_call` (calls/README.md). Everything else, such as a lost
// connection, a time limit or an error of the gateway, means "not known": the same number is sent again.
class CallError extends Error {
  constructor(message, number, cause) { super(message, { cause }); this.name = new.target.name; this.number = number; this.group = cause?.group; this.code = cause?.code; }
}
/** The call ran and failed. This is recorded and final; its earlier writes stay. */
export class CallFailed extends CallError {}
/** Nothing was run for this request. `code`: conflict, gone, refused, not_found, too_large or bad_number. */
export class CallRefused extends CallError {}
/** The time is up and the outcome is not known. It may have happened: ask again with `number`. */
export class CallUnknown extends CallError {}

export const newNumber = () => crypto.randomUUID();
const mark = (e) => e?.metadata?.frozen_call;

async function once(ask, name, args, ms) { // a request whose connection hangs must not hold the caller for ever
  let timer;
  const late = new Promise((_, no) => { timer = setTimeout(() => no(new Error(`no reply within ${ms} ms`)), ms); });
  try { return await Promise.race([ask(name, args), late]); } finally { clearTimeout(timer); }
}
function final(e, number) { // the error to throw, or nothing if it is worth asking again
  const m = mark(e);
  if (m === "failed") return new CallFailed(e.message, number, e);
  if (m && m !== "unknown" && m !== "running") return new CallRefused(e.message, number, e);
}
async function insist(ask, name, args, number, { withinMs = 60_000, attemptMs = 30_000, pauseMs = 100, maxPauseMs = 5_000 } = {}) {
  const end = performance.now() + withinMs;
  for (let pause = pauseMs; ; pause = Math.min(2 * pause, maxPauseMs)) {
    let last;
    try { return await once(ask, name, args, Math.max(1, Math.min(attemptMs, end - performance.now()))); } catch (e) { last = e; }
    const stop = final(last, number);
    if (stop) throw stop;
    const rest = pause * (0.5 + Math.random() / 2);
    if (performance.now() + rest >= end) throw new CallUnknown(`the outcome of call ${number} is not known; ask again with this number`, number, last);
    await new Promise((go) => setTimeout(go, rest));
  }
}
/** Runs an action under a number, and returns its answer. */
export function call(ask, action, input, { number = newNumber(), ...how } = {}) { return insist(ask, action, [input, { frozen_call: number }], number, how); }
/** Waits for the answer of a call that was sent before. Never starts anything. */
export function answer(ask, number, how) { return insist(ask, "_attach", [number], number, how); }
/** Looks once, without waiting: { state: "answered", value }, or "failed" | "running" | "gone" | "not_found" | "refused" | "unknown" with `error`. */
export async function look(ask, number, { attemptMs = 30_000 } = {}) {
  try { return { state: "answered", value: await once(ask, "_peek", [number], attemptMs) }; } catch (error) { return { state: mark(error) ?? "unknown", error }; }
}
