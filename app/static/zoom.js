// Zoom math for the PDF preview. Zoom is relative to "fit width": 1 (100%) makes the
// page exactly as wide as the panel, 2 (200%) twice as wide, and so on.
// Pure functions, shared by preview.js in the browser and by tests/js in Node.
"use strict";

(function (root) {
  const MIN = 0.5;
  const MAX = 3;
  const STEP = 0.25;
  const READABLE_PX = 14; // smallest comfortable body text on a phone
  // A canvas over ~16.7M pixels fails on iOS Safari, and big canvases cost memory.
  const MAX_CANVAS_PIXELS = 12_000_000;

  const round = (z) => Math.round(z * 100) / 100;
  const clamp = (z) => Math.min(MAX, Math.max(MIN, round(z)));

  // Next zoom level in steps of 25%: 1.87 → 2 when zooming in, → 1.75 when zooming out.
  function step(zoom, direction) {
    const units = zoom / STEP;
    const next = direction > 0 ? Math.floor(units + 1e-9) + 1 : Math.ceil(units - 1e-9) - 1;
    return clamp(next * STEP);
  }

  function label(zoom) {
    return `${Math.round(zoom * 100)}%`;
  }

  // Font height (in PDF units) of most of the page's text: the length-weighted median,
  // so a big title doesn't count more than the paragraphs under it.
  function bodyFontHeight(items) {
    const sizes = [];
    for (const item of items) {
      const text = (item.str || "").trim();
      if (!text || !item.transform) continue;
      const [, b, c, d] = item.transform;
      const height = Math.hypot(c, d) || Math.abs(b);
      if (height > 0) sizes.push([height, text.length]);
    }
    if (!sizes.length) return 0;
    sizes.sort((x, y) => x[0] - y[0]);
    const half = sizes.reduce((sum, [, n]) => sum + n, 0) / 2;
    let seen = 0;
    for (const [height, n] of sizes) {
      seen += n;
      if (seen >= half) return height;
    }
    return sizes.at(-1)[0];
  }

  // Zoom that makes body text at least READABLE_PX on screen, never below fit width.
  // `fitScale` is CSS pixels per PDF unit at fit width.
  function readableZoom(fontHeight, fitScale, minPx = READABLE_PX) {
    if (!(fontHeight > 0) || !(fitScale > 0)) return 1;
    const needed = minPx / (fontHeight * fitScale);
    if (needed <= 1) return 1;
    return clamp(Math.ceil(needed / STEP - 1e-9) * STEP); // a clean step, like 175%
  }

  // Device pixels per CSS pixel for the canvas: sharp (up to 2x) but under the pixel cap.
  function canvasRatio(cssWidth, cssHeight, devicePixelRatio, maxRatio = 2, maxPixels = MAX_CANVAS_PIXELS) {
    const wanted = Math.min(devicePixelRatio || 1, maxRatio);
    const area = cssWidth * cssHeight;
    if (!(area > 0)) return wanted;
    return Math.min(wanted, Math.sqrt(maxPixels / area));
  }

  const api = { MIN, MAX, STEP, READABLE_PX, MAX_CANVAS_PIXELS, clamp, step, label, bodyFontHeight, readableZoom, canvasRatio };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Zoom = api;
})(typeof window !== "undefined" ? window : globalThis);
