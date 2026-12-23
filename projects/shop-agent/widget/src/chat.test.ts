import assert from "node:assert/strict";
import { test } from "node:test";

import { EMPTY, load, save, send, type State } from "./chat.ts";

const reply = (changes = {}) => ({
  session: "s1",
  reply: "Hello.",
  sources: [],
  handed_off: false,
  ended: false,
  ...changes,
});

/** Answers each request from a queue and records the bodies. */
function server(...answers: (Response | Error)[]) {
  const bodies: unknown[] = [];
  const post = (async (_url: unknown, init?: RequestInit) => {
    bodies.push(JSON.parse(String(init?.body)));
    const next = answers.shift();
    if (!next || next instanceof Error) throw next ?? new Error("no answer left");
    return next;
  }) as typeof fetch;
  return { post, bodies };
}

const started: State = { ...EMPTY, session: "old", entries: [{ from: "customer", text: "hi" }] };

test("keeps the session for the next message", async () => {
  const { post, bodies } = server(Response.json(reply()), Response.json(reply({ ended: true })));
  const first = await send("/chat", EMPTY, "one", post);
  const second = await send("/chat", first.state, "two", post);
  assert.deepEqual(bodies, [
    { session: null, message: "one" },
    { session: "s1", message: "two" },
  ]);
  assert.equal(second.state.ended, true);
  assert.equal(second.state.entries.length, 2);
});

test("goes on in a new chat when the server forgot the old one", async () => {
  const { post, bodies } = server(new Response("{}", { status: 404 }), Response.json(reply()));
  const { state, failed } = await send("/chat", started, "still there?", post);
  assert.equal(failed, false);
  assert.deepEqual(bodies[1], { session: null, message: "still there?" });
  assert.deepEqual(state.entries.map((entry) => entry.from), ["customer", "notice", "assistant"]);
  assert.equal(state.session, "s1");
});

test("a refusal shows the server's words and keeps the chat", async () => {
  const { post } = server(Response.json({ detail: "Too many new chats." }, { status: 429 }));
  const { state, failed } = await send("/chat", started, "x", post);
  assert.equal(failed, true);
  assert.equal(state.session, "old");
  assert.deepEqual(state.entries.at(-1), { from: "notice", text: "Too many new chats." });
});

test("a network failure or an odd answer never throws", async () => {
  const answers = [
    new TypeError("offline"),
    new Response("<html>", { status: 502 }),
    new Response("<html>", { status: 200 }),
    Response.json({ detail: [{ msg: "x" }] }, { status: 422 }),
  ];
  for (const answer of answers) {
    const { state, failed } = await send("/chat", started, "x", server(answer).post);
    assert.equal(failed, true);
    assert.match(state.entries.at(-1)!.text, /did not go through/);
  }
});

test("remembers the chat and survives broken storage", () => {
  const values = new Map<string, string>();
  save({ setItem: (key, value) => void values.set(key, value) }, started);
  const read = (value: string | null) => load({ getItem: () => value });
  assert.deepEqual(read([...values.values()][0]!), started);
  for (const broken of [null, "{", "7", '{"entries":3}']) assert.deepEqual(read(broken), EMPTY);
  const full = () => {
    throw new Error("full");
  };
  save({ setItem: full }, started);
  assert.deepEqual(load({ getItem: full }), EMPTY);
});
