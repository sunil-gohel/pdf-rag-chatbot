// Zoom math for the PDF preview (app/static/zoom.js). Run: node --test tests/js/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const Z = require("../../app/static/zoom.js");

// pdf.js text items: transform = [scaleX, skewY, skewX, scaleY, x, y]; font height = |scaleY|.
const item = (str, size) => ({ str, transform: [size, 0, 0, size, 0, 0] });

test("zoom steps by 25% within 50–300%", () => {
  assert.equal(Z.step(1, 1), 1.25);
  assert.equal(Z.step(1, -1), 0.75);
  assert.equal(Z.step(0.5, -1), 0.5);
  assert.equal(Z.step(3, 1), 3);
  assert.equal(Z.step(2.75, 1), 3);
});

test("an in-between zoom snaps to the next step", () => {
  assert.equal(Z.step(1.87, 1), 2);
  assert.equal(Z.step(1.87, -1), 1.75);
  assert.equal(Z.step(1.75, -1), 1.5);
});

test("zoom is clamped and labelled as a percentage of fit width", () => {
  assert.equal(Z.clamp(0.1), 0.5);
  assert.equal(Z.clamp(9), 3);
  assert.equal(Z.label(1), "100%");
  assert.equal(Z.label(1.75), "175%");
  assert.equal(Z.label(0.5), "50%");
});

test("body font size ignores a big title", () => {
  const items = [
    item("Meals and Daily Schedule", 18),
    item("Breakfast is served from 6:30 am to 8:00 am, lunch is packed for field days,", 9),
    item("and dinner is at 7:00 pm sharp in the main hall. The kitchen is vegetarian", 9),
    item("on Mondays.", 9),
    item(" ", 30), // whitespace doesn't count
  ];
  assert.equal(Z.bodyFontHeight(items), 9);
  assert.equal(Z.bodyFontHeight([]), 0);
});

test("readable zoom: body text at least 14px, in clean steps, never below fit", () => {
  // 375px phone: a Letter page (612pt) fit into ~355px → 0.58 px per pt; 9pt text is ~5.2px.
  const fit = 355 / 612;
  const zoom = Z.readableZoom(9, fit);
  assert.ok(9 * fit * zoom >= 14, `text is ${(9 * fit * zoom).toFixed(1)}px`);
  assert.equal(zoom % 0.25, 0);
  assert.equal(zoom, 2.75);
  // Already readable (wide panel or big text): stay at fit width.
  assert.equal(Z.readableZoom(12, 1.5), 1);
  // Unknown font size: fit width.
  assert.equal(Z.readableZoom(0, fit), 1);
  // Tiny text: capped at the maximum.
  assert.equal(Z.readableZoom(3, fit), 3);
});

test("canvas stays under the pixel cap at high zoom", () => {
  // Desktop panel at 300%: 1728 x 2236 CSS px.
  const ratio = Z.canvasRatio(1728, 2236, 2);
  assert.ok(ratio < 2);
  assert.ok(1728 * 2236 * ratio * ratio <= Z.MAX_CANVAS_PIXELS + 1);
  // Small page: full sharpness, but never above 2x.
  assert.equal(Z.canvasRatio(355, 459, 3), 2);
  assert.equal(Z.canvasRatio(355, 459, 1), 1);
});
