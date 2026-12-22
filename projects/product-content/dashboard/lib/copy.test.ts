import assert from "node:assert/strict";
import { test } from "node:test";

import { markClaims, parseHtml } from "./copy.ts";

const run = (text: string, strong = false) => ({ text, strong });
const marked = (text: string, ...claims: string[]) =>
  markClaims([run(text)], claims.map((claim) => ({ text: claim })))
    .filter((piece) => piece.claim !== null)
    .map((piece) => [piece.text, piece.claim]);

test("keeps paragraphs, list items and bold", () => {
  assert.deepEqual(parseHtml("<p>Solid <strong>oak</strong>.</p>\n<ul><li>180&nbsp;cm</li></ul>"), [
    { kind: "p", runs: [run("Solid "), run("oak", true), run(".")] },
    { kind: "li", runs: [run("180 cm")] },
  ]);
});

test("drops scripts, attributes and comments", () => {
  const html = '<p onclick="x()">Hi</p><script>alert(1)</script><!-- a --><img src=x onerror=y><p>there';
  assert.deepEqual(parseHtml(html), [
    { kind: "p", runs: [run("Hi")] },
    { kind: "p", runs: [run("there")] },
  ]);
  assert.deepEqual(parseHtml("<script>alert(1)"), []);
  assert.deepEqual(parseHtml(""), []);
});

test("escaped markup stays text", () => {
  assert.deepEqual(parseHtml("<p>&lt;script&gt; 5 < 6</p>"), [
    { kind: "p", runs: [run("<script> 5 "), run("<"), run(" 6")] },
  ]);
});

test("finds claims in any case, at every place, but not inside a word", () => {
  assert.deepEqual(marked("Solid oak. Seats six, not sixty. SOLID  OAK", "solid oak.", "six"), [
    ["Solid oak", 0],
    ["six", 1],
    ["SOLID  OAK", 0],
  ]);
  assert.deepEqual(marked("Children\u2019s chair (5.5 kg)", "children's chair", "5.5 kg"), [
    ["Children\u2019s chair", 0],
    ["5.5 kg", 1],
  ]);
});

test("the longest of two overlapping claims wins", () => {
  assert.deepEqual(marked("180 cm wide", "180 cm", "180 cm wide"), [["180 cm wide", 1]]);
});

test("a claim may cross bold text", () => {
  assert.deepEqual(markClaims([run("In "), run("solid", true), run(" oak.")], [{ text: "solid oak" }]), [
    { text: "In ", strong: false, claim: null },
    { text: "solid", strong: true, claim: 0 },
    { text: " oak", strong: false, claim: 0 },
    { text: ".", strong: false, claim: null },
  ]);
});
