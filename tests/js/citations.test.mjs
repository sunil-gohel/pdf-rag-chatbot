// Citation chip labels (app/static/citations.js). Run: node --test tests/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const C = require("../../app/static/citations.js");

const escape = (t) => t.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const sources = (...list) => new Map(list.map(([n, doc, page]) => [n, { n, doc, page }]));
const ONE_PDF = sources([1, "sample.pdf", 4], [2, "sample.pdf", 2], [3, "sample.pdf", 3], [4, "sample.pdf", 2]);
const TWO_PDFS = sources([1, "sample.pdf", 4], [2, "a-very-long-annual-report-2026.pdf", 7], [3, "sample.pdf", 2]);

function chips(text, map, multiDoc) {
  return text.replace(C.GROUP, (g) => C.chipsHtml(g, map, multiDoc, escape));
}
function visible(html) {
  return [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) => m[1].replace(/<[^>]+>/g, ""));
}
function spoken(html) {
  return [...html.matchAll(/aria-label="([^"]*)"/g)].map((m) => m[1]);
}
function attrs(html) {
  return [...html.matchAll(/<button[^>]*>/g)].map((m) => Object.fromEntries([...m[0].matchAll(/data-(\w+)="([^"]*)"/g)].map((a) => [a[1], a[2]])));
}

test("one PDF: chip shows only the page", () => {
  const html = chips("Dinner is at 7 pm [1].", ONE_PDF, false);
  assert.deepEqual(visible(html), ["p.4"]);
  assert.deepEqual(spoken(html), ["Open sample.pdf, page 4"]);
  assert.ok(html.startsWith('Dinner is at 7 pm <button type="button" class="cite"'));
  assert.deepEqual(attrs(html), [{ doc: "sample.pdf", page: "4", ns: "1" }]);
});

test("several PDFs: chip shows file and page", () => {
  const html = chips("Fact [1].", TWO_PDFS, true);
  assert.deepEqual(visible(html), ["sample.pdf · p.4"]);
  assert.ok(html.includes('<span class="cite-doc">sample.pdf</span>'), "file name is the part that shortens with …");
});

test("side-by-side citations merge into one chip, pages sorted", () => {
  for (const text of ["x [3][2].", "x [3] [2].", "x [3], [2].", "x 【3】【2†L1-L4】."]) {
    assert.deepEqual(visible(chips(text, ONE_PDF, false)), ["p.2, p.3"], text);
  }
  assert.deepEqual(spoken(chips("x [2][3].", ONE_PDF, false)), ["Open sample.pdf, pages 2 and 3"]);
  // Opens at the first page; remembers every source so each page's passage can be marked.
  assert.deepEqual(attrs(chips("x [3][2].", ONE_PDF, false)), [{ doc: "sample.pdf", page: "2", ns: "3,2" }]);
});

test("repeat pages are shown once", () => {
  // [2] and [4] are both page 2.
  assert.deepEqual(visible(chips("x [2][4].", ONE_PDF, false)), ["p.2"]);
  assert.deepEqual(visible(chips("x [2][3][4][1].", ONE_PDF, false)), ["p.2, p.3, p.4"]);
  assert.deepEqual(spoken(chips("x [2][3][1].", ONE_PDF, false)), ["Open sample.pdf, pages 2, 3 and 4"]);
});

test("a group citing two files gets one chip per file", () => {
  const html = chips("x [1][2][3].", TWO_PDFS, true);
  assert.deepEqual(visible(html), ["sample.pdf · p.2, p.4", "a-very-long-annual-report-2026.pdf · p.7"]);
  assert.deepEqual(attrs(html).map((a) => a.doc), ["sample.pdf", "a-very-long-annual-report-2026.pdf"]);
});

test("separate citations stay separate chips", () => {
  assert.deepEqual(visible(chips("A [1]. B [2].", ONE_PDF, false)), ["p.4", "p.2"]);
});

test("unknown numbers are dropped; no page info leaves [n] alone", () => {
  assert.deepEqual(visible(chips("x [9][1].", ONE_PDF, false)), ["p.4"]);
  assert.equal(chips("x [9].", ONE_PDF, false), "x .");
  assert.equal(chips("x [1].", new Map(), false), "x [1].");
});

test("file names are escaped", () => {
  const html = chips("x [1].", sources([1, '<b>"&co.pdf', 1]), true);
  assert.ok(html.includes("&lt;b&gt;&quot;&amp;co.pdf"));
  assert.ok(!html.includes("<b>"));
  assert.ok(!html.includes('"&co'), "quotes can't break out of attributes");
});

test("copy text: citations become (p.4)", () => {
  assert.equal(C.citationsAsText("Dinner is at 7 pm [1].", ONE_PDF, false), "Dinner is at 7 pm (p.4).");
  assert.equal(C.citationsAsText("Rules[3][2]. Meals [4]", ONE_PDF, false), "Rules (p.2, p.3). Meals (p.2)");
  assert.equal(C.citationsAsText("Fact 【1†L2】.", ONE_PDF, false), "Fact (p.4).");
});

test("copy text with several PDFs names the file", () => {
  assert.equal(
    C.citationsAsText("Fact [1][2].", TWO_PDFS, true),
    "Fact (sample.pdf, p.4; a-very-long-annual-report-2026.pdf, p.7).",
  );
});

test("copy text drops citations it can't resolve", () => {
  assert.equal(C.citationsAsText("Fact [9].", ONE_PDF, false), "Fact.");
});
