// A caller that may ask as often as it likes and gets one recorded answer. No dependencies.
//
//   import { call, answer, look, newNumber } from "./client.mjs";
//   const ask = (name, args) => handle.action({ name, args });      // how one request reaches the actor, e.g. a RivetKit handle
//   const number = newNumber();                                     // save it first, if the caller itself may stop
//   const out = await call(ask, "order", { text: "a" }, { number });
//
// On the way through Rivet an error loses its message and its metadata, and its group and code can be anybody's. So the client asks
// the table to tell every outcome as a value, also a failure: { frozen_call: word, ... } (calls/README.md). An error that arrives
// is therefore never an outcome. It means "not known", and the same number is sent again. One error is final all the same: Rivet
// refuses a message over its own limit before any actor sees it, and would do so each time.
class CallError extends Error {
  constructor(message, number, { group, code } = {}, cause) { super(message, { cause }); Object.assign(this, { name: new.target.name, number, group, code }); }
}
/** The call ran and failed. This is recorded and final; its earlier writes stay. */
export class CallFailed extends CallError {}
/** Nothing was run for this request. `code`: conflict, gone, refused, not_found, too_large or bad_number. */
export class CallRefused extends CallError {}
/** The time is up and the outcome is not known. It may have happened: ask again with `number`. */
export class CallUnknown extends CallError {}

export const newNumber = () => crypto.randomUUID();
const AS_VALUE = { frozen_reply: "value" };

async function once(ask, name, args, ms) { // a request whose connection hangs must not hold the caller for ever
  let timer;
  const late = new Promise((_, no) => { timer = setTimeout(() => no(new Error(`no reply within ${ms} ms`)), ms); });
  try { return await Promise.race([ask(name, args), late]); } finally { clearTimeout(timer); }
}
function read(told, number) { // what the table says, as { state, value or error }
  const state = told?.frozen_call;
  if (state === "answered") return { state, value: told.value };
  if (typeof state !== "string") return { state: "none", error: new CallUnknown("the reply is not from a table of calls: this server does not know call numbers, and the action may have run", number) };
  const Kind = state === "failed" ? CallFailed : state === "unknown" || state === "running" ? CallUnknown : CallRefused;
  return { state, error: new Kind(told.message, number, told) };
}
async function insist(ask, name, args, number, { withinMs = 60_000, attemptMs = 30_000, pauseMs = 100, maxPauseMs = 5_000 } = {}) {
  const end = performance.now() + withinMs;
  for (let pause = pauseMs; ; pause = Math.min(2 * pause, maxPauseMs)) {
    let told, last;
    try { told = read(await once(ask, name, args, Math.max(1, Math.min(attemptMs, end - performance.now()))), number); } catch (e) { last = e; }
    if (last?.group === "message" && last.code === "incoming_too_long") throw new CallRefused("the input is larger than Rivet lets through; nothing was run", number, { group: "call", code: "too_large" }, last);
    if (told?.state === "answered") return told.value;
    if (told && told.state !== "unknown" && told.state !== "running") throw told.error;
    const rest = pause * (0.5 + Math.random() / 2);
    if (performance.now() + rest >= end) throw new CallUnknown(`the outcome of call ${number} is not known; ask again with this number`, number, last, last ?? told.error);
    await new Promise((go) => setTimeout(go, rest));
  }
}
/** Runs an action under a number, and returns its answer. */
export function call(ask, action, input, { number = newNumber(), ...how } = {}) { return insist(ask, action, [input, { frozen_call: number, ...AS_VALUE }], number, how); }
/** Waits for the answer of a call that was sent before. Never starts anything. */
export function answer(ask, number, how) { return insist(ask, "_attach", [number, AS_VALUE], number, how); }
/** Ends a call, also one that has not arrived yet. True: it was cancelled. False: it had ended before, and `answer` has its outcome. */
export async function cancel(ask, number, how) {
  try { await insist(ask, "_cancel", [number, AS_VALUE], number, how); return false; } catch (e) {
    if (e instanceof CallFailed) return e.group === "call" && e.code === "cancelled";
    throw e;
  }
}
/** Looks once, without waiting: { state: "answered", value }, or "failed" | "running" | "gone" | "not_found" | "refused" | "unknown" with `error`. */
export async function look(ask, number, { attemptMs = 30_000 } = {}) {
  try { return read(await once(ask, "_peek", [number, AS_VALUE], attemptMs), number); } catch (error) { return { state: "unknown", error }; }
}

// ---- events
const numberOf = (last) => last && typeof last === "object" && Object.keys(last).length === 1 && typeof last.frozen_ask === "string" && last.frozen_ask.startsWith("ask:") ? last.frozen_ask : undefined;
/**
 * Hears each event of a numbered call once: `conn.on("cried", onceEach((input) => ...))`. A server with FROZEN_EFFECTS=1 may send an
 * event again after a restart, with the same number as its last argument. The handler gets the event without that argument. Events
 * without a number always go through.
 *
 * Each handler remembers the last `most` numbers it has heard. A repeat that comes after so many other events is delivered again, and so
 * is one after the page or process has started again: whoever must not act twice then saves the numbers. Use one wrapped handler for all
 * connections, also after a reconnect: a new one remembers nothing. An event whose handler throws counts as heard.
 */
export function onceEach(handler, { most = 10_000 } = {}) {
  const heard = new Set();
  return (...args) => {
    const number = numberOf(args.at(-1));
    if (number === undefined) return handler(...args);
    const known = heard.delete(number);
    heard.add(number);
    if (known) return;
    if (heard.size > most) heard.delete(heard.keys().next().value); // a set keeps the order in which its entries came
    return handler(...args.slice(0, -1));
  };
}
/**
 * Loads the state each time a connection opens, the first time and after every reconnect: `stateAtOpen(conn, () => conn.get(), show)`.
 * An event is one attempt to tell those who are connected at that moment. It can be missed as well as repeated, and nothing says that one
 * is missing. So a client that needs the state asks for it. Subscribe to the events first: what happens while the state is on its way is
 * then not lost, but it can be in the state already. `show` gets only the state of the newest opening. A load that fails is repeated while
 * that connection is the newest, and `onError` hears why. Returns a function that ends it. `conn`: a RivetKit connection, for its `onOpen`.
 */
export function stateAtOpen(conn, load, show, { pauseMs = 100, maxPauseMs = 5_000, onError = console.error } = {}) {
  let turn = 0;
  const off = conn.onOpen(async () => {
    const mine = ++turn;
    for (let pause = pauseMs; mine === turn; pause = Math.min(2 * pause, maxPauseMs)) {
      let state;
      try { state = await load(); } catch (e) {
        onError(e);
        await new Promise((go) => setTimeout(go, pause));
        continue;
      }
      if (mine !== turn) return;
      show(state);
      return;
    }
  });
  return () => { turn++, off(); };
}
