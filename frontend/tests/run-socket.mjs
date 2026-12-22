// Exercise the real TS class with deterministic fake ticket and WebSocket
// transports: no provider/HTTP network and no real account credentials.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import ts from "typescript";

const compiled = ts.transpileModule(readFileSync(new URL("../src/lib/ws.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

function harness(proxy = true) {
  const tickets = [];
  const sockets = [];
  const events = [];
  let disconnects = 0;
  class FakeSocket {
    static OPEN = 1;
    readyState = 0;
    sent = [];
    constructor(url, protocols) { this.protocols = protocols; sockets.push(this); }
    connect() { this.readyState = 1; this.onopen(); }
    send(body) { this.sent.push(JSON.parse(body)); }
    event(event) { this.onmessage({ data: JSON.stringify(event) }); }
    close() { this.readyState = 3; this.onclose?.(); }
  }
  const exports = {};
  vm.runInNewContext(compiled, {
    exports, WebSocket: FakeSocket,
    require: () => ({
      USE_API_PROXY: proxy, API_ORIGIN: "https://synthetic.example",
      api: { getRunSocketTicket: () => new Promise((resolve, reject) => tickets.push({ resolve, reject })) },
    }),
  });
  const client = new exports.RunSocket((event) => events.push(event), () => disconnects++);
  return { client, tickets, sockets, events, disconnected: () => disconnects };
}

const tick = () => new Promise((resolve) => setImmediate(resolve));
const first = { action: "start", message: "Synthetic" };
const second = { action: "message", run_id: "synthetic", message: "Next" };

{
  const h = harness();
  assert.equal(h.tickets.length, 0, "no idle ticket to expire");
  assert.equal(h.client.send(first), true);
  assert.equal(h.client.send(second), false, "one in-flight action at a time");
  h.tickets[0].resolve({ ticket: "synthetic-ticket-1" });
  await tick();
  const a = h.sockets[0];
  assert.equal(a.protocols[1], "synthetic-ticket-1");
  a.connect();
  assert.deepEqual(a.sent, [first]);
  a.event({ type: "node_started", node: "test" });
  assert.equal(a.readyState, 1, "stream stays open until completion");
  a.event({ type: "result" });
  assert.equal(a.readyState, 3);
  assert.equal(h.disconnected(), 0, "retiring a completed socket is not an error");
  assert.equal(h.client.send(second), true);
  assert.equal(h.tickets.length, 2, "fresh ticket after completed action, regardless of elapsed time");
  h.tickets[1].resolve({ ticket: "synthetic-ticket-2" });
  await tick();
  const b = h.sockets[1];
  b.connect();
  assert.equal(b.protocols[1], "synthetic-ticket-2");
  assert.deepEqual(b.sent, [second]);
  a.close(); // stale close must not invalidate the new action
  b.close(); // uncertain outcome, fail without replay
  assert.equal(h.disconnected(), 1);
  assert.equal(h.client.send(second), false);
  assert.equal(h.tickets.length, 2);
  assert.deepEqual(b.sent, [second]);
}
{
  const h = harness();
  h.client.send(first);
  h.tickets[0].reject(new Error("unauthorized"));
  await tick();
  assert.equal(h.disconnected(), 1);
  assert.equal(h.sockets.length, 0);
  assert.equal(h.client.send(first), false);
}
{
  const h = harness();
  h.client.send(first);
  h.client.close();
  h.tickets[0].resolve({ ticket: "synthetic-after-logout" });
  await tick();
  assert.equal(h.sockets.length, 0, "unmounted/logged-out client must not open delayed handshake");
}
{
  const h = harness(false);
  assert.equal(h.sockets.length, 1);
  h.client.send(first);
  h.sockets[0].connect();
  h.sockets[0].event({ type: "result" });
  h.client.send(second);
  assert.deepEqual(h.sockets[0].sent, [first, second]);
  assert.equal(h.tickets.length, 0);
  h.client.close();
}
console.log("PASS: proxy ticket per action, no replay, auth refusal, logout cleanup, direct cookie mode");
