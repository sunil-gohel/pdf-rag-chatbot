// Citation labels: turns the model's [1][2] into "p.2, p.3" (or "file.pdf · p.4").
// Pure functions, shared by app.js in the browser and by tests/js in Node.
"use strict";

(function (root) {
  // One citation: [3], or gpt-oss's fullwidth 【3】 / 【3†L1-L4】 (the server already
  // rewrites those, this is a safety net).
  const ONE = String.raw`[[【]\d{1,3}(?:†[^\]】\n]*)?[\]】]`;
  // Citations side by side, like [1][2] or [1], [2], become one group and one chip.
  const GROUP = new RegExp(`${ONE}(?:[ \\t]*,?[ \\t]*${ONE})*`, "g");

  function numbersIn(group) {
    return Array.from(group.matchAll(/[[【](\d{1,3})/g), (m) => Number(m[1]));
  }

  // [{ doc, pages, ns }] for one group: one entry per file (in the order cited), its
  // pages sorted with repeats removed, and the source numbers behind them.
  // Numbers the server didn't send are dropped.
  function citeParts(numbers, sourcesByN) {
    const byDoc = new Map();
    for (const n of numbers) {
      const source = sourcesByN.get(n);
      if (!source) continue;
      if (!byDoc.has(source.doc)) byDoc.set(source.doc, { pages: new Set(), ns: new Set() });
      byDoc.get(source.doc).pages.add(source.page);
      byDoc.get(source.doc).ns.add(n);
    }
    return Array.from(byDoc, ([doc, { pages, ns }]) => ({
      doc,
      pages: Array.from(pages).sort((a, b) => a - b),
      ns: Array.from(ns),
    }));
  }

  function pagesLabel(pages) {
    return pages.map((p) => `p.${p}`).join(", ");
  }

  function spokenList(items) {
    return items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
  }

  // What a screen reader says: "Open sample.pdf, page 4" / "Open sample.pdf, pages 2 and 3".
  function spokenLabel(part) {
    const word = part.pages.length === 1 ? "page" : "pages";
    return `Open ${part.doc}, ${word} ${spokenList(part.pages.map(String))}`;
  }

  // The visible chip text: "p.4" with one PDF, "sample.pdf · p.4" with several.
  function chipLabel(part, multiDoc) {
    return multiDoc ? `${part.doc} · ${pagesLabel(part.pages)}` : pagesLabel(part.pages);
  }

  // HTML for one group (`group` is already HTML-escaped; `escape` escapes text).
  // Each chip is a button that opens the PDF preview at its first page; data-ns
  // lists the source numbers, so the preview knows which passages to highlight.
  function chipsHtml(group, sourcesByN, multiDoc, escape) {
    if (!sourcesByN.size) return group; // no page info: leave [n] as written
    return citeParts(numbersIn(group), sourcesByN)
      .map((part) => {
        const doc = multiDoc ? `<span class="cite-doc">${escape(part.doc)}</span> · ` : "";
        return `<button type="button" class="cite" data-doc="${escape(part.doc)}" ` +
          `data-page="${part.pages[0]}" data-ns="${part.ns.join(",")}" ` +
          `aria-label="${escape(spokenLabel(part))}">${doc}${pagesLabel(part.pages)}</button>`;
      })
      .join(" ");
  }

  // Plain-text version for copying: "[1][2]" → "(p.2, p.3)", "(sample.pdf, p.4)" with several PDFs.
  function citationsAsText(text, sourcesByN, multiDoc) {
    return text.replace(new RegExp(`([ \\t]*)(${GROUP.source})`, "g"), (_, space, group) => {
      const parts = citeParts(numbersIn(group), sourcesByN);
      if (!parts.length) return "";
      const label = parts
        .map((part) => (multiDoc ? `${part.doc}, ${pagesLabel(part.pages)}` : pagesLabel(part.pages)))
        .join("; ");
      return ` (${label})`;
    });
  }

  const api = { GROUP, numbersIn, citeParts, chipLabel, spokenLabel, chipsHtml, citationsAsText };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Citations = api;
})(typeof window !== "undefined" ? window : globalThis);
