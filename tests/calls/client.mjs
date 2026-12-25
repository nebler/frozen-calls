// node tests/calls/client.mjs: the client against a small actor with a table of calls, over a connection that loses requests and
// replies, hangs, and stops the actor. As on Rivet's real route, an error arrives with its group and code only: the message is
// replaced and the metadata is gone. Then the same with faults planted in the client: each must turn the test red.
import { readFileSync } from "node:fs";
const source = readFileSync(new URL("../../calls/client.mjs", import.meta.url), "utf8");
const load = (text) => import("data:text/javascript," + encodeURIComponent(text));
const rng = (s) => () => ((s = Math.imul(s ^ (s >>> 15), 0x2c1b3c6d) + 0x9e3779b9 | 0), ((s ^ (s >>> 13)) >>> 0) / 2 ** 32);
const err = (group, code) => Object.assign(new Error("An internal error occurred"), { group, code }); // what the real route leaves of one
const nap = (ms) => new Promise((go) => setTimeout(go, ms));

// Errors of the author. An author may use any group and code, also those of the table and of Rivet.
const FAILS = { poor: ["bank", "no_money", "only 3 left"], sly: ["call", "unknown", "mine"], odd: ["call", "conflict", "mine too"] };

function actor(random, trouble) {
  const rows = new Map(), ran = [];
  const serve = (name, args) => { // what calls/calls.c answers
    const fetch = name[0] === "_", how = args[1] ?? {}, number = fetch ? args[0] : how.frozen_call, input = JSON.stringify([name, args[0]]);
    const tell = (word, group, code, message) => { if (how.frozen_reply !== "value") throw err(group, code); return { frozen_call: word, group, code, message }; };
    const own = (word) => tell(word, "call", word, `the table says ${word}`);
    if (random() < trouble / 9) throw err("wall", "too_many_calls");
    let r = rows.get(number);
    if (name === "_cancel" && !r?.ready) rows.set(number, r = { fault: ["call", "cancelled", "somebody cancelled this call"], ready: true });
    if (fetch && !r) return own("not_found");
    if (!r) { ran.push(args[0].text); rows.set(number, r = { input, fault: FAILS[args[0].text], value: `did ${args[0].text}`, ready: random() < 0.5 }); }
    if (!fetch && r.input !== input) return own("conflict");
    if (r.gone) return own("gone");
    if (!r.ready) { r.ready = true; return own(name === "_peek" ? "running" : "unknown"); }
    if (r.fault) return tell("failed", ...r.fault);
    return how.frozen_reply === "value" ? { frozen_call: "answered", value: r.value } : r.value;
  };
  const ask = async (name, args) => {
    await nap(0);
    if (args[0]?.text?.length > 100) throw err("message", "incoming_too_long"); // Rivet refuses it before the server sees it
    const x = random();
    if (x < trouble / 3) throw random() < 0.5 ? err("guard", "service_unavailable") : err("message", "queue_full");
    if (x < trouble / 2) return new Promise(() => {}); // hangs
    let out, bad;
    try { out = serve(name, args); } catch (e) { bad = e; }
    if (x < trouble) throw random() < 0.5 ? new Error("connection lost") : err("actor", "stopped"); // it happened, and nobody hears it
    if (bad) throw bad;
    return out;
  };
  return { ask, ran, rows };
}
const FAST = { withinMs: 5_000, attemptMs: 8, pauseMs: 1, maxPauseMs: 3 };
async function judge(c, seeds) {
  const bad = new Set(), want = (ok, what) => ok || bad.add(what);
  const catch_ = (p) => p.then((v) => ({ v }), (e) => ({ e }));
  await Promise.all(Array.from({ length: seeds }, async (_, seed) => {
    const a = actor(rng(seed + 1), 0.7);
    const one = await catch_(c.call(a.ask, "order", { text: "a" }, { number: "n1", ...FAST }));
    want(one.v === "did a", "no answer although the actor can be reached");
    await catch_(c.call(a.ask, "order", { text: "b" }, FAST));
    for (const t of ["a", "b"]) want(a.ran.filter((x) => x === t).length === 1, "a call ran twice, or not at all");
    want((await catch_(c.answer(a.ask, "n1", FAST))).v === "did a", "the answer cannot be fetched");
    want((await catch_(c.call(a.ask, "order", { text: "z" }, { number: "n1", ...FAST }))).e instanceof c.CallRefused, "other input under a used number is not an error");
    const poor = (await catch_(c.call(a.ask, "order", { text: "poor" }, { number: "n2", ...FAST }))).e;
    want(poor instanceof c.CallFailed && poor.group === "bank" && poor.code === "no_money" && poor.number === "n2", "a recorded failure is not told as one");
    want(poor?.message === "only 3 left", "the author's message is lost");
    for (const text of ["sly", "odd"]) {
      const e = (await catch_(c.call(a.ask, "order", { text }, { number: text, ...FAST }))).e;
      want(e instanceof c.CallFailed && e.code === FAILS[text][1], "an author's error is taken for one of the table");
    }
    want((await catch_(c.answer(a.ask, "n2", FAST))).e instanceof c.CallFailed, "a recorded failure cannot be fetched");
    want((await catch_(c.answer(a.ask, "n9", FAST))).e?.code === "not_found", "an unknown number is not told");
    const large = (await catch_(c.call(a.ask, "order", { text: "x".repeat(200) }, { number: "n8", ...FAST }))).e;
    want(large instanceof c.CallRefused && large.code === "too_large", "an input that Rivet itself refuses gets no final answer");
    want((await catch_(c.cancel(a.ask, "n3", FAST))).v === true && (await catch_(c.answer(a.ask, "n3", FAST))).e?.code === "cancelled", "a call that was cancelled is not told");
    want((await catch_(c.cancel(a.ask, "n1", FAST))).v === false && (await catch_(c.cancel(a.ask, "n2", FAST))).v === false, "a call that had ended counts as cancelled");
    if (a.rows.has("n1")) a.rows.get("n1").gone = true;
    want((await catch_(c.cancel(a.ask, "n1", FAST))).e?.code === "gone", "a cancel of a dropped answer says that it was cancelled, or not");
    want((await catch_(c.call(a.ask, "order", { text: "a" }, { number: "n1", ...FAST }))).e?.code === "gone", "a dropped answer is not told");
    want(a.ran.length === 5, "something ran twice");
  }));
  const calm = actor(() => 0.9, 0), seen = await c.look(calm.ask, "x");
  want(seen.state === "not_found", "looking at an unknown number");
  calm.rows.set("x", { value: "v", ready: false }), calm.rows.set("y", { fault: FAILS.poor, ready: true });
  const failed = await c.look(calm.ask, "y");
  want(failed.state === "failed" && failed.error?.code === "no_money", "looking at a call that failed");
  want((await c.look(async () => { throw err("guard", "service_unavailable"); }, "x")).state === "unknown", "looking at an actor that cannot be reached");
  let sent = 0; // a server without a table answers as if there were no number: asking again would run it twice
  const old = await catch_(c.call(async () => (sent++, "did a"), "order", { text: "a" }, FAST));
  want(old.e instanceof c.CallUnknown && sent === 1, "a server that keeps no calls is asked again, or believed");
  want((await c.look(calm.ask, "x")).state === "running" && (await c.look(calm.ask, "x")).value === "v", "looking at a call");
  const from = performance.now(), lost = await catch_(c.call(actor(rng(1), 0).ask && (() => new Promise(() => {})), "order", { text: "a" }, { number: "n7", ...FAST, withinMs: 60 }));
  want(lost.e instanceof c.CallUnknown && lost.e.number === "n7" && performance.now() - from < 2_000, "a caller that hears nothing is not told that the outcome is unknown");
  return [...bad];
}
const FAULTS = {
  "every failure counts as cancelled": ['return e.group === "call" && e.code === "cancelled";', "return true;"],
  "whatever goes wrong counts as cancelled": ["    if (e instanceof CallFailed) return e.group", "    return e.group"],
  "every attempt has a new number": ["await once(ask, name, args,", "await once(ask, name, name[0] === \"_\" ? args : [args[0], { ...args[1], frozen_call: newNumber() }],"],
  "an error counts as an outcome": ["catch (e) { last = e; }", "catch (e) { throw new CallFailed(e.message, number, e); }"],
  "a full server counts as an outcome": ["catch (e) { last = e; }", 'catch (e) { if (e.group === "wall") throw new CallRefused(e.message, number, e); last = e; }'],
  "an input that Rivet refuses is sent again and again": ["if (last?.group === ", "if (0 && last?.group === "],
  "every error of that group is final": ["&& last.code === \"incoming_too_long\"", ""],
  "unknown counts as final": ['told.state !== "unknown" && ', ""],
  "a recorded failure is asked again": ['told.state !== "unknown" && ', 'told.state !== "unknown" && told.state !== "failed" && '],
  "a failure is told by its group and not by its word": ['state === "failed" ?', 'told.group !== "call" ?'],
  "the outcome is not asked for as a value": ['{ frozen_reply: "value" }', "{}"],
  "an answer without the table's word is believed": ['if (typeof state !== "string") return {', 'if (typeof state !== "string") return { state: "answered", value: told }; if (0) return {'],
  "a request that hangs is waited for": ["Promise.race([ask(name, args), late])", "Promise.race([ask(name, args), late.catch(() => new Promise(() => {}))])"],
};
const within = (p, ms) => Promise.race([p, nap(ms).then(() => ["it never ends"])]);
const right = await within(judge(await load(source), 300), 40_000);
console.log(right.length ? `client: RED, ${right.join("; ")}` : "client: green, 300 seeds");
let missed = right.length;
for (const [name, [old, now]] of Object.entries(FAULTS)) {
  if (source.split(old).length !== 2) { console.log(`MISSED ${name}: nowhere to plant it`); missed++; continue; }
  const found = await within(judge(await load(source.replace(old, now)), 10), 6_000);
  console.log(found.length ? `red    ${name}  (${found[0]})` : `MISSED ${name}`), missed += !found.length;
}
process.exit(missed ? 1 : 0);
