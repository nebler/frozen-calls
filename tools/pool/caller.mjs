// caller.mjs ENGINE_PORT: the callers of pool.py, load.py and outcomes.py, with calls/client.mjs over Rivet's real HTTP route.
// One order per line on stdin: {id, url, action, input, number, how, ms}. `how`: "call" asks again with the same number until it
// knows; "fetch" asks for 8 s, then only fetches the answer, and sends again if the call is not there; "answer" only fetches.
// Lines on stdout: {id, sent, fetch} for each request, {id, lost, why} for one without an outcome, and at the end {id, done, ...}.
// CLIENT=file takes another client, for planted faults.
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";
const { call, answer, CallUnknown } = await import(process.env.CLIENT ? pathToFileURL(process.env.CLIENT) : "../../calls/client.mjs");
const port = Number(process.argv[2]), headers = { "x-rivet-token": "default", authorization: "Bearer default", "content-type": "application/json" };
const say = (o) => process.stdout.write(JSON.stringify(o) + "\n");

async function one({ id, url, action, input, number, how, ms }) {
  let n = 0, open = 0, fetched = false;
  const lost = (attempt, why) => { if (open === attempt) open = 0, say({ id, lost: attempt, why }); };
  const ask = async (name, args) => {
    if (open) lost(open, "no reply in time"); // the client has stopped waiting for it
    const attempt = open = ++n; fetched = name[0] === "_"; say({ id, sent: attempt, fetch: fetched });
    try {
      const r = await fetch(`http://127.0.0.1:${port}${url.replace("ACTION", name)}`, { method: "POST", headers, body: JSON.stringify({ args }) });
      const b = await r.json();
      if (!("output" in b)) throw Object.assign(new Error(b.message), { group: b.group, code: b.code });
      if (["unknown", "running"].includes(b.output?.frozen_call)) lost(attempt, `told: ${b.output.frozen_call}`);
      else if (open === attempt) open = 0; // an outcome
      return b.output;
    } catch (e) { lost(attempt, e.code && e.group ? `${e.group}.${e.code}` : "connection"); throw e; }
  };
  const end = performance.now() + ms, rest = () => Math.max(1, end - performance.now());
  const work = async () => {
    if (how === "answer") return answer(ask, number, { withinMs: rest() });
    for (;;) {
      try { return await call(ask, action, input, { number, withinMs: how === "fetch" ? Math.min(8000, rest()) : rest() }); } catch (e) { if (how !== "fetch" || !(e instanceof CallUnknown) || rest() === 1) throw e; }
      try { return await answer(ask, number, { withinMs: rest() }); } catch (e) { if (e.code !== "not_found") throw e; }
    }
  };
  try { say({ id, value: await work(), done: n, fetched }); }
  catch (e) { if (open) lost(open, "no reply in time"); say({ id, done: n, fetched, error: e.constructor.name, group: e.group, code: e.code, message: e.message }); }
}
createInterface({ input: process.stdin }).on("line", (l) => one(JSON.parse(l))).on("close", () => process.exit(0));
