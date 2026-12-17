// Passage matching for the PDF preview (app/static/highlight.js). Run: node --test tests/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const H = require("../../app/static/highlight.js");

// What pdf.js's text layer gives us: one string per positioned run of text.
const PAGE = [
  "Meals and Daily Schedule",
  "Breakfast is served from 6:30 to 8:00 am. Dinner",
  "is served at 7:00 pm sharp in the main hall. Late-",
  "comers should tell the kitchen by 5 pm.",
  "Internet: 2 GB per person per day.",
];

// Text of the ranges, per item, so tests read like the page.
const marked = (items, ranges) => ranges.map((r) => items[r.item].slice(r.start, r.end));

test("normalize keeps only lowercase letters and digits", () => {
  assert.equal(H.normalize("Dinner — 7:00 PM, sharp!"), "dinner700pmsharp");
  assert.equal(H.normalize("ﬁeld Café"), "fieldcafe"); // ligature and accent
});

test("exact passage across several text items", () => {
  // pypdf joined the lines with spaces and kept the hyphen.
  const chunk = "Dinner is served at 7:00 pm sharp in the main hall. Late- comers should tell";
  const { ranges, how } = H.findPassage(PAGE, chunk);
  assert.equal(how, "exact");
  assert.deepEqual(ranges.map((r) => r.item), [1, 2, 3]);
  assert.deepEqual(marked(PAGE, ranges), ["Dinner", "is served at 7:00 pm sharp in the main hall. Late", "comers should tell"]);
});

test("spacing, case and line breaks don't matter", () => {
  const { how } = H.findPassage(PAGE, "DINNER is   served\nat 7:00 PM sharp");
  assert.equal(how, "exact");
});

test("start/end fallback when the middle differs", () => {
  const chunk =
    "Breakfast is served from 6:30 to 8:00 am. Dinner is served at 19:00 sharp in the main hall. " +
    "Latecomers should tell the kitchen by 5 pm.";
  const { ranges, how } = H.findPassage(PAGE, chunk);
  assert.equal(how, "edges");
  assert.equal(ranges[0].item, 1);
  assert.equal(ranges.at(-1).item, 3);
});

test("only the start found still marks something", () => {
  // The first third (the fallback window) is on the page; the rest isn't.
  const chunk =
    "Breakfast is served from 6:30 to 8:00 am. Dinner is served at 7:00 pm sharp in the main hall. " +
    "Completely different words follow here ".repeat(3);
  const { ranges, how } = H.findPassage(PAGE, chunk);
  assert.equal(how, "start");
  assert.equal(ranges[0].item, 1);
});

test("text from another page is not found", () => {
  const { ranges, how } = H.findPassage(PAGE, "Bears are active at dawn and dusk; store food in the lockers.");
  assert.equal(how, "none");
  assert.deepEqual(ranges, []);
});

test("very short or empty chunks are ignored", () => {
  assert.equal(H.findPassage(PAGE, "pm").how, "none");
  assert.equal(H.findPassage([], "Dinner is served at 7:00 pm").how, "none");
});

test("several chunks on one page merge into non-overlapping ranges", () => {
  const { ranges, found, total } = H.findPassages(PAGE, [
    "Dinner is served at 7:00 pm sharp",
    "7:00 pm sharp in the main hall",
    "Internet: 2 GB per person per day.",
    "Something that is not on this page at all",
  ]);
  assert.equal(found, 3);
  assert.equal(total, 4);
  assert.deepEqual(marked(PAGE, ranges), ["Dinner", "is served at 7:00 pm sharp in the main hall", "Internet: 2 GB per person per day"]);
  for (let i = 1; i < ranges.length; i++) {
    const [a, b] = [ranges[i - 1], ranges[i]];
    assert.ok(a.item < b.item || a.end <= b.start, "ranges don't overlap");
  }
});

test("offsets stay right after characters that expand (ligatures, emoji)", () => {
  const items = ["The ﬁeld 🙂 station opened in 2009."];
  const { ranges } = H.findPassage(items, "field station opened in 2009");
  assert.deepEqual(marked(items, ranges), ["ﬁeld 🙂 station opened in 2009"]);
});
