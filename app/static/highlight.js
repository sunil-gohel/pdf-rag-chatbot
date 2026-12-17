// Finds a cited chunk on a PDF page, so the preview can highlight it.
//
// The server extracted the chunk with pypdf; the browser reads the page with
// pdf.js. The two disagree on spaces, line breaks, hyphenation and ligatures,
// so both sides are reduced to lowercase letters and digits before matching,
// and each kept character remembers which text item (one <span> in pdf.js's
// text layer) and offset it came from.
//
// Pure functions, shared by app.js in the browser and by tests/js in Node.
"use strict";

(function (root) {
  const KEEP = /[\p{L}\p{N}]/u;
  const MARKS = /\p{M}/gu;
  const MIN_LENGTH = 8; // shorter chunks would match all over the page
  const EDGE = 80; // characters used for the start/end fallback

  // "ﬁ" → "fi", "É" → "e", spaces and punctuation dropped.
  function foldChar(ch) {
    return ch.normalize("NFKD").replace(MARKS, "").toLowerCase();
  }

  function normalize(text) {
    let out = "";
    for (const ch of text) {
      for (const c of foldChar(ch)) if (KEEP.test(c)) out += c;
    }
    return out;
  }

  // Normalized page text plus, for each of its characters, [item, start, end] in the original strings.
  function indexItems(items) {
    let text = "";
    const where = [];
    items.forEach((str, item) => {
      let offset = 0;
      for (const ch of str) {
        for (const c of foldChar(ch)) {
          if (KEEP.test(c)) {
            text += c;
            where.push([item, offset, offset + ch.length]);
          }
        }
        offset += ch.length;
      }
    });
    return { text, where };
  }

  // Normalized positions [from, to) → [{ item, start, end }] in the original strings.
  function toRanges(where, from, to) {
    const byItem = new Map();
    for (let i = from; i < to; i++) {
      const [item, start, end] = where[i];
      const range = byItem.get(item);
      if (range) {
        range.start = Math.min(range.start, start);
        range.end = Math.max(range.end, end);
      } else {
        byItem.set(item, { item, start, end });
      }
    }
    return Array.from(byItem.values());
  }

  // Where `chunk` sits among the page's text items.
  // Returns { ranges, how } with how = "exact" | "edges" | "start" | "end" | "none".
  function findPassage(items, chunk, index = indexItems(items)) {
    const needle = normalize(chunk);
    const { text, where } = index;
    if (needle.length < MIN_LENGTH || !text) return { ranges: [], how: "none" };

    const exact = text.indexOf(needle);
    if (exact >= 0) return { ranges: toRanges(where, exact, exact + needle.length), how: "exact" };

    // Small differences inside the chunk: find its first and last words instead.
    const k = Math.min(EDGE, Math.max(MIN_LENGTH, Math.floor(needle.length / 3)));
    const head = needle.slice(0, k);
    const tail = needle.slice(-k);
    const h = text.indexOf(head);
    if (h >= 0) {
      const t = text.indexOf(tail, h + k);
      if (t >= 0 && t + k - h <= needle.length * 1.5) {
        return { ranges: toRanges(where, h, t + k), how: "edges" };
      }
      return { ranges: toRanges(where, h, h + k), how: "start" };
    }
    const t = text.indexOf(tail);
    if (t >= 0) return { ranges: toRanges(where, t, t + k), how: "end" };
    return { ranges: [], how: "none" };
  }

  // All chunks cited on one page → merged, non-overlapping ranges per item.
  function findPassages(items, chunks) {
    const index = indexItems(items);
    const perItem = new Map();
    let found = 0;
    for (const chunk of chunks) {
      const { ranges } = findPassage(items, chunk, index);
      if (ranges.length) found++;
      for (const r of ranges) {
        if (!perItem.has(r.item)) perItem.set(r.item, []);
        perItem.get(r.item).push([r.start, r.end]);
      }
    }
    const ranges = [];
    for (const [item, spans] of perItem) {
      spans.sort((a, b) => a[0] - b[0]);
      let [start, end] = spans[0];
      for (const [s, e] of spans.slice(1)) {
        if (s <= end) end = Math.max(end, e);
        else { ranges.push({ item, start, end }); [start, end] = [s, e]; }
      }
      ranges.push({ item, start, end });
    }
    ranges.sort((a, b) => a.item - b.item || a.start - b.start);
    return { ranges, found, total: chunks.length };
  }

  // Browser only: wrap the ranges in <mark> inside pdf.js's text layer spans.
  function markRanges(textDivs, items, ranges) {
    const byItem = new Map();
    for (const r of ranges) {
      if (!byItem.has(r.item)) byItem.set(r.item, []);
      byItem.get(r.item).push(r);
    }
    const marks = [];
    for (const [item, list] of byItem) {
      const div = textDivs[item];
      const str = items[item];
      if (!div || div.textContent !== str) continue; // layout differs from what we matched
      const doc = div.ownerDocument;
      div.textContent = "";
      let at = 0;
      for (const { start, end } of list) {
        if (start > at) div.append(str.slice(at, start));
        const mark = doc.createElement("mark");
        mark.className = "pdf-mark";
        mark.textContent = str.slice(start, end);
        div.append(mark);
        marks.push(mark);
        at = end;
      }
      if (at < str.length) div.append(str.slice(at));
    }
    return marks;
  }

  const api = { normalize, indexItems, findPassage, findPassages, markRanges };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Highlight = api;
})(typeof window !== "undefined" ? window : globalThis);
