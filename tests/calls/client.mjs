// node tests/calls/client.mjs: the client against a small actor with a table of calls, over a connection that loses requests and
// replies, hangs, and stops the actor. Then the same with faults planted in the client: each must turn the test red.
import { readFileSync } from "node:fs";
const source = readFileSync(new URL("../../calls/client.mjs", import.meta.url), "utf8");
const load = (text) => import("data:text/javascript," + encodeURIComponent(text));
const rng = (s) => () => ((s = Math.imul(s ^ (s >>> 15), 0x2c1b3c6d) + 0x9e3779b9 | 0), ((s ^ (s >>> 13)) >>> 0) / 2 ** 32);
const err = (group, code, word) => Object.assign(new Error(code), { group, code, metadata: word && { frozen_call: word } });
const nap = (ms) => new Promise((go) => setTimeout(go, ms));

function actor(random, trouble) {
  const rows = new Map(), ran = [];
  const serve = (name, args) => {
    const look = name[0] === "_", number = look ? args[0] : args[1].frozen_call, input = JSON.stringify([name, args[0]]);
    let r = rows.get(number);
    if (look && !r) throw err("call", "not_found", "not_found");
    if (!r) { ran.push(args[0].text); rows.set(number, r = { input, value: args[0].text === "poor" ? null : `did ${args[0].text}`, ready: random() < 0.5 }); }
    if (!look && r.input !== input) throw err("call", "conflict", "conflict");
    if (r.gone) throw err("call", "gone", "gone");
    if (!r.ready) { r.ready = true; throw name === "_peek" ? err("call", "running", "running") : err("call", "unknown", "unknown"); }
    if (r.value === null) throw err("bank", "no_money", "failed");
    return r.value;
  };
  const ask = async (name, args) => {
    await nap(0);
    const x = random();
    if (x < trouble / 3) throw err("guard", "service_unavailable");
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
    want(poor instanceof c.CallFailed && poor.code === "no_money" && poor.number === "n2", "a recorded failure is not told as one");
    want((await catch_(c.answer(a.ask, "n9", FAST))).e?.code === "not_found", "an unknown number is not told");
    if (a.rows.has("n1")) a.rows.get("n1").gone = true;
    want((await catch_(c.call(a.ask, "order", { text: "a" }, { number: "n1", ...FAST }))).e?.code === "gone", "a dropped answer is not told");
    want(a.ran.length === 3, "something ran twice");
  }));
  const calm = actor(() => 0.9, 0), seen = await c.look(calm.ask, "x");
  want(seen.state === "not_found", "looking at an unknown number");
  calm.rows.set("x", { value: "v", ready: false });
  want((await c.look(calm.ask, "x")).state === "running" && (await c.look(calm.ask, "x")).value === "v", "looking at a call");
  const from = performance.now(), lost = await catch_(c.call(actor(rng(1), 0).ask && (() => new Promise(() => {})), "order", { text: "a" }, { number: "n7", ...FAST, withinMs: 60 }));
  want(lost.e instanceof c.CallUnknown && lost.e.number === "n7" && performance.now() - from < 2_000, "a caller that hears nothing is not told that the outcome is unknown");
  return [...bad];
}
const FAULTS = {
  "every attempt has a new number": ["await once(ask, name, args,", "await once(ask, name, args.length > 1 ? [args[0], { frozen_call: newNumber() }] : args,"],
  "an error without a mark counts as final": ["const m = mark(e);", 'const m = mark(e) ?? "failed";'],
  "unknown counts as final": ['m !== "unknown" && ', ""],
  "a recorded failure is asked again": ['if (m === "failed") return new CallFailed(e.message, number, e);', 'if (m === "failed") return;'],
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
